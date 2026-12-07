"""The plaza must show the character the player picked, not the first one.

The official client sends the name of the character it is playing in the
hello frame of the plaza socket.  The server used to answer with the
first character of the account instead, so a player who picked a second
character saw another character's name over their own sprite in the
plaza, and the party roster carried the same wrong name.

Usage:  python3 scripts/test-plaza-character.py [base-url]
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

import asyncio,json,sys,time
import urllib.request
import websockets

from pathlib import Path
WS=BASE.replace("http","ws")+"/ws?l=1"
# The default is the QA stack (8799), never production (8787): this test
# registers accounts, and test accounts belong in the isolated QA
# database only.


def reg(name,doc):
    r=urllib.request.Request(BASE+"/api/register",method="POST",
      data=json.dumps({"name":name,"password":"pw123456","doc":doc}).encode(),
      headers={"content-type":"application/json"})
    with urllib.request.urlopen(r,timeout=20) as f: return json.load(f)


def character(cid,name,slot):
    # The shape the client itself writes into a save.
    return {"id":cid,"name":name,"slot":slot,"job":"swordsman","level":1,
            "exp":0,"jobLevel":1,"jobExp":0,"levelRules":5,
            "look":{"gender":"m","hair":1,"hairColor":0,"cloth":0},
            "equipped":{},"talents":{},
            "stats":{"str":1,"agi":1,"vit":1,"int":1,"dex":1,"luk":1},
            "record":{"bestTime":0,"bestLevel":1,"bestKills":0,"totalKills":0,
                      "runs":0,"wins":0,"totalTime":0},
            "createdAt":int(time.time()*1000)}


class C:
    """One plaza connection: it keeps reading frames in the background."""

    def __init__(self,token):
        self.token=token;self.ws=None;self.frames=[];self.task=None

    async def connect(self,name,look=None):
        self.ws=await websockets.connect(WS,open_timeout=20)
        hello={"t":"hello","v":16,"token":self.token,"look":look or {"job":"swordsman"},
               "x":0,"y":0,"f":0,"cn":"zh-TW","lb":True}
        if name is not None:hello["name"]=name
        await self.ws.send(json.dumps(hello))
        self.task=asyncio.create_task(self._rd())
        await asyncio.sleep(0.8)

    async def _rd(self):
        try:
            async for raw in self.ws:
                self.frames.append(json.loads(raw))
        except Exception: pass

    async def close(self):
        try: await self.ws.close()
        except Exception: pass
        if self.task: self.task.cancel()
        await asyncio.sleep(0.4)

    async def take(self,kind=None,timeout=6):
        end=time.time()+timeout
        while time.time()<end:
            for i,f in enumerate(self.frames):
                if kind is None or f.get('t')==kind:
                    return self.frames.pop(i)
            await asyncio.sleep(0.1)
        return None

    async def drain(self):
        await asyncio.sleep(0.5)
        self.frames.clear()


ts=int(time.time())%1000000
FIRST="First"+str(ts)
SECOND="Second"+str(ts)
failures=[]
def ok(c,m):
    print(("  PASS  " if c else "  FAIL  ")+m)
    if not c: failures.append(m)


async def main():
    # An account with two characters: the first one is not the one the
    # client will ask for, which is exactly the case that went wrong.
    first=character("qa1st"+str(ts),FIRST,0)
    second=character("qa2nd"+str(ts),SECOND,1)
    doc={"characters.v1":json.dumps([first,second]),
         "account.v1":json.dumps({"inventory":[],"cards":{},"materials":{},
                                  "kafra":0,"unlocks":[]})}
    acct=reg("qaChar"+str(ts),doc)
    token=acct['token']

    # The observer is a second account, so the join frame it sees is the
    # one the server broadcast to everybody else.
    obs=reg("qaObs"+str(ts),{"characters.v1":json.dumps([]),
        "account.v1":json.dumps({"inventory":[],"cards":{},"materials":{},
                                  "kafra":0,"unlocks":[]})})
    watcher=C(obs['token'])
    await watcher.connect("Obs"+str(ts))
    await watcher.take('welcome'); await watcher.drain()

    print("=== 1. 廣場顯示玩家選的角色 ===")
    player=C(token)
    await player.connect(SECOND)
    join=await watcher.take('join')
    name=join['p']['name'] if join else None
    ok(name==SECOND, f"其他玩家看到的是 Second，不是 First (看到 {name})")

    print("=== 2. 隊伍名單跟著角色走 ===")
    # A party member is added from the plaza player object, so the
    # roster has to carry the same name the character has.
    await watcher.ws.send(json.dumps({'t':'partyInvite','id':acct['id']}))
    ask=await player.take('partyAsk')
    ok(ask is not None, "收到 partyAsk")
    if ask is not None:
        await player.ws.send(json.dumps({'t':'partyReply','ok':True}))
        pa=await watcher.take('party')
        ok(pa is not None and pa.get('p'), "收到 party 畫面")
        if pa and pa.get('p'):
            names=[m['name'] for m in pa['p']['members']]
            ok(SECOND in names, f"隊伍名單帶的是 Second (成員 {names})")
        await player.ws.send(json.dumps({'t':'partyLeave'}))
        await watcher.drain(); await player.drain()

    print("=== 3. 重新連線仍用同一角色 ===")
    await player.close()
    player2=C(token)
    await player2.connect(FIRST)
    join=await watcher.take('join')
    name=join['p']['name'] if join else None
    ok(name==FIRST, f"換成 First 後名字跟著換 (看到 {name})")

    print("=== 4. 找不到的角色退回第一個 ===")
    await player2.close()
    player3=C(token)
    await player3.connect("NoSuchCharacter")
    join=await watcher.take('join')
    name=join['p']['name'] if join else None
    ok(name==FIRST, f"未知角色名退回帳號第一個角色 (看到 {name})")

    print("=== 5. 名稱大小寫不拘 ===")
    await player3.close()
    player4=C(token)
    await player4.connect(SECOND.swapcase())
    join=await watcher.take('join')
    name=join['p']['name'] if join else None
    ok(name==SECOND, f"大小寫不同也能找到角色 (看到 {name})")

    print("=== 6. 沒有角色名的 hello 不會壞掉 ===")
    await player4.close()
    player5=C(token)
    await player5.connect(None)
    join=await watcher.take('join')
    ok(join is not None and join['p']['name']==FIRST,
       f"沒有名稱時退回第一個角色 (看到 {join and join['p']['name']})")

    await watcher.close()
    return 1 if failures else 0

sys.exit(asyncio.run(main()))
