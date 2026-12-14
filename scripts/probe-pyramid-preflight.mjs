// The last facts the implementation needs before it writes anything:
// which of the wave monsters exist in the build, and how the start
// point of the pyramid map compares to the start points of the stages
// that do work.
import './native-host.mjs';
import {readFileSync, writeFileSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';
const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const modulePath = resolve(root, 'var/pyramid-preflight-engine.mjs');
let source = readFileSync(resolve(root, 'native-engine.mjs'), 'utf8')
  .replaceAll('"./client/build/', '"' + pathToFileURL(resolve(root, 'client/build')).href + '/');
source += '\nexport {pt as stageTable, We as catalog, Xe as monsters, qi as drops, Ae as items, dg as cardDrops};';
writeFileSync(modulePath, source);
const e = await import(pathToFileURL(modulePath));

console.log('=== do the wave monsters exist in the build? ===');
for (const id of ['mummy','ancient_mummy','isis','matyr','mimic','zombie','skeleton',
  'familiar','drainliar','whisper','poporing','skel_archer','skel_soldier','orc_skeleton'])
  console.log(' ', id.padEnd(16), e.monsters[id] ? 'EXISTS ' + JSON.stringify(e.monsters[id]) : 'MISSING');

console.log('');
console.log('=== start points and map sizes of the working stages ===');
for (const id of Object.keys(e.stageTable)) {
  const st = e.stageTable[id];
  if (!st.map) continue;
  let size = '?';
  try {
    const mp = JSON.parse(readFileSync(resolve(root, 'client/assets/maps/' + st.map + '/map.json'), 'utf8'));
    size = mp.width + 'x' + mp.height + ' start=' + JSON.stringify(mp.start);
  } catch (err) { size = 'no map.json'; }
  console.log(' ', id.padEnd(16), 'stage.start=' + JSON.stringify(st.start ?? null), ' map:', size);
}
process.exit(0);
