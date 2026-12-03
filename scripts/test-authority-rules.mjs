// Exercise preserved builders, never duplicate their inventory mutations.
import './native-host.mjs';
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
const project=process.argv.includes('--project');
if(!project)writeFileSync('var/authority-test-engine.mjs',readFileSync('native-engine.mjs','utf8').replaceAll('"./client/build/','"../client/build/')+'\nexport const authorityQA={ng:cg,Fu:Uu,Wc:Jc,js:js,it:st,K5:J5,io:io,XI:ZI,YI:eR,Fo:Fo,Wn:Wn,N_:H_,Lw:qw};\n');
const {authorityQA:q,nativeTransaction}=await import(pathToFileURL(process.cwd()+'/var/authority-test-engine.mjs'));
function build(input){
  q.ng(1);q.Fu(input.doc);
  if(input.op==='discard'){const c=q.it(input.char);q.K5(c,input.uid);q.io(c);}
  else if(input.op==='delete')q.XI(input.char);
  else if(input.op==='wipe')q.YI();
  else if(input.op==='legacy')q.js();
  else if(input.op==='pet'){assert.equal(q.N_(input.pet),true);q.Lw(-q.Wn);}
  else throw new Error('Unknown QA builder');
  return q.Wc();
}
if(project){const chunks=[];for await(const c of process.stdin)chunks.push(c);await new Promise(done=>process.stdout.write(JSON.stringify(build(JSON.parse(Buffer.concat(chunks)))),done));}
else{
  const raw=structuredClone(JSON.parse(readFileSync('var/starter-projections.json','utf8'))[0].after);
  const characters=JSON.parse(raw['characters.v1']);
  for(const character of characters)character.record={bestTime:0,bestLevel:0,bestKills:0,totalKills:0,runs:0,wins:0,totalTime:0};
  raw['characters.v1']=JSON.stringify(characters);
  const account=JSON.parse(raw['account.v1']);account.kafra=10000;
  account.inventory.push({uid:'authority-legacy',itemId:1202,cards:[],quality:1,ilvl:8});raw['account.v1']=JSON.stringify(account);
  const doc=nativeTransaction(raw,{op:'projectionNormalize'}).doc;
  const pet=q.Fo.find(p=>p.acc).id;
  doc['pets.v1']=JSON.stringify({pets:{[pet]:{intimacy:1000000,at:Date.now()}}});
  const char=JSON.parse(doc['characters.v1'])[0].id;
  const canonicalAccount=JSON.parse(doc['account.v1']);
  const carded=canonicalAccount.inventory.find(i=>i.uid==='authority-legacy');carded.cards=[4001];
  canonicalAccount.inventory.push({...structuredClone(carded),uid:'authority-bound',owner:char,cards:[4002]});
  doc['account.v1']=JSON.stringify(canonicalAccount);
  assert.notDeepEqual(JSON.parse(raw['account.v1']),JSON.parse(doc['account.v1']));
  const variants=Object.fromEntries(['discard','delete','wipe','pet'].map(op=>[op,build({op,doc,char,uid:'authority-legacy',pet})]));
  writeFileSync('var/authority-fixtures.json',JSON.stringify({doc,raw,char,pet,cost:q.Wn,variants}));
  console.log('PASS: original discard, character deletion, wipe, pet purchase and legacy normalization builders generated');
}
process.exit(0);
