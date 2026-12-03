// Real browser save builder + HTTP/PostgreSQL, with synthetic response loss only.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const crypto=require('node:crypto');
const {execFileSync}=require('node:child_process');
const {chromium}=require('../var/qa/node_modules/playwright');
const root=path.resolve(__dirname,'..');
const url=process.env.COFFEE_UI_URL;
assert.ok(url&&process.env.COFFEE_ISOLATED_TEST==='1','Disposable deployment required');
const mode=process.argv[2]||'retry';
assert.ok(['retry','gacha','ordering'].includes(mode),'Unknown test case');

(async()=>{
  const browser=await chromium.launch({channel:'chrome',headless:true});
  try{
    const context=await browser.newContext({locale:'zh-TW',viewport:{width:1280,height:960}});
    const page=await context.newPage(),dialogs=[],errors=[],requests=[],network=[];
    page.on('response',r=>{if(r.status()>=400)network.push({path:new URL(r.url()).pathname,status:r.status()})});
    page.on('requestfailed',r=>network.push({path:new URL(r.url()).pathname,error:r.failure()?.errorText}));
    page.on('dialog',async d=>{dialogs.push(d.message());await d.dismiss()});
    page.on('pageerror',e=>errors.push(e.message));
    // Export existing functions solely to drive their genuine builder/response path.
    await page.route('**/build/main-B5fPZH1M.js',route=>route.fulfill({contentType:'text/javascript',body:
      fs.readFileSync(path.join(root,'client/build/main-B5fPZH1M.js'),'utf8')+
      '\nexport const saveRetryQA={read:Jc,write:Uu,save:Ys,refresh:fl,logout:Zo,apply:Qo,gacha:cT,roll:$B,balls:()=>Fc,sell:CB,account:()=>se.id,pending:()=>typeof localSaveRetry!=="undefined"&&!!localSaveRetry,meta:()=>Kt(se.id),token:()=>se.token};\n'}));
    const name='saveqa'+crypto.randomBytes(4).toString('hex'),password=crypto.randomBytes(16).toString('hex');
    const fixture=JSON.parse(fs.readFileSync(path.join(root,'var/starter-projections.json'),'utf8'))[0].after;
    const registered=await page.request.post(new URL('/api/register',url).href,{data:{name,password,doc:fixture}});
    assert.equal(registered.status(),200);
    await page.goto(url);await page.getByRole('button',{name:'我已有帳號',exact:true}).click();
    await page.locator('#sp-login [name=username]').fill(name);await page.locator('#sp-login [name=password]').fill(password);
    const login=page.waitForResponse(r=>r.url().endsWith('/api/login')&&r.request().method()==='POST');
    await page.locator('#sp-login button[type=submit]').click();assert.equal((await login).status(),200);
    await page.evaluate(async()=>{window.saveQA=(await import('/build/main-B5fPZH1M.js')).saveRetryQA});
    await page.waitForFunction(()=>saveQA.meta().sent.length>0,{},{timeout:15000});
    const state=async()=>page.evaluate(async()=>{const r=await fetch('/api/save',{headers:{'x-session':saveQA.token()}});return r.json()});
    const change=async value=>page.evaluate(value=>{const doc=saveQA.read();doc['run.v1.save-retry-qa']=JSON.stringify({value});saveQA.write(doc)},value);
    const save=()=>page.evaluate(()=>saveQA.save());
    const initial=await state();
    if(mode==='gacha'){
      const container=process.env.COFFEE_QA_CONTAINER;
      assert.match(container||'',/^coffee-[a-z-]+-qa-[a-f0-9]{8}-web(-1)?$/,'Isolated fixture container required');
      const currency=await page.evaluate(()=>saveQA.balls()[0]);
      const registeredBody=await registered.json();
      const seed=`import os,sys,json,re
from standalone import connect
from psycopg.types.json import Jsonb
assert os.environ.get('COFFEE_ISOLATED_TEST')=='1'
aid=int(sys.argv[1]);name=sys.argv[2];currency=sys.argv[3]
assert re.fullmatch(r'saveqa[0-9a-f]{8}',name)
with connect() as con:
 a=con.execute('SELECT * FROM localro.accounts WHERE id=%s AND name=%s FOR UPDATE',(aid,name)).fetchone()
 assert a and a['rev']==0
 doc=a['doc'];account=json.loads(doc['account.v1']);assert not account['materials'];account['materials'][currency]=3;doc['account.v1']=json.dumps(account)
 con.execute('UPDATE localro.accounts SET doc=%s,rev=rev+1 WHERE id=%s',(Jsonb(doc),aid))
`;
      execFileSync('docker',['exec',container,'python','-c',seed,String(registeredBody.id),name,String(currency)]);
      await page.evaluate(()=>saveQA.refresh());const funded=await state();
      for(let i=0;i<3;i++)await page.evaluate(()=>saveQA.gacha());
      assert.equal((await state()).rev,funded.rev,'Viewing gacha status must not write a new save revision');
      assert.deepEqual((await state()).doc,funded.doc);
      let intent;
      page.on('request',r=>{if(r.url().endsWith('/api/op')){const body=r.postDataJSON();if(body.op==='gacha'&&'ball' in body)intent=body}});
      await page.evaluate(()=>saveQA.roll(0,JSON.parse(saveQA.read()['characters.v1'])[0].id,1));
      const drawn=await state();assert.equal(drawn.rev,funded.rev+1);
      assert.equal(JSON.parse(drawn.doc['account.v1']).materials[String(currency)],2,'Ball index zero must remain a paid draw');
      const replay=await page.evaluate(async body=>{const r=await fetch('/api/op',{method:'POST',headers:{'content-type':'application/json','x-session':saveQA.token()},body:JSON.stringify(body)});return {status:r.status,body:await r.json()}},intent);
      assert.equal(replay.status,200);assert.equal((await state()).rev,drawn.rev);assert.deepEqual((await state()).doc,drawn.doc);
      const invalid=await page.evaluate(async()=>{const r=await fetch('/api/op',{method:'POST',headers:{'content-type':'application/json','x-session':saveQA.token()},body:JSON.stringify({op:'gacha',ball:null,wid:crypto.randomUUID()})});return r.status});
      assert.equal(invalid,400);assert.equal((await state()).rev,drawn.rev);
      await change('after-gacha');await save();
      assert.equal((await state()).rev,drawn.rev+1);
      assert.equal(dialogs.length,0);
      assert.equal(errors.length,0);
      console.log('PASS: three readonly gacha status calls, genuine paid ball-zero draw, exact receipt replay, invalid null rejection, subsequent browser save');
      await context.close();return;
    }
    if(mode==='ordering'){
      let release,entered;
      const gate=new Promise(resolve=>release=resolve),reached=new Promise(resolve=>entered=resolve);
      let held=false;
      await page.route('**/api/save',async route=>{
        if(route.request().method()!=='GET'||held)return route.continue();
        held=true;const response=await route.fetch(),body=await response.body();entered();await gate;return route.fulfill({response,body});
      });
      const refresh=page.evaluate(()=>saveQA.refresh());await reached;
      await change('newer-than-get');await save();const saved=await state();
      assert.equal(saved.rev,initial.rev+1);release();await refresh;
      assert.equal(await page.evaluate(()=>saveQA.meta().rev),saved.rev,'Delayed GET must not roll back the confirmed revision');
      assert.equal(await page.evaluate(()=>JSON.parse(saveQA.read()['run.v1.save-retry-qa']).value),'newer-than-get');
      await page.unroute('**/api/save');await change('after-stale-get');await save();
      assert.equal(dialogs.length,0);
      // Sell two different items through the genuine transaction builder and
      // release its first committed reply after the second reply has arrived.
      await page.evaluate(()=>{const doc=saveQA.read(),chars=JSON.parse(doc['characters.v1']);chars[0].equipped={};doc['characters.v1']=JSON.stringify(chars);saveQA.write(doc)});
      await save();const beforeOps=await state();
      const oldAccount=JSON.parse(beforeOps.doc['account.v1']);
      const uids=oldAccount.inventory.slice(0,2).map(item=>item.uid);assert.equal(uids.length,2);
      let releaseOp,enteredOp,firstIntent;
      const opGate=new Promise(resolve=>releaseOp=resolve),opReached=new Promise(resolve=>enteredOp=resolve);
      let heldOp=false;
      await page.route('**/api/op',async route=>{
        const body=route.request().postDataJSON();
        if(body.op!=='sell'||heldOp)return route.continue();
        heldOp=true;firstIntent=body;const response=await route.fetch(),bytes=await response.body();
        assert.equal(response.status(),200);enteredOp();await opGate;return route.fulfill({response,body:bytes});
      });
      const first=page.evaluate(uid=>saveQA.sell([uid],[]),uids[0]);await opReached;
      const secondGain=await page.evaluate(uid=>saveQA.sell([uid],[]),uids[1]);
      const afterOps=await state();assert.equal(afterOps.rev,beforeOps.rev+2);
      releaseOp();const firstGain=await first;
      assert.equal(await page.evaluate(()=>saveQA.meta().rev),afterOps.rev,'Delayed transaction reply must not roll back another confirmed write');
      assert.deepEqual(await page.evaluate(()=>saveQA.read()),afterOps.doc);
      const account=JSON.parse(afterOps.doc['account.v1']);
      assert.ok(uids.every(uid=>!account.inventory.some(item=>item.uid===uid)));
      assert.equal(account.kafra,oldAccount.kafra+firstGain+secondGain);
      await page.unroute('**/api/op');
      const replay=await page.evaluate(async body=>{const r=await fetch('/api/op',{method:'POST',headers:{'content-type':'application/json','x-session':saveQA.token()},body:JSON.stringify(body)});return {status:r.status,body:await r.json()}},firstIntent);
      assert.equal(replay.status,200);assert.equal(replay.body.gained,firstGain);
      assert.equal((await state()).rev,afterOps.rev);assert.deepEqual((await state()).doc,afterOps.doc);
      await change('after-stale-op');await save();
      assert.equal((await state()).rev,afterOps.rev+1);assert.equal(dialogs.length,0);assert.equal(errors.length,0);
      await page.reload();await page.evaluate(async()=>{window.saveQA=(await import('/build/main-B5fPZH1M.js')).saveRetryQA});
      await page.waitForFunction(()=>{try{return JSON.parse(saveQA.read()['run.v1.save-retry-qa']).value==='after-stale-op'}catch{return false}});
      assert.equal(JSON.parse((await state()).doc['account.v1']).kafra,account.kafra);
      console.log('PASS: delayed real GET and two real sell replies, monotonic revision/items/currency, exact receipt replay, save and reconnect');
      await context.close();return;
    }
    let fault='after-commit';
    await page.route('**/api/save',async route=>{
      if(route.request().method()!=='PUT')return route.continue();
      requests.push(route.request().postDataJSON());
      if(fault==='before-send'){fault=null;return route.abort('failed')}
      if(fault==='server-error'){fault=null;return route.fulfill({status:503,json:{error:'server'}})}
      if(fault==='after-commit'){
        fault=null;const response=await route.fetch();assert.equal(response.status(),200);
        return route.abort('failed');
      }
      return route.continue();
    });
    await change('first');await save();
    const committed=await state();assert.equal(committed.rev,initial.rev+1);
    await change('second');await save();
    assert.equal(requests.length,3,'Retry must confirm the old write and flush edits before the awaiting caller proceeds');
    assert.deepEqual(requests[1],requests[0],'Unknown-result save must replay the identical write, including wid and payload');
    assert.equal(dialogs.length,0,'Own acknowledged write was misreported as another device');
    assert.equal(requests[2].rev,committed.rev,'Receipt replay must not commit twice');
    await save();
    const newest=await state();
    assert.equal(JSON.parse(newest.doc['run.v1.save-retry-qa']).value,'second','Edits made during retry must still save afterwards');
    assert.equal(newest.rev,committed.rev+1);
    console.log('PASS: lost committed response, exact intent replay, single commit, subsequent edit');
    for(const kind of ['before-send','server-error']){
      const before=await state(),start=requests.length;
      fault=kind;await change(kind);await save();
      assert.equal((await state()).rev,before.rev,'Rejected/unsent attempt must not commit');
      await save();
      assert.deepEqual(requests[start+1],requests[start],kind+' must retain the original intent');
      assert.equal((await state()).rev,before.rev+1);
    }
    // Long outages must not rotate IDs even after the old eight-write window.
    let start=requests.length;await change('long-outage');
    for(let i=0;i<9;i++){fault='before-send';await save()}
    await save();
    assert.equal(requests.length,start+10);
    for(const request of requests.slice(start))assert.deepEqual(request,requests[start]);
    // Full documents, keepalive calls, and overlapping requests use the same path.
    await page.evaluate(()=>{const doc=saveQA.read(),chars=JSON.parse(doc['characters.v1']);chars[0].slot=1;doc['characters.v1']=JSON.stringify(chars);saveQA.write(doc)});
    start=requests.length;fault='after-commit';await page.evaluate(()=>saveQA.save(true));await page.evaluate(()=>saveQA.save(true));
    assert.ok(requests[start].doc);assert.deepEqual(requests[start+1],requests[start]);
    const beforeDelay=await state();let release,entered;
    const gate=new Promise(resolve=>release=resolve),reached=new Promise(resolve=>entered=resolve);
    await page.route('**/api/save',async route=>{
      if(route.request().method()!=='PUT')return route.fallback();
      entered();await gate;return route.fallback();
    });
    await change('delayed');const delayed=save();await reached;
    await change('during-delay');const overlapping=save();release();await Promise.all([delayed,overlapping]);
    assert.equal((await state()).rev,beforeDelay.rev+1);
    await page.unroute('**/api/save');
    // Restore the same original observer/fault route after the temporary delay.
    await page.route('**/api/save',async route=>{
      if(route.request().method()!=='PUT')return route.continue();
      requests.push(route.request().postDataJSON());
      if(fault==='after-commit'){fault=null;const r=await route.fetch();assert.equal(r.status(),200);return route.abort('failed')}
      return route.continue();
    });
    await save();assert.equal(JSON.parse((await state()).doc['run.v1.save-retry-qa']).value,'during-delay');
    // Refresh must confirm pending delivery before comparing server revisions.
    fault='after-commit';await change('refresh-first');await save();await change('refresh-second');
    await page.evaluate(()=>saveQA.refresh());
    assert.equal(await page.evaluate(()=>JSON.parse(saveQA.read()['run.v1.save-retry-qa']).value),'refresh-second');
    await save();
    assert.equal(dialogs.length,0);
    console.log('PASS: unsent/503 retries, ten identical attempts, doc/keepalive, delayed overlap, refresh with pending edits');
    // A definitive validation rejection is not retained as an unknown outcome.
    const clean=await state();
    await page.evaluate(()=>{const doc=saveQA.read(),a=JSON.parse(doc['account.v1']);a.kafra+=1;doc['account.v1']=JSON.stringify(a);saveQA.write(doc)});
    await save();assert.equal(await page.evaluate(()=>saveQA.pending()),false);
    assert.equal((await state()).rev,clean.rev);
    await page.evaluate(doc=>saveQA.write(doc),clean.doc);
    // A newer authoritative projection must not be rolled back by an old receipt.
    fault='after-commit';await change('old-receipt');await save();
    const remote=await page.request.post(new URL('/api/login',url).href,{data:{name,password}});
    const other=await remote.json();assert.equal(remote.status(),200);
    const remoteWrite=async value=>{
      const current=await state();const doc={...current.doc,'run.v1.save-retry-qa':JSON.stringify({value})};
      const response=await page.request.put(new URL('/api/save',url).href,{headers:{'x-session':other.token},data:{rev:current.rev,doc,wid:'external-'+crypto.randomBytes(8).toString('hex')}});
      assert.equal(response.status(),200);return {...await response.json(),doc};
    };
    const newer=await remoteWrite('newer-projection');
    await page.evaluate(s=>saveQA.apply(saveQA.account(),s.rev,s.doc),newer);await save();
    assert.equal(await page.evaluate(()=>saveQA.meta().rev),newer.rev);
    assert.equal(await page.evaluate(()=>JSON.parse(saveQA.read()['run.v1.save-retry-qa']).value),'newer-projection');
    // Genuine other-session writes still reject the stale local projection.
    await remoteWrite('other-session');await change('stale-local');
    const reloaded=page.waitForEvent('load');await save();await reloaded;
    assert.equal(dialogs.length,1,'Real conflicts must still notify and reload');
    assert.ok(dialogs[0].includes('另一台裝置'));
    await page.evaluate(async()=>{window.saveQA=(await import('/build/main-B5fPZH1M.js')).saveRetryQA});
    await page.waitForFunction(()=>saveQA.read()['run.v1.save-retry-qa']&&JSON.parse(saveQA.read()['run.v1.save-retry-qa']).value==='other-session');
    assert.equal(JSON.parse((await state()).doc['run.v1.save-retry-qa']).value,'other-session');
    // Logging out clears an unconfirmed closure before another login can save.
    fault='after-commit';await change('before-logout');await save();
    assert.equal(await page.evaluate(()=>saveQA.pending()),true);
    await page.evaluate(()=>saveQA.logout());
    assert.equal(await page.evaluate(()=>saveQA.pending()),false);
    await page.reload();await page.getByRole('button',{name:'我已有帳號',exact:true}).click();
    await page.locator('#sp-login [name=username]').fill(name);await page.locator('#sp-login [name=password]').fill(password);
    await page.locator('#sp-login button[type=submit]').click();
    await page.evaluate(async()=>{window.saveQA=(await import('/build/main-B5fPZH1M.js')).saveRetryQA});
    await page.waitForFunction(()=>{try{return JSON.parse(saveQA.read()['run.v1.save-retry-qa']).value==='before-logout'}catch{return false}});
    await change('after-login');await save();
    assert.equal(JSON.parse((await state()).doc['run.v1.save-retry-qa']).value,'after-login');
    assert.equal(errors.length,0);
    await page.screenshot({path:path.join(root,'var/save-retry-ui.png')});
    console.log('PASS: explicit rejection, monotonic projection, genuine conflict, logout/login recovery; actual browser + PostgreSQL');
    await context.close();
  }finally{await browser.close()}
})().catch(e=>{console.error(e.message);process.exit(1)});
