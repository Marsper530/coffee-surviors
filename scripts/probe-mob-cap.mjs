// The mob cap, and what relaxing it would do.
//
// `f5e1507` settled that the GEAR is the bottleneck of a Relic set:
// 72 runs for the nine pieces, against 6.7 runs for the two rows of
// jewels.  The gear is held down by one number, the cap the server
// enforces on a settlement:
//
//     the mob gear of a run: max(4, ceil(4 * difficulty))
//
// That cap is the only thing between the player and the gear the waves
// would actually produce.  This measures what happens to the supply of
// a Relic set when the cap is relaxed, so the choice is made on numbers
// rather than on a guess.
//
// Everything here is the client's own drop algorithm: a mob drops at
// most one piece, the chance of that piece is the chance of any of its
// items, and the client stops itself at the cap the server sent.
//
// Usage:  node scripts/probe-mob-cap.mjs
import './native-host.mjs';
import {readFileSync, writeFileSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const modulePath = resolve(root, 'var/mob-cap-engine.mjs');
let source = readFileSync(resolve(root, 'native-engine.mjs'), 'utf8')
  .replaceAll('"./client/build/', '"' + pathToFileURL(resolve(root, 'client/build')).href + '/');
source += '\nexport const dropRate = ry;\nexport const gearCapOf = Fl;\nexport const easyCap = md;\n';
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

// The chance that a mob drops a piece of gear at all.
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

// The supply of a slot per run, at a given mob cap.
function supply(mobCap, trials) {
  const per = Object.fromEntries(SLOTS.map(s => [s, 0]));
  for (let t = 0; t < trials; t++) {
    const rng = mulberry(31337 + t * 2654435761);
    const runPer = Object.fromEntries(SLOTS.map(s => [s, 0]));
    for (const stage of STAGES) {
      let mobLoot = 0;
      for (const [mob, n] of mobCounts(stage)) {
        const p = gearChance(mob, 1, false);
        if (p <= 0) continue;
        const kills = Math.floor(n + rng());
        for (let k = 0; k < kills; k++) {
          if (mobLoot >= mobCap) break;
          if (rng() >= p) continue;
          mobLoot++;
          const s = drawSlot(mob, rng, false);
          if (s) runPer[s]++;
        }
      }
      const bossDrops = new Map();
      for (const [g, ids] of bossGroups(stage)) {
        const rolls = Math.max(1, rules.monsters[ids[0]].lootRolls ?? 1);
        const p = gearChance(ids[0], 1, true);
        if (p <= 0) continue;
        for (let r = 0; r < rolls; r++) {
          const already = bossDrops.get(g) ?? 0;
          if (already >= rolls) break;
          if (rng() >= p) continue;
          bossDrops.set(g, already + 1);
          const s = drawSlot(ids[0], rng, true);
          if (s) runPer[s]++;
        }
      }
    }
    for (const s of SLOTS) per[s] += runPer[s] / trials;
  }
  return per;
}

const TRIALS = 6000;
console.log('=== 1. the cap today ===');
console.log('  the server enforces: max(4, ceil(4 * difficulty)) pieces from the mobs');
console.log('  at the normal difficulty that is 4 pieces per run.');
console.log(`  the official cap of the build is ${engine.gearCapOf(1)} (Fl(1)),`);
console.log('  and the help text of the build says the same: it never binds.');
console.log('');

console.log('=== 2. what a relaxed cap would give ===');
console.log('  A ROUND is one run of each of the three tier-3 stages, so the');
console.log('  numbers here are per round.  `scripts/probe-supply-official.mjs`');
console.log('  counts per single stage, which is three times as many runs.');
console.log('');
console.log('  the supply of the rarest slot (garment) and of the whole set:');
console.log('');
console.log('  mob cap   garment/run   a set in   the pieces a run gives');
const rows = [];
for (const cap of [4, 6, 8, 10, 12, 16, 24, 32, 1000]) {
  const per = supply(cap, TRIALS);
  const rarest = [...SLOTS].sort((a, b) => per[a] - per[b])[0];
  const setRuns = 9 / per[rarest];
  let pieces = 0;
  for (const stage of STAGES) {
    const counts = mobCounts(stage);
    for (const [mob, n] of counts) pieces += n * gearChance(mob, 1, false);
  }
  rows.push({cap, rarest, rate: per[rarest], setRuns, pieces});
  console.log(`  ${String(cap).padStart(6)}   ${per[rarest].toFixed(3).padStart(9)}`
    + `   ${setRuns.toFixed(0).padStart(8)}   ${(pieces / STAGES.length).toFixed(2)}`);
}

console.log('');
console.log('=== 3. where the jewels sit against it ===');
const JEWELS = 2.67;
console.log(`  the two rows of jewels need ${(18 / JEWELS).toFixed(1)} runs` + ' of a single stage.');
console.log('  So the moment the gear is faster than the jewels, the jewels');
console.log('  become the bottleneck again and the cap stops mattering:');
for (const r of rows) {
  const mark = r.setRuns > 18 / JEWELS ? 'gear is slower' : 'jewels are slower';
  console.log(`    cap ${String(r.cap).padStart(5)}: the set takes ${r.setRuns.toFixed(0).padStart(4)} runs`
    + `  ->  ${mark}`);
}
console.log('');
console.log('  the cap that makes the two even is around:');
const even = rows.find(r => r.setRuns <= 18 / JEWELS);
if (even) {
  console.log(`    cap ${even.cap}: the set takes ${even.setRuns.toFixed(0)} runs,`
    + ` against ${(18 / JEWELS).toFixed(1)} runs of jewels.`);
} else {
  console.log('    none of the caps tried reaches it; the gear stays the bottleneck.');
}
process.exit(0);
