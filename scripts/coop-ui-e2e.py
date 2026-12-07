#!/usr/bin/env python3
"""Browser acceptance for the cooperative party run (two real players).

The protocol suite (scripts/coop-e2e.py) proves the wire format and the
authoritative loot settlement.  This drives the real page in two real
browsers, because the thing that actually broke for players was in the
client: it opened a *second* websocket for the run and silently degraded
to a solo run ("No se puede conectar con el grupo: juegas solo.").

Two tabs are opened against the same server on two origins (127.0.0.1 and
localhost), so each keeps its own localStorage session.  The test then
walks the real flow:

  1. both players join the plaza and see each other
  2. A invites B, B accepts -> both show a 2-member party
  3. A proposes the trip, both ready up -> partyStart on both
  4. both enter the run and each shows the other as a run mate
  5. neither client degrades to the solo fallback
  6. the run chat relays in both directions
  7. the run timer keeps advancing (the world is live)

Usage:  python3 scripts/coop-ui-e2e.py
Env:    COFFEE_UI_URL  (default http://127.0.0.1:8799/)
"""

import importlib.util
import json
import os
import sys
import time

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
BASE_B = os.environ.get('COFFEE_UI_URL_B') or BASE.replace('127.0.0.1', 'localhost')

# The browser suites log in and write saves, so they must not be aimed at
# the production deployment.
_guard.require_isolated_ui((BASE, BASE_B))

HERE = os.path.dirname(os.path.abspath(__file__))

RESULTS = []


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


arena = _load('arena', HERE + '/arena-e2e.py')
lobby = _load('lobby', HERE + '/lobby-ui-e2e.py')
e2e = lobby.e2e

# Every toast the client shows is recorded, so the solo fallback
# ("juegas solo") can be looked for after the fact: the toast is removed
# from the DOM after 2.7s, which is too short to poll for.
TOAST_RECORDER = """
(function(){
  if(window.__toastRec) return;
  window.__toastRec=[];
  const grab=n=>{ if(n && n.nodeType===1 && n.classList &&
      n.classList.contains('toast')) window.__toastRec.push(n.textContent||''); };
  const mo=new MutationObserver(ms=>{ for(const m of ms) for(const n of m.addedNodes) grab(n); });
  const start=()=>{ try{ mo.observe(document.documentElement,{childList:true,subtree:true}); }catch(e){} };
  if(document.documentElement) start(); else document.addEventListener('DOMContentLoaded',start);
})();
"""

FRIEND_ID = """(() => {
  const g = window.__lobby;
  if (!g) return '(no-lobby)';
  for (const [id, o] of g.others) {
    if (o.name === %s) return String(id);
  }
  return '(not-found)';
})()"""

PARTY_SIZE = """(() => {
  const g = window.__lobby;
  if (!g || !g.party) return 0;
  return g.party.members ? g.party.members.length : 0;
})()"""

RUN_STATE = """(() => {
  const g = window.__lobby;
  const mates = document.querySelectorAll('#run-labels .run-mate');
  const rows = document.querySelectorAll('#run-party .rp-row');
  // The client hides a mate's name label when its sprite failed to load
  // ("label.hidden = !avatar.player"), so the label element exists either
  // way.  Counting labels proves nothing: the avatar has to be *visible*.
  const visibleMates = [...mates].filter(n => {
    if (n.hidden) return false;
    const s = getComputedStyle(n);
    return s.display !== 'none' && s.visibility !== 'hidden' && s.opacity !== '0';
  }).length;
  return JSON.stringify({
    mates: mates.length,
    visibleMates: visibleMates,
    hiddenMates: mates.length - visibleMates,
    rows: rows.length,
    waiting: (() => { const w = document.getElementById('party-wait');
      return !!(w && !w.classList.contains('hidden')); })(),
    timer: (document.querySelector('#timer') || {}).innerText || '',
    kills: (document.querySelector('#kills') || {}).innerText || '',
    chat: (document.querySelector('#run-chat .rc-log') || {}).innerText || '',
    toasts: window.__toastRec || [],
  });
})()"""


def check(label, ok, detail=''):
    print(('  PASS  ' if ok else '  FAIL  ') + label +
          (('  -- ' + detail) if (detail and not ok) else ''), flush=True)
    RESULTS.append(bool(ok))
    return ok


def wait_for(fn, timeout=45, step=1.0):
    end = time.time() + timeout
    last = None
    while time.time() < end:
        last = fn()
        if last:
            return last
        time.sleep(step)
    return last


def setup_tab(tab):
    tab.setup()
    tab.send("Page.addScriptToEvaluateOnNewDocument", {"source": TOAST_RECORDER})


def new_tab(base):
    """Open a tab on its own origin and install the toast recorder."""
    import urllib.parse
    import urllib.request
    req = urllib.request.Request(
        'http://127.0.0.1:18800/json/new?' + urllib.parse.quote(base), method='PUT')
    try:
        tid = json.load(urllib.request.urlopen(req, timeout=15))['id']
    except Exception:
        req = urllib.request.Request(
            'http://127.0.0.1:18800/json/new?' + urllib.parse.quote(base))
        tid = json.load(urllib.request.urlopen(req, timeout=15))['id']
    tab = arena.Tab(tid)
    setup_tab(tab)
    return tab, tid


