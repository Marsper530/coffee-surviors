#!/usr/bin/env python3
"""Browser check for the lobby: peers render, move, and leave correctly.

The protocol tests cover the wire format, but the thing that actually
broke for players was in the client: it keys its `others` map by the id
from `join`, then looks peers up with the id from `moves` and `leave`.
When the server sent numbers in one frame and strings in another, the
client silently stopped tracking peers.  This drives the real page in
a real browser and asserts the visible result.

Two browser tabs are opened against the local server.  The second one
joins, and the first must show it; the second one then moves, and the
first must see the position change; the second one leaves, and the
first must see it go.

Usage: python3 scripts/lobby-ui-e2e.py
"""
import importlib.util
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from importlib.util import spec_from_file_location as _spec_from_file_location,module_from_spec as _module_from_spec

HERE = __file__.rsplit('/', 1)[0]

# The guard is loaded before the modules it protects: it has to refuse the
# production deployment before anything else is imported, because a missing
# module would otherwise hide the refusal behind an ImportError.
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

CDP = 'http://127.0.0.1:18800/json/list'
BASE = os.environ.get('COFFEE_UI_URL', 'http://127.0.0.1:8799/')
BASE_B = os.environ.get('COFFEE_UI_URL_B') or BASE.replace('127.0.0.1', 'localhost')

# The lobby suite logs in and writes saves, so it must not be aimed at the
# production deployment.  The check comes before the modules it protects
# are imported, because a missing module would otherwise hide the refusal.
_guard.require_isolated_ui((BASE, BASE_B))

import websocket


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


e2e = _load('e2e', HERE + '/multiplayer-e2e.py')
arena = _load('arena', HERE + '/arena-e2e.py')

# The second player uses a second origin so the two tabs keep independent
# localStorage sessions: the client stores the session under
# 'ro-survivors-session', and a storage event makes the other tab switch
# accounts, so both would end up connected as the same player.
# 'localhost' and '127.0.0.1' are different origins for the same server.
# The multiplayer helper talks over HTTP/WS; keep it on the same deployment
# as the browser page so a disposable QA stack is used end to end.
_e2e_host = BASE.split('://', 1)[1].split('/', 1)[0]
e2e.API = 'http://' + _e2e_host + '/api/'
e2e.WS = 'ws://' + _e2e_host + '/ws?l=1'


def new_tab(base=None):
    """Open a page target and return an arena-e2e Tab bound to it.

    Each player needs its own localStorage: the client keeps the session in
    'ro-survivors-session', and two tabs on the same origin overwrite each
    other's session, so both end up connected as the same account. Two
    ports on the same server are two origins, so they keep separate
    sessions without needing a separate browser profile.
    """
    target_base = base or BASE
    req = urllib.request.Request(
        'http://127.0.0.1:18800/json/new?' + urllib.parse.quote(target_base),
        method='PUT')
    try:
        tid = json.load(urllib.request.urlopen(req, timeout=15))['id']
    except Exception:
        req = urllib.request.Request(
            'http://127.0.0.1:18800/json/new?' + urllib.parse.quote(target_base))
        tid = json.load(urllib.request.urlopen(req, timeout=15))['id']
    tab = arena.Tab(tid)
    tab.setup()
    return tab, tid


def close_tab(tid):
    try:
        urllib.request.urlopen(
            urllib.request.Request('http://127.0.0.1:18800/json/close/' + tid),
            timeout=5)
    except Exception:
        pass


# The 12-01 client opens a '中文頻道' (Chinese channel) prompt on the first
# visit of a browser profile.  It is shown *after* the plaza connects, so a
# dismissal pass that runs once right after the play button misses it, and
# while it is up the client never joins a lobby.
#
# The 'hidden' class is not a reliable signal: the overlay is sometimes
# left without it while still being displayed.  The state is therefore read
# from the computed style, and the buttons are looked up by their label
# (they are translated, so the label differs per language).
DIALOG_STATE = """(()=>{
  const d=document.getElementById('npc-dialog');
  if(!d) return 'no-dialog';
  const st=getComputedStyle(d);
  if(st.display==='none'||st.visibility==='hidden'||!d.getClientRects().length)
    return 'closed';
  const bs=[...d.querySelectorAll('#npc-options button')];
  const later=bs.find(x=>x.textContent.trim()==='現在不要');
  if(later){later.click();return 'dismissed';}
  return 'other:'+bs.map(b=>b.textContent.trim()).join('|');})()"""


