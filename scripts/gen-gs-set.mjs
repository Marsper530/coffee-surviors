// The gear set that carries a character over the gate of a stage.
//
// The Gearscore of a character is what the tier-3 gate reads, so a
// stage whose gate cannot be reached is a stage nobody can enter.  The
// number that decides it is the engine's own rule, so this measures the
// engine's own answer rather than an estimate.
//
// The score of a piece is read with the engine, and the pieces are
// chosen greedily per slot: the best variant of each piece (quality,
// refine, jewels, cards) is measured on its own, and the best one per
// slot is worn.
//
// The roll is seeded and the script ends at a fixed point, so the same
// bytes come out every time.
//
// Usage:  node scripts/gen-gs-set.mjs [stage] [job] [outfile]
import './native-host.mjs';
import {readFileSync, writeFileSync, mkdirSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const ROOT=resolve(dirname(fileURLToPath(import.meta.url)),'..');
const STAGE=process.argv[2]||'pyramid';
const JOB=process.argv[3]||'swordsman';
// The pool may be widened: `all` measures the gear of every stage of
// the game, which is what a player wears by the time a gate is reached.
const POOL=process.argv[4]||STAGE;
const OUT=process.argv[5]||('scripts/fixtures/qa-gs-'+STAGE+'.json');

// The engine rolls the affixes of an item with `Math.random`, so the
// roll is seeded here.  The seed alone is not enough: the engine keeps
// a timer alive, so the number of rolls it makes before the process
// stops has to be fixed as well -- the script ends with an explicit
// exit for that reason.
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
const modulePath=resolve(ROOT,'var/gs-set-engine.mjs');
const bundleUrl=pathToFileURL(resolve(ROOT,'client/build')).href+'/';
let source=readFileSync(resolve(ROOT,'native-engine.mjs'),'utf8')
  .replaceAll('"./client/build/','"'+bundleUrl);
source+='\nexport const affixesOf = Sh;\nexport const cardSlotsOf = ig;\nexport const cardTable = Zt;\n';
writeFileSync(modulePath,source);
const engine=await import(pathToFileURL(modulePath));

const rules=JSON.parse(readFileSync(resolve(ROOT,'client/rules.json'),'utf8'));
const stage=rules.stages[STAGE];
if(!stage)throw new Error('there is no stage '+STAGE);
const catalog=rules.story.find(s=>s&&s.id===STAGE)||{};
const need=stage.gsMin||catalog.gsMin||0;

// The pool the gear may come from.  `all` means every stage of the
// game: a player may wear anything the game has dropped by the time the
// gate is reached.
const pool=new Set();
if(POOL==='all'){
  for(const one of Object.values(rules.stages)){
    for(const wave of one.waves||[])for(const mob of wave.pool)pool.add(mob);
    for(const boss of one.bosses||[])pool.add(boss.id);
  }
}else{
  for(const wave of stage.waves||[])for(const mob of wave.pool)pool.add(mob);
  for(const boss of stage.bosses||[])pool.add(boss.id);
}


const candidates=new Map();
for(const mob of pool)for(const drop of rules.drops[mob]||[]){
  const id=Number(drop.id);
  const item=rules.items[String(id)];
  if(!item||item.starter)continue;
  if(item.jobs&&item.jobs.length&&!item.jobs.includes(JOB))continue;
  candidates.set(id,item);
}

const character={id:'gs-set',name:'GS Set',job:JOB,slot:0,level:99,exp:0,
  jobLevel:99,jobExp:0,talents:{},equipped:{},look:{gender:'m',hair:0,hairColor:0,cloth:0}};
function document(inventory,equipped){
  return {'characters.v1':JSON.stringify([{...character,equipped}]),
    'account.v1':JSON.stringify({inventory,cards:{},kafra:0,materials:{},unlocks:[]})};
}
function score(inventory,equipped){
  return engine.nativeTransaction(document(inventory,equipped),{op:'gearScore',char:'gs-set'}).gs;
}

// The jewels of the build: `g` is a plain stat, `o` a percent and `b` a
// flat group.  A row of them fills the holes of a piece.
const JEWELS={g:['str','agi','vit','int','dex','luk'],o:['crit','cd','area','critDmg'],b:['hp','regen','dr']};
function jewelRows(slot,rows,quality){
  const group=slot==='weapon'?'g':slot==='acc'?'o':'b';
  const what=JEWELS[group][0];
  return Array.from({length:rows},()=>`${group}.${what}.${quality}`);
}

const cardIds=Object.keys(engine.cardTable||{});

// The variants of one piece: its quality, its refine, its jewels and the
// card in each of its slots.  The best card of a slot is found by
// measuring every card the game has.
function bestPiece(id,item){
  const quality=5, tier=3, ilvl=34;
  const slots=engine.cardSlotsOf(id,quality);
  let best=null;
  for(const refine of [0,10]){
    for(const rows of [0,1,2]){
      const base={uid:'p'+id,itemId:id,cards:Array(slots).fill(null),quality,
        affixes:engine.affixesOf(quality,tier,id,JOB),ilvl,tier,refine};
      if(rows)base.jewels=jewelRows(item.slot,rows,4);
      const gs=score([base],{[item.slot]:base.uid});
      if(!best||gs>best.gs)best={gs,piece:base};
      // The best card for each hole of the piece.
      for(let hole=0;hole<slots;hole++){
        for(const cardId of cardIds){
          const variant={...base,cards:Array(slots).fill(null)};
          variant.cards[hole]=Number(cardId);
          const withCard=score([variant],{[item.slot]:variant.uid});
          if(withCard>best.gs)best={gs:withCard,piece:variant};
        }
      }
    }
  }
  return best;
}

const slots=new Map();
for(const [id,item] of candidates){
  const best=bestPiece(id,item);
  const current=slots.get(item.slot);
  if(!current||best.gs>current.gs)slots.set(item.slot,best);
}

const inventory=[],equipped={};
for(const [slot,best] of slots){
  const piece={...best.piece,uid:'qa-gs-'+pieceId(best.piece)};
  inventory.push(piece);
  equipped[slot]=piece.uid;
}
function pieceId(piece){return piece.itemId+'-'+piece.quality+'-'+piece.refine+'-'+(piece.jewels?piece.jewels.length:0)+'-'+(piece.cards.filter(Boolean).join('.'));}

const gs=score(inventory,equipped);
const gate=engine.nativeTransaction(document(inventory,equipped),{op:'runGate',char:'gs-set',stage:STAGE,mask:0});
console.log('%s: %d pieces, %d GS, the gate asks for %d',STAGE,inventory.length,gs,gate.need);
for(const p of inventory){
  console.log(`   ${String(p.itemId).padEnd(6)} slot ${rules.items[String(p.itemId)].slot.padEnd(9)} q${p.quality} +${p.refine} jewels ${p.jewels?p.jewels.length:0} cards ${p.cards.filter(Boolean).length}`);
}
if(gs<gate.need){
  console.log('THE GATE CANNOT BE REACHED WITH THIS POOL');
}else{
  const out={stage:STAGE,job:JOB,tier:3,quality:5,ilvl:34,
    note:'The best set of the pool, measured with the engine own Gearscore rule.',
    inventory,equipped};
  writeFileSync(resolve(ROOT,OUT),JSON.stringify(out,null,2)+'\n');
  console.log('written %s',OUT);
}
process.exit(0);
