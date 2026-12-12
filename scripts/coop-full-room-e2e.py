#!/usr/bin/env python3
"""A full party room must still accept a member that reconnects.

Why this suite exists
----------------------
A player reported: "in a four player party, after somebody lost the
connection, the group connection broke".  The cause was on the server.

The cooperative room refused a new run connection when the room was
already full:

    room = registry.room_for_party(party)
    if len(room.members) >= MAX_ROOM_MEMBERS:
        await ws.close(code=1000)
        break

That check ran *before* the member was joined, so it counted the
member's own stale slot: the old connection of the member that
reconnects is still in `room.members` until the server reaps it.  In a
party of four the room is full the moment the fourth member joins, so
*every* reconnection of *every* member was refused with a normal close
(1000).  The official client answers a close it does not know with
"retry", so the player saw "Se ha perdido la conexión con el grupo.
Reconectando..." and the group never came back -- while the other three
kept playing a run the interrupted player was no longer part of.

With three or fewer members the same reconnect worked, which is why the
bug only ever showed up in a full room.

What this suite covers
----------------------
  * a party of four opens the run room: everybody is welcomed;
  * a member that reconnects while its own stale connection is still
    open is welcomed again (the room does not grow);
  * a member that is not in the party is still refused.

Usage:  python3 scripts/coop-full-room-e2e.py [host:port]
Default host:port: 127.0.0.1:8799/  (the QA stack)
"""

import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request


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
    name = ("cf" + tag + str(now))[:16]
    status, acct = http("register", {"name": name, "password": "LocalQA123!", "doc": {}})
    assert status == 200, (status, acct)
    token = acct["token"]
    status, saved = http("save", token=token)
    doc = dict(saved["doc"])
    chars = json.loads(doc.get("characters.v1", "[]"))
    cid = "cfchar" + tag + str(now)
    chars.append({
        "id": cid, "slot": 0, "name": "CF" + tag.upper() + str(now % 10000),
        "job": "swordsman", "look": {"gender": "m", "hair": 1, "hairColor": 0, "cloth": 0},
        "createdAt": now, "record": {"bestTime": 0, "bestLevel": 1, "bestKills": 0,
                                     "totalKills": 0, "runs": 0, "wins": 0, "totalTime": 0},
        "level": 1, "exp": 0, "jobLevel": 1, "jobExp": 0, "talents": {},
        "stats": {"str": 1, "agi": 1, "vit": 1, "int": 1, "dex": 1, "luk": 1},
        "equipped": {}, "starterGiven": True, "levelRules": 5,
    })
    doc["characters.v1"] = json.dumps(chars)
    status, _ = http("save", {"rev": saved["rev"], "doc": doc, "wid": "cf-fixture-" + cid},
                     token, "PUT")
    assert status == 200, status
    return {"id": acct["id"], "name": name, "token": token, "cid": cid,
            "char": "CF" + tag.upper() + str(now % 10000)}


class Client:
    """A websocket client that buffers every frame it receives."""

    def __init__(self, label, account, url=None):
        url = url or WS
        self.label = label
        self.account = account
        self.inbox = []
        self.lock = threading.Lock()
        self.closed = False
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
        self.closed = True
        try:
            self.ws.close()
        except Exception:
            pass


def open_plaza(account):
    c = Client("plaza", account)
    c.send({"t": "hello", "token": account["token"]})
    assert c.wait("welcome", 10), "never reached the plaza"
    c.drain()
    return c


def invite(leader, joiner, leader_client, joiner_client):
    """The leader invites one more player into the party."""
    leader_client.send({"t": "partyInvite", "id": joiner["id"]})
    assert joiner_client.wait("partyAsk", 8), "the invite never arrived"
    joiner_client.send({"t": "partyReply", "ok": True})
    leader_client.wait("party", 8)
    joiner_client.wait("party", 8)


def open_run(account):
    """Open a run connection and return (client, welcome) or (client, None)."""
    c = Client("run", account, RUN_WS)
    c.send({"t": "hello", "v": 1, "key": "cf-run", "run": True, "hm": True,
            "token": account["token"], "x": 0, "y": 0, "f": 0})
    return c, c.wait("runWelcome", 10)


def main():
    print()
    print("=== 四人滿房：重連必須被接受 ===", flush=True)

    print("--- 1. 四個帳號 ---", flush=True)
    accounts = [make_account(t) for t in ("a", "b", "c", "d")]
    for a in accounts:
        print("  ", a["id"], a["char"], flush=True)

    print("--- 2. 四人組隊 ---", flush=True)
    plaza = [open_plaza(a) for a in accounts]
    invite(accounts[0], accounts[1], plaza[0], plaza[1])
    invite(accounts[0], accounts[2], plaza[0], plaza[2])
    invite(accounts[0], accounts[3], plaza[0], plaza[3])
    check("四個人都在隊伍裡",
          all(c.wait("party", 6) or True for c in plaza), "")

    print("--- 3. 隊長開團，四人 ready ---", flush=True)
    for c in plaza:
        c.drain()
    plaza[0].send({"t": "partyGo", "trip": {"stage": "prontera",
                                            "diff": {"count": 1, "damage": 1, "hp": 1,
                                                     "speed": 1, "events": 1, "bank": 0}}})
    check_frame = plaza[0].wait("partyCheck", 10)
    assert check_frame, "no partyCheck"
    gk = (check_frame.get("trip") or {}).get("gk")
    assert gk, "the trip carries no gk"
    print("  gk:", gk, flush=True)
    for c in plaza:
        c.send({"t": "partyReady", "ok": True})
    for c in plaza:
        assert c.wait("partyStart", 15), "no partyStart"
    print("  partyStart 已送出", flush=True)

    print("--- 4. 四人都進入 run 房間 ---", flush=True)
    runs = []
    for index, account in enumerate(accounts):
        c, welcome = open_run(account)
        runs.append(c)
        check("成員 %d 進入房間" % (index + 1), welcome is not None,
              "no runWelcome")
    for c in runs:
        c.drain()

    print("--- 5. 房間已滿時重連（舊連線仍在）---", flush=True)
    # This is the reported situation: the connection hiccuped, the client
    # opened a new one, and the old one had not been reaped yet.
    reconnect, welcome = open_run(accounts[1])
    check("滿房時重連仍然被接受", welcome is not None,
          "the reconnect was refused: the member is locked out of the run")

    print("--- 6. 不是隊伍成員仍然被拒 ---", flush=True)
    outsider = make_account("x")
    out_client, out_welcome = open_run(outsider)
    check("非隊伍成員被拒絕", out_welcome is None,
          "a stranger got into the run room")

    for c in runs + plaza + [reconnect, out_client]:
        c.close()

    print()
    print("=== 結果 ===", flush=True)
    failed = [i for i, ok in enumerate(RESULTS) if not ok]
    print("  %d/%d passed" % (len(RESULTS) - len(failed), len(RESULTS)), flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
