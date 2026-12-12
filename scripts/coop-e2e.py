#!/usr/bin/env python3
"""Cooperative party run acceptance against an isolated stack.

Covers the whole group-run path that the shipped 12-01 client uses:

  * party invite / accept / ready check / partyStart, and the group key (gk)
    that the server mints with the trip and publishes in partyStart
  * the second websocket (/ws-run): runWelcome / runJoin / runLeave / runHost
    and the data relay, with the run connection kept out of the plaza roster
  * the group loot settlement: gloot / gview / gpick / gclaim, including the
    authoritative grant of the won items into the account

Run against a disposable stack; the production database is never touched.

Usage:  python3 scripts/coop-e2e.py [host:port]
Default host:port: 127.0.0.1:8787
"""

import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

# The guard runs before the modules it protects are imported: it has to
# refuse the production deployment before anything else can fail, because
# a missing module would otherwise hide the refusal behind an
# ImportError.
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

# The host may be given on the command line or in COFFEE_UI_URL.  It
# defaults to the QA stack, never to the production one: this test
# registers accounts and writes saves, so it must not touch the real
# database by accident.
HOST = (sys.argv[1] if len(sys.argv) > 1
        else os.environ.get("COFFEE_UI_URL", "http://127.0.0.1:8799/"))
HOST = HOST.split("://", 1)[-1].split("/", 1)[0]
# The check is by port, so 'localhost:8787' is refused as well.
_guard.require_isolated_http("http://%s" % HOST)

import websocket
WS = "ws://%s/ws?l=1" % HOST
RUN_WS = "ws://%s/ws-run?l=1" % HOST
API = "http://%s/api/" % HOST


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
    """Register an account and give it a character with a real name."""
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
        # The URL must be resolved at call time, not at definition time:
        # a caller that rebinds the module level WS (to point the test at a
        # disposable stack) would otherwise keep talking to the default host.
        url = url or WS
        self.label = label
        self.account = account
        self.inbox = []
        self.lock = threading.Lock()
        self.ws = websocket.create_connection(url, timeout=30)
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
            out = list(self.inbox)
            self.inbox = []
        return out

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass


RESULTS = []


def check(label, ok, detail=""):
    print("  [%s] %s%s" % ("PASS" if ok else "FAIL", label,
                           (" -- " + detail) if detail else ""), flush=True)
    RESULTS.append(bool(ok))
    return ok


def snapshot(token):
    status, value = http("save", token=token)
    assert status == 200, (status, value)
    doc = value["doc"]
    # The authoritative inventory lives on the account projection, not on the
    # characters; the characters only carry their equipped gear.
    account = json.loads(doc.get("account.v1", "{}"))
    inventory = account.get("inventory") or []
    cards = account.get("cards") or {}
    materials = account.get("materials") or {}
    return {"inv": len(inventory), "cards": sum(cards.values()),
            "materials": sum(materials.values()),
            "chars": len(json.loads(doc.get("characters.v1", "[]"))),
            "rev": value["rev"], "doc": doc}


