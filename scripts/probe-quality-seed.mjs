// Does the quality roll of a settlement depend on the run at all?
//
// The build rolls the quality with the xorshift generator of the
// linker (`Ha`), and the generator starts from a fixed state every time
// the module is loaded.  The server settles one run per process, so if
// the settlement never re-seeds the generator, the first quality roll
// of every run of every account would give the same answer.
//
// Usage:  node scripts/probe-quality-seed.mjs
import './native-host.mjs';
import {readFileSync,writeFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';

const src = readFileSync('native-engine.mjs', 'utf8').replaceAll('"./client/build/', '"../client/build/');
writeFileSync('var/qseed-engine.mjs', src + `
export const __p={BE,sw,rr,Ue,Oj};
`);
const m = await import(pathToFileURL(process.cwd() + '/var/qseed-engine.mjs'));
const p = m.__p;

const mode = process.argv[2] || 'plain';
if (mode === 'seeded') p.sw(12345);

const rolls = [];
for (let i = 0; i < 6; i++) rolls.push(p.BE(4, false, 0, false));
console.log(JSON.stringify(rolls));
process.exit(0);
