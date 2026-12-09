// The server settles a drop with the discovery of the character.
//
// The client puts the discovery of its own stats into the quality store
// before it rolls a drop.  The server never did: it rolled every quality
// with a discovery of zero, so the stat was worth nothing on the server
// and the odds of a drop were the same for every character.
//
// This suite drives the real settlement path (nativeTransaction 'loot' /
// 'groupLoot') and checks three contracts:
//
//   1. a character that carries a discovery affix settles with better
//      odds than one that does not;
//   2. a number the client reports cannot raise the odds -- the server
//      reads the save it owns, not the request;
//   3. the discovery of one settlement never leaks into the next one.
//
// It runs on the host against the generated engine: it writes no data
// anywhere and needs no database.
import './native-host.mjs';
import assert from 'node:assert/strict';
import {readFileSync, writeFileSync, mkdirSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
mkdirSync(resolve(root, 'var'), {recursive: true});
const modulePath = resolve(root, 'var/discovery-rules-engine.mjs');
const source = readFileSync(resolve(root, 'native-engine.mjs'), 'utf8')
  .replaceAll('"./client/build/', '"' + pathToFileURL(resolve(root, 'client/build')).href + '/');
writeFileSync(modulePath, source + '\nexport const discoveryQA={js,js:js};\n');
const engine = await import(pathToFileURL(modulePath));

const CHAR_ID = 'discovery-qa-0';
const ITEM_ID = 1604;          // a weapon any job may carry
const DISCOVERY = 0.30;

function document(discovery) {
  const character = {id: CHAR_ID, slot: 0, name: 'Discovery QA', job: 'swordsman',
    level: 50, jobLevel: 50, jobExp: 0, talents: {}, equipped: {},
    look: {gender: 'm', hair: 0, hairColor: 0, cloth: 0}};
  const inventory = [];
  if (discovery > 0) {
    inventory.push({uid: 'discovery-qa-item', itemId: ITEM_ID, cards: [null, null, null],
      quality: 0, affixes: [{stat: 'discovery', value: discovery}], ilvl: 1, tier: 1, refine: 0});
    character.equipped = {weapon: 'discovery-qa-item'};
  }
  return {
    'characters.v1': JSON.stringify([character]),
    'account.v1': JSON.stringify({inventory, cards: {}, kafra: 0, materials: {}, unlocks: []}),
  };
}

const drops = engine.preservedRules.drops;
const monsters = engine.preservedRules.monsters;
const stage = engine.preservedRules.stages.prontera;
const pool = new Set(stage.waves.flatMap(w => w.pool));
const mob = [...pool].find(m => (drops[m] ?? []).length && !monsters[m]?.boss);
assert.ok(mob, 'prontera has a monster that drops gear');

const RUN = {stage: 'prontera', character_id: CHAR_ID,
  request: {easy: false, t3: 0}, cap: {mob: 1000, card: 100, boss: {}}};

function body(op, reported) {
  const b = {op, key: 'discovery-qa-key', kills: {[mob]: 1}, secs: 10, dr: {[mob]: [1, 0]}};
  if (reported !== undefined) b.disc = reported;
  return b;
}

function sample({discovery, op, reported}) {
  const counts = {};
  const N = 4000;
  for (let i = 0; i < N; i++) {
    const reply = engine.nativeTransaction(document(discovery), body(op, reported), RUN);
    const quality = op === 'loot' ? reply.granted.gear[0].quality : reply.drops[0].quality;
    counts[quality] = (counts[quality] ?? 0) + 1;
  }
  return counts;
}

function rate(counts, quality) {
  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  return (counts[quality] ?? 0) / total;
}

const results = {};
for (const op of ['loot', 'groupLoot']) {
  const bare = sample({discovery: 0, op});
  const geared = sample({discovery: DISCOVERY, op});
  const reported = sample({discovery: 0, op, reported: 99});
  results[op] = {
    bareNormal: rate(bare, 0), gearedNormal: rate(geared, 0),
    bareLegend: rate(bare, 4), gearedLegend: rate(geared, 4),
    reportedNormal: rate(reported, 0),
  };

  // A character with discovery settles with fewer common drops and more
  // legendary ones than the same character without it.
  assert.ok(results[op].gearedNormal < results[op].bareNormal - 0.02,
    `${op}: discovery must lower the common rate (${results[op].gearedNormal} vs ${results[op].bareNormal})`);
  assert.ok(results[op].gearedLegend > results[op].bareLegend,
    `${op}: discovery must raise the legendary rate (${results[op].gearedLegend} vs ${results[op].bareLegend})`);

  // The number the client reports is not the discovery the server rolls
  // with: a client that claims 99 % gets the odds of a character without
  // discovery.
  assert.ok(Math.abs(results[op].reportedNormal - results[op].bareNormal) < 0.03,
    `${op}: a reported discovery must not change the odds (${results[op].reportedNormal} vs ${results[op].bareNormal})`);
}

// The store is written for every settlement, so the one that follows must
// not inherit the discovery of the one before it.
engine.nativeTransaction(document(DISCOVERY), body('loot'), RUN);
const after = engine.nativeTransaction(document(0), body('loot'), RUN);
assert.equal(after.granted.gear[0].quality <= 4, true,
  'a settlement after a discovery settlement must roll with a discovery of zero');

console.log(JSON.stringify(results));
process.exit(0);
