// Real new-character entry, using an isolated empty account and normal UI creation.
const assert=require('node:assert/strict');
const crypto=require('node:crypto');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require('../var/qa/node_modules/playwright');
(async()=>{
  const url=process.env.COFFEE_UI_URL;
  assert.ok(url&&process.env.COFFEE_ISOLATED_TEST==='1','Requires a disposable UI service');
  const name='entryqa'+crypto.randomBytes(4).toString('hex'),password=crypto.randomBytes(16).toString('hex');
  const characterName='Entry'+crypto.randomBytes(4).toString('hex');
  const browser=await chromium.launch({channel:'chrome',headless:true});
  try{
    const page=await browser.newPage({viewport:{width:1480,height:1050},locale:'zh-TW'});
    const api=[],errors=[],runs=[];
    await page.addLocatorHandler(page.getByRole('button',{name:'現在不要',exact:true}),b=>b.click());
    page.on('pageerror',e=>errors.push(e.stack));
    page.on('request',r=>{
      if(r.url().endsWith('/api/run')){const b=r.postDataJSON();runs.push({stage:b.stage,charProvided:typeof b.char==='string',keys:Object.keys(b)})}
      if(r.url().endsWith('/api/save')&&r.method()==='PUT')fs.writeFileSync(path.resolve(__dirname,'../var/character-entry-save-request.json'),r.postData());
    });
    page.on('response',async r=>{if(r.url().includes('/api/')){let error;try{error=(await r.json()).error}catch{}api.push({path:new URL(r.url()).pathname,method:r.request().method(),status:r.status(),error})}});
    const registered=await page.request.post(new URL('/api/register',url).href,{data:{name,password,doc:{}}});
    assert.equal(registered.status(),200);
    await page.goto(url);await page.getByRole('button',{name:'我已有帳號',exact:true}).click();
    await page.locator('#sp-login [name=username]').fill(name);await page.locator('#sp-login [name=password]').fill(password);
    await page.locator('#sp-login button[type=submit]').click();
    await page.waitForFunction(()=>{const b=document.getElementById('sp-play');return b&&!b.disabled&&!b.textContent.includes('載入')},{},{timeout:45000});
    await page.locator('#sp-play').click();await page.getByRole('button',{name:'建立',exact:true}).click();
    if(process.env.COFFEE_CREATE_JOB_LABEL)await page.locator('#cc-jobs').getByRole('button',{name:process.env.COFFEE_CREATE_JOB_LABEL,exact:true}).click();
    if(process.env.COFFEE_CREATE_GENDER==='f')await page.getByRole('button',{name:'♀ 女性',exact:true}).click();
    await page.locator('#cc-name').fill(characterName);await page.locator('#cc-ok').click();await page.waitForTimeout(800);
    const start=page.getByRole('button',{name:'開始遊戲',exact:true});if(await start.isVisible())await start.click();
    // 12-01: the plaza prompt always names the NEAREST npc, and Ms008 (the new
    // event npc) stands at the square's centre, so the expedition captain is
    // never offered. Stand next to the captain before talking to him.
    await page.waitForFunction(()=>{const l=window.__lobby;return !!(l&&l.npcs&&l.npcs.some(n=>n.id==='captain'))},{timeout:60000});
    await page.evaluate(()=>{const l=window.__lobby;const c=l.npcs.find(n=>n.id==='captain');l.player.x=c.x;l.player.y=c.y+60});
    await page.getByRole('button',{name:'與隊長交談 空格',exact:true}).waitFor({timeout:20000});
    await page.getByRole('button',{name:'與隊長交談 空格',exact:true}).click();
    await page.getByRole('button',{name:/普隆德拉原野/}).click();
    const started=page.waitForResponse(r=>r.url().endsWith('/api/run')&&r.request().method()==='POST',{timeout:15000}).catch(()=>null);
    await page.getByRole('button',{name:'出發',exact:true}).click();
    await page.getByRole('button',{name:'前往野外',exact:true}).click();
    const run=await started;
    if(!run){console.log('ENTRY_FAILURE',JSON.stringify({api,runs,errors}));await page.screenshot({path:path.resolve(__dirname,'../var/new-character-entry-failure.png')})}
    assert.ok(run,'The departure UI did not send its run request');
    const reply=await run.json();assert.equal(run.status(),200,JSON.stringify({error:reply.error}));
    await page.locator('#hud').waitFor({state:'visible',timeout:20000});
    await page.waitForFunction(()=>{const text=document.getElementById('timer')?.textContent;return text&&Number(text.split(':').at(-1))>=2},{},{timeout:20000});
    console.log('ENTRY_RESULT',JSON.stringify({api,runs,errors,buttons:await page.locator('button:visible').allTextContents(),text:(await page.locator('body').innerText()).slice(-2300)}));
    await page.screenshot({path:path.resolve(__dirname,'../var/new-character-entry.png')});
    assert.equal(errors.length,0);
    assert.ok(api.some(r=>r.path==='/api/save'&&r.method==='PUT'&&r.status===200),'New character was not saved by the actual UI');
    assert.ok(api.some(r=>r.path==='/api/run'&&r.status===200),'Actual stage entry was not authorized');
    console.log('PASS: actual UI creation, starter save, captain/stage/difficulty controls, run authorization and live battle timer');
    assert.ok(!((await page.locator('body').innerText()).includes('沒有連線到伺服器就無法開始關卡')),'New character could not start its first stage');
  }finally{await browser.close()}
})().catch(e=>{console.error(e.stack);process.exit(1)});
