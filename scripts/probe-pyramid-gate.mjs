// How much Gearscore can a character actually reach?
//
// The build's pyramid asks for 1200 GS.  The stage cannot be opened if
// that number is out of reach, so the ceiling is measured with the
// engine's own rule (`hl`/`ul`), on the strongest gear the rule file
// allows: the best piece of every slot, at the best quality, tier 3,
// ilvl 50, refined to +10, with a full row of jewels.
import './native-host.mjs';
import {readFileSync, writeFileSync, mkdirSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
mkdirSync(resolve(root, 'var'), {recursive: true});
const modulePath = resolve(root, 'var/pyramid-gate-engine.mjs');
let source = readFileSync(resolve(root, 'native-engine.mjs'), 'utf8')
  .replaceAll('"./client/build/', '"' + pathToFileURL(resolve(root, 'client/build')).href + '/');
source += '\nexport const affixesOf = Sh;\nexport const gearOf = ul;\n';
writeFileSync(modulePath, source);
const engine = await import(pathToFileURL(modulePath));
const rules = JSON.parse(readFileSync(resolve(root, 'client/rules.json'), 'utf8'));
const fixture = JSON.parse(readFileSync(resolve(root, 'scripts/fixtures/qa-account-coffeeqa1202.json'), 'utf8'));

const SLOTS = ['weapon', 'shield', 'armor', 'garment', 'head_mid', 'head_low', 'head_top', 'shoes', 'acc'];
const JOB = 'swordsman';
const STATS = ['str', 'agi', 'vit', 'int', 'dex', 'luk'];

const base = JSON.parse(fixture.doc['characters.v1'])[0];

function docWith(inventory, equipped) {
  const character = {...base, id: 'pg', level: 99, jobLevel: 99, jobExp: 0,
    equipped, stats: {...(base.stats || {})}};
  return {...fixture.doc,
    'characters.v1': JSON.stringify([character]),
    'account.v1': JSON.stringify({...JSON.parse(fixture.doc['account.v1']),
      inventory, cards: {}, kafra: 0, materials: {}, unlocks: []})};
}

function score(doc, char) {
  return engine.nativeTransaction(doc, {op: 'gearScore', char}).gs;
}

// The best piece of every slot, measured one slot at a time.
const best = {};
for (const slot of SLOTS) {
  let top = null;
  for (const [id, item] of Object.entries(rules.items)) {
    if (!item || item.slot !== slot || item.starter) continue;
    if (item.jobs && item.jobs.length && !item.jobs.includes(JOB)) continue;
    const uid = `pg-${slot}`;
    const inv = [{uid, itemId: Number(id), cards: [], quality: 0, affixes: [], ilvl: 1, tier: 1, refine: 0}];
    const gs = score(docWith(inv, {[slot]: uid}), 'pg');
    if (!top || gs > top.gs) top = {id: Number(id), gs};
  }
  if (!top) throw new Error('no item for slot ' + slot);
  best[slot] = top;
}
console.log('=== the best piece of every slot (bare) ===');
for (const slot of SLOTS) console.log(`  ${slot.padEnd(10)} ${best[slot].id}`);
console.log('  bare total:', Object.values(best).reduce((a, b) => a + b.gs, 0), 'GS');

function buildSet({quality, tier, ilvl, refine, jewels}) {
  const inventory = [];
  const equipped = {};
  for (const slot of SLOTS) {
    const uid = `pg-${slot}`;
    const itemId = best[slot].id;
    const item = rules.items[String(itemId)];
    const affixes = engine.affixesOf(quality, tier, itemId, JOB);
    const entry = {uid, itemId, cards: [], quality, affixes, ilvl, tier, refine};
    if (jewels && item.slot === 'acc') entry.jewels = jewels.map(j => j);
    else if (jewels) entry.jewels = [jewels[0]];
    inventory.push(entry);
    equipped[slot] = uid;
  }
  return docWith(inventory, equipped);
}

const JEWEL = STATS.map(s => `g.${s}.4`);
const rows = [
  ['bare, quality 0, tier 1', {quality: 0, tier: 1, ilvl: 1, refine: 0, jewels: null}],
  ['Legendary, tier 3, ilvl 50', {quality: 4, tier: 3, ilvl: 50, refine: 0, jewels: null}],
  ['Legendary + one row of jewels', {quality: 4, tier: 3, ilvl: 50, refine: 0, jewels: JEWEL}],
  ['Legendary + two rows of jewels', {quality: 4, tier: 3, ilvl: 50, refine: 0, jewels: JEWEL.concat(JEWEL)}],
  ['Legendary + two rows + refine 10', {quality: 4, tier: 3, ilvl: 50, refine: 10, jewels: JEWEL.concat(JEWEL)}],
];
console.log('');
console.log('=== the ceiling ===');
for (const [label, opts] of rows) {
  const gs = score(buildSet(opts), 'pg');
  console.log(`  ${label.padEnd(36)} ${gs} GS`);
}
process.exit(0);
