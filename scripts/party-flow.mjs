// The party flow field.
//
// The build's own flow field starts from the local player only:
// `updateFlow` seeds one breadth-first search at the cell the player stands
// on, and every monster that cannot see its target walks down that one
// gradient.  In a party that is the wrong field.  A monster whose target is
// a teammate behind a wall walks around the wall towards the *host*,
// because the only gradient it knows is the host's.  The teammate it is
// actually chasing never gets closer.
//
// This module keeps a distance field for every teammate.  A monster that
// cannot see its target walks down the field of that very target, so it
// goes around the wall towards the teammate it is chasing instead of
// drifting towards the host.
//
// The field of the local player is not built here.  The build already
// keeps one, and it is the same field, so the monsters of the local player
// walk down it exactly as before.
//
// The gradient itself is not re-implemented.  The field of a teammate is
// put in place of the build's own field for the moment of one call, and
// the build's own `flowDir` reads it.  The direction a monster walks is
// therefore computed by the very code of the build -- same cell size, same
// diagonal rule, same rounding -- and this module cannot drift away from
// it when the build changes.
//
// This is our own implementation.  The partner deployment solves the same
// problem with a module of its own, but that module carries no settled
// licence, so none of its code is used here; only its behaviour was read,
// and only to know what the missing feature is.
//
// The module talks to the build through the walk grid it is given
// (`cellOf`, `mask`, `links`, `warpsKey`, `w`, `h`, `flowDir`, `dist`) and
// never through a minified symbol of the build, so a new official build
// cannot rename the code away.

// The eight neighbours of a cell, in the order the build uses them.
const PARTY_FLOW_STEPS = [
  [1, 0], [-1, 0], [0, 1], [0, -1],
  [1, 1], [1, -1], [-1, 1], [-1, -1],
];

// The value the build calls "unreachable".
//
// The build keeps it in a constant of its own, which this module may not
// name, so it is read out of the build's own field instead: a cell of a
// wall is never reached by the build's own search, so it still holds that
// value.  The field of a teammate is handed to the build's own `flowDir`,
// and that function compares against this very value, so the two must
// agree.  The fallback is the value the build uses today.
const PARTY_FLOW_UNREACHED_FALLBACK = 65535;

function localPartyFlowUnreached(walk) {
  if (walk.partyUnreached !== undefined) return walk.partyUnreached;
  const mask = walk.mask;
  const dist = walk.dist;
  let value = PARTY_FLOW_UNREACHED_FALLBACK;
  for (let index = 0; index < mask.length; index += 1) {
    if (mask[index] === 0) {
      value = dist[index];
      break;
    }
  }
  walk.partyUnreached = value;
  return value;
}

// How many frames pass between two rebuilt fields.
//
// A field of a map of 200x200 cells is a breadth-first search over forty
// thousand cells, eight neighbours each.  The build does the same work
// when the player steps into another cell, which is a few times a second.
// The fields of the party are rebuilt one at a time, and never more often
// than every other frame: a field that is a frame old moves a monster a
// little, and a monster that walks towards its target is already walking
// the right way.
const PARTY_FLOW_REBUILD_INTERVAL = 2;

// The frame the last field was rebuilt in.  A frame, not a clock: the
// build replays a run deterministically, and a clock would make the same
// run walk differently the second time.
let partyFlowFrame = 0;
let partyFlowLastRebuild = -1000;

// The teammates of the party, each with the id the build gives it.
//
// A mate counts while it is not down.  A replica has no world of its own
// and never moves a monster, so it has no fields at all.
function localPartyFlowMates(game) {
  const coop = game.coop;
  if (!coop || typeof coop.allies !== 'function' || typeof coop.midOf !== 'function') {
    return null;
  }
  if (coop.replica) return null;
  const mates = [];
  const seen = new Set();
  for (const avatar of coop.allies() ?? []) {
    if (!avatar) continue;
    const mid = coop.midOf(avatar);
    if (mid === undefined || mid === null || seen.has(mid)) continue;
    seen.add(mid);
    mates.push({mid, x: avatar.x, y: avatar.y});
  }
  return mates.length ? mates : null;
}

