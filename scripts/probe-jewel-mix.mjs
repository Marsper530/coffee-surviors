// How many jewels a tier-3 run really drops, and of what quality.
//
// The scroll is not a table of odds here: the settlement code of the
// server is run, with the seed of the run, over the boss table of the
// official build, so the number of jewels and their qualities are the
// ones a player gets.
//
// The store of the build is initialised once and the whole sweep runs
// inside it: re-initialising it for every roll would dominate the
// runtime and would not change the rolls.
//
// This is the one measurement of the jewel supply that goes through the
// settlement code of the server itself, so it is the cross-check of
// `scripts/probe-supply-official.mjs`, which counts the scrolls of the
// bosses instead.  Both give 2.67 jewels per run at the normal
// difficulty.
//
// Usage:  node scripts/probe-jewel-mix.mjs
import './native-host.mjs';
import {readFileSync, writeFileSync, mkdirSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
mkdirSync(resolve(root, 'var'), {recursive: true});
const modulePath = resolve(root, 'var/jewel-mix-engine.mjs');

// The copy of the engine lets the simulation drive the discovery of the
// character directly, so the quality of the jewels can be measured at
// a known discovery.  The settlement code itself is untouched.
let source = readFileSync(resolve(root, 'native-engine.mjs'), 'utf8')
  .replaceAll('"./client/build/', '"' + pathToFileURL(resolve(root, 'client/build')).href + '/');
const marker = 'function nativeDiscoveryStat(character){\n  const stats=K5(character);';
if (!source.includes(marker)) throw new Error('the discovery stat was not found');
source = source.replace(marker,
  'function nativeDiscoveryStat(character){\n  if(simDiscoveryOverride!==null)return simDiscoveryOverride;\n  const stats=K5(character);');
source = source.replace('const NATIVE_JEWEL_EASY=0.33;', 'let simDiscoveryOverride=null;\nexport function simSetDiscovery(v){simDiscoveryOverride=v;}\nconst NATIVE_JEWEL_EASY=0.33;');
source += `
export function simStages(){return pt;}
export function simMonsters(){return Xe;}
export function simSweep(doc, character, cases){
  cg(1);Uu(doc);
  const out=[];
  for(const c of cases){
    simDiscoveryOverride=c.discovery;
    const perQuality=[0,0,0,0,0];
    const perStage=[];
    let total=0;
    for(const stage of c.stages){
      const def=pt[stage];
      if(!def){perStage.push({stage,jewels:0});continue;}
      let n=0;
      for(let i=0;i<c.iterations;i++){
        const kills={};
        for(const b of def.bosses)kills[b.id]=1;
        if(def.rare&&def.rare.id)kills[def.rare.id]=1;
        const run={stage,seed:c.firstSeed+i*7919,request:{easy:c.easy,speed:1},elapsed:1200};
        const jewels=nativeJewelDrops(run,kills,character,c.easy,1200);
        for(const [code,count] of Object.entries(jewels)){
          perQuality[Number(code.split('.').pop())]+=count;
          n+=count;
        }
      }
      total+=n;
      perStage.push({stage,jewels:n/c.iterations});
    }
    out.push({discovery:c.discovery,easy:c.easy,total,perQuality,perStage,iterations:c.iterations});
  }
  return out;
}
`;
writeFileSync(modulePath, source);
const engine = await import(pathToFileURL(modulePath));

const fixture = JSON.parse(readFileSync(resolve(root, 'scripts/fixtures/qa-account-coffeeqa1202.json'), 'utf8'));
const base = JSON.parse(fixture.doc['characters.v1'])[0];
const character = {...base, inventory: [], equipped: {}};

const STAGES = ['geffen', 'goblin_camp', 'goblin_throne'];
const ITER = 300;
const cases = [];
for (const easy of [false, true]) {
  for (const discovery of [0, 0.5, 1, 2, 3]) {
    cases.push({easy, discovery, stages: STAGES, iterations: ITER, firstSeed: 1000});
  }
}
const results = engine.simSweep(fixture.doc, character, cases);
for (const r of results) {
  const sum = r.perQuality.reduce((a, b) => a + b, 0) || 1;
  const avg = r.total / (STAGES.length * ITER);
  console.log(`=== ${r.easy ? 'easy  ' : 'normal'} difficulty, discovery +${(r.discovery * 100).toFixed(0)}%`
    + `   ${avg.toFixed(2)} jewels per run (average of the three tier-3 stages) ===`);
  for (const s of r.perStage) console.log(`    ${s.stage.padEnd(14)} ${s.jewels.toFixed(2)} jewels per run`);
  console.log(`    quality mix: ${r.perQuality.map((v, i) =>
    `${['Common', 'Uncommon', 'Rare', 'Epic', 'Legendary'][i]} ${(v / sum * 100).toFixed(1)}%`).join('  ')}`);
  console.log();
}
process.exit(0);
