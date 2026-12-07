#!/usr/bin/env python3
"""Two-browser acceptance for the cooperative run: a real fight, a real
settlement, and the loot really landing in the accounts.

What the other suites already prove
------------------------------------
scripts/coop-e2e.py          the wire format
scripts/coop-loot-e2e.py     the authoritative settlement, with hand-made payloads
scripts/coop-ui-e2e.py       two browsers reach the same party run

What is still unproven is the part a player actually does: two people
fight a boss together, split the loot in the settlement screen, and the
items end up in their accounts.

The chain the client runs on its own
------------------------------------
The 12-01 client reports a party run's loot without being told to.  The
whole path is in the shipped bundle, and every step of it is verified by
reading the bundle:

    partyStart  -> the trip carries "gk", the group key the server minted
    run POST    -> the request carries {sl:true, vd:true, sd:true, party:gk}
    Z4()        -> stores {sl, gk, runKey} in the client's own state
    W.serverDrops = p.sl, W.dropCap = p.cap
    killEnemy() -> mysteryDrop() -> dropsBy
    onGameOver  -> Pc() -> yB() -> the loot request {key, kills, secs, dr}
    qM          -> POST op:gloot, then gview/gpick, then op:gclaim
    groupClaim  -> the server writes the items into the account

So the test does not have to fake a single frame: it has to make the
fight happen, let the run end, and then click the buttons a player
clicks.  Everything else is the client and the server doing their job.

Reaching the live game object
------------------------------
The game object is a module-local variable of the shipped bundle, so it
cannot be reached from the page.  It *can* be reached through the hook
registry the build already ships: `soul_linker` exports it as `cX`
(the main bundle imports it as `ns`), and the main bundle calls every
`tick` hook with the live game object on every frame:

    if(!n) for (const A of ns.tick) A(this, e);     // n = this.player.dead

A page can load the very same module with a dynamic import() -- the
module registry hands back the same instance -- and register a hook, so
the page and the game share one registry.

The fight
---------
The fight is the game's own: the boss is spawned with the game's
`spawnBoss`, hurt with the game's `damageEnemy`, and killed by the
game's `killEnemy`.  That is the exact state a player's kill produces,
so the drop counters, the `gloot` report, the settlement UI and the
account grant all run untouched.

The run clock is *not* moved.  The server checks the reported `secs`
against the real elapsed time of the run record (validate_run rejects a
`secs` ahead of the wall clock with Reject('clock')), so a run whose
clock was pushed forward could never report its loot at all.  The
`debugStart` helper does exactly that, which is why it is not used here.

Bosses are spawned directly instead of waiting for the stage schedule
(the first boss of prontera only appears 150 s into the run).  The host
client owns the world in a party run, so the host spawns and kills; the
replica receives the kill through the party's own relay.

The drop odds are the real ones
-------------------------------
The client decides *whether* a drop happens, and the server only
re-rolls *which* item from the pool.  The shipped odds function
(`soul_linker`'s `g4`, the main bundle's `ry`) gives a boss about a
two-in-three chance of gear, and the server caps every boss at one drop,
so the test kills several bosses until the shared pool really has
entries -- it does not assume a single kill is enough.

Usage
-----
    python3 scripts/coop-combat-ui-e2e.py

Needs a Chrome started with --remote-debugging-port=18800 and the QA
stack.  It registers accounts and writes saves, so it refuses to run
against production.

Env:
    COFFEE_UI_URL   (default http://127.0.0.1:8799/)
    COFFEE_UI_URL_B (default: the same host on 'localhost', so the two
                     tabs keep independent localStorage sessions)
"""

import importlib.util
import json
import os
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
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

RESULTS = []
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

