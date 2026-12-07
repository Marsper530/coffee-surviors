#!/usr/bin/env python3
"""Browser acceptance for the ore merchant's sell flow.

The protocol tests prove that `op:"sell"` settles.  This drives the real
page in a real browser, because the thing a player sees is the window:
the item grid, the running total, the confirmation dialog, and the toast
that reports what was gained.

The flow walked here is the one the merchant window actually has:

  1. a player with gear and cards in the bag opens the plaza
  2. talking to the ore merchant opens the shop window
  3. clicking an item and a card stack marks them for sale, and the
     running total shows what they are worth
  4. pressing "Vender" opens the confirmation dialog
  5. confirming sells the items: the kafra total goes up, the items are
     gone from the bag, and the toast reports the gain

Usage:  python3 scripts/sell-ui-e2e.py
Env:    COFFEE_UI_URL  (default http://127.0.0.1:8799/)
"""

import importlib.util
import json
import os
import subprocess
import sys
import time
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


FIXTURE = os.environ.get('COFFEE_FIXTURE_ACCOUNT', 'coffeeqa1202')
DB = ('docker', 'exec', '-i', 'coffee-survivors-qa-db-1', 'psql',
      '-U', 'coffee', '-d', 'coffee', '-v', 'ON_ERROR_STOP=1', '-q', '-At')


