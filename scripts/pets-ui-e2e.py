#!/usr/bin/env python3
"""Browser acceptance for the pet eggs and the pet collection.

The protocol tests (`scripts/test-pets.py`) prove that the server owns
the collection: an egg hatches into a pet, the pet is written to
`pets.v1`, a forged pet is refused and an illegal evolution is ignored.

This drives the real page in a real browser, because the thing a player
sees is the pet tab of the character panel and the pet keeper's window:

  1. a player whose account owns a pet opens the plaza
  2. the character panel's Pets tab shows the pet, and the pet can be
     taken along, which shows up as the pet's Gearscore in the panel
  3. the pet keeper's window lists the pet and its accessory
  4. buying the accessory for a pet that is loyal enough costs 200 kafra
     and the server accepts it
  5. a pet that is not owned stays locked in the panel

Usage:  python3 scripts/pets-ui-e2e.py
Env:    COFFEE_UI_URL  (default http://127.0.0.1:8799/)
"""

import importlib.util
import json
import os
import secrets
import subprocess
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
    """Open a tab in a browser context of its own.

    The client keeps its account in localStorage under a fixed key, and
    every tab of the default profile shares that storage: a tab left over
    from an earlier run replaces the session, and the page then plays a
    different account than the one the test seeded.  A context of its own
    gives the tab a storage of its own.
    """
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
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def api_status(action, body=None, token=None, method=None):
    """Like `api`, but the HTTP status comes back too."""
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


DB = ('docker', 'exec', '-i', 'coffee-survivors-qa-db-1', 'psql',
      '-U', 'coffee', '-d', 'coffee', '-v', 'ON_ERROR_STOP=1', '-q', '-At')


