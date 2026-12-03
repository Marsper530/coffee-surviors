import './native-host.mjs';
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync} from 'node:fs';
import {resolve,dirname} from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
import * as rules from '../client/build/soul_linker-JI7_ZzFw.js';
const root=resolve(dirname(fileURLToPath(import.meta.url)),'..');
const project=process.argv.includes('--project');
if(!project){
  const source=readFileSync(resolve(root,'native-engine.mjs'),'utf8').replaceAll('"./client/build/','"../client/build/');
  writeFileSync(resolve(root,'var/story-test-engine.mjs'),source+'\nexport const storyTest={RI:OI,ng:cg,Fu:Uu,js:js,Wc:Jc,qw:Rw,Ew:Aw,$w:Tw,q3:R3};\n');
}
const {storyTest:p,nativeTransaction}=await import(pathToFileURL(resolve(root,'var/story-test-engine.mjs')));
function finish(input){
  p.ng(1);p.Fu(input.doc);const c=p.js().find(c=>c.id===input.char),stage=input.stage;
  const loot=input.win===false?[]:structuredClone(input.offers??p.q3(c,stage)).slice(0,1);
  if(input.promotion&&input.win!==false)assert.equal(p.Ew(c,input.promotion),true,'Original promotion must accept the requested job');
  for(const item of loot)p.$w(c,item.id);
  p.qw(c,{stage,win:input.win!==false,time:input.skip?0:1,level:1,kills:input.skip?0:1,mvps:input.win===false?[]:[stage==='prt_castle'?'high_orc':'drake'],loot,cards:[],eggs:[],baseExp:0,jobExp:0,killsBy:input.skip?{}:{[stage==='prt_castle'?'high_orc':'drake']:1},...input.skip?{skipped:true}:{}});
  return p.Wc();
}
if(project){
  const chunks=[];for await(const c of process.stdin)chunks.push(c);
  process.stdout.write(JSON.stringify(finish(JSON.parse(Buffer.concat(chunks).toString('utf8')))));process.exit(0);
}
const fixtures=[];
for(const stage of ['sunken_story','prt_castle'])for(const job of stage==='prt_castle'?rules.c:rules.J)for(const gender of ['m','f']){
  const base=job.base??job.id;
  const c={...p.RI(base,false),job:base,id:'story-'+job.id+'-'+gender,name:'Story QA',slot:0,level:70,jobLevel:50,jobExp:0,look:{gender,hair:1,hairColor:0,cloth:0},starterGiven:false,record:{bestTime:0,bestLevel:0,bestKills:0,totalKills:0,runs:0,wins:0,totalTime:0}};
  p.ng(1);p.Fu({'characters.v1':JSON.stringify([c]),'account.v1':JSON.stringify({inventory:[],cards:{},kafra:0,materials:{},unlocks:[]})});p.js();const before=p.Wc();
  const offer=nativeTransaction(before,{op:'storyOffers',char:c.id,stage});assert.ok(offer.offers.length,stage+'/'+job.id);
  const promotion=stage==='prt_castle'?job.id:undefined;
  const after=finish({doc:before,char:c.id,stage,offers:offer.offers,promotion});
  const completed=JSON.parse(after['characters.v1']).find(character=>character.id===c.id);
  assert.equal(completed.job,stage==='prt_castle'?job.id:base);assert.equal(completed.level,70);
  if(stage==='prt_castle')assert.equal(completed.jobLevel,1);
  const validated=nativeTransaction(before,{op:'storyValidate',next:after,char:c.id,stage,offer,elapsed:100,skip:false,consumed:false});
  assert.equal(validated.items.length,1);
  assert.equal(nativeTransaction(before,{op:'secondJobsValidate',next:validated.doc,castle:stage==='prt_castle',growth:true,storyItems:validated.items}).ok,true);
  fixtures.push({stage,job:job.id,gender,promotion,char:c.id,before});
}
assert.equal(fixtures.length,46);
writeFileSync(resolve(root,'var/story-fixtures.json'),JSON.stringify(fixtures));
console.log('PASS: 18 ship and 28 castle original reward/settlement paths; canonical items accepted by both authoritative validators');
process.exit(0);
