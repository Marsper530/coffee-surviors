// Rendering adapters for running the preserved deterministic simulation in Node.
// Collision, movement, skill, enemy, wave and reward code remain the original code.
//
// The server has no GPU and no browser, so the 3D world is a stand-in.  The
// rules read values back from it (a ground sprite's size, a zone decal's
// progress, a beam's position), so every call has to answer like the real
// object.  The old Proxy answered every unknown member with a function,
// which turned `world3d.scene.add` into "not a function" and left
// `groundSprite()` undefined, so the first buff aura of a tower run threw
// and the run was recorded as an error.
class NativeWorldObject {
  constructor(){
    this.x=0;this.y=0;this.size=64;this.sizeY=NaN;this.rotation=0;this.alpha=1;
    this.tint=16777215;this.visible=true;this.disposed=false;this.progress=0;this.flash=0;
    this.w=64;this.h=64;this.anchor={x:0,y:0};this.lift=0;this.upright=true;
  }
  place(){}
  setTint(){}
  set(){}
  setW(){}
  dispose(){this.disposed=true;}
  free(){}
}
class NativeWorld {
  constructor(map){
    this.map=map;
    this.scene={children:[],add(){},remove(){}};
    this.renderer={setClearColor(){},canvas:null,resolution:1,getPixelRatio:()=>1,domElement:{height:720,width:1280}};
    this.perspective={fov:60,aspect:1280/720,near:.1,far:1000};
    this.atmos={
      envTint:{value:{x:1,y:1,z:1,set(){}}},
      fogColor:{value:{x:0,y:0,z:0,set(){}}},
      edgeFog:{value:{set(){}}},
      fogAmount:{value:0},playerLight:{value:0},lightRadius:{value:0},
      lightBoost:{value:0},atmosTime:{value:0},fireLights:{value:[]},
    };
    this.viewReach=1000;this.loading=false;
  }
  destroy(){}
  heightAt(){return 0;}
  project(){return {x:0,y:0};}
  scaleAt(){return 1;}
  spriteLift(){return 0;}
  groundSquashAt(){return 1;}
  pickGround(){return null;}
  setView(){}
  render(){}
  dispose(){}
  whenReady(){return Promise.resolve();}
  update(){}
  requestShot(){}
  setGroundTheme(){}
  setArenaTheme(){}
  setGroundLight(){}
  useRswGroundLight(){}
  setBeam(){}
  removeBeam(){}
  addBeam(){return new NativeWorldObject();}
  addGroundSprite(){return new NativeWorldObject();}
  addZone(){return new NativeWorldObject();}
  add3D(){return new NativeWorldObject();}
  addWave(){return new NativeWorldObject();}
  addFireWave(){return new NativeWorldObject();}
  addFirePatch(){return new NativeWorldObject();}
  addFireball(){return new NativeWorldObject();}
  addCylinder(){return new NativeWorldObject();}
}
class NativeAvatar {
  constructor(def){
    this.def=def;this.view=new be;this.x=0;this.y=0;this.facingX=0;this.facingY=1;
    this.moving=false;this.castLock=0;this.hurtFlash=0;this.dead=false;this.sitting=false;this.rushLeft=0;
    this.sprite=new Proxy({},{get:(o,k)=>o[k]??(()=>{})});
  }
  cast(){this.castLock=350;}
  attack(){this.castLock=350;}
  pose(){this.castLock=350;}
  rush(duration){if(!this.dead){this.castLock=duration;this.rushLeft=duration;}}
  update(dt,x,y){
    if(this.dead)return;
    this.moving=x!==0||y!==0;
    if(this.moving){this.sitting=false;this.facingX=x;this.facingY=y;}
    this.rushLeft=Math.max(0,this.rushLeft-dt*1000);
    this.castLock=Math.max(0,this.castLock-dt*1000);this.hurtFlash=Math.max(0,this.hurtFlash-dt*1000);
    this.view.position.set(this.x,this.y);this.view.zIndex=this.y;
  }
  die(){this.dead=true;}
  revive(){this.dead=false;this.castLock=0;}
}
export function nativeTower(doc,cid,seed,map,wave=1,sheets={}){
  ng(1);Fu(doc);
  const char=it(cid);if(!char)throw new Error('missing');
  const texture=Mn.EMPTY;
  const cache=new Map;
  re.sheet=key=>{
    if(cache.has(key))return cache.get(key);
    const data=sheets[key],actions={};
    if(data)for(const [name,action] of Object.entries(data.actions))actions[name]={...action,delay:Math.max(30,action.delay),dirs:action.dirs.map(dir=>dir.map(()=>texture))};
    const fallback={delay:100,dirs:Array.from({length:8},()=>Array(128).fill(texture)),sounds:{}};
    const sheet={textures:[texture],frames:data?.frames??[],action:name=>actions[name]??actions.idle??fallback};cache.set(key,sheet);re.sheets.set(key,sheet);return sheet;
  };
  re.sheetInfo=re.sheet;re.loadSheets=async()=>{};
  // Only the sprites are emptied here: the tower serves its sheets from the
  // caller, but the rules still read the names of the items out of the
  // manifest, so the manifest of the build is kept.
  re.manifest={...re.manifest,sprites:{}};
  re.maps.set('endless',map);
  Is.prototype.setStageMood=()=>{};
  const app={stage:new be,canvas:document.createElement('canvas'),ticker:{add(){},remove(){}},screen:{width:1280,height:720}};
  const events=new Proxy({},{get:()=>()=>{}});
  const game=e9(app,{},events,{char,seed,wave},events);
  return game;
}
export function nativeTowerClaim(game){return Og(game.endless);}
export function nativeTowerInfo(doc,cid){
  ng(1);Fu(doc);const char=it(cid);if(!char)throw new Error('missing');
  return {char,progress:Xn(char),max:Uc(char),eligible:Au(char),verified:{level:char.level,jobLevel:char.jobLevel,mvps:char.mvpsDefeated??[],promotion:char.promotion??null}};
}
export function nativeTowerFinish(game,doc,cid){
  ng(1);Fu(doc);const char=it(cid),claim=Og(game.endless),progress=Xn(char);
  progress.best=Math.max(progress.best,claim.bestWave);progress.reached=Math.max(progress.reached,claim.bestWave+1);
  progress.earned+=claim.points;char.endless=progress;
  for(const loot of game.runLoot)char.inventory.push({...Eh(loot.id,tg(loot.id,loot.quality)),quality:loot.quality,affixes:loot.affixes,ilvl:loot.ilvl,tier:loot.tier,isNew:true});
  for(const card of game.runCards)char.cards[card]=(char.cards[card]??0)+1;
  io(char);return {doc:Wc(),progress,claim};
}
