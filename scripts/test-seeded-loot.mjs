// The seeded loot rolls of the 12-01 official client.
//
// The client can settle its own drops: the server hands it a seed when
// the run starts, and every roll of that run is then a pure function of
// the seed, the monster and the index of the kill.  The same seed with
// the same monster always gives the same drop, so a run can be replayed.
//
//   * rr(seed, monster, index, channel) is the roll itself,
//   * bP(roll, pool) picks the item out of the drop pool by its rate,
//   * jk(roll, qualities, ...) is the quality roll.
//
// Usage:  node scripts/test-seeded-loot.mjs
import './native-host.mjs';
import {readFileSync,writeFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';

const src = readFileSync('native-engine.mjs', 'utf8').replaceAll('"./client/build/', '"../client/build/');
writeFileSync('var/seeded-engine.mjs', src + `
export const __p={rr,sw,Ha,bP,jk,ry,Du,qi,xn,Oi};
`);
const m = await import(pathToFileURL(process.cwd() + '/var/seeded-engine.mjs'));
const p = m.__p;

const results = [];
const check = (label, ok, detail = '') => {
  console.log((ok ? '  PASS  ' : '  FAIL  ') + label + (ok || !detail ? '' : '  -- ' + detail));
  results.push(Boolean(ok));
  return ok;
};

console.log('=== 1. rr 是純函數：同參數同結果 ===');
const a1 = p.rr(12345, 'poring', 1, 2);
const a2 = p.rr(12345, 'poring', 1, 2);
check('同 seed 同參數得到同值', a1 === a2, `${a1} vs ${a2}`);

console.log();
console.log('=== 2. rr 的每一個參數都影響結果 ===');
check('不同 seed 不同結果', p.rr(12345, 'poring', 1, 2) !== p.rr(12346, 'poring', 1, 2));
check('不同怪 不同結果', p.rr(12345, 'poring', 1, 2) !== p.rr(12345, 'lunatic', 1, 2));
check('不同 kill index 不同結果', p.rr(12345, 'poring', 1, 2) !== p.rr(12345, 'poring', 2, 2));
check('不同 channel 不同結果', p.rr(12345, 'poring', 1, 2) !== p.rr(12345, 'poring', 1, 3));

console.log();
console.log('=== 3. rr 的輸出在 0 到 1 之間 ===');
let inRange = true;
let min = 1;
let max = 0;
for (let i = 0; i < 2000; i++) {
  const v = p.rr(i * 7919, 'poring', i, i % 7);
  if (!(v >= 0 && v < 1)) inRange = false;
  if (v < min) min = v;
  if (v > max) max = v;
}
check('2000 次都在 0..1', inRange);
check('分佈不貼著邊界', min < 0.05 && max > 0.95, `min=${min} max=${max}`);

console.log();
console.log('=== 4. 同一 seed 的整條捲軸都可重現 ===');
// A run is a list of rolls.  Replaying the same run has to give the
// same list, otherwise the seed buys nothing.
const rollRun = (seed) => {
  const out = [];
  for (const mob of ['poring', 'lunatic', 'poporing']) {
    for (let idx = 1; idx <= 5; idx++) {
      out.push(p.rr(seed, mob, idx, 2));
      out.push(p.rr(seed, mob, idx, 3));
    }
  }
  return out;
};
const run1 = rollRun(987654321);
const run2 = rollRun(987654321);
const run3 = rollRun(987654322);
check('同一 seed 的捲軸完全一樣', JSON.stringify(run1) === JSON.stringify(run2));
check('不同 seed 的捲軸不一樣', JSON.stringify(run1) !== JSON.stringify(run3));

console.log();
console.log('=== 5. bP 依 rate 選 pool 裡的物品 ===');
const pool = [[1001, 60], [1002, 30], [1003, 10]];
const picked = new Map();
for (let i = 0; i < 3000; i++) {
  const id = p.bP(p.rr(i, 'poring', 1, 2), pool);
  picked.set(id, (picked.get(id) ?? 0) + 1);
}
const total = [...picked.values()].reduce((x, y) => x + y, 0);
check('bP 每次都選到 pool 裡的物品', [...picked.keys()].every((k) => pool.some((e) => e[0] === k)),
      [...picked.keys()].join(','));
check('bP 的分佈大致照 rate', picked.get(1001) > picked.get(1002) && picked.get(1002) > picked.get(1003),
      JSON.stringify([...picked]));
check('bP 每次都選到東西', total === 3000, String(total));

console.log();
console.log('=== 6. bP 的捲軸可重現 ===');
const pick1 = p.bP(p.rr(42, 'poring', 1, 2), pool);
const pick2 = p.bP(p.rr(42, 'poring', 1, 2), pool);
check('同一捲軸選到同一件', pick1 === pick2, `${pick1} vs ${pick2}`);

console.log();
console.log('=== 7. jk 是品質捲軸，tier-3 旗標時直接是 Relic ===');
const qualityTable = (await import(pathToFileURL(process.cwd() + '/client/build/soul_linker-JI7_ZzFw.js'))).bs;
const relic = qualityTable.length - 1;
check('jk 在 t3Loot 時回傳 Relic', p.jk(0.5, qualityTable, 0, 0, false, 0, true) === relic,
      String(p.jk(0.5, qualityTable, 0, 0, false, 0, true)));
const jk1 = p.jk(0.5, qualityTable, 0, 0, false, 0, false);
const jk2 = p.jk(0.5, qualityTable, 0, 0, false, 0, false);
check('jk 的同參數同結果', jk1 === jk2, `${jk1} vs ${jk2}`);

console.log();
console.log('=== 8. sw 重設亂數狀態機 ===');
p.sw(1);
const after1 = [p.Ha(), p.Ha(), p.Ha()];
p.sw(1);
const after2 = [p.Ha(), p.Ha(), p.Ha()];
check('sw 後亂數序列一樣', JSON.stringify(after1) === JSON.stringify(after2),
      JSON.stringify(after1) + ' vs ' + JSON.stringify(after2));

console.log();
const failed = results.filter((ok) => !ok).length;
console.log(`${results.length - failed}/${results.length} 通過`);
process.exit(failed ? 1 : 0);
