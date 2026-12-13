// Which stages are tier 3, by the build's own tier rule.
//
// The supply of a Relic was measured on three stages.  The tier of a
// stage is the build's own, so the list of the tier-3 stages is read
// out of the build rather than taken from a note.
import './native-host.mjs';
import {readFileSync, writeFileSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';
const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const modulePath = resolve(root, 'var/tier3-stages-engine.mjs');
let source = readFileSync(resolve(root, 'native-engine.mjs'), 'utf8')
  .replaceAll('"./client/build/', '"' + pathToFileURL(resolve(root, 'client/build')).href + '/');
source += '\nexport const tierOf = xn;\nexport const stageOf = zg;\nexport const stageTable = pt;\nexport const tier3Tier = Oi;\nexport const socketsOf = ub;\n';
writeFileSync(modulePath, source);
const engine = await import(pathToFileURL(modulePath));
const rules = JSON.parse(readFileSync(resolve(root, 'client/rules.json'), 'utf8'));

console.log('=== the build\'s tier of every stage ===');
const tiers = {};
for (const id of Object.keys(rules.stages)) {
  const st = engine.stageOf(id);
  if (!st) { console.log(`  ${id.padEnd(16)} not in the build's stage table`); continue; }
  const t = engine.tierOf(st.id);
  (tiers[t] ??= []).push(id);
  const def = rules.stages[id];
  console.log(`  ${id.padEnd(16)} tier ${t}`
    + `  storyOnly=${def.storyOnly ? 'yes' : 'no'}`
    + `  story=${def.story ? 'yes' : 'no'}`
    + `  arena=${def.arena ? 'yes' : 'no'}`
    + `  bosses=${(def.bosses ?? []).map(b => b.id).join(',') || '-'}`);
}
console.log('');
console.log('=== the tier-3 stages ===');
console.log(' ', (tiers[engine.tier3Tier] ?? []).join(', '));
console.log('');
console.log('=== which of them are playable (not story-only, not arena) ===');
for (const id of (tiers[engine.tier3Tier] ?? [])) {
  const def = rules.stages[id];
  const playable = !def.storyOnly && !def.story && !def.arena;
  console.log(`  ${id.padEnd(16)} ${playable ? 'PLAYABLE' : 'excluded'}`);
}
process.exit(0);
