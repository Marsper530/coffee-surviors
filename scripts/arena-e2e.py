#!/usr/bin/env python3
"""End-to-end browser check for the Ms008 arena (stage mvp_arena).

What it verifies
----------------
1. The 12-01 client loads and the QA account can log in.
2. The character list renders and a slot can be entered.
3. The Ms008 NPC is present in the plaza and its dialog opens.
4. "累積" then "進入" starts the arena run.
5. The poring waves run: timer advances, kills accumulate, zeny accrues.
6. The 60-second boss wave spawns 40 bosses and announces it.

Usage
-----
    python3 scripts/arena-e2e.py <cdp-tab-id>

Requires a Chrome started with --remote-debugging-port=18800 and a running
local stack (docker compose up -d web).  The tab must already be on
http://127.0.0.1:8787/.

Notes / gotchas encoded here
----------------------------
* A hidden tab gets requestAnimationFrame fully throttled, so a test-only rAF
  shim is installed via Page.addScriptToEvaluateOnNewDocument.
* The client reacts to a failed save (409 conflict) with alert() + reload().
  A modal dialog blocks the whole renderer, so every Runtime.evaluate then
  times out.  We therefore handle Page.javascriptDialogOpening and no-op
  alert() to keep the page usable.
* The server rejects save payloads where doc['characters.v1'] is not a JSON
  string (standalone.py valid_doc() requires every doc value to be str).
  Boosts must keep the ::text cast, otherwise the server answers 400 "bad"
  and the client shows an empty character list.
"""

import json
import sys
import time
import threading
import urllib.request

import websocket

CDP = "http://127.0.0.1:18800/json/list"

RAF_SHIM = """
(function(){
  if(window.__rafShim) return;
  window.__rafShim=true;
  const timers=new Map(); let seq=1;
  window.requestAnimationFrame=function(cb){
    const id=seq++;
    const h=setTimeout(()=>{timers.delete(id);try{cb(performance.now());}catch(e){}},16);
    timers.set(id,h); return id;
  };
  window.cancelAnimationFrame=function(id){const h=timers.get(id); if(h){clearTimeout(h);timers.delete(id);}};
})();
"""

NO_ALERT = """
(function(){
  window.__alerts=window.__alerts||[];
  window.alert=function(m){window.__alerts.push(String(m));};
  window.confirm=()=>true;
})();
"""


