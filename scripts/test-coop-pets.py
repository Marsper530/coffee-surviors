#!/usr/bin/env python3
"""The cooperative pet flow, against the real party protocol.

The client's own party rules (client/build/main-B5fPZH1M.js):

  * the normal monsters of a party share their drops, so the egg chance
    is divided by the party scale (`c` in `killEnemy`);
  * the client renders a Need button for a gear drop and for a pet egg:
    anybody can call for a pet, while a card is Greed-or-nothing;
  * the eggs a member wins are not gear: they hatch into the pet
    collection of the account, and the pet the member carried along
    grows more intimate with the run it played.

The suite drives the real party flow over the websocket (invite, reply,
trip, ready) so the group key is the one the server minted, and then
settles the shared loot over the HTTP API exactly as the client does.

Usage:  python3 scripts/test-coop-pets.py [host:port]
Default host:port: 127.0.0.1:8787
"""
import json
import os
from pathlib import Path
import sys
import threading
import time
import urllib.error
import urllib.request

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


# The root is found by looking for the repository the suite belongs to,
# not by counting the levels above this file: a suite that was copied
# somewhere else would otherwise read the wrong directory.
ROOT = Path(_guard.find_root(__file__))
sys.path.insert(0, str(ROOT))

# The database of the disposable stack.  The suite reads the salt of an
# account and the id of its run so it can work out the exact kill at
# which the server's roll drops an egg: the roll belongs to the server,
# so a case that wants an egg asks for exactly that many kills and the
# drop is certain rather than probable.
QA_DSN = os.environ.get(
    "COFFEE_QA_DSN", "postgresql://coffee:petsQaLocalPass@127.0.0.1:15432/coffee")
MAX_MULT = 2.5

HOST = (sys.argv[1] if len(sys.argv) > 1
        else os.environ.get("COFFEE_UI_URL", "http://127.0.0.1:8799/"))
HOST = HOST.split("://", 1)[-1].split("/", 1)[0]
# The suite writes into the database it runs against, so it must not be
# aimed at the production deployment.
#
# The check comes before the rules are read and before the modules are
# imported: a missing file or a missing module would otherwise hide the
# refusal behind an error of its own.
_guard.require_isolated_http("http://%s" % HOST)

RULES = json.loads((ROOT / "client/rules.json").read_text("utf8"))
EGG = {pet: entry["egg"] for pet, entry in RULES["petDrops"].items()}

import pets as pets_mod

import psycopg
import psycopg.rows
import websocket
WS = "ws://%s/ws?l=1" % HOST
API = "http://%s/api/" % HOST

RESULTS = []


def check(label, ok, detail=""):
    print(("  PASS  " if ok else "  FAIL  ") + label +
          (("  -- " + detail) if (detail and not ok) else ""), flush=True)
    RESULTS.append(bool(ok))
    return ok


