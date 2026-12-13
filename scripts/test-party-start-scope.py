"""A player outside the party must not be dragged into the party's run.

`partyStart` is the frame that opens the run: the official client reads
it and starts the run, and it does NOT check that the reader is a
member of the party first.  The only check the client makes (`L3`,
the `blocked` hook) is about the Gearscore, the job level and the MVP
of the stage, so a player who is not in the party passes it.

So the server must send `partyStart` to the party and to nobody else.
When it went to the whole lobby, every player in the plaza was put
into a run of a party they were not part of -- they were dropped into
their own solo run ("No se puede conectar con el grupo: juegas solo.")
while the party played its own run.

This opens three connections: two that form a party, and one that does
not join it.  The outsider must receive `partyCheck` (it is about the
lobby) and must NOT receive `partyStart` when the party sets off.

Usage:  python3 scripts/test-party-start-scope.py [base-url]
"""
# The guard comes first: it has to refuse the production deployment
# before anything else is imported, because a missing module would
# otherwise hide the refusal behind an ImportError.
import sys
from pathlib import Path
def _load_guard(suite_file):
    import importlib.util
    import os
    here=os.path.dirname(os.path.abspath(suite_file))
    for candidate in (here,os.path.dirname(here),os.path.dirname(os.path.dirname(here))):
        path=os.path.join(candidate,'qa-guard.py')
        if os.path.isfile(path):
            spec=importlib.util.spec_from_file_location('qa_guard',path)
            module=importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    raise RuntimeError(
        "qa-guard.py is not next to this suite.  A suite has to be run from "
        "the repository's scripts/ directory (or from a container that has "
        "it in scripts/), not copied somewhere else.")
_guard=_load_guard(__file__)
BASE=sys.argv[1] if len(sys.argv)>1 else "http://127.0.0.1:8799"
_guard.require_isolated_http(BASE)

import json,urllib.request,time,threading,asyncio
import aiohttp

def reg(name):
    r=urllib.request.Request(BASE+"/api/register",method="POST",
      data=json.dumps({"name":name,"password":"pw123456","doc":{}}).encode(),
      headers={"content-type":"application/json"})
    with urllib.request.urlopen(r,timeout=20) as f: return json.load(f)

