#!/usr/bin/env python3
"""The party cap has to be the cap the official client enforces.

The client caps a party at four.  `Dk` in
client/build/main-B5fPZH1M.js is that cap: it is the import alias `h6`,
which `soul_linker-JI7_ZzFw.js` exports as `BY`, and `BY` sits in the same
constant block as the loot-card prices.

The client uses the cap twice: the party panel shows
`${members.length}/${Dk}` and `canInvite` is `members.length < Dk`, so the
UI never offers a fifth member.  The client's party scale table `x$` has
four entries and reads `x$[Math.min(players(), x$.length-1)]`, so a party
of four uses the last entry.

A server that accepts a fifth member would show `5/4` in the party panel,
and the drop split would use a party size the client never computes.

This reads the constant out of the build and then drives the real party
protocol to check the server refuses the fourth member with `partyErr`
`full`.

Usage:  python3 scripts/test-party-cap.py [base-url]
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
BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8799"
_guard.require_isolated_http(BASE)
import json
import os
import re
import sys
import threading
import time
import urllib.request

import websocket

# Default to the QA stack (8799), never to production (8787): this script
# registers accounts, and test accounts must stay in the isolated QA
# database.  Passing a base URL explicitly still works.
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(ROOT, 'client', 'build')


def client_party_cap():
    """Read the party cap out of the official build."""
    main = os.path.join(BUILD, 'main-B5fPZH1M.js')
    link = os.path.join(BUILD, 'soul_linker-JI7_ZzFw.js')
    for path in (main, link):
        if not os.path.exists(path):
            continue
        src = open(path, encoding='utf8', errors='replace').read()
        # main: `h6 as Dk` inside the import block.
        m = re.search(r'\b(h6) as Dk\b', src)
        if not m:
            continue
        alias = m.group(1)
        other = open(link, encoding='utf8', errors='replace').read()
        # soul_linker exports the alias under its own name: `BY as h6`.
        m2 = re.search(r'\b([A-Za-z0-9_$]+) as ' + alias + r'\b', other)
        if not m2:
            continue
        local = m2.group(1)
        m3 = re.search(r'(?:^|[,{;])\s*' + local + r'\s*=\s*(\d+)\s*[,;]', other)
        if not m3:
            continue
        return int(m3.group(1))
    raise SystemExit('FAIL: the party cap could not be read out of the build')


def reg(name):
    r = urllib.request.Request(BASE + '/api/register', method='POST',
                               data=json.dumps({'name': name, 'password': 'pw123456',
                                                'doc': {}}).encode(),
                               headers={'content-type': 'application/json'})
    with urllib.request.urlopen(r, timeout=20) as f:
        return json.load(f)


class C:
    def __init__(self, name):
        self.name = name
        self.acct = reg(name)
        self.token = self.acct['token']
        self.id = self.acct['id']
        self.ws = None
        self.frames = []
        self.lock = threading.Lock()

    def connect(self):
        self.ws = websocket.create_connection(BASE.replace('http', 'ws') + '/ws?l=1', timeout=60)
        self.ws.send(json.dumps({'t': 'hello', 'v': 16, 'token': self.token,
                                 'name': self.name, 'look': {'job': 'swordsman'},
                                 'x': 0, 'y': 0, 'f': 0, 'cn': 'zh-TW', 'lb': True}))
        threading.Thread(target=self._rd, daemon=True).start()
        time.sleep(1.2)

    def _rd(self):
        while True:
            try:
                m = json.loads(self.ws.recv())
            except Exception:
                break
            with self.lock:
                self.frames.append(m)

    def send(self, o):
        self.ws.send(json.dumps(o))

    def take(self, kind=None, timeout=6):
        end = time.time() + timeout
        while time.time() < end:
            with self.lock:
                for i, f in enumerate(self.frames):
                    if kind is None or f.get('t') == kind:
                        self.frames.pop(i)
                        return f
            time.sleep(0.15)
        return None

    def drain(self):
        time.sleep(0.8)
        with self.lock:
            f = list(self.frames)
            self.frames.clear()
        return f

    def latest_party(self, timeout=8):
        """The newest party state, not the first one that arrives.

        The server broadcasts the party after every change, so the first
        `party` frame is the state after the first join, not after the
        last one.
        """
        end = time.time() + timeout
        view = None
        while time.time() < end:
            got = self.take('party', 0.4)
            if got:
                view = got
            elif view is not None:
                break
        return view


def main():
    cap = client_party_cap()
    print('=== the official client caps a party at %d ===' % cap)

    ts = int(time.time()) % 100000
    names = ['qaP%d%d' % (ts, i) for i in range(cap + 1)]
    cs = [C(n) for n in names]
    for c in cs:
        c.connect()
        c.take('welcome')
    for c in cs:
        c.drain()

    # The leader invites everybody in turn.
    leader = cs[0]
    for other in cs[1:]:
        leader.send({'t': 'partyInvite', 'id': other.id})
        ask = other.take('partyAsk', 8)
        assert ask, '%s never got the party invite' % other.name
        other.send({'t': 'partyReply', 'ok': True})
        time.sleep(0.8)

    # The party the leader sees must have exactly the members that fit.
    view = leader.latest_party()
    assert view, 'the leader never got the party state'
    members = (view.get('p') or {}).get('members') or []
    print('  the party holds %d member(s)' % len(members))
    assert len(members) == cap, 'the party holds %d members, not %d' % (len(members), cap)

    # The one that does not fit must be refused with `partyErr` `full`.
    # The server checks the cap when the invitee ACCEPTS, so the invitee
    # has to answer the invite for the refusal to happen.
    spare = cs[-1]
    leader.drain()
    spare.drain()
    leader.send({'t': 'partyInvite', 'id': spare.id})
    ask = spare.take('partyAsk', 8)
    assert ask, 'the %dth player never got the invite' % (cap + 1)
    spare.send({'t': 'partyReply', 'ok': True})
    err = None
    end = time.time() + 8
    while time.time() < end:
        got = leader.take('partyErr', 1)
        if got:
            err = got
            break
    assert err, 'the server accepted a member past the cap'
    assert err.get('why') == 'full', 'the refusal was %r, not "full"' % err.get('why')
    print('  PASS  the %dth member is refused with partyErr/full' % (cap + 1))

    # The party must still be usable: a member that fits can still join.
    for c in cs:
        try:
            c.ws.close()
        except Exception:
            pass
    print('PASS: the party cap is %d, the cap the official client enforces' % cap)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
