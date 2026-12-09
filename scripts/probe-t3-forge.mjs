// Measures what the two t3 authority holes actually do to the drop rates.
//
// The client sends the tier 3 checks as a bitmask (bossUp=1, revenge=2,
// totem=4, caster=8) but the server feeds that number to the quality
// sampler as if it were the count of checks that are on.  This measures
// the distribution the server really settles with, for the honest bitmasks
// and for the values a forged client can send.
import './native-host.mjs';
import assert from 'node:assert/strict';
import {readFileSync, writeFileSync, mkdirSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
mkdirSync(resolve(root, 'var'), {recursive: true});
const source = readFileSync(resolve(root, 'native-engine.mjs'), 'utf8')
  .replaceAll('"./client/build/', '"' + pathToFileURL(resolve(root, 'client/build')).href + '/');
const mod = resolve(root, 'var/t3-engine.mjs');
writeFileSync(mod, source);
const engine = await import(pathToFileURL(mod));
const R = engine.preservedRules;

const CHAR_ID = 't3-qa-0';
const ITEM_ID = 1604;
function document(discovery = 0) {
  const character = {id: CHAR_ID, slot: 0, name: 'T3 QA', job: 'swordsman',
    level: 50, jobLevel: 50, jobExp: 0, talents: {}, equipped: {},
    look: {gender: 'm', hair: 0, hairColor: 0, cloth: 0}};
  const account = {inventory: [], cards: {}, kafra: 0, materials: {}, unlocks: []};
  if (discovery > 0) {
    account.inventory.push({uid: 't3-qa-item', itemId: ITEM_ID,
      cards: [null, null, null], quality: 0,
      affixes: [{stat: 'discovery', value: discovery}], ilvl: 1, tier: 1, refine: 0});
    character.equipped = {weapon: 't3-qa-item'};
  }
  return {
    'characters.v1': JSON.stringify([character]),
    'account.v1': JSON.stringify(account),
  };
}

function pickMob(stageId) {
  const stage = R.stages[stageId];
  const pool = [...new Set(stage.waves.flatMap(w => w.pool))];
  return pool.find(m => (R.drops[m] ?? []).length && !R.monsters[m]?.boss);
}

function roll(stageId, t3, discovery, times) {
  const mob = pickMob(stageId);
  assert.ok(mob, `${stageId} has a monster that drops gear`);
  const counts = new Map();
  const doc = document(discovery);
  const RUN = {stage: stageId, character_id: CHAR_ID,
    request: {easy: false, t3}, cap: {mob: 100000, card: 100, boss: {}}};
  const body = {op: 'loot', key: 't3-qa', kills: {[mob]: times}, secs: 10,
    dr: {[mob]: [times, 0]}};
  for (let i = 0; i < 60; i++) {
    const reply = engine.nativeTransaction(doc, body, RUN);
    for (const gear of reply.granted?.gear ?? []) {
      counts.set(gear.quality, (counts.get(gear.quality) ?? 0) + 1);
    }
  }
  return {counts, total: [...counts.values()].reduce((a, b) => a + b, 0)};
}

function report(label, stage, t3, discovery = 0) {
  const {counts, total} = roll(stage, t3, discovery, 20);
  const parts = R.qualities.map((q, i) => {
    const n = counts.get(i) ?? 0;
    return n ? `${q.name} ${(n / total * 100).toFixed(2)}%` : null;
  }).filter(Boolean);
  console.log(`${label}: ${total} gear -- ${parts.join(', ')}`);
}

// The checks the honest client actually sends: a bitmask of the checks that
// are on.  A forged client can send anything.
const CHECKS = ['bossUp', 'revenge', 'totem', 'caster'];
function bitmask(count) {
  return CHECKS.slice(0, count).reduce((m, _, i) => m | (1 << i), 0);
}

console.log('=== what the honest client sends (bitmask) vs what the server wants (count) ===');
for (let count = 0; count <= 4; count++) {
  const mask = bitmask(count);
  report(`geffen, ${count} check(s) on -> bitmask ${mask}`, 'geffen', mask);
}
console.log();
console.log('=== what the server wanted instead (the count) ===');
for (let count = 0; count <= 4; count++) {
  report(`geffen, server reading it as count ${count}`, 'geffen', count);
}
console.log();
console.log('=== a forged client sends a number of its own ===');
for (const t3 of [16, 100, 1000, 65535, 1e6, 1e9]) {
  report(`geffen, forged t3=${t3}`, 'geffen', t3);
}
console.log();
console.log('=== a tier 1 stage with a forged t3 ===');
for (const t3 of [15, 1000, 1e9]) {
  report(`prontera (tier 1), forged t3=${t3}`, 'prontera', t3);
}
console.log();
console.log('=== the forged value next to a discovery build ===');
for (const t3 of [15, 1000]) {
  report(`geffen, forged t3=${t3}, discovery=30`, 'geffen', t3, 30);
}
console.log();
console.log('=== the screenshot case: goblin_camp, four checks on, GS 879 (needs 558) ===');
// The client shows "Legendario x2" (1 + 0.25 * 4 checks) and the run request
// carries the bitmask 15, which the server reads as the number of checks.
report('goblin_camp, honest client (bitmask 15)', 'goblin_camp', 15);
report('goblin_camp, server reading it as count 4', 'goblin_camp', 4);
report('goblin_camp, honest client, discovery 30', 'goblin_camp', 15, 30);
report('goblin_camp, forged t3=1000', 'goblin_camp', 1000);
process.exit(0);
