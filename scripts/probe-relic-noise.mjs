// How much of the Relic score is noise?
//
// The affixes of a piece of gear are rolled at random, so a set of
// nine pieces has a spread of its score.  Two probes of the same
// "bare Relic set" measured 552 and 569 GS, which is this spread and
// not a disagreement between the two.
//
// This measures the spread, so the numbers that are read off a single
// roll can be given the error they carry.  The value of a row of
// sockets is a PAIRED difference -- the same set, with and without the
// row -- so the noise of the affixes cancels in it, and this measures
// that too.
//
// Usage:  node scripts/probe-relic-noise.mjs
import './native-host.mjs';
import {readFileSync, writeFileSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
let src = readFileSync(resolve(root, 'native-engine.mjs'), 'utf8')
  .replaceAll('"./client/build/', '"' + pathToFileURL(resolve(root, 'client/build')).href + '/');
src += '\nexport const affixesOf = Sh;\n';
writeFileSync(resolve(root, 'var/relic-noise-engine.mjs'), src);
const engine = await import(pathToFileURL(resolve(root, 'var/relic-noise-engine.mjs')));

const fixture = JSON.parse(readFileSync(resolve(root, 'scripts/fixtures/qa-account-coffeeqa1202.json'), 'utf8'));
const base = JSON.parse(fixture.doc['characters.v1'])[0];
const rules = JSON.parse(readFileSync(resolve(root, 'client/rules.json'), 'utf8'));
const SLOTS = ['weapon', 'shield', 'armor', 'garment', 'head_mid', 'head_low', 'head_top', 'shoes', 'acc'];
const JOB = 'swordsman';
const STATS = ['str', 'agi', 'vit', 'int', 'dex', 'luk'];

function itemFor(slot) {
  for (const [id, item] of Object.entries(rules.items)) {
    if (!item || item.slot !== slot || item.starter) continue;
    if (item.jobs && item.jobs.length && !item.jobs.includes(JOB)) continue;
    return id;
  }
  throw new Error('no item for slot ' + slot);
}
const ITEM = Object.fromEntries(SLOTS.map(s => [s, itemFor(s)]));

function mulberry(seed) {
  return function () {
    seed |= 0; seed = (seed + 0x6D2B79F5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// The jewels of the mix, with the seed of the run: the supply mix of
// the jewels at the discovery that is already the cap.
const MIX = {0: 0.0, 1: 12.3, 2: 39.0, 3: 34.3, 4: 14.4, 5: 0.0};
function drawJewel(rng) {
  let r = rng() * 100;
  let q = 4;
  for (const k of [0, 1, 2, 3, 4]) { r -= MIX[k] ?? 0; if (r < 0) { q = k; break; } }
  return `g.${STATS[Math.floor(rng() * STATS.length)]}.${q}`;
}

function setWith(affixes, jewelsFor) {
  const character = {...base, id: 'rn', level: 50, jobLevel: 50,
    equipped: {}, stats: {...(base.stats || {})}};
  const inventory = [];
  SLOTS.forEach((slot) => {
    const uid = `rn-${slot}`;
    character.equipped[slot] = uid;
    inventory.push({uid, itemId: ITEM[slot], cards: [], quality: 5,
      affixes: affixes[slot], ilvl: 40, tier: 3, refine: 0,
      jewels: jewelsFor(slot) ?? []});
  });
  const doc = {...fixture.doc,
    'characters.v1': JSON.stringify([character]),
    'account.v1': JSON.stringify({...JSON.parse(fixture.doc['account.v1']),
      inventory, cards: {}, kafra: 0, materials: {}, unlocks: []})};
  return engine.nativeTransaction(doc, {op: 'gearScore', char: character.id}).gs;
}

const TRIALS = 120;
const bare = [];
const row1 = [];
const row2 = [];
const rng = mulberry(20261213);
for (let t = 0; t < TRIALS; t++) {
  // the affixes are rolled fresh, the way a real set is rolled
  const affixes = {};
  for (const slot of SLOTS) affixes[slot] = engine.affixesOf(5, 3, ITEM[slot], JOB);
  const j = [];
  for (let i = 0; i < SLOTS.length * 2; i++) j.push(drawJewel(rng));
  const b = setWith(affixes, () => []);
  const one = setWith(affixes, (slot) => [j[SLOTS.indexOf(slot)]]);
  const two = setWith(affixes, (slot) => [j[SLOTS.indexOf(slot)], j[SLOTS.length + SLOTS.indexOf(slot)]]);
  bare.push(b);
  row1.push(one - b);
  row2.push(two - one);
}
function stats(a) {
  const s = [...a].sort((x, y) => x - y);
  const mean = a.reduce((x, y) => x + y, 0) / a.length;
  const sd = Math.sqrt(a.reduce((x, y) => x + (y - mean) ** 2, 0) / (a.length - 1));
  return {mean, sd, min: s[0], max: s[s.length - 1],
    p10: s[Math.floor(s.length * 0.1)], p90: s[Math.floor(s.length * 0.9)]};
}
const b = stats(bare), r1 = stats(row1), r2 = stats(row2);
console.log(`  ${TRIALS} rolls of a fresh set each time`);
console.log('');
console.log('  the score of a bare Relic set (nine pieces, affixes rolled at random):');
console.log(`     mean ${b.mean.toFixed(1)} GS   sd ${b.sd.toFixed(1)}   range ${b.min}..${b.max}   p10 ${b.p10} p90 ${b.p90}`);
console.log('     so any single measurement of it carries about +/- '
  + (1.96 * b.sd).toFixed(0) + ' GS of error (95%).');
console.log('');
console.log('  the value of a row of sockets (a PAIRED difference, the affix noise cancels):');
console.log(`     row 1: mean ${r1.mean.toFixed(1)} GS   sd ${r1.sd.toFixed(1)}   95% +/- ${(1.96 * r1.sd).toFixed(1)}`);
console.log(`     row 2: mean ${r2.mean.toFixed(1)} GS   sd ${r2.sd.toFixed(1)}   95% +/- ${(1.96 * r2.sd).toFixed(1)}`);
console.log('');
const TAX = {geffen: 56, goblin_camp: 62, goblin_throne: 68};
for (const [name, tax] of Object.entries(TAX)) {
  const lo = r2.mean - 1.96 * r2.sd;
  console.log(`  row 2 vs the tax of ${name} (+${tax} GS):`
    + ` mean ${r2.mean.toFixed(1)} vs ${tax}`
    + `  ${r2.mean > tax ? 'PAYS' : 'DOES NOT PAY'}`
    + `  (95% lower bound ${lo.toFixed(1)}: ${lo > tax ? 'pays' : 'does not pay'})`);
}
process.exit(0);
