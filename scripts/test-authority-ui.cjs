// Representative real buttons, original save builder, disposable database only.
const assert=require('node:assert/strict'),fs=require('node:fs'),crypto=require('node:crypto');
const {execFileSync}=require('node:child_process');
const {chromium}=require('../var/qa/node_modules/playwright');
(async()=>{
  const url=process.env.COFFEE_UI_URL,container=process.env.COFFEE_QA_CONTAINER;
  assert.equal(process.env.COFFEE_ISOLATED_TEST,'1');assert.match(container||'',/^coffee-story-qa-[a-f0-9]{8}-web(-\d+)?$/);
  const fixture=JSON.parse(fs.readFileSync('var/authority-fixtures.json','utf8'));
  const name='authui'+crypto.randomBytes(4).toString('hex'),password=crypto.randomBytes(16).toString('hex');
  const browser=await chromium.launch({channel:'chrome',headless:true});
  const deadline=setTimeout(()=>{process.exitCode=1;void browser.close()},90000);
  try{
    const page=await browser.newPage({viewport:{width:1280,height:960},locale:'zh-TW'}),errors=[];
    page.on('pageerror',e=>errors.push(e.message));page.on('console',m=>{if(m.type()==='error')console.log('UI_CONSOLE',m.text())});page.on('response',r=>{if(r.status()>=400&&!r.url().includes('/api/'))console.log('UI_ASSET',r.status(),new URL(r.url()).pathname)});
    await page.addLocatorHandler(page.getByRole('button',{name:'現在不要',exact:true}),b=>b.click());
    await page.route('**/build/main-B5fPZH1M.js',route=>route.fulfill({contentType:'text/javascript',body:fs.readFileSync('client/build/main-B5fPZH1M.js','utf8')+'\nexport const authorityUI={open:()=>LG(js()[0].id,{onBack(){}}),pet:()=>f9(()=>{}),save:Ys,token:()=>se.token,meta:()=>Kt(se.id),doc:Jc};\n'}));
    const registered=await page.request.post(new URL('/api/register',url).href,{data:{name,password,doc:{}}});assert.equal(registered.status(),200);
    const account=await registered.json();
    execFileSync('docker',['exec','-i',container,'python','-c',
      "import json,sys,os,re;from standalone import connect;from psycopg.types.json import Jsonb;assert os.environ.get('COFFEE_ISOLATED_TEST')=='1';b=json.load(sys.stdin);assert re.fullmatch('authui[0-9a-f]{8}',b['name']);\nwith connect() as c:\n r=c.execute('UPDATE localro.accounts SET doc=%s WHERE id=%s AND name=%s RETURNING id',(Jsonb(b['doc']),b['id'],b['name'])).fetchone();assert r\n"],{input:JSON.stringify({id:account.id,name,doc:fixture.doc})});
    await page.goto(url);await page.getByRole('button',{name:'我已有帳號',exact:true}).click();
    await page.locator('#sp-login [name=username]').fill(name);await page.locator('#sp-login [name=password]').fill(password);
    const login=page.waitForResponse(r=>r.url().endsWith('/api/login'));await page.locator('#sp-login button[type=submit]').click();assert.equal((await login).status(),200);
    await page.evaluate(async()=>window.authorityQA=(await import('/build/main-B5fPZH1M.js')).authorityUI);
    await page.waitForFunction(()=>authorityQA.meta().sent.length>0);
    await page.waitForFunction(()=>{const b=document.getElementById('sp-play');return b&&!b.disabled&&!b.textContent.includes('載入')},{},{timeout:45000}).catch(async e=>{console.log('UI_BOOT',JSON.stringify({errors,text:await page.locator('body').innerText()}));await page.screenshot({path:'var/authority-ui-boot.png'});throw e});
    console.log('AUTHORITY_UI opening inventory');await page.locator('#sp-play').click();
    await page.getByRole('button',{name:'開始遊戲',exact:true}).click();
    await page.getByRole('button',{name:'角色 C',exact:true}).click();await page.locator('#charpanel [data-tab=inv]').click();
    await page.locator('#charpanel .item-cell[data-uid="authority-legacy"]').click();
    console.log('AUTHORITY_UI discarding item');await page.locator('#cp-discard').click();
    await page.locator('#npc-options').getByRole('button',{name:'丟棄',exact:true}).click();
    await page.evaluate(()=>authorityQA.save(true));
    const getState=async()=>page.evaluate(async()=>{const r=await fetch('/api/save',{headers:{'x-session':authorityQA.token()}});if(!r.ok)throw new Error('read failed');return r.json()});
    let saved=await getState();assert.ok(!JSON.parse(saved.doc['account.v1']).inventory.some(i=>i.uid==='authority-legacy'));
    await page.screenshot({path:'var/authority-discard.png'});
    await page.locator('#cp-back').click();
    console.log('AUTHORITY_UI buying pet accessory');await page.evaluate(()=>authorityQA.pet());
    const reply=page.waitForResponse(r=>r.url().endsWith('/api/op')&&r.request().postDataJSON()?.op==='petAccessory');
    await page.locator('#petkeeper [data-acc="'+fixture.pet+'"]').click();assert.equal((await reply).status(),200);
    await page.waitForFunction(p=>JSON.parse(authorityQA.doc()['pets.v1']).pets[p].acc,fixture.pet);
    await page.evaluate(()=>authorityQA.save(true));saved=await getState();
    assert.equal(JSON.parse(saved.doc['account.v1']).kafra,10000-fixture.cost);
    assert.equal(JSON.parse(saved.doc['pets.v1']).pets[fixture.pet].acc,true);
    await page.screenshot({path:'var/authority-pet-accessory.png'});
    const relog=await page.request.post(new URL('/api/login',url).href,{data:{name,password}});assert.equal(relog.status(),200);assert.deepEqual((await relog.json()).doc,saved.doc);
    assert.deepEqual(errors,[]);console.log('PASS: real discard confirmation and pet purchase buttons, original save, HTTP 200, persisted currency/items and fresh login');
  }finally{clearTimeout(deadline);await browser.close()}
})().catch(e=>{console.error(e.stack);process.exit(1)});
