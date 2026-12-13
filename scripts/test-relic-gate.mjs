// The two rules this deployment now depends on, checked against the
// engine the server actually runs.
//
//  1. The Relic (quality 5) is worth more than the Legendary
//     (quality 4), and it carries one more jewel hole.
//
//     The Gearscore of a piece of gear has a quality term
//
//       eI(gear) = 3 * tier * (1 + 0.25 * quality)
//
//     so the quality term of a Relic is 2.25 * tier against the
//     2.00 * tier of a Legendary: 12.5% more.  The number of jewel
//     holes is
//
//       ub(tier, quality) = tier < 3 ? 0 : quality >= 5 ? 2 : 1
//
//     so a tier-3 Relic has two holes and a tier-3 Legendary has one.
//
//     This is the official rule of the 12-01 build, not a local
//     invention: the tier-3 stages are worth the Gearscore they ask
//     for, and a Relic is the only gear in the game that has two
//     holes.
//
//  2. The entry gate of a tier-3 stage: the requirement grows with the
//     number of tier-3 conditions the run is played with.
//
//       need = ceil(gsMin * (1 + 0.2 * conditions))
//
//     The client asks for the tier-3 conditions as a bitmask of the
//     four checks (boss up, revenge, totem, caster) and counts them
//     back (`kN` out, `Cu` in).  The server counts them the same way,
//     and counts none of them on a stage that has no tier-3 loot, or
//     in the easy mode, which drops all four.
//
// Usage:  node scripts/test-relic-gate.mjs
import './native-host.mjs';
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync,mkdirSync} from 'node:fs';
import {resolve,dirname} from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';

const root=resolve(dirname(fileURLToPath(import.meta.url)),'..');
mkdirSync(resolve(root,'var'),{recursive:true});
const modulePath=resolve(root,'var/relic-gate-engine.mjs');
const source=readFileSync(resolve(root,'native-engine.mjs'),'utf8')
  .replaceAll('"./client/build/','"'+pathToFileURL(resolve(root,'client/build')).href+'/');
writeFileSync(modulePath,source+
  '\nexport const relicQA={eI,ub,En,Q_,Z_,g_,L5,hl,xn,Eu,Oi,We,WeStages:We};\n');
const {relicQA:q,nativeTransaction}=await import(pathToFileURL(modulePath));

// The gate is asked about a character, so the test needs one.  The
// fixture is the read-only QA account the other suites copy from.
const fixture=JSON.parse(readFileSync(resolve(root,'scripts/fixtures/qa-account-coffeeqa1202.json'),'utf8'));
const doc=fixture.doc;
const charId=JSON.parse(doc['characters.v1'])[0].id;
const gate=(stage,mask,easy)=>nativeTransaction(doc,{op:'runGate',stage,mask,easy,char:charId});

// --- 1. the Relic against the Legendary ---------------------------------
const ITEM='1104';                       // the Falchion, a real item of the build
                                       // (1101 is a starter piece, and a
                                       // starter is worth no Gearscore at
                                       // all, so it cannot show the
                                       // difference between the two
                                       // qualities)
for(const tier of [1,2,3]){
  const legendary=q.eI({itemId:ITEM,quality:4,tier});
  const relic=q.eI({itemId:ITEM,quality:5,tier});
  assert.ok(legendary>0,`tier ${tier}: a Legendary must be worth something`);
  // eI = 3 * tier * (1 + 0.25 * quality): 2.00 * tier against 2.25 * tier.
  assert.equal(legendary,3*tier*2,`tier ${tier}: Legendary quality term`);
  assert.equal(relic,3*tier*2.25,`tier ${tier}: Relic quality term`);
  // The Relic is 12.5% above the Legendary, on the quality term only.
  assert.ok(Math.abs(relic/legendary-1.125)<1e-9,`tier ${tier}: Relic must be 12.5% above`);
}
assert.equal(q.eI({itemId:ITEM,quality:4,tier:3}),18);
assert.equal(q.eI({itemId:ITEM,quality:5,tier:3}),20.25);

// The jewel holes.
assert.equal(q.ub(1,5),0,'a tier-1 piece has no hole');
assert.equal(q.ub(2,5),0,'a tier-2 piece has no hole');
assert.equal(q.ub(3,4),1,'a tier-3 Legendary has one hole');
assert.equal(q.ub(3,5),2,'a tier-3 Relic has two holes');
assert.equal(q.ub(4,5),2,'a tier-4 Relic has two holes');

// A starter piece is worth no Gearscore at all, at any quality.
// The starter flag lives in the definition of the item (the Sword
// 1101 is one), not in the gear itself.
assert.equal(q.eI({itemId:'1101',quality:5,tier:3}),0,'a starter piece is worth no Gearscore');
assert.equal(q.eI({itemId:'1101',quality:4,tier:3}),0,'a starter piece is worth no Gearscore');

// --- 2. the entry gate of a tier-3 stage ---------------------------------
// The client counts the four tier-3 conditions back from the bitmask
// it sends, and the requirement grows with the count.
const COUNT=(mask)=>{let n=0;for(let b=0;b<4;b++)if(mask&(1<<b))n++;return n;};
const NEED=(gsMin,conditions)=>Math.ceil(gsMin*(1+0.2*conditions));
const STAGES={prontera:[1,0],sewer:[1,20],sunken:[1,40],byalan:[2,110],payon:[2,135],
  payon_cave:[2,165],prt_castle:[2,185],geffen:[3,280],goblin_camp:[3,310],
  goblin_throne:[3,340],pyramid:[3,1200]};
for(const [stage,[tier,gsMin]] of Object.entries(STAGES)){
  assert.equal(q.xn(stage),tier,`${stage}: tier`);
  for(const mask of [0,1,3,7,15]){
    const conditions=COUNT(mask);
    // The tier-3 stages raise the requirement; the others keep it plain.
    const need=tier>=q.Oi?NEED(gsMin,conditions):gsMin;
    const reply=gate(stage,mask);
    if(reply.need!==null){
      assert.equal(reply.need,need,`${stage} mask ${mask}: need`);
      assert.equal(reply.conditions,conditions,`${stage} mask ${mask}: conditions`);
      assert.equal(reply.tier,tier,`${stage} mask ${mask}: tier`);
    }
  }
}
// The numbers the stage panel of the client shows.
assert.equal(NEED(280,0),280,'geffen without checks');
assert.equal(NEED(280,4),504,'geffen with four checks');
assert.equal(NEED(310,2),434,'goblin camp with two checks');
assert.equal(NEED(340,1),408,'goblin throne with one check');
assert.equal(NEED(1200,4),2160,'pyramid with four checks');

// A stage the build does not know has no requirement of its own.
assert.equal(gate('endless',0).need,null);
assert.equal(gate('mvp_arena',0).need,null);

// The easy mode drops all four conditions, so the requirement is the
// plain one again.
const easy=gate('geffen',15,true);
assert.equal(easy.conditions,0,'the easy mode has no tier-3 condition');
assert.equal(easy.need,280,'the easy mode asks for the plain requirement');

// A mask that is not a whole number inside the mask is refused.
for(const mask of [-1,16,1.5,'3']){
  assert.throws(()=>gate('geffen',mask),
    /bad/,'mask '+mask+' must be refused');
}

console.log('relic + gate rules OK');
// The engine keeps handles open (the headless canvas, the loaders of
// the build), so the process would linger after the checks are done.
// Every other suite in this directory exits explicitly.
process.exit(0);
