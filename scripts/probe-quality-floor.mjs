// Which quality floor makes the second row of sockets worth a tier-3
// condition -- and does it really?
//
// The earlier scratch measured the value of a row of sockets over the
// real supply of jewels and found that at the current supply the
// second row does not pay for one condition.  It then measured the
// value of the row for a range of quality floors and reported that
// only the Legendary floor (+69 GS) is worth the hardest condition
// (+68 GS).
//
// That last claim is a knife edge: one GS over the tax.  The affixes of
// a set are rolled at random, so a single measurement of the row
// carries an error of about +/-13 GS at 95%, and a claim that sits one
// GS above the threshold cannot be made from one measurement.
//
// This measures each floor with enough rolls to give an interval, and
// asks the question properly: the floor is worth the tax only if the
// LOWER end of the interval is still above it.
//
// Usage:  node scripts/probe-quality-floor.mjs
import './native-host.mjs';
import {readFileSync, writeFileSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
let src = readFileSync(resolve(root, 'native-engine.mjs'), 'utf8')
  .replaceAll('"./client/build/', '"' + pathToFileURL(resolve(root, 'client/build')).href + '/');
src += '\nexport const affixesOf = Sh;\n';
writeFileSync(resolve(root, 'var/qfloor-engine.mjs'), src);
const engine = await import(pathToFileURL(resolve(root, 'var/qfloor-engine.mjs')));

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

// The supply mix of the jewels, at the discovery that is already the
// cap: the best the current system can produce.
const MIX = {0: 0.0, 1: 12.3, 2: 39.0, 3: 34.3, 4: 14.4, 5: 0.0};
function mixWithFloor(floor) {
  const out = {};
  let moved = 0;
  for (const q of [0, 1, 2, 3, 4]) {
    const v = MIX[q] ?? 0;
    if (q < floor) { moved += v; continue; }
    out[q] = v;
  }
  out[floor] = (out[floor] ?? 0) + moved;
  return out;
}
function drawFrom(mix, rng) {
  let r = rng() * 100;
  let q = 4;
  for (const k of [0, 1, 2, 3, 4]) { r -= mix[k] ?? 0; if (r < 0) { q = k; break; } }
  return `g.${STATS[Math.floor(rng() * STATS.length)]}.${q}`;
}

function setWith(affixes, jewelsFor) {
  const character = {...base, id: 'qf', level: 50, jobLevel: 50,
    equipped: {}, stats: {...(base.stats || {})}};
  const inventory = [];
  SLOTS.forEach((slot) => {
    const uid = `qf-${slot}`;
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

const TRIALS = 60;
const FLOORS = [[-1, 'as it is'], [2, 'Rare'], [3, 'Epic'], [4, 'Legendary']];
const GATES = [['geffen', 56], ['goblin_camp', 62], ['goblin_throne', 68]];

console.log(`  ${TRIALS} rolls per floor, a fresh set of affixes each time`);
console.log('');
console.log('  floor      the mix                    row 2            the tax of a condition');
console.log('                                                     geffen  camp  throne');
for (const [floor, label] of FLOORS) {
  const mix = floor < 0 ? MIX : mixWithFloor(floor);
  const rng = mulberry(20261213);
  const values = [];
  for (let t = 0; t < TRIALS; t++) {
    const affixes = {};
    for (const slot of SLOTS) affixes[slot] = engine.affixesOf(5, 3, ITEM[slot], JOB);
    const j = [];
    for (let i = 0; i < SLOTS.length * 2; i++) j.push(drawFrom(mix, rng));
    const one = setWith(affixes, (slot) => [j[SLOTS.indexOf(slot)]]);
    const two = setWith(affixes, (slot) => [j[SLOTS.indexOf(slot)], j[SLOTS.length + SLOTS.indexOf(slot)]]);
    values.push(two - one);
  }
  const mean = values.reduce((x, y) => x + y, 0) / values.length;
  const sd = Math.sqrt(values.reduce((x, y) => x + (y - mean) ** 2, 0) / (values.length - 1));
  const lo = mean - 1.96 * sd;
  const mixLabel = Object.entries(mix).filter(([, v]) => v > 0)
    .map(([q, v]) => `${['C', 'U', 'R', 'E', 'L'][Number(q)]} ${v.toFixed(1)}%`).join(' ');
  const verdicts = GATES.map(([, tax]) => {
    if (lo > tax) return 'pays';
    if (mean > tax) return 'borderline';
    return 'no';
  });
  console.log(`  ${label.padEnd(10)} ${mixLabel.padEnd(25)}`
    + ` ${mean.toFixed(1).padStart(5)} +/- ${(1.96 * sd).toFixed(1).padStart(4)} GS`
    + `   ${GATES.map(([, tax]) => String(tax).padStart(6)).join('')}`
    + `   ${verdicts.join(' | ')}`);
}
console.log('');
console.log('  "pays" means the lower end of the 95% interval is still above the tax;');
console.log('  "borderline" means the mean is above it but the interval is not.');
process.exit(0);