# The dialog buttons are translated by the client (d("Aceptar"), d("¡Listo!")),
# so the label depends on the language the page is running in.  The accept
# button is always the *last* one and always carries the "primary" class:
#   party ask  -> [Reject, Accept(primary)]
#   trip ask   -> [No,     Ready(primary)]
# The tests therefore select the primary button instead of a literal label.
DIALOG_PRIMARY = """(()=>{
  const bs=[...document.querySelectorAll('#npc-dialog button')]
    .filter(b=>!b.disabled);
  if(!bs.length) return 'no-btn';
  const p=bs.find(b=>b.classList.contains('primary'));
  const b=p||bs[bs.length-1];
  b.click(); return 'ok';})()"""


def click_dialog(tab, label=None, timeout=40):
    """Click the accept/primary button inside the npc dialog.

    `label` is only a hint: the client translates its button labels, so the
    primary button is selected by class instead of by text.
    """
    expr = DIALOG_PRIMARY
    end = time.time() + timeout
    last = ''
    while time.time() < end:
        last = tab.evaluate(expr, 6)
        if last in ('ok', 'no-btn', 'disabled'):
            return last
        time.sleep(1.0)
    return 'timeout:' + str(last)


def run_state(tab):
    raw = tab.evaluate(RUN_STATE, 10)
    if not raw or raw.startswith('('):
        return None
    try:
        return json.loads(raw)
    except Exception:
        return None