def dismiss_prompt(tab, rounds=12):
    """Close the first-visit prompt so it cannot block the lobby.

    The prompt shows up late, so this is called again while joining.
    """
    state = ''
    for _ in range(rounds):
        state = tab.evaluate(DIALOG_STATE, 8)
        if state == 'closed':
            return state
        if state.startswith('dismissed'):
            time.sleep(0.5)
            continue
        if state == 'no-dialog':
            return state
        # Some other dialog is up: let it be, the caller decides.
        return state
    return state


def login(tab, acct):
    """Sign the page in and walk it into the plaza.

    The client keeps its session in localStorage under
    'ro-survivors-session' as {token, id, name, guest}.  After the reload
    the page lands on the character select screen, so the slot has to be
    picked and the play button pressed before the plaza exists.
    """
    tab.evaluate("""(() => {
      localStorage.setItem('ro-survivors-session', %s);
      return 'set';
    })()""" % json.dumps(json.dumps({
        'token': acct['token'], 'id': acct['id'],
        'name': acct['name'], 'guest': False})))
    tab.evaluate('location.reload()', 8)
    time.sleep(14)

    # The splash screen has its own '開始遊戲！' button; behind it is the
    # character select screen.  The splash only appears once the assets
    # are loaded, and a second tab loads them slower than the first, so
    # the click is retried until the character select shows up.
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

    # The play button starts the run into the plaza.  It can be disabled
    # for a moment while the character is still being prepared, so the
    # click is retried too.
    played = ''
    for _ in range(20):
        played = tab.evaluate("""(()=>{const b=document.querySelector('#btn-play');
          if(!b) return 'no-btn'; if(b.disabled) return 'disabled'; b.click(); return 'play';})()""")
        if played == 'play':
            break
        time.sleep(2)
    print('    play:', played)
    time.sleep(16)

    # The prompt is shown late, so it is dismissed once here and then again
    # inside the join loop below.
    dismiss_prompt(tab)
    time.sleep(2)

    # The lobby picker is not shown automatically in 12-01: clicking the
    # status indicator ('#lobby-online') opens it while the client is
    # still offline.  Then pick a lobby and wait for the welcome frame.
    joined = ''
    for _ in range(40):
        # The first-visit prompt can pop up at any time before the client
        # connects, and it covers the lobby picker, so it is cleared first.
        prompt = dismiss_prompt(tab, rounds=3)
        tab.evaluate("""(()=>{const e=document.getElementById('lobby-online');
          if(e)e.click(); return 'clicked';})()""")
        time.sleep(1)
        picked = tab.evaluate("""(()=>{const b=document.querySelector(
          '#npc-dialog button[data-lb="1"]'); if(!b) return 'no-lobby-btn';
          b.click(); return 'lb1';})()""")
        state = tab.evaluate("""(()=>{const g=window.__lobby;
          return g&&typeof g.myId==='number'&&g.myId>=0?String(g.myId):''})()""")
        if state:
            joined = state
            break
        if prompt not in ('closed', 'no-dialog'):
            # A dialog is covering the picker; give the client a moment.
            time.sleep(1)
        time.sleep(1)
    time.sleep(6)
    if not joined:
        # Report it as a normal failure so the tabs still get closed.
        detail = tab.evaluate("""(()=>{const d=document.getElementById('npc-dialog');
          const vis=d&&getComputedStyle(d).display!=='none'&&d.getClientRects().length;
          return JSON.stringify({dialog: vis?(d.innerText||'').replace(/\\s+/g,' ').slice(0,120):null,
            body: document.body.className,
            lobby: !!window.__lobby,
            myId: window.__lobby ? window.__lobby.myId : null});})()""", 8)
        raise RuntimeError('the client never joined a lobby (myId stayed -1): %s' % detail)


