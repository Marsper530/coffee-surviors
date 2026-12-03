// Derive fixtures from the original creator initialization and validate actual grants.
import './native-host.mjs';
import assert from 'node:assert/strict';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import {dirname,resolve} from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
import * as rules from '../client/build/soul_linker-JI7_ZzFw.js';
import {execFileSync} from 'node:child_process';
const root=resolve(dirname(fileURLToPath(import.meta.url)),'..');
mkdirSync(resolve(root,'var'),{recursive:true});
const source=readFileSync(resolve(root,'native-engine.mjs'),'utf8').replaceAll('"./client/build/','"'+pathToFileURL(resolve(root,'client/build')).href+'/');
const modulePath=resolve(root,'var/starter-engine.mjs');
// The 12-01 upgrade renamed these build symbols; verify-renames.py confirms the
// 12-01 equivalents by identical definition content: RI->OI, ng->cg, Fu->Uu, Wc->Jc.
// The 12-01 upgrade renamed these build symbols; verify-renames.py confirms the
// 12-01 equivalents by identical definition content: RI->OI, ng->cg, Fu->Uu, Wc->Jc.
// The generated engine already uses the 12-01 names, so export those directly.
writeFileSync(modulePath,source+'\nexport const starterQA={OI,js,cg,Uu,Jc};\n');
const {starterQA:p,nativeTransaction}=await import(pathToFileURL(modulePath));
const fixtures=[];
for(const job of rules.J)for(const gender of ['m','f']){
  const c={...p.OI(job.id,false),id:'starter-'+job.id+'-'+gender,name:'Starter QA',job:job.id,slot:0,
    look:{gender,hair:1,hairColor:0,cloth:0},starterGiven:false};
  const before={},initial={'characters.v1':JSON.stringify([c]),'account.v1':JSON.stringify({inventory:[],cards:{},kafra:0,materials:{},unlocks:[]})};
  p.cg(1);p.Uu(initial);p.js();const after=p.Jc();
  const items=JSON.parse(after['account.v1']).inventory;
  assert.ok(items.length);assert.ok(items.every(item=>item.owner===c.id));
  assert.equal(nativeTransaction(before,{op:'secondJobsValidate',next:after}).ok,true,job.id+'/'+gender);
  fixtures.push({job:job.id,gender,before,after});
}
assert.equal(fixtures.length,18);
writeFileSync(resolve(root,'var/starter-projections.json'),JSON.stringify(fixtures));
// Run the genuine previous validator over the normal pipe for mixed-version checks.
// The 12-01 engine carries the injected scripts with their build symbols renamed,
// so both the current and the previous validator are renamed the same way before
// the swap; otherwise the previous validator would not resolve in this build.
const renames=JSON.parse(readFileSync(resolve(root,'scripts/symbol-map-1201.json'),'utf8')).renames;
const shadowed=src=>{
  const names=new Set();
  for(const m of src.matchAll(/(?:const|let|var|function|class)\s+([A-Za-z_$][\w$]*)/g))names.add(m[1]);
  for(const m of src.matchAll(/function\s+\w+\s*\(([^)]*)\)/g))
    for(const p of m[1].split(',')){const n=p.trim().split('=')[0].trim();if(n)names.add(n);}
  for(const m of src.matchAll(/\(([^()]*)\)\s*=>/g))
    for(const p of m[1].split(',')){const n=p.trim().split('=')[0].trim();if(/^[A-Za-z_$][\w$]*$/.test(n))names.add(n);}
  return names;
};
const renameBuildSymbols=(src)=>{
  const local=shadowed(src);
  // One simultaneous pass.  Applying the rules in sequence would let a
  // rename cascade through a chain such as Uc -> Wc -> Jc, where each step
  // rewrites the name the previous step produced.
  const pairs=Object.entries(renames).filter(([oldName,newName])=>oldName!==newName&&!local.has(oldName));
  if(!pairs.length)return src;
  const lookup=new Map(pairs);
  const pattern=new RegExp('(?:(?<![A-Za-z0-9_$.])|(?<=\\.\\.))('+pairs.map(([oldName])=>oldName.replace(/[$]/g,'\\$&')).join('|')+')(?![A-Za-z0-9_$])','g');
  return src.replace(pattern,(m,name)=>lookup.get(name));
};
const currentApi=renameBuildSymbols(readFileSync(resolve(root,'scripts/native-api.js'),'utf8').replaceAll('\r\n','\n'));
const oldApi=renameBuildSymbols(execFileSync('git',['show','4d2a1ec^:scripts/native-api.js'],{cwd:root,encoding:'utf8'}).replaceAll('\r\n','\n'));
let compatibleSource=readFileSync(resolve(root,'native-engine.mjs'),'utf8').replaceAll('\r\n','\n');
assert.ok(compatibleSource.includes(currentApi),'current validator not found in the generated engine');
compatibleSource=compatibleSource.replace(currentApi,oldApi).replaceAll('"./client/build/','"../client/build/');
writeFileSync(resolve(root,'var/starter-compat-engine.mjs'),compatibleSource);
const bridge=readFileSync(resolve(root,'scripts/native-ledger.mjs'),'utf8').replace("import('../native-engine.mjs')","import('./starter-compat-engine.mjs')");
assert.ok(bridge.includes("import('./starter-compat-engine.mjs')"));
writeFileSync(resolve(root,'var/starter-compat-bridge.mjs'),bridge);
console.log('PASS: actual starter initialization and grant validation for 9 jobs x 2 genders; fixtures generated');
process.exit(0);
