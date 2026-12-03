// Exercise the actual generated equipment functions, not a separate implementation.
import './native-host.mjs';
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync,mkdirSync} from 'node:fs';
import {resolve,dirname} from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
import * as rules from '../client/build/soul_linker-JI7_ZzFw.js';

const root=resolve(dirname(fileURLToPath(import.meta.url)),'..');
mkdirSync(resolve(root,'var'),{recursive:true});
const modulePath=resolve(root,'var/equipment-rules-engine.mjs');
const source=readFileSync(resolve(root,'native-engine.mjs'),'utf8')
  .replaceAll('"./client/build/','"'+pathToFileURL(resolve(root,'client/build')).href+'/');
writeFileSync(modulePath,source+'\nexport const equipmentQA={RI:OI,js:js,io:io,G5:X5,lI:hI,Ao:Ao,Lo:Lo,H5:W5,rI:uI,Eh:Lh,tg:ig,ng:cg,Fu:Uu,Wc:Jc,jw:_w};\n');
const {equipmentQA:p,preservedRules,nativeTransaction}=await import(pathToFileURL(modulePath));
const jobs=[...rules.J,...rules.c],definitions=Object.values(preservedRules.items);
const failures=[],fixtures=[];let combinations=0,equipped=0,rejected=0,persistence=0,extraSlots=0,ownershipRejections=0;
for(const job of jobs)for(const gender of ['m','f']){
  const character={...p.RI(job.id,false),id:'equipment-qa',name:'Equipment QA',job:job.id,
    look:{gender,hair:0,hairColor:0,cloth:0},slot:0,starterGiven:true};
  const representative=new Set();
  for(const def of definitions)for(const bound of [false,true]){
    const gear={...p.Eh(def.id,p.tg(def.id,0)),uid:'equipment-item',quality:0,affixes:[],ilvl:1,tier:1};
    if(bound)gear.owner=character.id;
    const original={'characters.v1':JSON.stringify([character]),'account.v1':JSON.stringify({inventory:[gear],cards:{},kafra:0,materials:{},unlocks:[]})};
    p.ng(1);p.Fu(original);let active=p.js()[0];
    const allowed=p.Ao(active,def)&&p.Lo(active,gear);
    p.G5(active,gear.uid);combinations++;
    const slot=Object.keys(active.equipped).find(s=>active.equipped[s]===gear.uid);
    if(!allowed){assert.equal(slot,undefined,`${job.id}/${gender}/${def.id} must reject`);rejected++;continue;}
    if(!slot){failures.push({job:job.id,gender,item:def.id,phase:'equip'});continue;}
    p.lI(active,slot);p.io(active);active=p.js()[0];p.G5(active,gear.uid,slot);p.io(active);
    if(p.js()[0].equipped[slot]!==gear.uid)failures.push({job:job.id,gender,item:def.id,phase:'reequip'});
    equipped++;
    if(!bound&&!representative.has(slot)){
      representative.add(slot);
      const before=p.Wc();active=p.js()[0];p.lI(active,slot);p.io(active);const unequipped=p.Wc();
      try{nativeTransaction(before,{op:'secondJobsValidate',next:unequipped});}
      catch(e){failures.push({job:job.id,gender,item:def.id,phase:'unequip-validation',error:e.message});}
      active=p.js()[0];p.G5(active,gear.uid,slot);p.io(active);const after=p.Wc();
      try{nativeTransaction(unequipped,{op:'secondJobsValidate',next:after});}
      catch(e){failures.push({job:job.id,gender,item:def.id,phase:'reequip-validation',error:e.message});}
      p.Fu(after);assert.equal(p.js()[0].equipped[slot],gear.uid);
      fixtures.push({job:job.id,gender,slot,item:def.id,before,unequipped,after});persistence++;
    }
    for(const alternate of p.rI(def,job.id).filter(value=>value!==slot)){
      p.Fu(original);let alt=p.js()[0];p.G5(alt,gear.uid,alternate);p.io(alt);
      assert.equal(p.js()[0].equipped[alternate],gear.uid,`${job.id}/${gender}/${def.id}/${alternate}`);extraSlots++;
      if(!bound&&!representative.has(alternate)){
        representative.add(alternate);const before=p.Wc();alt=p.js()[0];p.lI(alt,alternate);p.io(alt);const unequipped=p.Wc();
        nativeTransaction(before,{op:'secondJobsValidate',next:unequipped});
        alt=p.js()[0];p.G5(alt,gear.uid,alternate);p.io(alt);const after=p.Wc();
        nativeTransaction(unequipped,{op:'secondJobsValidate',next:after});
        fixtures.push({job:job.id,gender,slot:alternate,item:def.id,before,unequipped,after});persistence++;
      }
    }
    if(!bound){
      const foreign=structuredClone(original),account=JSON.parse(foreign['account.v1']);account.inventory[0].owner='foreign-character';foreign['account.v1']=JSON.stringify(account);
      p.Fu(foreign);let target=p.js()[0];p.G5(target,gear.uid,slot);assert.ok(!Object.values(target.equipped).includes(gear.uid));ownershipRejections++;
      const occupied=structuredClone(original);occupied['characters.v1']=JSON.stringify([character,{...character,id:'other-character',name:'Other QA',slot:1,equipped:{[slot]:gear.uid}}]);
      p.Fu(occupied);target=p.js().find(c=>c.id===character.id);p.G5(target,gear.uid,slot);assert.ok(!Object.values(target.equipped).includes(gear.uid));ownershipRejections++;
    }
  }
}
writeFileSync(resolve(root,'var/equipment-fixtures.json'),JSON.stringify(fixtures));
console.log(JSON.stringify({jobs:jobs.length,genders:2,definitions:definitions.length,combinations,equipped,rejected,extraSlots,ownershipRejections,persistence,failures:failures.slice(0,30),totalFailures:failures.length}));
assert.equal(failures.length,0,'Equipment lifecycle failures');
process.exit(0);
