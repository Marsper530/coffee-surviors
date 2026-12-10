// Measures what the in-game "尋寶率" (discovery) affix really does to the
// drop rates.
//
// The affix is a percentage: a piece carrying "+36%" puts 0.36 into the
// character's discovery stat.  The quality roll reads it as
// d / (1 + d), and every quality step weighs (1 + d/(1+d))^step against
// the one before it.  This measures the real server settlement, because
// the client-side numbers are not what the player gets.
import './native-host.mjs';
import assert from 'node:assert/strict';
import {readFileSync, writeFileSync, mkdirSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
mkdirSync(resolve(root, 'var'), {recursive: true});
const source = readFileSync(resolve(root, 'native-engine.mjs'), 'utf8')
  .replaceAll('"./client/build/', '"' + pathToFileURL(resolve(root, 'client/build')).href + '/');
const mod = resolve(root, 'var/disc-engine.mjs');
writeFileSync(mod, source);
const engine = await import(pathToFileURL(mod));
const R = engine.preservedRules;

const CHAR_ID = 'disc-qa-0';
const ITEM_ID = 1604;
function document(discovery = 0) {
  const character = {id: CHAR_ID, slot: 0, name: 'Disc QA', job: 'swordsman',
    level: 50, jobLevel: 50, jobExp: 0, talents: {}, equipped: {},
    look: {gender: 'm', hair: 0, hairColor: 0, cloth: 0}};
  const account = {inventory: [], cards: {}, kafra: 0, materials: {}, unlocks: []};
  if (discovery > 0) {
    // The affix value is the percentage the item shows: "+36%" is 0.36.
    account.inventory.push({uid: 'disc-qa-item', itemId: ITEM_ID,
      cards: [null, null, null], quality: 0,
      affixes: [{stat: 'discovery', value: discovery}], ilvl: 1, tier: 1, refine: 0});
    character.equipped = {weapon: 'disc-qa-item'};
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
  const body = {op: 'loot', key: 'disc-qa', kills: {[mob]: times}, secs: 10,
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
  const rate = (i) => (counts.get(i) ?? 0) / total * 100;
  console.log(`    legendary ${rate(4).toFixed(2)}%  relic ${rate(5).toFixed(2)}%`);
}

console.log('=== the tier 3 checks all on (the honest bitmask 15) ===');
for (const pct of [0, 5, 10, 20, 36, 50, 100]) {
  report(`geffen, t3=15, discovery +${pct}%`, 'geffen', 15, pct / 100);
}
console.log();
console.log('=== no tier 3 check at all ===');
for (const pct of [0, 36, 100]) {
  report(`geffen, t3=0, discovery +${pct}%`, 'geffen', 0, pct / 100);
}
process.exit(0);
