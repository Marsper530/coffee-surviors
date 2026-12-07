"""Two-client party protocol test against a running local server.

Covers the frames the official client speaks (recovered from the
upstream build): partyAsk / party / partyErr / partyCheck, plus leader
transfer, kick, leave, ready check and disconnect cleanup.

Usage:  python3 scripts/test-party.py [base-url]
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

import json,urllib.request,time,threading,sys
import websocket
from pathlib import Path
# Default to the QA stack (8799), never to production (8787): this script
# registers accounts, and test accounts must stay in the isolated QA
# database.  Passing a base URL explicitly still works.
def reg(name):
    r=urllib.request.Request(BASE+"/api/register",method="POST",
      data=json.dumps({"name":name,"password":"pw123456","doc":{}}).encode(),
      headers={"content-type":"application/json"})
    with urllib.request.urlopen(r,timeout=20) as f: return json.load(f)
class C:
    def __init__(self,name):
        self.name=name;self.acct=reg(name)
        self.token=self.acct['token'];self.id=self.acct['id']
        self.ws=None;self.frames=[];self.lock=threading.Lock()
    def connect(self):
        self.ws=websocket.create_connection(BASE.replace("http","ws")+"/ws?l=1",timeout=60)
        self.ws.send(json.dumps({"t":"hello","v":16,"token":self.token,
            "name":self.name,"look":{"job":"swordsman"},"x":0,"y":0,"f":0,"cn":"zh-TW","lb":True}))
        threading.Thread(target=self._rd,daemon=True).start(); time.sleep(1.2)
    def _rd(self):
        while True:
            try: m=json.loads(self.ws.recv())
            except Exception: break
            with self.lock: self.frames.append(m)
    def send(self,o): self.ws.send(json.dumps(o))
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
ts=int(time.time())%100000
A=C(f"qaA{ts}"); B=C(f"qaB{ts}")
A.connect(); B.connect()
A.take('welcome');B.take('welcome');A.drain();B.drain()
ok=lambda c,m: print(("  PASS  " if c else "  FAIL  ")+m)

def clear(*cs):
    for c in cs: c.drain()

print("=== 1. 邀請 / 接受 ===")
A.send({'t':'partyInvite','id':B.id})
ask=B.take('partyAsk')
ok(ask and str(ask['id'])==str(A.id), f"B 收到 partyAsk (inviter={ask and ask['id']})")
B.send({'t':'partyReply','ok':True})
pa=A.take('party'); pb=B.take('party')
ok(pa and pa['p']['me']==pa['p']['leader'], f"A 是隊長 (me={pa and pa['p']['me']}, leader={pa and pa['p']['leader']})")
ok(pb and pb['p']['me']!=pb['p']['leader'], f"B 不是隊長 (me={pb and pb['p']['me']}, leader={pb and pb['p']['leader']})")
ok(len(pa['p']['members'])==2, f"成員 2 人 -> {len(pa['p']['members'])}")
ok([m['mid'] for m in pa['p']['members']]==[m['mid'] for m in pb['p']['members']], "雙方看到相同成員")

print("=== 2. 重複邀請被拒 ===")
A.send({'t':'partyInvite','id':B.id})
e=A.take('partyErr')
ok(e and e['why']=='inparty', f"A 收到 partyErr why={e and e['why']}")

print("=== 3. B 離隊 ===")
clear(A,B)
B.send({'t':'partyLeave'})
pa=A.take('party')
ok(pa and pa['p'] and len(pa['p']['members'])==1 and pa['p']['members'][0]['id']==A.id,
   f"A 看到只剩自己 -> {pa and pa['p'] and [m['id'] for m in pa['p']['members']]}")

print("=== 4. 重新組隊 -> 隊長轉移 -> B 踢 A ===")
clear(A,B)
A.send({'t':'partyInvite','id':B.id}); B.take('partyAsk'); B.send({'t':'partyReply','ok':True})
pa=A.take('party'); pb=B.take('party')
bm=next(m for m in pa['p']['members'] if m['id']==B.id)
A.send({'t':'partyLead','mid':bm['mid']})
pa=A.take('party'); pb=B.take('party')
print('    [dbg] A view leader=',pa and pa['p']['leader'],' B view=',pb and pb['p'] and (pb['p']['me'],pb['p']['leader']))
ok(pa['p']['leader']==bm['mid'], f"隊長轉給 B -> leader mid={pa['p']['leader']} (B mid={bm['mid']})")
ok(pa['p']['me']!=pa['p']['leader'], "A 已不是隊長")
ok(pb['p']['me']==pb['p']['leader'], "B 成為隊長")
# 隊長已是 B，應由 B 踢 A
B.send({'t':'partyKick','mid':pa['p']['me']})
pb=B.take('party'); pa2=A.take('party')
print('    [dbg] after kick: A frames=',pa2,' B members=',[m['id'] for m in pb['p']['members']] if pb and pb['p'] else None)
ok(pb and pb['p'] and len(pb['p']['members'])==1, f"B 踢掉 A -> B 剩 {[m['id'] for m in pb['p']['members']] if pb and pb['p'] else None}")
ok(pa2 is not None and pa2.get('p') is None, "被踢者 A 收到 p:null")

print("=== 5. 隊長離隊 -> 隊伍解散 ===")
clear(A,B)
B.send({'t':'partyLeave'})
pb=B.take('party')
ok(pb and pb['p'] is None, f"最後成員離隊 -> party={pb and pb['p']}")

print("=== 6. 非隊長不能踢人 / 轉隊長 ===")
clear(A,B)
A.send({'t':'partyInvite','id':B.id}); B.take('partyAsk'); B.send({'t':'partyReply','ok':True})
A.take('party'); B.take('party')
B.send({'t':'partyKick','mid':1})
e=B.take('partyErr')
ok(e and e['why']=='leader', f"非隊長踢人被拒 -> why={e and e['why']}")
B.send({'t':'partyLead','mid':1})
e=B.take('partyErr')
ok(e and e['why']=='leader', f"非隊長轉隊長被拒 -> why={e and e['why']}")

print("=== 7. ready check ===")
clear(A,B)
A.send({'t':'partyReady','ok':True})
pc=A.take('partyCheck'); pb2=B.take('partyCheck')
ok(pc and isinstance(pc.get('ready'),list), f"partyCheck ready={pc and pc.get('ready')}")

print("=== 8. 斷線自動離隊 ===")
clear(A,B)
A.take('party'); B.take('party')
A.ws.close()
# The server keeps a disconnected member in the party for
# PARTY_OFFLINE_GRACE (30s) so the client can reopen the run connection
# after the plaza one.  The cleanup frame therefore only arrives after
# that grace period -- waiting less than that can never succeed.
pb=B.take('party',timeout=40)
ok(pb and pb['p'] and len(pb['p']['members'])==1, f"A 斷線 -> B 剩 {[m['id'] for m in pb['p']['members']] if pb and pb['p'] else None}")
try: B.ws.close()
except: pass
print("\n完成")
