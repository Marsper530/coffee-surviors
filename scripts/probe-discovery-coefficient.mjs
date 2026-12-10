// Measures the real effect of the in-game "尋寶率" (discovery) affix.
//
// The affix shows a percentage: a piece carrying "+9%" carries the value
// 0.09, and a character wears several pieces, so the stat is their sum.
// The quality sampler reads that total d as
//
//     h = d / (1 + d)
//
// and gives every quality step r the weight (1 + h)^r.
//
// The server settles with the same sampler, so this measures the real
// settlement and checks it against the formula, rather than trusting a
// client's own preview.
import './native-host.mjs';
import assert from 'node:assert/strict';
import {readFileSync, writeFileSync, mkdirSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
mkdirSync(resolve(root, 'var'), {recursive: true});
const source = readFileSync(resolve(root, 'native-engine.mjs'), 'utf8')
  .replaceAll('"./client/build/', '"' + pathToFileURL(resolve(root, 'client/build')).href + '/');
const mod = resolve(root, 'var/disc-coef-engine.mjs');
writeFileSync(mod, source);
const engine = await import(pathToFileURL(mod));
const R = engine.preservedRules;

const CHAR_ID = 'disc-coef-0';
const QUALITY = R.qualities.map(q => q.name);
const WEIGHTS = R.qualities.map(q => q.weight);

// A gear piece per slot, so the affixes really add up the way a player
// wears them.
const SLOT_ITEMS = {
  weapon: 1104, armor: 2301, garment: 2502, shoes: 2402, acc: 2603,
};
const SLOT_KEY = {
  weapon: 'weapon', armor: 'armor', garment: 'garment', shoes: 'shoes', acc: 'acc1',
};

function document(pieces, perPiece) {
  const inventory = [];
  const equipped = {};
  let i = 0;
  for (const [slot, itemId] of Object.entries(SLOT_ITEMS)) {
    if (i >= pieces) break;
    const uid = 'g' + i++;
    inventory.push({uid, itemId, cards: [null, null, null], quality: 0,
      affixes: [{stat: 'discovery', value: perPiece}],
      ilvl: 40, tier: 3, refine: 0});
    equipped[SLOT_KEY[slot]] = uid;
  }
  const character = {id: CHAR_ID, slot: 0, name: 'Disc QA', job: 'swordsman',
    level: 50, jobLevel: 50, jobExp: 0, talents: {}, equipped,
    look: {gender: 'm', hair: 0, hairColor: 0, cloth: 0}};
  return {
    'characters.v1': JSON.stringify([character]),
    'account.v1': JSON.stringify({inventory, cards: {}, kafra: 0, materials: {}, unlocks: []}),
  };
}

// A normal monster: the minis and the MVP raise the quality floor, and
// that floor has nothing to do with discovery.
function pickMob(stageId) {
  const stage = R.stages[stageId];
  const pool = [...new Set(stage.waves.flatMap(w => w.pool))];
  const plain = pool.find(m => (R.drops[m] ?? []).length && !R.monsters[m]?.boss);
  assert.ok(plain, `${stageId} has a normal monster that drops gear`);
  return plain;
}

function engineRates(stage, t3, pieces, perPiece, rounds) {
  const mob = pickMob(stage);
  const RUN = {stage, character_id: CHAR_ID,
    request: {easy: false, t3}, cap: {mob: 100000, card: 100, boss: {}}};
  const counts = new Map();
  let total = 0;
  for (let i = 0; i < rounds; i++) {
    const doc = document(pieces, perPiece);
    const body = {op: 'loot', key: 'disc-coef', kills: {[mob]: 50}, secs: 10,
      dr: {[mob]: [50, 0]}};
    const reply = engine.nativeTransaction(doc, body, RUN);
    for (const gear of reply.granted?.gear ?? []) {
      counts.set(gear.quality, (counts.get(gear.quality) ?? 0) + 1);
      total++;
    }
  }
  return {rates: QUALITY.map((_, i) => (counts.get(i) ?? 0) / total * 100), total};
}

// The formula, straight from the client bundle.
//
//   RU(minQuality, easy, t3, relic):
//     w[r]   = base[r] * (1 + h)^r            for r >= minQuality
//     w[4]  *= 1 + 0.25 * t3                  (the legendary boost)
//     w[5]   = sum(w[0..4]) * 0.01 * (1 + 4h) (the relic, only if t3 >= 4)
function predict(t3, discovery, minQuality = 0) {
  const h = discovery / (1 + discovery);
  const w = WEIGHTS.map((base, r) =>
    r >= minQuality ? base * Math.pow(1 + h, r) : 0);
  if (t3 > 0) {
    // The boost is paid for out of the lower qualities, so the total
    // weight stays the same.
    let take = w[4] * 0.25 * t3;
    for (let r = 0; r < 4 && take > 0; r++) {
      const taken = Math.min(w[r], take);
      w[r] -= taken;
      take -= taken;
    }
    w[4] *= 1 + 0.25 * t3;
  }
  if (t3 >= 4) {
    const sum = w.slice(0, 5).reduce((a, b) => a + b, 0);
    w[5] = sum * 0.01 * (1 + 4 * h);
  }
  const total = w.reduce((a, b) => a + b, 0);
  return w.map(v => v / total * 100);
}

function line(label, rates) {
  console.log('  ' + label.padEnd(34) + rates
    .map((v, i) => v > 0.005 ? `${QUALITY[i]} ${v.toFixed(2)}%` : null)
    .filter(Boolean).join('  '));
}

console.log('=== the server settlement against the formula ===');
console.log('  (geffen, four tier 3 checks: t3 = 15, the honest bitmask)');
for (const [pieces, perPiece] of [[0, 0], [1, 0.09], [2, 0.09], [4, 0.09], [5, 0.09]]) {
  const total = pieces * perPiece;
  const {rates} = engineRates('geffen', 15, pieces, perPiece, 40);
  line(`+${Math.round(total * 100)}% (${pieces} piece(s))`, rates);
  line('  formula says', predict(15, total));
}

console.log();
console.log('=== the formula alone: every point of discovery ===');
console.log('  discovery | h = d/(1+d) | Legendary | Relic | Legendary per +1%');
let prev = null;
let prevPct = null;
for (const pct of [0, 3, 6, 9, 18, 27, 36, 45, 90, 180]) {
  const d = pct / 100;
  const r = predict(15, d);
  const delta = prev === null ? '' : ((r[4] - prev) / (pct - prevPct)).toFixed(4) + '%/pt';
  console.log(`  ${String(pct).padStart(3)}%       | ${(d / (1 + d)).toFixed(4)}      | ${r[4].toFixed(2)}%   | ${r[5].toFixed(2)}%  | ${delta}`);
  prev = r[4];
  prevPct = pct;
}

console.log();
console.log('=== the same, without any tier 3 check (t3 = 0, no relic) ===');
for (const pct of [0, 9, 18, 36, 45]) {
  const r = predict(0, pct / 100);
  console.log(`  ${String(pct).padStart(3)}%   Legendary ${r[4].toFixed(2)}%   Relic ${r[5].toFixed(2)}%`);
}

console.log();
console.log('=== the tier 3 check count against discovery ===');
console.log('  t3 (as the server reads it) | Legendary | Relic   <- four checks send 15');
for (const t3 of [0, 1, 2, 4, 7, 8, 15]) {
  const r = predict(t3, 0.36);
  console.log(`  ${String(t3).padStart(2)}                            | ${r[4].toFixed(2)}%   | ${r[5].toFixed(2)}%`);
}
process.exit(0);
