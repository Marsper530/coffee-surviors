import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import {webcrypto} from 'node:crypto';
import assert from 'node:assert/strict';
const source=readFileSync('tools/character-transfer/export-official.js','utf8');
async function run({host='www.ro-survivors.com',session={token:'QA_SECRET',name:'qaexport'},status=200,doc={'characters.v1':'[]','account.v1':'{"inventory":[],"cards":{}}'}}={}){
 const alerts=[],blobs=[],requests=[];let clicks=0;
 const context={location:{protocol:'https:',hostname:host,origin:'https://'+host},localStorage:{getItem:()=>JSON.stringify(session)},window:{},crypto:webcrypto,TextEncoder,Uint8Array,Date,Error,Blob,URL:{createObjectURL:b=>(blobs.push(b),'blob:qa'),revokeObjectURL(){}},setTimeout:()=>0,alert:s=>alerts.push(s),document:{body:{innerText:'build 7e733d390',append(){}},createElement:()=>({click(){clicks++},remove(){}})},fetch:async(url,opts)=>(requests.push({url,opts}),{ok:status===200,status,json:async()=>({name:'qaexport',doc,token:'MUST_NOT_EXPORT',recovery:'MUST_NOT_EXPORT'})})};
 await vm.runInNewContext(source,context);return {alerts,blobs,requests,clicks,context};
}
const success=await run();assert.equal(success.clicks,1);assert.equal(success.requests[0].url,'/api/save');assert.equal(success.requests[0].opts.headers['x-session'],'QA_SECRET');
const raw=await success.blobs[0].text(),archive=JSON.parse(raw);assert.equal(archive.format,'coffee-ro-save');assert.equal(archive.sha256.length,64);assert.ok(!raw.includes('QA_SECRET')&&!raw.includes('MUST_NOT_EXPORT'));assert.equal(success.context.window.__coffeeExporting,false);
for(const input of [{host:'example.invalid'},{session:null},{session:{guest:true,token:'QA_SECRET'}},{status:401},{status:403},{doc:{}}]){const failed=await run(input);assert.equal(failed.clicks,0);assert.equal(failed.blobs.length,0);assert.equal(failed.alerts.length,1);}
console.log('PASS exporter success and 6 rejection cases; no password, token or recovery in archive');
// The engine keeps handles open, so the process would linger after
// the checks are done.
process.exit(0);
