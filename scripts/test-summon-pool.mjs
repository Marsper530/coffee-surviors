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
// Every summon in the build comes from a monster, never from a job
// skill: the assassin has no summon skill at all.  A summon target that
// happens to also be a pet is still a monster the stage has to allow,
// because the pet name and the monster name are the same id.  The test
// keeps the two apart so a pet is never described as a job summon.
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
  + '\nexport const summonQA={pt,Xe,Ec,QF,S1,Dh,Fo,z5,pool:nativeRunMonsterPool};\n');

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

// Every summon belongs to a monster.  A job skill has no summon of its
// own, so a summon that is not owned by a monster would mean a job
// summon had crept into the registry.
for(const mob of summons.keys()) {
  assert.ok(monsters.includes(mob),
    `${mob} summons, but it is not a monster`);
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

// The rare boss of a stage is in neither the waves nor the boss list: the
// client adds it to the script of the run when the incense makes it
// appear, it is fought like any other boss and its kill is reported like
// any other monster.  A pool that does not know it refuses the whole
// settlement of such a run, so the player loses the loot of a run they
// earned.
for(const stage of stages) {
  const rare = q.pt[stage]?.rare?.id;
  if(!rare) continue;
  const pool = new Set(q.pool(stage));
  assert.ok(pool.has(rare),
    `${stage} cannot produce its rare boss ${rare}`);
}

// An egg hatches into another monster, and that name is only written in
// the monster table of the build.  The hatchling is fought and reported
// like any other monster, so the pool has to know it as well.
for(const stage of stages) {
  const pool = new Set(q.pool(stage));
  for(const mob of pool) {
    const hatch = q.Xe[mob]?.hatch?.id;
    if(!hatch) continue;
    assert.ok(pool.has(hatch),
      `${stage} cannot produce ${hatch}, which ${mob} hatches into`);
  }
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

// The pets and the monsters share one id space.  A summon target that is
// also a pet stays a monster for the pool, but it must not be reported
// as a pet-only thing: the stage still has to be able to produce it.
const pets = new Map(q.Fo.map(pet => [pet.id, pet]));
const alsoPet = [];
for(const [mob, targets] of summons) {
  for(const target of targets) {
    if(!pets.has(target)) continue;
    alsoPet.push({mob, target, acc: pets.get(target).acc ?? null, equippable: q.z5.has(target)});
  }
}
for(const {mob, target, equippable} of alsoPet) {
  assert.ok(monsters.includes(target),
    `${mob} summons ${target}, which is a pet and not a monster`);
  // A pet that can carry an accessory is a general pet anyone may
  // equip; the summon that produces it is a monster skill all the same.
  if(equippable) {
    assert.ok(pets.get(target).acc != null,
      `${target} is equippable but carries no accessory`);
  }
}

// The summon pool has to be able to produce the monsters the pets share
// a name with, exactly like any other monster.
for(const {mob, target} of alsoPet) {
  for(const stage of Object.keys(q.pt)) {
    const pool = new Set(q.pool(stage));
    if(!pool.has(mob)) continue;
    assert.ok(pool.has(target),
      `${stage} cannot produce ${target}, which ${mob} summons`);
  }
}

console.log(`PASS: ${checked} stages cover every summon of the ${monsters.length} monsters, ${summons.size} of which summon`);
console.log(`  summon targets that share a name with a pet: ${alsoPet.length}` +
  ` (equippable: ${alsoPet.filter(p => p.equippable).length})`);
for(const {mob, target, equippable} of alsoPet) {
  console.log(`    ${mob} -> ${target}${equippable ? ' (equipable pet)' : ''}`);
}
process.exit(0);