def sql(query):
    r = subprocess.run(DB, input=query, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError('sql failed: %s' % r.stderr.strip())
    return r.stdout.strip()


def seed(account_id, pets, kafra=1000):
    """Give the browser account a pet collection and a kafra purse.

    The browser is driven against the disposable QA stack, so the state
    is written straight into its database rather than through the API:
    the API has no op for "give me this pet".

    A fresh account has no character, and the plaza needs one before the
    play button works, so a character is written alongside the pet.
    """
    now = int(time.time())
    character = {
        'id': 'petsuichar%d' % (now % 1000000),
        'slot': 0, 'name': 'PetUI', 'job': 'swordsman',
        'look': {'gender': 'm', 'hair': 1, 'hairColor': 0, 'cloth': 0},
        'createdAt': now * 1000,
        'record': {'bestTime': 0, 'bestLevel': 1, 'bestKills': 0,
                   'totalKills': 0, 'runs': 0, 'wins': 0, 'totalTime': 0},
        'level': 1, 'exp': 0, 'jobLevel': 1, 'jobExp': 0, 'talents': {},
        'stats': {'str': 1, 'agi': 1, 'vit': 1, 'int': 1, 'dex': 1, 'luk': 1},
        'equipped': {}, 'starterGiven': True, 'levelRules': 5,
    }
    account = {
        'inventory': [], 'cards': {}, 'kafra': kafra,
        'materials': {}, 'dust': 0, 'jewels': {}, 'unlocks': [],
    }
    doc = {
        'account.v1': json.dumps(account),
        'characters.v1': json.dumps([character]),
        'achievements.v1': '{}',
        'pets.v1': json.dumps({'pets': pets}),
    }
    value = json.dumps(doc).replace("'", "''")
    sql("UPDATE localro.accounts SET doc='%s'::jsonb, rev=rev+1 WHERE id=%d;"
        % (value, account_id))


def account_state(token):
    doc = api('save', token=token)['doc']
    return json.loads(doc['account.v1'])


def client_pets(token):
    """The pet collection the server holds for this account."""
    doc = api('save', token=token)['doc']
    return json.loads(doc.get('pets.v1') or '{"pets":{}}').get('pets', {})


RULES = json.load(open(os.path.join(ROOT, 'client/rules.json')))
sys.path.insert(0, ROOT)
import pets as pets_mod

MAX_MULT = 2.5


def drop_an_egg(token, char_id, stage='prontera', owned=()):
    """Play a run whose report drops exactly one egg.

    The server owns the egg roll, and the roll is derived from the run
    and from a salt only the server knows, so the kill at which the
    egg drops has to be computed against the account's own salt.  The
    salt is read out of the isolated QA database, the run id comes from
    the server, and the case plays exactly that many kills: the drop is
    certain rather than probable.

    A pet the account already owns never drops again, so the pets the
    account holds are excluded from the candidates.
    """
    import hashlib

    owned = set(owned or ())
    pool = {m for wave in RULES['stages'][stage].get('waves', [])
            for m in wave.get('pool', [])}
    pool |= {boss['id'] for boss in RULES['stages'][stage].get('bosses', [])}
    candidates = [m for m in sorted(pool)
                  if pets_mod.eligible_pet(RULES, m) is not None
                  and m not in owned]
    if not candidates:
        raise RuntimeError('no droppable monster in %s' % stage)

    key = 'petui-' + secrets.token_hex(8)
    body = {'stage': stage, 'char': char_id, 'key': key, 'mult': MAX_MULT}
    started = time.time()
    status, value = api_status('run', body, token)
    if status != 200:
        raise RuntimeError('run failed: %s %s' % (status, value))
    run_id = value['run']

    salt = sql("SELECT password_hash FROM localro.accounts WHERE id=%d;"
               % ACCOUNT_ID[0]) or ''
    salt = salt.split(':')[0] if ':' in salt else salt

    best = None
    for monster in candidates:
        chance = pets_mod.egg_chance(
            RULES['monsters'][monster],
            pets_mod.difficulty_factor({'mult': MAX_MULT}), 1)
        if chance <= 0:
            continue
        for index in range(1, 4001):
            if pets_mod.roll(run_id, monster, index, salt) < chance:
                if best is None or index < best[1]:
                    best = (monster, index)
                break

    if best is None:
        raise RuntimeError('no egg drops within 4000 kills')
    monster, index = best

    secs = max(10, -(-index // 100))
    waited = secs - 10 - (time.time() - started)
    if waited > 0:
        time.sleep(waited + 0.2)
    status, value = api_status('op', {'op': 'loot', 'key': key, 'secs': secs,
                                     'kills': {monster: index}, 'disc': 0}, token)
    if status != 200:
        raise RuntimeError('loot failed: %s %s' % (status, value))
    return monster, value


ACCOUNT_ID = [0]


def main():
    stamp = str(int(time.time()))
    acct = api('register', {'name': 'petsui' + stamp,
                            'password': 'LocalQA123!', 'doc': {}})
    token = acct['token']
    print('  account:', acct['name'], flush=True)

    # A poring that is loyal enough for its accessory (750), and a
    # lunatic that is not (100), so the window shows both states.
    seed(acct['id'], {
        'poring': {'intimacy': 800, 'at': 1},
        'lunatic': {'intimacy': 100, 'at': 1},
    }, kafra=1000)
    ACCOUNT_ID[0] = acct['id']
    print('  seeded: poring (800), lunatic (100), 1000 kafra', flush=True)

    tab, tid, context, ws = isolated_tab(BASE)
    try:
        print('=== 1. 進入遊戲 ===', flush=True)
        lobby.login(tab, acct)

        print('=== 2. 角色的 Pets 分頁 ===', flush=True)
        # The plaza's own character button opens the character panel.
        opened = tab.evaluate("""(()=>{
          const b=document.getElementById('lobby-char');
          if(!b)return 'no-button';
          b.click();
          return 'clicked';})()""")
        check('the plaza opens the character panel', opened == 'clicked', opened)
        time.sleep(2)

        panel = tab.evaluate("""(()=>{const e=document.getElementById('charpanel');
          return e?(e.getClientRects().length>0?'open':'hidden'):'none';})()""")
        check('the character panel is open', panel == 'open', panel)

        # The character panel has a Pets tab next to the equipment tab.
        opened = tab.evaluate("""(()=>{
          const btn=[...document.querySelectorAll('#charpanel .tab-btn[data-tab="pets"]')][0];
          if(!btn)return 'no-tab';
          btn.click();
          return 'clicked:'+btn.textContent.trim().slice(0,20);})()""")
        check('the character panel has a Pets tab', opened.startswith('clicked'), opened)
        time.sleep(2)

        count = tab.evaluate("""(()=>{const e=document.getElementById('cp-pet-count');
          return e?e.textContent.trim():'no-count';})()""")
        check('the Pets tab shows how many pets are owned',
              '/' in str(count), count)

        cells = tab.evaluate("""(()=>{
          const cells=[...document.querySelectorAll('#cp-pets .pet-cell')];
          return JSON.stringify({
            total:cells.length,
            owned:cells.filter(c=>!c.classList.contains('locked')).length,
            poring:!!document.querySelector('#cp-pets .pet-cell[data-pet="poring"]:not(.locked)'),
            lunatic:!!document.querySelector('#cp-pets .pet-cell[data-pet="lunatic"]:not(.locked)'),
            dokebi:!!document.querySelector('#cp-pets .pet-cell[data-pet="dokebi"]:not(.locked)'),
          });})()""")
        info = json.loads(cells) if cells.startswith('{') else {}
        check('the seeded pets are shown as owned',
              info.get('poring') and info.get('lunatic'), cells)
        check('a pet the account does not own stays locked',
              info.get('dokebi') is False, cells)

        print('=== 3. 帶著寵物 ===', flush=True)
        tab.evaluate("""(()=>{
          const c=document.querySelector('#cp-pets .pet-cell[data-pet="poring"]');
          if(c)c.click();
          return 'sel';})()""")
        time.sleep(1)
        tab.evaluate("""(()=>{
          const b=document.querySelector('#cp-pet-detail [data-pet-use]');
          if(b)b.click();
          return 'used';})()""")
        time.sleep(2)

        gs = tab.evaluate("""(()=>{
          const g=document.querySelector('#cp-pet-detail .gs');
          return g?g.textContent.replace(/\\s+/g,' ').trim():'no-gs';})()""")
        check('the panel shows the pet\'s Gearscore next to its name',
              gs.startswith('GS'), gs)

        carried = tab.evaluate("""(()=>{
          const c=document.querySelector('#cp-pets .pet-cell[data-pet="poring"]');
          return c?c.className:'no-cell';})()""")
        check('the pet is marked as the one being carried',
              'equipped' in str(carried), carried)

        print('=== 4. 寵物管理員 ===', flush=True)
        npc = tab.evaluate("""(()=>{const L=window.__lobby;if(!L)return 'no-lobby';
          const n=(L.npcs||[]).find(x=>x.id==='petkeeper');if(!n)return 'no-npc';
          n.onTalk();return n.name;})()""")
        check('the pet keeper is in the plaza', npc != 'no-npc', npc)
        time.sleep(2)

        visible = tab.evaluate("""(()=>{const s=document.getElementById('petkeeper');
          if(!s)return 'no-panel';
          return s.getClientRects().length>0?'open':'hidden';})()""")
        check('talking to the keeper opens the pet window', visible == 'open', visible)

        rows = tab.evaluate("""(()=>{
          const rows=[...document.querySelectorAll('#pk-list .chr-ach')];
          return JSON.stringify(rows.map(r=>r.textContent.replace(/\\s+/g,' ').trim()));})()""")
        check('the pet window lists the accessory of the owned pet',
              'poring' in str(rows).lower() or 'Poring' in str(rows), rows)

        print('=== 5. 買 accessory ===', flush=True)
        before = account_state(token).get('kafra')
        bought = tab.evaluate("""(()=>{
          const b=document.querySelector('#pk-list [data-acc="poring"]');
          if(!b)return 'no-button';
          if(b.disabled)return 'disabled';
          b.click();
          return 'clicked';})()""")
        time.sleep(3)
        after = account_state(token).get('kafra')
        pets = client_pets(token)
        check('the server accepted the accessory purchase',
              bought == 'clicked' and (pets.get('poring') or {}).get('acc'),
              '%s / pets=%s' % (bought, pets.get('poring')))
        check('the accessory cost 200 kafra',
              before == 1000 and after == 800, '%s -> %s' % (before, after))

        print('=== 6. 沒有寵物就不能買 ===', flush=True)
        refused = tab.evaluate("""(()=>{
          const b=document.querySelector('#pk-list [data-acc="lunatic"]');
          if(!b)return 'no-button';
          return b.disabled?'disabled':'enabled';})()""")
        check('the accessory of a pet that is not loyal enough is locked',
              refused in ('disabled', 'no-button'), refused)

        print('=== 7. 打怪掉蛋 ===', flush=True)
        # A run whose report drops an egg: the server decides the roll
        # and writes the pet into the account.
        char_id = json.loads(api('save', token=token)['doc']['characters.v1'])[0]['id']
        before_pets = client_pets(token)
        monster, granted = drop_an_egg(token, char_id, owned=before_pets)
        eggs = granted.get('granted', {}).get('eggs') or []
        check('the server granted the egg', len(eggs) == 1, eggs)
        pets = client_pets(token)
        check('the egg hatched into the pet in the account',
              monster in pets, list(pets))
        check('the hatched pet starts at the base intimacy',
              (pets.get(monster) or {}).get('intimacy') == 250, pets.get(monster))
        account = account_state(token)
        check('the egg is not a gear item',
              all(item.get('itemId') != eggs[0] for item in account.get('inventory', [])),
              account.get('inventory'))

        print('=== 8. 重載後新寵物還在 ===', flush=True)
        # The client keeps its copy of the collection in its own storage,
        # so a reload that does not pull the server's document would show
        # an old collection.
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

        tab.evaluate("""(()=>{const b=document.getElementById('lobby-char');
          if(b)b.click(); return 'ok';})()""")
        time.sleep(2)
        tab.evaluate("""(()=>{
          const btn=document.querySelector('#charpanel .tab-btn[data-tab="pets"]');
          if(btn)btn.click(); return 'ok';})()""")
        time.sleep(2)
        after = tab.evaluate("""(()=>{
          const cells=[...document.querySelectorAll('#cp-pets .pet-cell')];
          return JSON.stringify({
            owned:cells.filter(c=>!c.classList.contains('locked')).length,
            fresh:!!document.querySelector('#cp-pets .pet-cell[data-pet="%s"]:not(.locked)'),
          });})()""" % monster)
        info2 = json.loads(after) if after.startswith('{') else {}
        check('the pet the run dropped is in the panel after a reload',
              info2.get('fresh'), after)
        check('the panel shows three pets now',
              info2.get('owned') == 3, after)

    finally:
        close_isolated(tid, context, ws)

    failed = [r for r in RESULTS if not r[1]]
    print('\n%d checks, %d failed' % (len(RESULTS), len(failed)), flush=True)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
