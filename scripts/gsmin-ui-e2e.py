#!/usr/bin/env python3
"""Acceptance for the Gearscore the stage gate reads.

The stage list has a Gearscore requirement per map: `payon` needs 135,
`geffen` needs 280, and so on.  The gate compares the character's
Gearscore against that number, so the number the server publishes has to
be the very same one the client computes, or the gate would lock a
player out of a stage they have earned, or let one in too early.

The client computes the Gearscore from the equipped gear and the
carried pet every time it draws the panel (`hl(char)` in the 12-01
build), and the server never stores it.  So the check is not "the server
has a Gearscore field": it is "the number the server hands out is the
number the client's own rule produces".

This drives the real page in a real browser against the disposable QA
stack:

  1. a player with no gear has a Gearscore of 0, and the stage that
     needs 20 is locked with the requirement shown unmet
  2. the same player with a real weapon equipped has a Gearscore above
     0, and the stage list shows that exact number
  3. the Gearscore the stage panel shows is the Gearscore the server
     published, so the gate reads the authoritative number

The gear is earned through a settled run, because the starter pieces
are worth no Gearscore at all: a forged piece would prove nothing.

Usage:  python3 scripts/gsmin-ui-e2e.py
Env:    COFFEE_UI_URL  (default http://127.0.0.1:8799/)
"""

import importlib.util
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request

# The guard runs before the third-party modules are imported: it has to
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

os.environ.setdefault('COFFEE_UI_URL', 'http://127.0.0.1:8799/')

BASE = os.environ['COFFEE_UI_URL']
HOST = BASE.split('://', 1)[1].split('/', 1)[0]

# The browser suites log in and write saves, so they must not be aimed at
# the production deployment.
_guard.require_isolated_http(BASE)

import websocket

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = _guard.find_root(__file__)
API = 'http://' + HOST + '/api/'

RESULTS = []


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


lobby = _load('lobby', HERE + '/lobby-ui-e2e.py')
arena = lobby.arena


def isolated_tab(base):
    """Open a tab in a browser context of its own."""
    version = json.load(urllib.request.urlopen(
        'http://127.0.0.1:18800/json/version', timeout=10))
    ws = websocket.create_connection(version['webSocketDebuggerUrl'], timeout=30)
    counter = [0]

    def command(method, params=None):
        counter[0] += 1
        rid = counter[0]
        ws.send(json.dumps({'id': rid, 'method': method,
                            'params': params or {}}))
        while True:
            message = json.loads(ws.recv())
            if message.get('id') == rid:
                return message.get('result', {})

    context = command('Target.createBrowserContext')['browserContextId']
    target = command('Target.createTarget',
                     {'url': base, 'browserContextId': context})['targetId']
    ws.close()
    tab = arena.Tab(target)
    tab.setup()
    return tab, target, context, ws


def close_isolated(target, context, ws):
    try:
        urllib.request.urlopen(
            urllib.request.Request('http://127.0.0.1:18800/json/close/' + target),
            timeout=5)
    except Exception:
        pass
    try:
        counter = [0]

        def command(method, params=None):
            counter[0] += 1
            rid = counter[0]
            ws.send(json.dumps({'id': rid, 'method': method,
                                'params': params or {}}))
            while True:
                message = json.loads(ws.recv())
                if message.get('id') == rid:
                    return message.get('result', {})

        command('Target.disposeBrowserContext',
                {'browserContextId': context})
    except Exception:
        pass
    try:
        ws.close()
    except Exception:
        pass


def check(label, cond, detail=''):
    RESULTS.append((label, bool(cond), detail))
    print('  [%s] %s%s' % ('PASS' if cond else 'FAIL', label,
                           (' -- ' + str(detail)) if detail else ''), flush=True)
    return bool(cond)


def api(action, body=None, token=None, method=None):
    headers = {'Content-Type': 'application/json'}
    if token:
        headers['x-session'] = token
    req = urllib.request.Request(
        API + action,
        data=None if body is None else json.dumps(body).encode(),
        headers=headers,
        method=method or ('POST' if body is not None else 'GET'))
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        raw = e.read().decode('utf8', 'replace')
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, raw


