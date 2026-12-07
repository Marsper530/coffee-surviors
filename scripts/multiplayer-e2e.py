#!/usr/bin/env python3
"""Multiplayer channel / presence / party check against the local lobby WS.

Verifies the symptoms reported from the client:
  * the channel panel must show real per-channel player counts
  * other players on the same channel must be visible, with real names
  * hopping channels must emit leave/join and update the roster counts
  * party invite / ready-check / leader transfer / kick must round-trip

Two WebSocket clients join lobby 1 so presence is observable.

All counts are measured against a live baseline instead of hardcoded numbers,
because other sessions (e.g. a browser tab left open) share the same lobby.

Usage:  python3 scripts/multiplayer-e2e.py [ws-url]
Default ws-url: ws://127.0.0.1:8787/ws?l=1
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

# The websocket URL may be given on the command line or in COFFEE_UI_URL.
# It defaults to the QA stack, never to the production one: this test
# registers accounts and writes saves, so it must not touch the real
# database by accident.
WS = (sys.argv[1] if len(sys.argv) > 1
      else os.environ.get("COFFEE_UI_URL", "http://127.0.0.1:8799/")
             .replace("http://", "ws://").replace("https://", "wss://")
             .rstrip("/") + "/ws?l=1")
# The check is by port, so 'localhost:8787' is refused as well.
_guard.require_isolated_http(WS.replace("ws://", "http://").replace("wss://", "https://"))

import websocket
# Keep the HTTP API on the same deployment as the websocket: the port may
# differ from the default when running against a disposable QA stack.
API = "http://" + WS.split("://", 1)[1].split("/", 1)[0] + "/api/"


def http(action, body=None, token=None, method=None):
    """Same call shape as scripts/test-backend.py: call(action, body, token, method)."""
    headers = {"Content-Type": "application/json"}
    if token:
        headers["x-session"] = token
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(API + action, data=data, headers=headers,
                                 method=method or ("POST" if body is not None else "GET"))
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, json.load(resp)
    except urllib.error.HTTPError as exc:
        try:
            payload = json.load(exc)
        except Exception:
            payload = {"raw": exc.read()[:200].decode("utf-8", "replace")}
        raise AssertionError("%s %s -> %s %s" % (method or "POST", action, exc.code, payload))


def make_account(tag):
    """Register an account and give it a character, so the profile has a real name."""
    now = int(time.time())
    name = ("mp" + tag + str(now % 1000000))[:16]
    status, acct = http("register", {"name": name, "password": "LocalQA123!", "doc": {}})
    assert status == 200, (status, acct)
    token = acct["token"]

    status, saved = http("save", token=token)
    # The server returns doc already parsed: a dict of name -> JSON *string*.
    doc = dict(saved["doc"])
    chars = json.loads(doc.get("characters.v1", "[]"))
    cid = "mpchar" + tag + str(now % 100000)
    chars.append({
        "id": cid, "slot": 0, "name": "MP" + tag.upper() + str(now % 10000),
        "job": "swordsman", "look": {"gender": "m", "hair": 1, "hairColor": 0, "cloth": 0},
        "createdAt": now * 1000,
        "record": {"bestTime": 0, "bestLevel": 1, "bestKills": 0, "totalKills": 0,
                   "runs": 0, "wins": 0, "totalTime": 0},
        "level": 1, "exp": 0, "jobLevel": 1, "jobExp": 0, "talents": {},
        "stats": {"str": 1, "agi": 1, "vit": 1, "int": 1, "dex": 1, "luk": 1},
        "equipped": {}, "starterGiven": True, "levelRules": 5,
    })
    doc["characters.v1"] = json.dumps(chars)
    status, _ = http("save", {"rev": saved["rev"], "doc": doc,
                              "wid": "mp-fixture-" + cid}, token, "PUT")
    assert status == 200, status
    return {"id": acct["id"], "name": name, "token": token, "cid": cid,
            "char": "MP" + tag.upper() + str(now % 10000)}


class Client:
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
            time.sleep(0.1)
        return None

    def drain(self):
        with self.lock:
            out = list(self.inbox)
            self.inbox = []
        return out

    def roster(self, timeout=8):
        self.send({"t": "channels"})
        msg = self.wait("channels", timeout)
        if not msg:
            return None
        return dict(msg.get("c", []))


def check(label, ok, detail=""):
    print("  [%s] %s%s" % ("PASS" if ok else "FAIL", label,
                           (" -- " + detail) if detail else ""), flush=True)
    return ok


def main():
    results = []

    print("=== 1. 建立兩個測試帳號與角色 ===", flush=True)
    a = make_account("a")
    b = make_account("b")
    print("  A:", a["id"], a["name"], a["char"], flush=True)
    print("  B:", b["id"], b["name"], b["char"], flush=True)

    print()
    print("=== 2. 兩個 client 進 lobby 1 ===", flush=True)
    ca = Client("A", a)
    ca.send({"t": "hello", "token": a["token"]})
    welcome_a = ca.wait("welcome", 10)
    cb = Client("B", b)
    cb.send({"t": "hello", "token": b["token"]})
    welcome_b = cb.wait("welcome", 10)

    results.append(check("兩邊都收到 welcome", bool(welcome_a and welcome_b)))

    print()
    print("=== 3. 玩家可見性與真實名稱 ===", flush=True)
    names_a = [p.get("name") for p in (welcome_a or {}).get("players", [])]
    names_b = [p.get("name") for p in (welcome_b or {}).get("players", [])]
    print("  A sees:", names_a, flush=True)
    print("  B sees:", names_b, flush=True)
    results.append(check("B 看得見 A 的角色名", a["char"] in names_b, str(names_b)))
    results.append(check("A 看得到 B（join 事件）",
                         any((m.get("p") or {}).get("name") == b["char"]
                             for m in ca.drain() if m.get("t") == "join")))
    guests = [n for n in names_a + names_b if isinstance(n, str) and n.startswith("guest-")]
    results.append(check("沒有 guest-<id> 名稱", not guests, str(guests)))

    print()
    print("=== 4. 頻道 roster（實測 baseline，不寫死數字）===", flush=True)
    base = ca.roster()
    if not base:
        results.append(check("收到 channels roster", False))
        print()
        print("=== 結果 ===", flush=True)
        for r in results:
            print("  ", r, flush=True)
        return 1
    ch1_base = base.get(1, 0)
    print("  channel 1 baseline 人數:", ch1_base, flush=True)
    results.append(check("roster 涵蓋 32 個頻道", len(base) == 32, "len=%d" % len(base)))
    results.append(check("channel 1 至少含 A、B 兩人", ch1_base >= 2, "count=%d" % ch1_base))

    print()
    print("=== 5. hop 到 channel 3 ===", flush=True)
    ca.drain()
    cb.drain()
    ca.send({"t": "hop", "n": 3})
    time.sleep(2)
    after_a = ca.roster()
    after_b = cb.roster()
    print("  A: ch1=%s ch3=%s" % (after_a.get(1), after_a.get(3)), flush=True)
    print("  B: ch1=%s ch3=%s" % (after_b.get(1), after_b.get(3)), flush=True)
    results.append(check("A 離開 channel 1", after_a.get(1) == ch1_base - 1,
                         "%s -> %s" % (ch1_base, after_a.get(1))))
    results.append(check("A 進入 channel 3", after_b.get(3) == 1, str(after_b.get(3))))
    results.append(check("B 也看到一致的 roster", after_b.get(1) == after_a.get(1)
                         and after_b.get(3) == after_a.get(3)))

    ev_b = [(m.get("t"), m.get("id") or (m.get("p") or {}).get("id"))
            for m in cb.drain() if m.get("t") in ("leave", "join")]
    print("  B 收到事件:", ev_b, flush=True)
    results.append(check("B 收到 A 的 leave 事件",
                         any(t == "leave" and str(v) == str(a["id"]) for t, v in ev_b),
                         str(ev_b)))

    # hop back so the party test runs in the same channel
    ca.send({"t": "hop", "n": 1})
    time.sleep(1.5)

    print()
    print("=== 6. party：邀請 → 加入 ===", flush=True)
    ca.drain()
    cb.drain()
    ca.send({"t": "partyInvite", "id": b["id"]})
    ask = cb.wait("partyAsk", 8)
    print("  B 收到 partyAsk:", json.dumps(ask, ensure_ascii=False) if ask else None, flush=True)
    results.append(check("B 收到 partyAsk", bool(ask)))
    if ask:
        results.append(check("partyAsk 帶正確名稱", ask.get("name") == a["char"],
                             str(ask.get("name"))))
    cb.send({"t": "partyReply", "ok": True})
    party_a = ca.wait("party", 8)
    party_b = cb.wait("party", 8)
    print("  A party view:", json.dumps(party_a, ensure_ascii=False)[:260] if party_a else None,
          flush=True)
    results.append(check("A 收到 party 狀態", bool(party_a)))
    if party_a:
        view = party_a.get("p") or {}
        members = view.get("members") or []
        print("  members:", [(m.get("name"), m.get("mid")) for m in members], flush=True)
        results.append(check("party 有 2 名成員", len(members) == 2, str(len(members))))
        results.append(check("view.me 只對 A 是自己",
                             view.get("me") != (party_b or {}).get("p", {}).get("me")))
        results.append(check("leader 指向 leader 的 mid",
                             view.get("leader") == view.get("me"),
                             "leader=%s me=%s" % (view.get("leader"), view.get("me"))))

    print()
    print("=== 7. party：ready check / partyGo ===", flush=True)
    ca.drain()
    cb.drain()
    trip = {"stage": "mvp_arena",
            "diff": {"count": 1, "damage": 1, "hp": 1, "speed": 1, "events": 1, "bank": 0}}
    ca.send({"t": "partyGo", "trip": trip})
    check_a = ca.wait("partyCheck", 8)
    print("  A 收到 partyCheck:", json.dumps(check_a, ensure_ascii=False)[:200] if check_a else None,
          flush=True)
    results.append(check("隊長發起後收到 partyCheck", bool(check_a)))
    if check_a:
        # The server mints the group key with the trip and publishes it in
        # partyCheck / partyStart, so the trip gains one extra field.
        got = check_a.get("trip") or {}
        results.append(check("partyCheck 帶 trip", {k: v for k, v in got.items() if k != "gk"} == trip))
        results.append(check("partyCheck 的 trip 帶 gk",
                              isinstance(got.get("gk"), str) and len(got.get("gk")) > 8,
                              str(got.get("gk"))))

    # both members ready up
    ca.send({"t": "partyReady", "ok": True})
    cb.send({"t": "partyReady", "ok": True})
    start = None
    end = time.time() + 12
    while time.time() < end:
        for m in ca.drain():
            if m.get("t") == "partyStart":
                start = m
        if start:
            break
        time.sleep(0.2)
    print("  partyStart:", json.dumps(start, ensure_ascii=False)[:200] if start else None,
          flush=True)
    results.append(check("全員 ready 後收到 partyStart", bool(start)))
    if start:
        start_gk = (start.get("trip") or {}).get("gk")
        results.append(check("partyStart 帶與 partyCheck 相同的 gk",
                              start_gk == (check_a or {}).get("trip", {}).get("gk"),
                              str(start_gk)))

    print()
    print("=== 8. party：隊長轉移 ===", flush=True)
    ca.drain()
    cb.drain()
    view = party_a or {}
    members = (view.get("p") or {}).get("members") or []
    # Transfer leadership to the *other* member; targeting the leader itself is
    # a no-op and would look like a failure.
    victim = [m for m in members if m.get("name") == b["char"]]
    if victim:
        target_mid = victim[0]["mid"]
        ca.send({"t": "partyLead", "mid": target_mid})
        time.sleep(1.5)
        lead_view = None
        end = time.time() + 6
        while time.time() < end:
            for m in ca.drain():
                if m.get("t") == "party":
                    lead_view = m
            if lead_view:
                break
            time.sleep(0.15)
        print("  轉移後 A 的 view:",
              json.dumps(lead_view, ensure_ascii=False)[:220] if lead_view else None, flush=True)
        if lead_view:
            v = lead_view.get("p") or {}
            results.append(check("隊長已轉移給 B（A 不再是 leader）",
                                 v.get("leader") == target_mid and v.get("leader") != v.get("me"),
                                 "leader=%s me=%s target=%s" % (v.get("leader"), v.get("me"), target_mid)))
        else:
            results.append(check("隊長轉移有回應", False))
    else:
        results.append(check("找到 B 的 mid", False, str(members)))

    print()
    print("=== 9. party：踢人 ===", flush=True)
    ca.drain()
    cb.drain()
    # After the leadership transfer B is the leader, so B kicks A.
    view = None
    end = time.time() + 4
    while time.time() < end:
        for m in cb.drain():
            if m.get("t") == "party":
                view = m
        if view:
            break
        time.sleep(0.15)
    view = view or party_b or {}
    members = (view.get("p") or {}).get("members") or []
    victim = [m for m in members if m.get("name") == a["char"]]
    if victim:
        cb.send({"t": "partyKick", "mid": victim[0]["mid"]})
        time.sleep(1.5)
        kicked = None
        end = time.time() + 6
        while time.time() < end:
            for m in ca.drain():
                if m.get("t") == "party":
                    kicked = m
            if kicked:
                break
            time.sleep(0.15)
        print("  A 在被踢後收到:", json.dumps(kicked, ensure_ascii=False)[:160] if kicked else None,
              flush=True)
        results.append(check("被踢者收到 party:None",
                             bool(kicked) and kicked.get("p") is None,
                             str(kicked)[:120]))
    else:
        results.append(check("找到可踢的成員", False, str(members)))

    print()
    print("=== 結果 ===", flush=True)
    for r in results:
        print("  ", r, flush=True)
    failed = [r for r in results if not r]
    print("\n  %d/%d 通過" % (len(results) - len(failed), len(results)), flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