// Rebuild the field of the teammates whose cell changed.
//
// A field is rebuilt when its mate steps into another cell, or when a warp
// of the map opens or closes.  That is the same moment the build rebuilds
// its own field.
export function localPartyFlowUpdate(game) {
  const walk = game ? game.walk : null;
  if (!walk) return false;
  const mates = localPartyFlowMates(game);
  const fields = walk.partyFields;
  if (!mates) {
    if (fields && fields.size) fields.clear();
    if (walk) walk.partyActive = false;
    return false;
  }
  partyFlowFrame += 1;
  const store = fields ?? (walk.partyFields = new Map());
  const w = walk.w;
  const h = walk.h;
  const mask = walk.mask;
  const total = w * h;
  const queue = walk.partyQueue ?? (walk.partyQueue = new Int32Array(total));
  const warpsKey = walk.warpsKey ?? '';

  const live = new Set();
  const stale = [];
  for (const mate of mates) {
    live.add(mate.mid);
    const cell = walk.cellOf(mate.x, mate.y);
    let field = store.get(mate.mid);
    if (!field) {
      field = {cell: -1, warpsKey: '', dist: new Uint16Array(total), stamp: 0};
      store.set(mate.mid, field);
    }
    if (field.cell === cell && field.warpsKey === warpsKey) continue;
    stale.push({cell, field});
  }
  for (const mid of [...store.keys()]) {
    if (!live.has(mid)) store.delete(mid);
  }
  if (stale.length && partyFlowFrame - partyFlowLastRebuild >= PARTY_FLOW_REBUILD_INTERVAL) {
    // The field that was rebuilt longest ago goes first, so a mate that
    // keeps moving is not starved by a mate that moved once.
    stale.sort((a, b) => a.field.stamp - b.field.stamp);
    const entry = stale[0];
    const {cell, field} = entry;
    partyFlowLastRebuild = partyFlowFrame;
    field.cell = cell;
    field.warpsKey = warpsKey;
    field.stamp += 1;
    const dist = field.dist;
    dist.fill(localPartyFlowUnreached(walk));
    if (cell >= 0) {
      let head = 0;
      let tail = 0;
      dist[cell] = 0;
      queue[tail++] = cell;
      while (head < tail) {
        const current = queue[head++];
        const col = current % w;
        const row = (current - col) / w;
        const next = dist[current] + 1;
        for (const [dx, dy] of PARTY_FLOW_STEPS) {
          const nx = col + dx;
          const ny = row + dy;
          if (nx < 0 || ny < 0 || nx >= w || ny >= h) continue;
          const target = ny * w + nx;
          if (!mask[target] || dist[target] <= next) continue;
          // A diagonal step needs both of the cells it passes beside.
          if (dx && dy && (!mask[row * w + nx] || !mask[ny * w + col])) continue;
          dist[target] = next;
          queue[tail++] = target;
        }
        const links = walk.links ? walk.links.get(current) : null;
        if (links) {
          for (const target of links) {
            if (dist[target] <= next) continue;
            dist[target] = next;
            queue[tail++] = target;
          }
        }
      }
    }
  }
  walk.partyActive = store.size > 0;
  return walk.partyActive;
}

// The direction to walk from a point, down the field of one target.
//
// The field of the target is put in place of the build's own field for the
// moment of the call, and the build's own `flowDir` reads it.  The result
// is the direction of the build, computed from the field of the target.
//
// `null` means "the build's own field is the right one here": the target
// is the local player, or the party has no field for it yet.
export function localPartyFlowDirFor(game, enemy, target) {
  const walk = game ? game.walk : null;
  if (!walk || !walk.partyActive || !target) return null;
  const coop = game.coop;
  if (!coop || typeof coop.midOf !== 'function') return null;
  const field = walk.partyFields.get(coop.midOf(target));
  if (!field) return null;
  const own = walk.dist;
  try {
    walk.dist = field.dist;
    return walk.flowDir(enemy.x, enemy.y);
  } finally {
    walk.dist = own;
  }
}
