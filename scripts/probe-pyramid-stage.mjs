// What the official build knows about the pyramid stage.
//
// The assets are here, the rule file names the stage, but the server
// has no stage to run: the stage table of `client/rules.json` does not
// hold it.  This asks the build itself, because the build is what the
// client plays.
import './native-host.mjs';
import {readFileSync, writeFileSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';
const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const modulePath = resolve(root, 'var/pyramid-stage-engine.mjs');
let source = readFileSync(resolve(root, 'native-engine.mjs'), 'utf8')
  .replaceAll('"./client/build/', '"' + pathToFileURL(resolve(root, 'client/build')).href + '/');
source += '\nexport const stageOf = zg;\nexport const stageTable = pt;\nexport const tierOf = xn;\nexport const tier3Tier = Oi;\nexport const gateOf = Eu;\nexport const storyTable = We;\n';
writeFileSync(modulePath, source);
const engine = await import(pathToFileURL(modulePath));
const rules = JSON.parse(readFileSync(resolve(root, 'client/rules.json'), 'utf8'));

console.log('=== 1. does the build have a pyramid stage? ===');
const st = engine.stageOf('pyramid');
console.log('  stageOf("pyramid") =', st ? JSON.stringify(st) : 'null');
console.log('');
console.log('=== 2. every stage of the build ===');
const table = engine.stageTable;
const keys = Object.keys(table);
console.log('  the build has', keys.length, 'stages:', keys.join(', '));
console.log('');
console.log('=== 3. the story table of the build ===');
const story = engine.storyTable;
console.log('  the build has', Object.keys(story).length, 'story entries:');
for (const [k, v] of Object.entries(story)) {
  console.log('   ', k.padEnd(16), JSON.stringify(v));
}
console.log('');
console.log('=== 4. the tier-3 stages of the build ===');
for (const k of keys) {
  const t = engine.tierOf(k);
  if (t >= engine.tier3Tier) {
    console.log('   ', k.padEnd(16), 'tier', t, ' gsMin', table[k].gsMin ?? '-');
  }
}
console.log('');
console.log('=== 5. what the rule file says about the pyramid ===');
const p = rules.story.find(s => s.id === 'pyramid');
console.log(' ', JSON.stringify(p, null, 1));
console.log('');
console.log('=== 6. the monsters it names, in the rule file ===');
for (const m of [...(p.monsters ?? []), ...(p.minis ?? []).map(x => x.id), p.mvp?.id]) {
  const mon = rules.monsters[m];
  console.log(`   ${String(m).padEnd(16)}`, mon ? `boss=${!!mon.boss} group=${mon.group ?? '-'} lootRolls=${mon.lootRolls ?? 1}` : 'NOT IN rules.monsters');
  const drops = rules.drops[m] ?? [];
  console.log(`       drops: ${drops.length ? drops.map(d => (rules.items[String(d.id)]?.slot ?? '??') + '#' + d.id).join(' ') : '(none)'}`);
}
console.log('');
console.log('=== 7. the map of the stage ===');
console.log('  the map of the pyramid, from the imported assets:');
process.exit(0);