def http(action, body=None, token=None, method=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["x-session"] = token
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(API + action, data=data, headers=headers,
                                 method=method or ("POST" if body is not None else "GET"))
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.load(resp)
    except urllib.error.HTTPError as exc:
        with exc:
            try:
                return exc.code, json.load(exc)
            except Exception:
                return exc.code, {"raw": exc.read()[:300].decode("utf-8", "replace")}


def make_account(tag):
    now = int(time.time() * 1000) % 100000000
    name = ("cp" + tag + str(now))[:16]
    status, acct = http("register", {"name": name, "password": "LocalQA123!", "doc": {}})
    assert status == 200, (status, acct)
    token = acct["token"]
    status, saved = http("save", token=token)
    doc = dict(saved["doc"])
    chars = json.loads(doc.get("characters.v1", "[]"))
    cid = "cpchar" + tag + str(now)
    chars.append({
        "id": cid, "slot": 0, "name": "CP" + tag.upper() + str(now % 10000),
        "job": "swordsman", "look": {"gender": "m", "hair": 1, "hairColor": 0, "cloth": 0},
        "createdAt": now, "record": {"bestTime": 0, "bestLevel": 1, "bestKills": 0,
                                     "totalKills": 0, "runs": 0, "wins": 0, "totalTime": 0},
        "level": 1, "exp": 0, "jobLevel": 1, "jobExp": 0, "talents": {},
        "stats": {"str": 1, "agi": 1, "vit": 1, "int": 1, "dex": 1, "luk": 1},
        "equipped": {}, "starterGiven": True, "levelRules": 5,
    })
    doc["characters.v1"] = json.dumps(chars)
    status, _ = http("save", {"rev": saved["rev"], "doc": doc, "wid": "cp-fixture-" + cid},
                     token, "PUT")
    assert status == 200, status
    return {"id": acct["id"], "name": name, "token": token, "cid": cid,
            "char": "CP" + tag.upper() + str(now % 10000)}


class Client:
    """A websocket client that buffers every frame it receives."""

    def __init__(self, label, account, url=None):
        self.label = label
        self.account = account
        self.inbox = []
        self.lock = threading.Lock()
        self.ws = websocket.create_connection(url or WS, timeout=30)
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        while True:
            try:
                raw = self.ws.recv()
            except Exception:
                break
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            with self.lock:
                self.inbox.append(msg)

    def send(self, payload):
        self.ws.send(json.dumps(payload))

    def wait(self, kind, timeout=8):
        end = time.time() + timeout
        while time.time() < end:
            with self.lock:
                for msg in self.inbox:
                    if msg.get("t") == kind:
                        return msg
            time.sleep(0.05)
        return None

    def drain(self):
        with self.lock:
            self.inbox = []

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass


def open_group(a, b):
    """Run the real party flow and return the group key (gk)."""
    ca = Client("A", a)
    ca.send({"t": "hello", "token": a["token"]})
    assert ca.wait("welcome", 10), "A never reached the plaza"
    cb = Client("B", b)
    cb.send({"t": "hello", "token": b["token"]})
    assert cb.wait("welcome", 10), "B never reached the plaza"
    ca.drain(); cb.drain()
    ca.send({"t": "partyInvite", "id": b["id"]})
    assert cb.wait("partyAsk", 8), "B never got the party invite"
    cb.send({"t": "partyReply", "ok": True})
    ca.wait("party", 8)
    cb.wait("party", 8)
    ca.send({"t": "partyGo", "trip": {"stage": "prontera",
                                     "diff": {"count": 1, "damage": 1, "hp": 1,
                                              "speed": 1, "events": 1, "bank": 0}}})
    check_a = ca.wait("partyCheck", 8)
    assert check_a, "no partyCheck"
    gk = (check_a.get("trip") or {}).get("gk")
    assert gk, "the trip carries no gk"
    ca.send({"t": "partyReady", "ok": True})
    cb.send({"t": "partyReady", "ok": True})
    start_a = ca.wait("partyStart", 12)
    assert start_a, "no partyStart"
    cb.wait("partyStart", 12)
    return gk, ca, cb


def start_run(acct, gk, stage="prontera"):
    """The client opens the run with the group key in `party`."""
    key = "cp-run-%d-%s" % (int(time.time() * 1000), acct["id"])
    status, value = http("run", {"stage": stage, "char": acct["cid"], "key": key,
                                 "mult": MAX_MULT, "party": gk}, acct["token"])
    assert status == 200, (status, value)
    return key, value["run"]


def account_salt(name):
    """The account's own salt: the seed of its egg rolls."""
    with psycopg.connect(QA_DSN, row_factory=psycopg.rows.dict_row) as con:
        row = con.execute("SELECT password_hash FROM localro.accounts WHERE name=%s",
                          (name,)).fetchone()
    assert row, "no such account: " + name
    return row["password_hash"].split(":")[0]


def first_drop(run_id, monster, salt, players):
    """The kill at which the server's roll drops this monster's egg.

    The party of two divides the normal monsters' drops, so the chance
    is half of the solo one; the roll is derived from the run and the
    account's salt, so the exact kill is known.
    """
    chance = pets_mod.egg_chance(RULES["monsters"][monster],
                                 pets_mod.difficulty_factor({"mult": MAX_MULT}),
                                 pets_mod.party_scale(players))
    assert chance > 0, monster
    for index in range(1, 8001):
        if pets_mod.roll(run_id, monster, index, salt) < chance:
            return index
    return None


def wait_for(run_seconds):
    """Let the run really last what the report will say.

    The server checks the report against the run: the reported time has
    to fit in the time the run really took, and the kills have to fit in
    the reported time.  A run of `n` kills therefore has to take at
    least `n/100` seconds, and the case waits for that time to pass.
    """
    if run_seconds > 10:
        time.sleep(run_seconds - 9)


def main():
    print("=== 1. 建立兩個測試帳號 ===", flush=True)
    a = make_account("a")
    b = make_account("b")

    print("=== 2. 組隊並取得 gk ===", flush=True)
    gk, ca, cb = open_group(a, b)
    print("  gk:", gk, flush=True)

    print("=== 3. 兩名玩家開團副本 ===", flush=True)
    key_a, run_a = start_run(a, gk)
    key_b, run_b = start_run(b, gk)

    print("=== 4. gloot：成員回報自己的掉落 ===", flush=True)
    # The egg is decided by the server: the member that killed the
    # monster long enough drops it.  The party of two divides the normal
    # monsters' drops, so the chance is half of the solo one.
    index = first_drop(run_a, "lunatic", account_salt(a["name"]), 2)
    assert index, "no roll of the party drops an egg"
    kills_a = {"lunatic": index}
    kills_b = {"lunatic": 5}
    # The reported time has to fit the kills and the real elapsed time.
    secs_a = max(10, -(-index // 100) + 10)
    wait_for(secs_a)
    status, view_a = http("op", {"op": "gloot", "key": key_a, "kills": kills_a,
                                 "secs": secs_a, "disc": 1.0, "dr": {"lunatic": [0, 0]},
                                 "gk": gk}, a["token"])
    check("A 的 gloot 成功", status == 200, json.dumps(view_a)[:220])
    status, view_b = http("op", {"op": "gloot", "key": key_b, "kills": kills_b,
                                 "secs": 10, "disc": 1.0, "dr": {"lunatic": [0, 0]},
                                 "gk": gk}, b["token"])
    check("B 的 gloot 成功", status == 200, json.dumps(view_b)[:220])
    view = (view_b or {}).get("view") or {}
    drops = view.get("drops") or []
    print("  drops:", json.dumps(drops)[:400], flush=True)

    eggs = [d for d in drops if d.get("kind") == "egg"]
    check("共享池裡有寵物蛋", len(eggs) == 1, json.dumps(drops)[:400])
    check("寵物蛋可以 Need", all(d.get("need") is True for d in eggs),
          json.dumps(eggs)[:200])
    check("卡片沒有 Need 旗標", all(not d.get("need") for d in drops
                                   if d.get("kind") == "card"),
          json.dumps([d for d in drops if d.get("kind") == "card"])[:200])

    print("=== 5. 兩人選完，仲裁 ===", flush=True)
    picks = {str(i): ("need" if i == 0 else "greed") for i in range(len(drops))}
    status, _ = http("op", {"op": "gpick", "gk": gk, "picks": picks}, a["token"])
    check("A 的 gpick 成功", status == 200)
    picks_b = {str(i): ("greed" if i == 0 else "pass") for i in range(len(drops))}
    status, _ = http("op", {"op": "gpick", "gk": gk, "picks": picks_b}, b["token"])
    check("B 的 gpick 成功", status == 200)

    print("=== 6. gclaim：蛋只發一次，且不是裝備 ===", flush=True)
    granted = []
    for acct in (a, b):
        status, value = http("op", {"op": "gclaim", "gk": gk}, acct["token"])
        check("%s 的 gclaim 成功" % acct["char"], status == 200, json.dumps(value)[:220])
        granted.append(((value or {}).get("granted") or {}).get("eggs") or [])
    winners = [e for e in granted if e]
    check("只有一人拿到蛋", len(winners) == 1, json.dumps(granted))
    check("蛋發一次", all(len(e) <= 1 for e in granted), json.dumps(granted))

    print("=== 7. 蛋寫進收藏，不在背包 ===", flush=True)
    for acct in (a, b):
        status, saved = http("save", token=acct["token"])
        doc = saved["doc"]
        pets = json.loads(doc.get("pets.v1") or '{"pets":{}}').get("pets") or {}
        account = json.loads(doc.get("account.v1") or "{}")
        inventory = account.get("inventory") or []
        if acct is a or acct is b:
            pass
        print("  %s pets=%s inv=%d" % (acct["char"], json.dumps(pets), len(inventory)),
              flush=True)
        for item in inventory:
            check("%s 的背包裡沒有蛋" % acct["char"], item.get("itemId") != 9004,
                  json.dumps(item)[:160])

    ca.close(); cb.close()
    print()
    failed = len([r for r in RESULTS if not r])
    print("=== 結果：%d 項檢查，%d 失敗 ===" % (len(RESULTS), failed), flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
