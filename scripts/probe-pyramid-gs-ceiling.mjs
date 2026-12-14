// How much Gearscore can the pyramid's own drop pool carry?
//
// The pyramid asks for 1200 GS, and it is the end of the tier-3 line.
// A stage whose own drops cannot reach its own gate is a gap worth
// measuring rather than assuming: the tier-2 pools top out around 139
// GS, so the same question has to be asked of the pyramid.
//
// The gear is rolled with the engine's own affix rule and its own jewel
// rule, so the numbers are the ones the client would show.
//
// Usage:  node scripts/probe-pyramid-gs-ceiling.mjs [stage] [job]
import './native-host.mjs';
import {readFileSync, writeFileSync, mkdirSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const ROOT=resolve(dirname(fileURLToPath(import.meta.url)),'..');
const STAGE=process.argv[2]||'pyramid';
const JOB=process.argv[3]||'swordsman';

// The engine rolls with `Math.random`, so the roll is seeded here and the
// script ends at a fixed point: both are needed for the same bytes every
// time.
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

mkdirSync(resolve(ROOT,'var'),{recursive:true});
const modulePath=resolve(ROOT,'var/gs-ceiling-engine.mjs');
const bundleUrl=pathToFileURL(resolve(ROOT,'client/build')).href+'/';
let source=readFileSync(resolve(ROOT,'native-engine.mjs'),'utf8')
  .replaceAll('"./client/build/','"'+bundleUrl);
source+='\nexport const affixesOf = Sh;\nexport const cardSlotsOf = ig;\n';
writeFileSync(modulePath,source);
const engine=await import(pathToFileURL(modulePath));

const rules=JSON.parse(readFileSync(resolve(ROOT,'client/rules.json'),'utf8'));
// The stages to measure.  The first one is the stage whose gate is
// asked about; the rest widen the pool that is measured, because the
// gate of a stage is meant to be reached with the gear of the whole
// line, not with the gear of one stage.
const stages=STAGE.split(',').map(s=>s.trim()).filter(Boolean);
const first=rules.stages[stages[0]];
if(!first)throw new Error('there is no stage '+stages[0]);
const catalog=rules.story.find(s=>s&&s.id===stages[0])||{};
const gate=first.gsMin||catalog.gsMin||0;

const mobs=new Set();
for(const name of stages){
  if(name==='all'){
    // Every stage of the game: the gear a fully geared player wears.
    for(const one of Object.values(rules.stages)){
      for(const wave of one.waves||[])for(const mob of wave.pool)mobs.add(mob);
      for(const boss of one.bosses||[])mobs.add(boss.id);
    }
    continue;
  }
  const one=rules.stages[name];
  if(!one)throw new Error('there is no stage '+name);
  for(const wave of one.waves||[])for(const mob of wave.pool)mobs.add(mob);
  for(const boss of one.bosses||[])mobs.add(boss.id);
}
const dropIds=new Map();
for(const mob of mobs)for(const drop of rules.drops[mob]||[]){
  const id=Number(drop.id);
  const item=rules.items[String(id)];
  if(!item||item.starter)continue;
  if(item.jobs&&item.jobs.length&&!item.jobs.includes(JOB))continue;
  dropIds.set(id,item);
}

const character={id:'gs-ceiling',name:'GS Ceiling',job:JOB,slot:0,level:99,exp:0,
  jobLevel:99,jobExp:0,talents:{},equipped:{},look:{gender:'m',hair:0,hairColor:0,cloth:0}};
function document(inventory,equipped){
  return {'characters.v1':JSON.stringify([{...character,equipped}]),
    'account.v1':JSON.stringify({inventory,cards:{},kafra:0,materials:{},unlocks:[]})};
}
function score(inventory,equipped){
  return engine.nativeTransaction(document(inventory,equipped),{op:'gearScore',char:'gs-ceiling'}).gs;
}

// The jewels of the build: `g` is the plain stat, `o` the percent and `b`
// the flat group.  Every slot can hold a row of them.
const JEWELS={g:['str','agi','vit','int','dex','luk'],o:['crit','cd','area','critDmg'],b:['hp','regen','dr']};
function jewelRows(slot,count,quality){
  const group=slot==='weapon'?'g':slot==='acc'?'o':'b';
  const what=JEWELS[group][0];
  return Array.from({length:count},()=>`${group}.${what}.${quality}`);
}

const variants=[];
for(const quality of [4,5]){
  for(const refine of [0,7,10]){
    for(const rows of [0,1,2]){
      variants.push({quality,refine,rows});
    }
  }
}

// The best set of the pool is the one that wears every slot the pool can
// fill; each piece is measured on its own and the best one per slot is
// kept.
function bestSet(variant){
  const inventory=[],equipped={};
  const slots=new Map();
  for(const [id,item] of dropIds){
    const uid='c-'+id+'-'+variant.quality+'-'+variant.refine+'-'+variant.rows;
    const piece={uid,itemId:id,cards:Array(engine.cardSlotsOf(id,variant.quality)).fill(null),
      quality:variant.quality,affixes:engine.affixesOf(variant.quality,3,id,JOB),
      ilvl:34,tier:3,refine:variant.refine};
    // The jewels sit on the piece itself, in the slot of the gear.
    if(variant.rows)piece.jewels=jewelRows(item.slot,variant.rows,4);
    const gs=score([piece],{[item.slot]:uid});
    const current=slots.get(item.slot);
    if(!current||gs>current.gs)slots.set(item.slot,{gs,piece});
  }
  for(const {piece} of slots.values()){
    inventory.push(piece);
    equipped[rules.items[String(piece.itemId)].slot]=piece.uid;
  }
  return {inventory,equipped,gs:score(inventory,equipped)};
}

console.log('%s: the gate asks for %d GS, the pool holds %d items',STAGE,gate,dropIds.size);
console.log('');
const results=[];
for(const variant of variants){
  const best=bestSet(variant);
  results.push({...variant,gs:best.gs,pieces:best.inventory.length});
}
results.sort((a,b)=>b.gs-a.gs);
for(const r of results){
  console.log(`  quality ${r.quality}, refine +${r.refine}, ${r.rows} jewel row(s): ${String(r.gs).padStart(4)} GS  (${r.pieces} pieces)`);
}
const top=results[0];
console.log('');
console.log('the ceiling of the pool is %d GS; the gate asks for %d',top.gs,gate);
console.log(top.gs>=gate?'the pool can reach the gate':'THE POOL CANNOT REACH THE GATE');
process.exit(0);