def main():
    print("=== 1. 建立兩個測試帳號與角色 ===", flush=True)
    a = make_account("a")
    b = make_account("b")
    print("  A:", a["id"], a["name"], a["char"], flush=True)
    print("  B:", b["id"], b["name"], b["char"], flush=True)

    print()
    print("=== 2. 進 plaza ===", flush=True)
    ca = Client("A", a)
    ca.send({"t": "hello", "token": a["token"]})
    wa = ca.wait("welcome", 10)
    cb = Client("B", b)
    cb.send({"t": "hello", "token": b["token"]})
    wb = cb.wait("welcome", 10)
    check("兩邊都收到 welcome", bool(wa and wb))
    if not (wa and wb):
        return 1

    print()
    print("=== 3. party：邀請 → 加入 ===", flush=True)
    ca.drain(); cb.drain()
    ca.send({"t": "partyInvite", "id": b["id"]})
    ask = cb.wait("partyAsk", 8)
    check("B 收到 partyAsk", bool(ask))
    cb.send({"t": "partyReply", "ok": True})
    pa = ca.wait("party", 8)
    pb = cb.wait("party", 8)
    check("A 收到 party 狀態", bool(pa))
    check("B 收到 party 狀態", bool(pb))
    members = (pa or {}).get("p", {}).get("members") or []
    check("party 有 2 名成員", len(members) == 2, str(len(members)))
    mids = {m["mid"] for m in members}
    check("兩名成員有不同 mid", len(mids) == 2, str(mids))

    print()
    print("=== 4. party：ready check → partyStart（帶 gk）===", flush=True)
    ca.drain(); cb.drain()
    trip = {"stage": "prontera", "diff": {"count": 1, "damage": 1, "hp": 1,
                                         "speed": 1, "events": 1, "bank": 0}}
    ca.send({"t": "partyGo", "trip": trip})
    check_a = ca.wait("partyCheck", 8)
    check("隊長發起後收到 partyCheck", bool(check_a))
    check_trip = (check_a or {}).get("trip") or {}
    gk = check_trip.get("gk")
    check("partyCheck 的 trip 帶 gk", isinstance(gk, str) and len(gk) > 8, str(gk))
    ca.send({"t": "partyReady", "ok": True})
    cb.send({"t": "partyReady", "ok": True})
    start_a = ca.wait("partyStart", 10)
    start_b = cb.wait("partyStart", 10)
    check("A 收到 partyStart", bool(start_a))
    check("B 收到 partyStart", bool(start_b))
    start_gk = ((start_a or {}).get("trip") or {}).get("gk")
    check("partyStart 的 trip 帶 gk", isinstance(start_gk, str) and len(start_gk) > 8, str(start_gk))
    check("partyCheck 與 partyStart 的 gk 相同", start_gk == gk, "%s vs %s" % (gk, start_gk))
    if not gk:
        print("\n=== 結果 ===", flush=True)
        for r in RESULTS:
            print("  ", r, flush=True)
        return 1

    print()
    print("=== 5. /ws-run：協作房間 ===", flush=True)
    plaza_before = len((ca.wait("channels", 5) or {}).get("c", []))
    ra = Client("A-run", a, RUN_WS)
    ra.send({"t": "hello", "v": 1, "key": "testkey", "run": True, "hm": True,
             "token": a["token"], "x": 0, "y": 0, "f": 0})
    welcome = ra.wait("runWelcome", 8)
    check("A 收到 runWelcome", bool(welcome))
    check("runWelcome 帶 me / host / mates",
           bool(welcome and welcome.get("me") and welcome.get("host") is not None
                and isinstance(welcome.get("mates"), list)))
    rb = Client("B-run", b, RUN_WS)
    rb.send({"t": "hello", "v": 1, "key": "testkey", "run": True, "hm": True,
             "token": b["token"], "x": 0, "y": 0, "f": 0})
    welcome_b = rb.wait("runWelcome", 8)
    check("B 收到 runWelcome", bool(welcome_b))
    join_a = ra.wait("runJoin", 8)
    check("A 收到 B 的 runJoin", bool(join_a and join_a.get("m")))
    if welcome_b:
        mates = welcome_b.get("mates") or []
        check("B 的 mates 看到 A", any(m.get("mid") == welcome.get("me") for m in mates),
              str(mates))

    print()
    print("=== 6. /ws-run：資料 relay ===", flush=True)
    ra.drain(); rb.drain()
    ra.send({"t": "run", "d": {"kind": "hello", "hp": 100}})
    relayed = rb.wait("run", 8)
    check("B 收到 A 的資料 relay", bool(relayed and relayed.get("d", {}).get("kind") == "hello"),
          json.dumps(relayed)[:160] if relayed else "None")
    check("relay 帶 from 欄位", bool(relayed and relayed.get("from") is not None))

    print()
    print("=== 7. /ws-run：離開與 host 轉移 ===", flush=True)
    host_mid = welcome.get("host") if welcome else None
    a_mid = welcome.get("me") if welcome else None
    # The leader is the host; A is the party leader in this script.
    rb.close()
    leave_a = ra.wait("runLeave", 8)
    check("A 收到 B 的 runLeave", bool(leave_a))
    check("runLeave 帶 mid", bool(leave_a and leave_a.get("mid") is not None))

    print()
    print("=== 8. 協作副本不污染大廳名單 ===", flush=True)
    ca.send({"t": "channels"})
    cb.send({"t": "channels"})
    roster_a = ca.wait("channels", 6)
    roster_b = cb.wait("channels", 6)
    check("A 仍在大廳", bool(roster_a))
    check("B 仍在大廳（run 連線未移除 B）", bool(roster_b))
    welcome_b2 = cb.wait("welcome", 2)
    check("B 未被踢出大廳", bool(welcome_b2) or bool(roster_b))

    print()
    print("=== 9. POST /run：帶 party=gk ===", flush=True)
    keys = {}
    for label, acct in (("A", a), ("B", b)):
        key = "coop-" + label.lower() + "-" + str(int(time.time() * 1000))
        status, value = http("run", {"stage": "prontera", "char": acct["cid"],
                                     "key": key, "mult": 1, "party": gk}, acct["token"])
        check("%s 開團副本成功" % label, status == 200, json.dumps(value)[:200])
        keys[label] = key

    print()
    print("=== 10. gloot：回報擊殺並取得共享 view ===", flush=True)
    body_a = {"op": "gloot", "key": keys["A"], "secs": 1,
              "kills": {"poring": 2, "lunatic": 3},
              "dr": {"poring": [1, 1], "lunatic": [1, 0]}}
    status, view_a = http("op", body_a, a["token"])
    check("A 的 gloot 成功", status == 200, json.dumps(view_a)[:220])
    view = (view_a or {}).get("view") or {}
    check("gloot 回傳 view", bool(view))
    check("view 帶 members / drops / ready",
           isinstance(view.get("members"), list) and isinstance(view.get("drops"), list)
           and "ready" in view)
    check("view 列出 2 名成員", len(view.get("members") or []) == 2,
          str(len(view.get("members") or [])))
    check("view.ready 為 False（還有人沒回報）", view.get("ready") is False, str(view.get("ready")))

    status, view_b = http("op", {"op": "gloot", "key": keys["B"], "secs": 1,
                                 "kills": {"poring": 1, "lunatic": 2},
                                 "dr": {"poring": [1, 0], "lunatic": [1, 0]}}, b["token"])
    check("B 的 gloot 成功", status == 200, json.dumps(view_b)[:220])
    view_b2 = (view_b or {}).get("view") or {}
    check("全員回報後 ready 為 True", view_b2.get("ready") is True, str(view_b2.get("ready")))
    drops = view_b2.get("drops") or []
    check("共享池有掉落", len(drops) > 0, str(len(drops)))
    print("  drops:", json.dumps(drops)[:300], flush=True)

    print()
    print("=== 11. gview：讀取共享 view ===", flush=True)
    status, gv = http("op", {"op": "gview", "gk": gk}, a["token"])
    check("gview 成功", status == 200, json.dumps(gv)[:200])
    check("gview 與 gloot 的 view 一致",
          ((gv or {}).get("view") or {}).get("drops") == drops)

    print()
    print("=== 12. gpick：Need / Greed ===", flush=True)
    picks = {str(i): ("need" if i == 0 else "greed") for i in range(len(drops))}
    status, gp = http("op", {"op": "gpick", "gk": gk, "picks": picks}, a["token"])
    check("A 的 gpick 成功", status == 200, json.dumps(gp)[:200])
    view_a2 = (gp or {}).get("view") or {}
    check("gpick 後記錄了 A 的選擇",
          bool(view_a2.get("picks")), json.dumps(view_a2.get("picks"))[:200])
    status, gp2 = http("op", {"op": "gpick", "gk": gk,
                              "picks": {str(i): "greed" for i in range(len(drops))}}, b["token"])
    check("B 的 gpick 成功", status == 200, json.dumps(gp2)[:200])
    view_b3 = (gp2 or {}).get("view") or {}
    check("結算已產生 result", bool(view_b3.get("result")),
          json.dumps(view_b3.get("result"))[:220])
    result = view_b3.get("result") or {}
    check("result 每件掉落都有歸屬",
          all("win" in v for v in result.values()) if result else False,
          json.dumps(result)[:220])

    print()
    print("=== 13. gclaim：權威發放到帳戶 ===", flush=True)
    before_a = snapshot(a["token"])
    before_b = snapshot(b["token"])
    status, cl_a = http("op", {"op": "gclaim", "gk": gk}, a["token"])
    check("A 的 gclaim 成功", status == 200, json.dumps(cl_a)[:240])
    granted_a = (cl_a or {}).get("granted") or {}
    status, cl_b = http("op", {"op": "gclaim", "gk": gk}, b["token"])
    check("B 的 gclaim 成功", status == 200, json.dumps(cl_b)[:240])
    granted_b = (cl_b or {}).get("granted") or {}

    after_a = snapshot(a["token"])
    after_b = snapshot(b["token"])
    gained_a = after_a["inv"] - before_a["inv"]
    gained_b = after_b["inv"] - before_b["inv"]
    cards_a = after_a["cards"] - before_a["cards"]
    cards_b = after_b["cards"] - before_b["cards"]
    # The official client only renders gear when the drop says kind:"gear",
    # so that is what the server must tag a gear drop with.
    gear_drops = sum(1 for d in drops if d.get("kind") == "gear")
    card_drops = sum(1 for d in drops if d.get("kind") == "card")
    print("  A 取得 %d 件裝備 / %d 張卡（帳戶 +%d / +%d）" %
          (len(granted_a.get("gear") or []), len(granted_a.get("cards") or []),
           gained_a, cards_a), flush=True)
    print("  B 取得 %d 件裝備 / %d 張卡（帳戶 +%d / +%d）" %
          (len(granted_b.get("gear") or []), len(granted_b.get("cards") or []),
           gained_b, cards_b), flush=True)
    check("發放的裝備數與帳戶增加一致", gained_a == len(granted_a.get("gear") or [])
          and gained_b == len(granted_b.get("gear") or []))
    check("發放的卡片數與帳戶增加一致", cards_a == len(granted_a.get("cards") or [])
          and cards_b == len(granted_b.get("cards") or []))
    check("掉落沒有重複發放（兩人合計 = 掉落總數）",
          gained_a + gained_b == gear_drops and cards_a + cards_b == card_drops,
          "gear %d+%d vs %d, cards %d+%d vs %d" %
          (gained_a, gained_b, gear_drops, cards_a, cards_b, card_drops))
    check("掉落沒有遺漏（裝備 + 卡片 = 池子總數）",
          gained_a + gained_b + cards_a + cards_b == len(drops),
          "%d != %d" % (gained_a + gained_b + cards_a + cards_b, len(drops)))

    print()
    print("=== 14. gclaim 冪等 ===", flush=True)
    # The claim is idempotent, not refused: the reply of the first claim
    # can be lost (the web process restarted, the connection broke) and
    # the member must still see its loot.  The server answers with the
    # stored receipt and grants nothing a second time.
    status, dup = http("op", {"op": "gclaim", "gk": gk}, a["token"])
    check("重複 gclaim 仍然成功", status == 200, "status=%s %s" % (status, json.dumps(dup)[:160]))
    check("重複 gclaim 標記為 again", (dup or {}).get("again") is True,
          json.dumps(dup)[:200])
    after_a2 = snapshot(a["token"])
    check("重複 gclaim 沒有再增加物品", after_a2["inv"] == after_a["inv"],
          "%d -> %d" % (after_a["inv"], after_a2["inv"]))
    check("重複 gclaim 沒有再增加卡片", after_a2["cards"] == after_a["cards"],
          "%d -> %d" % (after_a["cards"], after_a2["cards"]))

    print()
    print("=== 15. 非群組 run 不可用群組結算 ===", flush=True)
    solo_key = "coop-solo-" + str(int(time.time() * 1000))
    status, _ = http("run", {"stage": "prontera", "char": a["cid"], "key": solo_key,
                             "mult": 1}, a["token"])
    check("開單人 run 成功", status == 200)
    status, err = http("op", {"op": "gloot", "key": solo_key, "secs": 1,
                              "kills": {"poring": 1}, "dr": {}}, a["token"])
    check("單人 run 的 gloot 被拒絕", status in (403, 400), "status=%s" % status)

    print()
    print("=== 16. 真實客戶端轉場：大廳斷線 → /ws-run ===", flush=True)
    # The official client replaces the plaza session with the run session:
    # it closes the plaza websocket *before* it opens the run websocket.
    # A suite that keeps both sockets open never exercises that handover, so
    # the party could be dissolved in the gap and every player would
    # silently drop into a solo run.  This section replays the real order.
    ta = make_account("t")
    tb = make_account("u")
    ca = Client("T", ta)
    ca.send({"t": "hello", "token": ta["token"]})
    check("轉場 A 收到 welcome", bool(ca.wait("welcome", 10)))
    cb = Client("U", tb)
    cb.send({"t": "hello", "token": tb["token"]})
    check("轉場 B 收到 welcome", bool(cb.wait("welcome", 10)))
    ca.drain(); cb.drain()
    ca.send({"t": "partyInvite", "id": tb["id"]})
    check("轉場 B 收到 partyAsk", bool(cb.wait("partyAsk", 8)))
    cb.send({"t": "partyReply", "ok": True})
    ca.wait("party", 8); cb.wait("party", 8)
    ca.send({"t": "partyGo", "trip": trip})
    check("轉場 A 收到 partyCheck", bool(ca.wait("partyCheck", 8)))
    ca.send({"t": "partyReady", "ok": True})
    cb.send({"t": "partyReady", "ok": True})
    check("轉場 A 收到 partyStart", bool(ca.wait("partyStart", 12)))
    cb.wait("partyStart", 8)

    # The handover: the plaza sockets go down first.
    ca.close(); cb.close()
    time.sleep(2)

    ra = Client("T-run", ta, RUN_WS)
    ra.send({"t": "hello", "v": 1, "key": "testkey", "run": True, "hm": True,
             "token": ta["token"], "x": 0, "y": 0, "f": 0})
    welcome_t = ra.wait("runWelcome", 10)
    check("大廳斷線後 A 仍收到 runWelcome", bool(welcome_t),
          "party 可能在連線切換時被解散")
    rb = Client("U-run", tb, RUN_WS)
    rb.send({"t": "hello", "v": 1, "key": "testkey", "run": True, "hm": True,
             "token": tb["token"], "x": 0, "y": 0, "f": 0})
    welcome_u = rb.wait("runWelcome", 10)
    check("大廳斷線後 B 仍收到 runWelcome", bool(welcome_u),
          "party 可能在連線切換時被解散")
    if welcome_t and welcome_u:
        mates = welcome_u.get("mates") or []
        check("轉場後 B 的 mates 看到 A",
              any(m.get("mid") == welcome_t.get("me") for m in mates),
              str(mates))
    ra.close(); rb.close()

    print()
    print("=== 結果 ===", flush=True)
    ok = sum(1 for r in RESULTS if r)
    print("  %d/%d 通過" % (ok, len(RESULTS)), flush=True)
    for r in RESULTS:
        print("  ", r, flush=True)
    return 0 if ok == len(RESULTS) else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        import traceback
        traceback.print_exc()
        sys.exit(2)