def snapshot(tab):
    """The client's own view of the other players."""
    return tab.evaluate("""(() => {
      const g = window.__lobby;
      if (!g) return '(no-lobby)';
      const out = [];
      for (const [id, o] of g.others) {
        out.push({idType: typeof id, name: o.name ?? o.label?.textContent,
                  x: o.x, y: o.y});
      }
      return JSON.stringify({myIdType: typeof g.myId, others: out});
    })()""")

def parse(raw):
    if not raw or raw.startswith('('):
        return None
    try:
        return json.loads(raw)
    except Exception:
        return None


def main():
    a = e2e.make_account('UI')
    b = e2e.make_account('UJ')

    ta, ida = new_tab(BASE)
    tb, idb = new_tab(BASE_B)
    failures = []

    def check(label, cond, detail=''):
        print(('  PASS  ' if cond else '  FAIL  ') + label +
              (('  -- ' + detail) if (detail and not cond) else ''))
        if not cond:
            failures.append(label)

    try:
        print('  tab A:')
        login(ta, a)
        print('  tab B:')
        login(tb, b)

        sa = parse(snapshot(ta))
        check('lobby object present on first tab', sa is not None,
              str(snapshot(ta))[:120])
        if sa is None:
            return 1
        check('myId is a number', sa['myIdType'] == 'number',
              sa['myIdType'])

        # The lobby shows the character's name, not the account name.
        peer_name = b.get('char') or b['name']

        def find_peer():
            sa = parse(snapshot(ta))
            if not sa:
                return None, None
            for o in sa['others']:
                if o.get('name') == peer_name:
                    return sa, o
            return sa, None

        # The second tab joins the lobby; the first must show it.
        seen = False
        deadline = time.time() + 25
        while time.time() < deadline:
            sa, peer = find_peer()
            if peer is not None:
                seen = True
                break
            time.sleep(1)

        check('second player appears in the first tab', seen,
              'no peer rendered')
        if not seen:
            return 1

        check('peer key is a number', peer['idType'] == 'number',
              peer['idType'])
        check('peer has a real name', bool(peer['name']) and
              not str(peer['name']).startswith('guest-'),
              repr(peer['name']))

        # Move the second tab's avatar; the first must see the change.
        # The client's own sendPosition() is used, so the frame goes out
        # exactly the way a real player's movement does.
        before = (peer['x'], peer['y'])
        print('    move:', tb.evaluate("""(() => {
          const g = window.__lobby;
          if (!g) return 'no-lobby';
          g.player.x = g.player.x + 140;
          g.player.y = g.player.y + 90;
          g.lastSent = '';
          g.sendPosition(0);
          return 'sent ' + g.player.x + ',' + g.player.y;
        })()"""))
        moved = False
        deadline = time.time() + 25
        while time.time() < deadline:
            sa, peer = find_peer()
            if peer and (peer['x'], peer['y']) != before:
                moved = True
                break
            time.sleep(1)
        check('peer movement reaches the first tab', moved,
              'position never changed')

        # The second tab leaves; the first must drop it.
        tb.evaluate('window.__lobby?.net?.close()')
        dropped = False
        deadline = time.time() + 30
        while time.time() < deadline:
            sa, peer = find_peer()
            if sa is not None and peer is None:
                dropped = True
                break
            time.sleep(1)
        check('peer is removed when it leaves', dropped,
              'peer still listed')
    except RuntimeError as error:
        failures.append(str(error))
        print('  FAIL  ' + str(error))
    finally:
        close_tab(ida)
        close_tab(idb)

    print()
    if failures:
        print('%d check(s) failed: %s' % (len(failures), ', '.join(failures)))
        return 1
    print('all lobby UI checks passed')
    return 0


if __name__ == '__main__':
    import urllib.parse
    raise SystemExit(main())