def make_account(tag):
    """Register an account with a character."""
    name = ('gsm' + tag + secrets.token_hex(3))[:16]
    character_id = 'gsmchar' + tag + secrets.token_hex(4)
    doc = {
        'characters.v1': json.dumps([{
            'id': character_id, 'slot': 0, 'name': 'GSM' + tag.upper(),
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
    status, account = api('register', {'name': name, 'password': 'LocalQA123!',
                                       'doc': doc})
    if status != 200:
        raise RuntimeError('register failed: %s %s' % (status, account))
    return {'id': account['id'], 'name': name, 'token': account['token'],
            'cid': character_id}


def earn_gear(account, stage='prontera'):
    """Earn real gear through a settled run.

    The starter pieces are worth no Gearscore, so the gear has to come
    from a run for the test to mean anything.
    """
    key = 'gsm-run-' + secrets.token_hex(8)
    api('run', {'stage': stage, 'char': account['cid'], 'key': key, 'mult': 1},
        account['token'])
    status, reply = api('op', {
        'op': 'loot', 'key': key, 'secs': 1,
        'kills': {'poring': 40, 'dragon_fly': 1},
        'dr': {'poring': [3, 1], 'dragon_fly': [1, 0]},
    }, account['token'])
    if status != 200:
        raise RuntimeError('loot failed: %s %s' % (status, reply))
    return (reply.get('granted') or {}).get('gear') or []


def equip(account, pieces):
    """Equip pieces through the server's own save path.

    The pieces are a map of slot to uid, so a character can wear a
    weapon and an armour at the same time.
    """
    status, saved = api('save', token=account['token'], method='GET')
    if status != 200:
        raise RuntimeError('save failed: %s' % status)
    doc = dict(saved['doc'])
    characters = json.loads(doc.get('characters.v1', '[]'))
    for character in characters:
        if character['id'] == account['cid']:
            character['equipped'] = dict(character.get('equipped') or {})
            for slot, uid in pieces.items():
                character['equipped'][slot] = uid
    doc['characters.v1'] = json.dumps(characters)
    status, reply = api('save', {
        'rev': saved['rev'], 'doc': doc,
        'wid': 'gsm-equip-' + secrets.token_hex(8),
    }, account['token'], 'PUT')
    if status != 200:
        raise RuntimeError('equip failed: %s %s' % (status, reply))


RULES = json.load(open(os.path.join(ROOT, 'client/rules.json')))
# The slots the character panel has: the first piece of each slot that
# a run drops is the one worn.
ITEM_SLOT = {}
for item_id, definition in RULES.get('items', {}).items():
    slot = definition.get('slot')
    if slot:
        ITEM_SLOT.setdefault(int(item_id), slot)


def server_gear_score(account_id):
    """The Gearscore the server computes for this account.

    The server publishes the Gearscore over the lobby socket and in the
    party panel; the number it computes is the one the stage gate has to
    agree with.  It is read from the server's own function rather than
    from the page, so the test compares two independent answers.
    """
    import subprocess
    r = subprocess.run(
        ('docker', 'exec', '-i', 'coffee-survivors-qa-web-1', 'python3', '-c',
         'import sys,json; sys.path.insert(0,"/app"); import standalone;'
         'print(standalone.player_gear_score(%d))' % account_id),
        capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise RuntimeError('gear score failed: %s' % r.stderr.strip())
    return int(r.stdout.strip())


def open_stages(tab):
    """Open the stage list and return the stage cards it shows.

    The expedition captain opens the stage list, the same way a player
    does it.
    """
    opened = tab.evaluate("""(()=>{const L=window.__lobby;if(!L)return 'no-lobby';
      const n=(L.npcs||[]).find(x=>x.id==='captain');if(!n)return 'no-npc';
      n.onTalk();return 'clicked';})()""")
    time.sleep(2)
    return opened, tab.evaluate("""(()=>{
      const cards=[...document.querySelectorAll('#stg-list .stg-card')];
      return JSON.stringify(cards.map(c=>({
        i:c.dataset.i, state:(c.querySelector('.stg-state')||{}).textContent,
      })));})()""")


def stage_requirements(tab, index):
    """The requirement list the stage panel shows for a stage."""
    tab.evaluate("""(()=>{
      const c=document.querySelector('#stg-list .stg-card[data-i="%s"]');
      if(c)c.click(); return 'ok';})()""" % index)
    time.sleep(1)
    return tab.evaluate("""(()=>{
      const reqs=[...document.querySelectorAll('#stg-detail .stg-req')];
      return JSON.stringify({
        reqs:reqs.map(r=>({text:r.textContent.replace(/\\s+/g,' ').trim(),
                            ok:r.classList.contains('ok')})),
        gs:(document.getElementById('stg-gs')||{}).textContent||'',
      });})()""")


def main():
    account = make_account('A')
    print('  account:', account['name'], flush=True)

    print('=== 1. 沒有裝備的 Gearscore ===', flush=True)
    tab, tid, context, ws = isolated_tab(BASE)
    try:
        lobby.login(tab, account)

        # The stage list shows the character's own Gearscore.
        opened, cards = open_stages(tab)
        check('the captain opens the stage list', opened == 'clicked', opened)
        check('the stage list opens', '"' in str(cards) and cards.strip() != '[]',
              cards)

        # `sewer` needs 20, so a character with no gear must see the
        # requirement unmet.
        sewer = stage_requirements(tab, '1')
        info = json.loads(sewer) if sewer.startswith('{') else {}
        gs_text = info.get('gs') or ''
        check('the stage panel shows the Gearscore of the character',
              '0' in gs_text, gs_text)

        unmet = [r for r in info.get('reqs', [])
                 if '20' in r['text'] and '0' in r['text']]
        check('the Gearscore requirement of the stage is listed',
              bool(unmet), info.get('reqs'))
        check('the Gearscore requirement is unmet without gear',
              bool(unmet) and not unmet[0]['ok'], unmet)

        print('=== 2. 穿上真裝備 ===', flush=True)
        gear = earn_gear(account)
        print('   earned %d pieces of gear' % len(gear), flush=True)
        pieces = {}
        for item in gear:
            item_id = item.get('itemId')
            if item_id is None:
                continue
            slot = ITEM_SLOT.get(item_id)
            if slot and slot not in pieces:
                pieces[slot] = item['uid']
        if 'weapon' not in pieces:
            check('the run drops a weapon', False, gear)
            raise SystemExit(1)
        equip(account, pieces)
        print('   equipped:', sorted(pieces), flush=True)

        print('=== 3. 換裝後的 Gearscore ===', flush=True)
        # A reload pulls the server's document, so the panel draws the
        # Gearscore the server computed.
        tab.evaluate('location.reload()', 8)
        time.sleep(14)
        for _ in range(20):
            if tab.evaluate("""(()=>{const s=document.querySelector('#slots');
              return !!(s&&s.querySelector('.slot'));})()""", 8):
                break
            tab.click('開始遊戲')
            time.sleep(2)
        for _ in range(20):
            if tab.evaluate("""(()=>{const s=document.querySelector('#slots');
              const sl=s&&s.querySelector('.slot[data-i="0"]');
              if(!sl) return 'no-slot'; sl.click(); return 'sel';})()""", 8) == 'sel':
                break
            time.sleep(1)
        time.sleep(2)
        for _ in range(20):
            if tab.evaluate("""(()=>{const b=document.getElementById('btn-play');
              if(!b) return 'no'; if(b.disabled) return 'disabled';
              b.click(); return 'ok';})()""", 8) == 'ok':
                break
            time.sleep(2)
        time.sleep(6)

        cards = open_stages(tab)
        sewer = stage_requirements(tab, '1')
        info2 = json.loads(sewer) if sewer.startswith('{') else {}
        gs_text2 = info2.get('gs') or ''
        print('   ', gs_text2, flush=True)
        check('the Gearscore is above zero with a weapon equipped',
              any(ch.isdigit() and ch != '0' for ch in gs_text2), gs_text2)

        # The number the panel shows has to be the number the server
        # computes: that is the number the stage gate compares against
        # `gsMin`.
        server_gs = server_gear_score(account['id'])
        shown = None
        for chunk in gs_text2.replace(':', ' ').split():
            if chunk.isdigit():
                shown = int(chunk)
                break
        check('the panel shows the Gearscore the server computes',
              server_gs is not None and shown == server_gs,
              'panel=%s server=%s' % (shown, server_gs))

        # The requirement the stage lists has to flip once the Gearscore
        # is over it: that is the gate the number feeds.
        sewer = stage_requirements(tab, '1')
        info3 = json.loads(sewer) if sewer.startswith('{') else {}
        gs_reqs = [r for r in info3.get('reqs', [])
                   if '20' in r['text'] and str(shown) in r['text']]
        check('the Gearscore requirement reads the new score',
              bool(gs_reqs), info3.get('reqs'))
        check('the Gearscore requirement is met over the threshold',
              bool(gs_reqs) and gs_reqs[0]['ok'] and shown >= 20,
              gs_reqs)

    finally:
        close_isolated(tid, context, ws)

    failed = [r for r in RESULTS if not r[1]]
    print('\n%d checks, %d failed' % (len(RESULTS), len(failed)), flush=True)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
