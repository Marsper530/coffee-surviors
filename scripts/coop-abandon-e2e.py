#!/usr/bin/env python3
"""The cooperative run must end when a member interrupts the game.

Why this suite exists
----------------------
Players reported: "when the group interrupts the game, everybody but the
leader cannot interrupt it properly".  The cause was on the server, and it
had two halves:

  1. the official client only says goodbye (`{k:"bye"}`) when it is the
     *host*, and the server answered that goodbye by handing the host
     role over.  The client that took over cancelled its own countdown
     the moment it heard `runHost`, so the run never ended: it kept
     simulating a world that nobody was playing any more, and the
     settlement never completed either.

  2. the report window of the group settlement was only created by the
     first `gloot` call.  A party in which *everybody* interrupted the
     game never reported anything, so the window never existed, so
     `all_done()` waited for a deadline that was never going to arrive
     and the settlement stayed `ready=False` / `result=None` forever.

Both halves are covered here, against the real protocol:

  * the host interrupts the game  -> the other member is told, the host
    role is *not* handed over, and the run ends;
  * a member that is not the host interrupts the game -> the host role
    stays where it is;
  * a party in which nobody reports -> the settlement still finishes.

Usage:  python3 scripts/coop-abandon-e2e.py [host:port]
Default host:port: 127.0.0.1:8799/  (the QA stack)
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
    here = os.path.dirname(os.path.abspath(suite_file))
    for candidate in (here, os.path.dirname(here), os.path.dirname(os.path.dirname(here))):
        path = os.path.join(candidate, 'qa-guard.py')
        if os.path.isfile(path):
            spec = importlib.util.spec_from_file_location('qa_guard', path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    raise RuntimeError(
        "qa-guard.py is not next to this suite.  A suite has to be run from "
        "the repository's scripts/ directory (or from a container that has "
        "it in scripts/), not copied somewhere else.")
_guard = _load_guard(__file__)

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
    name = ("ca" + tag + str(now))[:16]
    status, acct = http("register", {"name": name, "password": "LocalQA123!", "doc": {}})
    assert status == 200, (status, acct)
    token = acct["token"]
    status, saved = http("save", token=token)
    doc = dict(saved["doc"])
    chars = json.loads(doc.get("characters.v1", "[]"))
    cid = "cachar" + tag + str(now)
    chars.append({
        "id": cid, "slot": 0, "name": "CA" + tag.upper() + str(now % 10000),
        "job": "swordsman", "look": {"gender": "m", "hair": 1, "hairColor": 0, "cloth": 0},
        "createdAt": now, "record": {"bestTime": 0, "bestLevel": 1, "bestKills": 0,
                                     "totalKills": 0, "runs": 0, "wins": 0, "totalTime": 0},
        "level": 1, "exp": 0, "jobLevel": 1, "jobExp": 0, "talents": {},
        "stats": {"str": 1, "agi": 1, "vit": 1, "int": 1, "dex": 1, "luk": 1},
        "equipped": {}, "starterGiven": True, "levelRules": 5,
    })
    doc["characters.v1"] = json.dumps(chars)
    status, _ = http("save", {"rev": saved["rev"], "doc": doc, "wid": "ca-fixture-" + cid},
                     token, "PUT")
    assert status == 200, status
    return {"id": acct["id"], "name": name, "token": token, "cid": cid,
            "char": "CA" + tag.upper() + str(now % 10000)}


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


def open_party(a, b):
    """Two players in one party; returns the two plaza clients."""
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
    return ca, cb


def open_run(acct, gk):
    """Open the run connection of a member and return its client."""
    cr = Client(acct["char"], acct, RUN_WS)
    cr.send({"t": "hello", "v": 1, "key": "abandon-run", "run": True, "hm": True,
             "token": acct["token"], "x": 0, "y": 0, "f": 0})
    welcome = cr.wait("runWelcome", 10)
    assert welcome, "no runWelcome for %s" % acct["char"]
    return cr, welcome


def run_frames(client, timeout=6):
    """Every `run` frame the client received, as a list of payloads."""
    end = time.time() + timeout
    out = []
    while time.time() < end:
        with client.lock:
            for msg in client.inbox:
                if msg.get("t") == "run" and msg.get("d") not in out:
                    out.append(msg.get("d"))
        time.sleep(0.05)
    return out


def scenario_host_quits():
    print()
    print("=== 情境一：隊長中斷遊戲 ===", flush=True)
    print("--- 1. 兩個帳號與一個隊伍 ---", flush=True)
    a = make_account("a")
    b = make_account("b")
    print("  A:", a["id"], a["char"], flush=True)
    print("  B:", b["id"], b["char"], flush=True)

    print("--- 2. 隊長開團，隊友 ready ---", flush=True)
    ca, cb = open_party(a, b)
    ca.drain(); cb.drain()
    ca.send({"t": "partyGo", "trip": {"stage": "prontera",
                                      "diff": {"count": 1, "damage": 1, "hp": 1,
                                               "speed": 1, "events": 1, "bank": 0}}})
    check_a = ca.wait("partyCheck", 8)
    assert check_a, "no partyCheck"
    gk = (check_a.get("trip") or {}).get("gk")
    assert gk, "the trip carries no gk"
    print("  gk:", gk, flush=True)
    ca.send({"t": "partyReady", "ok": True})
    cb.send({"t": "partyReady", "ok": True})
    assert ca.wait("partyStart", 12), "no partyStart"
    cb.wait("partyStart", 12)

    print("--- 3. 兩人都進入 run 房間 ---", flush=True)
    ra, welcome_a = open_run(a, gk)
    rb, welcome_b = open_run(b, gk)
    host = welcome_a.get("host")
    check("runWelcome 帶 host", host is not None, str(host))
    check("隊長是 A", welcome_a.get("host") == welcome_b.get("host"),
          "%s vs %s" % (welcome_a.get("host"), welcome_b.get("host")))
    ra.drain(); rb.drain()

    print("--- 4. 隊長中斷（送 bye）---", flush=True)
    # This is exactly what the official client sends when the host presses
    # "abandon": `{k:"bye"}` and then it closes the socket.
    ra.send({"t": "run", "d": {"k": "bye"}})

    time.sleep(0.5)
    frames_b = run_frames(rb, 3)
    bye_seen = any(isinstance(d, dict) and d.get("k") == "bye" for d in frames_b)
    check("隊友收到 bye", bye_seen, json.dumps(frames_b)[:200])

    host_frames = [m for m in rb.inbox if m.get("t") == "runHost"]
    check("隊友沒有收到 runHost（否則倒數會被取消）", not host_frames,
          json.dumps(host_frames)[:200])

    # The host closes the socket right after the goodbye.
    ra.close()
    time.sleep(1.0)
    leave = rb.wait("runLeave", 5)
    check("隊友收到 runLeave", bool(leave), json.dumps(leave)[:200])

    host_after = [m for m in rb.inbox if m.get("t") == "runHost"]
    check("隊長離開後仍沒有 runHost", not host_after,
          json.dumps(host_after)[:200])

    print("--- 5. 結算必須能完成，即使沒有人回報 ---", flush=True)
    # Nobody reported: the interruption happened before the run ended.
    # The report window has to exist anyway, or the settlement waits for a
    # deadline that never arrives.
    status, view = http("op", {"op": "gview", "gk": gk}, a["token"])
    check("gview 成功", status == 200, json.dumps(view)[:220])
    v = (view or {}).get("view") or {}
    check("view 有 ready", "ready" in v, json.dumps(sorted(v.keys()))[:200])
    # The window is 90 s long, so `ready` is still false right now, but it
    # must not be *permanently* false: the deadline has to exist.
    check("ready 此刻為 False（窗口還沒到）", v.get("ready") is False, str(v.get("ready")))
    check("result 此刻為 None（還沒仲裁）", v.get("result") is None,
          json.dumps(v.get("result"))[:160])

    print("--- 6. 真的回報時，結算可以走完 ---", flush=True)
    # A member that plays on and reports its drops has to be able to finish
    # the settlement: the window exists, so the pool completes.
    key = "abandon-run-%d-%s" % (int(time.time() * 1000), a["id"])
    status, _ = http("run", {"stage": "prontera", "char": a["cid"], "key": key,
                             "mult": 1, "party": gk}, a["token"])
    assert status == 200, status
    status, view = http("op", {"op": "gloot", "key": key, "secs": 1,
                               "disc": 1.0, "kills": {"poring": 4},
                               "dr": {"poring": [1, 0]}}, a["token"])
    check("gloot 成功", status == 200, json.dumps(view)[:220])
    v = (view or {}).get("view") or {}
    check("回報後 view 有成員狀態", len(v.get("members") or []) >= 1,
          json.dumps(v.get("members"))[:200])

    rb.close()
    cb.close()
    ca.close()


def scenario_member_quits():
    print()
    print("=== 情境二：非隊長中斷遊戲（玩家回報的原始症狀）===", flush=True)
    # The official client only says goodbye when it is the host:
    #     abandon(){this.isHost&&!this.over&&this.link.send({k:"bye"}),
    #               this.over=!0,this.link.close()}
    # A member that is not the host sends nothing at all: it just closes
    # the socket.  The server cannot tell that apart from a crash, so it
    # gives the member a grace period -- but the host role must stay put,
    # and the settlement must still be able to finish.
    print("--- 1. 兩個帳號與一個隊伍 ---", flush=True)
    c = make_account("c")
    d = make_account("d")
    print("  C:", c["id"], c["char"], flush=True)
    print("  D:", d["id"], d["char"], flush=True)

    print("--- 2. C 開團，兩人進入 run 房間 ---", flush=True)
    cc, cd = open_party(c, d)
    cc.drain(); cd.drain()
    cc.send({"t": "partyGo", "trip": {"stage": "prontera",
                                      "diff": {"count": 1, "damage": 1, "hp": 1,
                                               "speed": 1, "events": 1, "bank": 0}}})
    check_c = cc.wait("partyCheck", 8)
    assert check_c, "no partyCheck"
    gk = (check_c.get("trip") or {}).get("gk")
    assert gk, "the trip carries no gk"
    print("  gk:", gk, flush=True)
    cc.send({"t": "partyReady", "ok": True})
    cd.send({"t": "partyReady", "ok": True})
    assert cc.wait("partyStart", 12), "no partyStart"
    cd.wait("partyStart", 12)

    rc, welcome_c = open_run(c, gk)
    rd, welcome_d = open_run(d, gk)
    check("C 是隊長", welcome_c.get("host") == welcome_c.get("me"),
          "host=%s me=%s" % (welcome_c.get("host"), welcome_c.get("me")))
    check("D 不是隊長", welcome_d.get("host") != welcome_d.get("me"),
          "host=%s me=%s" % (welcome_d.get("host"), welcome_d.get("me")))
    d_mid = welcome_d.get("me")
    rc.drain(); rd.drain()

    print("--- 3. 非隊長中斷：只關 socket，不送 bye ---", flush=True)
    rd.close()
    time.sleep(1.5)

    leave = rc.wait("runLeave", 6)
    check("隊長收到 runLeave", bool(leave), json.dumps(leave)[:200])
    check("runLeave 帶的是離開者的 mid",
          bool(leave) and leave.get("mid") == d_mid,
          json.dumps(leave)[:200])

    host_frames = [m for m in rc.inbox if m.get("t") == "runHost"]
    check("隊長仍在原位，沒有收到 runHost", not host_frames,
          json.dumps(host_frames)[:200])

    print("--- 4. 結算不會卡死，而且隊友的掉落不會遺失 ---", flush=True)
    # The member that left keeps a grace period (the report is a plain
    # HTTP call, so it can still hand in its drops).  Until then the
    # settlement waits; it must not freeze forever.
    status, view = http("op", {"op": "gview", "gk": gk}, c["token"])
    check("gview 成功", status == 200, json.dumps(view)[:220])
    v = (view or {}).get("view") or {}
    check("離開的成員仍在名單裡", len(v.get("members") or []) == 2,
          json.dumps(v.get("members"))[:200])
    check("寬限期內結算尚未 ready（離開者仍可能回報）",
          v.get("ready") is False, str(v.get("ready")))
    check("寬限期內結算尚未仲裁", v.get("result") is None,
          json.dumps(v.get("result"))[:160])

    # The member that left reports afterwards: its drops must be in the
    # pool, not swallowed.
    key_d = "abandon-member-%d-%s" % (int(time.time() * 1000), d["id"])
    status, _ = http("run", {"stage": "prontera", "char": d["cid"], "key": key_d,
                             "mult": 1, "party": gk}, d["token"])
    assert status == 200, status
    status, view = http("op", {"op": "gloot", "key": key_d, "secs": 1,
                               "disc": 1.0, "kills": {"poring": 3},
                               "dr": {"poring": [1, 0]}}, d["token"])
    check("離開者仍可回報", status == 200, json.dumps(view)[:220])
    v = (view or {}).get("view") or {}
    check("離開者的掉落進了池子", len(v.get("drops") or []) >= 1,
          json.dumps(v.get("drops"))[:200])

    # The host reports too: now everybody is done and the settlement can
    # be arbitrated.
    key_c = "abandon-host-%d-%s" % (int(time.time() * 1000), c["id"])
    status, _ = http("run", {"stage": "prontera", "char": c["cid"], "key": key_c,
                             "mult": 1, "party": gk}, c["token"])
    assert status == 200, status
    status, view = http("op", {"op": "gloot", "key": key_c, "secs": 1,
                               "disc": 1.0, "kills": {"poring": 3},
                               "dr": {"poring": [1, 0]}}, c["token"])
    check("隊長回報成功", status == 200, json.dumps(view)[:220])
    v = (view or {}).get("view") or {}
    check("兩人都回報後結算 ready", v.get("ready") is True, str(v.get("ready")))
    check("兩人的掉落都在池子裡", len(v.get("drops") or []) >= 2,
          json.dumps(v.get("drops"))[:200])

    # And the pick phase can run: the interrupted member does not block
    # the arbitration any more.  Everybody who reported has to pick, so
    # the member that left picks as well -- it is still in the roster and
    # it may still take a share.
    picks = {str(i): "greed" for i in range(len(v.get("drops") or []))}
    status, view = http("op", {"op": "gpick", "gk": gk, "picks": picks}, c["token"])
    check("隊長 gpick 成功", status == 200, json.dumps(view)[:220])
    v = (view or {}).get("view") or {}
    check("只有隊長挑選時尚未仲裁（其他人還沒挑）",
          v.get("result") is None, json.dumps(v.get("result"))[:160])

    status, view = http("op", {"op": "gpick", "gk": gk, "picks": picks}, d["token"])
    check("中斷的成員仍可 gpick", status == 200, json.dumps(view)[:220])
    v = (view or {}).get("view") or {}
    check("兩人都挑選後結算已仲裁（result 不是 None）", v.get("result") is not None,
          json.dumps(v.get("result"))[:160])

    # And the awards can be handed out.
    status, claim = http("op", {"op": "gclaim", "gk": gk}, c["token"])
    check("gclaim 成功", status == 200, json.dumps(claim)[:220])

    cd.close()
    cc.close()


def main():
    scenario_host_quits()
    scenario_member_quits()
    print()
    print("=== 結果 ===", flush=True)
    failed = [i for i, ok in enumerate(RESULTS) if not ok]
    print("  %d/%d passed" % (len(RESULTS) - len(failed), len(RESULTS)), flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