def main():
    print('=== 1. 建立兩個測試帳號 ===', flush=True)
    a = e2e.make_account('CA')
    b = e2e.make_account('CB')
    print('  A:', a['id'], a['char'], flush=True)
    print('  B:', b['id'], b['char'], flush=True)

    ta, ida = new_tab(BASE)
    tb, idb = new_tab(BASE_B)
    try:
        print('=== 2. 兩個分頁登入並進大廳 ===', flush=True)
        lobby.login(ta, a)
        lobby.login(tb, b)
        check('兩個分頁都進了大廳',
              bool(ta.evaluate("""(()=>{const g=window.__lobby;
                return !!(g&&typeof g.myId==='number'&&g.myId>=0);})()""")) and
              bool(tb.evaluate("""(()=>{const g=window.__lobby;
                return !!(g&&typeof g.myId==='number'&&g.myId>=0);})()""")))

        peer = wait_for(lambda: (ta.evaluate(FRIEND_ID % json.dumps(b['char']), 8) or '')
                        .strip(), timeout=40)
        check('A 在大廳看得到 B', peer and peer != '(not-found)', str(peer))

        print('=== 3. A 邀請 B → B 接受 ===', flush=True)
        print('  invite:', ta.evaluate("""(()=>{const g=window.__lobby;
          if(!g||!g.net)return 'no-net';
          g.net.send({t:'partyInvite', id:%s}); return 'sent';})()""" % peer), flush=True)
        asked = wait_for(lambda: tb.evaluate("""(()=>{const d=document.getElementById('npc-dialog');
          if(!d||d.classList.contains('hidden'))return '';
          return d.innerText||''})()""", 8), timeout=30)
        # The dialog text is translated too ("grupo" / "隊伍" / "グループ").
        check('B 收到邀請對話框',
              bool(asked) and any(k in asked.lower()
                                  for k in ('grupo', '隊伍', 'パーティ')),
              str(asked)[:120])
        print('  accept:', click_dialog(tb), flush=True)
        # The party size is read from the client state, so the wait returns
        # the member *count* (not a boolean) to be able to report it.
        def party_size(tab):
            raw = tab.evaluate(PARTY_SIZE, 8)
            try:
                return int(raw)
            except (TypeError, ValueError):
                return 0

        size_a = wait_for(lambda: party_size(ta) >= 2 and party_size(ta), timeout=30)
        size_b = wait_for(lambda: party_size(tb) >= 2 and party_size(tb), timeout=30)
        check('A 的 party 有 2 名成員', size_a >= 2, str(size_a))
        check('B 的 party 有 2 名成員', size_b >= 2, str(size_b))

        print('=== 4. A 提議副本 → 兩邊 ready → partyStart ===', flush=True)
        print('  propose:', ta.evaluate("""(()=>{const g=window.__lobby;
          if(!g)return 'no-lobby';
          g.proposeTrip({stage:'prontera',
            diff:{count:1,damage:1,hp:1,speed:1,events:1,bank:0}});
          return 'sent';})()"""), flush=True)
        time.sleep(3)
        ready_clicked = {}
        for label, tab in (('A', ta), ('B', tb)):
            r = click_dialog(tab)
            ready_clicked[label] = r
            print('  %s ready:' % label, r, flush=True)
            time.sleep(1.5)
        check('兩邊都按下「¡Listo!」',
              all(v == 'ok' for v in ready_clicked.values()), str(ready_clicked))

        def in_run(tab):
            st = run_state(tab)
            return bool(st and (st['waiting'] or st['mates'] >= 1))

        # partyStart starts the run: the client then shows the party wait
        # screen and finally the run mates.
        started = wait_for(lambda: in_run(ta) and in_run(tb), timeout=120, step=2)
        check('兩邊都收到 partyStart 並開跑', bool(started))

        print('=== 5. 進入副本：彼此看得到 ===', flush=True)
        sa = None
        sb = None
        deadline = time.time() + 150
        while time.time() < deadline:
            sa = run_state(ta)
            sb = run_state(tb)
            if sa and sb and sa['mates'] >= 1 and sb['mates'] >= 1:
                break
            time.sleep(4)
        print('  A state:', json.dumps({k: v for k, v in (sa or {}).items() if k != 'toasts'}), flush=True)
        print('  B state:', json.dumps({k: v for k, v in (sb or {}).items() if k != 'toasts'}), flush=True)
        # The mate has to be *drawn*, not merely listed: the label element
        # exists even when the sprite failed to load, and the client hides
        # the label in that case.
        check('A 在副本裡看到 B（run-mate 標籤可見）',
              bool(sa and sa.get('visibleMates', 0) >= 1),
              json.dumps(sa or {})[:200])
        check('B 在副本裡看到 A（run-mate 標籤可見）',
              bool(sb and sb.get('visibleMates', 0) >= 1),
              json.dumps(sb or {})[:200])
        check('A 沒有隊友 sprite 載入失敗（hidden 標籤 = 0）',
              bool(sa and sa.get('hiddenMates', 1) == 0),
              json.dumps(sa or {})[:200])
        check('B 沒有隊友 sprite 載入失敗（hidden 標籤 = 0）',
              bool(sb and sb.get('hiddenMates', 1) == 0),
              json.dumps(sb or {})[:200])
        check('A 有隊伍狀態列（run-party）', bool(sa and sa['rows'] >= 1))
        check('B 有隊伍狀態列（run-party）', bool(sb and sb['rows'] >= 1))

        print('=== 6. 沒有降級成單人 ===', flush=True)
        solo_a = [t for t in (sa or {}).get('toasts', []) if 'juegas solo' in t]
        solo_b = [t for t in (sb or {}).get('toasts', []) if 'juegas solo' in t]
        check('A 沒有出現「juegas solo」', not solo_a, str(solo_a))
        check('B 沒有出現「juegas solo」', not solo_b, str(solo_b))
        # Which side sees the "se une" toast depends on who connects to
        # /ws-run first, so this is reported, not asserted; the strong
        # assertion is that both sides see each other as a run mate.
        joined_a = [t for t in (sa or {}).get('toasts', []) if 'se une' in t]
        joined_b = [t for t in (sb or {}).get('toasts', []) if 'se une' in t]
        print('  有人收到加入提示:', bool(joined_a or joined_b), flush=True)

        print('=== 7. 副本計時器在走 ===', flush=True)
        t1 = (sa or {}).get('timer')
        time.sleep(6)
        sb2 = run_state(tb) or {}
        t2 = sb2.get('timer')
        check('B 的計時器有變化（世界是活的）', bool(t1) and bool(t2) and t1 != t2,
              '%s -> %s' % (t1, t2))

        print('=== 8. 組隊聊天雙向 relay ===', flush=True)
        def say(tab, text):
            return tab.evaluate("""(()=>{
              const root=document.getElementById('run-chat');
              if(!root) return 'no-run-chat';
              const inp=root.querySelector('input');
              const form=root.querySelector('form');
              if(!inp||!form) return 'no-input';
              inp.value=%s;
              form.dispatchEvent(new Event('submit',{cancelable:true,bubbles:true}));
              return 'sent';})()""" % json.dumps(text), 8)
        print('  A says:', say(ta, 'hello-from-A'), flush=True)
        time.sleep(3)
        print('  B says:', say(tb, 'hello-from-B'), flush=True)
        time.sleep(3)
        sa2 = run_state(ta) or {}
        sb3 = run_state(tb) or {}
        check('B 收到 A 的組隊訊息', 'hello-from-A' in (sb3.get('chat') or ''),
              (sb3.get('chat') or '')[-160:])
        check('A 收到 B 的組隊訊息', 'hello-from-B' in (sa2.get('chat') or ''),
              (sa2.get('chat') or '')[-160:])
    except Exception as error:
        import traceback
        traceback.print_exc()
        check('測試未拋出例外', False, str(error))
    finally:
        for tid in (ida, idb):
            try:
                import urllib.request
                urllib.request.urlopen(
                    urllib.request.Request('http://127.0.0.1:18800/json/close/' + tid), timeout=5)
            except Exception:
                pass

    print()
    failed = [i for i, ok in enumerate(RESULTS) if not ok]
    print('%d/%d 通過' % (len(RESULTS) - len(failed), len(RESULTS)), flush=True)
    return 0 if not failed else 1


if __name__ == '__main__':
    raise SystemExit(main())