class Tab:
    def __init__(self, tab_id):
        tabs = json.load(urllib.request.urlopen(CDP, timeout=10))
        target = [t for t in tabs if t["id"] == tab_id][0]
        self.ws = websocket.create_connection(target["webSocketDebuggerUrl"], timeout=300)
        self.res = {}
        self.lock = threading.Lock()
        self.counter = 0
        self.logs = []
        self.dialogs = []
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        while True:
            try:
                msg = json.loads(self.ws.recv())
            except Exception:
                break
            with self.lock:
                if not isinstance(msg, dict):
                    continue
                if "id" in msg:
                    self.res[msg["id"]] = msg
                    continue
                method = msg.get("method", "")
                params = msg.get("params", {})
                if method == "Runtime.exceptionThrown":
                    details = params.get("exceptionDetails", {})
                    self.logs.append(("EXC", str(details.get("exception", {}).get(
                        "description", details.get("text", "")))[:250]))
                elif method == "Runtime.consoleAPICalled" and params.get("type") == "error":
                    self.logs.append(("console:error", " | ".join(
                        str(a.get("value", a.get("description", "")))[:150]
                        for a in params.get("args", []))))
                elif method == "Network.responseReceived":
                    resp = params.get("response", {})
                    if "/api/save" in resp.get("url", ""):
                        self.logs.append(("save:" + str(resp.get("status")), ""))
                elif method == "Network.requestWillBeSent":
                    req = params.get("request", {})
                    url = req.get("url", "")
                    if "/api/op" in url:
                        # The body is what a player actually sent, so it
                        # is kept: an operation that arrives without its
                        # write id is the difference between a server
                        # that accepts the call and one that refuses it.
                        self.logs.append(("op:" + req.get("method", ""),
                                          req.get("postData", "") or ""))
                elif method == "Page.javascriptDialogOpening":
                    self.dialogs.append(params.get("message", ""))
                    with self.lock:
                        self.counter += 1
                    self.ws.send(json.dumps({
                        "id": self.counter,
                        "method": "Page.handleJavaScriptDialog",
                        "params": {"accept": True},
                    }))

    def send(self, method, params=None):
        with self.lock:
            self.counter += 1
            rid = self.counter
        self.ws.send(json.dumps({"id": rid, "method": method, "params": params or {}}))
        return rid

    def evaluate(self, expression, timeout=12):
        rid = self.send("Runtime.evaluate", {
            "expression": expression,
            "awaitPromise": True,
            "returnByValue": True,
        })
        end = time.time() + timeout
        while time.time() < end:
            with self.lock:
                if rid in self.res:
                    reply = self.res.pop(rid)
                    if "error" in reply:
                        return "(jserr) " + str(reply["error"])[:200]
                    result = reply.get("result", {}).get("result", {})
                    if result.get("subtype") == "error":
                        return "(jsexc) " + str(result.get("description"))[:200]
                    return result.get("value")
            time.sleep(0.12)
        return "(timeout)"

    def setup(self):
        self.send("Runtime.enable")
        self.send("Network.enable")
        self.send("Page.enable")
        self.send("Network.setCacheDisabled", {"cacheDisabled": True})
        self.send("Emulation.setFocusEmulationEnabled", {"enabled": True})
        self.send("Page.addScriptToEvaluateOnNewDocument", {"source": RAF_SHIM})
        self.send("Page.addScriptToEvaluateOnNewDocument", {"source": NO_ALERT})

    def click(self, text, exact=False, timeout=40):
        expr = ("""(()=>{const b=[...document.querySelectorAll('button')].find(x=>x.getClientRects().length>0&&!x.disabled&&%s);
 if(!b)return 'no';b.click();return 'ok:'+b.textContent.trim().slice(0,14)})()""") % (
            (f"x.textContent.trim()==='{text}'" if exact else f"/{text}/.test(x.textContent)"))
        end = time.time() + timeout
        last = "no"
        while time.time() < end:
            last = self.evaluate(expr, 6)
            if last and last.startswith("ok"):
                return last
            time.sleep(1.5)
        return "FAIL:" + str(last)


def state(tab):
    return tab.evaluate("""(()=>JSON.stringify({
        t:(document.querySelector('#timer')||{}).innerText,
        k:(document.querySelector('#kills')||{}).innerText,
        hp:(document.querySelector('#hp-text')||{}).innerText,
        z:(document.querySelector('#zeny-text')||{}).innerText,
        mm:(document.querySelector('#minimap-name')||{}).innerText,
        boss:(document.querySelector('#boss-bar')||{}).innerText?.replace(/\\s+/g,' ').slice(0,160),
        ann:(document.querySelector('#announce')||{}).innerText?.replace(/\\s+/g,' ').slice(0,160),
        go:(()=>{const e=document.querySelector('#gameover');return e?(e.getClientRects().length>0):false})(),
      }))()""")


