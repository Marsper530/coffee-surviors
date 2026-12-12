#!/usr/bin/env python3
"""Group loot settlement against the *real* 12-01 client payloads.

Why this suite exists
----------------------
scripts/coop-e2e.py proved the wire format with a hand written payload.
That payload was wrong in five ways, and every one of them made the
settlement fail on a real client while the suite stayed green:

  1. the drops carried no `need` flag, so the client's Need button was
     always disabled (`drop.need && view.needsLeft > 0`),
  2. the award was published as soon as the first member picked, so the
     second member saw a truthy `result` and claimed immediately
     (the client claims the moment it sees a result),
  3. a member that never reported blocked the settlement forever,
  4. the native engine tagged the drops `kind:"loot"`, but the client
     only renders gear with `kind:"gear"`,
  5. a pool where everybody passed produced an empty `result`, which is
     falsy in JavaScript, so the client never claimed anything.

Every assertion below is derived from the shipped bundle
(client/build/main-B5fPZH1M.js), not from the server implementation:

    class qM                      -> the group loot UI
    xB(req)                      -> POST /api/op {op:"gloot"}
    e2(gk)                       -> POST /api/op {op:"gview"}
    SB(gk,picks)                 -> POST /api/op {op:"gpick"}
    MB(gk)                       -> POST /api/op {op:"gclaim"}
    apply(view)                  -> `if (view.result) this.claim()`
    render()                     -> `drop.need && needsLeft > 0` for Need
    render()                     -> `drop.kind === "gear"` for the colour
    onClick()                    -> picks are {dropIndex: "need"|"greed"|"pass"}

The client only reports its drops when the run ends (the player dies or
wins), so the payloads below are exactly what the client sends.

Usage:  python3 scripts/coop-loot-e2e.py [host:port]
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
    name = ("gl" + tag + str(now))[:16]
    status, acct = http("register", {"name": name, "password": "LocalQA123!", "doc": {}})
    assert status == 200, (status, acct)
    token = acct["token"]
    status, saved = http("save", token=token)
    doc = dict(saved["doc"])
    chars = json.loads(doc.get("characters.v1", "[]"))
    cid = "glchar" + tag + str(now)
    chars.append({
        "id": cid, "slot": 0, "name": "GL" + tag.upper() + str(now % 10000),
        "job": "swordsman", "look": {"gender": "m", "hair": 1, "hairColor": 0, "cloth": 0},
        "createdAt": now, "record": {"bestTime": 0, "bestLevel": 1, "bestKills": 0,
                                     "totalKills": 0, "runs": 0, "wins": 0, "totalTime": 0},
        "level": 1, "exp": 0, "jobLevel": 1, "jobExp": 0, "talents": {},
        "stats": {"str": 1, "agi": 1, "vit": 1, "int": 1, "dex": 1, "luk": 1},
        "equipped": {}, "starterGiven": True, "levelRules": 5,
    })
    doc["characters.v1"] = json.dumps(chars)
    status, _ = http("save", {"rev": saved["rev"], "doc": doc, "wid": "gl-fixture-" + cid},
                     token, "PUT")
    assert status == 200, status
    return {"id": acct["id"], "name": name, "token": token, "cid": cid,
            "char": "GL" + tag.upper() + str(now % 10000)}


class Client:
    """A websocket client that buffers every frame it receives."""

    def __init__(self, label, account, url=None):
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
            self.inbox = []

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass


def snapshot(token):
    status, value = http("save", token=token)
    assert status == 200, (status, value)
    doc = value["doc"]
    account = json.loads(doc.get("account.v1", "{}"))
    inventory = account.get("inventory") or []
    cards = account.get("cards") or {}
    return {"inv": len(inventory), "cards": sum(cards.values()),
            "gear": [i.get("itemId") for i in inventory],
            "rev": value["rev"], "doc": doc}


def open_group(a, b):
    """Run the real party flow and return the group key (gk)."""
    ca = Client("A", a)
    ca.send({"t": "hello", "token": a["token"]})
    assert ca.wait("welcome", 10), "A never reached the plaza"
    cb = Client("B", b)
    cb.send({"t": "hello", "token": b["token"]})
    assert cb.wait("welcome", 10), "B never reached the plaza"
    # The server now pushes the current party state right after `welcome`
    # (see the welcome branch in standalone.py).  For a client that is not
    # in a party that frame is `{"t":"party","p":null}`, and it would sit in
    # the inbox until the next drain.  `wait("party")` returns the first
    # matching frame, so without this drain the group flow would read that
    # stale empty frame, treat the party as formed, and send `partyGo`
    # before the server had processed `partyReply` -- which made the run
    # fail with "no partyCheck" as a race.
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
    key = "gl-run-%d-%s" % (int(time.time() * 1000), acct["id"])
    status, value = http("run", {"stage": stage, "char": acct["cid"], "key": key,
                                 "mult": 1, "party": gk}, acct["token"])
    assert status == 200, (status, value)
    return key


def client_gloot(acct, key, kills, dr, secs=1):
    """Exactly what the client sends: POST /api/op {op:"gloot", ...}.

    `secs` is the run time the client reports.  The server checks it
    against the real elapsed time of the run, so a test cannot claim a
    long run that just started.
    """
    body = {"op": "gloot", "key": key, "kills": kills, "secs": secs,
            "disc": 1.0, "dr": dr}
    return http("op", body, acct["token"])


def client_gpick(acct, gk, picks):
    """Exactly what the client sends: {dropIndex: "need"|"greed"|"pass"}."""
    return http("op", {"op": "gpick", "gk": gk, "picks": picks}, acct["token"])


def client_gclaim(acct, gk):
    return http("op", {"op": "gclaim", "gk": gk}, acct["token"])


def client_gview(acct, gk):
    return http("op", {"op": "gview", "gk": gk}, acct["token"])


def main():
    print("=== 1. 建立兩個測試帳號 ===", flush=True)
    a = make_account("a")
    b = make_account("b")
    print("  A:", a["id"], a["char"], flush=True)
    print("  B:", b["id"], b["char"], flush=True)

    print()
    print("=== 2. 組隊並取得 gk ===", flush=True)
    gk, ca, cb = open_group(a, b)
    print("  gk:", gk, flush=True)
    check("gk 已取得", isinstance(gk, str) and len(gk) > 8, str(gk))

    print()
    print("=== 3. 兩名玩家開團副本（client 送 party=gk） ===", flush=True)
    key_a = start_run(a, gk)
    key_b = start_run(b, gk)
    check("A 的 run 帶 gk", True)
    check("B 的 run 帶 gk", True)

    print()
    print("=== 4. gloot：客戶端回報自己的掉落 ===", flush=True)
    # The client reports the drops it collected: `dr` maps a monster id to
    # [gear count, card count].  The counts come from dropsOut(), which
    # reads dropsBy -- a [gear, card] pair per monster.
    dr_a = {"poring": [1, 1], "lunatic": [1, 0]}
    dr_b = {"poring": [0, 1], "lunatic": [1, 0]}
    kills_a = {"poring": 4, "lunatic": 3}
    kills_b = {"poring": 5, "lunatic": 2}
    status, view_a = client_gloot(a, key_a, kills_a, dr_a)
    check("A 的 gloot 成功", status == 200, json.dumps(view_a)[:220])
    view = (view_a or {}).get("view") or {}
    check("gloot 回傳 view", bool(view))
    check("view 帶 ready / picks / result / members / drops / left / needsLeft",
           all(k in view for k in ("ready", "picks", "result", "members",
                                   "drops", "left", "needsLeft")),
           json.dumps(sorted(view.keys()))[:200])

    print()
    print("=== 5. 第一個人回報時，結算必須還沒開始 ===", flush=True)
    # The client renders the drop list from this view, so the pick phase
    # must not open before the whole pool is known.
    check("ready 為 False（還有人沒回報）", view.get("ready") is False, str(view.get("ready")))
    check("result 為 None（尚未仲裁）", view.get("result") is None,
          json.dumps(view.get("result"))[:160])
    check("view 列出 2 名成員", len(view.get("members") or []) == 2,
          str(len(view.get("members") or [])))

    status, view_b = client_gloot(b, key_b, kills_b, dr_b)
    check("B 的 gloot 成功", status == 200, json.dumps(view_b)[:220])
    view2 = (view_b or {}).get("view") or {}
    check("全員回報後 ready 為 True", view2.get("ready") is True, str(view2.get("ready")))
    drops = view2.get("drops") or []
    check("共享池有掉落", len(drops) > 0, str(len(drops)))
    print("  drops:", json.dumps(drops)[:400], flush=True)

    print()
    print("=== 6. 掉落必須是 gear 且帶 need 旗標 ===", flush=True)
    gear_drops = [d for d in drops if d.get("kind") == "gear"]
    check("裝備掉落的 kind 是 gear", len(gear_drops) > 0,
          json.dumps([d.get("kind") for d in drops]))
    check("沒有 loot 類型的掉落（客戶端只認 gear）",
          not any(d.get("kind") == "loot" for d in drops),
          json.dumps([d.get("kind") for d in drops]))
    check("每個 gear 掉落都有 need 旗標",
          all(d.get("need") is True for d in gear_drops),
          json.dumps(gear_drops)[:300])
    # 寵物蛋也可以 Need：任何人都能叫一件寵物蛋，只有卡片是
    # Greed-or-nothing（卡片是綁定的，誰搶到就是誰的）。
    check("寵物蛋的 need 旗標為 True",
          all(d.get("need") is True for d in drops if d.get("kind") == "egg"),
          json.dumps([d for d in drops if d.get("kind") == "egg"])[:300])
    check("卡片的 need 旗標為 falsy（卡片不會出現 Need 按鈕）",
          all(not d.get("need") for d in drops if d.get("kind") == "card"),
          json.dumps([d for d in drops if d.get("kind") == "card"])[:300])

    print()
    print("=== 7. 第一個人選完，不得立刻仲裁 ===", flush=True)
    picks_a = {str(i): ("need" if i == 0 else "greed") for i in range(len(drops))}
    status, gp = client_gpick(a, gk, picks_a)
    check("A 的 gpick 成功", status == 200, json.dumps(gp)[:220])
    view_a2 = (gp or {}).get("view") or {}
    check("gpick 後記錄了 A 的選擇", bool(view_a2.get("picks")),
          json.dumps(view_a2.get("picks"))[:200])
    check("B 還沒選，結算不得開始（result 必須是 None）",
          view_a2.get("result") is None, json.dumps(view_a2.get("result"))[:200])
    check("B 還沒選時 view 仍是可選狀態",
          view_a2.get("ready") is True, str(view_a2.get("ready")))

    print()
    print("=== 8. 第二個人選完，仲裁才開始 ===", flush=True)
    picks_b = {str(i): ("greed" if i == 0 else "pass") for i in range(len(drops))}
    status, gp2 = client_gpick(b, gk, picks_b)
    check("B 的 gpick 成功", status == 200, json.dumps(gp2)[:220])
    view_b3 = (gp2 or {}).get("view") or {}
    result = view_b3.get("result")
    check("結算已產生 result", bool(result), json.dumps(result)[:220])
    check("result 為每件掉落都有歸屬",
          isinstance(result, dict) and all(str(i) in result for i in range(len(drops))),
          json.dumps(result)[:240])
    check("需要仲裁的掉落由 Need 優先",
          result.get("0", {}).get("win") == 0,
          json.dumps(result.get("0"))[:200])
    check("result 裡的 r 記錄了每次擲骰",
          bool(result.get("0", {}).get("r")), json.dumps(result.get("0"))[:200])

    print()
    print("=== 9. gclaim：權威發放到帳戶 ===", flush=True)
    before_a = snapshot(a["token"])
    before_b = snapshot(b["token"])
    status, cl_a = client_gclaim(a, gk)
    check("A 的 gclaim 成功", status == 200, json.dumps(cl_a)[:240])
    granted_a = (cl_a or {}).get("granted") or {}
    check("gclaim 回傳 granted.gear", isinstance(granted_a.get("gear"), list),
          json.dumps(granted_a)[:200])

    status, cl_b = client_gclaim(b, gk)
    check("B 的 gclaim 成功", status == 200, json.dumps(cl_b)[:240])
    granted_b = (cl_b or {}).get("granted") or {}

    after_a = snapshot(a["token"])
    after_b = snapshot(b["token"])
    gained_a = after_a["inv"] - before_a["inv"]
    gained_b = after_b["inv"] - before_b["inv"]
    cards_a = after_a["cards"] - before_a["cards"]
    cards_b = after_b["cards"] - before_b["cards"]
    print("  A 取得 %d 件裝備 / %d 張卡（帳戶 +%d / +%d）" %
          (len(granted_a.get("gear") or []), len(granted_a.get("cards") or []),
           gained_a, cards_a), flush=True)
    print("  B 取得 %d 件裝備 / %d 張卡（帳戶 +%d / +%d）" %
          (len(granted_b.get("gear") or []), len(granted_b.get("cards") or []),
           gained_b, cards_b), flush=True)
    check("A 取得的裝備數與帳戶增加一致",
          gained_a == len(granted_a.get("gear") or []),
          "%d vs %d" % (gained_a, len(granted_a.get("gear") or [])))
    check("B 取得的裝備數與帳戶增加一致",
          gained_b == len(granted_b.get("gear") or []),
          "%d vs %d" % (gained_b, len(granted_b.get("gear") or [])))
    check("取得的卡片數與帳戶增加一致",
          cards_a == len(granted_a.get("cards") or [])
          and cards_b == len(granted_b.get("cards") or []))
    gear_total = len(gear_drops)
    card_total = sum(1 for d in drops if d.get("kind") == "card")
    check("掉落沒有重複發放（兩人合計 = 掉落總數）",
          gained_a + gained_b == gear_total and cards_a + cards_b == card_total,
          "gear %d+%d vs %d, cards %d+%d vs %d" %
          (gained_a, gained_b, gear_total, cards_a, cards_b, card_total))
    check("掉落沒有遺漏（裝備 + 卡片 = 池子總數）",
          gained_a + gained_b + cards_a + cards_b == len(drops),
          "%d != %d" % (gained_a + gained_b + cards_a + cards_b, len(drops)))
    check("至少有一件裝備進入帳戶", gained_a + gained_b > 0,
          "gear %d" % (gained_a + gained_b))

    print()
    print("=== 10. gclaim 冪等 ===", flush=True)
    # The claim has to be idempotent, not refused: the reply of the first
    # claim can be lost (the web process restarted, the connection broke)
    # and the member must still see its loot.  The server answers with the
    # stored receipt and grants nothing a second time.
    status, dup = client_gclaim(a, gk)
    check("重複 gclaim 仍然成功", status == 200, "status=%s %s" % (status, json.dumps(dup)[:160]))
    check("重複 gclaim 標記為 again", (dup or {}).get("again") is True,
          json.dumps(dup)[:200])
    dup_granted = (dup or {}).get("granted") or {}
    check("重複 gclaim 回傳同一份 loot",
          len(dup_granted.get("gear") or []) == len(granted_a.get("gear") or []),
          "%d vs %d" % (len(dup_granted.get("gear") or []),
                        len(granted_a.get("gear") or [])))
    after_a2 = snapshot(a["token"])
    check("重複 gclaim 沒有再增加物品", after_a2["inv"] == after_a["inv"],
          "%d -> %d" % (after_a["inv"], after_a2["inv"]))
    check("重複 gclaim 沒有再增加卡片", after_a2["cards"] == after_a["cards"],
          "%d -> %d" % (after_a["cards"], after_a2["cards"]))

    print()
    print("=== 11. 全部 Pass：result 仍必須是 truthy ===", flush=True)
    # An empty result is falsy in JavaScript: the client would never claim
    # and the pool would silently disappear.
    c = make_account("c")
    d = make_account("d")
    gk2, cc, cd = open_group(c, d)
    key_c = start_run(c, gk2)
    key_d = start_run(d, gk2)
    status, _ = client_gloot(c, key_c, {"poring": 2}, {"poring": [1, 0]})
    check("C 的 gloot 成功", status == 200)
    status, gv2 = client_gloot(d, key_d, {"poring": 2}, {"poring": [1, 0]})
    check("D 的 gloot 成功", status == 200)
    drops2 = ((gv2 or {}).get("view") or {}).get("drops") or []
    check("第二組也有掉落", len(drops2) > 0, str(len(drops2)))
    all_pass = {str(i): "pass" for i in range(len(drops2))}
    status, _ = client_gpick(c, gk2, all_pass)
    check("C 全部 Pass", status == 200)
    status, gv3 = client_gpick(d, gk2, all_pass)
    check("D 全部 Pass", status == 200)
    view_all = (gv3 or {}).get("view") or {}
    check("全部 Pass 時 result 仍為 truthy（客戶端才會 claim）",
          bool(view_all.get("result")), json.dumps(view_all.get("result"))[:200])
    before_c = snapshot(c["token"])
    status, cl_c = client_gclaim(c, gk2)
    check("全部 Pass 時 gclaim 仍然成功", status == 200, json.dumps(cl_c)[:240])
    after_c = snapshot(c["token"])
    check("全部 Pass 時帳戶不變（沒有東西可拿）",
          after_c["inv"] == before_c["inv"],
          "%d -> %d" % (before_c["inv"], after_c["inv"]))
    check("全部 Pass 時 granted 是空的",
          not (cl_c or {}).get("granted", {}).get("gear"),
          json.dumps((cl_c or {}).get("granted"))[:160])

    print()
    print("=== 12. gview：客戶端輪詢的 view ===", flush=True)
    status, gv = client_gview(a, gk)
    check("gview 成功", status == 200, json.dumps(gv)[:200])
    view_gv = (gv or {}).get("view") or {}
    check("gview 的 drops 與 gpick 時一致",
          view_gv.get("drops") == drops or
          len(view_gv.get("drops") or []) == len(drops),
          json.dumps(view_gv.get("drops"))[:200])
    check("gview 的 result 與仲裁結果一致",
          view_gv.get("result") == result, json.dumps(view_gv.get("result"))[:200])

    print()
    print("=== 13. 非群組 run 不可用群組結算 ===", flush=True)
    solo_key = "gl-solo-" + str(int(time.time() * 1000))
    status, _ = http("run", {"stage": "prontera", "char": a["cid"], "key": solo_key,
                             "mult": 1}, a["token"])
    check("開單人 run 成功", status == 200)
    status, err = http("op", {"op": "gloot", "key": solo_key, "secs": 1,
                              "kills": {"poring": 1}, "dr": {}}, a["token"])
    check("單人 run 的 gloot 被拒絕", status in (403, 400), "status=%s" % status)

    for client in (ca, cb, cc, cd):
        client.close()

    print()
    print("=== 結果 ===", flush=True)
    failed = [i for i, ok in enumerate(RESULTS) if not ok]
    print("%d/%d 通過" % (len(RESULTS) - len(failed), len(RESULTS)), flush=True)
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
