// The shape of the build's own playable stage table (`pt`), plus the
// catalog (`We`) entry of the same stage.
//
// The pyramid has to be written into exactly these shapes, so both are
// read out of the engine rather than guessed.
import './native-host.mjs';
import {readFileSync, writeFileSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';
const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const modulePath = resolve(root, 'var/pyramid-pt-engine.mjs');
let source = readFileSync(resolve(root, 'native-engine.mjs'), 'utf8')
  .replaceAll('"./client/build/', '"' + pathToFileURL(resolve(root, 'client/build')).href + '/');
source += '\nexport {pt as stageTable, We as catalog, Xe as monsters, qi as drops, Ae as items, dg as cardDrops};';
writeFileSync(modulePath, source);
const e = await import(pathToFileURL(modulePath));
for (const id of ['geffen', 'goblin_throne', 'louyang', 'payon_cave']) {
  console.log('=== pt.' + id + ' ===');
  console.log(JSON.stringify(e.stageTable[id], null, 1));
}
console.log('=== catalog pyramid ===');
console.log(JSON.stringify(e.catalog.find(s => s.id === 'pyramid'), null, 1));
console.log('=== catalog geffen ===');
console.log(JSON.stringify(e.catalog.find(s => s.id === 'geffen'), null, 1));
console.log('=== monsters ===');
for (const k of ['zombie', 'skeleton', 'orc_skeleton', 'osiris', 'ghostring', 'deviling'])
  console.log(k, JSON.stringify(e.monsters[k]));
console.log('=== drops ===');
for (const k of ['zombie', 'skeleton', 'orc_skeleton', 'osiris', 'ghostring', 'deviling'])
  console.log(k, JSON.stringify(e.drops[k]));
console.log('=== cardDrops ===');
for (const k of ['zombie', 'skeleton', 'orc_skeleton', 'osiris'])
  console.log(k, JSON.stringify(e.cardDrops[k]));
process.exit(0);
