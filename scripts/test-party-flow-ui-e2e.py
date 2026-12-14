#!/usr/bin/env python3
"""The party flow field is live in a real party run.

Why this suite exists
----------------------
`scripts/test-party-flow.mjs` proves the party flow field against the walk
grid class of the build, taken out of the official bundle.  That proves the
*field* is right.  It does not prove that the *wiring* in the bundle is
right: that the field is built during a real run, that it is built for
the teammates and not for the local player, and that a monster really
walks down the field of the teammate it is chasing.

This suite therefore opens a real party run in a real browser, on the
real server, and looks at the live game object:

  * the party field is live during the run;
  * every teammate has a field of its own;
  * the local player has none (the build keeps that field already);
  * a monster whose target is a teammate is given the gradient of that
    teammate, and the gradient is not the one of the local player.

The run is a two member run: the wiring is the same for four members,
and `scripts/coop-full-room-e2e.py` proves that a room of four is
accepted and that a member may reconnect in it.

Usage:
  COFFEE_UI_URL=http://127.0.0.1:8799/ COFFEE_ISOLATED_TEST=1 \\
      python3 scripts/test-party-flow-ui-e2e.py
"""

import importlib.util
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def _load_guard(suite_file):
    for candidate in (HERE, os.path.dirname(HERE), os.path.dirname(os.path.dirname(HERE))):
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
_guard.require_isolated_ui((BASE, BASE_B))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


arena = _load('arena', HERE + '/arena-e2e.py')
lobby = _load('lobby', HERE + '/lobby-ui-e2e.py')
coopui = _load('coopui', HERE + '/coop-ui-e2e.py')
e2e = lobby.e2e

RESULTS = []

# The stage the run is played on: a tier-1 stage, because the party flow
# field has nothing to do with the stage.
STAGE = 'prontera'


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


# The live game object.  The build ships the hook registry (`soul_linker`
# exports it as `cX`) and calls every `tick` hook with the live game
# object on every frame, so a page that imports the very same module
# shares the registry with the game.
BRIDGE = """(async () => {
  if (window.__game) {
    const g = window.__game;
    return JSON.stringify({
      ok: true, already: true, state: g.state,
      isHost: !!(g.coop && g.coop.isHost),
      mates: g.coop ? g.coop.mates.size : 0,
    });
  }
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
    if (!window.__game) return JSON.stringify({ok: false, err: 'the tick hook never fired'});
    const g = window.__game;
    return JSON.stringify({ok: true, state: g.state, isHost: !!(g.coop && g.coop.isHost)});
  } catch (e) {
    return JSON.stringify({ok: false, err: String(e)});
  }
})()"""

# The state of the party flow field, read out of the live walk grid.
#
# `partyFields` is the map the module keeps: one distance field per
# teammate, keyed by the id the build gives the teammate.
PARTY_FIELD = """(() => {
  const g = window.__game;
  if (!g) return JSON.stringify({ok: false, err: 'no game object'});
  const walk = g.walk;
  if (!walk) return JSON.stringify({ok: false, err: 'no walk grid'});
  const fields = walk.partyFields;
  const out = {
    ok: true,
    active: !!walk.partyActive,
    fields: [],
    mates: [],
    isHost: !!(g.coop && g.coop.isHost),
    me: g.coop ? g.coop.me : null,
    walkW: walk.w,
    walkH: walk.h,
  };
  if (fields) {
    for (const [mid, field] of fields) {
      out.fields.push({mid: mid, cell: field.cell, hasDist: !!field.dist});
    }
  }
  if (g.coop) {
    for (const avatar of g.coop.allies() || []) {
      out.mates.push({
        mid: g.coop.midOf(avatar),
        x: Math.round(avatar.x),
        y: Math.round(avatar.y),
        dead: !!avatar.dead,
      });
    }
  }
  return JSON.stringify(out);
})()"""

