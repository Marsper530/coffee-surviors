// Route A question: does handing the client a seed change the drop rates
// of ordinary gear?
//
// Today the server rolls the gear quality itself with BE(floor, easy, t3n,
// t3Loot) -> RU(...), which scales the quality weights by (1+d)^r using the
// character's discovery d.  The client, once it has a seed, rolls the same
// quality with jk(rand, weights, floor, d, easy, t3n, t3Loot), which scales
// the weights by (1+d/(1+d))^r.  If those two scalings are the same, route
// A changes nothing about the rates.
import './native-host.mjs';
import {readFileSync,writeFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
const src = readFileSync('native-engine.mjs','utf8').replaceAll('"./client/build/','"../client/build/');
writeFileSync('var/jsr-engine.mjs', src + `
export const __p={jk,GS,BE,rr,Mj,bP,cm,Ep};
`);
const m = await import(pathToFileURL(process.cwd()+'/var/jsr-engine.mjs'));
const p = m.__p;

console.log('Mj =', String(p.Mj).replace(/\s+/g,' ').slice(0,160));
console.log('BE =', String(p.BE).replace(/\s+/g,' ').slice(0,220));
console.log('GS =', JSON.stringify(p.GS));

function tally(fn, n = 60000) {
  const c = {};
  for (let i = 0; i < n; i++) { const q = fn(i); c[q] = (c[q] ?? 0) + 1; }
  const tot = Object.values(c).reduce((a, b) => a + b, 0);
  return Object.fromEntries(Object.entries(c).sort().map(([k, v]) => [k, +(100 * v / tot).toFixed(2)]));
}
const fmt = (o) => Object.entries(o).map(([k, v]) => `${k}=${v}%`).join(' ');

for (const d of [0, 0.09, 0.18, 0.36, 0.45]) {
  for (const [floor, fname] of [[1, 'mini boss'], [2, 'mvp boss']]) {
    p.Mj(d);                       // the discovery the server rolls with today
    const be = tally(() => p.BE(floor, false, 0, false));
    const jk = tally((i) => p.jk(p.rr(999, 'x', i, 3), p.GS, floor, d, false, 0, false));
    const delta = Object.keys(be).map(k => `${k}:${((jk[k] ?? 0) - (be[k] ?? 0)).toFixed(2)}pp`).join(' ');
    console.log(`d=${(d * 100).toFixed(0)}% ${fname}`.padEnd(22));
    console.log('   server today (BE/RU):', fmt(be));
    console.log('   client seeded (jk)  :', fmt(jk));
    console.log('   delta (jk - BE)     :', delta);
  }
}
process.exit(0);
