#!/usr/bin/env python3
"""End-to-end check of the tier-3 Relic loot on a live server.

The 12-01 official client settles a tier-3 run with every gear it drops
as a Relic: the quality roll of the build returns the top quality
outright when the "tier 3 loot" flag is set, so there is no roll at all.

The server had two bugs:

  * the flag was always false, so a tier-3 run dropped ordinary gear and
    the tier-3 stages were worth nothing;
  * the third argument of the roll is the *number* of tier-3 conditions
    (0 to 4), but the client sends a *bitmask* of them (0 to 15), and the
    bitmask was handed over as if it were a count.

Usage:  python3 scripts/tier3-relic-e2e.py [host:port]
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

# The QA guard refuses the production port: this test writes saves.
import importlib.util


def _load_guard(path):
    spec = importlib.util.spec_from_file_location('qa_guard', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_guard = _load_guard(os.path.join(HERE, 'qa-guard.py'))

HOST = (sys.argv[1] if len(sys.argv) > 1
        else os.environ.get("COFFEE_UI_URL", "http://127.0.0.1:8799/"))
HOST = HOST.split("://", 1)[-1].split("/", 1)[0]
_guard.require_isolated_http("http://%s" % HOST)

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
    name = ("t3" + tag + str(now))[:16]
    status, acct = http("register", {"name": name, "password": "LocalQA123!", "doc": {}})
    assert status == 200, (status, acct)
    token = acct["token"]
    status, saved = http("save", token=token)
    doc = dict(saved["doc"])
    cid = "ct3" + tag + str(now)
    chars = json.loads(doc.get("characters.v1", "[]"))
    chars.append({
        "id": cid, "slot": 0, "name": "T3" + tag.upper() + str(now % 10000),
        "job": "swordsman", "look": {"gender": "m", "hair": 1, "hairColor": 0, "cloth": 0},
        "createdAt": now, "record": {"bestTime": 0, "bestLevel": 1, "bestKills": 0,
                                    "totalKills": 0, "runs": 0, "wins": 0, "totalTime": 0},
        "level": 1, "exp": 0, "jobLevel": 1, "jobExp": 0, "talents": {},
        "stats": {"str": 1, "agi": 1, "vit": 1, "int": 1, "dex": 1, "luk": 1},
        "equipped": {}, "starterGiven": True, "levelRules": 5,
    })
    doc["characters.v1"] = json.dumps(chars)
    status, _ = http("save", {"rev": saved["rev"], "doc": doc, "wid": "t3-fixture-" + cid},
                     token, "PUT")
    assert status == 200, status
    return name, token, cid


def settle(token, doc, stage, key, t3=None, dr=None, kills=None, secs=1):
    """Open a run, settle it and return the gear it granted."""
    chars = json.loads(doc.get("characters.v1", "[]"))
    request = {"stage": stage, "char": chars[0]["id"], "key": key, "mult": 1}
    if t3 is not None:
        request["t3"] = t3
    status, run = http("run", request, token=token)
    if status != 200:
        return status, run, None
    body = {
        "op": "loot",
        "key": key,
        "secs": secs,
        "kills": kills or {},
        "dr": dr or {},
    }
    status, reply = http("op", body, token=token)
    return status, reply, run


def main():
    print("=== 1. 建立測試角色 ===")
    name, token, cid = make_account("a")
    print("  帳號 %s / 角色 %s" % (name, cid))

    print()
    print("=== 2. tier-3 關卡掉的全是 Relic ===")
    # A tier-3 stage drops gear from its own pool.  The stage needs a
    # monster that really drops gear, so the test kills the mini boss of
    # the stage, which is the one the client drops from.
    status, reply, _ = settle(token, {"characters.v1": json.dumps([{"id": cid}])},
                               "goblin_camp", "t3high1", t3=15,
                               dr={"goblin_leader": [1, 0]},
                               kills={"goblin_leader": 1})
    check("tier-3 關卡結算成功", status == 200, "%s %s" % (status, str(reply)[:300]))
    if status == 200:
        granted = (reply.get("granted") or {}).get("gear") or []
        print("  掉了 %d 件裝備" % len(granted))
        check("tier-3 關卡有掉裝備", len(granted) > 0, str(len(granted)))
        relics = [g for g in granted if g.get("quality") == 5]
        check("tier-3 關卡的裝備全是 Relic（quality 5）",
              len(granted) > 0 and len(relics) == len(granted),
              "%d/%d" % (len(relics), len(granted)))
        check("Relic 的 tier 是 3", all(g.get("tier") == 3 for g in granted),
              str([g.get("tier") for g in granted]))

    print()
    print("=== 3. tier-2 關卡不會掉 Relic ===")
    status, reply, _ = settle(token, {"characters.v1": json.dumps([{"id": cid}])},
                               "payon_cave", "t3low1",
                               dr={"skeleton_general": [1, 0]},
                               kills={"skeleton_general": 1})
    check("tier-2 關卡結算成功", status == 200, "%s %s" % (status, str(reply)[:300]))
    if status == 200:
        granted = (reply.get("granted") or {}).get("gear") or []
        relics = [g for g in granted if g.get("quality") == 5]
        print("  掉了 %d 件裝備，其中 %d 件 Relic" % (len(granted), len(relics)))
        check("tier-2 關卡不會掉 Relic", len(relics) == 0,
              "%d/%d" % (len(relics), len(granted)))

    print()
    print("=== 4. 偽造的 t3 bitmask 被拒絕 ===")
    for label, value in [("t3=16", 16), ("t3=-1", -1), ("t3='15'", "15"),
                         ("t3=1.5", 1.5), ("t3=true", True)]:
        status, reply = http("run", {"stage": "goblin_camp", "char": cid,
                                     "key": "t3bad" + str(abs(hash(label))),
                                     "t3": value}, token=token)
        check("%s 被拒絕" % label, status != 200,
              "%s %s" % (status, str(reply)[:160]))

    print()
    print("=== 5. 合法的 bitmask 被接受 ===")
    for mask in (0, 1, 15):
        status, reply = http("run", {"stage": "goblin_camp", "char": cid,
                                     "key": "t3ok%d" % mask, "t3": mask}, token=token)
        check("t3=%d 被接受" % mask, status == 200, "%s %s" % (status, str(reply)[:160]))

    print()
    failed = [i for i, ok in enumerate(RESULTS) if not ok]
    print("%d/%d 通過" % (len(RESULTS) - len(failed), len(RESULTS)), flush=True)
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
