#!/usr/bin/env python3
"""A run that outlasts the stage timer must still settle.

The stage timer (`runLength`) is when the meteor rain starts, not when
the run has to end: a player who survives the rain keeps playing and
finishes the stage later.  The official server therefore accepts a
settlement whose `secs` is longer than the timer.

The server used to refuse it with `bad`, and the client shows that as
"戰利品結算未完成（bad）" -- the player keeps the run they earned and
loses the loot of it.  The bound that still stands is the wall clock: a
run cannot claim more seconds than really elapsed, and the kills cannot
outnumber the seconds.

The test does not wait ten minutes for a run to really last that long.
It moves the `started` stamp of its own run row in the QA database
back, which is exactly what a run that really lasted that long would
look like to the server.  The database it touches is the isolated QA
one; the row belongs to the test account this script registers.

Usage:  python3 scripts/test-loot-timer.py [base-url]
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
BASE=sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8799"
_guard.require_isolated_http(BASE)

import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0,str(_Path(__file__).resolve().parent))

import importlib.util
import json
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import qa_register
import qa_gs

# The QA stack (8799) by default: this registers accounts, and the test
# accounts must stay in the isolated QA database.
PROJECT = 'coffee-survivors-qa'
COMPOSE = ['docker', 'compose', '-p', PROJECT, '-f', 'compose.qa.yaml']
STAGE = 'geffen'
# geffen runs for 540 seconds before the meteor rain.  The old bound was
# `runLength + 60`, so 625 seconds used to be refused.
TIMER = 540
PAST = 625
ROOT = Path(__file__).resolve().parents[1]


def call(action, body=None, token=None, base=None):
    headers = {'Content-Type': 'application/json'}
    if token:
        headers['x-session'] = token
    url = (base or BASE) + '/api/' + action
    req = Request(url, data=None if body is None else json.dumps(body).encode(),
                  headers=headers)
    try:
        with urlopen(req, timeout=30) as r:
            return r.status, json.load(r)
    except HTTPError as e:
        with e:
            return e.code, json.loads(e.read().decode() or '{}')


def backdate(account_id, key, seconds):
    """Move the start of our own run row `seconds` into the past."""
    sql = ("UPDATE localro.runs SET started = now() - make_interval(secs => %d) "
           "WHERE account = %d AND key = '%s' RETURNING id" % (seconds, account_id, key))
    result = subprocess.run(COMPOSE + ['exec', '-T', 'db', 'psql', '-U', 'coffee',
                                       '-d', 'coffee', '-tAc', sql],
                            capture_output=True, text=True, cwd=str(ROOT))
    if result.returncode:
        raise SystemExit('FAIL: the run row could not be moved back: %s' % result.stderr.strip())
    if not result.stdout.strip():
        raise SystemExit('FAIL: the run row was not found')


def main():
    spec = importlib.util.spec_from_file_location('loot_fixture', ROOT / 'scripts/test-native-pipe.py')
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    doc = fixture.document(False)
    doc.pop('stages-seen.v1.pipe-qa-0', None)
    cid = json.loads(doc['characters.v1'])[0]['id']

    name = 'qaT' + secrets.token_hex(4)
    status, account = qa_register.register(call, {'name': name, 'password': secrets.token_hex(16), 'doc': doc})
    assert status == 200, 'register failed: %r' % account
    token = account['token']
    aid = account['id']
    # `geffen` is a tier-3 stage: it refuses a character whose Gearscore
    # is under its 280.  The gear has to be handed to the character --
    # the stage's own Relics, rolled by the engine's own affix rule --
    # because no amount of tier-2 grinding reaches that number.
    qa_gs.grant(aid, cid, STAGE)

    def start():
        key = 'timer-' + secrets.token_hex(12)
        status, body = call('run', {'stage': STAGE, 'char': cid, 'key': key, 'mult': 1}, token)
        assert status == 200, 'the run was refused: %r' % body
        return key

    def settle(key, secs, kills=None):
        return call('op', {'op': 'loot', 'key': key, 'kills': kills or {'coco': 2},
                           'secs': secs, 'disc': 0}, token)

    print('=== the %s timer is %d seconds ===' % (STAGE, TIMER))

    # A settlement inside the timer works.
    key = start()
    backdate(aid, key, 130)
    status, body = settle(key, 120)
    assert status == 200, 'a settlement inside the timer was refused: %r' % body
    print('  PASS  a settlement inside the timer is accepted')

    # A settlement past the timer must be accepted too: the meteor rain
    # is not the end of the run.  The run really lasted that long here,
    # so the wall clock agrees with the claim.
    key = start()
    backdate(aid, key, PAST + 5)
    status, body = settle(key, PAST)
    assert status == 200, ('a settlement past the timer was refused with %r: '
                           'the player keeps the run and loses the loot' % body)
    print('  PASS  a settlement past the timer (%d s) is accepted' % PAST)

    # The wall clock still stands: a run cannot claim more seconds than
    # really elapsed, or it is refused with `clock`.
    key = start()
    status, body = settle(key, 100000)
    assert status != 200, 'a run that claims 100000 seconds was accepted'
    assert body.get('error') == 'clock', 'the refusal was %r, not "clock"' % body.get('error')
    print('  PASS  a run that claims more time than elapsed is still refused')

    # A run that really lasted long enough may claim the long time.
    key = start()
    backdate(aid, key, 700)
    status, body = settle(key, 690)
    assert status == 200, 'a long run that really lasted was refused: %r' % body
    print('  PASS  a run that really lasted may claim the whole time')

    # The kills still cannot outnumber the seconds.
    key = start()
    backdate(aid, key, 700)
    status, body = settle(key, 690, {'coco': 100000})
    assert status != 200, 'a run with more kills than seconds was accepted'
    assert body.get('error') == 'kills', 'the refusal was %r, not "kills"' % body.get('error')
    print('  PASS  the kills still cannot outnumber the seconds')

    print('PASS: a run that outlasts the stage timer still settles')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
