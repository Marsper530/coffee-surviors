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
    await page.route('**/build/main-B5fPZH1M.js',r=>r.fulfill({contentType:'text/javascript',body:fs.readFileSync(path.resolve(__dirname,'../client/build/main-B5fPZH1M.js'),'utf8')+'\nexport const lootQA={summon:g=>{const boss=g.spawnBoss("dragon_fly",g.player.x+200,g.player.y);Ec.dragon_fly.find(a=>Dh.get(a.run)==="chonchon").run(g,boss,{})},seed:sw,game:()=>W,finish:Pc,save:Ys,doc:Jc,meta:()=>Kt(se.id),token:()=>se.token};'}));await page.goto(url);await page.getByRole('button',{name:'我已有帳號',exact:true}).click();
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
    if(!run){console.log('ENTRY_FAILURE',JSON.stringify({api,runs,errors}));await page.screenshot({path:path.resolve(__dirname,'../var/loot-entry-failure.png')})}
    assert.ok(run,'The departure UI did not send its run request');
    const reply=await run.json();assert.equal(run.status(),200,JSON.stringify({error:reply.error,api,runs}));
    await page.locator('#hud').waitFor({state:'visible',timeout:20000});
    await page.waitForFunction(()=>{const text=document.getElementById('timer')?.textContent;return text&&Number(text.split(':').at(-1))>=2},{},{timeout:20000});
    await page.evaluate(async()=>{window.lootQA=(await import('/build/main-B5fPZH1M.js')).lootQA});
    const loginToken=(await registered.json()).token;
    const snapshot=async()=>{const r=await page.request.get(new URL('/api/save',url).href,{headers:{'x-session':loginToken}});assert.equal(r.status(),200);return r.json()};
    const before=await snapshot();
    const mode=process.argv[2]||'grant';assert.ok(['grant','reject'].includes(mode));
    if(mode==='reject')await page.route('**/api/op',async route=>{const body=route.request().postDataJSON();if(body.op==='loot'){body.kills.kraken_leg=1;return route.continue({postData:JSON.stringify(body)})}return route.continue()});
    const battle=await page.evaluate(()=>{
      const g=lootQA.game();g.state='paused';g.player.dead=false;g.hp=g.stats.maxHp;g.time=5;lootQA.seed(12345);
      for(let i=0;i<3;i++){
        for(let j=0;j<100;j++){const e=g.spawnEnemy('poring',1,false,{x:g.player.x+100,y:g.player.y});if(e)g.killEnemy(e)}
        for(const id of ['eclipse','toad','dragon_fly','vocal','mastering']){const e=g.spawnBoss(id,g.player.x+200,g.player.y);if(e)g.killEnemy(e)}
      }
      // Execute the shipped dragon fly ability, then kill its real summons.
      lootQA.summon(g);for(const e of g.enemies)if(e.def.id==='chonchon'&&!e.killed)g.killEnemy(e);
      return {kills:Object.fromEntries(g.killsBy),drops:g.dropsOut()};
    });
    assert.equal(battle.kills.chonchon,6);assert.ok(Object.values(battle.drops).some(v=>v[0]>0),'Seeded original rate must produce gear');
    const settled=page.waitForResponse(r=>r.url().endsWith('/api/op')&&r.request().postDataJSON()?.op==='loot',{timeout:15000});
    await page.evaluate(()=>lootQA.finish(true));const response=await settled;const receipt=await response.json();
    if(mode==='reject'){
      assert.equal(response.status(),400);await page.waitForFunction(()=>document.getElementById('go-server-loot')?.textContent.includes('戰利品結算未完成'));
      assert.ok(!(await page.locator('#go-server-loot').innerText()).includes('這次什麼都沒掉落'));
      assert.deepEqual(JSON.parse((await snapshot()).doc['account.v1']),JSON.parse(before.doc['account.v1']));
    }else{
      assert.equal(response.status(),200,JSON.stringify({error:receipt.error}));assert.ok(receipt.granted.gear.length>0);
      await page.locator('#go-server-loot img').first().waitFor();
      assert.equal(await page.locator('#go-server-loot img').count(),receipt.granted.gear.length+receipt.granted.cards.length+receipt.granted.eggs.length);
      const after=await snapshot();const inventory=JSON.parse(after.doc['account.v1']).inventory;
      for(const item of receipt.granted.gear)assert.deepEqual(inventory.find(g=>g.uid===item.uid),item);
      await page.evaluate(()=>lootQA.save());
      const replay=await page.request.post(new URL('/api/op',url).href,{headers:{'x-session':loginToken},data:response.request().postDataJSON()});
      assert.equal(replay.status(),200);assert.equal((await replay.json()).again,true);assert.deepEqual((await snapshot()).doc,after.doc);
      assert.equal((await page.request.post(new URL('/api/logout',url).href,{headers:{'x-session':loginToken},data:{}})).status(),200);
      const login=await page.request.post(new URL('/api/login',url).href,{data:{name,password}});assert.equal(login.status(),200);assert.deepEqual((await login.json()).doc,after.doc);
    }
    await page.screenshot({path:path.resolve(__dirname,'../var/loot-'+mode+'.png')});
    assert.equal(errors.length,0);
    console.log('PASS',JSON.stringify({mode,actualSummons:battle.kills.chonchon,drops:battle.drops,status:response.status(),gear:receipt.granted?.gear.length??0,pageErrors:errors.length}));
  }finally{await browser.close()}
})().catch(e=>{console.error(e.stack);process.exit(1)});
