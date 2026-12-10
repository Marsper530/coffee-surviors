// Measures the real effect of the in-game "尋寶率" (discovery) affix.
//
// The affix shows a percentage: "+36%" puts 0.36 into the character's
// discovery stat.  The quality sampler reads it as d / (1 + d) and gives
// every quality step the weight (1 + d/(1+d))^step.
//
// This runs the real sampler from the client bundle -- not a replica -- so
// the numbers are the ones the player gets, and it prints the model's
// prediction next to the measurement so a wrong model is visible.
import './native-host.mjs';
import assert from 'node:assert/strict';
import {pathToFileURL} from 'node:url';
import {resolve, dirname} from 'node:path';
import {fileURLToPath} from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const link = await import(pathToFileURL(resolve(root, 'client/build/soul_linker-JI7_ZzFw.js')).href);

const NAMES = Object.keys(link);
console.log('exports found:', NAMES.filter(n => n === 'eU' || n === 'dl').join(', '));

const setDiscovery = link.eU;
const rollQuality = link.dl;
assert.equal(typeof setDiscovery, 'function', 'the discovery setter is exported');
assert.equal(typeof rollQuality, 'function', 'the quality sampler is exported');

// The model of the sampler, written out from the bundle's source, so the
// measurement can be checked against it.
const BASE = [55, 25, 13, 6.6, 1.5, 0];
const SW = [1, 1, 1, 0.7, 0.33, 0.33];
const WW = 0.25, AU = 4, EU = [0.01, 0.02, 0.03], PU = 4, UL = 4, NU = 5;

function modelWeights(stat, count) {
  const h = Math.max(0, stat) / (1 + Math.max(0, stat));
  const w = BASE.map((base, r) => base * Math.pow(1 + h, r));
  // the sampler sets the relic weight to zero, then spends the count
  w[NU] = 0;
  if (count > 0) {
    let move = w[UL] * WW * count;
    for (let i = 0; i < UL && move > 0; i++) {
      const take = Math.min(w[i], move);
      w[i] -= take; move -= take;
    }
    w[UL] *= 1 + WW * count;
  }
  if (count >= AU) {
    let total = w.reduce((a, b) => a + b, 0);
    const n = total * EU[0] * (1 + PU * h);
    let move = n;
    for (let i = 0; i < UL && move > 0; i++) {
      const take = Math.min(w[i], move);
      w[i] -= take; move -= take;
    }
    w[NU] = n;
  }
  return w;
}

function modelRates(stat, count) {
  const w = modelWeights(stat, count);
  const total = w.reduce((a, b) => a + b, 0);
  return w.map(x => x / total * 100);
}

function measure(stat, count, times) {
  setDiscovery(stat);
  const counts = new Array(6).fill(0);
  for (let i = 0; i < times; i++) counts[rollQuality(0, false, count, false)]++;
  return counts.map(n => n / times * 100);
}

const QUALITY = ['Common', 'Uncommon', 'Rare', 'Epic', 'Legendary', 'Relic'];
function row(label, stat, count, times) {
  const m = measure(stat, count, times);
  const p = modelRates(stat, count);
  const parts = m.map((v, i) => v > 0 ? `${QUALITY[i]} ${v.toFixed(2)}%` : null).filter(Boolean);
  console.log(`${label}  (${times} rolls)`);
  console.log(`   measured: ${parts.join(', ')}`);
  console.log(`   model:    ${QUALITY.filter((_, i) => p[i] > 0).map((q, j) => `${q} ${p[QUALITY.indexOf(q)].toFixed(2)}%`).join(', ')}`);
  console.log(`   legendary measured ${m[4].toFixed(2)}% vs model ${p[4].toFixed(2)}% | relic measured ${m[5].toFixed(2)}% vs model ${p[5].toFixed(2)}%`);
  return {m, p};
}

console.log();
console.log('=== the four tier 3 checks all on (the honest bitmask 15) ===');
for (const pct of [0, 5, 10, 20, 36, 50, 100]) {
  row(`discovery +${pct}%`, pct / 100, 15, 200000);
}
console.log();
console.log('=== no tier 3 check ===');
for (const pct of [0, 36, 100]) {
  row(`discovery +${pct}%`, pct / 100, 0, 200000);
}
console.log();
console.log('=== what the count does, at +36% discovery ===');
for (const count of [0, 1, 3, 4, 7, 15, 100]) {
  row(`discovery +36%, count ${count}`, 0.36, count, 200000);
}
process.exit(0);
