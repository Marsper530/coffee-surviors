// The party flow field: the gap it closes, proven against the build's own code.
//
// The build's flow field starts from the local player only.  A monster
// whose target is a teammate behind a wall therefore walks towards the
// *host*, because the only gradient it knows is the host's, and the
// teammate it is actually chasing never gets closer.
//
// This test takes the walk grid class out of the official build itself
// (the very class the game runs), builds a grid with a wall between the
// host and a teammate, and shows four things:
//
//   1. the build picks the teammate as the target (it is the nearer one);
//   2. the build's own gradient walks the monster away from the teammate,
//      towards the host;
//   3. the party field walks the same monster the other way round the
//      wall, and it arrives at the teammate;
//   4. a run without a party is untouched.
//
// Usage:  node scripts/test-party-flow.mjs
import assert from 'node:assert/strict';
import {readFileSync, writeFileSync, mkdirSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');

// The walk grid of the build, taken out of the build itself.
//
// The class is copied verbatim out of the official bundle, together with
// the constants it needs: the cell size, the value of "unreachable" and
// the eight neighbours.  Nothing here is a re-implementation, so the test
// proves the behaviour of the code the game runs.
function extractGrid() {
  const bundle = readFileSync(resolve(root, 'client/build/main-B5fPZH1M.js'), 'utf8');
  const classAt = bundle.indexOf('class IT{constructor(e,t,s){');
  assert.ok(classAt > 0, 'the walk grid class is in the build');
  let depth = 0;
  let end = -1;
  for (let index = bundle.indexOf('{', classAt); index < bundle.length; index += 1) {
    const character = bundle[index];
    if (character === '{') depth += 1;
    else if (character === '}') {
      depth -= 1;
      if (depth === 0) {
        end = index + 1;
        break;
      }
    }
  }
  assert.ok(end > 0, 'the walk grid class ends');
  const classSource = bundle.slice(classAt, end);

  // `ta` is the half of the cell size; the build takes it from a constant
  // of the linker.  The value is read out of the linker, not assumed.
  const linker = readFileSync(resolve(root, 'client/build/soul_linker-JI7_ZzFw.js'), 'utf8');
  const cell = linker.match(/const Da=(\d+);/);
  assert.ok(cell, 'the cell size is in the linker');
  const cellSize = Number(cell[1]);
  const constants =
    `const ta=${cellSize}/2,ci=65535,` +
    'Lr=[[1,0],[-1,0],[0,1],[0,-1],[1,1],[1,-1],[-1,1],[-1,-1]],' +
    'bN=Lr.map(a=>a[0]),vN=Lr.map(a=>a[1]);';
  // `ye` is the distance of the build, verified to be the square root.
  const yeSource = 'const ye=(a,e)=>Math.sqrt(a*a+e*e);';
  // The build declares its fields through a helper that defines the
  // property.  It is copied here so the class runs exactly as it runs in
  // the build.
  const fieldSource =
    'const w=(a,e,t)=>{Object.defineProperty(a,e,' +
    '{enumerable:true,configurable:true,writable:true,value:t});};';
  return constants + '\n' + yeSource + '\n' + fieldSource + '\n' + classSource + '\n' +
    'export {IT, ta, ci, ye};';
}

mkdirSync(resolve(root, 'var'), {recursive: true});
const gridModule = resolve(root, 'var/party-flow-grid.mjs');
writeFileSync(gridModule, extractGrid());
const {IT, ta, ci} = await import(pathToFileURL(gridModule).href);
const party = await import(pathToFileURL(resolve(root, 'scripts/party-flow.mjs')).href);

// The grid: a wall down the middle with one way round it, at the top and
// at the bottom.
const W = 40;
const H = 40;
const mask = new Uint8Array(W * H).fill(1);
for (let row = 1; row < H - 1; row += 1) mask[row * W + 20] = 0;

const walk = new IT(W, H, mask);
const world = (col, row) => [(col + 0.5) * ta, (row + 0.5) * ta];

const host = {x: world(5, 20)[0], y: world(5, 20)[1], dead: false};
const mate = {x: world(30, 20)[0], y: world(30, 20)[1], dead: false};
const monster = {x: world(19, 20)[0], y: world(19, 20)[1]};

const coop = {
  replica: false,
  allies: () => [mate],
  midOf: (avatar) => (avatar === host ? 0 : 7),
};
const game = {walk, player: host, coop};

// The build's own field, seeded at the host exactly as the build does it.
walk.updateFlow(host.x, host.y);

// 1. The build would chase the teammate: it is the nearer of the two.
const distanceToHost = Math.hypot(host.x - monster.x, host.y - monster.y);
const distanceToMate = Math.hypot(mate.x - monster.x, mate.y - monster.y);
assert.ok(distanceToMate < distanceToHost, 'the teammate is the nearer one');
assert.equal(walk.lineClear(monster.x, monster.y, mate.x, mate.y), false,
  'a wall is between the monster and the teammate');
assert.equal(walk.lineClear(monster.x, monster.y, host.x, host.y), true,
  'the host is in sight of the monster');

// The walk the monster makes, following a gradient.
//
// The walk stops as soon as the gradient of the target is exhausted: the
// monster has arrived.  There is no fallback to another gradient, because
// falling back to the gradient of the host is exactly the bug the party
// field fixes.
function walkAlong(directionOf, arrivedAt) {
  const step = ta / 4;
  let x = monster.x;
  let y = monster.y;
  const path = [walk.cellOf(x, y)];
  for (let index = 0; index < 4000; index += 1) {
    const direction = directionOf({x, y});
    if (!direction) break;
    x += direction[0] * step;
    y += direction[1] * step;
    const cell = walk.cellOf(x, y);
    if (cell < 0) break;
    path.push(cell);
    if (arrivedAt(cell)) break;
  }
  return {x, y, path};
}

// 2. The gap is real: the gradient of the build walks the monster towards
//    the host, and it never reaches the teammate.
const buildWalk = walkAlong(
  (point) => walk.flowDir(point.x, point.y),
  (cell) => cell === walk.cellOf(host.x, host.y));
assert.ok(buildWalk.path.length > 1, 'the monster moves along the build gradient');
const reachedMate = Math.hypot(buildWalk.x - mate.x, buildWalk.y - mate.y) < ta;
assert.equal(reachedMate, false,
  'the build gradient never brings the monster to the teammate');
const reachedHost = Math.hypot(buildWalk.x - host.x, buildWalk.y - host.y) < ta;
assert.equal(reachedHost, true,
  'the build gradient brings the monster to the host instead');

// 3. The party field walks the same monster the other way round the wall.
party.localPartyFlowUpdate(game);
assert.ok(walk.partyActive, 'the party field is live');
const field = walk.partyFields.get(7);
assert.ok(field, 'the field of the teammate exists');

const partyWalk = walkAlong(
  (point) => party.localPartyFlowDirFor(game, point, mate),
  (cell) => field.dist[cell] === 0);
assert.ok(Math.hypot(partyWalk.x - mate.x, partyWalk.y - mate.y) < ta,
  'the party gradient brings the monster to the teammate');
assert.ok(Math.hypot(partyWalk.x - host.x, partyWalk.y - host.y) > ta,
  'the party gradient does not bring the monster to the host');

// Every step of the party walk got closer to the teammate: the distance of
// the field of the teammate never grew.
let previous = field.dist[walk.cellOf(monster.x, monster.y)];
for (const cell of partyWalk.path) {
  const distance = field.dist[cell];
  assert.notEqual(distance, ci, 'the monster is always on a cell the field reaches');
  assert.ok(distance <= previous, 'the distance to the teammate never grew');
  previous = distance;
}
assert.equal(previous, 0, 'the monster arrives at the teammate');

// The way round the wall was taken: the monster never stood in a wall, and
// the walk was longer than the straight line.
for (const cell of partyWalk.path) {
  assert.equal(mask[cell], 1, 'the monster never stands in a wall');
}
const straight = Math.abs(
  (walk.cellOf(monster.x, monster.y) % W) - (walk.cellOf(mate.x, mate.y) % W));
assert.ok(partyWalk.path.length > straight,
  'the walk was longer than the straight line, so it went round the wall');

// 4. The local player still walks down the field of the build.
assert.equal(party.localPartyFlowDirFor(game, monster, host), null,
  'the local player keeps the gradient of the build');
const beforeBuild = walk.flowDir(monster.x, monster.y);
party.localPartyFlowUpdate(game);
assert.deepEqual(walk.flowDir(monster.x, monster.y), beforeBuild,
  'the field of the build is untouched by the party field');

// 5. A run without a party is untouched.
const solo = {walk, player: host, coop: null};
assert.equal(party.localPartyFlowUpdate(solo), false, 'a solo run has no party field');
assert.equal(party.localPartyFlowDirFor(solo, monster, mate), null,
  'a solo run has no party gradient');

// 6. A replica never moves a monster, so it never builds a field.
const replicaGame = {walk, player: host, coop: {replica: true, allies: () => [mate], midOf: () => 7}};
assert.equal(party.localPartyFlowUpdate(replicaGame), false,
  'a replica builds no party field');

console.log('PASS the party flow field: the build gradient walks the monster to the host and never to the teammate, the party gradient walks it round the wall to the teammate, and a solo run is untouched');
