// Runs only in the server-side Node process, using the preserved build's rules.
export function nativeRunMonsterPool(stageId) {
  const stage=St[stageId];if(!stage)throw new Error('bad');
  const pool=new Set([...stage.waves.flatMap(w=>w.pool),...stage.bosses.map(b=>b.id)]);
  // The rare boss of a stage is in neither the waves nor the boss list:
  // the client adds it to the script of the run when the incense makes it
  // appear, it is fought like any other boss and its kill is reported like
  // any other monster.  The server has to know it, or the settlement of
  // that run is refused for naming a monster the stage cannot produce.
  if(stage.rare?.id)pool.add(stage.rare.id);
  // Summon targets are registered by the original skill constructors (Kt/Lg).
  // Iterate the closure so summons that summon other monsters are also covered.
  for(const mob of pool) {
    // An egg hatches into another monster, and that name is only written
    // in the monster table of the build.
    const hatch=Xe[mob]?.hatch?.id;
    if(hatch)pool.add(hatch);
    for(const action of [...Sc[mob]??[],...WF[mob]??[],...w1[mob]??[]]) {
    const targets=_h.get(action.run);
    for(const target of Array.isArray(targets)?targets:targets?[targets]:[]) {
      if(!Xe[target])throw new Error('bad');
      pool.add(target);
    }
    // A summon can also name what it brings into the world from inside the
    // action itself: the Argiope egg sac hatches into a spider, and that
    // name appears nowhere but in the body of the action.  The client
    // reports the kill of that spider like any other, so the server has to
    // accept it: the name is read out of the original function, so the
    // list cannot drift away from the build it comes with.
    const body=String(action.run);
    for(const [,name] of body.matchAll(/\.(?:summon|spawnMinion)\(\s*"([a-z_0-9]+)"/g)) {
      if(!Xe[name])throw new Error('bad');
      pool.add(name);
    }
    }
  }
  return pool;
}
// The discovery a character's gear is rolled with.
//
// The client puts the discovery of its own stats into the quality store
// before it rolls a drop, and the server never did: it rolled every
// quality with a discovery of zero, so the stat was worth nothing on the
// server and the relic odds of a tier 3 run were the fixed 1% / 2% / 3%
// no matter what the character carried.
//
// The value is read from the save the server owns -- the gear, the
// talents and the pet of the character -- and never from the number the
// client reports, which a client could set to anything.  The run-time
// part of the discovery (potions, blessings, in-run cards) is not known
// to the server, so the server settles with the discovery of the
// character; that is the part the client cannot fake.
//
// No cap is applied here: the client rolls the quality with the discovery
// of its own stats, uncapped, and the server has to roll it the same way
// or the odds the client shows are not the odds the player gets.  (The
// engine's own 300 % cap belongs to the seeded jewel roll, not to the
// quality roll.)
//
// The store is the one the quality roll reads -- the setter the client
// calls and the roller both live in the quality store -- and the server
// writes it again for every settlement, so a settlement never inherits
// the discovery of another character.
function nativeDiscoveryStat(character){
  const stats=F5(character);
  const value=stats&&stats.discovery;
  if(typeof value!=='number'||!Number.isFinite(value)||value<=0)return 0;
  return value;
}

// The tier-3 loot of the official client.
//
// The client settles a tier-3 run with every gear it drops as a Relic:
// the quality roll of the build returns the top quality outright when
// the "tier 3 loot" flag is set (`if(o)return cm.length-1`), so there
// is no roll at all -- the piece is a Relic, always.
//
// Two things were wrong here:
//
//   * the flag was always false, so a tier-3 run dropped ordinary
//     gear instead of Relics, and the tier-3 stages were worthless;
//   * the third argument of the roll is the *number of tier-3
//     conditions* the run was played with (`Cu(difficulty)`, 0 to 4),
//     but the client sends a *bitmask* of those conditions (`kN`,
//     0 to 15).  The bitmask was handed over as if it were the count,
//     so a run with all four conditions asked for a count of 15 and
//     the relic odds were rolled with the wrong weight.
//
// The bitmask is turned back into a count here, exactly the way the
// client counts its own conditions: one bit per condition.
function nativeTier3Conditions(mask){
  let count=0;
  for(let bit=0;bit<4;bit++)if(mask&(1<<bit))count++;
  return count;
}

// The tier-3 loot flag of a run: a stage of tier 3 or more, and not
// the endless tower.  The stage tier is read from the build itself, so
// the server cannot be told that a tier-1 stage is a tier-3 one.
function nativeTier3Loot(stage){
  if(!stage||stage==='endless')return false;
  return xn(stage)>=Oi;
}

// The piece of gear a drop carries.
//
// The build rolls the piece with the seeded scroll of the run, so the
// server does the same: the roll is a pure function of the seed, the
// monster and the index of the drop, and every run of every account
// stops sharing one quality sequence.
//
// Without a seed the scroll falls back to the plain generator, the way
// the build does when the client rolls the drops itself.
function nativeGearPick(run,mob,index,pool,boss){
  const weights=pool.map(x=>sy(x.id,x.rate,boss));
  const total=weights.reduce((p,v)=>p+v,0);
  if(!(total>0))return null;
  const seed=run&&typeof run.seed==='number'&&Number.isInteger(run.seed)&&run.seed>0?run.seed:null;
  if(seed===null){
    let roll=Math.random()*total,at=0;
    while(at<weights.length-1&&(roll-=weights[at])>=0)at++;
    return pool[at].id;
  }
  // The build writes the pool as a list of [piece, weight] pairs.
  const picked=bP(rr(seed,mob,index,2),pool.map(x=>[x.id,sy(x.id,x.rate,boss)]));
  return picked??null;
}
export function nativeSecondJobLoadout(doc,id) {
  ng(1);Fu(doc);
  const c=js().find(c=>c.id===id);if(!c)throw new Error('missing');
  const loadout=hg(c);
  return {job:c.job,classId:Bc(c).id,rank:Bc(c).rank,learned:loadout.learned,starts:loadout.starts,jobLevel:c.jobLevel,castle:Km(c,We.findIndex(s=>s.id==='prt_castle'),1e6)};
}
export function nativeSecondJobCastleSettlement(doc,id,job) {
  ng(1);Fu(doc);const c=js().find(c=>c.id===id);
  if(!Ew(c,job)||c.job!==Ie(job).base)throw new Error('bad');
  const result=qw(c,{stage:'prt_castle',win:true,mvps:['high_orc'],time:90,kills:1,level:1,baseExp:0,jobExp:100,loot:[],cards:[],eggs:[]});
  return {doc:Wc(),result};
}
export function nativeTransaction(doc, b, run=null) {
  if(b.op==='projectionNormalize') {
    ng(1);Fu(doc);js();const normalized=Wc(),next={...doc};
    const canonical=v=>Array.isArray(v)?v.map(canonical):v&&typeof v==='object'?Object.fromEntries(Object.keys(v).sort().map(k=>[k,canonical(v[k])])):v;
    for(const key of ['account.v1','characters.v1'])if(normalized[key]!==undefined&&JSON.stringify(canonical(JSON.parse(doc[key]??(key==='account.v1'?'{}':'[]'))))!==JSON.stringify(canonical(JSON.parse(normalized[key]))))next[key]=normalized[key];
    return {doc:next,projectionVersion:1};
  }
  if(b.op==='storyOffers') {
    ng(1);Fu(doc);const character=it(b.char),stage=St[b.stage];
    if(!character||!stage?.story)throw new Error('bad');
    if(stage.storyOnly&&Ie(character.job).rank<2&&character.jobLevel<50)throw new Error('bad');
    if(b.skip&&!A3(b.char,b.stage))throw new Error('bad');
    // Match q3's signed-in player projection: story gear starts unidentified.
    return {version:1,offers:q3(character,b.stage).map(item=>({...item,affixes:[],unid:true}))};
  }
  if(b.op==='storyValidate') {
    const fail=()=>{throw new Error('bad')};
    const canonical=value=>Array.isArray(value)?value.map(canonical):value&&typeof value==='object'?Object.fromEntries(Object.keys(value).sort().map(key=>[key,canonical(value[key])])):value;
    const same=(a,c)=>JSON.stringify(canonical(a))===JSON.stringify(canonical(c));
    const oldChars=JSON.parse(doc['characters.v1']??'[]'),nextChars=JSON.parse(b.next['characters.v1']??'[]');
    const old=oldChars.find(c=>c.id===b.char),next=nextChars.find(c=>c.id===b.char),stage=St[b.stage];
    if(!old||!next||!stage?.story||b.offer?.version!==1||!Array.isArray(b.offer.offers))fail();
    const account=JSON.parse(b.next['account.v1']??'{}'),oldUids=new Set(JSON.parse(doc['account.v1']??'{}').inventory?.map(i=>i.uid)??[]);
    const oldIds=new Set(oldChars.map(c=>c.id));
    const added=(account.inventory??[]).filter(i=>!oldUids.has(i.uid)&&!(Ae[i.itemId]?.starter&&i.owner&&!oldIds.has(i.owner)));
    const won=!(old.stagesCleared??[]).includes(b.stage)&&(next.stagesCleared??[]).includes(b.stage);
    const expected=won&&b.offer.offers.length?1:0;
    if(added.length!==expected||added.length&&b.consumed)fail();
    const beforeRecord=old.record??{},afterRecord=next.record??{};
    const duration=(afterRecord.totalTime??0)-(beforeRecord.totalTime??0),kills=(afterRecord.totalKills??0)-(beforeRecord.totalKills??0);
    if(!Number.isFinite(b.elapsed)||b.elapsed<0||!Number.isSafeInteger(duration)||duration<0||duration>b.elapsed+8||!Number.isSafeInteger(kills)||kills<0||kills>Math.max(60,b.elapsed*90))fail();
    if(won&&((afterRecord.runs??0)-(beforeRecord.runs??0)!==(b.skip?0:1)||(afterRecord.wins??0)-(beforeRecord.wins??0)!==(b.skip?0:1)))fail();
    if(won&&!b.skip&&(duration<1||kills<1))fail();
    if(b.skip&&duration!==0)fail();
    const items=[];
    for(const item of added) {
      const offered=b.offer.offers.find(candidate=>candidate.id===item.itemId);if(!offered)fail();
      if(typeof item.uid!=='string'||!/^[a-zA-Z0-9_-]{1,80}$/.test(item.uid))fail();
      const fields=new Set(['uid','itemId','cards','quality','affixes','ilvl','tier','isNew','safe','unid']);
      if(Object.keys(item).some(key=>!fields.has(key)))fail();
      for(const field of ['isNew','safe'])if(Object.hasOwn(item,field)&&typeof item[field]!=='boolean')fail();
      const authoritative={...Eh(offered.id,tg(offered.id,offered.quality)),uid:item.uid,quality:offered.quality,affixes:offered.affixes,ilvl:offered.ilvl,tier:offered.tier,...offered.unid?{unid:true}:{},...Object.hasOwn(item,'isNew')?{isNew:item.isNew}:{},...Object.hasOwn(item,'safe')?{safe:item.safe}:{}};
      // Old clients generated their own random affixes before this protocol.
      // Preserve the selected item/uid, replace its attributes from the server.
      if(!b.offer.legacy&&!same(item,authoritative))fail();
      items.push(authoritative);
    }
    const result=structuredClone(b.next);
    if(items.length){const byUid=new Map(items.map(item=>[item.uid,item]));account.inventory=account.inventory.map(item=>byUid.get(item.uid)??item);result['account.v1']=JSON.stringify(account);}
    return {doc:result,items,storyGrantsVersion:1};
  }
  if(b.op==='secondJobsMigrate') {
    const next=structuredClone(doc),chars=JSON.parse(next['characters.v1']??'[]'),changed=[];
    for(const c of chars)if(localActivateSecond(c))changed.push(c.id);
    if(changed.length)next['characters.v1']=JSON.stringify(chars);
    return {doc:next,changed};
  }
  if(b.op==='secondJobsValidate') {
    const before=new Map(JSON.parse(doc['characters.v1']??'[]').map(c=>[c.id,c]));
    const canonical=v=>v&&typeof v==='object'&&!Array.isArray(v)?Object.fromEntries(Object.keys(v).sort().map(k=>[k,canonical(v[k])])):Array.isArray(v)?v.map(canonical):v;
    const same=(a,b)=>JSON.stringify(canonical(a))===JSON.stringify(canonical(b));
    // Every refusal names the field that caused it, so a run the server
    // turned down can be traced instead of guessed at.  The player still
    // only ever sees "bad": the reason is written to the server log.
    let field='character.inventory';
    const fail=(reason=field)=>{throw new Error('bad|'+reason)};
    // Generic starter armor has no jobs restriction. The authority for grants is
    // the shipped per-class starter list, not a client-supplied item or owner.
    const oldInventory=JSON.parse(doc['account.v1']??'{}').inventory??[];
    const nextInventory=JSON.parse(b.next['account.v1']??'{}').inventory??[];
    const oldUids=new Set(oldInventory.map(item=>item.uid));
    const storyGrants=new Map((b.storyItems??[]).map(item=>[item.uid,item]));
    const grants=new Map();
    for(const c of JSON.parse(b.next['characters.v1']??'[]'))if(!before.has(c.id)){
      const remaining=new Map();
      for(const id of Du[c.job]??[])remaining.set(id,(remaining.get(id)??0)+1);
      for(const item of oldInventory)if(item.owner===c.id&&remaining.has(item.itemId))remaining.set(item.itemId,Math.max(0,remaining.get(item.itemId)-1));
      grants.set(c.id,remaining);
    }
    for(const item of nextInventory)if(!oldUids.has(item.uid)){
      if(storyGrants.has(item.uid)){if(!same(item,storyGrants.get(item.uid)))fail();continue;}
      const definition=Ae[item.itemId];
      const candidates=item.owner===undefined?[...grants.values()]:[grants.get(item.owner)].filter(Boolean);
      const allowance=candidates.find(remaining=>(remaining.get(item.itemId)??0)>0);
      if(!definition?.starter||!allowance)fail();
      if(!Array.isArray(item.cards)||item.cards.length!==(definition.cardSlots??0)||item.cards.some(card=>card!==null))fail();
      if((item.quality??0)!==0||(item.refine??0)!==0||![0,1].includes(item.tier??1)||(item.ilvl??1)!==1||!Array.isArray(item.affixes??[])||(item.affixes??[]).length)fail();
      const fields=new Set(['uid','itemId','cards','owner','quality','refine','tier','ilvl','affixes','isNew','safe']);
      if(Object.keys(item).some(key=>!fields.has(key)))fail();
      allowance.set(item.itemId,allowance.get(item.itemId)-1);
    }
    for(const c of JSON.parse(b.next['characters.v1']??'[]')) {
      field='character.job';
      const old=before.get(c.id),definition=Ie(c.job);
      if(definition.id!==c.job)fail();
      if(!old){if(definition.rank>=2||c.promotion||c.localSecondJob)fail();continue;}
      if((old.stagesCleared??[]).some(stage=>St[stage]?.story&&!(c.stagesCleared??[]).includes(stage)))fail();
      if(old.storyWeapon===true&&c.storyWeapon!==true||old.storyWeaponIds?.length&&!same(old.storyWeaponIds,c.storyWeaponIds))fail();
      if(c.job!==old.job) {
        const expected=structuredClone(old);
        if(!expected.promotion){
          if(!b.castle||definition.base!==old.job||!c.stagesCleared?.includes('prt_castle'))fail();
          expected.promotion=c.job;
        }
        if(!localActivateSecond(expected)||!same(c.localSecondJob,expected.localSecondJob)||c.job!==expected.job||c.jobLevel!==1||c.jobExp!==0||!same(c.talents,old.talents))fail();
      }else if(!same(c.localSecondJob,old.localSecondJob))fail();
      if(c.promotion!==old.promotion&&c.promotion)fail();
      if(definition.rank>=2) {
        if(c.promotion||!Number.isInteger(c.jobLevel)||c.jobLevel<1||c.jobLevel>Wi(c.job)||!Number.isFinite(c.jobExp)||c.jobExp<0)fail();
        if(c.job===old.job&&!b.growth&&(c.jobLevel!==old.jobLevel||c.jobExp!==old.jobExp)){field='character.growth';fail();}
        field='character.specialization';
        if(c.spec!==undefined&&(!Number.isInteger(c.spec)||c.spec<0||c.spec>2))fail();
        // Changing a selected specialization requires the paid authoritative op.
        if(old.spec!==undefined&&c.spec!==old.spec)fail();
        field='character.talents';
        for(const [id,rank] of Object.entries(c.talents??{})) {
          const t=It[id];
          if(!t||!ao(c.job).includes(t.job)||!Number.isInteger(rank)||rank<1||rank>t.maxRank||(t.job===c.job&&(c.spec===undefined||c.spec!==t.branch)))fail();
        }
        const baseTalents=talents=>Object.fromEntries(Object.entries(talents??{}).filter(([id])=>It[id]?.job!==c.job));
        // Captured first-job saves may contain legacy prerequisites that the
        // current build no longer accepts. Preserve unchanged inherited nodes;
        // validate all newly allocated second-job nodes under current rules.
        const dependencies=same(baseTalents(c.talents),baseTalents(old.talents))
          ?qL(Object.fromEntries(Object.entries(c.talents).filter(([id])=>It[id]?.job===c.job)))
          :qL(c.talents);
        if(PL(c.job,c.jobLevel,c.talents)||!dependencies)fail();
      }
    }
    return {ok:true,starterGrantsVersion:1};
  }
  ng(1);Fu(doc);
  const a=Pt(), chars=js();
  const fail=(code='bad')=>{throw new Error(code)};
  const integer=(v,min,max)=>Number.isInteger(v)&&v>=min&&v<=max?v:fail();
  const character=id=>chars.find(c=>c.id===id)||fail('missing');
  const item=uid=>a.inventory.find(x=>x.uid===uid)||fail('missing');
  const pay=amount=>{if(!Number.isSafeInteger(amount)||amount<0||a.kafra<amount)fail('missing');a.kafra-=amount;};
  let result={};
  switch(b.op){
    // The Gearscore of a character, computed by the original rule.
    //
    // The client never stores a Gearscore on the character: it computes
    // it from the equipped gear and the carried pet every time it draws
    // the panel (`hl(char)` in the 12-01 build, `ul(char)` in 11-30).
    // The server used to read `char.gs`, a field the save format does
    // not have, so every party panel showed `GS 0`.
    //
    // The number is asked of the engine because only the engine knows
    // what a piece of gear is worth for a given job, and the stage
    // unlock check compares a member's Gearscore against the stage's
    // `gsMin`, so the server has to use the very same number the client
    // shows.
    case 'gearScore': {
      const c=character(b.char);
      // The pet part reads the account's pet collection, which the
      // server owns; the loader puts it into the store the client
      // reads, so the engine sees the same collection the client does.
      result={gs:Math.floor(ul(c)),job:c.job,level:c.level??1,jobLevel:c.jobLevel??0};break;
    }
    case 'petAccessory': {
      if(typeof b.pet!=='string'||mb(b.pet))fail('missing');
      pay(Wn);if(!N_(b.pet))fail('missing');break;
    }
    case 'secondSpecReset': {
      const c=character(b.char);
      if(Ie(c.job).rank!==2||c.spec===undefined)fail('missing');
      pay(wb);
      for(const id of Object.keys(c.talents))if(It[id]?.job===c.job)delete c.talents[id];
      delete c.spec;io(c);break;
    }
    case 'towerInfo': {
      const c=character(b.char);result={progress:Xn(c),max:Uc(c),eligible:Au(c),verified:{level:c.level,jobLevel:c.jobLevel,mvps:c.mvpsDefeated??[],promotion:c.promotion??null}};break;
    }
    case 'towerUpgrade':case 'towerSkills':case 'towerReset': {
      const c=character(b.char);if(!Au(c))fail('missing');const p=Xn(c);
      if(b.op==='towerUpgrade'){
        const definition=jf.find(x=>x.id===b.id);if(!definition)fail();const level=p.ups[b.id]??0,cost=tS(definition,level);
        if(level>=mv(b.id)||Ep(p)<cost)fail('missing');p.ups[b.id]=level+1;p.spent+=cost;
      }else if(b.op==='towerSkills'){
        const loadout=hg(c),pool=zE(Bc(c).id,loadout.learned).map(x=>x.id),fixed=[...new Set(loadout.starts.map(x=>x.skill))];
        if(!Array.isArray(b.skills)||new Set(b.skills).size!==b.skills.length||b.skills.length+fixed.length>NE(Bc(c).rank)||b.skills.some(x=>!pool.includes(x)||fixed.includes(x)))fail();p.skills=b.skills;
      }else{pay(Cl);p.ups={};p.spent=0;}
      c.endless=p;io(c);result={progress:p};break;
    }
    case 'buy': {
      const ore=integer(b.ore,1,1000000),count=integer(b.count,1,100);
      if(!Object.hasOwn(cb,ore))fail();
      pay(cb[ore]*count);a.materials[ore]=(a.materials[ore]??0)+count;break;
    }
    case 'buyWeapon': {
      const c=character(b.char),id=integer(b.id,1,1000000),def=Ae[id];
      if(!def?.starter||def.slot!=='weapon'||!Ao(c,def))fail();
      pay(xl);a.inventory.push({...Eh(id,def.cardSlots),owner:c.id,isNew:true});break;
    }
    case 'refine': {
      const x=item(b.uid),type=Zd(Ae[x.itemId]);
      if(!type||(x.refine??0)>=zs)fail();
      const ore=db(type,(x.refine??0)+1);
      if(!(a.materials[ore]>0))fail('missing');
      if(--a.materials[ore]===0)delete a.materials[ore];
      const ok=__(x);result={ok};
      if(!ok){
        a.inventory=a.inventory.filter(y=>y.uid!==x.uid);
        for(const c of chars){for(const [slot,uid] of Object.entries(c.equipped))if(uid===x.uid)delete c.equipped[slot];io(c);}
      }
      break;
    }
    case 'sell': {
      if(!Array.isArray(b.uids)||!Array.isArray(b.cards)||b.uids.length>500||b.cards.length>500)fail();
      const selected=new Set(b.uids),equipped=Xm();let gained=0;
      if(selected.size!==b.uids.length)fail();
      for(const uid of selected){const x=item(uid);if(equipped.has(uid)||x.safe)fail('missing');}
      a.inventory=a.inventory.filter(x=>{
        if(!selected.has(x.uid))return true;
        gained+=Hd(x);for(const card of x.cards)if(card)a.cards[card]=(a.cards[card]??0)+1;
        return false;
      });
      const seen=new Set;
      for(const pair of b.cards){
        if(!Array.isArray(pair)||pair.length!==2||seen.has(pair[0]))fail();
        const id=integer(Number(pair[0]),1,1000000),count=integer(pair[1],1,1000000);seen.add(pair[0]);
        if((a.cards[id]??0)<count)fail('missing');
        gained+=Gd(id)*count;a.cards[id]-=count;if(!a.cards[id])delete a.cards[id];
      }
      a.kafra+=gained;result={gained};break;
    }
    case 'jcraft': {
      if(typeof b.spec!=='string'||!na(b.spec+'.0'))fail();
      if((a.dust??0)<Tr)fail('missing');pay(Ar);a.dust-=Tr;
      let n=Math.random()*M5.reduce((s,v)=>s+v,0),quality=0;
      while(quality<M5.length-1&&(n-=M5[quality])>=0)quality++;
      const key=b.spec+'.'+quality;if(!na(key))fail();
      a.jewels??={};a.jewels[key]=(a.jewels[key]??0)+1;result={key};break;
    }
    case 'jbreak': {
      if(!Array.isArray(b.jewels)||b.jewels.length>1000)fail();
      a.jewels??={};let dust=0;const seen=new Set;
      for(const [key,count] of b.jewels){const j=na(key);if(!j||seen.has(key))fail();seen.add(key);integer(count,1,1000000);if((a.jewels[key]??0)<count)fail('missing');dust+=Hl[j.quality]*count;a.jewels[key]-=count;if(!a.jewels[key])delete a.jewels[key];}
      a.dust=(a.dust??0)+dust;result={dust};break;
    }
    case 'jset':case 'junset': {
      const x=item(b.uid),def=Ae[x.itemId],holes=lb(x.tier,x.quality),hole=integer(b.hole,0,Math.max(0,holes-1));
      if(!holes||x.unid||x.owner||!def)fail();
      const slots=Array.from({length:holes},(_,i)=>x.jewels?.[i]??null);
      if(b.op==='jset'){
        const j=na(b.key);if(!j||!(a.jewels?.[b.key]>0)||l_[j.color]&&!l_[j.color].includes(def.slot))fail('missing');
        if(--a.jewels[b.key]===0)delete a.jewels[b.key];slots[hole]=b.key;
      }else{if(!slots[hole])fail('missing');slots[hole]=null;}
      x.jewels=slots;break;
    }
    case 'gacha': {
      const status=()=>({balls:Dc.map(id=>a.materials[id]??0),incense:a.materials[bu]??0});
      if(b.ball===undefined){result={gacha:status()};break;}
      character(b.char);const ball=integer(b.ball,0,2),count=integer(b.count??1,1,100),currency=Dc[ball];
      if((a.materials[currency]??0)<count)fail('missing');a.materials[currency]-=count;
      if(!a.materials[currency])delete a.materials[currency];
      const got=[],owned=Wv(),pool=ox(ball);
      for(let i=0;i<count;i++){
        if(Math.random()<.001){const card=tR[ball][Math.floor(Math.random()*tR[ball].length)];a.cards[card]=(a.cards[card]??0)+1;got.push({kind:'card',id:card});}
        else{
          const id=pool[Math.floor(Math.random()*pool.length)],dup=owned.has(id);
          if(dup)a.materials[vi[ball]]=(a.materials[vi[ball]]??0)+1;
          else owned.add(id);
          got.push({kind:'cosmetic',id,dup});
        }
      }
      const cosmetic=JSON.parse(Wc()['cosmetics.v1']??'{"owned":[],"worn":{}}');cosmetic.owned=[...owned];ds.setItem(xa('ro-survivors.cosmetics.v1'),JSON.stringify(cosmetic));
      result={...status(),frags:vi.map(id=>a.materials[id]??0),got};break;
    }
    case 'incense': {
      const ball=integer(b.ball,0,2),count=integer(b.count??1,1,100),cost=xb.incense[ball]*count,id=vi[ball];
      if((a.materials[id]??0)<cost)fail('missing');a.materials[id]-=cost;if(!a.materials[id])delete a.materials[id];
      a.materials[bu]=(a.materials[bu]??0)+count;result={incense:a.materials[bu],frags:vi.map(id=>a.materials[id]??0)};break;
    }
    // --- player trading ---------------------------------------------
    //
    // The trade window of the shipped client balances the two offers with
    // the merchant's own prices: a thing is worth 1.7x what the ore
    // merchant pays for it, a piece also counts its socketed cards, and a
    // Kafra point is worth 1.  Both numbers come from this engine so the
    // value the client shows is the value the server balances with.
    case 'tradeValue': {
      const uids=b.uids??[],cards=b.cards??[];
      if(!Array.isArray(uids)||!Array.isArray(cards))fail();
      const kafra=integer(b.kafra??0,0,100000000);
      let worth=0;const seen=new Set;
      for(const uid of uids){
        if(typeof uid!=='string'||!uid||seen.has(uid))fail();seen.add(uid);
        worth+=Hd(item(uid));
      }
      for(const pair of cards){
        if(!Array.isArray(pair)||pair.length!==2)fail();
        const id=integer(Number(pair[0]),1,1000000),count=integer(pair[1],1,1000000);
        worth+=Gd(id)*count;
      }
      result={value:Math.round(worth*1.7)+kafra};break;
    }
    // The exchange itself.  The server has already checked the offer
    // against the accounts it locked, but the engine checks it again: it
    // is the only place that knows what an account really holds.
    case 'tradeApply': {
      const give=b.give??{},get=b.get??{};
      if(!give||typeof give!=='object'||!get||typeof get!=='object')fail();
      const giveGear=give.gear??[],giveCards=give.cards??[],giveKafra=integer(give.kafra??0,0,100000000);
      const getGear=get.gear??[],getCards=get.cards??[],getKafra=integer(get.kafra??0,0,100000000);
      if(!Array.isArray(giveGear)||!Array.isArray(giveCards)||!Array.isArray(getGear)||!Array.isArray(getCards))fail();
      if(giveGear.length>50||getGear.length>50||giveCards.length>50||getCards.length>50)fail();
      for(const uid of giveGear){
        const index=a.inventory.findIndex(x=>x.uid===uid);
        if(index<0)fail('missing');
        a.inventory.splice(index,1);
      }
      for(const pair of giveCards){
        if(!Array.isArray(pair)||pair.length!==2)fail();
        const id=String(integer(Number(pair[0]),1,1000000)),count=integer(pair[1],1,1000000);
        if((a.cards[id]??0)<count)fail('missing');
        a.cards[id]-=count;if(!a.cards[id])delete a.cards[id];
      }
      if((a.kafra??0)<giveKafra)fail('missing');
      a.kafra=(a.kafra??0)-giveKafra;
      for(const item of getGear){
        if(!item||typeof item!=='object'||typeof item.uid!=='string'||!item.uid)fail();
        if(a.inventory.some(x=>x.uid===item.uid))fail('missing');
        a.inventory.push({...item});
      }
      for(const pair of getCards){
        if(!Array.isArray(pair)||pair.length!==2)fail();
        const id=String(integer(Number(pair[0]),1,1000000)),count=integer(pair[1],1,1000000);
        a.cards[id]=(a.cards[id]??0)+count;
      }
      a.kafra=(a.kafra??0)+getKafra;
      break;
    }

    case 'loot': {
      if(!run)fail();const stage=St[run.stage],c=character(run.character_id);
      // The quality of a drop is rolled with the discovery of the
      // character.  The store the quality roll reads is the same one the
      // client writes, so the server sets it before it rolls: without
      // this the discovery of the character never reaches the odds.
      kj(nativeDiscoveryStat(c));
      // The generator of the build starts from a fixed state every time
      // the module is loaded, and the server settles one run per
      // process, so without a seed of its own every run of every
      // account would roll the same quality sequence.  The seed of the
      // run re-seeds the generator, so the rolls belong to the run and
      // to nobody else.  The same run always settles the same way, and
      // two runs of the same stage do not.
      if(typeof run.seed==='number'&&Number.isInteger(run.seed)&&run.seed>0)sw(run.seed);
      const kills=b.kills??{},counts=b.dr??{},granted={gear:[],cards:[],eggs:[]};
      const pool=nativeRunMonsterPool(run.stage);
      // Every refusal names the field that caused it, so a run the server
      // turned down can be traced instead of guessed at.  The player still
      // only ever sees "bad": the reason is written to the server log.
      for(const [mob,count] of Object.entries(kills)){
        if(!pool.has(mob))fail('bad|loot.monster:'+mob);
        if(!Number.isSafeInteger(count)||count<0)fail('bad|loot.kills:'+mob);
      }
      // The Ms008 challenge gives no loot at all: the client says so in
      // its own dialog ("Sin botín ni EXP de personaje") and never
      // computes a drop for it, so the server never hands one out
      // either.  A settlement that carries drops is therefore not a
      // settlement the client could have made, and it is refused.
      if(stage.arena){
        if(Object.keys(counts).length)fail('bad|loot.arenaDrops');
        result={granted};break;
      }
      let normal=0,cards=0;
      const cap=run.cap;
      for(const [mob,values] of Object.entries(counts)){
        if(!Xe[mob])fail('bad|loot.drops:'+mob);
        if(!Array.isArray(values)||values.length!==2)fail('bad|loot.drops:'+mob);
        const n=integer(values[0],0,100),ncard=integer(values[1],0,100),k=integer(kills[mob]??0,0,100000);
        if(n>k*Math.max(1,Xe[mob].lootRolls??1))fail('bad|loot.rolls:'+mob);
        if(ncard>k)fail('bad|loot.cards:'+mob);
        const boss=!!Xe[mob].boss;
        if(boss){if(n>(cap.boss[Xe[mob].group??mob]??0))fail('bad|loot.bossCap:'+mob);}
        else normal+=n;
        cards+=ncard;
        const pool=(qi[mob]??[]).filter(x=>!Iu(x.id));
        for(let i=0;i<n;i++){
          if(!pool.length)fail('bad|loot.gear:'+mob);
          const id=nativeGearPick(run,mob,i,pool,boss);
          if(!id)fail('bad|loot.gear:'+mob);
          const quality=PE(Xe[mob].boss==='mvp'?Or:Xe[mob].boss==='mini'?ay:0,!!run.request.easy,nativeTier3Conditions(run.request.t3??0),nativeTier3Loot(run.stage));
          const tier=xn(run.stage),gear={...Eh(id,tg(id,quality)),quality,affixes:wh(quality,tier,id,c.job),ilvl:Mh(run.stage),tier,isNew:true};
          a.inventory.push(gear);granted.gear.push(gear);
        }
        const card=og[mob];if(ncard&&!card)fail('bad|loot.cardRule:'+mob);
        if(ncard){a.cards[card]=(a.cards[card]??0)+ncard;for(let i=0;i<ncard;i++)granted.cards.push(card);}
      }
      if(normal>cap.mob)fail('bad|loot.mobCap:'+normal+'>'+cap.mob);
      if(cards>cap.card)fail('bad|loot.cardCap:'+cards+'>'+cap.card);
      if(stage.season){
        granted.balls=[];const groups=new Set;
        for(const [mob,n] of Object.entries(kills))if(n>0&&ZI[mob]!==undefined){
          const group=Xe[mob]?.group;if(group&&groups.has(group))continue;if(group)groups.add(group);
          const ball=ZI[mob],count=group?1:n;a.materials[Dc[ball]]=(a.materials[Dc[ball]]??0)+count;
          for(let i=0;i<count;i++)granted.balls.push(ball);
        }
      }
      result={granted};break;
    }

    // Cooperative party runs settle their loot through the group ops
    // instead of the solo `loot` op: groupLoot only *computes* the drops
    // (nothing is written to the account), the shared pool is arbitrated by
    // the server, and groupClaim grants the won items.
    case 'groupLoot': {
      if(!run)fail();const stage=St[run.stage],c=character(run.character_id);
      // Same as the solo settlement: every member contributes with the
      // discovery of its own character, and the store is set again for
      // this member so a settlement never inherits the previous one.
      kj(nativeDiscoveryStat(c));
      // The seed of the run re-seeds the generator of the build, the
      // same way the solo settlement does, so a member never inherits
      // the rolls of the member before it.
      if(typeof run.seed==='number'&&Number.isInteger(run.seed)&&run.seed>0)sw(run.seed);
      const kills=b.kills??{},counts=b.dr??{},drops=[],balls=[];
      const pool=nativeRunMonsterPool(run.stage);
      // Every refusal names the field that caused it, exactly like the
      // solo settlement: a party run the server turned down is traced
      // from the log instead of guessed at.
      for(const [mob,count] of Object.entries(kills)){
        if(!pool.has(mob))fail('bad|loot.monster:'+mob);
        if(!Number.isSafeInteger(count)||count<0)fail('bad|loot.kills:'+mob);
      }
      // The Ms008 challenge gives no loot, exactly like the solo
      // settlement.  The official client never sends a party request for
      // the arena, so this branch is the backstop for a request that
      // claims one: the shared pool of an arena run stays empty.
      if(stage.arena){
        if(Object.keys(counts).length)fail('bad|loot.arenaDrops');
        result={drops,balls};break;
      }
      let normal=0,cards=0;
      const cap=run.cap;
      for(const [mob,values] of Object.entries(counts)){
        if(!Xe[mob])fail('bad|loot.drops:'+mob);
        if(!Array.isArray(values)||values.length!==2)fail('bad|loot.drops:'+mob);
        const n=integer(values[0],0,100),ncard=integer(values[1],0,100),k=integer(kills[mob]??0,0,100000);
        if(n>k*Math.max(1,Xe[mob].lootRolls??1))fail('bad|loot.rolls:'+mob);
        if(ncard>k)fail('bad|loot.cards:'+mob);
        const boss=!!Xe[mob].boss;
        if(boss){if(n>(cap.boss[Xe[mob].group??mob]??0))fail('bad|loot.bossCap:'+mob);}
        else normal+=n;
        cards+=ncard;
        const pool=(qi[mob]??[]).filter(x=>!Iu(x.id));
        for(let i=0;i<n;i++){
          if(!pool.length)fail('bad|loot.gear:'+mob);
          const id=nativeGearPick(run,mob,i,pool,boss);
          if(!id)fail('bad|loot.gear:'+mob);
          const quality=PE(Xe[mob].boss==='mvp'?Or:Xe[mob].boss==='mini'?ay:0,!!run.request.easy,nativeTier3Conditions(run.request.t3??0),nativeTier3Loot(run.stage));
          const tier=xn(run.stage),gear={...Eh(id,tg(id,quality)),quality,affixes:wh(quality,tier,id,c.job),ilvl:Mh(run.stage),tier,isNew:true};
          drops.push({kind:'gear',ref:id,quality,item:gear});
        }
        const card=og[mob];if(ncard&&!card)fail('bad|loot.cardRule:'+mob);
        if(ncard){for(let i=0;i<ncard;i++)drops.push({kind:'card',ref:card,quality:0});}
      }
      if(normal>cap.mob)fail('bad|loot.mobCap:'+normal+'>'+cap.mob);
      if(cards>cap.card)fail('bad|loot.cardCap:'+cards+'>'+cap.card);
      if(stage.season){
        // A party run never reaches the solo `loot` op, so the festival
        // balls are computed here and land on the member's account when
        // they claim their share.
        const groups=new Set;
        for(const [mob,n] of Object.entries(kills))if(n>0&&ZI[mob]!==undefined){
          const group=Xe[mob]?.group;if(group&&groups.has(group))continue;if(group)groups.add(group);
          const ball=ZI[mob],count=group?1:n;
          for(let i=0;i<count;i++)balls.push(ball);
        }
      }
      result={drops,balls};break;
    }

    case 'groupClaim': {
      if(!Array.isArray(b.drops))fail();
      const balls=b.balls??[];
      if(!Array.isArray(balls))fail();
      const granted={gear:[],cards:[],eggs:[],balls:[]};
      for(const drop of b.drops){
        if(!drop||typeof drop!=='object')fail();
        if(drop.kind==='gear'||drop.kind==='loot'){
          const item=drop.item;
          if(!item||typeof item!=='object'||typeof item.uid!=='string'||!item.uid)fail();
          // itemId is the numeric gear id in the save (e.g. 1202); only the
          // uid has to be a string, and it is what makes the grant idempotent.
          const itemId=item.itemId;
          if(typeof itemId!=='number'&&(typeof itemId!=='string'||!itemId))fail();
          if(a.inventory.some(x=>x&&x.uid===item.uid))continue;
          a.inventory.push(item);granted.gear.push(item);
        } else if(drop.kind==='card'){
          const card=drop.ref;
          if(!Number.isInteger(card)||card<=0)fail();
          a.cards[card]=(a.cards[card]??0)+1;granted.cards.push(card);
        }
      }
      for(const ball of balls){
        if(!Number.isInteger(ball)||ball<0||ball>=Dc.length)fail();
        const material=Dc[ball];
        a.materials[material]=(a.materials[material]??0)+1;
        granted.balls.push(ball);
      }
      result={granted};break;
    }
    default:fail('unsupported');
  }
  Yo(a);
  return {doc:Wc(),...result};
}
