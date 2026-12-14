// The exact shape of the build's own tables, read out of the engine.
//
// The pyramid stage has to be written into the same shapes the build
// uses, so this prints the objects the build itself holds: a stage
// definition, a monster definition, a drop list and the catalog entry.
import './native-host.mjs';
import {readFileSync, writeFileSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';
const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const modulePath = resolve(root, 'var/pyramid-shapes-engine.mjs');
let source = readFileSync(resolve(root, 'native-engine.mjs'), 'utf8')
  .replaceAll('"./client/build/', '"' + pathToFileURL(resolve(root, 'client/build')).href + '/');
source += '\nexport const stageOf = zg;export const stageTable = pt;export const tierOf = xn;'
  + '\nexport const monsters = Xe;export const drops = qi;export const catalog = We;'
  + '\nexport const items = Ae;export const cardDrops = dg;\n';
writeFileSync(modulePath, source);
const engine = await import(pathToFileURL(modulePath));

console.log('=== stage: geffen ===');
console.log(JSON.stringify(engine.stageOf('geffen'), null, 1));
console.log('=== stage: goblin_throne ===');
console.log(JSON.stringify(engine.stageOf('goblin_throne'), null, 1));
console.log('=== stage: prt_castle ===');
console.log(JSON.stringify(engine.stageOf('prt_castle'), null, 1));
console.log('=== monsters: zombie ===');
console.log(JSON.stringify(engine.monsters.zombie, null, 1));
console.log('=== monsters: orc_skeleton ===');
console.log(JSON.stringify(engine.monsters.orc_skeleton, null, 1));
console.log('=== monsters: osiris ===');
console.log(JSON.stringify(engine.monsters.osiris, null, 1));
console.log('=== monsters: skeleton ===');
console.log(JSON.stringify(engine.monsters.skeleton, null, 1));
console.log('=== drops: zombie ===');
console.log(JSON.stringify(engine.drops.zombie));
console.log('=== drops: osiris ===');
console.log(JSON.stringify(engine.drops.osiris));
console.log('=== catalog: pyramid ===');
console.log(JSON.stringify(engine.catalog.pyramid, null, 1));
console.log('=== catalog: geffen ===');
console.log(JSON.stringify(engine.catalog.geffen, null, 1));
console.log('=== tier of geffen / goblin_throne ===', engine.tierOf('geffen'), engine.tierOf('goblin_throne'));
process.exit(0);
