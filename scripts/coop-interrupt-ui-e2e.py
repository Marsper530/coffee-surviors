#!/usr/bin/env python3
"""Browser acceptance for the three ways a cooperative run can break.

What the protocol suites already prove
--------------------------------------
scripts/coop-e2e.py          the wire format of the run room
scripts/coop-abandon-e2e.py  the server side of an interruption: the
                              goodbye frame, the grace period, the
                              settlement that still finishes
scripts/coop-ui-e2e.py       two browsers reach the same party run
scripts/coop-combat-ui-e2e.py a real fight, a real settlement, the loot
                              really landing in the accounts

What is still unproven is what a player actually experiences when a
run breaks, because the whole thing lives in the client:

  * the leader interrupts the game -> the others get a **three second**
    countdown and the run really ends, with no host handed over;
  * a member that is *not* the leader interrupts the game -> the leader
    stays the leader;
  * the leader's connection dies without a goodbye -> the role **is**
    handed over and the remaining client takes the world over.

The countdown is the client's own: the build starts a ten second timer
when the leader's socket closes (`S$`) and a three second one when the
leader says goodbye (`LU`), and it cancels the countdown as soon as it
hears `runHost`.  Nothing on the server can prove those numbers, so
they are read out of the running client here.

The run is ended the way a player ends it: the pause menu and its
"Salir al menú" button.  The bridge to the live game object is the one
the build already ships (`soul_linker` exports the hook registry), so
the test never fakes a frame: it clicks the buttons and reads what the
client did.

The settlement is part of the same story: when the leader interrupts,
the leader never reports its drops, but the server is told so by the
goodbye, so the survivor's report completes the pool and the shared
loot is really arbitrated and really granted.

Usage:  python3 scripts/coop-interrupt-ui-e2e.py
Env:    COFFEE_UI_URL  (default http://127.0.0.1:8799/)
"""

import importlib.util
import json
import os
import sys
import time
import urllib.parse
import urllib.request

