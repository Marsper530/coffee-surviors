// Actual story reward/save builders against disposable HTTP and PostgreSQL.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const crypto=require('node:crypto');
const {execFileSync}=require('node:child_process');
const {chromium}=require('../var/qa/node_modules/playwright');
const root=path.resolve(__dirname,'..');
(async()=>{
  const url=process.env.COFFEE_UI_URL;
  assert.ok(url&&process.env.COFFEE_ISOLATED_TEST==='1');
  const stage=process.argv[2]||'prt_castle';assert.ok(['prt_castle','sunken_story'].includes(stage));
  const mode=process.argv[3]||'builder';assert.ok(['builder','play','retry','legacy'].includes(mode));const play=mode==='play';
  const fixture=structuredClone(JSON.parse(fs.readFileSync(path.join(root,'var/starter-projections.json'),'utf8'))[0].after);
  const chars=JSON.parse(fixture['characters.v1']);chars[0].level=70;chars[0].jobLevel=50;chars[0].stagesCleared=[];
  chars[0].record={bestTime:0,bestLevel:0,bestKills:0,totalKills:0,runs:0,wins:0,totalTime:0};
  fixture['characters.v1']=JSON.stringify(chars);
  const name='storyqa'+crypto.randomBytes(4).toString('hex'),password=crypto.randomBytes(16).toString('hex');
  const browser=await chromium.launch({channel:'chrome',headless:true});
  let phase='login';const deadline=setTimeout(()=>{process.exitCode=1;console.error('Story UI timeout phase='+phase);void browser.close()},90000);
  try{
    const page=await browser.newPage({viewport:{width:1280,height:960},locale:'zh-TW'});
    const errors=[];page.on('pageerror',e=>errors.push(e.message));
    page.on('request',r=>{if(r.url().endsWith('/api/save')&&r.method()==='PUT')fs.writeFileSync(path.join(root,'var/story-'+stage+'-save.json'),r.postData())});
    await page.route('**/build/main-B5fPZH1M.js',route=>route.fulfill({contentType:'text/javascript',body:fs.readFileSync(path.join(root,'client/build/main-B5fPZH1M.js'),'utf8')+
      '\nexport const storyQA={char:()=>js()[0],run:Z4,rewards:R3,settle:Rw,promote:Aw,chosen:Tw,save:Ys,wait:a1,pending:ih,meta:()=>Kt(se.id),doc:Jc,write:Uu,token:()=>se.token,start:Zi,game:()=>W,finish:Pc,closeStory:p8,end:hB,pauseAuto:()=>{Ty=Number.MAX_SAFE_INTEGER}};\n'}));
    const registered=await page.request.post(new URL('/api/register',url).href,{data:{name,password,doc:fixture}});assert.equal(registered.status(),200);
    await page.goto(url);await page.getByRole('button',{name:'我已有帳號',exact:true}).click();
    await page.locator('#sp-login [name=username]').fill(name);await page.locator('#sp-login [name=password]').fill(password);
    const logged=page.waitForResponse(r=>r.url().endsWith('/api/login'));
    await page.locator('#sp-login button[type=submit]').click();assert.equal((await logged).status(),200);
    await page.evaluate(async()=>window.storyQA=(await import('/build/main-B5fPZH1M.js')).storyQA);
    await page.waitForFunction(()=>storyQA.meta().sent.length>0);
    if(mode==='retry'||mode==='legacy')await page.evaluate(()=>storyQA.pauseAuto());
    let rewardCount;
    if(play){
      phase='assets';
      await page.waitForFunction(()=>{const b=document.getElementById('sp-play');return b&&!b.disabled&&!b.textContent.includes('載入')},{},{timeout:45000});
      phase='start';console.log('STORY_PHASE',phase);
      await page.evaluate(stage=>{window.storyStarted=storyQA.start(storyQA.char(),undefined,undefined,stage)},stage);
      await page.waitForFunction(()=>!!storyQA.game()?.story);
      await page.waitForFunction(()=>typeof storyQA.game()?.story?.sayDone==='function');
      phase='original-ending';console.log('STORY_PHASE',phase);
      await page.evaluate(stage=>{
        const g=storyQA.game();g.state='cutscene';g.time=1;g.player.dead=false;g.hp=g.stats.maxHp;
        const boss=g.spawnBoss(stage==='prt_castle'?'high_orc':'drake',g.player.x+100,g.player.y);if(boss)g.killEnemy(boss);
        // Accelerate to the original ending; it owns MVP flags, job selection,
        // reward selection, and storyWin. Do not fabricate a completed marker.
        window.storyEndingDone=false;window.storyEndingError=null;
        g.story.hush();
        g.story.ending().then(()=>window.storyEndingDone=true).catch(error=>window.storyEndingError=error.message);
      },stage);
      for(let i=0;i<400;i++){
        const state=await page.evaluate(()=>({over:storyQA.game()?.state==='over',error:window.storyEndingError}));
        assert.equal(state.error,null);if(state.over)break;
        if(await page.locator('#picker').isVisible()){
          await page.waitForTimeout(400+120*await page.locator('#pk-cards .pk-card').count());
          await page.screenshot({path:path.join(root,'var/story-'+stage+'-reward-picker.png')});
          await page.keyboard.press('1');await page.locator('#picker').waitFor({state:'hidden',timeout:5000});
        }else{
          await page.evaluate(()=>storyQA.game()?.story.update(5));
          if(await page.locator('#story .story-box').isVisible())await page.keyboard.press('Space');
          await page.waitForTimeout(25);
        }
      }
      assert.equal(await page.evaluate(()=>storyQA.game()?.state),'over','Original ending did not reach game over');
      rewardCount=await page.evaluate(()=>storyQA.game().storyLoot.length);
    }else{
      const started=await page.evaluate(stage=>storyQA.run(stage,false,1,0,storyQA.char().id,false),stage);assert.equal(started.ok,true);
      rewardCount=await page.evaluate(stage=>{
      const c=storyQA.char(),loot=storyQA.rewards(c,stage).slice(0,1);
      if(stage==='prt_castle')storyQA.promote(c,'knight');
      for(const item of loot)storyQA.chosen(c,item.id);
      storyQA.settle(c,{stage,win:true,time:1,level:1,kills:1,mvps:[stage==='prt_castle'?'high_orc':'drake'],loot,cards:[],eggs:[],baseExp:0,jobExp:0,killsBy:{[stage==='prt_castle'?'high_orc':'drake']:1}});
      return loot.length;
      },stage);
    }
    assert.equal(rewardCount,1);
    if(mode==='retry'||mode==='legacy'){
      phase=mode+'-fixture';
      const identity=await registered.json(),headers={'x-session':identity.token};
      const snapshot=async()=>{const r=await page.request.get(new URL('/api/save',url).href,{headers});assert.equal(r.status(),200);return r.json()};
      const before=await snapshot(),oldUids=new Set(JSON.parse(before.doc['account.v1']).inventory.map(item=>item.uid));
      if(mode==='legacy'){
        const container=process.env.COFFEE_QA_CONTAINER;assert.match(container||'',/^coffee-story-qa-[a-f0-9]{8}-web(-\d+)?$/);
        const run=await page.evaluate(()=>storyQA.meta().claim);
        execFileSync('docker',['exec',container,'python','-c',"import os,sys;from standalone import connect;assert os.environ.get('COFFEE_ISOLATED_TEST')=='1';con=connect();a=con.execute('SELECT name FROM localro.accounts WHERE id=%s',(int(sys.argv[1]),)).fetchone();assert a['name'].startswith('storyqa');con.execute('DELETE FROM localro.services WHERE account=%s AND key=%s',(int(sys.argv[1]),'story-offer:'+sys.argv[2]));con.commit()",String(identity.id),run]);
        await page.evaluate(old=>{const d=storyQA.doc(),a=JSON.parse(d['account.v1']);a.inventory.find(i=>!old.includes(i.uid)).affixes=[{legacy:'previous-client'}];d['account.v1']=JSON.stringify(a);storyQA.write(d)},[...oldUids]);
      }
      let first=true,release,entered;const gate=new Promise(resolve=>release=resolve),reached=new Promise(resolve=>entered=resolve),bodies=[];
      await page.route('**/api/save',async route=>{
        if(route.request().method()!=='PUT')return route.continue();bodies.push(route.request().postDataJSON());
        if(first){first=false;const response=await route.fetch(),data=await response.json();entered({status:response.status(),error:data.error});if(mode==='retry'&&response.status()===200)return route.abort('failed');await gate;return route.fulfill({response})}
        return route.continue();
      });
      phase=mode+'-save';const saving=page.evaluate(()=>storyQA.save());const observed=await reached;
      if(observed.status!==200){release();await saving;throw new Error('Story '+mode+' first save '+JSON.stringify(observed))}
      await page.evaluate(old=>{const d=storyQA.doc(),a=JSON.parse(d['account.v1']);const item=a.inventory.find(i=>!old.includes(i.uid));item.isNew=false;item.safe=true;d['account.v1']=JSON.stringify(a);d['run.v1.story-ui-edit']=JSON.stringify({preserved:true});storyQA.write(d)},[...oldUids]);
      if(mode==='legacy')release();await saving;
      if(mode==='retry')assert.equal(await page.evaluate(()=>storyQA.pending()),true);
      await page.evaluate(()=>storyQA.save());
      const after=await snapshot(),inventory=JSON.parse(after.doc['account.v1']).inventory;
      assert.equal(inventory.length,oldUids.size+1);assert.equal(after.rev,2);
      assert.equal(JSON.parse(after.doc['run.v1.story-ui-edit']).preserved,true);
      assert.equal(inventory.find(i=>!oldUids.has(i.uid)).isNew,false);assert.equal(inventory.find(i=>!oldUids.has(i.uid)).safe,true);
      assert.equal(await page.evaluate(()=>storyQA.pending()),false);
      if(mode==='retry')assert.deepEqual(bodies[1],bodies[0]);
      if(mode==='legacy')assert.deepEqual(inventory.find(i=>!oldUids.has(i.uid)).affixes,[]);
      assert.equal(errors.length,0);console.log('PASS: story '+mode+' confirmation, one grant, pending gate cleared, unrelated in-flight edit preserved');return;
    }
    phase='save';console.log('STORY_PHASE',phase);
    const saved=page.waitForResponse(r=>r.url().endsWith('/api/save')&&r.request().method()==='PUT');
    await page.evaluate(()=>storyQA.save());const response=await saved;
    const reply=await response.json();const pending=await page.evaluate(()=>storyQA.pending());
    console.log('STORY_SAVE',JSON.stringify({stage,status:response.status(),error:reply.error,pending}));
    assert.equal(response.status(),200,'Original story reward save was rejected');
    assert.equal(pending,false);assert.equal(await page.evaluate(()=>storyQA.wait(500)),true);
    if(mode==='builder'){
      await page.evaluate(stage=>storyQA.run(stage,false,1,0,storyQA.char().id,false),stage);
      const closed=page.waitForResponse(r=>r.url().endsWith('/api/save')&&r.request().method()==='PUT');
      await page.evaluate(async stage=>{storyQA.end(stage);await storyQA.save()},stage);
      assert.equal((await closed).status(),200,'An unchanged snapshot must still send its run claim');
      assert.equal(await page.evaluate(()=>storyQA.pending()),false);
    }
    if(play){
      await page.screenshot({path:path.join(root,'var/story-'+stage+'-completed.png')});
      console.log('STORY_BUTTONS',JSON.stringify(await page.locator('button:visible').allTextContents()));
      await page.getByRole('button',{name:/^(回到廣場|返回角色)$/}).click();
      // 12-01 shows a lobby picker and a channel prompt on the way back to the
      // character screen; both open asynchronously and cover the lobby prompt
      // button until they are dismissed, so wait for them to settle.
      const dismissDialogs=async()=>{
        let idle=0;
        for(let i=0;i<80;i++){
          const state=await page.evaluate(()=>{
            const d=document.getElementById('npc-dialog');
            if(!d||d.classList.contains('hidden'))return null;
            const btns=[...d.querySelectorAll('button')];
            const solo=btns.find(b=>/單人/.test(b.textContent||''));
            const later=btns.find(b=>(b.textContent||'').trim()==='現在不要');
            const pick=solo||later;
            const title=(document.getElementById('npc-name')||{}).textContent||'';
            if(pick){pick.click();return 'clicked:'+(pick.textContent||'').trim()}
            return 'unknown:'+title;
          });
          if(!state){idle++;if(idle>=8)return;await page.waitForTimeout(300);continue}
          idle=0;
          if(state.startsWith('unknown'))throw new Error('Unexpected blocking dialog '+state);
          await page.waitForTimeout(600);
        }
        throw new Error('Blocking dialog did not close');
      };
      await dismissDialogs();
      // 12-01: the plaza prompt always names the NEAREST npc, and Ms008 (the new
      // event npc) stands at the square's centre, so the expedition captain is
      // never offered. Stand next to the captain before talking to him.
      await page.waitForFunction(()=>{const l=window.__lobby;return !!(l&&l.npcs&&l.npcs.some(n=>n.id==='captain'))},{timeout:60000});
      await page.evaluate(()=>{const l=window.__lobby;const c=l.npcs.find(n=>n.id==='captain');l.player.x=c.x;l.player.y=c.y+60});
      await page.getByRole('button',{name:'與隊長交談 空格',exact:true}).waitFor({timeout:20000});
      await page.getByRole('button',{name:'與隊長交談 空格',exact:true}).click();

      await page.getByRole('button',{name:/普隆德拉原野/}).click();
      await page.getByRole('button',{name:'出發',exact:true}).click();await page.getByRole('button',{name:'前往野外',exact:true}).click();
      await page.locator('#hud').waitFor({state:'visible'});
      await page.waitForFunction(()=>{const t=document.getElementById('timer')?.textContent;return t&&Number(t.split(':').at(-1))>=2});
      await page.screenshot({path:path.join(root,'var/story-'+stage+'-next-stage.png')});
    }
    assert.equal(errors.length,0);
    console.log('PASS: original story reward, completion save and next-run saving gate');
  }finally{clearTimeout(deadline);await browser.close()}
})().catch(error=>{console.error(error.message);process.exit(1)});