# The settlement screen lives in '#go-server-loot' and is rendered by the
# class qM.  Its DOM is the client-side proof that the settlement ran:
#   .gl-row    one row per pooled drop
#   .gl-btns   the Need / Greed / Pass buttons (data-i = drop index)
#   .gl-win    the winner of a settled drop
#   .gl-picked what this member picked on an unsettled drop
#   .gl-head   "Reparto hecho" once the arbitration is over
#   .gl-mine   what this member actually took
SETTLEMENT = """(() => {
  const box = document.getElementById('go-server-loot');
  if (!box) return JSON.stringify({present: false});
  const rows = [...box.querySelectorAll('.gl-row')];
  const btn = c => box.querySelectorAll('button[data-c="' + c + '"]');
  return JSON.stringify({
    present: true,
    rows: rows.length,
    need: btn('need').length,
    needEnabled: [...btn('need')].filter(b => !b.disabled).length,
    greed: btn('greed').length,
    pass: btn('pass').length,
    wins: box.querySelectorAll('.gl-win').length,
    picked: box.querySelectorAll('.gl-picked').length,
    mine: (box.querySelector('.gl-mine') || {}).innerText || '',
    head: (box.querySelector('.gl-head') || {}).innerText || '',
    note: (box.querySelector('.go-loot-note') || {}).innerText || '',
    names: rows.map(r => {
      const n = r.querySelector('.gl-name');
      return n ? n.innerText.replace(/\\s+/g, ' ').trim() : '';
    }),
  });
})()"""

# The client's own account projection, read through the same API the page
# uses.  The settlement only counts when the items are really there.
#
# The session header is 'x-session', not 'Authorization': that is what the
# shipped client sends (n["x-session"]=se.token), and the server reads
# exactly that header (request.headers.get('x-session','')).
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
    items: (a.inventory || []).map(i => i.itemId),
    cards: a.cards || {},
  });
})()"""

# The authoritative settlement view, read from the server with the very
# same 'op:gview' request the client uses to refresh the settlement.
#
# The DOM cannot prove that the choices were recorded: once the server
# resolves the settlement, the client re-renders every row as a winner
# ('.gl-win') and the "you picked" marker ('.gl-picked') is gone.  The
# recorded choices live in the server's view, so they are read from
# there.
GVIEW = """(async () => {
  const s = JSON.parse(localStorage.getItem('ro-survivors-session') || 'null');
  if (!s) return JSON.stringify({error: 'no-session'});
  // The group key is passed in: the client clears its own
  // 'ro-survivors.party-run' entry when the run ends, so it can only be
  // read while the run is still on.  The test captured it back then.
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
  const myPicks = me ? (view.picks || {})[String(me.idx)] || {} : {};
  return JSON.stringify({
    gk,
    ready: view.ready,
    myIdx: me ? me.idx : -1,
    myPicks,
    picks: view.picks || {},
    result: view.result || null,
    drops: (view.drops || []).length,
    dropKinds: (view.drops || []).map(d => d.kind),
    members: (view.members || []).map(m => ({idx: m.idx, name: m.name, me: m.me, done: m.done})),
  });
})()"""


def gview(tab, gk):
    """The server's authoritative settlement view for `gk`."""
    return jparse(tab.evaluate(GVIEW % json.dumps(gk or ''), 20), {}) or {}

# The group key the client stored for this run, read from its own
# sessionStorage ('ro-survivors.party-run').  Both sides must carry the
# same key, because the settlement is keyed by it.
PARTY_RUN = """(() => {
  try { return sessionStorage.getItem('ro-survivors.party-run') || ''; }
  catch (e) { return ''; }
})()"""

# --- the live game object bridge -------------------------------------

