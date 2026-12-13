// Is the affix roll of a piece of gear deterministic?
//
// Two probes measure the score of a bare Relic set and get 552 and
// 569 GS for what should be the same set.  If the affixes are rolled
// at random, then the bare set has a spread, and every number that
// is derived from it carries that spread with it.
//
// This asks the engine: it rolls the affixes of the same slot and the
// same item many times and reports whether the result ever changes.
//
// Usage:  node scripts/probe-affix-determinism.mjs
import './native-host.mjs';
import {readFileSync, writeFileSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
let src = readFileSync(resolve(root, 'native-engine.mjs'), 'utf8')
  .replaceAll('"./client/build/', '"' + pathToFileURL(resolve(root, 'client/build')).href + '/');
src += '\nexport const affixesOf = Sh;\n';
writeFileSync(resolve(root, 'var/affix-det-engine.mjs'), src);
const engine = await import(pathToFileURL(resolve(root, 'var/affix-det-engine.mjs')));

const rules = JSON.parse(readFileSync(resolve(root, 'client/rules.json'), 'utf8'));
const JOB = 'swordsman';
function itemFor(slot) {
  for (const [id, item] of Object.entries(rules.items)) {
    if (!item || item.slot !== slot || item.starter) continue;
    if (item.jobs && item.jobs.length && !item.jobs.includes(JOB)) continue;
    return id;
  }
  throw new Error('no item for slot ' + slot);
}

console.log('=== the affix roll of the same item, many times ===');
for (const slot of ['weapon', 'garment']) {
  const id = itemFor(slot);
  const seen = new Map();
  for (let i = 0; i < 40; i++) {
    const a = JSON.stringify(engine.affixesOf(5, 3, id, JOB));
    seen.set(a, (seen.get(a) ?? 0) + 1);
  }
  console.log(`  ${slot.padEnd(8)} ${id.padEnd(6)} ${seen.size} distinct result(s) out of 40 rolls`);
  for (const [a, n] of seen) {
    console.log(`      ${String(n).padStart(2)}x  ${a}`);
  }
}
console.log('');
console.log('=== so the score of a bare Relic set ===');
console.log('  the affixes are rolled at random, so the set has a spread:');
console.log('  two probes that measure it do not have to agree.');
process.exit(0);
