#!/usr/bin/env python3
"""Debug why the browser client never joins the plaza websocket."""
import importlib.util
import json
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault('COFFEE_UI_URL', 'http://127.0.0.1:8799/')
BASE = os.environ['COFFEE_UI_URL']

def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

arena = _load('arena', HERE + '/arena-e2e.py')
lobby = _load('lobby', HERE + '/lobby-ui-e2e.py')
e2e = lobby.e2e

def new_tab(base):
    import urllib.parse, urllib.request
    req = urllib.request.Request(
        'http://127.0.0.1:18800/json/new?' + urllib.parse.quote(base), method='PUT')
    try:
        tid = json.load(urllib.request.urlopen(req, timeout=15))['id']
    except Exception:
        req = urllib.request.Request(
            'http://127.0.0.1:18800/json/new?' + urllib.parse.quote(base))
        tid = json.load(urllib.request.urlopen(req, timeout=15))['id']
    tab = arena.Tab(tid)
    tab.setup()
    return tab, tid

PROBE = """(()=>JSON.stringify({
  net: typeof (window.__lobby||{}).net,
  lobbyObj: typeof window.__lobby,
  status: (window.__lobby||{}).status,
  myId: (window.__lobby||{}).myId,
  picking: (window.__lobby||{}).picking,
  netState: (()=>{const n=(window.__lobby||{}).net; if(!n)return 'no-net';
    const ws=n.ws||n.socket||n.conn;
    return JSON.stringify({ws:!!ws, ready:ws?ws.readyState:null,
      url:ws&&ws.url?String(ws.url):null,
      keys:Object.keys(n).slice(0,25)});})(),
  lastError: (window.__lobby||{}).lastError||null,
}))()"""

def main():
    acct = e2e.make_account('DBG')
    tab, tid = new_tab(BASE)
    try:
        tab.evaluate("""(() => {
          localStorage.setItem('ro-survivors-session', %s); return 'set';
        })()""" % json.dumps(json.dumps({
            'token': acct['token'], 'id': acct['id'],
            'name': acct['name'], 'guest': False})))
        tab.evaluate('location.reload()', 8)
        time.sleep(12)
        tab.click("開始遊戲")
        time.sleep(5)
        tab.evaluate("""(()=>{const s=document.querySelector('#slots');
          const sl=s&&s.querySelector('.slot[data-i="0"]'); if(sl)sl.click(); return 'sel';})()""")
        time.sleep(2)
        tab.evaluate("""(()=>{const b=document.querySelector('#btn-play');
          if(b)b.click(); return 'play';})()""")
        time.sleep(12)

        # dismiss the first-visit channel prompt
        for _ in range(8):
            st = tab.evaluate("""(()=>{const d=document.getElementById('npc-dialog');
              if(!d||d.classList.contains('hidden'))return 'closed';
              const b=[...d.querySelectorAll('#npc-options button')]
                .find(x=>x.textContent.trim()==='現在不要');
              if(!b)return 'no-btn'; b.click(); return 'dismissed';})()""", 8)
            if st in ('closed', 'no-btn'):
                break
            time.sleep(1)

        print('=== after dismiss ===', flush=True)
        print(' ', tab.evaluate(PROBE, 10), flush=True)

        print('=== try lobby picker ===', flush=True)
        for i in range(6):
            tab.evaluate("""(()=>{const e=document.getElementById('lobby-online');
              if(e)e.click(); return 'clicked';})()""")
            time.sleep(2)
            print('  try%d:' % i, tab.evaluate(PROBE, 10), flush=True)
            dlg = tab.evaluate("""(()=>{const d=document.getElementById('npc-dialog');
              if(!d||d.classList.contains('hidden'))return 'hidden';
              return JSON.stringify({text:(d.querySelector('#npc-text')||{}).innerText||'',
                lbs:[...d.querySelectorAll('[data-lb]')].map(b=>b.dataset.lb),
                opts:[...d.querySelectorAll('#npc-options button')].map(b=>b.textContent.trim())});})()""", 8)
            print('    dialog:', dlg, flush=True)
            picked = tab.evaluate("""(()=>{const b=document.querySelector('#npc-text [data-lb="1"]');
              if(!b) return 'no-lb-btn'; b.click(); return 'lb1';})()""", 8)
            print('    picked:', picked, flush=True)
            time.sleep(2)

        print('=== final ===', flush=True)
        print(' ', tab.evaluate(PROBE, 10), flush=True)
        print('=== logs ===', flush=True)
        for row in tab.logs[-20:]:
            print('  ', ' | '.join(str(x)[:200] for x in row), flush=True)
    finally:
        import urllib.request
        try:
            urllib.request.urlopen(
                urllib.request.Request('http://127.0.0.1:18800/json/close/' + tid), timeout=5)
        except Exception:
            pass

if __name__ == '__main__':
    raise SystemExit(main())
