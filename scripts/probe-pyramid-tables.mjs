// The tables of the build, as JSON.
//
// The difficulty of a stage is computed by the engine from these very
// tables, so the calibration of the pyramid needs them in a machine
// readable form: the stage table, the monster table and the drop table.
import './native-host.mjs';
import {readFileSync, writeFileSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';
const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const modulePath = resolve(root, 'var/pyramid-tables-engine.mjs');
let source = readFileSync(resolve(root, 'native-engine.mjs'), 'utf8')
  .replaceAll('"./client/build/', '"' + pathToFileURL(resolve(root, 'client/build')).href + '/');
source += '\nexport {pt as stages, We as catalog, Xe as monsters, qi as drops, Ae as items};';
writeFileSync(modulePath, source);
const e = await import(pathToFileURL(modulePath));
const out = {
  stages: e.stages,
  catalog: e.catalog,
  monsters: e.monsters,
  drops: e.drops,
  items: e.items,
};
writeFileSync(resolve(root, 'var/build-tables.json'), JSON.stringify(out, null, 1));
console.log('stages:', Object.keys(e.stages).length,
  'monsters:', Object.keys(e.monsters).length,
  'drops:', Object.keys(e.drops).length,
  'items:', Object.keys(e.items).length);
process.exit(0);
