#!/usr/bin/env python3
"""A cooperative settlement that survives a restart of the web process.

Why this suite exists
----------------------
On 2026-12-12 a four player party run was settled while the production
web container was being rebuilt.  The group loot session lived only in
the memory of the web process, so the restart threw the shared drop
pool away.  The four players were left on a settlement that could never
finish: the client waits for a `result` that the server no longer knows
how to produce, and the game screen hangs on "Repartiendo el botín".

This suite proves the three things that fix it:

  1. the settlement is written down on every step, so a restart of the
     web process does not lose it,
  2. the members can still pick and claim after the restart,
  3. the loot is granted exactly once: a repeated claim answers with
     the same receipt and adds nothing to the account.

It also proves the pending hand-out: a member that never comes back for
its share is granted by the server after the claim grace, and the client
is told about it the next time it saves.

The suite restarts the web container of the QA stack, so it must never
run against the production deployment: the guard refuses the production
port and the production Compose project.

Usage:
    COMPOSE_PROJECT_NAME=coffee-survivors-qa \
    COFFEE_ISOLATED_TEST=1 \
    python3 scripts/coop-restart-recovery-e2e.py [host:port]
Default host:port: 127.0.0.1:8799
"""

import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request


def _load_guard(suite_file):
    import importlib.util
    here = os.path.dirname(os.path.abspath(suite_file))
    for candidate in (here, os.path.dirname(here),
                      os.path.dirname(os.path.dirname(here))):
        path = os.path.join(candidate, 'qa-guard.py')
        if os.path.isfile(path):
            spec = importlib.util.spec_from_file_location('qa_guard', path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    raise RuntimeError(
        "qa-guard.py is not next to this suite.  A suite has to be run "
        "from the repository's scripts/ directory.")
_guard = _load_guard(__file__)

HOST = (sys.argv[1] if len(sys.argv) > 1
        else os.environ.get("COFFEE_UI_URL", "http://127.0.0.1:8799/"))
HOST = HOST.split("://", 1)[-1].split("/", 1)[0]
_guard.require_isolated_http("http://%s" % HOST)
# The suite restarts the web container, so it must know which Compose
# project it may touch.  The production project is refused.
PROJECT = _guard.require_isolated_compose()

import websocket
WS = "ws://%s/ws?l=1" % HOST
API = "http://%s/api/" % HOST

RESULTS = []
FAILURES = []


def check(label, ok, detail=""):
    print(("  PASS  " if ok else "  FAIL  ") + label +
          (("  -- " + detail) if (detail and not ok) else ""), flush=True)
    RESULTS.append(bool(ok))
    if not ok:
        FAILURES.append(label)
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
    name = ("rr" + tag + str(now))[:16]
    status, acct = http("register", {"name": name, "password": "LocalQA123!", "doc": {}})
    assert status == 200, (status, acct)
    token = acct["token"]
    status, saved = http("save", token=token)
    doc = dict(saved["doc"])
    chars = json.loads(doc.get("characters.v1", "[]"))
    cid = "rrchar" + tag + str(now)
    chars.append({
        "id": cid, "slot": 0, "name": "RR" + tag.upper() + str(now % 10000),
        "job": "swordsman", "look": {"gender": "m", "hair": 1, "hairColor": 0, "cloth": 0},
        "createdAt": now, "record": {"bestTime": 0, "bestLevel": 1, "bestKills": 0,
                                     "totalKills": 0, "runs": 0, "wins": 0, "totalTime": 0},
        "level": 1, "exp": 0, "jobLevel": 1, "jobExp": 0, "talents": {},
        "stats": {"str": 1, "agi": 1, "vit": 1, "int": 1, "dex": 1, "luk": 1},
        "equipped": {}, "starterGiven": True, "levelRules": 5,
    })
    doc["characters.v1"] = json.dumps(chars)
    status, _ = http("save", {"rev": saved["rev"], "doc": doc, "wid": "rr-fixture-" + cid},
                     token, "PUT")
    assert status == 200, status
    return {"id": acct["id"], "name": name, "token": token, "cid": cid}


class Client:
    """A websocket client that buffers every frame it receives."""

    def __init__(self, label, account):
        self.label = label
        self.account = account
        self.inbox = []
        self.lock = threading.Lock()
        self.ws = websocket.create_connection(WS, timeout=30)
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        while True:
            try:
                raw = self.ws.recv()
            except Exception:
                return
            try:
                frame = json.loads(raw)
            except ValueError:
                continue
            with self.lock:
                self.inbox.append(frame)

    def send(self, payload):
        self.ws.send(json.dumps(payload))

    def drain(self):
        with self.lock:
            self.inbox = []

    def wait(self, kind, timeout=10):
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self.lock:
                for frame in list(self.inbox):
                    if frame.get("t") == kind:
                        return frame
            time.sleep(0.05)
        return None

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
    ca.drain()
    cb.drain()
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
    assert ca.wait("partyStart", 12), "no partyStart"
    cb.wait("partyStart", 12)
    return gk, ca, cb


def start_run(acct, gk, stage="prontera"):
    key = "rr-run-%d-%s" % (int(time.time() * 1000), acct["id"])
    status, value = http("run", {"stage": stage, "char": acct["cid"], "key": key,
                                 "mult": 1, "party": gk}, acct["token"])
    assert status == 200, (status, value)
    return key


def client_gloot(acct, key, kills, dr, secs=1):
    body = {"op": "gloot", "key": key, "kills": kills, "secs": secs,
            "disc": 1.0, "dr": dr}
    return http("op", body, acct["token"])


def client_gpick(acct, gk, picks):
    return http("op", {"op": "gpick", "gk": gk, "picks": picks}, acct["token"])


def client_gclaim(acct, gk):
    return http("op", {"op": "gclaim", "gk": gk}, acct["token"])


def client_gview(acct, gk):
    return http("op", {"op": "gview", "gk": gk}, acct["token"])


def snapshot(token):
    status, value = http("save", token=token)
    assert status == 200, (status, value)
    doc = value["doc"]
    account = json.loads(doc.get("account.v1", "{}"))
    inventory = account.get("inventory") or []
    cards = account.get("cards") or {}
    return {"inv": len(inventory), "cards": sum(cards.values()),
            "gear": [i.get("itemId") for i in inventory],
            "rev": value["rev"], "doc": doc,
            "pending": value.get("pending") or []}


def compose(*args):
    env = dict(os.environ)
    env["COMPOSE_PROJECT_NAME"] = PROJECT
    return subprocess.run(["docker", "compose", "-f", "compose.qa.yaml"] + list(args),
                          cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          env=env, capture_output=True, text=True)


def restart_web():
    """Restart the web container of the QA stack.

    This is the accident: the web process goes away in the middle of a
    settlement.  The settlement has to survive it.
    """
    result = compose("restart", "web")
    if result.returncode != 0:
        print("  compose restart failed:", result.stdout[-800:], result.stderr[-800:],
              flush=True)
    return result.returncode == 0


def wait_for_health(timeout=90):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            status, value = http("health")
            if status == 200 and value.get("ok"):
                return True
        except Exception:
            pass
        time.sleep(1)
    return False


def group_sessions_settling():
    """The group keys of the settlements that are still open."""
    result = subprocess.run(
        ["docker", "exec", "%s-db-1" % PROJECT, "psql", "-U", "coffee", "-d", "coffee",
         "-tAc", "SELECT gk FROM localro.group_sessions WHERE settling;"],
        capture_output=True, text=True)
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def group_sessions_count():
    return len(group_sessions_settling())


def main():
    print("=== 1. 建立兩個測試帳號 ===", flush=True)
    a = make_account("a")
    b = make_account("b")
    print("  A:", a["id"], " B:", b["id"], flush=True)

    print()
    print("=== 2. 組隊、報掉落、選完（結算已產生 result，但還沒有人 claim）===", flush=True)
    gk, ca, cb = open_group(a, b)
    key_a = start_run(a, gk)
    key_b = start_run(b, gk)
    dr_a = {"poring": [1, 1], "lunatic": [1, 0]}
    dr_b = {"poring": [0, 1], "lunatic": [1, 0]}
    status, gloot_a = client_gloot(a, key_a, {"poring": 4, "lunatic": 3}, dr_a)
    check("A 的 gloot 成功", status == 200, json.dumps(gloot_a)[:200])
    status, gloot_b = client_gloot(b, key_b, {"poring": 5, "lunatic": 2}, dr_b)
    check("B 的 gloot 成功", status == 200, json.dumps(gloot_b)[:200])
    view = (gloot_b or {}).get("view") or {}
    drops = view.get("drops") or []
    check("共享池有掉落", len(drops) > 0, str(len(drops)))

    picks = {str(i): ("need" if i == 0 else "greed") for i in range(len(drops))}
    status, gp = client_gpick(a, gk, picks)
    check("A 的 gpick 成功", status == 200, json.dumps(gp)[:200])
    status, gp2 = client_gpick(b, gk, picks)
    check("B 的 gpick 成功", status == 200, json.dumps(gp2)[:200])
    view = (gp2 or {}).get("view") or {}
    check("仲裁已完成（result 存在）", bool(view.get("result")),
          json.dumps(view.get("result"))[:200])

    print()
    print("=== 3. 結算已寫進資料庫 ===", flush=True)
    count = group_sessions_count()
    check("group_sessions 有一筆未完成的結算", count >= 1, str(count))

    before_a = snapshot(a["token"])
    before_b = snapshot(b["token"])

    print()
    print("=== 4. 結算中重啟 web（就是這次事故）===", flush=True)
    ok = restart_web()
    check("web 容器已重啟", ok)
    check("web 重新上線", wait_for_health(), "health did not come back")

    print()
    print("=== 5. 重啟後結算還在 ===", flush=True)
    status, gv = client_gview(a, gk)
    check("gview 仍然成功", status == 200, "status=%s %s" % (status, json.dumps(gv)[:200]))
    view = (gv or {}).get("view") or {}
    check("共享池沒有遺失", len(view.get("drops") or []) == len(drops),
          "%d vs %d" % (len(view.get("drops") or []), len(drops)))
    check("仲裁結果沒有遺失", bool(view.get("result")),
          json.dumps(view.get("result"))[:200])
    check("成員名單沒有遺失", len(view.get("members") or []) == 2,
          str(len(view.get("members") or [])))

    print()
    print("=== 6. 重啟後照樣可以領 ===", flush=True)
    status, cl_a = client_gclaim(a, gk)
    check("A 的 gclaim 成功", status == 200, "status=%s %s" % (status, json.dumps(cl_a)[:240]))
    granted_a = (cl_a or {}).get("granted") or {}
    status, cl_b = client_gclaim(b, gk)
    check("B 的 gclaim 成功", status == 200, "status=%s %s" % (status, json.dumps(cl_b)[:240]))
    granted_b = (cl_b or {}).get("granted") or {}

    after_a = snapshot(a["token"])
    after_b = snapshot(b["token"])
    gained_a = after_a["inv"] - before_a["inv"]
    gained_b = after_b["inv"] - before_b["inv"]
    cards_a = after_a["cards"] - before_a["cards"]
    cards_b = after_b["cards"] - before_b["cards"]
    print("  A +%d 件裝備 / +%d 張卡；B +%d 件裝備 / +%d 張卡（池子 %d 件）" %
          (gained_a, cards_a, gained_b, cards_b, len(drops)), flush=True)
    gear_total = sum(1 for d in drops if d.get("kind") == "gear")
    card_total = sum(1 for d in drops if d.get("kind") == "card")
    # The pool holds gear and cards: the cards go into the album, not
    # into the inventory, so both have to be counted.
    check("掉落沒有遺漏（裝備 + 卡片 = 池子總數）",
          gained_a + gained_b + cards_a + cards_b == len(drops),
          "%d+%d+%d+%d vs %d" % (gained_a, gained_b, cards_a, cards_b, len(drops)))
    check("裝備沒有遺漏", gained_a + gained_b == gear_total,
          "%d vs %d" % (gained_a + gained_b, gear_total))
    check("卡片沒有遺漏", cards_a + cards_b == card_total,
          "%d vs %d" % (cards_a + cards_b, card_total))
    check("發放數與 granted 一致",
          gained_a == len(granted_a.get("gear") or [])
          and gained_b == len(granted_b.get("gear") or []),
          "%d/%d vs %d/%d" % (gained_a, gained_b,
                              len(granted_a.get("gear") or []),
                              len(granted_b.get("gear") or [])))

    print()
    print("=== 7. 只入帳一次 ===", flush=True)
    status, dup = client_gclaim(a, gk)
    check("重複 gclaim 仍然成功", status == 200,
          "status=%s %s" % (status, json.dumps(dup)[:200]))
    check("重複 gclaim 標記為 again", (dup or {}).get("again") is True,
          json.dumps(dup)[:200])
    after_a2 = snapshot(a["token"])
    check("重複 gclaim 沒有再增加物品", after_a2["inv"] == after_a["inv"],
          "%d -> %d" % (after_a["inv"], after_a2["inv"]))
    check("重複 gclaim 沒有再增加卡片", after_a2["cards"] == after_a["cards"],
          "%d -> %d" % (after_a["cards"], after_a2["cards"]))

    print()
    print("=== 8. 再重啟一次，冪等性仍然成立 ===", flush=True)
    check("web 容器已重啟", restart_web())
    check("web 重新上線", wait_for_health())
    status, dup2 = client_gclaim(a, gk)
    check("重啟後重複 gclaim 仍然成功", status == 200,
          "status=%s %s" % (status, json.dumps(dup2)[:200]))
    after_a3 = snapshot(a["token"])
    check("重啟後重複 gclaim 沒有再增加物品", after_a3["inv"] == after_a["inv"],
          "%d -> %d" % (after_a["inv"], after_a3["inv"]))

    print()
    print("=== 9. 結算完成後不再阻塞部署閘門 ===", flush=True)
    # Every member claimed, so the settlement is over and the deployment
    # gate must not wait for it any more.  Only this trip is looked at:
    # another trip of an earlier suite may still be open, and that is
    # not what this assertion is about.
    settling = group_sessions_settling()
    check("這一組的結算已經結束", gk not in settling, str(sorted(settling)))

    print()
    print("=== 10. 沒來領的人由伺服器補送 ===", flush=True)
    # A third member reports and never comes back for its share: the
    # server grants it after the claim grace and the client is told about
    # it the next time it saves.
    c = make_account("c")
    d = make_account("d")
    gk2, cc, cd = open_group(c, d)
    key_c = start_run(c, gk2)
    key_d = start_run(d, gk2)
    status, _ = client_gloot(c, key_c, {"poring": 4}, {"poring": [1, 0]})
    check("C 的 gloot 成功", status == 200)
    status, gv2 = client_gloot(d, key_d, {"poring": 4}, {"poring": [1, 0]})
    check("D 的 gloot 成功", status == 200)
    drops2 = ((gv2 or {}).get("view") or {}).get("drops") or []
    check("第二組也有掉落", len(drops2) > 0, str(len(drops2)))
    # C needs and D greed: the need wins the arbitration, so C really
    # has a share that the server has to hand out.
    # The client offers at most two Need buttons, and the server turns
    # the extra needs into greed, so only the first two drops are needed.
    picks_c = {str(i): ("need" if i < 2 else "greed") for i in range(len(drops2))}
    picks_d = {str(i): "greed" for i in range(len(drops2))}
    status, _ = client_gpick(c, gk2, picks_c)
    check("C 的 gpick 成功", status == 200)
    status, gp2b = client_gpick(d, gk2, picks_d)
    check("D 的 gpick 成功", status == 200)
    view2b = (gp2b or {}).get("view") or {}
    wins_c = sum(1 for r in (view2b.get("result") or {}).values()
                 if r.get("win") == 0)
    check("C 贏得了仲裁", wins_c > 0, json.dumps(view2b.get("result"))[:200])

    before_c = snapshot(c["token"])
    print("  等待伺服器補送（claim grace 由 COFFEE_GROUP_CLAIM_GRACE 決定）…", flush=True)
    deadline = time.time() + 180
    pending = []
    granted_pending = False
    while time.time() < deadline:
        time.sleep(5)
        snap = snapshot(c["token"])
        pending = snap["pending"] or []
        if snap["inv"] > before_c["inv"]:
            granted_pending = True
            break
    check("沒來領的成員由伺服器補送", granted_pending,
          "inv %d -> %d" % (before_c["inv"], snapshot(c["token"])["inv"]))
    check("補送通知出現在 pending", bool(pending), json.dumps(pending)[:240])
    if pending:
        granted = pending[0].get("granted") or {}
        check("pending 帶著那份 loot", bool(granted.get("gear")),
              json.dumps(pending)[:240])
        check("pending 的 loot 與帳戶一致",
              len(granted.get("gear") or []) ==
              snapshot(c["token"])["inv"] - before_c["inv"],
              "%d vs %d" % (len(granted.get("gear") or []),
                            snapshot(c["token"])["inv"] - before_c["inv"]))

    print()
    print("=== 11. pending 只通知一次 ===", flush=True)
    snap = snapshot(c["token"])
    check("pending 不會重複通知", not (snap["pending"] or []),
          json.dumps(snap["pending"])[:240])

    print()
    print("=== 結果 ===")
    print("%d/%d 通過" % (sum(RESULTS), len(RESULTS)), flush=True)
    if FAILURES:
        print("失敗：", "；".join(FAILURES), flush=True)
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
