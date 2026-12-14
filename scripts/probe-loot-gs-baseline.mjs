// How much Gearscore can a character legally reach, and how fast?
//
// `test-loot.py` settles runs of Geffen, a tier-3 stage that asks for
// 280 Gearscore.  The suite's character starts with no gear, so the
// server refuses the run before the settlement is ever checked.
//
// This measures the ceiling of the gear each stage can actually drop,
// so the fixture of the suite can be built from a number the rules
// justify rather than from a guess.
import './native-host.mjs';
import {readFileSync, writeFileSync, mkdirSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
mkdirSync(resolve(root, 'var'), {recursive: true});
const modulePath = resolve(root, 'var/loot-gs-engine.mjs');
let source = readFileSync(resolve(root, 'native-engine.mjs'), 'utf8')
  .replaceAll('"./client/build/', '"' + pathToFileURL(resolve(root, 'client/build')).href + '/');
source += '\nexport const affixesOf = Sh;\n';
writeFileSync(modulePath, source);
const engine = await import(pathToFileURL(modulePath));
const rules = JSON.parse(readFileSync(resolve(root, 'client/rules.json'), 'utf8'));
const fixture = JSON.parse(readFileSync(resolve(root, 'scripts/fixtures/qa-account-coffeeqa1202.json'), 'utf8'));
const base = JSON.parse(fixture.doc['characters.v1'])[0];
const JOB = 'swordsman';

function docWith(inventory, equipped) {
  const character = {...base, id: 'lg', level: 99, jobLevel: 99, jobExp: 0, equipped, stats: {...(base.stats || {})}};
  return {...fixture.doc,
    'characters.v1': JSON.stringify([character]),
    'account.v1': JSON.stringify({...JSON.parse(fixture.doc['account.v1']),
      inventory, cards: {}, kafra: 0, materials: {}, unlocks: []})};
}
function score(doc) { return engine.nativeTransaction(doc, {op: 'gearScore', char: 'lg'}).gs; }

// The items a stage can drop: the drops of the monsters it puts in a
// run.  The drop table is global in the rules file (`drops`), keyed by
// the monster; the stage carries the waves and the bosses.
function poolOf(stageId) {
  const stage = rules.stages[stageId];
  const mobs = new Set();
  for (const wave of (stage.waves || [])) for (const mob of wave.pool) mobs.add(mob);
  for (const boss of (stage.bosses || [])) mobs.add(boss.id);
  const ids = new Set();
  for (const mob of mobs) for (const d of (rules.drops[mob] || [])) ids.add(Number(d.id));
  return [...ids];
}

// The best set of one item per slot, at a given quality/tier.
function bestSet(ids, {quality, tier, ilvl, refine}) {
  const bySlot = {};
  for (const id of ids) {
    const item = rules.items[String(id)];
    if (!item || item.starter) continue;
    if (item.jobs && item.jobs.length && !item.jobs.includes(JOB)) continue;
    const uid = 'u' + id;
    const inventory = [{uid, itemId: id, cards: [], quality,
      affixes: engine.affixesOf(quality, tier, id, JOB), ilvl, tier, refine}];
    const gs = score(docWith(inventory, {[item.slot]: uid}));
    if (!bySlot[item.slot] || gs > bySlot[item.slot].gs) bySlot[item.slot] = {id, gs};
  }
  const inventory = [], equipped = {};
  for (const [slot, best] of Object.entries(bySlot)) {
    const uid = 's' + slot;
    inventory.push({uid, itemId: best.id, cards: [], quality,
      affixes: engine.affixesOf(quality, tier, best.id, JOB), ilvl, tier, refine});
    equipped[slot] = uid;
  }
  return {gs: score(docWith(inventory, equipped)), slots: Object.keys(bySlot).length};
}

console.log('=== the ceiling of the gear a stage can drop ===');
for (const stage of ['prontera', 'payon', 'payon_cave', 'geffen']) {
  const ids = poolOf(stage);
  if (!ids.length) { console.log(`  ${stage.padEnd(12)} (no drop table in rules.json)`); continue; }
  for (const [label, opts] of [
    ['quality 0, tier 1', {quality: 0, tier: 1, ilvl: 10, refine: 0}],
    ['quality 4, tier 1', {quality: 4, tier: 1, ilvl: 10, refine: 0}],
    ['quality 4, tier 2', {quality: 4, tier: 2, ilvl: 30, refine: 0}],
    ['quality 4, tier 3', {quality: 4, tier: 3, ilvl: 50, refine: 0}],
  ]) {
    const r = bestSet(ids, opts);
    console.log(`  ${stage.padEnd(12)} ${label.padEnd(18)} ${String(r.gs).padStart(5)} GS over ${r.slots} slots`);
  }
}
process.exit(0);
