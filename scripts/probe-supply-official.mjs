// The supply of a run, measured against the CLIENT's own drop algorithm.
//
// The earlier numbers counted every item a mob could drop.  The client
// does not do that: a mob drops AT MOST ONE piece of gear, and the
// chance of that piece is the chance of any of its items.  The client
// also stops itself at the cap the server gave it, so a run never
// carries more than the cap allows.
//
// Everything here is the algorithm of the build:
//
//   - the chance of a mob: `1 - prod(1 - rate * difficulty)`,
//   - a boss: `lootRolls` chances, each of them the same chance,
//   - the mob cap and the boss cap: the cap the server sent,
//   - the gear cap of the build (`Fl`): 100000, which never binds.
//
// Usage:  node scripts/probe-supply-official.mjs
import './native-host.mjs';
import {readFileSync, writeFileSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const modulePath = resolve(root, 'var/supply-official-engine.mjs');
let source = readFileSync(resolve(root, 'native-engine.mjs'), 'utf8')
  .replaceAll('"./client/build/', '"' + pathToFileURL(resolve(root, 'client/build')).href + '/');
source += '\nexport const dropRate = ry;\nexport const gearCapOf = Fl;\nexport const easyCap = md;\nexport const diffIndex = Dr;\n';
writeFileSync(modulePath, source);
const engine = await import(pathToFileURL(modulePath));

const rules = JSON.parse(readFileSync(resolve(root, 'client/rules.json'), 'utf8'));
const SLOTS = ['weapon', 'shield', 'armor', 'garment', 'head_mid', 'head_low', 'head_top', 'shoes', 'acc'];
const STAGES = ['geffen', 'goblin_camp', 'goblin_throne'];

function mulberry(seed) {
  return function () {
    seed |= 0; seed = (seed + 0x6D2B79F5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// The chance that a mob drops a piece of gear at all: the build takes
// the chance of each item and multiplies the chance of NOT dropping it.
function gearChance(mobId, index, isBoss) {
  const drops = rules.drops[mobId] ?? [];
  let none = 1;
  for (const d of drops) {
    const item = rules.items[String(d.id)];
    if (!item || !item.slot) continue;
    const p = engine.dropRate(d.id, d.rate ?? 0, isBoss, item) * index;
    none *= (1 - Math.min(1, p));
  }
  return 1 - none;
}

// The number of mobs of a kind in a run.
function mobCounts(stageId) {
  const def = rules.stages[stageId];
  const counts = new Map();
  const seen = new Set();
  for (const w of def.waves) {
    for (const mob of w.pool) {
      if (seen.has(mob)) continue;
      seen.add(mob);
      let n = 0;
      for (const ww of def.waves) {
        if (!ww.pool.includes(mob)) continue;
        n += ww.perSecond * (ww.to - ww.from) / ww.pool.length;
      }
      counts.set(mob, n);
    }
  }
  return counts;
}

// The bosses, by group: a group drops once, when its last member falls.
function bossGroups(stageId) {
  const def = rules.stages[stageId];
  const bosses = (def.bosses ?? []).slice();
  if (def.rare && def.rare.id) bosses.push({id: def.rare.id});
  const groups = new Map();
  for (const b of bosses) {
    const g = rules.monsters[b.id].group ?? b.id;
    if (!groups.has(g)) groups.set(g, []);
    groups.get(g).push(b.id);
  }
  return groups;
}

// The server's cap, as `run_cap` in standalone.py builds it.
function serverCap(stageId, mult) {
  const def = rules.stages[stageId];
  const bosses = (def.bosses ?? []).slice();
  if (def.rare && def.rare.id) bosses.push({id: def.rare.id});
  return {
    mob: Math.max(4, Math.ceil(4 * mult)),
    card: 4,
    boss: Object.fromEntries(bosses.map(b =>
      [rules.monsters[b.id].group ?? b.id, Math.max(1, rules.monsters[b.id].lootRolls ?? 1)])),
  };
}

// Which slot a piece of gear falls into, drawn from the pool of the mob.
function drawSlot(mobId, rng, isBoss) {
  const drops = (rules.drops[mobId] ?? [])
    .map(d => ({item: rules.items[String(d.id)], rate: d.rate ?? 0}))
    .filter(x => x.item && x.item.slot);
  if (!drops.length) return null;
  const ps = drops.map(x => engine.dropRate(x.item.id, x.rate, isBoss, x.item));
  const total = ps.reduce((a, b) => a + b, 0);
  if (total <= 0) return null;
  let r = rng() * total;
  for (let i = 0; i < drops.length; i++) { r -= ps[i]; if (r < 0) return drops[i].item.slot; }
  return drops[drops.length - 1].item.slot;
}

console.log('=== 1. the three caps ===');
console.log('  the build\'s own gear cap:');
console.log(`    Fl(1) = ${engine.gearCapOf(1)},  Fl(2) = ${engine.gearCapOf(2)},`
  + `  the help text says ${engine.easyCap}`);
console.log('    => the official gear cap never binds.  It is not a limit.');
console.log('');
console.log('  the cap the SERVER enforces on a settlement:');
console.log('    the mob gear of a run: max(4, ceil(4 * difficulty))');
console.log('    a boss: the `lootRolls` of its group');
for (const mult of [1, 1.35, 2.5]) {
  const c = serverCap('geffen', mult);
  console.log(`      difficulty ${String(mult).padEnd(5)} mob cap ${String(c.mob).padStart(3)}`
    + `  card cap ${c.card}  boss caps ${JSON.stringify(c.boss)}`);
}
console.log('');
console.log('  the local rule file (client/rules.json): gearCap = ' + rules.gearCap);
console.log('    -> read by NOTHING.  It is not a cap at all.');
console.log('');

console.log('=== 2. the gear of a run, as the client rolls it ===');
// The client stops itself at the cap, so the cap is what decides the
// supply: the pieces past the cap are never rolled.
const TRIALS = 20000;
const SUPPLY = {};
for (const stage of STAGES) {
  const cap = serverCap(stage, 1);
  const counts = mobCounts(stage);
  const groups = bossGroups(stage);
  const per = Object.fromEntries(SLOTS.map(s => [s, 0]));
  let mobTotal = 0, bossTotal = 0, capped = 0;

  for (let t = 0; t < TRIALS; t++) {
    const rng = mulberry(4242 + t * 104729);
    let mobLoot = 0;
    const runPer = Object.fromEntries(SLOTS.map(s => [s, 0]));
    for (const [mob, n] of counts) {
      const p = gearChance(mob, 1);
      if (p <= 0) continue;
      const kills = Math.floor(n + rng());
      for (let k = 0; k < kills; k++) {
        if (mobLoot >= cap.mob) { capped++; break; }
        if (rng() >= p) continue;
        mobLoot++;
        const slot = drawSlot(mob, rng);
        if (slot) runPer[slot]++;
      }
    }
    const bossDrops = new Map();
    for (const [g, ids] of groups) {
      const rolls = Math.max(1, rules.monsters[ids[0]].lootRolls ?? 1);
      const p = gearChance(ids[0], 1, true);
      if (p <= 0) continue;
      for (let r = 0; r < rolls; r++) {
        const already = bossDrops.get(g) ?? 0;
        if (already >= cap.boss[g]) break;
        if (rng() >= p) continue;
        bossDrops.set(g, already + 1);
        const slot = drawSlot(ids[0], rng, true);
        if (slot) runPer[slot]++;
      }
    }
    for (const s of SLOTS) per[s] += runPer[s] / TRIALS;
    mobTotal += mobLoot / TRIALS;
    bossTotal += [...bossDrops.values()].reduce((a, b) => a + b, 0) / TRIALS;
  }
  SUPPLY[stage] = {per, mobTotal, bossTotal};
  console.log(`  ${stage}:`);
  console.log(`    the mobs drop ${mobTotal.toFixed(2)} pieces per run (the cap is ${cap.mob})`);
  console.log(`    the bosses drop ${bossTotal.toFixed(2)} pieces per run`);
}

console.log('');
console.log('=== 3. where the pieces go ===');
const combined = Object.fromEntries(SLOTS.map(s => [s, 0]));
for (const stage of STAGES) {
  for (const s of SLOTS) combined[s] += SUPPLY[stage].per[s] / STAGES.length;
}
console.log('  the supply of a slot, per run, over the three tier-3 stages:');
for (const slot of [...SLOTS].sort((a, b) => combined[a] - combined[b])) {
  const per = combined[slot];
  console.log(`    ${slot.padEnd(10)} ${per.toFixed(3)} per run`
    + `   one piece every ${per > 0 ? (1 / per).toFixed(1) : 'never'} runs`);
}
const rarest = [...SLOTS].sort((a, b) => combined[a] - combined[b])[0];
const setRuns = 9 / combined[rarest];

console.log('');
console.log('=== 4. the Relic set: gear against jewels ===');
const JEWELS = 2.67;
console.log(`  the GEAR of the nine pieces: ${setRuns.toFixed(0)} runs (the rarest slot, ${rarest})`);
console.log(`  the JEWELS of one row:      ${(9 / JEWELS).toFixed(1)} runs`);
console.log(`  the JEWELS of two rows:     ${(18 / JEWELS).toFixed(1)} runs`);
console.log('');
console.log(setRuns > 18 / JEWELS
  ? '  => the GEAR is the bottleneck, not the jewels.'
  : '  => the JEWELS are the bottleneck, not the gear.');

console.log('');
console.log('=== 5. the jewels ===');
console.log('  a jewel comes only from a boss death, and a group of bosses');
console.log('  gives its jewels once, when the last of its members falls:');
let sum = 0;
for (const stage of STAGES) {
  let scrolls = 0;
  for (const [g, ids] of bossGroups(stage)) scrolls += Math.max(1, rules.monsters[ids[0]].lootRolls ?? 1);
  sum += scrolls;
  console.log(`    ${stage.padEnd(15)} ${scrolls} jewel(s) per run`);
}
const per = sum / STAGES.length;
console.log(`  the average: ${per.toFixed(2)} jewels per run`
  + ` (the chance of a jewel is 1 in the normal difficulty)`);

console.log('');
console.log('=== 6. what the jewel rate has to be ===');
for (const target of [6, 5, 4, 3, 2]) {
  const need = 18 / target;
  console.log(`  a full two-row set in ${target} runs: ${need.toFixed(1)} jewels per run`
    + `   ->  x${(need / per).toFixed(2)} the current rate`);
}
console.log('');
console.log('  the rate of a jewel is already 1, so the only lever is the');
console.log('  NUMBER of scrolls a boss gives (`lootRolls`):');
for (const rolls of [1, 2, 3, 4, 6]) {
  let total = 0;
  for (const stage of STAGES) {
    for (const [g, ids] of bossGroups(stage)) total += rolls;
  }
  const p = total / STAGES.length;
  console.log(`    every boss rolls ${rolls}: ${p.toFixed(2)} jewels per run`
    + `   ->  18 jewels in ${(18 / p).toFixed(1)} runs`);
}
console.log('');
console.log('  and the gear: the same set needs ' + setRuns.toFixed(0) + ' runs, so a jewel');
console.log('  rate that beats the gear is worth nothing above:');
console.log(`    the gear needs ${setRuns.toFixed(0)} runs; a two-row set cannot be faster`);
console.log(`    than ${setRuns.toFixed(0)} runs whatever the jewel rate is.`);
process.exit(0);
