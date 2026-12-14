// The Gearscore fixture of a tier-3 stage, rolled by the engine itself.
//
// `scripts/qa_gs.py` hands a character the gear it needs to enter a
// tier-3 stage.  That gear has to be real: the same items the stage
// drops, with the same affixes, so the Gearscore the server computes is
// the one a player who really made those drops would have.
//
// This rolls that set with the engine's own affix rule and writes it to
// `scripts/fixtures/qa-gs-geffen.json`.  Re-running it rewrites the same
// bytes: the affix roll is a pure function of the item, the quality, the
// tier and the job.
//
// Usage:  node scripts/gen-gs-fixture.mjs [stage] [job]
// The engine rolls the affixes of an item with `Math.random`, so the
// roll is not a function of the item alone: two runs of this script
// produced two different sets.  The roll is seeded here, before the
// engine is loaded, so the fixture is the same bytes every time.
globalThis.Math.random=mulberry32(0x5EED1201);
function mulberry32(seed){
  let a=seed>>>0;
  return function(){
    a=(a+0x6D2B79F5)>>>0;
    let t=Math.imul(a^(a>>>15),1|a);
    t=(t+Math.imul(t^(t>>>7),61|t))^t;
    return ((t^(t>>>14))>>>0)/4294967296;
  };
}

// The engine pulls in the client bundle, which touches the DOM: the
// headless shim has to be in place before it is loaded.
import './native-host.mjs';
import {readFileSync, writeFileSync, mkdirSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const ROOT=resolve(dirname(fileURLToPath(import.meta.url)),'..');
const STAGE=process.argv[2]||'geffen';
const JOB=process.argv[3]||'swordsman';
const TIER=3, QUALITY=4, ILVL=34;

// The engine is loaded as a module of its own, with the client bundles
// resolved to their absolute path: the build of this repository sits
// under `client/build`, and the engine asks for it relatively.
mkdirSync(resolve(ROOT,'var'),{recursive:true});
const modulePath=resolve(ROOT,'var/gs-fixture-engine.mjs');
const bundleUrl=pathToFileURL(resolve(ROOT,'client/build')).href+'/';
let source=readFileSync(resolve(ROOT,'native-engine.mjs'),'utf8')
  .replaceAll('"./client/build/','"'+bundleUrl);
source+='\nexport const affixesOf = Sh;\nexport const cardSlotsOf = ig;\n';
writeFileSync(modulePath,source);
const engine=await import(pathToFileURL(modulePath));

const rules=JSON.parse(readFileSync(resolve(ROOT,'client/rules.json'),'utf8'));
const stage=rules.stages[STAGE];
if(!stage)throw new Error('there is no stage '+STAGE);

// The pool of the stage: the waves it holds and the bosses it fights.
const mobs=new Set();
for(const wave of stage.waves||[])for(const mob of wave.pool)mobs.add(mob);
for(const boss of stage.bosses||[])mobs.add(boss.id);

// A candidate is a thing the stage drops that the character can wear.
const candidates=new Map();
for(const mob of mobs)for(const drop of rules.drops[mob]||[]){
  const id=Number(drop.id);
  const item=rules.items[String(id)];
  if(!item||item.starter)continue;
  if(item.jobs&&item.jobs.length&&!item.jobs.includes(JOB))continue;
  candidates.set(id,item);
}

const character={id:'gs-fixture',name:'GS Fixture',job:JOB,slot:0,level:1,exp:0,
  jobLevel:50,jobExp:0,talents:{},equipped:{},look:{gender:'m',hair:0,hairColor:0,cloth:0}};
function document(inventory,equipped){
  return {'characters.v1':JSON.stringify([{...character,equipped}]),
    'account.v1':JSON.stringify({inventory,cards:{},kafra:0,materials:{},unlocks:[]})};
}
function piece(id){
  const item=rules.items[String(id)];
  return {uid:'qa-gs-'+id,itemId:id,cards:Array(engine.cardSlotsOf(id,QUALITY)).fill(null),
    quality:QUALITY,affixes:engine.affixesOf(QUALITY,TIER,id,JOB),ilvl:ILVL,tier:TIER,refine:0};
}
function score(inventory,equipped){
  return engine.nativeTransaction(document(inventory,equipped),{op:'gearScore',char:'gs-fixture'}).gs;
}

// The pieces are measured on their own, then worn from the best one
// down: the highest Gearscore a character can reach with this pool.
const measured=[];
for(const id of candidates.keys()){
  const item=candidates.get(id);
  const one=piece(id);
  measured.push({id,slot:item.slot,gs:score([one],{[item.slot]:one.uid})});
}
measured.sort((a,b)=>b.gs-a.gs);

const inventory=[],equipped={};
for(const entry of measured){
  if(equipped[entry.slot])continue;
  const one=piece(entry.id);
  inventory.push(one);
  equipped[entry.slot]=one.uid;
}
const gs=score(inventory,equipped);
const gate=engine.nativeTransaction(document(inventory,equipped),{op:'runGate',char:'gs-fixture',stage:STAGE,mask:0});
if(!(gs>=gate.need)){
  throw new Error('the pool of '+STAGE+' tops out at '+gs+' GS, under the '+gate.need+' it asks for');
}
const out={stage:STAGE,tier:TIER,quality:QUALITY,ilvl:ILVL,job:JOB,
  note:'The Relics of the stage own drop pool, rolled by the engine own affix rule.',
  inventory,equipped};
writeFileSync(resolve(ROOT,'scripts/fixtures/qa-gs-'+STAGE+'.json'),JSON.stringify(out,null,2)+'\n');
console.log('%s: %d pieces, %d GS, the stage asks for %d',STAGE,inventory.length,gs,gate.need);
// The engine keeps a timer alive, so the script would hang here; the
// fixture is written, and there is nothing left to wait for.
process.exit(0);
