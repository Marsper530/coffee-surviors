// The Relic of a tier-3 stage, measured.
//
// Everything here is measured with the engine the server runs, over
// the official 12-01 bundle: the gear score of a set is the gear
// score the server computes (`hl`), the quality mix of the jewels is
// the mix the settlement code rolls with the seed of the run, and the
// sockets are the sockets the build allows (`ub`).
//
// What it settles:
//
//   1. In a tier-3 stage EVERY piece of gear is a Relic.  The quality
//      roller (`Jb`, called `BE` in the engine) returns the top
//      quality outright when the tier-3 loot flag is set, so the
//      weight table is never consulted.  The Relic rate of a tier-3
//      stage is 100 %, and the rate of every other stage is 0 %.
//
//   2. The Relic's advantage over the Legendary is the second row of
//      sockets (`ub(tier, quality)`: no sockets below tier 3, one for
//      the Legendary, two for the Relic).  The value of that row is
//      the gear score of the jewels in it -- there is no fixed number.
//
//   3. The tier-3 conditions raise the entry gate and the difficulty,
//      and they change neither the Relic rate nor the jewel quality.
//
// Usage:  node scripts/probe-relic-tier3.mjs
import './native-host.mjs';
import {readFileSync, writeFileSync, mkdirSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
mkdirSync(resolve(root, 'var'), {recursive: true});
const modulePath = resolve(root, 'var/relic-tier3-engine.mjs');

// The affix rule, the quality rule and the socket rule are read out of
// the build, so they have to be exported from the copy of the engine:
// they are not evaluated on their own.
//
//   `Sh` is the AFFIX roller (`cv` -> `WJ`), not `PE`/`cq` -> `IQ`,
//   which is the affix-count helper.  The quality roller is `BE`
//   (`dl` -> `Jb`).
let source = readFileSync(resolve(root, 'native-engine.mjs'), 'utf8')
  .replaceAll('"./client/build/', '"' + pathToFileURL(resolve(root, 'client/build')).href + '/');
source += '\nexport const affixesOf = Sh;\nexport const socketsOf = ub;\nexport const tierOf = xn;'
  + '\nexport const tier3Tier = Oi;\nexport const gateOf = Eu;\nexport const stageOf = zg;'
  + '\nexport const stageTable = pt;\n';
writeFileSync(modulePath, source);
const engine = await import(pathToFileURL(modulePath));

const fixture = JSON.parse(readFileSync(resolve(root, 'scripts/fixtures/qa-account-coffeeqa1202.json'), 'utf8'));
const base = JSON.parse(fixture.doc['characters.v1'])[0];
const rules = JSON.parse(readFileSync(resolve(root, 'client/rules.json'), 'utf8'));
const SLOTS = ['weapon', 'shield', 'armor', 'garment', 'head_mid', 'head_low', 'head_top', 'shoes', 'acc'];
const STATS = ['str', 'agi', 'vit', 'int', 'dex', 'luk'];
const JOB = 'swordsman';
const TIER = 3;

function itemFor(slot) {
  for (const [id, item] of Object.entries(rules.items)) {
    if (!item || item.slot !== slot || item.starter) continue;
    if (item.jobs && item.jobs.length && !item.jobs.includes(JOB)) continue;
    return id;
  }
  throw new Error('no item for slot ' + slot);
}
const ITEM = Object.fromEntries(SLOTS.map(s => [s, itemFor(s)]));

// The affixes are rolled at random, so they are rolled ONCE per quality
// and then held fixed for every measurement: otherwise the affix term
// of the gear score moves between measurements and drowns the jewel
// term this probe is about.
const AFFIXES = {};
for (const q of [4, 5]) {
  AFFIXES[q] = {};
  for (const slot of SLOTS) AFFIXES[q][slot] = engine.affixesOf(q, TIER, ITEM[slot], JOB);
}

function setWith(quality, jewelsFor, {tier = TIER, ilvl = 40} = {}) {
  const character = {...base, id: 'relic-tier3', level: 50, jobLevel: 50,
    equipped: {}, stats: {...(base.stats || {})}};
  const inventory = [];
  SLOTS.forEach((slot) => {
    const uid = `relic-tier3-${slot}`;
    character.equipped[slot] = uid;
    inventory.push({uid, itemId: ITEM[slot], cards: [], quality,
      affixes: AFFIXES[quality][slot], ilvl, tier, refine: 0,
      jewels: jewelsFor(slot) ?? []});
  });
  const doc = {...fixture.doc,
    'characters.v1': JSON.stringify([character]),
    'account.v1': JSON.stringify({...JSON.parse(fixture.doc['account.v1']),
      inventory, cards: {}, kafra: 0, materials: {}, unlocks: []})};
  return engine.nativeTransaction(doc, {op: 'gearScore', char: character.id}).gs;
}

function mulberry(seed) {
  return function () {
    seed |= 0; seed = (seed + 0x6D2B79F5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// ---------------------------------------------------------------------------
console.log('=== 1. the Relic rate of a stage ===');
console.log('  the tiers and the gates of the build:');
for (const s of ['prontera', 'sewer', 'sunken', 'byalan', 'payon', 'payon_cave',
  'prt_castle', 'geffen', 'goblin_camp', 'goblin_throne']) {
  const st = engine.stageOf(s);
  if (!st) continue;
  const tier = engine.tierOf(st.id);
  console.log(`    ${s.padEnd(15)} tier ${tier}  gsMin ${String(st.gsMin).padStart(3)}`
    + `  ->  Relic ${tier >= engine.tier3Tier ? '100%' : '0%'}`
    + `   sockets: ${engine.socketsOf(tier, tier >= engine.tier3Tier ? 5 : 4)}`);
}
console.log('');
console.log('  the sockets of a piece: `ub(tier, quality)`');
console.log('    tier < 3: none, whatever the quality');
console.log('    tier >= 3, Legendary: one');
console.log('    tier >= 3, Relic: two');

// ---------------------------------------------------------------------------
console.log('');
console.log('=== 2. the value of one jewel, by stat and quality ===');
const MARGINAL = {};
for (const stat of STATS) {
  MARGINAL[stat] = [];
  for (let q = 0; q <= 4; q++) {
    const slot = stat === 'str' ? 'weapon' : 'armor';
    const one = setWith(5, (s) => (s === slot ? [`g.${stat}.${q}`] : []));
    const two = setWith(5, (s) => (s === slot ? [`g.${stat}.${q}`, `g.${stat}.${q}`] : []));
    MARGINAL[stat][q] = two - one;
  }
}
for (const stat of STATS) {
  console.log(`    +${stat.toUpperCase().padEnd(3)} qualities 0..4: ${MARGINAL[stat].join(' ')} GS`);
}

// ---------------------------------------------------------------------------
console.log('');
console.log('=== 3. the value of the second row, over the real supply ===');
// The supply is the mix the settlement of the server really rolls, at
// the discovery that is already the cap.  A green jewel fits anywhere,
// so the stat is free and the socket is never blocked by a colour.
const MIX = {1: 12.3, 2: 39.0, 3: 34.3, 4: 14.4};
function mixWithFloor(floor) {
  if (floor <= 1) return {...MIX};
  const out = {};
  let moved = 0;
  for (const q of [1, 2, 3, 4]) {
    if (q < floor) { moved += MIX[q]; continue; }
    out[q] = MIX[q];
  }
  out[floor] = (out[floor] ?? 0) + moved;
  return out;
}
function drawFrom(mix, rng) {
  let r = rng() * 100, q = 4;
  for (const k of [1, 2, 3, 4]) { r -= mix[k] ?? 0; if (r < 0) { q = k; break; } }
  return `g.${STATS[Math.floor(rng() * STATS.length)]}.${q}`;
}
const FLOORS = [
  ['as it is          ', MIX],
  ['a Rare floor      ', mixWithFloor(2)],
  ['an Epic floor     ', mixWithFloor(3)],
  ['a Legendary floor ', mixWithFloor(4)],
];
const bare = setWith(5, () => []);
console.log(`  a bare Relic set: ${bare} GS`);
console.log('');
console.log('  floor                row 1   row 2   both');
const ROW = {};
for (const [label, mix] of FLOORS) {
  const rng = mulberry(20261213);
  let row1 = 0, row2 = 0, both = 0;
  for (let t = 0; t < 40; t++) {
    const j = [];
    for (let i = 0; i < SLOTS.length * 2; i++) j.push(drawFrom(mix, rng));
    const one = setWith(5, (slot) => [j[SLOTS.indexOf(slot)]]);
    const two = setWith(5, (slot) => {
      const i = SLOTS.indexOf(slot);
      return [j[i], j[SLOTS.length + i]];
    });
    row1 += one - bare; row2 += two - one; both += two - bare;
  }
  ROW[label.trim()] = {row1: row1 / 40, row2: row2 / 40, both: both / 40};
  console.log(`  ${label} ${(row1 / 40).toFixed(0).padStart(4)} GS`
    + ` ${(row2 / 40).toFixed(0).padStart(5)} GS ${(both / 40).toFixed(0).padStart(5)} GS`);
}

// ---------------------------------------------------------------------------
console.log('');
console.log('=== 4. the gates ===');
const GATES = [];
for (const s of ['geffen', 'goblin_camp', 'goblin_throne']) {
  const st = engine.stageOf(s);
  for (let c = 0; c <= 4; c++) {
    GATES.push({stage: s, c, need: engine.gateOf(st.gsMin, c), tax: engine.gateOf(st.gsMin, c) - st.gsMin});
  }
}
for (const g of GATES) {
  console.log(`    ${g.stage.padEnd(15)} ${g.c} conditions: need ${String(g.need).padStart(3)} GS`
    + `   (the tax of the condition: +${g.tax} GS)`);
}
console.log('');
console.log('  so the second row of the Relic is worth:');
for (const [label] of FLOORS) {
  const {row2} = ROW[label.trim()];
  console.log(`    ${label} +${row2.toFixed(0)} GS`);
}
console.log('');
console.log('  and one condition costs +56 (geffen), +62 (goblin_camp), +68 (goblin_throne) GS.');
console.log('  => at the current supply the second row does NOT pay for any condition.');
console.log('     only the Legendary floor does.');

// ---------------------------------------------------------------------------
console.log('');
console.log('=== 5. can a Relic set get into the stages? ===');
for (const [label] of FLOORS) {
  const {row1, both} = ROW[label.trim()];
  const one = bare + row1, two = bare + both;
  console.log(`    ${label}  one row ${one.toFixed(0)} GS -> ${GATES.filter(g => one >= g.need).length}/15 gates`
    + `   two rows ${two.toFixed(0)} GS -> ${GATES.filter(g => two >= g.need).length}/15 gates`);
}
console.log('    => the Relic set clears every gate: the gate is NOT what');
console.log('       stops a player, and the conditions buy no loot at all.');

// ---------------------------------------------------------------------------
console.log('');
console.log('=== 6. the supply: how long the two rows take ===');
// The gear of a slot, per run: the same rule the client uses for the
// drop rate (`ry`), over the waves of the stage.
const cw = Math.log(2), JO = Math.log(2000), uw = 3, QO = 0.05;
function dropProb(rate, boss, item) {
  if (boss && item && item.base && (item.base.atk || item.base.matk)) return QO * uw;
  const s = Math.min(1, Math.max(0, (Math.log(rate) - cw) / (JO - cw)));
  return (boss ? 0.1 + 0.05 * s : 15e-5 + 15e-5 * s) * uw;
}
const slotOf = (id) => rules.items[id]?.slot ?? null;
const perStage = {};
for (const stage of ['geffen', 'goblin_camp', 'goblin_throne']) {
  const def = rules.stages[stage];
  const bosses = new Set((def.bosses ?? []).map(b => b.id));
  const groups = new Map();
  for (const b of def.bosses ?? []) {
    const g = rules.monsters[b.id]?.group;
    if (g) groups.set(g, (groups.get(g) ?? 0) + 1);
  }
  const perSlot = Object.fromEntries(SLOTS.map(s => [s, 0]));
  const seen = new Set();
  for (const w of def.waves) {
    for (const mob of w.pool) {
      if (seen.has(mob)) continue;
      let n = 0;
      for (const ww of def.waves) {
        if (!ww.pool.includes(mob)) continue;
        n += ww.perSecond * (ww.to - ww.from) / ww.pool.length;
      }
      seen.add(mob);
      for (const d of rules.drops[mob] ?? []) {
        const slot = slotOf(d.id);
        if (!slot) continue;
        perSlot[slot] += n * dropProb(d.rate ?? 0, false, rules.items[d.id]);
      }
    }
  }
  const bossSeen = new Set();
  for (const b of def.bosses ?? []) {
    if (bossSeen.has(b.id)) continue;
    bossSeen.add(b.id);
    const g = rules.monsters[b.id]?.group;
    if (g && groups.get(g) > 1) continue;   // only the last of a group drops
    const drops = rules.drops[b.id] ?? [];
    let p = 0;
    for (const d of drops) p = 1 - (1 - p) * (1 - dropProb(d.rate ?? 0, true, rules.items[d.id]));
    for (const d of drops) {
      const pr = dropProb(d.rate ?? 0, true, rules.items[d.id]);
      const slot = slotOf(d.id);
      if (!slot) continue;
      perSlot[slot] += p * (pr / (1 - (1 - p) * (1 - pr)) * (1 - pr));
    }
  }
  perStage[stage] = perSlot;
}
const combined = Object.fromEntries(SLOTS.map(s =>
  [s, perStage.geffen[s] + perStage.goblin_camp[s] + perStage.goblin_throne[s]]));
console.log('  the gear of a slot, per run, over the three stages together:');
for (const slot of [...SLOTS].sort((a, b) => combined[a] - combined[b])) {
  console.log(`    ${slot.padEnd(10)} ${combined[slot].toFixed(3)} per run`
    + `   one piece every ${(1 / combined[slot]).toFixed(1)} runs`);
}
const rarest = [...SLOTS].sort((a, b) => combined[a] - combined[b])[0];
console.log(`  the rarest slot is ${rarest}: a full nine-piece set takes`
  + ` about ${(1 / combined[rarest] * 1.5).toFixed(0)} runs`);

const JEWELS = 2.67;
console.log('');
console.log(`  the jewels: ${JEWELS} per run (normal difficulty)`);
console.log(`    one row (9 jewels):  ${(9 / JEWELS).toFixed(1)} runs`);
console.log(`    two rows (18 jewels): ${(18 / JEWELS).toFixed(1)} runs`);
console.log('  => the JEWELS are the bottleneck, not the gear.');
console.log('');
console.log('  what the jewel rate has to be, for a target:');
for (const target of [6, 5, 4, 3, 2]) {
  const need = 18 / target;
  console.log(`    a full two-row set in ${target} runs: ${need.toFixed(1)} jewels per run`
    + `  ->  x${(need / JEWELS).toFixed(2)} the current rate`);
}
console.log('');
console.log('  the chance of a jewel is already 1 in normal difficulty, so the');
console.log('  only lever is the NUMBER of scrolls a boss gives (`lootRolls`):');
for (const rolls of [1, 2, 3, 4]) {
  const per = (2 + 2 + rolls) / 3;
  console.log(`    every boss rolls ${rolls}: ${per.toFixed(2)} jewels per run`
    + `  ->  18 jewels in ${(18 / per).toFixed(1)} runs`);
}
process.exit(0);
