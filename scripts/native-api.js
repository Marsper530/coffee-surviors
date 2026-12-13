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

// The number of tier-3 conditions a run is really played with.
//
// The client counts its own conditions only where they exist:
//
//   this.t3Loot = !this.endless && xn(this.stageId) >= Oi
//   this.t3n    = this.t3Loot ? Cu(this.difficulty) : 0
//
// (`setDifficulty` in the 12-01 build), and the easy mode drops all
// four of them on the way out (`Sn` unchecks every check when the
// easy mode is on).  A client that asked for four conditions on a
// tier-1 stage, or in the easy mode, would be asking for the
// legendary odds of a tier-3 run on a stage that never has them --
// and the requirement of the stage would grow with the ask.
function nativeTier3RunConditions(run){
  const request=(run&&run.request)||{};
  if(request.easy===true)return 0;
  if(!nativeTier3Loot(run&&run.stage))return 0;
  return nativeTier3Conditions(request.t3??0);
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

// The jewels of a run.
//
// The build drops an emerald every time a boss dies in a stage of tier
// 3 or more: the green jewel, whose stat and quality are rolled with
// the seeded scroll of the run, the very same scroll the gear is rolled
// with.  The client never holds the seed of the run -- the server keeps
// it -- so the client cannot roll the jewels itself, and the server
// rolls them here.
//
// The rules, as the build has them (`dropJewel` and `mysteryDrop` in
// the build):
//   * only a boss drops a jewel, and only in a stage of tier 3 or more
//     (`this.itemTier() >= L5`): the endless tower, the arena, the
//     festival and the story stages never do;
//   * the drop happens when the boss dies, and the number of jewels of
//     that death is the `lootRolls` of the boss;
//   * the index of a jewel is `(death - 1) * lootRolls + roll + 1`,
//     where the death is the number of deaths of that very monster;
//   * the stat and the quality of a jewel come from the seeded scroll,
//     so the same run always drops the same jewels;
//   * the quality is at least Rare for an MVP and at least Uncommon for
//     a mini boss, and it is rolled with the discovery of the
//     character, which the build caps at 300 %;
//   * the easy difficulty drops a jewel only a third of the time;
//   * the bosses of a group (the three kobolds, the three tarou) are
//     one fight: the build drops from the group only when the last of
//     its members dies -- while another member of the group is still
//     alive the build drops nothing from it -- and the drop belongs to
//     that last member, with its own name and its own `lootRolls`.
//
// The roll itself is the build's own: `jk` (the quality picker), `GS`
// (the weights of the qualities), `fw.g` (the stats a jewel can carry)
// and `rr` (the seeded scroll) are called the way the build calls
// them, so the server and the client roll the same jewel for the same
// seed.  The thresholds and the caps are copied out of the build,
// because they are plain numbers there and a number does not change
// its name from one release to the next.
const NATIVE_JEWEL_EASY=0.33;    // the easy difficulty's chance of a jewel (Kl)
const NATIVE_JEWEL_NORMAL=1;     // the normal difficulty's chance of a jewel (m_)
const NATIVE_JEWEL_DISCOVERY=3;  // the cap of the discovery (vP, 300 %)
const NATIVE_JEWEL_MVP=2;        // the lowest quality of an MVP's jewel (Fr)
const NATIVE_JEWEL_MINI=1;       // the lowest quality of a mini boss' jewel (iy)
const NATIVE_JEWEL_TIER=3;       // the tier a stage must have (L5)

// The jewels a run drops, as a map of jewel code to how many of it.
//
// The scroll of the run is the only source of the roll, so the same
// run always drops the same jewels and two runs never drop the same
// ones.  The kills come from the report of the client, but the rolls
// do not: a client cannot ask for a better jewel.
//
// Which boss died is not the client's word either.  The server knows
// the schedule of the stage: a boss that has not appeared yet cannot
// have died, and a boss that is not one of the bosses of the stage
// cannot have died at all.  Every boss of a stage appears once, so it
// dies once, and the jewels of that death are numbered from one.
//
// Which member of a group fell last is the report's word, but the
// report is checked against the group: the build drops from a group
// only when every member of it is dead, so a group that was only
// half killed drops nothing at all.
function nativeJewelDrops(run,kills,character,easy,seconds){
  const out={};
  const stage=St[run&&run.stage];
  if(!stage)return out;
  if(stage.arena||stage.season||stage.story)return out;
  if(xn(run.stage)<NATIVE_JEWEL_TIER)return out;  // the tier of the stage
  const seed=run&&typeof run.seed==='number'&&Number.isInteger(run.seed)&&run.seed>0?run.seed:null;
  if(seed===null)return out;       // without the seed there is no scroll
  // The build rounds the discovery to three decimals before it rolls a
  // jewel, so the server rounds it the same way: a discovery of 1.2345
  // is 1.235 for the jewel, and 1.2345 for the gear.
  const raw=Math.max(0,Math.min(NATIVE_JEWEL_DISCOVERY,nativeDiscoveryStat(character)));
  const discovery=Math.round(raw*1e3)/1e3;
  // The clock of the schedule is the server's own: the run started at a
  // moment the server wrote down, so a client cannot claim that a boss
  // has already appeared.  The seconds the client reports are only used
  // when the server has no clock of its own.
  const reported=typeof seconds==='number'&&Number.isFinite(seconds)?seconds:0;
  const elapsed=typeof run.elapsed==='number'&&Number.isFinite(run.elapsed)?run.elapsed:null;
  // The clock of the run runs faster when the run is played faster.
  //
  // The build advances the script clock by the real time times the
  // speed of the run: `W.advance(deltaMS/1000*qc)`, where `qc` is the
  // speed the player chose.  So the script time of a boss is the wall
  // clock times the speed.
  //
  // The speed of a run, though, is only ever asked for before the run
  // starts, and only for a stage below tier 3: the build sends
  // `speed:1` for a stage of tier 3 or more (`xn(s)>=Oi?1:...`),
  // hides the speed control for it, and forces its difficulty to
  // `pace:1`.  A stage of tier 3 is the only one that drops jewels, so
  // the jewels of a run are always settled on a run that was played at
  // the normal speed, and the script clock of that run *is* the wall
  // clock of it.
  //
  // The multiplication is kept anyway, because it is the rule of the
  // build and it costs nothing.
  const speed=Number.isInteger(run.request?.speed)&&run.request.speed>0?run.request.speed:1;
  // The client reports the time of its own script, which it could
  // inflate; the wall clock of the server is the ceiling of it.  A run
  // that reports a boss before the server's clock says it has appeared
  // gets no jewel from it.
  const time=elapsed===null?reported:Math.min(reported,elapsed*speed);
  // The bosses of the stage, and the rare boss of it: a boss that is
  // none of them never drops a jewel.
  const schedule=new Map;
  const members=new Map;   // group -> the bosses of this stage in it
  const note=(mob,when)=>{
    schedule.set(mob,when);
    const group=Xe[mob]?.group;
    if(!group)return;
    if(!members.has(group))members.set(group,[]);
    members.get(group).push(mob);
  };
  for(const boss of stage.bosses??[])if(boss&&boss.id)note(boss.id,boss.t??0);
  if(stage.rare?.id)note(stage.rare.id,stage.rare.t??0);

  // Which boss deaths carry a jewel.
  //
  // A group of bosses is one fight.  The build drops from the group
  // only when the last of its members dies: while another member of
  // the group is still alive, the build drops nothing from it.  So a
  // group whose members did not all die drops no jewel at all, and the
  // jewel that the group drops belongs to the member that fell last.
  //
  // The order of the report is the order of the first death of each
  // monster, so the last member of a group in that order is the one
  // that fell last.
  const winners=new Map;
  const lastOfGroup=new Map;
  for(const [mob,count] of Object.entries(kills??{})){
    if(!Number.isSafeInteger(count)||count<=0)continue;
    const def=Xe[mob];
    if(!def||!def.boss)continue;
    if(!schedule.has(mob))continue;      // not a boss of this stage
    const group=def.group;
    if(!group){winners.set(mob,count);continue;}
    // The whole group has to be dead for the group to drop anything.
    const inGroup=members.get(group)??[];
    if(!inGroup.every(m=>(kills[m]??0)>0))continue;
    lastOfGroup.set(group,mob);
  }
  for(const mob of lastOfGroup.values())winners.set(mob,kills[mob]??0);

  for(const [mob,count] of winners){
    const def=Xe[mob];
    // A boss that had not appeared yet cannot have died.  The second of
    // grace is for the clock of the server: it measures the run from
    // its own start, and the client measures its own script time, so
    // the two can be a fraction apart when a boss appears.
    const when=schedule.get(mob);
    if(when!==undefined&&time+1<when)continue;
    const rolls=Math.max(1,def.lootRolls??1);
    const minQuality=def.boss==='mvp'?NATIVE_JEWEL_MVP:def.boss==='mini'?NATIVE_JEWEL_MINI:0;
    // A boss of a stage appears once, so it dies once: the build
    // numbers the jewels of that death from one, and the scroll of a
    // second death would be a scroll of a fight that never happened.
    //
    // The build takes the number of deaths of that very monster out of
    // its own count (`killsBy`), which for a stage boss is always one.
    // The server does not take the client's word for it: a report that
    // claims more deaths of the boss than the stage allows is capped
    // here, so a client cannot ask for a second set of scrolls.
    const death=Math.min(1,count);
    for(let roll=0;roll<rolls;roll++){
      const index=(death-1)*rolls+roll+1;
      if(rr(seed,mob,index,4)>=(easy?NATIVE_JEWEL_EASY:NATIVE_JEWEL_NORMAL))continue;
      const stat=rr(seed,mob,index,5);
      const what=fw.g[Math.min(fw.g.length-1,Math.floor(stat*fw.g.length))];
      const quality=jk(rr(seed,mob,index,6),GS,minQuality,discovery,easy);
      const code=`g.${what}.${quality}`;
      if(!na(code))continue;
      out[code]=(out[code]??0)+1;
    }
  }
  return out;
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
    // The entry gate of a stage.
    //
    // The client checks the Gearscore of a character against the
    // `gsMin` of the stage before it lets the player in, and for a
    // stage of tier 3 or more it raises that requirement with the
    // number of tier-3 conditions the run asks for:
    //
    //   Eu(gsMin, count) = ceil(gsMin * (1 + 0.2 * count))
    //
    // (`Eu`, `Cu`, `Oi` and `zg` in the 12-01 build).  The count is the
    // number of the four tier-3 conditions (boss up, revenge, totem,
    // caster) the run is played with, not the bitmask the client
    // sends: `kN` turns the conditions into a bitmask on the way out
    // and `Cu` turns them back into a count on the way in.
    //
    // The server has to answer the same question with the same
    // numbers, because the client-side check is only a courtesy: a
    // client that asked the server directly could walk into a tier-3
    // stage with no gear at all and take a run of Relics out of it.
    // The Gearscore comes from the same rule the client shows
    // (`hl`, the character and its pet), so the number the server
    // refuses on is the number the player sees on the panel.
    case 'runGate': {
      const c=character(b.char);
      const mask=b.mask??0;
      if(!Number.isInteger(mask)||mask<0||mask>15)fail('bad');
      // The bitmask of the four conditions is turned back into a
      // count, the way the client counts its own conditions.  The easy
      // mode has none of them (`Sn` unchecks all four), so a run in the
      // easy mode is counted with zero conditions.
      const conditions=b.easy===true?0:nativeTier3Conditions(mask);
      // `zg` finds the stage of the build by id, or by the story the
      // stage belongs to.  A stage the build does not know (the endless
      // tower, the arena) has no requirement of its own.
      const stage=zg(b.stage);
      if(!stage){result={tier:0,gsMin:0,need:null,conditions,gs:ul(c),tier3:false};break;}
      const tier=xn(stage.id);
      // Only a stage of tier 3 or more has the raised requirement;
      // the other stages are gated on their plain `gsMin`.
      const need=tier>=Oi?Eu(stage.gsMin,conditions):stage.gsMin;
      // The Gearscore is the one the client compares against the
      // requirement (`L3` uses `hl(char)` without rounding), so the
      // number the server refuses on is the very same one.
      result={tier,gsMin:stage.gsMin,need,conditions,gs:ul(c),tier3:tier>=Oi};
      break;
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
      // The jewels of the run.  The client never holds the seed of the
      // run, so it cannot roll the jewels itself and the server rolls
      // them here, with the very same seed the gear was rolled with.
      // They are written into the account, which is where the Jeweler
      // keeps them, and they are reported back so the settlement can
      // show what the run dropped.
      const jewels=nativeJewelDrops(run,kills,c,!!run.request.easy,b.secs);
      a.jewels??={};
      for(const [code,count] of Object.entries(jewels))a.jewels[code]=(a.jewels[code]??0)+count;
      granted.jewels=jewels;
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
          const quality=PE(Xe[mob].boss==='mvp'?Or:Xe[mob].boss==='mini'?ay:0,!!run.request.easy,nativeTier3RunConditions(run),nativeTier3Loot(run.stage));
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
        result={drops,balls,jewels:{}};break;
      }
      // The jewels of the run, computed for this member alone: every
      // member of a party gets its own set of them, outside the
      // Need/Greed pool, because the official rule says that one drops
      // for each player of the group.
      const jewels=nativeJewelDrops(run,kills,c,!!run.request.easy,b.secs);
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
          const quality=PE(Xe[mob].boss==='mvp'?Or:Xe[mob].boss==='mini'?ay:0,!!run.request.easy,nativeTier3RunConditions(run),nativeTier3Loot(run.stage));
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
      result={drops,balls,jewels};break;
    }

    case 'groupClaim': {
      if(!Array.isArray(b.drops))fail();
      const balls=b.balls??[];
      if(!Array.isArray(balls))fail();
      // The jewels of a party run are not part of the shared pool: the
      // official rule gives one jewel to each player of the group,
      // outside the Need/Greed buttons, so they are granted to the
      // member that claims its share, on its own.
      const jewels=b.jewels??{};
      if(typeof jewels!=='object'||jewels===null||Array.isArray(jewels))fail();
      const granted={gear:[],cards:[],eggs:[],balls:[],jewels:{}};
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
      // The jewels go into the account's jewel bag, the one the
      // Jeweler works with.  The code is checked against the build's
      // own parser, so a code that names nothing cannot enter the bag.
      a.jewels??={};
      for(const [code,count] of Object.entries(jewels)){
        const parsed=na(code);
        if(!parsed||!Number.isSafeInteger(count)||count<=0||count>1000)fail();
        a.jewels[code]=(a.jewels[code]??0)+count;
        granted.jewels[code]=count;
      }
      result={granted};break;
    }
    default:fail('unsupported');
  }
  Yo(a);
  return {doc:Wc(),...result};
}
