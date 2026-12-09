"""Apply explicit loopback-only deployment adaptations to the preserved build."""
from pathlib import Path
import re

ROOT=Path(__file__).resolve().parents[1]
client=ROOT/'client'
main=client/'build/main-BhDiOjbR.js'
source=(ROOT/'reference/main.js').read_text('utf8')
old='function Yc(){return ly===null&&(ly=o_.includes(i_(location.hostname))),ly}'
assert source.count(old)==1
# Loopback hosts plus this machine's Tailscale address, so the game can be
# reached from a phone on the tailnet without widening the check to any host.
source=source.replace(old,'function Yc(){return ["127.0.0.1","localhost","[::1]","100.122.233.2","chenmac-mini.tail600973.ts.net"].includes(location.hostname)||o_.includes(i_(location.hostname))}')
def patch_once(old,new):
    global source
    assert source.count(old)==1,old[:100]
    source=source.replace(old,new)
patch_once('function qI(a){const e=', 'function qI(a){a={...a};localActivateSecond(a);const e=')
patch_once('function io(a){const e=', 'function io(a){if((a.stagesCleared??[]).includes("prt_castle"))localActivateSecond(a);const e=')
patch_once('c=!s.jobLvMin||a.jobLevel>=s.jobLvMin', 'c=!s.jobLvMin||a.jobLevel>=s.jobLvMin||(s.id==="prt_castle"&&Ie(a.job).rank===2)')
patch_once('h=!!s.storyOnly&&(!!a.promotion||', 'h=!!s.storyOnly&&(!!localSecondJobId(a)||')
patch_once('a.flatMap(s=>s.promotion?[s.promotion]:[])', 'a.flatMap(s=>localSecondJobId(s)?[localSecondJobId(s)]:[])')
patch_once('a.filter(s=>s.record.runs>0).map(s=>s.job)', 'a.filter(s=>s.record.runs>0).map(s=>Ie(s.job).base??s.job)')
patch_once('...a.map(s=>s.jobLevel)', '...a.map(s=>Math.max(s.jobLevel,s.localSecondJob?.baseJobLevel??0))')
patch_once('jobLevelsGained:a.jobLevel-r', 'jobLevelsGained:Math.max(0,a.jobLevel-r)')
patch_once('talentPoints:rk(a.jobLevel)-rk(r)', 'talentPoints:Math.max(0,rk(a.jobLevel)-rk(r))')
patch_once('return t!=null&&t.promotion?Ta(Ie(t.promotion),t.look.gender):null', 'const job=t?.promotion??(this.g.classDef.rank===2?this.g.classDef.id:null);return job?Ta(Ie(job),t.look.gender):null')
patch_once('if(t.reward&&!a.promotion&&', 'if(t.reward&&!localSecondJobId(a)&&')
# The tower is deferred, but eligibility still recognizes an actual second job.
patch_once('function Au(a){return!!a.promotion}', 'function Au(a){return!!a.promotion||(Ie(a.job).rank??1)>=2}')
patch_once('()=>{var he;Y&&Lw(-Y);for(const ce of Object.keys(t.talents))((he=It[ce])==null?void 0:he.job)===t.job&&delete t.talents[ce];delete t.spec,n(),Oh={reset:_},H.ui("ef_blessing",.3),Ja()}',
           'async()=>{try{await localResetSpecialization(t);n(),Oh={reset:_},H.ui("ef_blessing",.3),Ja()}catch(error){Re(P,Zs(error),[{label:d("Cerrar")}])}}')
source+='\n'+(ROOT/'scripts/second-jobs.js').read_text('utf8')
prefix='async function et(a,e,t,s=!1){if(!Yc())throw new Error("host");'
assert source.count(prefix)==1
source=source.replace(prefix,prefix+'let localOperationKey=null;if((e==="op"||e.startsWith("endless/"))&&t&&!["loot","tick","runstate"].includes(t.op)&&["127.0.0.1","localhost"].includes(location.hostname)){const k="local-operation:"+e+":"+JSON.stringify(t);localOperationKey=k;let id=sessionStorage.getItem(k);if(!id){id=crypto.randomUUID();sessionStorage.setItem(k,id)}t={...t,wid:id};}')
reply='if(!o.ok)throw new Ot(o.status,i);return i}'
assert source.count(reply)==1
source=source.replace(reply,'if(localOperationKey&&(o.ok||o.status<500))sessionStorage.removeItem(localOperationKey);'+reply)
source+='\nexport const preservedRules={items:Ae,monsters:Xe,stages:St,story:We,prices:cb,weaponPrice:xl,drops:qi,cardDrops:og,petDrops:$n,qualities:Ue,gearCap:Nl(1)};export const preservationFunctions={refine:__.toString(),refineOre:db.toString(),dropRate:sy.toString(),quality:PE.toString(),affixes:wh.toString()};\n'
main.parent.mkdir(exist_ok=True)
main.write_text(source,'utf8')
start=source.rindex('$V().catch(')
end=source.index(';export{',start)
native=(source[:start]+'Promise.resolve()'+source[end:]).replace('from"./','from"./client/build/')
native+='\n'+(ROOT/'scripts/native-api.js').read_text('utf8')
native=native.replace('this.world3d=new OE(this.map,document.getElementById("stage"))','this.world3d=new NativeWorld(this.map)')
native=native.replace('this.ambient=new LT(this.map),this.mapEffects=new hN(this.map)','this.ambient=new NativeWorld(this.map),this.mapEffects=new NativeWorld(this.map)')
native=native.replace('this.player=new Hu(t,s)','this.player=new NativeAvatar(t,s)')
native+='\n'+(ROOT/'scripts/native-simulation-api.js').read_text('utf8')
# The asset manifest of the build, so the rules can read the names of the
# items out of it.  The browser loads it in the browser; the server-side
# engine has no browser, so every settlement of a character that wears a
# piece of gear with an affix was refused with a TypeError.
native+='\n'+(ROOT/'scripts/native-manifest.js').read_text('utf8')
(ROOT/'native-engine.mjs').write_text(native,'utf8')
html=(ROOT/'reference/index.html').read_text('utf8')
html=re.sub(r'<link[^>]*href="https://fonts\.[^"]*"[^>]*>','',html)
html=html.replace('<title>','<meta name="local-build" content="9742f92f6"><title>')
(client/'index.html').write_text(html,'utf8')
(client/'status.json').write_text('{"state":"ok"}','utf8')
(client/'sw.js').write_text("self.addEventListener('install',()=>self.skipWaiting());self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));",'utf8')
print('Prepared official build 9742f92f6 for loopback deployment')