class C:
    """One plaza connection.

    The client is an `aiohttp` websocket: the container has `aiohttp`
    but not `websocket-client`, and this suite runs inside it.
    """
    def __init__(self,name):
        self.name=name;self.acct=reg(name)
        self.token=self.acct['token'];self.id=self.acct['id']
        self.ws=None;self.frames=[];self.lock=threading.Lock()
        self.loop=None;self.thread=None;self._ready=threading.Event()
    def connect(self):
        self.loop=asyncio.new_event_loop()
        self.thread=threading.Thread(target=self._run,daemon=True)
        self.thread.start()
        if not self._ready.wait(15):
            raise RuntimeError("the websocket of "+self.name+" did not open")
        self.send({"t":"hello","v":16,"token":self.token,
            "name":self.name,"look":{"job":"swordsman"},"x":0,"y":0,"f":0,"cn":"zh-TW","lb":True})
        time.sleep(1.2)
    def _run(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_until_complete(self._session())
    async def _session(self):
        async with aiohttp.ClientSession() as session:
            async with session.ws_connect(BASE.replace("http","ws")+"/ws?l=1",
                                         timeout=60,heartbeat=None) as ws:
                self.ws=ws
                self._ready.set()
                async for msg in ws:
                    if msg.type==aiohttp.WSMsgType.TEXT:
                        try: m=json.loads(msg.data)
                        except Exception: continue
                        with self.lock: self.frames.append(m)
    def send(self,o):
        fut=asyncio.run_coroutine_threadsafe(self.ws.send_str(json.dumps(o)),self.loop)
        fut.result(timeout=10)
    def take(self,kind=None,timeout=6):
        """Pop the FIRST matching frame (removing it)."""
        end=time.time()+timeout
        while time.time()<end:
            with self.lock:
                for i,f in enumerate(self.frames):
                    if kind is None or f.get('t')==kind:
                        self.frames.pop(i); return f
            time.sleep(0.15)
        return None
    def drain(self):
        time.sleep(0.8)
        with self.lock:
            f=list(self.frames); self.frames.clear()
        return f
    def saw(self,kind):
        """Every frame of a kind that was received, without consuming them."""
        with self.lock:
            return [f for f in self.frames if f.get('t')==kind]

ok=lambda c,m: print(("  PASS  " if c else "  FAIL  ")+m)
ts=int(time.time())%100000
A=C(f"qaA{ts}"); B=C(f"qaB{ts}"); OUT=C(f"qaOut{ts}")
failures=0
def check(cond,msg):
    global failures
    ok(cond,msg)
    if not cond: failures+=1

print("=== 1. 三個連線：一個隊伍 + 一個外人 ===")
A.connect(); B.connect(); OUT.connect()
A.take('welcome');B.take('welcome');OUT.take('welcome')
A.drain();B.drain();OUT.drain()

print("=== 2. A 邀請 B，B 接受 ===")
A.send({"t":"partyInvite","id":B.id})
ask=B.take('partyAsk',timeout=8)
check(ask is not None and str(ask.get('id'))==str(A.id),"B 收到 partyAsk")
check(OUT.take('partyAsk',timeout=2) is None,"外人收不到邀請")
B.send({"t":"partyReply","ok":True})
pa=A.take('party',timeout=8); pb=B.take('party',timeout=4)
check(pa is not None and pa.get('p') is not None,"A 看到隊伍")
check(pb is not None and pb.get('p') is not None,"B 看到隊伍")
check(pa and len(pa['p']['members'])==2,"隊伍 2 人")
check(OUT.take('party',timeout=2) is None,"外人看不到隊伍狀態")
A.drain();B.drain();OUT.drain()

print("=== 3. 隊長開團，外人收到 partyCheck 但不該收到 partyStart ===")
A.send({"t":"partyGo","trip":{"stage":"mvp_arena",
    "diff":{"count":1,"damage":1,"hp":1,"speed":1,"events":1,"bank":0}}})
chk=A.take('partyCheck',timeout=8)
check(chk is not None,"隊長收到 partyCheck")
outsider_check=OUT.take('partyCheck',timeout=4)
check(outsider_check is not None,"外人收到 partyCheck（廣場層級的訊息）")
A.drain();B.drain();OUT.drain()

print("=== 4. 兩人都 ready -> partyStart 只給隊員 ===")
# The server reads the member id of the SENDER, so every member has to
# answer the check on its own connection.
mids=[m['mid'] for m in (pa['p']['members'] if pa else [])]
check(len(mids)>=2,"讀得到隊員清單")
# Drain BEFORE the ready answers: the check expires and the trip starts
# within a quarter of a second, so a drain after the answers would
# throw the `partyStart` frame away.
A.drain();B.drain();OUT.drain()
A.send({"t":"partyReady","ok":True})
time.sleep(0.4)
B.send({"t":"partyReady","ok":True})
time.sleep(1.0)

start=A.take('partyStart',timeout=15)
check(start is not None,"隊員收到 partyStart")
b_start=B.take('partyStart',timeout=4)
check(b_start is not None,"第二位隊員也收到 partyStart")

print("")
print("=== 5. 關鍵斷言：外人絕對沒有收到 partyStart ===")
out_starts=OUT.saw('partyStart')
check(len(out_starts)==0,
      f"外人收到 {len(out_starts)} 個 partyStart（必須是 0）")
if out_starts:
    print("      外人收到的:",json.dumps(out_starts[0],ensure_ascii=False)[:200])

print("")
print("=== 6. 外人仍然在廣場裡，沒有被拉進任何副本 ===")
check(OUT.take('run',timeout=2) is None,"外人沒有被拉進任何 run")

print("")
if failures:
    print(f"FAILED: {failures} 個斷言失敗")
    sys.exit(1)
print("完成：全部通過")