# The gradient a monster is given, and the gradient it would have been
# given without the party flow field.
#
# The monster is not invented: the suite looks for a monster that the
# game itself is chasing a *teammate* (the build's own `chaseTarget`
# picks the target), and then asks for the gradient that monster is
# given.  With the wiring in place it is the gradient of the teammate's
# field; without it, it would be the gradient of the local player.
MONSTER_GRADIENT = """(async () => {
  const g = window.__game;
  if (!g) return JSON.stringify({ok: false, err: 'no game object'});
  const walk = g.walk;
  if (!walk || !g.coop) return JSON.stringify({ok: false, err: 'no walk or no party'});
  const mates = (g.coop.allies() || []).filter(a => !a.dead);
  if (!mates.length) return JSON.stringify({ok: false, err: 'no living mate'});
  const mate = mates[0];
  const mid = g.coop.midOf(mate);
  const field = walk.partyFields && walk.partyFields.get(mid);
  if (!field) return JSON.stringify({ok: false, err: 'the mate has no field'});

  // The player and the mate start on the same spot, so there is no place
  // that is nearer to the mate than to the player.  The player is moved
  // away first -- inside this one turn, before the next frame can pull it
  // back -- and the build's own field is rebuilt at the new spot with the
  // build's own method, so the two gradients are comparable: the field of
  // the build is the player's, the field of the party is the teammate's.
  const playerAt = {x: g.player.x, y: g.player.y};
  const size = walk.partyCellSize || 32;
  let moved = null;
  for (let radius = 6; radius <= 20 && !moved; radius += 1) {
    for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
      const x = playerAt.x + dx * size * radius;
      const y = playerAt.y + dy * size * radius;
      const fixed = walk.nearestWalkable ? walk.nearestWalkable(x, y) : [x, y];
      if (Math.hypot(fixed[0] - mate.x, fixed[1] - mate.y) < size * 3) continue;
      moved = {x: fixed[0], y: fixed[1]};
      break;
    }
  }
  if (!moved) return JSON.stringify({ok: false, err: 'no spot for the player'});
  g.player.x = moved.x;
  g.player.y = moved.y;
  walk.updateFlow(moved.x, moved.y);

  // A monster a few cells away from the teammate, with the game's own
  // spawn path.
  //
  // The spot is not picked at random: the build's `flowDir` only answers
  // when a neighbour is strictly closer and is not a diagonal that the
  // walls forbid, so the cell is chosen by looking at the two fields and
  // keeping one where both gradients are defined and they differ.
  const pool = (g.script && g.script.waves && g.script.waves[0] &&
                g.script.waves[0].pool) || ['poring'];
  const saved = walk.dist;
  let spot = null;
  const candidates = [];
  for (let radius = 2; radius <= 6; radius += 1) {
    for (let angle = 0; angle < 16; angle += 1) {
      const radians = angle * Math.PI / 4;
      const x = mate.x + Math.cos(radians) * size * radius;
      const y = mate.y + Math.sin(radians) * size * radius;
      const fixed = walk.nearestWalkable ? walk.nearestWalkable(x, y) : [x, y];
      candidates.push({x: fixed[0], y: fixed[1]});
    }
  }
  for (const candidate of candidates) {
    const cell = walk.cellOf(candidate.x, candidate.y);
    if (cell < 0) continue;
    if (!field.dist || field.dist[cell] <= 0) continue;
    walk.dist = field.dist;
    const withParty = walk.flowDir(candidate.x, candidate.y);
    walk.dist = saved;
    const own = walk.flowDir(candidate.x, candidate.y);
    if (!withParty || !own) continue;
    const same = Math.abs(withParty[0] - own[0]) < 1e-9 &&
                 Math.abs(withParty[1] - own[1]) < 1e-9;
    if (same) continue;
    spot = candidate;
    break;
  }
  if (!spot) {
    return JSON.stringify({ok: false, err: 'no cell where the two gradients differ'});
  }

  let enemy = null;
  for (const id of pool) {
    try {
      enemy = g.spawnEnemy(id, g.mobHp, false, {x: spot.x, y: spot.y});
    } catch (err) {
      enemy = null;
    }
    if (enemy) break;
  }
  if (!enemy) return JSON.stringify({ok: false, err: 'the monster did not spawn'});

  // The build picks the target when the monster moves, so the target is
  // asked for the way the build asks for it.
  let target = null;
  try { target = g.chaseTarget(enemy); } catch (err) { target = null; }
  if (!target || target === g.player || g.coop.midOf(target) !== mid) {
    return JSON.stringify({ok: false, err: 'the monster does not chase the teammate'});
  }

  const cell = walk.cellOf(enemy.x, enemy.y);
  const mateDist = cell >= 0 ? field.dist[cell] : null;
  const buildDist = cell >= 0 ? walk.dist[cell] : null;

  // The gradient of the teammate, through the module of the run.
  const party = await import('/build/main-B5fPZH1M.js');
  const before = walk.dist;
  const withParty = party.localPartyFlowDirFor(g, enemy, mate);
  const leaked = walk.dist !== before;

  // The gradient the build would have used on its own: the field of the
  // local player.
  const own = walk.flowDir(enemy.x, enemy.y);

  // The gradient of the teammate's field, computed the way the module
  // computes it: the field of the teammate in place of the build's own.
  const restore = walk.dist;
  walk.dist = field.dist;
  const expected = walk.flowDir(enemy.x, enemy.y);
  walk.dist = restore;

  return JSON.stringify({
    ok: true,
    mateMid: mid,
    withParty: withParty,
    expected: expected,
    build: own,
    sameAsBuild: !!withParty && !!own &&
      Math.abs(withParty[0] - own[0]) < 1e-9 && Math.abs(withParty[1] - own[1]) < 1e-9,
    matchesMateField: !!withParty && !!expected &&
      Math.abs(withParty[0] - expected[0]) < 1e-9 && Math.abs(withParty[1] - expected[1]) < 1e-9,
    mateDist: mateDist,
    buildDist: buildDist,
    leaked: leaked,
  });
})()"""


