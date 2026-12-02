"""Keep the official RO Survivors tab alive and capture its WebSocket frames.

Two problems this solves:

1. The upstream server logs an idle session out after roughly five
   minutes, so the tab has to keep acting on its own.
2. `Network.enable` only reports WebSocket frames for sockets created
   after it is called, so a recorder attached to an already-open page
   never sees the game's socket.  The page therefore installs its own
   WebSocket hook, which survives a reload when it is registered with
   `Page.addScriptToEvaluateOnNewDocument`.

The hook records every frame in `window.__frames` and mirrors it to the
console, so the frames can be read out over CDP at any time.

Usage:  cdp_keep.py            run one capture pass
        cdp_keep.py --daemon   run until killed
"""
import json
import os
import sys
import threading
import time
import urllib.request

import websocket

CDP = 'http://127.0.0.1:18800'
OFFICIAL = 'https://ro-survivors.com/'
LOG = '/tmp/official_frames.log'
IDLE_SECONDS = 150  # stay well under the upstream five minute limit

HOOK = r"""
(() => {
  if (window.__wsHooked) return;
  window.__wsHooked = true;
  window.__frames = window.__frames || [];
  const Native = window.WebSocket;
  window.WebSocket = function (...args) {
    const sock = new Native(...args);
    const rec = (dir, data) => {
      try {
        window.__frames.push({dir, url: sock.url, data: String(data), at: Date.now()});
        if (window.__frames.length > 4000) window.__frames.shift();
      } catch (e) {}
    };
    const send = sock.send.bind(sock);
    sock.send = (data) => { rec('out', data); return send(data); };
    sock.addEventListener('message', (e) => rec('in', e.data));
    sock.addEventListener('close', (e) => rec('close', 'code=' + e.code + ' reason=' + e.reason));
    return sock;
  };
  window.WebSocket.prototype = Native.prototype;
  Object.assign(window.WebSocket, Native);
})();
"""


class Tab:
    def __init__(self, url_prefix=OFFICIAL):
        tabs = json.load(urllib.request.urlopen(CDP + '/json/list', timeout=10))
        match = [t for t in tabs
                 if t.get('type') == 'page' and t.get('url', '').startswith(url_prefix)]
        if not match:
            raise SystemExit('official tab not found')
        self.info = match[0]
        self.id = self.info['id']
        self.ws = websocket.create_connection(self.info['webSocketDebuggerUrl'], timeout=1200)
        self.res = {}
        self.lock = threading.Lock()
        self.n = 0
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        while True:
            try:
                msg = json.loads(self.ws.recv())
            except Exception:
                break
            with self.lock:
                if isinstance(msg, dict) and 'id' in msg:
                    self.res[msg['id']] = msg

    def send(self, method, params=None):
        with self.lock:
            self.n += 1
            ident = self.n
        self.ws.send(json.dumps({'id': ident, 'method': method, 'params': params or {}}))
        return ident

    def ev(self, expr, wait=25):
        ident = self.send('Runtime.evaluate', {
            'expression': expr, 'awaitPromise': True, 'returnByValue': True})
        end = time.time() + wait
        while time.time() < end:
            with self.lock:
                if ident in self.res:
                    reply = self.res.pop(ident)
                    if 'error' in reply:
                        return '(jserr) ' + str(reply['error'])[:300]
                    result = reply.get('result', {}).get('result', {})
                    if result.get('subtype') == 'error':
                        return '(jsexc) ' + str(result.get('description'))[:300]
                    return result.get('value')
            time.sleep(0.1)
        return '(timeout)'


def log(*parts):
    line = ' '.join(str(p) for p in parts)
    with open(LOG, 'a') as fh:
        fh.write(line + '\n')
    print(line, flush=True)


def install_hook(tab):
    tab.send('Page.enable')
    tab.send('Runtime.enable')
    tab.send('Page.addScriptToEvaluateOnNewDocument', {'source': HOOK})
    # also install it into the page that is already loaded
    tab.ev(HOOK, 10)
    log('=== hook installed ===')


def reload(tab):
    log('=== reloading to capture the socket ===')
    tab.send('Page.reload', {'ignoreCache': False})
    time.sleep(6)
    # the hook runs on the new document; confirm it took
    for _ in range(10):
        hooked = tab.ev('!!window.__wsHooked', 10)
        if hooked is True:
            break
        time.sleep(2)
    log('hooked =', hooked)


def state(tab):
    return tab.ev(
        "JSON.stringify({"
        "account:(localStorage.getItem('ro-survivors.account.v1')||'').slice(0,60),"
        "place:localStorage.getItem('ro-survivors.place')||'',"
        "chars:(localStorage.getItem('ro-survivors.characters.v1')||'').slice(0,120),"
        "body:document.body.innerText.slice(0,220)})", 20)


def poke(tab):
    """Generate real activity so the server does not log the session out.

    The upstream server drops an idle session after about five minutes,
    so the lobby needs a real movement every couple of minutes.  The
    player is moved through the game's own input path (the lobby sends
    a `move` frame), and a chat-free nudge keeps the channel alive.
    """
    script = """
    (() => {
      const c = document.getElementById('stage') || document.querySelector('canvas');
      let moved = false;
      if (c) {
        const r = c.getBoundingClientRect();
        const x = r.left + r.width / 2, y = r.top + r.height / 2;
        for (let i = 0; i < 8; i++) {
          const ev = new MouseEvent('mousemove', {
            clientX: x + Math.sin(i) * 60, clientY: y + Math.cos(i) * 60,
            bubbles: true, cancelable: true});
          (document.body || document).dispatchEvent(ev);
          c.dispatchEvent(ev);
        }
        moved = true;
      }
      // arrow keys drive the lobby avatar and produce a `move` frame
      for (const key of ['ArrowRight', 'ArrowLeft', 'ArrowUp', 'ArrowDown']) {
        document.dispatchEvent(new KeyboardEvent('keydown', {key, bubbles: true}));
        document.dispatchEvent(new KeyboardEvent('keyup', {key, bubbles: true}));
      }
      return moved ? 'moved' : 'no-canvas';
    })()
    """
    return tab.ev(script, 15)


def dump_frames(tab):
    raw = tab.ev(
        "JSON.stringify((window.__frames||[]).map(f=>"
        "({dir:f.dir,url:f.url,data:(f.data||'').slice(0,1200),at:f.at})))", 20)
    try:
        return json.loads(raw)
    except Exception:
        return []


def main():
    daemon = '--daemon' in sys.argv
    tab = Tab()
    install_hook(tab)
    reload(tab)
    log('state:', state(tab))
    last_poke = 0
    while True:
        now = time.time()
        if now - last_poke > IDLE_SECONDS:
            result = poke(tab)
            log(f'=== keepalive poke: {result} ===')
            last_poke = now
        frames = dump_frames(tab)
        if frames:
            with open('/tmp/official_frames.json', 'w') as fh:
                json.dump(frames, fh)
            log(f'=== {len(frames)} frames captured ===')
            for f in frames[-40:]:
                log(' ', f['dir'], f['data'][:220])
        if not daemon:
            break
        time.sleep(10)


if __name__ == '__main__':
    main()