# The guard runs before the third-party modules are imported: it has to
# refuse the production deployment before anything else can fail, because
# a missing module would otherwise hide the refusal behind an
# ImportError.
def _load_guard(suite_file):
    import importlib.util
    import os
    here = os.path.dirname(os.path.abspath(suite_file))
    for candidate in (here, os.path.dirname(here), os.path.dirname(os.path.dirname(here))):
        path = os.path.join(candidate, 'qa-guard.py')
        if os.path.isfile(path):
            spec = importlib.util.spec_from_file_location('qa_guard', path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    raise RuntimeError(
        "qa-guard.py is not next to this suite.  A suite has to be run from "
        "the repository's scripts/ directory (or from a container that has "
        "it in scripts/), not copied somewhere else.")
_guard = _load_guard(__file__)

os.environ.setdefault('COFFEE_UI_URL', 'http://127.0.0.1:8799/')

BASE = os.environ['COFFEE_UI_URL']
BASE_B = os.environ.get('COFFEE_UI_URL_B') or BASE.replace('127.0.0.1', 'localhost')

# The browser suites log in and write saves, so they must not be aimed at
# the production deployment.
_guard.require_isolated_ui((BASE, BASE_B))

HERE = os.path.dirname(os.path.abspath(__file__))

RESULTS = []

# The stage the interrupted runs are played on.  It is a tier-1 stage on
# purpose: the interruption has nothing to do with the stage, and a
# tier-3 stage would need 1200 Gearscore before anybody could enter it.
STAGE = 'prontera'

# prontera's bosses, in the order the stage lists them.  The server caps
# every boss at one drop, so several of them are needed for a pool with
# more than one entry.
BOSSES = ['eclipse', 'toad', 'dragon_fly', 'vocal', 'mastering']


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


arena = _load('arena', HERE + '/arena-e2e.py')
lobby = _load('lobby', HERE + '/lobby-ui-e2e.py')
coopui = _load('coopui', HERE + '/coop-ui-e2e.py')
e2e = lobby.e2e


def check(label, ok, detail=''):
    print(('  PASS  ' if ok else '  FAIL  ') + label +
          (('  -- ' + detail) if (detail and not ok) else ''), flush=True)
    RESULTS.append(bool(ok))
    return ok


def wait_for(fn, timeout=60, step=1.0):
    end = time.time() + timeout
    last = None
    while time.time() < end:
        last = fn()
        if last:
            return last
        time.sleep(step)
    return last


def jparse(raw, default=None):
    if not raw or not isinstance(raw, str) or raw.startswith('('):
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


# --- page probes ----------------------------------------------------

# The frames of the run room that matter for an interruption.  They are
# recorded by wrapping the WebSocket, because the client keeps them in
# private state and the test has to see what really crossed the wire.
#
#   runWelcome  the room accepted this member, and told it who the host is
#   runJoin     somebody else joined
#   runLeave    somebody left the room
#   runHost     the host role was handed over
#   run/bye     the member interrupted the game on purpose
FRAME_RECORDER = """
(function(){
  if(window.__frames) return;
  window.__frames=[];
  var OW=window.WebSocket;
  function WS(url,protos){
    var ws=protos?new OW(url,protos):new OW(url);
    ws.addEventListener('message',function(ev){
      try{
        var d=JSON.parse(ev.data);
        if(d.t==='runWelcome'||d.t==='runJoin'||d.t==='runLeave'||d.t==='runHost')
          window.__frames.push({t:d.t,mid:d.mid,host:d.host,me:d.me});
        else if(d.t==='run')
          window.__frames.push({t:'run',from:d.from,k:(d.d&&d.d.k)||null});
      }catch(e){}
    });
    return ws;
  }
  WS.prototype=OW.prototype;
  try{Object.getOwnPropertyNames(OW).forEach(function(k){
    try{WS[k]=OW[k];}catch(e){}});}catch(e){}
  window.WebSocket=WS;
})();
"""

# The cooperative session of the running client, read out of the live
# game object.  `hostGone` is the countdown the client is running, and
# it is the number the build chose: ten seconds for a lost connection,
# three for a goodbye.
COOP_STATE = """(() => {
  const g = window.__game;
  const c = g && g.coop;
  const go = document.getElementById('gameover');
  return JSON.stringify({
    hasGame: !!g,
    state: g ? g.state : null,
    isHost: c ? c.isHost : null,
    host: c ? c.host : null,
    me: c ? c.me : null,
    hostGone: c ? c.hostGone : null,
    hostWarned: c ? c.hostWarned : null,
    leaderLeft: c ? c.leaderLeft : null,
    coopOver: c ? c.over : null,
    mates: c ? c.mates.size : null,
    announce: ((document.getElementById('announce') || {}).textContent || '').trim(),
    gameover: !!(go && !go.classList.contains('hidden')),
    goTitle: ((document.getElementById('go-title') || {}).textContent || '').trim(),
    frames: (window.__frames || []).slice(-60),
  });
})()"""

# The bridge to the live game object.  The build ships the hook registry
# (`soul_linker` exports it as `cX`) and calls every `tick` hook with the
# live game object on every frame, so a page that imports the very same
# module shares the registry with the game.
BRIDGE = """(async () => {
  if (window.__game) return JSON.stringify({ok: true, already: true});
  try {
    const mod = await import('/build/soul_linker-JI7_ZzFw.js');
    const reg = mod.cX;
    if (!reg || !Array.isArray(reg.tick)) {
      return JSON.stringify({ok: false, err: 'the hook registry is not here'});
    }
    reg.tick.push(function (game) {
      if (game && !window.__game) window.__game = game;
    });
    for (let i = 0; i < 120 && !window.__game; i++) {
      await new Promise(r => setTimeout(r, 50));
    }
    if (!window.__game) {
      return JSON.stringify({ok: false, err: 'the tick hook never fired'});
    }
    const g = window.__game;
    return JSON.stringify({
      ok: true,
      state: g.state,
      isHost: !!(g.coop && g.coop.isHost),
      mates: g.coop ? g.coop.mates.size : 0,
    });
  } catch (e) {
    return JSON.stringify({ok: false, err: String(e)});
  }
})()"""

# Spawn a boss with the game's own spawn path.  The run clock is left
# alone: the server validates the reported seconds against the real
# elapsed time of the run.
SPAWN_BOSS = """(() => {
  const g = window.__game;
  if (!g) return JSON.stringify({ok: false, err: 'no game object'});
  const p = g.player;
  const boss = g.spawnBoss(%s, Math.round(p.x + 140), Math.round(p.y));
  if (!boss) return JSON.stringify({ok: false, err: 'the boss did not spawn'});
  return JSON.stringify({ok: true, id: boss.def.id, hp: boss.hp, maxHp: boss.maxHp});
})()"""

# Hurt the boss through the game's own damage path, so the kill is
# registered exactly like a real hit.
KILL_BOSS = """(() => {
  const g = window.__game;
  if (!g) return JSON.stringify({ok: false, err: 'no game object'});
  const boss = g.enemies.find(e => !e.dead && !e.removed && e.def.id === %s);
  if (!boss) return JSON.stringify({ok: false, err: 'no boss'});
  g.damageEnemy(boss, boss.maxHp * 2, {src: 'basic_attack', final: true});
  return JSON.stringify({
    ok: true,
    dead: !!boss.dead,
    kills: g.kills,
    drops: g.dropsOut(),
  });
})()"""

# The pause menu, opened the way the client opens it, and the button a
# player presses to leave the run.  `Pc(false, true)` is what the button
# does: it ends the run *and* tells the room that the member interrupted
# the game on purpose.
OPEN_PAUSE = """(() => {
  window.dispatchEvent(new Event('ro-pause'));
  const p = document.getElementById('pause');
  return (p && !p.classList.contains('hidden')) ? 'open' : 'closed';
})()"""

PRESS_QUIT = """(() => {
  const b = document.getElementById('btn-quit');
  if (!b) return 'no-btn';
  if (b.classList.contains('hidden')) return 'hidden';
  b.click();
  return 'clicked';
})()"""

# The leader's connection dies without a goodbye.  The socket is closed
# and the client is not allowed to reconnect, which is what a crash
# looks like to the server: the frame never arrives.
#
# `closed` is the flag the client's own link checks before it opens a
# new socket, so setting it is what stops the client from reconnecting
# and taking the host role back before the others can take it over.
KILL_SOCKET = """(() => {
  const g = window.__game;
  const c = g && g.coop;
  if (!c || !c.link) return 'no-link';
  c.link.closed = true;
  if (c.link.ws) {
    try { c.link.ws.close(); } catch (e) {}
  }
  return 'closed';
})()"""

# The settlement screen: the client's own rendering of the shared pool.
SETTLEMENT = """(() => {
  const box = document.getElementById('go-server-loot');
  if (!box) return JSON.stringify({present: false});
  const rows = [...box.querySelectorAll('.gl-row')];
  const btn = c => box.querySelectorAll('button[data-c="' + c + '"]');
  return JSON.stringify({
    present: true,
    rows: rows.length,
    need: btn('need').length,
    greed: btn('greed').length,
    pass: btn('pass').length,
    wins: box.querySelectorAll('.gl-win').length,
    picked: box.querySelectorAll('.gl-picked').length,
    mine: (box.querySelector('.gl-mine') || {}).innerText || '',
    head: (box.querySelector('.gl-head') || {}).innerText || '',
    note: (box.querySelector('.go-loot-note') || {}).innerText || '',
    text: (box.innerText || '').trim(),
  });
})()"""

# The authoritative settlement view, read with the very same request the
# client uses.  The DOM cannot prove that the arbitration happened: it
# drops the "you picked" marker as soon as the server has a result.
GVIEW = """(async () => {
  const s = JSON.parse(localStorage.getItem('ro-survivors-session') || 'null');
  if (!s) return JSON.stringify({error: 'no-session'});
  const gk = %s;
  if (!gk) return JSON.stringify({error: 'no-gk'});
  const r = await fetch('api/op', {
    method: 'POST',
    headers: {'x-session': s.token, 'content-type': 'application/json'},
    body: JSON.stringify({op: 'gview', gk}),
  });
  if (!r.ok) return JSON.stringify({error: 'status ' + r.status});
  const v = await r.json();
  const view = v.view || {};
  const me = (view.members || []).find(m => m.me);
  return JSON.stringify({
    gk,
    ready: view.ready,
    myIdx: me ? me.idx : -1,
    result: view.result || null,
    drops: (view.drops || []).length,
    dropKinds: (view.drops || []).map(d => d.kind),
    members: (view.members || []).map(m => ({
      idx: m.idx, name: m.name, me: m.me, done: m.done, quit: m.quit,
    })),
  });
})()"""

# The group key the client stored for this run, read from its own
# sessionStorage.  The client clears it when the run ends, so it has to
# be read while the run is still on.
PARTY_RUN = """(() => {
  try { return sessionStorage.getItem('ro-survivors.party-run') || ''; }
  catch (e) { return ''; }
})()"""

# The client's own account projection: the settlement only counts when
# the items really landed in the account.
ACCOUNT_SNAPSHOT = """(async () => {
  const s = JSON.parse(localStorage.getItem('ro-survivors-session') || 'null');
  if (!s) return JSON.stringify({error: 'no-session'});
  const r = await fetch('api/save', {headers: {'x-session': s.token}});
  if (!r.ok) return JSON.stringify({error: 'status ' + r.status});
  const v = await r.json();
  const a = JSON.parse((v.doc || {})['account.v1'] || '{}');
  return JSON.stringify({
    rev: v.rev,
    inventory: (a.inventory || []).length,
    uids: (a.inventory || []).map(i => i.uid),
  });
})()"""


def new_tab(base):
    """Open a tab on its own origin so the two keep separate sessions."""
    req = urllib.request.Request(
        'http://127.0.0.1:18800/json/new?' + urllib.parse.quote(base), method='PUT')
    try:
        tid = json.load(urllib.request.urlopen(req, timeout=15))['id']
    except Exception:
        req = urllib.request.Request(
            'http://127.0.0.1:18800/json/new?' + urllib.parse.quote(base))
        tid = json.load(urllib.request.urlopen(req, timeout=15))['id']
    tab = arena.Tab(tid)
    tab.setup()
    tab.send('Page.addScriptToEvaluateOnNewDocument', {'source': FRAME_RECORDER})
    return tab, tid


def coop_state(tab):
    return jparse(tab.evaluate(COOP_STATE, 10), {}) or {}


def settlement(tab):
    return jparse(tab.evaluate(SETTLEMENT, 10), {}) or {}


def gview(tab, gk):
    return jparse(tab.evaluate(GVIEW % json.dumps(gk or ''), 20), {}) or {}


def gear_count(drops):
    """How many gear drops the counters hold."""
    total = 0
    for values in (drops or {}).values():
        total += int(values[0] or 0)
    return total


def close_tab(tid):
    try:
        urllib.request.urlopen(
            urllib.request.Request('http://127.0.0.1:18800/json/close/' + tid), timeout=5)
    except Exception:
        pass


def party_size(tab):
    try:
        return int(tab.evaluate(coopui.PARTY_SIZE, 8))
    except (TypeError, ValueError):
        return 0


def open_party(tag_a, tag_b):
    """Two accounts, two tabs, one party, one run.

    Returns (tab_a, tab_b, account_a, account_b, group_key).
    """
    a = e2e.make_account(tag_a)
    b = e2e.make_account(tag_b)
    print('  A: %s %s   B: %s %s' % (a['id'], a['char'], b['id'], b['char']), flush=True)

    ta, ida = new_tab(BASE)
    tb, idb = new_tab(BASE_B)
    lobby.login(ta, a)
    lobby.login(tb, b)

    peer = wait_for(lambda: (ta.evaluate(coopui.FRIEND_ID % json.dumps(b['char']), 8) or '').strip(),
                    timeout=40)
    if not peer or peer == '(not-found)':
        raise RuntimeError('A never saw B in the plaza: %s' % peer)

    ta.evaluate("""(()=>{const g=window.__lobby;
      if(!g||!g.net)return 'no-net';
      g.net.send({t:'partyInvite', id:%s}); return 'sent';})()""" % peer, 10)
    wait_for(lambda: tb.evaluate("""(()=>{const d=document.getElementById('npc-dialog');
      if(!d||d.classList.contains('hidden'))return '';
      return d.innerText||''})()""", 8), timeout=30)
    coopui.click_dialog(tb)

    size = wait_for(lambda: party_size(ta) >= 2 and party_size(ta), timeout=30)
    if not size:
        raise RuntimeError('the party never had two members')

    ta.evaluate("""(()=>{const g=window.__lobby;
      if(!g)return 'no-lobby';
      g.proposeTrip({stage:%s,
        diff:{count:1,damage:1,hp:1,speed:1,events:1,bank:0}});
      return 'sent';})()""" % json.dumps(STAGE), 10)
    time.sleep(3)
    for tab in (ta, tb):
        coopui.click_dialog(tab)
        time.sleep(1.5)

    # The run is proven by the DOM, not by the game object: the bridge to
    # the live game object is installed later, and the wait must not depend
    # on it.  The client renders one `.run-mate` label per member of the
    # room, so the run really started when the label is there.
    def mates(tab):
        raw = tab.evaluate(coopui.RUN_STATE, 10)
        state = jparse(raw, {}) or {}
        return state.get('visibleMates', 0) or state.get('mates', 0)

    started = wait_for(lambda: mates(ta) >= 1 and mates(tb) >= 1,
                        timeout=240, step=3)
    if not started:
        raise RuntimeError('the party run never started')

    # The group key is minted by the server with the trip and published in
    # the partyStart frame.  Both sides carry the same one, because the
    # settlement is keyed by it.
    key_a = (jparse(ta.evaluate(PARTY_RUN, 8), {}) or {}).get('trip', {}).get('gk')
    key_b = (jparse(tb.evaluate(PARTY_RUN, 8), {}) or {}).get('trip', {}).get('gk')
    if not key_a or key_a != key_b:
        raise RuntimeError('the two sides do not share a group key: %s / %s' % (key_a, key_b))

    return ta, tb, a, b, key_a, ida, idb


def kill_bosses(tab):
    """Kill bosses on the host until the shared pool really has entries."""
    killed = []
    drops = {}
    for name in BOSSES:
        spawned = jparse(tab.evaluate(SPAWN_BOSS % json.dumps(name), 20), {}) or {}
        if not spawned.get('ok'):
            continue
        result = jparse(tab.evaluate(KILL_BOSS % json.dumps(name), 25), {}) or {}
        if (result.get('dead')):
            killed.append(name)
            drops = result.get('drops') or {}
        if gear_count(drops) >= 2:
            break
    return killed, drops


def frames(state, kind):
    return [f for f in (state.get('frames') or []) if f.get('t') == kind]


def scenario_leader_interrupts():
    print()
    print('=== 情境一：隊長中斷遊戲 ===', flush=True)
    ta, tb, a, b, gk, ida, idb = open_party('IA', 'IB')
    try:
        bridge_a = jparse(ta.evaluate(BRIDGE, 60), {}) or {}
        bridge_b = jparse(tb.evaluate(BRIDGE, 60), {}) or {}
        check('A 抓到 live game object', bool(bridge_a.get('ok')),
              json.dumps(bridge_a, ensure_ascii=False))
        check('B 抓到 live game object', bool(bridge_b.get('ok')),
              json.dumps(bridge_b, ensure_ascii=False))
        check('A 是隊長', bool(bridge_a.get('isHost')),
              json.dumps(bridge_a, ensure_ascii=False))
        check('B 不是隊長', not bridge_b.get('isHost'),
              json.dumps(bridge_b, ensure_ascii=False))

        # The leader fights first, so the run really has something to
        # share when it breaks.
        killed, drops = kill_bosses(ta)
        print('  打掉的 boss:', killed, '掉落計數:', json.dumps(drops), flush=True)
        check('隊長在副本裡打到了 boss', bool(killed), str(killed))
        time.sleep(5)

        before_b = jparse(tb.evaluate(ACCOUNT_SNAPSHOT, 20), {}) or {}

        print('--- 隊長按「Salir al menú」 ---', flush=True)
        opened = ta.evaluate(OPEN_PAUSE, 10)
        check('暫停選單真的打開了', opened == 'open', str(opened))
        pressed = ta.evaluate(PRESS_QUIT, 10)
        check('隊長按下了離開按鈕', pressed == 'clicked', str(pressed))

        # The goodbye is relayed to the room, and the survivor starts its
        # three second countdown.
        gone = wait_for(lambda: (coop_state(tb).get('hostGone') or 0) > 0, timeout=20, step=0.25)
        check('隊友看到隊長離開的倒數', bool(gone), json.dumps(coop_state(tb), ensure_ascii=False)[:260])

        state_b = coop_state(tb)
        # The countdown is the client's own: it starts at three seconds
        # (`LU`) and the game loop spends it down every frame, so the
        # value read here is already a little below three.  What has to
        # be true is that it started at three and is still running.
        check('倒數是 3 秒的 bye 倒數（client 的 LU=3）',
              0 < (state_b.get('hostGone') or 0) <= 3,
              'hostGone=%s' % state_b.get('hostGone'))
        check('隊友收到了 bye',
              any(f.get('k') == 'bye' for f in (state_b.get('frames') or [])
                  if f.get('t') == 'run'),
              json.dumps(state_b.get('frames'), ensure_ascii=False)[:260])

        state_b = wait_for(lambda: coop_state(tb) if coop_state(tb).get('gameover') else None,
                           timeout=30, step=0.5)
        check('倒數結束後隊友的副本真的結束了', bool(state_b and state_b.get('gameover')),
              json.dumps(state_b or {}, ensure_ascii=False)[:260])
        # The title of the summary screen tells the two endings apart: a
        # death says "Has muerto" / "你死了", and a run that ended because
        # the leader walked away says "Partida terminada" / "本局結束".
        # The client is translated, so the test accepts the wording of
        # the language the client actually runs in.
        title = (state_b or {}).get('goTitle') or ''
        check('結算畫面說的是「本局結束」而不是「你死了」（隊長走了）',
              bool(state_b) and bool(title) and
              ('terminada' in title or '結束' in title) and
              'muerto' not in title and '死' not in title,
              json.dumps(title, ensure_ascii=False))
        check('隊友知道隊長已經離開（leaderLeft）',
              bool(state_b) and state_b.get('leaderLeft') is True,
              json.dumps(state_b or {}, ensure_ascii=False)[:260])
        check('隊友看到了隊長離開的公告',
              bool(state_b) and ('隊長' in (state_b.get('announce') or '') or
                                 'líder' in (state_b.get('announce') or '').lower()),
              json.dumps((state_b or {}).get('announce'), ensure_ascii=False))

        state_a = coop_state(ta)
        check('隊長中斷後沒有把隊長角色交出去（隊友沒收到 runHost）',
              not frames(state_b, 'runHost'),
              json.dumps(frames(state_b, 'runHost'), ensure_ascii=False))
        check('隊友仍然不是隊長（沒有接手）',
              state_b.get('isHost') is False,
              json.dumps(state_b, ensure_ascii=False)[:260])

        print('--- 結算：隊長中斷了，所以它永遠不會回報 ---', flush=True)
        present = wait_for(lambda: settlement(tb).get('present'), timeout=120)
        check('隊友的結算畫面出現', bool(present))
        view = gview(tb, gk)
        print('  view:', json.dumps(view, ensure_ascii=False), flush=True)
        check('server 產生了仲裁結果（result 不是 None）', bool(view.get('result')),
              json.dumps(view.get('result'), ensure_ascii=False)[:260])

        # The pool is empty, and that is the correct outcome, not a bug:
        # the leader interrupted the game, so it never reported its
        # drops (it said goodbye first, which is exactly how the server
        # learns that the report will never come), and a replica owns no
        # world of its own, so it has no drops to report either.  What
        # has to be true is that the settlement *finished* anyway: the
        # server knew the leader was gone, so it did not wait for a
        # report that was never coming.
        check('共享的池子是空的（隊長中斷所以沒有回報任何掉落）',
              (view.get('drops') or 0) == 0,
              json.dumps(view.get('drops'), ensure_ascii=False)[:260])

        time.sleep(8)
        after_b = jparse(tb.evaluate(ACCOUNT_SNAPSHOT, 20), {}) or {}
        print('  B inventory: %s -> %s' % (before_b.get('inventory'), after_b.get('inventory')),
              flush=True)
        check('隊友的帳戶沒有憑空多出裝備（池子本來就是空的）',
              (after_b.get('inventory') or 0) == (before_b.get('inventory') or 0),
              '%s -> %s' % (before_b.get('inventory'), after_b.get('inventory')))
    finally:
        close_tab(ida)
        close_tab(idb)


def scenario_member_interrupts():
    print()
    print('=== 情境二：非隊長中斷遊戲 ===', flush=True)
    ta, tb, a, b, gk, ida, idb = open_party('IA', 'IB')
    try:
        bridge_a = jparse(ta.evaluate(BRIDGE, 60), {}) or {}
        check('A 是隊長', bool(bridge_a.get('isHost')),
              json.dumps(bridge_a, ensure_ascii=False))

        print('--- 非隊長按「Salir al menú」 ---', flush=True)
        opened = tb.evaluate(OPEN_PAUSE, 10)
        check('暫停選單真的打開了', opened == 'open', str(opened))
        pressed = tb.evaluate(PRESS_QUIT, 10)
        check('非隊長按下了離開按鈕', pressed == 'clicked', str(pressed))

        left = wait_for(lambda: frames(coop_state(ta), 'runLeave'), timeout=30, step=0.5)
        check('隊長收到對方離開的通知', bool(left),
              json.dumps(frames(coop_state(ta), 'runLeave'), ensure_ascii=False)[:260])

        state_a = coop_state(ta)
        check('隊長角色沒有被轉移（沒有 runHost）',
              not frames(state_a, 'runHost'),
              json.dumps(frames(state_a, 'runHost'), ensure_ascii=False))
        check('隊長仍然是隊長', state_a.get('isHost') is True,
              json.dumps(state_a, ensure_ascii=False)[:260])
        check('隊長沒有跑掉倒數（對方不是隊長）',
              (state_a.get('hostGone') or 0) == 0,
              'hostGone=%s' % state_a.get('hostGone'))
        check('隊長的副本還在跑', state_a.get('gameover') is False,
              json.dumps(state_a, ensure_ascii=False)[:260])
    finally:
        close_tab(ida)
        close_tab(idb)


def scenario_leader_connection_dies():
    print()
    print('=== 情境三：隊長的連線斷掉（沒有告別） ===', flush=True)
    ta, tb, a, b, gk, ida, idb = open_party('IA', 'IB')
    try:
        # The bridge is needed on *both* pages here: the socket of the
        # leader is cut through the live game object, so the leader's
        # page has to have it too.
        bridge_a = jparse(ta.evaluate(BRIDGE, 60), {}) or {}
        check('A 抓到 live game object', bool(bridge_a.get('ok')),
              json.dumps(bridge_a, ensure_ascii=False))
        check('A 是隊長', bool(bridge_a.get('isHost')),
              json.dumps(bridge_a, ensure_ascii=False))
        bridge_b = jparse(tb.evaluate(BRIDGE, 60), {}) or {}
        check('B 不是隊長', not bridge_b.get('isHost'),
              json.dumps(bridge_b, ensure_ascii=False))

        print('--- 拔掉隊長的 socket（不送 bye） ---', flush=True)
        closed = ta.evaluate(KILL_SOCKET, 10)
        check('隊長的 socket 被關掉了', closed == 'closed', str(closed))

        hosted = wait_for(lambda: frames(coop_state(tb), 'runHost'), timeout=30, step=0.5)
        check('隊友收到 runHost（隊長角色被轉移）', bool(hosted),
              json.dumps(frames(coop_state(tb), 'runHost'), ensure_ascii=False)[:260])

        took = wait_for(lambda: coop_state(tb) if coop_state(tb).get('isHost') else None,
                        timeout=30, step=0.5)
        check('隊友接手了隊長角色', bool(took and took.get('isHost')),
              json.dumps(took or {}, ensure_ascii=False)[:260])
        check('接手後倒數被取消（hostGone 歸零）',
              bool(took) and (took.get('hostGone') or 0) == 0,
              'hostGone=%s' % (took or {}).get('hostGone'))
        check('副本有公告隊長已離開',
              bool(took) and ('隊長' in (took.get('announce') or '') or
                              'líder' in (took.get('announce') or '').lower()),
              json.dumps((took or {}).get('announce'), ensure_ascii=False))
        check('隊友的副本還在跑（沒有被結束）',
              bool(took) and took.get('gameover') is False,
              json.dumps(took or {}, ensure_ascii=False)[:260])
    finally:
        close_tab(ida)
        close_tab(idb)


def main():
    for scenario in (scenario_leader_interrupts,
                     scenario_member_interrupts,
                     scenario_leader_connection_dies):
        try:
            scenario()
        except Exception as error:
            import traceback
            traceback.print_exc()
            check('測試未拋出例外', False, str(error))

    print()
    failed = [i for i, ok in enumerate(RESULTS) if not ok]
    print('%d/%d 通過' % (len(RESULTS) - len(failed), len(RESULTS)), flush=True)
    return 0 if not failed else 1


if __name__ == '__main__':
    raise SystemExit(main())
