// The gear cap of the official build, and the cap the server sends.
//
// The client stops dropping gear when it has reached `Fl(i)`, where `i`
// is the difficulty index of the run.  The server sends its own cap in
// the run frame, and the client uses the smaller of the two.  This probe
// reads `Fl` straight out of the build so the server can be checked
// against it instead of against a guess.
//
// Usage:  node scripts/probe-gear-cap.mjs
import './native-host.mjs';
import {readFileSync, writeFileSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const modulePath = resolve(root, 'var/gear-cap-engine.mjs');
let source = readFileSync(resolve(root, 'native-engine.mjs'), 'utf8')
  .replaceAll('"./client/build/', '"' + pathToFileURL(resolve(root, 'client/build')).href + '/');
source += '\nexport const gearCapOf = Fl;\nexport const easyCap = md;\nexport const diffIndex = Dr;\n';
writeFileSync(modulePath, source);
const engine = await import(pathToFileURL(modulePath));

console.log('the gear cap of the build, Fl(difficulty index):');
for (let i = 0; i <= 4; i++) {
  console.log(`  Fl(${i}) = ${engine.gearCapOf(i)}`);
}
console.log(`  the easy cap md = ${engine.easyCap}`);
console.log(`  the difficulty index Dr = ${engine.diffIndex}`);
