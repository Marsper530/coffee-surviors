// The tier-3 loot rules of the 12-01 official client.
//
// The client settles a tier-3 run with every gear it drops as a Relic:
// the quality roll of the build returns the top quality outright when
// the "tier 3 loot" flag is set.  The server had two bugs:
//
//   * the flag was always false, so a tier-3 run dropped ordinary gear;
//   * the third argument of the roll is the *number* of tier-3
//     conditions (0 to 4), but the client sends a *bitmask* of them
//     (0 to 15), and the bitmask was handed over as if it were a count.
//
// Usage:  node scripts/test-tier3-loot.mjs
import './native-host.mjs';
import {readFileSync,writeFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';

// The quality table of the build.  The engine does not import it under a
// name of its own, so it is read from the build directly.
const build = await import(pathToFileURL(process.cwd() + '/client/build/soul_linker-JI7_ZzFw.js'));
const qualityTable = build.bs;

const src = readFileSync('native-engine.mjs', 'utf8').replaceAll('"./client/build/', '"../client/build/');
writeFileSync('var/tier3-engine.mjs', src + `
export const __p={BE,Oi,xn,Ha,sw,nativeTier3Conditions,nativeTier3Loot};
`);
const m = await import(pathToFileURL(process.cwd() + '/var/tier3-engine.mjs'));
const p = m.__p;

const results = [];
const check = (label, ok, detail = '') => {
  console.log((ok ? '  PASS  ' : '  FAIL  ') + label + (ok || !detail ? '' : '  -- ' + detail));
  results.push(Boolean(ok));
  return ok;
};

console.log('=== 1. Relic 是最高品質 ===');
check('品質表有 6 級', qualityTable.length === 6, String(qualityTable.length));
check('最後一級是 Relic', qualityTable[qualityTable.length - 1].name === 'Relic',
      qualityTable[qualityTable.length - 1].name);
check('Relic 的 cls 是 r5', qualityTable[qualityTable.length - 1].cls === 'r5',
      qualityTable[qualityTable.length - 1].cls);

const relic = qualityTable.length - 1;
const mvp = qualityTable.length - 2;    // legendary
const mini = qualityTable.length - 3;   // rare
const normal = 0;                       // common

console.log();
console.log('=== 2. tier-3 的旗標開啟時，品質直接是 Relic ===');
check('tier-3 旗標開啟時品質就是 Relic', p.BE(mvp, false, 0, true) === relic,
      String(p.BE(mvp, false, 0, true)));
check('tier-3 旗標開啟時，無條件下限也是 Relic', p.BE(normal, false, 0, true) === relic,
      String(p.BE(normal, false, 0, true)));
check('tier-3 旗標開啟時，四條件也是 Relic', p.BE(normal, false, 4, true) === relic,
      String(p.BE(normal, false, 4, true)));

console.log();
console.log('=== 3. 沒有 tier-3 旗標時不會是 Relic ===');
let sawRelic = false;
for (let i = 0; i < 200; i++) {
  if (p.BE(mvp, false, 0, false) === relic) sawRelic = true;
}
check('沒有旗標時擲 200 次都拿不到 Relic（權重為 0）', !sawRelic);

console.log();
console.log('=== 4. 條件數量上限 ===');
check('tier 門檻是 3', p.Oi === 3, String(p.Oi));
// The build caps the condition count at 4 (AU), so a count above it is
// treated like the maximum.  The roll is random, so the check is on the
// distribution: with more conditions the relic has to come up at least
// as often, never less.
const countRelics = (conditions, trials) => {
  let hits = 0;
  for (let i = 0; i < trials; i++) {
    if (p.BE(normal, false, conditions, false) === relic) hits++;
  }
  return hits;
};
const withFour = countRelics(4, 4000);
const withNone = countRelics(0, 4000);
check('四個條件的 Relic 出現率不低於零條件', withFour >= withNone,
      `${withFour}/4000 vs ${withNone}/4000`);
check('四個條件的 Relic 確實會出現', withFour > 0, String(withFour));

console.log();
console.log('=== 5. bitmask 換算成條件數量 ===');
check('0 → 0 個條件', p.nativeTier3Conditions(0) === 0);
check('1 → 1 個條件', p.nativeTier3Conditions(1) === 1);
check('2 → 1 個條件', p.nativeTier3Conditions(2) === 1);
check('3 → 2 個條件', p.nativeTier3Conditions(3) === 2);
check('4 → 1 個條件', p.nativeTier3Conditions(4) === 1);
check('9 → 2 個條件', p.nativeTier3Conditions(9) === 2);
check('15 → 4 個條件', p.nativeTier3Conditions(15) === 4);
check('非數字 → 0 個條件', p.nativeTier3Conditions(undefined) === 0);

console.log();
console.log('=== 6. tier-3 旗標只對 tier 3 以上的關卡成立 ===');
for (const stage of ['geffen', 'goblin_camp', 'goblin_throne']) {
  check(`${stage} 是 tier-3 關卡`, p.nativeTier3Loot(stage) === true);
}
for (const stage of ['prontera', 'sewer', 'sunken', 'payon', 'payon_cave', 'byalan', 'prt_castle']) {
  check(`${stage} 不是 tier-3 關卡`, p.nativeTier3Loot(stage) === false);
}
check('endless 不是 tier-3 關卡', p.nativeTier3Loot('endless') === false);
check('不存在的關卡不是 tier-3 關卡', p.nativeTier3Loot('nope') === false);

console.log();
console.log('=== 7. 關卡 tier 來自 build，不是請求 ===');
// The server must not be able to be told that a tier-1 stage is a
// tier-3 one: the tier is read from the build itself.
check('geffen 在 build 裡是 tier 3', p.xn('geffen') === 3, String(p.xn('geffen')));
check('prontera 在 build 裡是 tier 1', p.xn('prontera') === 1, String(p.xn('prontera')));

console.log();
console.log('=== 8. seed 函式存在（per-run seed 的前提） ===');
check('seed 函式存在', typeof p.sw === 'function', typeof p.sw);
check('亂數函式存在', typeof p.Ha === 'function', typeof p.Ha);

console.log();
const failed = results.filter((ok) => !ok).length;
console.log(`${results.length - failed}/${results.length} 通過`);
process.exit(failed ? 1 : 0);
