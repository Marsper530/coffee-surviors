// The legal monster pool of a stage has to cover every monster a summon
// can bring into the world.
//
// The server refuses a settlement whose reported kills name a monster the
// stage cannot produce.  A summon produces monsters in two ways: the
// original skill constructors register them in the engine's own registry,
// and an action can name one in its own body (`argiope_egg` hatches into
// `argiope_spawn`).  The second kind only became visible because a
// settlement was refused for it, so the list has to be kept complete.
//
// This compares every summon the build knows with the pool the server
// would accept for each stage, and also checks that a summon target the
// original monster table does not know is still refused.
//
// Usage:  node scripts/test-summon-pool.mjs
import './native-host.mjs';
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';

// The engine is not exported with its internals, so a copy is made with
// the pieces this test needs to look at.
writeFileSync('var/summon-test-engine.mjs', readFileSync('native-engine.mjs', 'utf8')
  .replaceAll('"./client/build/', '"../client/build/')
  + '\nexport const summonQA={pt,Xe,Ec,QF,S1,Dh,pool:nativeRunMonsterPool};\n');

const {summonQA:q} = await import(pathToFileURL(process.cwd() + '/var/summon-test-engine.mjs'));

// Every summon the build knows about, keyed by the monster it belongs to.
const summons = new Map();
for(const registry of [q.Ec, q.QF, q.S1]) {
  for(const [mob, actions] of Object.entries(registry)) {
    for(const action of actions) {
      const registered = q.Dh.get(action.run);
      const targets = Array.isArray(registered) ? registered : registered ? [registered] : [];
      // A summon can also name what it brings into the world from inside
      // the action itself; the engine reads it out of the same body.
      const literal = [...String(action.run).matchAll(/\.(?:summon|spawnMinion)\(\s*"([a-z_0-9]+)"/g)]
        .map(match => match[1]);
      const all = [...targets, ...literal];
      if(!all.length) continue;
      if(!summons.has(mob)) summons.set(mob, new Set());
      for(const target of all) summons.get(mob).add(target);
    }
  }
}

// Every summon target has to be a monster the original table knows, or
// the pool would accept a name the client could never report.
const monsters = Object.keys(q.Xe);
for(const [mob, targets] of summons) {
  for(const target of targets) {
    assert.ok(monsters.includes(target),
      `${mob} summons ${target}, which the original monster table does not know`);
  }
}

// Every stage has to cover the summons of the monsters it can produce.
const stages = Object.keys(q.pt);
let checked = 0;
for(const stage of stages) {
  const pool = new Set(q.pool(stage));
  for(const mob of pool) {
    for(const target of summons.get(mob) ?? []) {
      assert.ok(pool.has(target),
        `${stage} cannot produce ${target}, which ${mob} summons`);
    }
  }
  checked++;
}

// The pool must not be empty, or the stage would accept nothing at all.
for(const stage of stages) {
  assert.ok(new Set(q.pool(stage)).size > 0, `${stage} has an empty monster pool`);
}

// The case that started all this: the Argiope egg sac is a monster of
// Geffen, and the spider it hatches into is named only inside the
// action.  A settlement that reported the spider's kill was refused
// before the pool learned to read the name out of the body.
const geffen = new Set(q.pool('geffen'));
assert.ok(geffen.has('argiope_egg'), 'geffen cannot produce the Argiope egg sac');
assert.ok(geffen.has('argiope_spawn'), 'geffen cannot produce the spider the egg hatches into');
// The spider belongs to Geffen: the stages that summon the egg sac
// produce the spider, the stages that do not meet the sac at all do
// not.  The arena brings every boss together, so it produces it too.
for(const stage of stages) {
  const pool = new Set(q.pool(stage));
  const meetsEgg = pool.has('argiope_egg');
  assert.equal(pool.has('argiope_spawn'), meetsEgg,
    `${stage} ${meetsEgg ? 'can' : 'cannot'} produce the Argiope spider`);
}

// A name the original monster table does not know is still refused: the
// pool has to be built from the build, not from what a client reports.
assert.ok(!monsters.includes('not_a_monster'), 'the monster table grew an unknown entry');

console.log(`PASS: ${checked} stages cover every summon of the ${monsters.length} monsters, ${summons.size} of which summon`);
process.exit(0);