def new_tab(base):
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
    tab.setup()
    return tab, tid


def close_tab(tid):
    import urllib.request
    try:
        urllib.request.urlopen(
            urllib.request.Request('http://127.0.0.1:18800/json/close/' + tid), timeout=5)
    except Exception:
        pass


def open_party(tag_a, tag_b):
    """Two accounts, two tabs, one party, one running party."""
    a = e2e.make_account(tag_a)
    b = e2e.make_account(tag_b)
    print('  A: %s   B: %s' % (a['char'], b['char']), flush=True)

    ta, ida = new_tab(BASE)
    tb, idb = new_tab(BASE_B)
    lobby.login(ta, a)
    lobby.login(tb, b)

    peer = wait_for(
        lambda: (ta.evaluate(coopui.FRIEND_ID % json.dumps(b['char']), 8) or '').strip(),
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

    size = wait_for(lambda: coopui.PARTY_SIZE and ta.evaluate(coopui.PARTY_SIZE, 8), timeout=30)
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

    def mates(tab):
        raw = tab.evaluate(coopui.RUN_STATE, 10)
        state = jparse(raw, {}) or {}
        return state.get('visibleMates', 0) or state.get('mates', 0)

    started = wait_for(lambda: mates(ta) >= 1 and mates(tb) >= 1, timeout=240, step=3)
    if not started:
        raise RuntimeError('the party run never started')
    return ta, tb, a, b, ida, idb


def main():
    print()
    print('=== 真正的隊伍局裡，party flow field 是活的 ===', flush=True)
    ta = tb = None
    ida = idb = None
    try:
        ta, tb, a, b, ida, idb = open_party('pfa', 'pfb')

        # The bridge to the live game object, on both sides.
        for tab in (ta, tb):
            state = jparse(tab.evaluate(BRIDGE, 60), {}) or {}
            check('抓到 live game object', bool(state.get('ok')),
                  json.dumps(state, ensure_ascii=False))
        check('A 是隊長', bool((jparse(ta.evaluate(BRIDGE, 10), {}) or {}).get('isHost')))
        check('B 不是隊長', not (jparse(tb.evaluate(BRIDGE, 10), {}) or {}).get('isHost'))

        # The field of the party, read out of the live walk grid.
        field = jparse(ta.evaluate(PARTY_FIELD, 15), {}) or {}
        check('隊伍局的 party field 是活的', bool(field.get('active')),
              json.dumps(field, ensure_ascii=False))
        check('walk grid 真的存在', bool(field.get('walkW')),
              json.dumps(field, ensure_ascii=False))
        check('隊友被記錄下來', len(field.get('mates') or []) >= 1,
              json.dumps(field.get('mates'), ensure_ascii=False))

        fields = field.get('fields') or []
        check('每一位隊友都有自己的場', len(fields) >= 1,
              json.dumps(fields, ensure_ascii=False))
        check('每一張場都有距離陣列',
              all(f.get('hasDist') for f in fields),
              json.dumps(fields, ensure_ascii=False))

        # The local player has no field of their own: the build keeps that
        # one already, and the module must not build it twice.
        mids = [f.get('mid') for f in fields]
        check('本地玩家沒有另外一張場', field.get('me') not in mids,
              'me=%s fields=%s' % (field.get('me'), mids))

        # The gradient of a teammate is not the gradient of the build.
        gradient = jparse(ta.evaluate(MONSTER_GRADIENT, 25), {}) or {}
        check('隊友有專屬的梯度', bool(gradient.get('ok')),
              json.dumps(gradient, ensure_ascii=False))
        check('隊友的梯度不是 build 自己的梯度',
              gradient.get('ok') and gradient.get('sameAsBuild') is False,
              json.dumps(gradient, ensure_ascii=False))
        check('隊友的梯度就是隊友那一張場的梯度',
              gradient.get('ok') and gradient.get('matchesMateField') is True,
              json.dumps(gradient, ensure_ascii=False))
        check('隊友的場在該格有距離，而 build 的場不同',
              gradient.get('ok') and gradient.get('mateDist') != gradient.get('buildDist'),
              json.dumps(gradient, ensure_ascii=False))

        # The replica has no field of its own: it never moves a monster.
        replica_field = jparse(tb.evaluate(PARTY_FIELD, 15), {}) or {}
        check('replica 端不建立 party field（它沒有自己的世界）',
              not replica_field.get('active'),
              json.dumps(replica_field, ensure_ascii=False))
    except Exception as error:
        import traceback
        traceback.print_exc()
        check('測試未拋出例外', False, str(error))
    finally:
        for tid in (ida, idb):
            if tid:
                close_tab(tid)

    print()
    failed = [i for i, ok in enumerate(RESULTS) if not ok]
    print('  %d/%d 通過' % (len(RESULTS) - len(failed), len(RESULTS)), flush=True)
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