# The build ships a hook registry: `soul_linker` exports it as `cX`, and
# the main bundle calls every `tick` hook with the live game object on
# every frame.  A page can load the very same module with a dynamic
# import() -- the module registry returns the same instance -- and
# register a hook, so the page and the game share one registry.
#
# The bridge is installed once per page and the captured game object is
# then kept on `window.__game`, so the later steps can drive the fight.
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
    // Give the game a few frames to hand the object over.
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
      time: g.time,
      serverDrops: !!g.serverDrops,
      dropCap: !!g.dropCap,
      stage: g.stageId,
      isHost: !!(g.coop && g.coop.isHost),
      enemies: g.enemies.length,
    });
  } catch (e) {
    return JSON.stringify({ok: false, err: String(e)});
  }
})()"""

# Spawn a boss with the game's own spawn path.
#
# The run clock is deliberately NOT moved here.  The server validates the
# reported `secs` against the real elapsed time of the run record and
# rejects a run whose clock was pushed forward, so a jumped clock means
# the loot report never arrives at all.
SPAWN_BOSS = """(() => {
  const g = window.__game;
  if (!g) return JSON.stringify({ok: false, err: 'no game object'});
  const p = g.player;
  const boss = g.spawnBoss(%s, Math.round(p.x + 140), Math.round(p.y));
  if (!boss) return JSON.stringify({ok: false, err: 'the boss did not spawn'});
  return JSON.stringify({
    ok: true,
    id: boss.def.id,
    hp: boss.hp,
    maxHp: boss.maxHp,
    boss: !!boss.def.boss,
    time: g.time,
  });
})()"""

# Hurt the boss through the game's own damage path.  The kill is
# registered by `damageEnemy` -> `killEnemy`, exactly like a real hit.
# `final: true` makes the damage land unmodified, so the kill is
# deterministic -- it is still the game's own damage and kill code.
KILL_BOSS = """(() => {
  const g = window.__game;
  if (!g) return JSON.stringify({ok: false, err: 'no game object'});
  const boss = g.enemies.find(e => !e.dead && !e.removed && e.def.id === %s);
  if (!boss) return JSON.stringify({ok: false, err: 'no boss'});
  const before = {hp: boss.hp, maxHp: boss.maxHp};
  g.damageEnemy(boss, boss.maxHp * 2, {src: 'basic_attack', final: true});
  return JSON.stringify({
    ok: true,
    before: before,
    after: {hp: boss.hp, dead: !!boss.dead},
    kills: g.kills,
    bossKills: g.bossKills,
    killsBy: Object.fromEntries(g.killsBy),
    drops: g.dropsOut(),
    time: g.time,
  });
})()"""

# The drop counters of the run, read from the live game object.
DROP_STATE = """(() => {
  const g = window.__game;
  if (!g) return JSON.stringify({ok: false, err: 'no game object'});
  return JSON.stringify({
    ok: true,
    state: g.state,
    time: g.time,
    kills: g.kills,
    bossKills: g.bossKills,
    killsBy: Object.fromEntries(g.killsBy),
    drops: g.dropsOut(),
    serverDrops: !!g.serverDrops,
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
    coopui.setup_tab(tab)
    return tab, tid


def hud(tab):
    return jparse(tab.evaluate(coopui.RUN_STATE, 10), {}) or {}


def settlement(tab):
    return jparse(tab.evaluate(SETTLEMENT, 10), {}) or {}


def pick(tab, choices):
    """Press Need / Greed / Pass on the given drop indices.

    `choices` is a list of (index, choice) pairs.  The buttons are the
    client's own, so this is the same click a player makes.

    Every click is a separate round trip on purpose.  The client's click
    handler re-renders the whole settlement box (`this.render()` writes
    a fresh innerHTML), so the buttons of the other rows are replaced by
    new nodes the moment the first one is pressed.  Clicking two buttons
    inside a single evaluate() would use the *detached* nodes of the
    second row: the click lands on a node that is no longer in the
    document, and the choice never reaches the server.  A player clicks
    one button at a time and the page re-renders in between, so the test
    has to do the same.
    """
    out = []
    for index, choice in choices:
        index = int(index)
        clicked = tab.evaluate("""(()=>{
          const box = document.getElementById('go-server-loot');
          if (!box) return 'no-box';
          const rows = [...box.querySelectorAll('.gl-row')];
          const row = rows[%d];
          if (!row) return 'no-row-%d';
          const b = row.querySelector('button[data-c="%s"]');
          if (!b) return 'no-%s';
          if (b.disabled) return 'disabled-%s';
          b.click();
          return 'clicked-%s';
        })()""" % (index, index, choice, choice, choice, choice), 12)
        out.append(clicked)
        # Let the client re-render and send the pick before the next click.
        time.sleep(1.5)
    return ','.join(out) or 'nothing'


def gear_count(drops):
    """How many gear drops the counters hold."""
    total = 0
    for values in (drops or {}).values():
        total += int(values[0] or 0)
    return total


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

        peer = wait_for(lambda: (ta.evaluate(coopui.FRIEND_ID % json.dumps(b['char']), 8) or '').strip(),
                        timeout=40)
        check('A 在大廳看得到 B', peer and peer != '(not-found)', str(peer))

        print('=== 3. A 邀請 B → B 接受 ===', flush=True)
        print('  invite:', ta.evaluate("""(()=>{const g=window.__lobby;
          if(!g||!g.net)return 'no-net';
          g.net.send({t:'partyInvite', id:%s}); return 'sent';})()""" % peer), flush=True)
        asked = wait_for(lambda: tb.evaluate("""(()=>{const d=document.getElementById('npc-dialog');
          if(!d||d.classList.contains('hidden'))return '';
          return d.innerText||''})()""", 8), timeout=30)
        check('B 收到邀請對話框',
              bool(asked) and any(k in asked.lower() for k in ('grupo', '隊伍', 'パーティ')),
              str(asked)[:120])
        print('  accept:', coopui.click_dialog(tb), flush=True)

        def party_size(tab):
            try:
                return int(tab.evaluate(coopui.PARTY_SIZE, 8))
            except (TypeError, ValueError):
                return 0

        size_a = wait_for(lambda: party_size(ta) >= 2 and party_size(ta), timeout=30)
        size_b = wait_for(lambda: party_size(tb) >= 2 and party_size(tb), timeout=30)
        check('A 的 party 有 2 名成員', size_a >= 2, str(size_a))
        check('B 的 party 有 2 名成員', size_b >= 2, str(size_b))

        print('=== 4. A 提議副本 → 兩邊 ready → partyStart ===', flush=True)
        print('  propose:', ta.evaluate("""(()=>{const g=window.__lobby;
          if(!g)return 'no-lobby';
          g.proposeTrip({stage:%s,
            diff:{count:1,damage:1,hp:1,speed:1,events:1,bank:0}});
          return 'sent';})()""" % json.dumps(STAGE)), flush=True)
        time.sleep(3)
        ready_clicked = {}
        for label, tab in (('A', ta), ('B', tb)):
            ready_clicked[label] = coopui.click_dialog(tab)
            print('  %s ready:' % label, ready_clicked[label], flush=True)
            time.sleep(1.5)
        check('兩邊都按下「¡Listo!」', all(v == 'ok' for v in ready_clicked.values()),
              str(ready_clicked))

        print('=== 5. 進入副本：彼此看得到 ===', flush=True)
        sa = sb = None
        deadline = time.time() + 180
        while time.time() < deadline:
            sa = hud(ta)
            sb = hud(tb)
            if sa.get('mates', 0) >= 1 and sb.get('mates', 0) >= 1:
                break
            time.sleep(4)
        print('  A:', json.dumps({k: v for k, v in sa.items() if k != 'toasts'}, ensure_ascii=False), flush=True)
        print('  B:', json.dumps({k: v for k, v in sb.items() if k != 'toasts'}, ensure_ascii=False), flush=True)
        check('A 在副本裡看到 B（run-mate 標籤可見）', sa.get('visibleMates', 0) >= 1,
              json.dumps(sa, ensure_ascii=False)[:200])
        check('B 在副本裡看到 A（run-mate 標籤可見）', sb.get('visibleMates', 0) >= 1,
              json.dumps(sb, ensure_ascii=False)[:200])

        # The group key is minted by the server with the trip and published
        # in the partyStart frame.  Both sides must carry the same one,
        # because the settlement is keyed by it.
        gk_a = jparse(ta.evaluate(PARTY_RUN, 8), {}) or {}
        gk_b = jparse(tb.evaluate(PARTY_RUN, 8), {}) or {}
        key_a = (gk_a.get('trip') or {}).get('gk')
        key_b = (gk_b.get('trip') or {}).get('gk')
        check('兩邊拿到同一個 group key', bool(key_a) and key_a == key_b,
              '%s / %s' % (key_a, key_b))

        print('=== 6. 副本計時器在走（世界是活的） ===', flush=True)
        t1 = sa.get('timer')
        time.sleep(6)
        t2 = hud(tb).get('timer')
        check('計時器有變化', bool(t1) and bool(t2) and t1 != t2, '%s -> %s' % (t1, t2))

        print('=== 7. 橋接 live game object ===', flush=True)
        bridge_a = jparse(ta.evaluate(BRIDGE, 60), {}) or {}
        bridge_b = jparse(tb.evaluate(BRIDGE, 60), {}) or {}
        print('  A:', json.dumps(bridge_a, ensure_ascii=False), flush=True)
        print('  B:', json.dumps(bridge_b, ensure_ascii=False), flush=True)
        check('A 抓到 live game object', bool(bridge_a.get('ok')), json.dumps(bridge_a, ensure_ascii=False))
        check('B 抓到 live game object', bool(bridge_b.get('ok')), json.dumps(bridge_b, ensure_ascii=False))
        check('這場副本走的是 server drops（client 端 sl 旗標）',
              bool(bridge_a.get('serverDrops')), json.dumps(bridge_a, ensure_ascii=False))
        check('server 給了掉落上限（cap）', bool(bridge_a.get('dropCap')),
              json.dumps(bridge_a, ensure_ascii=False))
        if not (bridge_a.get('ok') and bridge_b.get('ok')):
            raise RuntimeError('the live game object bridge did not work')
        check('A 是 host（擁有世界）', bool(bridge_a.get('isHost')),
              json.dumps(bridge_a, ensure_ascii=False))

        print('=== 8. 真實戰鬥：生出 boss 並擊殺 ===', flush=True)
        # The boss is spawned directly instead of waiting for the stage
        # schedule: the first boss of prontera only appears 150 s into the
        # run.  The run clock itself is left alone -- the server rejects a
        # loot report whose `secs` runs ahead of the real elapsed time.
        #
        # A boss drops gear about two times out of three, and the server
        # caps every boss at one drop, so several bosses are killed until
        # the shared pool really has entries.  The test never assumes a
        # single kill was enough.
        drops = {}
        killed = []
        for name in BOSSES:
            spawned = jparse(ta.evaluate(SPAWN_BOSS % json.dumps(name), 20), {}) or {}
            if not spawned.get('ok'):
                print('   ', name, 'spawn failed:', json.dumps(spawned, ensure_ascii=False), flush=True)
                continue
            check('boss %s 真的出現在場上' % name, bool(spawned.get('ok')),
                  json.dumps(spawned, ensure_ascii=False))
            killed_result = jparse(ta.evaluate(KILL_BOSS % json.dumps(name), 25), {}) or {}
            print('   ', name, 'kill:', json.dumps(killed_result, ensure_ascii=False), flush=True)
            check('boss %s 真的死了' % name, bool((killed_result.get('after') or {}).get('dead')),
                  json.dumps(killed_result, ensure_ascii=False))
            check('boss %s 的擊殺被記在 killsBy' % name,
                  (killed_result.get('killsBy') or {}).get(name, 0) >= 1,
                  json.dumps(killed_result.get('killsBy'), ensure_ascii=False))
            drops = killed_result.get('drops') or {}
            if (killed_result.get('after') or {}).get('dead'):
                killed.append(name)
            if gear_count(drops) >= 2:
                break
        check('boss 掉落了東西（掉落計數器有紀錄）', gear_count(drops) >= 1,
              json.dumps(drops, ensure_ascii=False))
        check('掉落池有至少兩件裝備（可以真的分配）', gear_count(drops) >= 2,
              json.dumps(drops, ensure_ascii=False))

        print('=== 9. 兩邊的掉落計數器一致 ===', flush=True)
        time.sleep(4)
        state_a = jparse(ta.evaluate(DROP_STATE, 15), {}) or {}
        state_b = jparse(tb.evaluate(DROP_STATE, 15), {}) or {}
        print('  A:', json.dumps(state_a, ensure_ascii=False), flush=True)
        print('  B:', json.dumps(state_b, ensure_ascii=False), flush=True)
        check('A 的掉落計數器有紀錄', gear_count(state_a.get('drops')) >= 1,
              json.dumps(state_a.get('drops'), ensure_ascii=False))
        check('B 也收到了這次擊殺', (state_b.get('killsBy') or {}).get(killed[0] if killed else 'eclipse', 0) >= 1,
              json.dumps(state_b.get('killsBy'), ensure_ascii=False))

        print('=== 10. 結束副本：兩個成員都回報掉落 ===', flush=True)
        before_a = jparse(ta.evaluate(ACCOUNT_SNAPSHOT, 20), {}) or {}
        before_b = jparse(tb.evaluate(ACCOUNT_SNAPSHOT, 20), {}) or {}
        print('  A before:', json.dumps(before_a, ensure_ascii=False), flush=True)
        print('  B before:', json.dumps(before_b, ensure_ascii=False), flush=True)

        # The client reports its drops when the run ends.  The run ends
        # through the game's own game-over path, and the host's `over`
        # frame is what the replica follows -- so one call is enough for
        # both members to report.
        print('  A 結束副本（走遊戲自己的結束路徑）:', flush=True)
        ended = ta.evaluate("""(() => {
          const g = window.__game;
          if (!g) return 'no-game';
          if (g.state === 'over') return 'already-over';
          g.events.onGameOver(false);
          return 'ended';
        })()""", 20)
        print('   ', ended, flush=True)
        check('A 結束了副本', ended in ('ended', 'already-over'), str(ended))
        time.sleep(10)

        print('=== 11. 結算畫面出現 ===', flush=True)
        check('A 的結算畫面出現',
              bool(wait_for(lambda: settlement(ta).get('present'), timeout=120)))
        check('B 的結算畫面出現',
              bool(wait_for(lambda: settlement(tb).get('present'), timeout=120)))

        set_a = settlement(ta)
        set_b = settlement(tb)
        print('  A settlement:', json.dumps(set_a, ensure_ascii=False), flush=True)
        print('  B settlement:', json.dumps(set_b, ensure_ascii=False), flush=True)

        # The settlement screen only shows the drop list once the pool is
        # complete, which is the report phase closing.  The rows are the
        # client's own rendering of the shared pool.
        check('A 的結算畫面有掉落列', set_a.get('rows', 0) >= 1,
              json.dumps(set_a, ensure_ascii=False))
        check('B 的結算畫面有掉落列', set_b.get('rows', 0) >= 1,
              json.dumps(set_b, ensure_ascii=False))
        check('兩邊看到同一個池子（掉落列數一致）',
              set_a.get('rows') == set_b.get('rows'),
              '%s vs %s' % (set_a.get('rows'), set_b.get('rows')))
        check('A 的池子與 B 的池子是同一批掉落',
              set_a.get('names') == set_b.get('names'),
              '%s vs %s' % (set_a.get('names'), set_b.get('names')))

        print('=== 12. Need / Greed / Pass ===', flush=True)
        rows = set_a.get('rows', 0)
        if rows >= 1:
            check('結算畫面有 Need 按鈕', set_a.get('need', 0) >= 1,
                  json.dumps(set_a, ensure_ascii=False))
            check('結算畫面有 Greed 按鈕', set_a.get('greed', 0) >= 1,
                  json.dumps(set_a, ensure_ascii=False))
            check('結算畫面有 Pass 按鈕', set_a.get('pass', 0) >= 1,
                  json.dumps(set_a, ensure_ascii=False))
            check('Need 按鈕可用', set_a.get('needEnabled', 0) >= 1,
                  json.dumps(set_a, ensure_ascii=False))

            # The pool is read from the server's own view: it says what
            # kind every drop is, and only gear can be needed.
            view_a = gview(ta, key_a)
            view_b = gview(tb, key_b)
            print('  A view:', json.dumps(view_a, ensure_ascii=False), flush=True)
            print('  B view:', json.dumps(view_b, ensure_ascii=False), flush=True)

            # The Need button is only enabled for gear: the client renders
            # it as `u.need && o > 0`, and the server sets `need` on a drop
            # only when it is gear.  A card can therefore never be needed,
            # so the choices have to be made on the gear rows of the pool.
            #
            # A takes Need on the first gear and passes on the second; B
            # takes Greed on the first and Need on the second.  That
            # exercises all three choices, the need-before-greed rule, and
            # leaves both sides with something.
            kinds = view_a.get('dropKinds') or []
            gear_rows = [i for i, k in enumerate(kinds) if k == 'gear']
            print('  pool kinds:', json.dumps(kinds), 'gear rows:', gear_rows, flush=True)
            check('池子裡有兩件以上的裝備可以分配（Need 只對裝備有效）',
                  len(gear_rows) >= 2, json.dumps(kinds))
            if len(gear_rows) >= 2:
                a_choices = [(gear_rows[0], 'need'), (gear_rows[1], 'pass')]
                b_choices = [(gear_rows[0], 'greed'), (gear_rows[1], 'need')]
            else:
                a_choices = [(gear_rows[0], 'need')] if gear_rows else []
                b_choices = [(gear_rows[0], 'greed')] if gear_rows else []
            print('  A:', pick(ta, a_choices), flush=True)
            time.sleep(2)
            print('  B:', pick(tb, b_choices), flush=True)
            time.sleep(6)

            set_a2 = settlement(ta)
            set_b2 = settlement(tb)
            print('  A settlement:', json.dumps(set_a2, ensure_ascii=False), flush=True)
            print('  B settlement:', json.dumps(set_b2, ensure_ascii=False), flush=True)
            # The choices are read back from the server's own view: the
            # DOM drops the "you picked" marker as soon as the settlement
            # is resolved, so only the server can prove the choices were
            # recorded.
            #
            # The view has to be read *again* here: the one above was
            # taken before the clicks, so it still shows an empty pick
            # list.  The view that proves the choices is the one that
            # comes after them.
            view_a = gview(ta, key_a)
            view_b = gview(tb, key_b)
            print('  A view after:', json.dumps(view_a, ensure_ascii=False), flush=True)
            print('  B view after:', json.dumps(view_b, ensure_ascii=False), flush=True)
            check('A 的選擇被 server 記錄', len(view_a.get('myPicks') or {}) >= 1,
                  json.dumps(view_a.get('myPicks'), ensure_ascii=False))
            check('B 的選擇被 server 記錄', len(view_b.get('myPicks') or {}) >= 1,
                  json.dumps(view_b.get('myPicks'), ensure_ascii=False))
            check('A 用過三种選擇以外的三種按鈕（need/pass）',
                  set((view_a.get('myPicks') or {}).values()) <= {'need', 'greed', 'pass'},
                  json.dumps(view_a.get('myPicks'), ensure_ascii=False))
            check('雙方的選擇都被記在同一個 group key 上',
                  view_a.get('gk') == view_b.get('gk') and bool(view_a.get('gk')),
                  '%s vs %s' % (view_a.get('gk'), view_b.get('gk')))
            check('server 產生了仲裁結果', bool(view_a.get('result')),
                  json.dumps(view_a.get('result'), ensure_ascii=False))

            print('=== 13. 仲裁完成並領取 ===', flush=True)
            settled = wait_for(lambda: (settlement(ta).get('wins', 0) >= 1 or
                                        'Reparto' in (settlement(ta).get('head') or '')),
                               timeout=90)
            check('結算完成（畫面顯示贏家）', bool(settled),
                  json.dumps(settlement(ta), ensure_ascii=False))

            time.sleep(8)
            after_a = jparse(ta.evaluate(ACCOUNT_SNAPSHOT, 20), {}) or {}
            after_b = jparse(tb.evaluate(ACCOUNT_SNAPSHOT, 20), {}) or {}
            print('  A:', json.dumps(after_a, ensure_ascii=False), flush=True)
            print('  B:', json.dumps(after_b, ensure_ascii=False), flush=True)
            check('A 的帳戶拿到裝備',
                  after_a.get('inventory', 0) > before_a.get('inventory', 0),
                  '%s -> %s' % (before_a.get('inventory'), after_a.get('inventory')))
            check('B 的帳戶拿到裝備',
                  after_b.get('inventory', 0) > before_b.get('inventory', 0),
                  '%s -> %s' % (before_b.get('inventory'), after_b.get('inventory')))
            check('兩邊拿到的裝備不重複',
                  not (set(after_a.get('uids') or []) & set(after_b.get('uids') or [])),
                  json.dumps(after_a.get('uids')))
            # The "you got ..." panel is written by the claim handler, so
            # the settlement has to be read again *after* the grant.
            final_a = settlement(ta)
            final_b = settlement(tb)
            print('  A final:', json.dumps(final_a, ensure_ascii=False), flush=True)
            print('  B final:', json.dumps(final_b, ensure_ascii=False), flush=True)
            check('A 的結算畫面顯示自己拿到的東西', bool((final_a.get('mine') or '')),
                  json.dumps(final_a.get('mine')))
            check('B 的結算畫面顯示自己拿到的東西', bool((final_b.get('mine') or '')),
                  json.dumps(final_b.get('mine')))
        else:
            print('  （池子是空的：這一場沒有掉落可分配）', flush=True)
            check('結算畫面有掉落列', False, 'the shared pool was empty')
    except Exception as error:
        import traceback
        traceback.print_exc()
        check('測試未拋出例外', False, str(error))
    finally:
        for label, tab in (('A', ta), ('B', tb)):
            logs = [l for l in tab.logs if l[0] != 'save:200'][-12:]
            if logs:
                print('  [%s console]' % label, flush=True)
                for kind, text in logs:
                    print('     %s: %s' % (kind, text[:220]), flush=True)
        for tid in (ida, idb):
            try:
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
