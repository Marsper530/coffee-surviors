// Are the pieces of gear the pyramid drops real pieces of the build?
//
// The drop table of the build (`Ff`) and the item table of the build
// (`Lo`, exported as `Ae`) are two different tables, and a piece of gear
// that is in one but not in the other is a piece of gear the client
// cannot build: the award creates an item that has no definition.
//
// This asks the engine, not the rule file: the rule file is the
// server's copy of the tables, the engine is the client's.
import './native-host.mjs';
import {readFileSync, writeFileSync, mkdirSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';
const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
mkdirSync(resolve(root, 'var'), {recursive: true});
const modulePath = resolve(root, 'var/pyramid-items-engine.mjs');
let source = readFileSync(resolve(root, 'native-engine.mjs'), 'utf8')
  .replaceAll('"./client/build/', '"' + pathToFileURL(resolve(root, 'client/build')).href + '/');
writeFileSync(modulePath, source);
const engine = await import(pathToFileURL(modulePath));
const rules = JSON.parse(readFileSync(resolve(root, 'client/rules.json'), 'utf8'));

const R = engine.preservedRules;
console.log('=== the tables of the build ===');
console.log('  items:', Object.keys(R.items).length, ' monsters:', Object.keys(R.monsters).length,
  ' stages:', Object.keys(R.stages).length, ' drops:', Object.keys(R.drops).length);
console.log('');

console.log('=== the pieces of gear the pyramid would drop ===');
const CANDIDATES = [2212, 2608, 1216, 1214, 1505, 2609, 2306, 13011,
  1708, 2285, 2254, 1460, 1613, 2235, 2274, 2336, 2255];
for (const id of CANDIDATES) {
  const item = R.items[id];
  const ruleItem = rules.items[String(id)];
  console.log(`  ${String(id).padEnd(6)} build=${item ? `${item.slot}/${item.name ?? '-'}` : 'MISSING'}`
    + `  rules=${ruleItem ? `${ruleItem.slot}` : 'MISSING'}`
    + `  wtype=${item?.wtype ?? '-'}`);
}
console.log('');

console.log('=== the drop table of the build ===');
for (const id of ['zombie', 'skeleton', 'skel_soldier', 'skel_archer', 'baby_desert_wolf',
  'orc_skeleton', 'osiris', 'ghostring', 'deviling']) {
  const d = R.drops[id];
  console.log(`  ${id.padEnd(18)} ${d ? d.map(x => `${x.id}@${x.rate}`).join(' ') : '(none)'}`);
}
console.log('');

console.log('=== the card drop table of the build ===');
const cardDrops = R.cardDrops ?? {};
console.log('  entries:', Object.keys(cardDrops).length);
for (const id of ['zombie', 'orc_skeleton', 'osiris', 'ghostring', 'deviling',
  'mummy', 'ancient_mummy', 'isis', 'matyr', 'mimic', 'skeleton']) {
  console.log(`  ${id.padEnd(18)} card ${cardDrops[id] ?? '(none)'}`);
}
console.log('');

console.log('=== the drop rate function of the build ===');
// The engine hands over the source of the function, not the function
// itself (`ry.toString()`).  The function reads the tables and the
// constants of the bundle, which are not in scope outside of it, so it
// cannot be called from here: what it shows is the rule it applies.
const dropRateSrc = engine.preservationFunctions.dropRate;
console.log('  source:', String(dropRateSrc));
console.log('');

console.log('=== the stage table of the build ===');
for (const id of Object.keys(R.stages)) {
  const s = R.stages[id];
  console.log(`  ${id.padEnd(16)} map=${s.map ?? '-'} bgm=${s.bgm ?? '-'} story=${s.story ?? '-'}`
    + ` arena=${s.arena ? 'yes' : 'no'} storyOnly=${s.storyOnly ? 'yes' : 'no'}`
    + ` tier3=${engine.tierOf?.(id) ?? '?'}`);
}
process.exit(0);