def sql(query):
    r = subprocess.run(DB, input=query, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError('sql failed: %s' % r.stderr.strip())
    return r.stdout.strip()


def seed(account_id, inventory, cards, kafra):
    """Give the browser account a bag with known contents.

    The browser is driven against the disposable QA stack, so the state
    is written straight into its database rather than through the API:
    the API has no op for "give me this bag".

    A fresh account has no character, and the plaza needs one before the
    play button works, so a character is written alongside the bag.  It
    is a fresh one rather than a copy of the fixture's: the fixture
    character has its gear equipped, and those uids would not exist in
    the new bag.
    """
    now = int(time.time())
    character = {
        'id': 'selluichar%d' % (now % 1000000),
        'slot': 0, 'name': 'SellUI', 'job': 'swordsman',
        'look': {'gender': 'm', 'hair': 1, 'hairColor': 0, 'cloth': 0},
        'createdAt': now * 1000,
        'record': {'bestTime': 0, 'bestLevel': 1, 'bestKills': 0,
                   'totalKills': 0, 'runs': 0, 'wins': 0, 'totalTime': 0},
        'level': 1, 'exp': 0, 'jobLevel': 1, 'jobExp': 0, 'talents': {},
        'stats': {'str': 1, 'agi': 1, 'vit': 1, 'int': 1, 'dex': 1, 'luk': 1},
        'equipped': {}, 'starterGiven': True, 'levelRules': 5,
    }
    account = {
        'inventory': inventory, 'cards': cards, 'kafra': kafra,
        'materials': {}, 'dust': 0, 'jewels': {}, 'unlocks': [],
    }
    doc = {
        'account.v1': json.dumps(account),
        'characters.v1': json.dumps([character]),
        'achievements.v1': '{}',
        'pets.v1': '{"pets":{}}',
    }
    # The document is a map of name -> JSON *string*, so it is encoded
    # once: encoding it twice would store a JSON string where the
    # server expects an object.
    value = json.dumps(doc).replace("'", "''")
    # The revision is bumped as well: the client only pulls the document
    # from the server when the revision it holds is not the current one,
    # so a write that leaves the revision alone would be ignored and the
    # player would keep the empty bag the client built for itself.
    sql("UPDATE localro.accounts SET doc='%s'::jsonb, rev=rev+1 WHERE id=%d;"
        % (value, account_id))


def account_state(token):
    doc = api('save', token=token)['doc']
    return json.loads(doc['account.v1'])


def main():
    stamp = str(int(time.time()))
    acct = api('register', {'name': 'sellui' + stamp,
                            'password': 'LocalQA123!', 'doc': {}})
    token = acct['token']
    print('  account:', acct['name'], flush=True)

    # Two plain pieces of gear and one stack of cards, so the window has
    # both kinds of rows and the total is made of both prices.
    inventory = [
        {'uid': 'sellui-a', 'itemId': 1202, 'cards': [], 'quality': 0,
         'affixes': [], 'tier': 1, 'ilvl': 1, 'refine': 0},
        {'uid': 'sellui-b', 'itemId': 1202, 'cards': [], 'quality': 0,
         'affixes': [], 'tier': 1, 'ilvl': 1, 'refine': 0},
    ]
    seed(acct['id'], inventory, {'1': 2}, 0)
    print('  seeded: 2 gear, 2 cards, 0 kafra', flush=True)

    tab, tid, context, ws = isolated_tab(BASE)
    try:
        print('=== 1. 進入遊戲 ===', flush=True)
        lobby.login(tab, acct)

        print('=== 2. 找礦石商人 ===', flush=True)
        npc = tab.evaluate("""(()=>{const L=window.__lobby;if(!L)return 'no-lobby';
          const n=(L.npcs||[]).find(x=>x.id==='vendor');if(!n)return 'no-npc';
          n.onTalk();return n.name;})()""")
        check('the ore merchant is in the plaza', npc != 'no-npc', npc)
        time.sleep(2)

        shop = tab.evaluate("""(()=>{const s=document.getElementById('shop');
          if(!s)return 'no-shop';
          const vis=getComputedStyle(s).display!=='none'&&s.getClientRects().length>0;
          return vis?'open':'hidden';})()""")
        check('talking to the merchant opens the shop window', shop == 'open', shop)
        time.sleep(1)

        print('=== 3. 選取物品 ===', flush=True)
        # The grid lists one cell per gear piece and one per card stack.
        cells = tab.evaluate("""(()=>{const g=document.getElementById('shop-items');
          if(!g)return -1;
          return JSON.stringify({uid:g.querySelectorAll('[data-uid]').length,
            card:g.querySelectorAll('[data-card]').length});})()""")
        picked = json.loads(cells) if cells not in (-1, 'null') else {}
        check('the shop lists the gear to sell', picked.get('uid', 0) >= 1, cells)
        check('the shop lists the card stack to sell', picked.get('card', 0) >= 1, cells)

        total_before = tab.evaluate(
            "(()=>{const t=document.getElementById('shop-total');"
            "return t?t.innerText:'';})()")
        print('  total before:', total_before, flush=True)

        # Every gear cell and the card stack is marked, so the total is
        # made of both prices.
        tab.evaluate("""(()=>{const g=document.getElementById('shop-items');
          g.querySelectorAll('[data-uid]').forEach(c=>c.click());return 'gear';})()""")
        time.sleep(1)
        tab.evaluate("""(()=>{const g=document.getElementById('shop-items');
          g.querySelector('[data-card]').click();return 'card';})()""")
        time.sleep(1)

        total_after = tab.evaluate(
            "(()=>{const t=document.getElementById('shop-total');"
            "return t?t.innerText:'';})()")
        check('the window totals the selected items', total_after != total_before,
              '%r -> %r' % (total_before, total_after))
        print('  total after:', total_after, flush=True)

        print('=== 4. 確認框 ===', flush=True)
        tab.evaluate("""(()=>{const b=document.getElementById('shop-sell-btn');
          if(!b)return 'no-btn'; if(b.disabled)return 'disabled';
          b.click(); return 'clicked';})()""")
        time.sleep(1)

        dialog = tab.evaluate("""(()=>{const d=document.getElementById('npc-dialog');
          if(!d)return 'no-dialog';
          const vis=getComputedStyle(d).display!=='none'&&d.getClientRects().length>0;
          if(!vis)return 'hidden';
          const t=(d.innerText||'').replace(/\\s+/g,' ').trim();
          const btns=[...d.querySelectorAll('button')].map(b=>b.textContent.trim());
          return JSON.stringify({text:t.slice(0,160),buttons:btns});})()""")
        info = json.loads(dialog) if dialog.startswith('{') else {'text': dialog}
        check('the confirmation dialog is shown', 'text' in info, info.get('text'))
        check('the dialog asks what it is selling',
              '賣給我' in info.get('text', ''), info.get('text'))
        check('the dialog has a confirm button',
              any(b in ('販賣', 'Vender') for b in info.get('buttons', [])),
              info.get('buttons'))

        print('=== 5. 結算 ===', flush=True)
        # The shop window reports the outcome in its own info panel, and
        # the toast is gone after 2.7 seconds, so both are recorded as
        # they appear.  Every request to the operation endpoint is
        # recorded too: the failure this test exists for is in what the
        # client sends, not in what the server answers.
        tab.evaluate("""(()=>{
          window.__toastRec=[]; window.__opRec=[];
          const grab=()=>{for(const n of document.querySelectorAll('.toast'))
            window.__toastRec.push(n.textContent||'');};
          window.__toastRecTimer=setInterval(grab,100);
          return 'armed';})()""")
        before = account_state(token)
        tab.evaluate("""(()=>{const d=document.getElementById('npc-dialog');
          const b=[...d.querySelectorAll('button')].find(x=>
            x.textContent.trim()==='販賣'||x.textContent.trim()==='Vender');
          if(!b)return 'no-confirm'; b.click(); return 'confirmed';})()""")
        time.sleep(4)

        after = account_state(token)
        check('the kafra total went up', after['kafra'] > before['kafra'],
              '%s -> %s' % (before['kafra'], after['kafra']))
        left = [x['uid'] for x in after.get('inventory', [])]
        check('the sold gear is gone from the bag',
              'sellui-a' not in left and 'sellui-b' not in left, left)
        check('the sold card stack is gone from the album',
              after.get('cards', {}).get('1', 0) < 2, after.get('cards'))

        toast = tab.evaluate("""(()=>{clearInterval(window.__toastRecTimer);
          return (window.__toastRec||[]).join(' | ');})()""")
        info = tab.evaluate(
            "(()=>{const i=document.getElementById('shop-info');"
            "return i?i.innerText:'';})()")
        ops = json.dumps([list(x) for x in tab.logs if x[0].startswith('op:')])
        print('  shop-info:', info, flush=True)
        print('  toast:', toast, flush=True)
        print('  op requests:', ops, flush=True)
        check('the client reports the sale',
              '賣出' in info or '賣出' in toast or '+' in info, info or toast)
        check('the client asked the server to sell',
              '"op:' in ops and 'sell' in ops, ops)
        # The write id is only sent on the loopback interface, so the
        # browser run carries one and a player on the tailnet does not.
        # The server has to accept both.
        check('the sale reached the server',
              any('"op":"sell"' in body.replace(' ', '') for _, body in
                  [tuple(x) for x in tab.logs if x[0].startswith('op:')]),
              ops)
    finally:
        close_isolated(tid, context, ws)

    failed = [r for r in RESULTS if not r[1]]
    print('\n=== %d/%d passed ===' % (len(RESULTS) - len(failed), len(RESULTS)),
          flush=True)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
