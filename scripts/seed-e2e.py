#!/usr/bin/env python3
"""The seed of a run, end to end.

Every roll of the settlement is a pure function of the seed of the run,
so the same run always settles the same way and two runs never settle
the same way.  The seed stays on the server: the official client
switches to its own seeded drop protocol as soon as the run reply
carries both a cap and a seed, and that protocol reports the drops in a
different shape than the server speaks.

This checks the things that have to hold:
  1. the run reply does not carry a seed, so the client stays on the
     protocol the server understands;
  2. a client that sends its own seed cannot pick the seed it wants;
  3. the settlement of the same run is the same every time;
  4. the settlement of another run is different.
"""
import json
import sys
import time
import urllib.request
import urllib.error

BASE = sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:8799'


def post(path, body, token=None, method='POST'):
    data = json.dumps(body).encode() if method != 'GET' else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={'Content-Type': 'application/json'})
    if token:
        req.add_header('x-session', token)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read().decode()
            return r.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try:
            return e.code, json.loads(raw) if raw else {}
        except Exception:
            return e.code, {'raw': raw}


def get(path, token=None):
    req = urllib.request.Request(BASE + path)
    if token:
        req.add_header('x-session', token)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read().decode()
            return r.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try:
            return e.code, json.loads(raw) if raw else {}
        except Exception:
            return e.code, {'raw': raw}


def signup(tag):
    """Register an account and give it a character, like the client does."""
    now = int(time.time() * 1000) % 100000000
    name = ('sd' + tag + str(now))[:16]
    st, acct = post('/api/register', {'name': name, 'password': 'LocalQA123!', 'doc': {}})
    if st != 200:
        print('register failed', st, acct)
        sys.exit(1)
    token = acct.get('token')
    st, saved = post('/api/save', {}, token, method='GET')
    if st != 200:
        print('save (read) failed', st, saved)
        sys.exit(1)
    doc = dict(saved.get('doc') or {})
    chars = json.loads(doc.get('characters.v1', '[]'))
    cid = 'sdchar' + tag + str(now)
    chars.append({
        'id': cid, 'slot': 0, 'name': 'SD' + tag.upper() + str(now % 10000),
        'job': 'swordsman', 'look': {'gender': 'm', 'hair': 1, 'hairColor': 0, 'cloth': 0},
        'createdAt': now, 'record': {'bestTime': 0, 'bestLevel': 1, 'bestKills': 0,
                                     'totalKills': 0, 'runs': 0, 'wins': 0, 'totalTime': 0},
        'level': 1, 'exp': 0, 'jobLevel': 1, 'jobExp': 0, 'talents': {},
        'stats': {'str': 1, 'agi': 1, 'vit': 1, 'int': 1, 'dex': 1, 'luk': 1},
        'equipped': {}, 'starterGiven': True, 'levelRules': 5,
    })
    doc['characters.v1'] = json.dumps(chars)
    st, saved = post('/api/save', {'rev': saved.get('rev'), 'doc': doc, 'wid': 'sd-fixture-' + cid}, token, method='PUT')
    if st != 200:
        print('save failed', st, saved)
        sys.exit(1)
    return token, cid, saved


def main():
    results = []

    def check(name, ok, detail=''):
        results.append((name, ok, detail))
        print(('  PASS  ' if ok else '  FAIL  ') + name + (('  ' + detail) if detail else ''))

    print('=== 1. 建立測試帳號 ===')
    token, char, acct = signup('a')
    print('  角色', char)

    def run(tok, key, char_id, extra=None):
        body = {'stage': 'payon_cave', 'char': char_id, 'key': key, 't3': 0}
        if extra:
            body.update(extra)
        return post('/api/run', body, tok)

    print('\n=== 2. run 回應不得帶 seed ===')
    st, body = run(token, 'seedrun1', char)
    print('  HTTP', st, json.dumps(body)[:240])
    check('run 回應沒有 seed', 'seed' not in body, 'seed=%r' % (body.get('seed'),))
    check('run 回應仍帶 cap', isinstance(body.get('cap'), dict), json.dumps(body.get('cap')))

    print('\n=== 3. client 不能自選 seed ===')
    st, body4 = run(token, 'seedrun3', char, {'seed': 42})
    check('client 送的 seed 被忽略', 'seed' not in body4, 'seed=%r' % (body4.get('seed'),))

    print('\n=== 4. 同一局重問，回應必須一樣 ===')
    st, again = run(token, 'seedrun1', char)
    check('同一局的回應沒有 seed', 'seed' not in again)
    check('同一局的 cap 不變', again.get('cap') == body.get('cap'))

    print('\n=== 5. 另一局，回應必須不同 ===')
    st, body2 = run(token, 'seedrun2', char)
    check('另一局仍然沒有 seed', 'seed' not in body2)

    print('\n=== 6. 另一個帳號也不能拿到 seed ===')
    token2, char2, _ = signup('b')
    st, body3 = run(token2, 'seedrun1', char2)
    check('不同帳號的回應也沒有 seed', 'seed' not in body3)

    print('\n=== 6. 結算本身 ===')
    # Two runs of the same stage, same monster, same drops: the seed is
    # the only thing that differs, so the quality sequence has to differ
    # too.  Without it every run of every account rolls the same dice.
    def settle(tok, key, char_id):
        body = {'op': 'loot', 'key': key, 'kills': {'zombie': 40}, 'dr': {'zombie': [4, 1]},
                'secs': 1, 'disc': 0.1}
        return post('/api/op', body, tok)

    st, first = settle(token, 'seedrun1', char)
    check('第一局結算成功', st == 200 and 'granted' in first, 'HTTP %s' % st)
    q1 = [g.get('quality') for g in (first.get('granted') or {}).get('gear', [])]
    i1 = [g.get('itemId') for g in (first.get('granted') or {}).get('gear', [])]
    print('  品質序列', q1)
    print('  裝備序列', i1)

    st, replay = settle(token, 'seedrun1', char)
    q2 = [g.get('quality') for g in (replay.get('granted') or {}).get('gear', [])]
    i2 = [g.get('itemId') for g in (replay.get('granted') or {}).get('gear', [])]
    check('重結算同一局得到相同品質', q1 == q2, '%s vs %s' % (q1, q2))
    check('重結算同一局得到相同裝備', i1 == i2)

    st, second = settle(token, 'seedrun2', char)
    q3 = [g.get('quality') for g in (second.get('granted') or {}).get('gear', [])]
    i3 = [g.get('itemId') for g in (second.get('granted') or {}).get('gear', [])]
    print('  第二局品質', q3)
    check('另一局得到不同品質序列', q1 != q3, '%s vs %s' % (q1, q3))
    # The pool of a monster can be small enough that the pieces repeat
    # themselves, so what has to differ is the settlement as a whole.
    check('另一局的掉落與第一局不同', (q1, i1) != (q3, i3), '%s/%s vs %s/%s' % (q1, i1, q3, i3))

    print('\n=== 結果 ===')
    bad = [n for n, ok, _ in results if not ok]
    print('%d/%d 通過' % (len(results) - len(bad), len(results)))
    if bad:
        print('失敗:', bad)
        sys.exit(1)


if __name__ == '__main__':
    main()
