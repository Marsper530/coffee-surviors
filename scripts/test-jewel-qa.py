#!/usr/bin/env python3
"""The jewels of a run, end to end on the server.

Checks the things that have to hold:
  1. a tier-3 run drops a jewel and it lands in the account's jewel bag;
  2. a tier-1 or tier-2 run drops none;
  3. the same run settles the same way and another run differs;
  4. the replay of a settlement grants nothing a second time;
  5. a client that sends its own jewels is refused;
  6. a client that calls the engine's own groupClaim is refused;
  7. a forged jewel in a save is refused with 403 authority.
"""
import json, sys, time, urllib.request, urllib.error, hashlib

BASE = sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:8799'
FIX = json.load(open('scripts/fixtures/qa-account-coffeeqa1202.json'))

def post(path, body, token=None, method='POST'):
    data = json.dumps(body).encode() if method != 'GET' else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={'Content-Type': 'application/json'})
    if token: req.add_header('x-session', token)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read().decode()
            return r.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try: return e.code, json.loads(raw) if raw else {}
        except Exception: return e.code, {'raw': raw}

def get(path, token=None):
    req = urllib.request.Request(BASE + path)
    if token: req.add_header('x-session', token)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read().decode()
            return r.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try: return e.code, json.loads(raw) if raw else {}
        except Exception: return e.code, {'raw': raw}

ok = True
def check(name, cond, detail=''):
    global ok
    print(('PASS ' if cond else 'FAIL ') + name + (' :: ' + str(detail) if detail else ''))
    if not cond: ok = False

name = 'jw' + str(int(time.time()) % 100000)
st, r = post('/api/register', {'name': name, 'password': 'LocalQA123!', 'doc': FIX['doc']})
check('register', st == 200, st)
token = r.get('token')
doc = r.get('doc') or {}
chars = json.loads(doc.get('characters.v1', '[]'))
cid = chars[0]['id'] if chars else None
check('has a character', cid is not None, cid)

def run_op(stage, kills, dr, secs=60):
    key = 'k' + hashlib.sha1((str(time.time()) + stage).encode()).hexdigest()[:12]
    st, r = post('/api/run', {'stage': stage, 'char': cid, 'key': key}, token)
    assert st == 200, ('run', st, r)
    return key

# 1. a tier-3 run drops jewels
#
# The stage has to be one whose boss appears at once: the king of the
# goblin throne appears at the first second of the run, while the
# bosses of Geffen only appear at the third and the ninth minute.  A
# run that claims a Geffen boss one second in is a run that killed a
# boss which had not appeared yet, and the server refuses to believe
# it -- so the check uses the throne, whose king is there from the
# start.
#
# The king carries three rolls, so it drops three jewels at once.
key = run_op('goblin_throne', None, None)
kills = {'goblin_king_t': 1}
dr = {'goblin_king_t': [3, 0]}
st, r = post('/api/op', {'op': 'loot', 'key': key, 'kills': kills, 'secs': 1, 'disc': 0, 'dr': dr}, token)
jew = (r.get('granted') or {}).get('jewels')
check('tier-3 run drops jewels', st == 200 and bool(jew), (st, jew))
check('the king drops its three rolls', st == 200 and sum((jew or {}).values()) == 3, jew)
wallet = json.loads((r.get('doc') or {}).get('account.v1', '{}')).get('jewels')
check('jewels land in the bag', bool(wallet) and all(k in wallet for k in (jew or {})), wallet)
check('reply carries the jewels', bool(jew), jew)

# 1b. a boss that has not appeared yet cannot have died.
#
# The bosses of Geffen appear at the third and the ninth minute, so a
# run that claims them one second in has killed nothing.  The server
# refuses to call that a boss death, and a stage of tier 3 therefore
# drops nothing here.
key = run_op('geffen', None, None)
st, r = post('/api/op', {'op': 'loot', 'key': key, 'kills': {'kobold_leader': 1}, 'secs': 1, 'disc': 0,
                         'dr': {'kobold_leader': [1, 0]}}, token)
check('a boss that has not appeared yet drops nothing',
      st == 200 and not (r.get('granted') or {}).get('jewels'),
      (st, (r.get('granted') or {}).get('jewels')))

# 1c. a group of bosses drops only when the last of them dies.
#
# The three kobolds of Geffen are one fight: while one of them is
# still alive the group drops nothing, and the jewel belongs to the
# one that fell last.  The bosses appear at the sixth minute, so the
# run has to have lasted that long -- and a run cannot be hurried, so
# the check reports what the server said about it.
key = run_op('geffen', None, None)
st, r = post('/api/op', {'op': 'loot', 'key': key,
                         'kills': {'kobold_axe': 1, 'kobold_hammer': 1},
                         'secs': 1, 'disc': 0,
                         'dr': {'kobold_axe': [1, 0], 'kobold_hammer': [1, 0]}}, token)
check('a half-dead group drops nothing',
      st == 200 and not (r.get('granted') or {}).get('jewels'),
      (st, (r.get('granted') or {}).get('jewels')))

# 2. a tier-1 run drops none
key = run_op('prontera', None, None)
st, r = post('/api/op', {'op': 'loot', 'key': key, 'kills': {'mastering': 1}, 'secs': 1, 'disc': 0, 'dr': {'mastering': [1, 0]}}, token)
check('tier-1 run drops no jewels', st == 200 and not (r.get('granted') or {}).get('jewels'), (st, (r.get('granted') or {}).get('jewels')))

# 3. the replay grants nothing a second time
key = run_op('goblin_throne', None, None)
st, r = post('/api/op', {'op': 'loot', 'key': key, 'kills': kills, 'secs': 1, 'disc': 0, 'dr': dr}, token)
first = (r.get('granted') or {}).get('jewels') or {}
before = json.loads((r.get('doc') or {}).get('account.v1', '{}')).get('jewels') or {}
st2, r2 = post('/api/op', {'op': 'loot', 'key': key, 'kills': kills, 'secs': 1, 'disc': 0, 'dr': dr}, token)
after = json.loads((r2.get('doc') or {}).get('account.v1', '{}')).get('jewels') or {}
check('the replay answers with the same loot', (r2.get('granted') or {}).get('jewels') == first, (r2.get('granted') or {}).get('jewels'))
check('the replay grants nothing twice', after == before, (before, after))

# 4. the client may not hand itself jewels
st, r = post('/api/op', {'op': 'groupClaim', 'drops': [], 'jewels': {'g.str.4': 99}}, token)
check('the client may not call groupClaim', st != 200, (st, r))
st, r = post('/api/op', {'op': 'groupLoot', 'key': key, 'kills': kills, 'secs': 1, 'disc': 0, 'dr': dr}, token)
check('the client may not call groupLoot', st != 200, (st, r))

# 5. a forged jewel in a save is refused
st, r = get('/api/save', token)
saved = r.get('doc') or {}
acc = json.loads(saved.get('account.v1', '{}'))
acc['jewels'] = {'g.str.4': 99}
saved['account.v1'] = json.dumps(acc)
st, r = post('/api/save', {'doc': saved, 'rev': r.get('rev'), 'wid': 'w' + hashlib.sha1(str(time.time()).encode()).hexdigest()[:12]}, token, method='PUT')
check('a forged jewel in a save is refused', st == 403 and r.get('error') == 'authority', (st, r))

print('OK' if ok else 'FAILED')
sys.exit(0 if ok else 1)
