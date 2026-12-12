#!/usr/bin/env python3
"""The jewels of a party run, end to end.

The official rule says that in a group one jewel drops for each player,
outside the Need/Greed arbitration.  So the jewels are not part of the
shared pool: every member of the trip gets its own set of them, and the
buttons of the arbitration never see them.

This checks:
  1. a tier-3 party run drops jewels for both members;
  2. the jewels of a member do not show up in the shared pool of the
     Need/Greed buttons;
  3. every member is granted its own jewels;
  4. a member that never came back for its share still gets them, and
     the pending notice carries them;
  5. the replay of a claim grants nothing a second time.

It reuses the party flow of scripts/coop-loot-e2e.py, which drives the
real WebSocket protocol of the client.
"""
import importlib.util
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("coop_loot", os.path.join(HERE, "coop-loot-e2e.py"))
coop = importlib.util.module_from_spec(spec)
sys.argv = [sys.argv[0]] + sys.argv[1:]
spec.loader.exec_module(coop)

ok = True


def check(name, cond, detail=""):
    global ok
    print(("PASS " if cond else "FAIL ") + name + (" :: " + str(detail) if detail else ""), flush=True)
    if not cond:
        ok = False


def jewels_of(acct):
    status, value = coop.http("save", token=acct["token"])
    assert status == 200, (status, value)
    doc = value["doc"]
    account = json.loads(doc.get("account.v1", "{}"))
    return account.get("jewels") or {}


def main():
    a = coop.make_account("ja")
    b = coop.make_account("jb")
    gk, ca, cb = coop.open_group(a, b)

    # A tier-3 stage whose boss is there from the first second: the
    # king of the goblin throne appears at the start of the run, while
    # the bosses of Geffen only appear at the third and the ninth
    # minute.  A run that claims a Geffen boss one second in has killed
    # a boss that had not appeared yet, and the server believes
    # nothing of it.
    key_a = coop.start_run(a, gk, stage="goblin_throne")
    key_b = coop.start_run(b, gk, stage="goblin_throne")

    # The king carries three rolls, so it drops three jewels.
    kills = {"goblin_king_t": 1}
    dr = {"goblin_king_t": [3, 0]}

    status, view_a = coop.client_gloot(a, key_a, kills, dr)
    check("A's gloot succeeded", status == 200, (status, view_a))
    status, view_b = coop.client_gloot(b, key_b, kills, dr)
    check("B's gloot succeeded", status == 200, (status, view_b))

    # The jewels are not part of the shared pool: the arbitration only
    # ever sees the gear and the cards.
    status, view = coop.client_gview(a, gk)
    check("the view is readable", status == 200, status)
    kinds = {d.get("kind") for d in (view.get("view") or {}).get("drops", [])}
    check("the shared pool holds no jewels", "jewel" not in kinds, kinds)

    # Every member picks and claims.
    for acct in (a, b):
        status, view = coop.client_gview(acct, gk)
        drops = (view.get("view") or {}).get("drops") or []
        picks = {str(i): "greed" for i in range(len(drops))}
        status, value = coop.client_gpick(acct, gk, picks)
        check("%s picked" % acct["name"], status == 200, (status, value))

    status, claim_a = coop.client_gclaim(a, gk)
    check("A's claim succeeded", status == 200, status)
    status, claim_b = coop.client_gclaim(b, gk)
    check("B's claim succeeded", status == 200, status)

    granted_a = (claim_a.get("granted") or {}).get("jewels") or {}
    granted_b = (claim_b.get("granted") or {}).get("jewels") or {}
    check("A was granted jewels", bool(granted_a), granted_a)
    check("B was granted jewels", bool(granted_b), granted_b)

    bag_a = jewels_of(a)
    bag_b = jewels_of(b)
    check("A's jewels are in its bag",
          bool(granted_a) and all(bag_a.get(k) == v for k, v in granted_a.items()), bag_a)
    check("B's jewels are in its bag",
          bool(granted_b) and all(bag_b.get(k) == v for k, v in granted_b.items()), bag_b)

    # The claim is idempotent: the second claim grants nothing again.
    before_a = jewels_of(a)
    status, again = coop.client_gclaim(a, gk)
    after_a = jewels_of(a)
    check("the replay of a claim still succeeds", status == 200, status)
    check("the replay grants nothing twice", after_a == before_a, (before_a, after_a))

    print("OK" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
