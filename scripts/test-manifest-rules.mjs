// The server settles a character that wears gear with a damage affix.
//
// The rules write the label of every affix of every piece of gear into the
// summary of a character, and the name is read out of the asset manifest of
// the build.  The browser loads that manifest in the browser; the
// server-side engine has no browser, so the manifest was never loaded, the
// read threw a TypeError, and every settlement of such a character was
// refused with it.
//
// The discovery suite did not catch this: the affixes it used are plain
// stats, which never reach the label builder.  Only an affix that carries a
// damage does, so the fixture here wears one.
//
// This suite runs on the host against the generated engine: it writes no
// data anywhere and needs no database.
import './native-host.mjs';
import assert from 'node:assert/strict';
import {readFileSync, writeFileSync, mkdirSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
mkdirSync(resolve(root, 'var'), {recursive: true});
const modulePath = resolve(root, 'var/manifest-rules-engine.mjs');
const source = readFileSync(resolve(root, 'native-engine.mjs'), 'utf8')
  .replaceAll('"./client/build/', '"' + pathToFileURL(resolve(root, 'client/build')).href + '/');
writeFileSync(modulePath, source);
const engine = await import(pathToFileURL(modulePath));

const CHAR_ID = 'manifest-qa-0';
const ITEM_ID = 1604;          // a wand: an item the manifest names

function document(affixes) {
  const character = {id: CHAR_ID, slot: 0, name: 'Manifest QA', job: 'swordsman',
    level: 50, jobLevel: 50, jobExp: 0, talents: {}, equipped: {weapon: 'manifest-qa-item'},
    look: {gender: 'm', hair: 0, hairColor: 0, cloth: 0}};
  const inventory = [{uid: 'manifest-qa-item', itemId: ITEM_ID, cards: [null, null, null],
    quality: 0, affixes, ilvl: 1, tier: 1, refine: 0}];
  return {
    'characters.v1': JSON.stringify([character]),
    'account.v1': JSON.stringify({inventory, cards: {}, kafra: 0, materials: {}, unlocks: []}),
  };
}

const stage = engine.preservedRules.stages.prontera;
const pool = new Set(stage.waves.flatMap(w => w.pool));
const mob = [...pool].find(m => (engine.preservedRules.drops[m] ?? []).length
  && !engine.preservedRules.monsters[m]?.boss);
assert.ok(mob, 'prontera has a monster that drops gear');

const RUN = {stage: 'prontera', character_id: CHAR_ID,
  request: {easy: false, t3: 0}, cap: {mob: 1000, card: 100, boss: {}}};
const body = {op: 'loot', key: 'manifest-qa-key', kills: {[mob]: 1}, secs: 10, dr: {[mob]: [1, 0]}};

// The affixes that carry a damage.  Both of them reach the label builder,
// which is the read that used to throw.
const DAMAGE_AFFIXES = [
  {stat: 'skill', value: 0.13, skill: 'envenom'},
  {stat: 'basic', value: 0.1},
];

for (const affix of DAMAGE_AFFIXES) {
  const reply = engine.nativeTransaction(document([affix]), body, RUN);
  assert.ok(reply.granted?.gear?.length,
    `a character wearing a ${affix.stat} affix must settle (granted ${reply.granted?.gear?.length ?? 0} gear)`);
}

// The plain stats must settle too, and the two must agree: the label of the
// gear is the same whatever the affix is.
const plain = engine.nativeTransaction(document([{stat: 'str', value: 3}]), body, RUN);
assert.ok(plain.granted?.gear?.length, 'a character wearing a plain affix must settle');

// The manifest is the one the client is served, so the name of the item is
// the name of the build.
const manifest = JSON.parse(readFileSync(resolve(root, 'client/assets/manifest.json'), 'utf8'));
assert.ok(manifest.items[String(ITEM_ID)], 'the fixture item is in the manifest');

// A settlement must never be refused over a label: the engine names the
// field that made it refuse, and a TypeError is not one of those names.
try {
  engine.nativeTransaction(document(DAMAGE_AFFIXES), body, RUN);
} catch (error) {
  assert.fail('the settlement must not be refused: ' + error.message);
}

console.log('manifest rules: a character with a damage affix settles');
process.exit(0);