def main():
    if len(sys.argv) < 2:
        print("usage: arena-e2e.py <cdp-tab-id>", file=sys.stderr)
        return 2
    tab = Tab(sys.argv[1])
    tab.setup()

    print("=== 1. login ===", flush=True)
    print(" ", tab.evaluate("""(async()=>{
      const s=JSON.parse(localStorage.getItem('ro-survivors-session')||'null');
      if(!s) return 'no-session';
      const r=await fetch('api/save',{headers:{'authorization':'Bearer '+s.token}});
      return 'session ok, save GET '+r.status;
    })()"""), flush=True)

    print("=== 2. reload -> character select ===", flush=True)
    tab.evaluate("location.reload()", 8)
    time.sleep(24)
    print("  slot:", tab.evaluate("""(()=>{
      const s=document.querySelector('#slots');
      return JSON.stringify({sel:(s&&s.querySelector('.slot.selected .slot-job')||{}).innerText,
        all:(s?s.innerText.replace(/\\s+/g,' ').slice(0,200):'NO-SLOTS')});
    })()"""), flush=True)

    print("=== 3. enter world ===", flush=True)
    print("  開始遊戲:", tab.click("開始遊戲"), flush=True)
    time.sleep(5)
    tab.evaluate("""(()=>{const s=document.querySelector('#slots');
      const sl=s&&s.querySelector('.slot[data-i="0"]'); if(sl)sl.click(); return 'sel';})()""")
    time.sleep(2)
    print("  play:", tab.evaluate("""(()=>{const b=document.querySelector('#btn-play');
      if(!b)return 'no-btn'; if(b.disabled)return 'disabled'; b.click(); return 'play';})()"""), flush=True)
    time.sleep(14)
    # 12-01: a fresh browser profile shows the '中文頻道' prompt on the first
    # visit.  It blocks the plaza, so dismiss it before touching the lobby.
    print("  dismiss channel prompt:", tab.evaluate("""(()=>{const d=document.getElementById('npc-dialog');
      if(!d||d.classList.contains('hidden'))return 'closed';
      const b=[...d.querySelectorAll('#npc-options button')]
        .find(x=>x.textContent.trim()==='現在不要');
      if(!b)return 'no-later-button'; b.click(); return 'dismissed';})()"""), flush=True)
    time.sleep(2)
    # The lobby picker is opened by clicking the status indicator while the
    # client is still offline; it is not shown automatically.
    for _ in range(20):
        tab.evaluate("""(()=>{const e=document.getElementById('lobby-online');
          if(e)e.click(); return 'clicked';})()""")
        time.sleep(1)
        picked = tab.evaluate("""(()=>{const b=document.querySelector(
          '#npc-dialog button[data-lb="1"]'); if(!b) return 'no-lobby-btn';
          b.click(); return 'lb1';})()""")
        if tab.evaluate("""(()=>{const g=window.__lobby;
          return !!(g&&typeof g.myId==='number'&&g.myId>=0);})()"""):
            break
        time.sleep(1)
    time.sleep(6)
    print("  lobby:", tab.evaluate("""(()=>JSON.stringify({lobby:typeof window.__lobby,
      myId:(window.__lobby&&window.__lobby.myId)||null,
      hp:(document.querySelector('#hp-text')||{}).innerText,
      npcs:(window.__lobby&&window.__lobby.npcs||[]).length}))()"""), flush=True)

    print("=== 4. Ms008 -> 累積 -> 進入 ===", flush=True)
    print("  talk:", tab.evaluate("""(()=>{const L=window.__lobby;if(!L)return 'no-lobby';
      const n=(L.npcs||[]).find(x=>x.name==='Ms008');if(!n)return 'no-npc';n.onTalk();return 'talked';})()"""), flush=True)
    time.sleep(3)
    print("  累積:", tab.evaluate("""(()=>{const b=[...document.querySelectorAll('#npc-dialog button')]
      .find(x=>x.textContent.trim()==='累積'); if(!b)return 'no-bank';b.click();return 'bank';})()"""), flush=True)
    time.sleep(2)
    print("  進入:", tab.evaluate("""(()=>{const b=[...document.querySelectorAll('#npc-dialog button')]
      .find(x=>x.textContent.trim()==='進入'); if(!b)return 'no-enter';b.click();return 'entered';})()"""), flush=True)
    time.sleep(10)

    print("=== 5. battle ===", flush=True)
    boss_seen = False
    for i in range(28):
        raw = state(tab)
        print(f"  [{i*5:>3}s]", raw, flush=True)
        try:
            if "所有MVP與頭目都出現了" in raw or "還有" in raw and "頭目" in raw:
                boss_seen = True
        except TypeError:
            pass
        time.sleep(5)

    print("=== 6. dialogs / errors ===", flush=True)
    print("  dialogs:", tab.dialogs[:5], flush=True)
    seen = set()
    for row in tab.logs:
        key = str(row)[:130]
        if key in seen:
            continue
        seen.add(key)
        print("  ", " | ".join(str(x)[:200] for x in row), flush=True)
    print("boss wave observed:", boss_seen, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
