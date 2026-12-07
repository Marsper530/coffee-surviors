"""The Gearscore of a party member, against a running local server.

The client never stores a Gearscore: it computes it from the equipped
gear and the carried pet every time it draws the panel (`hl(char)` in the
12-01 build).  The server used to read `char.gs`, a field the save format
does not have, so every party panel showed `GS 0`.

The test drives the real protocol: it registers an account, earns real
gear through a settled run, connects to the plaza, forms a party and
reads the party view the server sends.  The Gearscore in that view has to
be the number the original rule computes, not a zero.

The gear has to be real, because the rule gives a starter piece no
Gearscore at all (`eI()` returns 0 for a starter item), so a party of
freshly registered accounts would score zero for the right reason and
the test would prove nothing.

Usage:  python3 scripts/test-gearscore.py [base-url]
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
BASE=sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:8799'
_guard.require_isolated_http(BASE)

import json
import os
import secrets
import subprocess
import sys
from pathlib import Path
import threading
import time
import urllib.request


# The slot each piece of gear goes into, so the test can tell a weapon
# from a shield.
RULES = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    '..', 'client', 'rules.json'), encoding='utf8'))
SLOT = {str(item_id): definition.get('slot')
        for item_id, definition in (RULES.get('items') or {}).items()}
if not BASE.startswith('http'):
    BASE = 'http://' + BASE
WS = BASE.replace('http', 'ws') + '/ws?l=1'
# Default to the QA stack (8799), never to production (8787): this test
# registers accounts, and test accounts must stay in the isolated QA
# database.  Passing a base URL explicitly still works.


def http(path, payload=None, token=None, method='POST'):
    headers = {'content-type': 'application/json'}
    if token:
        headers['x-session'] = token
    request = urllib.request.Request(
        BASE + '/api/' + path, method=method,
        data=None if payload is None else json.dumps(payload).encode(),
        headers=headers)
    with urllib.request.urlopen(request, timeout=30) as reply:
        return json.load(reply)


class Client:
    def __init__(self, label, account, character_name):
        self.label = label
        self.account = account
        self.token = account['token']
        self.id = account['id']
        self.character_name = character_name
        self.socket = None
        self.frames = []
        self.lock = threading.Lock()
        self.alive = True

    def connect(self):
        # The websocket client is imported here, not at the top of the
        # file: a suite that cannot open a websocket still has to be
        # able to load, so that the guard can refuse the production
        # deployment before anything else fails.
        import websocket
        self.socket = websocket.create_connection(WS, timeout=60)
        threading.Thread(target=self._read, daemon=True).start()
        self.socket.send(json.dumps({
            't': 'hello', 'v': 16, 'token': self.token,
            'name': self.character_name,
            'look': {'job': 'swordsman'}, 'x': 0, 'y': 0, 'f': 0,
            'cn': 'zh-TW', 'lb': True}))
        time.sleep(1.2)

    def _read(self):
        while self.alive:
            try:
                frame = json.loads(self.socket.recv())
            except Exception:
                break
            with self.lock:
                self.frames.append(frame)

    def send(self, payload):
        self.socket.send(json.dumps(payload))

    def take(self, kind=None, timeout=8):
        end = time.time() + timeout
        while time.time() < end:
            with self.lock:
                for index, frame in enumerate(self.frames):
                    if kind is None or frame.get('t') == kind:
                        self.frames.pop(index)
                        return frame
            time.sleep(0.1)
        return None

    def drain(self):
        time.sleep(0.6)
        with self.lock:
            self.frames.clear()

    def close(self):
        self.alive = False
        try:
            self.socket.close()
        except Exception:
            pass


def make_account(tag):
    """Register an account with a character the server grants gear to."""
    name = ('gs' + tag + secrets.token_hex(3))[:16]
    character_id = 'gschar' + tag + secrets.token_hex(4)
    character_name = 'GS' + tag.upper() + secrets.token_hex(2).upper()
    # The document is registered with the character in it, the way the
    # game itself creates one.
    doc = {
        'characters.v1': json.dumps([{
            'id': character_id, 'slot': 0, 'name': character_name,
            'job': 'swordsman',
            'look': {'gender': 'm', 'hair': 1, 'hairColor': 0, 'cloth': 0},
            'createdAt': int(time.time() * 1000),
            'record': {'bestTime': 0, 'bestLevel': 1, 'bestKills': 0,
                       'totalKills': 0, 'runs': 0, 'wins': 0, 'totalTime': 0},
            'level': 1, 'exp': 0, 'jobLevel': 1, 'jobExp': 0, 'talents': {},
            'stats': {'str': 1, 'agi': 1, 'vit': 1, 'int': 1, 'dex': 1, 'luk': 1},
            'equipped': {}, 'levelRules': 5,
        }]),
        'account.v1': json.dumps({'inventory': [], 'cards': {}, 'kafra': 0,
                                  'materials': {}, 'unlocks': []}),
    }
    account = http('register', {'name': name, 'password': 'LocalQA123!', 'doc': doc})
    return {'id': account['id'], 'name': name, 'token': account['token'],
            'cid': character_id, 'char': character_name}


def earn_gear(account, stage='prontera'):
    """Earn real gear through a settled run.

    The starter pieces are worth no Gearscore, so the gear has to come
    from a run for the test to mean anything.
    """
    key = 'gs-run-' + secrets.token_hex(8)
    http('run', {'stage': stage, 'char': account['cid'], 'key': key, 'mult': 1},
         account['token'])
    body = {'op': 'loot', 'key': key, 'secs': 1,
            'kills': {'poring': 40, 'dragon_fly': 1},
            'dr': {'poring': [3, 1], 'dragon_fly': [1, 0]}}
    reply = http('op', body, account['token'])
    granted = reply.get('granted') or {}
    return granted.get('gear') or []


def equip(account, character_id, weapon_uid, tag):
    """Equip the weapon on the character, through the server's save path.

    A weapon_uid of None takes the weapon off again.
    """
    saved = http('save', token=account['token'], method='GET')
    doc = dict(saved['doc'])
    characters = json.loads(doc.get('characters.v1', '[]'))
    for character in characters:
        if character['id'] == character_id:
            character['equipped'] = dict(character.get('equipped') or {})
            if weapon_uid is None:
                character['equipped'].pop('weapon', None)
            else:
                character['equipped']['weapon'] = weapon_uid
    doc['characters.v1'] = json.dumps(characters)
    http('save', {'rev': saved['rev'], 'doc': doc,
                  'wid': 'gs-equip-' + tag + character_id}, account['token'], 'PUT')


def party_view(clients, settle=1.2):
    """The party view the server publishes to the members.

    The server republishes the party when a member changes its gear, so
    a view that is already in the buffer can be the one from before the
    change.  The newest frame wins, so what this returns is what the
    server says now.
    """
    time.sleep(settle)
    latest = None
    for client in clients:
        while True:
            frame = client.take('party', timeout=1)
            if frame is None:
                break
            if (frame.get('p') or {}).get('members'):
                latest = frame.get('p')
    return latest


def engine_gear_score(doc, character_id):
    """The Gearscore the original rule gives a character.

    The engine is the same one the server asks, so the test can say what
    the right answer is instead of only saying that the answer is not
    zero.  Without it the test cannot tell "the score of the character
    the player is on" from "the score of the character the save lists
    first": both are a number above zero.
    """
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
    ledger = os.path.join(root, 'scripts', 'native-ledger.mjs')
    body = {'doc': doc, 'body': {'op': 'gearScore', 'char': character_id},
            'run': None}
    result = subprocess.run(['node', ledger], input=json.dumps(body),
                            capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise RuntimeError(f'the engine refused the score: {result.stderr!r}')
    reply = json.loads(result.stdout)
    return reply.get('gs')


def account_doc(account):
    """The save the server holds for an account."""
    return http('save', token=account['token'], method='GET')['doc']


def make_two_character_account(tag):
    """Register an account that owns two characters.

    The first character is the one the save lists first, the second is
    the one the client plays.  They are different characters with
    different gear, so the Gearscore of the wrong one is visible.
    """
    name = ('gs2' + tag + secrets.token_hex(3))[:16]
    first_id = 'gsfirst' + tag + secrets.token_hex(4)
    second_id = 'gssecond' + tag + secrets.token_hex(4)
    first_name = 'First' + tag.upper() + secrets.token_hex(2).upper()
    second_name = 'Second' + tag.upper() + secrets.token_hex(2).upper()

    def one(cid, cname, slot):
        return {
            'id': cid, 'slot': slot, 'name': cname, 'job': 'swordsman',
            'look': {'gender': 'm', 'hair': 1, 'hairColor': 0, 'cloth': 0},
            'createdAt': int(time.time() * 1000),
            'record': {'bestTime': 0, 'bestLevel': 1, 'bestKills': 0,
                       'totalKills': 0, 'runs': 0, 'wins': 0, 'totalTime': 0},
            'level': 1, 'exp': 0, 'jobLevel': 1, 'jobExp': 0, 'talents': {},
            'stats': {'str': 1, 'agi': 1, 'vit': 1, 'int': 1, 'dex': 1, 'luk': 1},
            'equipped': {}, 'levelRules': 5,
        }

    doc = {
        'characters.v1': json.dumps([one(first_id, first_name, 0),
                                     one(second_id, second_name, 1)]),
        'account.v1': json.dumps({'inventory': [], 'cards': {}, 'kafra': 0,
                                  'materials': {}, 'unlocks': []}),
    }
    account = http('register', {'name': name, 'password': 'LocalQA123!', 'doc': doc})
    return {'id': account['id'], 'name': name, 'token': account['token'],
            'cid': second_id, 'char': second_name,
            'first_cid': first_id, 'first_char': first_name}


def main():
    print('=== 1. 建立兩個角色 ===', flush=True)
    leader_account = make_account('Lead')
    member_account = make_account('Mem')

    print('=== 2. 打一場拿到真裝備 ===', flush=True)
    gear = earn_gear(member_account)
    print(f'   拿到 {len(gear)} 件裝備', flush=True)
    if not gear:
        print('  FAIL  這局沒有掉到任何裝備，無法驗證 Gearscore')
        return 1
    # A weapon the character can wear, so the rule scores it.
    weapon = next((item for item in gear if item.get('itemId')), None)
    if weapon is None:
        print('  FAIL  掉到的裝備沒有 itemId')
        return 1
    equip(member_account, member_account['cid'], weapon['uid'], 'a')

    leader = Client('leader', leader_account, leader_account['char'])
    member = Client('member', member_account, member_account['char'])
    leader.connect()
    member.connect()
    assert leader.take('welcome'), 'the leader never reached the plaza'
    assert member.take('welcome'), 'the member never reached the plaza'
    leader.drain()
    member.drain()

    print('=== 3. 隊伍面板的 Gearscore ===', flush=True)
    leader.send({'t': 'partyInvite', 'id': member.id})
    ask = member.take('partyAsk', timeout=8)
    assert ask, 'the member never received the invitation'
    member.send({'t': 'partyReply', 'ok': True})
    time.sleep(1.2)

    view = party_view([member, leader], settle=0)
    assert view, 'the server never published a party view'
    members = view.get('members') or []
    assert len(members) == 2, f'expected two members, got {len(members)}'
    scores = {m['name']: m.get('gs') for m in members}
    print('   ', scores, flush=True)

    failures = 0
    member_gs = scores.get(member_account['char'])
    leader_gs = scores.get(leader_account['char'])

    if type(member_gs) is not int:
        print(f'  FAIL  裝備了武器的成員 gs 不是整數: {member_gs!r}')
        failures += 1
    elif member_gs <= 0:
        # A real weapon is worth something for a swordsman, so the
        # Gearscore cannot be zero.  Before the fix this was always 0.
        print(f'  FAIL  裝備了武器的成員 Gearscore 仍是 0: {member_gs}')
        failures += 1

    if type(leader_gs) is not int:
        print(f'  FAIL  沒有裝備的成員 gs 不是整數: {leader_gs!r}')
        failures += 1
    elif leader_gs != 0:
        print(f'  FAIL  沒有裝備的成員 Gearscore 應該是 0: {leader_gs}')
        failures += 1

    print('=== 4. 換裝後要重新計算 ===', flush=True)
    # The Gearscore follows the gear.  Two pieces of the same slot can be
    # worth the very same, so the test does not look for a weapon of a
    # different score: it takes the weapon off, which has to bring the
    # score back to zero, and puts it on again, which has to bring the
    # score back to what it was.
    def republish():
        time.sleep(0.5)
        characters = json.loads(
            http('save', token=member_account['token'], method='GET')['doc']['characters.v1'])
        member.send({'t': 'profile', 'p': characters[0]})
        time.sleep(1.2)
        after = party_view([member, leader])
        assert after, 'the server never published the party view again'
        return {m['name']: m.get('gs') for m in (after.get('members') or [])}

    equip(member_account, member_account['cid'], None, 'c')
    without = republish()
    print('    卸下武器:', without, flush=True)
    if without.get(member_account['char']) != 0:
        print('  FAIL  卸下武器後 Gearscore 不是 0')
        failures += 1

    equip(member_account, member_account['cid'], weapon['uid'], 'd')
    again = republish()
    print('    裝回武器:', again, flush=True)
    if again.get(member_account['char']) != member_gs:
        print(f'  FAIL  裝回武器後 Gearscore 不是原來的 {member_gs}')
        failures += 1

    print('=== 5. 隊伍面板的 Gearscore 屬於玩家正在玩的那個角色 ===', flush=True)
    # An account may own several characters.  The Gearscore the party
    # panel shows belongs to the character the player is on, not to the
    # first one of the save: taking the first one made a player who
    # played a second character see the score of a character they are
    # not playing.
    multi = make_two_character_account('Multi')
    multi_gear = earn_gear(multi)
    weapons = [item for item in multi_gear if item.get('itemId')]
    if len(weapons) < 2:
        print('  FAIL  這局沒有掉到兩件裝備，無法驗證多角色 Gearscore')
        failures += 1
    else:
        # The two characters get two *different* pieces, so the two
        # Gearscores differ and the panel cannot show the right number by
        # accident.  The first character is the one the save lists first:
        # before the fix the panel showed its score.
        first_weapon, second_weapon = weapons[0], weapons[1]
        equip(multi, multi['first_cid'], first_weapon['uid'], 'mf')
        equip(multi, multi['cid'], second_weapon['uid'], 'ms')
        doc = account_doc(multi)
        expected_first = engine_gear_score(doc, multi['first_cid'])
        expected_played = engine_gear_score(doc, multi['cid'])
        print(f'    帳號第一角色 {multi["first_char"]}: {expected_first}',
              flush=True)
        print(f'    正在玩的角色 {multi["char"]}: {expected_played}', flush=True)
        if expected_first == expected_played:
            print('  FAIL  這個測試案例分不出兩個角色，換一批裝備再試')
            failures += 1
        multi_client = Client('multi', multi, multi['char'])
        multi_client.connect()
        assert multi_client.take('welcome'), 'the multi-character player never reached the plaza'
        multi_client.drain()
        multi_leader = Client('mlead', leader_account, leader_account['char'])
        multi_leader.connect()
        assert multi_leader.take('welcome'), 'the leader never reached the plaza'
        multi_leader.drain()
        multi_leader.send({'t': 'partyInvite', 'id': multi['id']})
        ask = multi_client.take('partyAsk', timeout=8)
        assert ask, 'the multi-character player never received the invitation'
        multi_client.send({'t': 'partyReply', 'ok': True})
        time.sleep(1.2)
        multi_view = party_view([multi_client, multi_leader], settle=0)
        assert multi_view, 'the server never published the party view'
        multi_scores = {m['name']: m.get('gs') for m in (multi_view.get('members') or [])}
        print('    剛進廣場:', multi_scores, flush=True)

        # The client sends its sheet again whenever it comes back from a
        # run -- that is what the panel after a dungeon shows.  This is
        # the moment the server recomputes the score, and the moment it
        # used to take the first character of the save instead of the
        # character the player is on.
        sheet = next(c for c in json.loads(doc['characters.v1'])
                     if c['id'] == multi['cid'])
        multi_client.send({'t': 'profile', 'p': sheet})
        time.sleep(1.5)
        multi_view = party_view([multi_client, multi_leader], settle=0)
        assert multi_view, 'the server never published the party view again'
        multi_scores = {m['name']: m.get('gs') for m in (multi_view.get('members') or [])}
        print('    重送角色表後:', multi_scores, flush=True)
        played_gs = multi_scores.get(multi['char'])
        if played_gs != expected_played:
            print(f'  FAIL  隊伍面板顯示 {played_gs!r}，'
                  f'正在玩的角色應該是 {expected_played}')
            failures += 1
        if played_gs == expected_first:
            print(f'  FAIL  隊伍面板顯示的是帳號第一角色的 Gearscore '
                  f'({expected_first})')
            failures += 1
        multi_client.close()
        multi_leader.close()

    leader.close()
    member.close()
    print(f'\n=== 結果：{failures} 失敗 ===', flush=True)
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
