// The smallest set of legal gear that reaches the Gearscore a tier-3
// stage asks for.
//
// `test-loot.py` settles runs of Geffen, which asks for 280 Gearscore.
// The suite's character has no gear, so the server refuses the run
// before the settlement is checked.  The gear has to be real (a starter
// piece is worth no Gearscore at all), and a tier-3 run drops Relics,
// so the set is built from the Relics of the stage's own drop pool.
//
// This prints the pieces and their Gearscore, so the fixture of the
// suite can carry a number the rules justify instead of a guess.
import './native-host.mjs';
import {readFileSync, writeFileSync, mkdirSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
mkdirSync(resolve(root, 'var'), {recursive: true});
const modulePath = resolve(root, 'var/loot-gs-set-engine.mjs');
let source = readFileSync(resolve(root, 'native-engine.mjs'), 'utf8')
  .replaceAll('"./client/build/', '"' + pathToFileURL(resolve(root, 'client/build')).href + '/');
source += '\nexport const affixesOf = Sh;\n';
writeFileSync(modulePath, source);
const engine = await import(pathToFileURL(modulePath));
const rules = JSON.parse(readFileSync(resolve(root, 'client/rules.json'), 'utf8'));
const fixture = JSON.parse(readFileSync(resolve(root, 'scripts/fixtures/qa-account-coffeeqa1202.json'), 'utf8'));
const base = JSON.parse(fixture.doc['characters.v1'])[0];
const JOB = 'swordsman';
const STAGE = process.argv[2] || 'geffen';
const NEED = Number(process.argv[3] || 280);

function docWith(inventory, equipped) {
  const character = {...base, id: 'lg', level: 99, jobLevel: 99, jobExp: 0, equipped, stats: {...(base.stats || {})}};
  return {...fixture.doc,
    'characters.v1': JSON.stringify([character]),
    'account.v1': JSON.stringify({...JSON.parse(fixture.doc['account.v1']),
      inventory, cards: {}, kafra: 0, materials: {}, unlocks: []})};
}
function score(doc) { return engine.nativeTransaction(doc, {op: 'gearScore', char: 'lg'}).gs; }

function mobsOf(stageId) {
  const stage = rules.stages[stageId];
  const mobs = new Set();
  for (const wave of (stage.waves || [])) for (const mob of wave.pool) mobs.add(mob);
  for (const boss of (stage.bosses || [])) mobs.add(boss.id);
  if (stage.rare && stage.rare.id) mobs.add(stage.rare.id);
  return mobs;
}

// The Relics of the stage: a tier-3 run drops every piece at the top
// quality, so the set is built from the drop pool at quality 4.
const TIERS = {geffen: 3, goblin_camp: 3, goblin_throne: 3, pyramid: 3};
const TIER = TIERS[STAGE] || 3;
const ILVL = Number((rules.stages[STAGE].levels || '').match(/\d+/g)?.pop() || 30);

const candidates = [];
for (const mob of mobsOf(STAGE)) {
  for (const d of (rules.drops[mob] || [])) {
    const id = Number(d.id);
    const item = rules.items[String(id)];
    if (!item || item.starter) continue;
    if (item.jobs && item.jobs.length && !item.jobs.includes(JOB)) continue;
    if (candidates.some(c => c.id === id)) continue;
    candidates.push({id, slot: item.slot, cardSlots: item.cardSlots || 0});
  }
}

// The Gearscore of every candidate on its own, one per slot at a time.
const measured = [];
for (const c of candidates) {
  const uid = 'u' + c.id;
  const inv = [{uid, itemId: c.id, cards: Array(c.cardSlots).fill(null), quality: 4,
    affixes: engine.affixesOf(4, TIER, c.id, JOB), ilvl: ILVL, tier: TIER, refine: 0}];
  measured.push({...c, gs: score(docWith(inv, {[c.slot]: uid}))});
}
measured.sort((a, b) => b.gs - a.gs);

// Greedy: the best piece of every slot, then the next best that is not
// the same slot, until the total reaches the requirement.
const chosen = [];
const usedSlots = new Set();
for (const m of measured) {
  if (usedSlots.has(m.slot)) continue;
  usedSlots.add(m.slot);
  chosen.push(m);
}
let total = 0;
const inventory = [], equipped = {};
for (const m of chosen) {
  const uid = 'gs-' + m.id;
  inventory.push({uid, itemId: m.id, cards: Array(m.cardSlots).fill(null), quality: 4,
    affixes: engine.affixesOf(4, TIER, m.id, JOB), ilvl: ILVL, tier: TIER, refine: 0});
  equipped[m.slot] = uid;
  total = score(docWith(inventory, equipped));
  console.log(`  + ${m.slot.padEnd(10)} ${String(m.id).padStart(5)}  total ${total} GS`);
  if (total >= NEED) break;
}
console.log('');
console.log(`stage ${STAGE} asks for ${NEED} GS; the set reaches ${total} GS with ${inventory.length} pieces`);
console.log(JSON.stringify(inventory.map(i => ({uid: i.uid, itemId: i.itemId, cards: i.cards, quality: i.quality, affixes: i.affixes, ilvl: i.ilvl, tier: i.tier, refine: i.refine})), null, 1));
process.exit(0);
