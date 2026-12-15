"""Prepare the official 2026-12-01 build (7e733d390) for loopback deployment.

Same intent as prepare-client.py, but the upstream build renamed every
minified identifier between 2026-11-30 and 2026-12-01, so every anchor
below is written against the 12-01 source directly.  Each anchor was
verified by locating the corresponding construct in both builds.

Kept as a separate script so the working 11-30 deployment stays
reproducible while the 12-01 upgrade is being verified.
"""
from pathlib import Path
import json
import re
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
client = ROOT / 'client'
OFFICIAL = ROOT / 'reference/official-2026.12.01'
main = client / 'build/main-B5fPZH1M.js'
source = (OFFICIAL / 'build/main-B5fPZH1M.js').read_text('utf8')

# The pyramid is defined once, in `scripts/pyramid_data.py`, and both this
# generator and `scripts/add-pyramid-stage.py` read it: the build gets the
# stage, the server gets the same stage in its own rule file.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import pyramid_data  # noqa: E402

# The Orc Village stage is defined the same way: once, in
# `scripts/orc_village_data.py`, which `scripts/add-orc-village-stage.py`
# reads as well, so the client and the server settle the same run.
import orc_village_data  # noqa: E402

ALLOWED_HOSTS = '["127.0.0.1","localhost","[::1]","100.122.233.2","chenmac-mini.tail600973.ts.net"]'

patched = []


def patch(old, new, label):
    """Apply one patch; the anchor must be unique in the 12-01 build."""
    global source
    n = source.count(old)
    assert n == 1, f'{label}: {n} matches for {old[:100]}'
    source = source.replace(old, new)
    patched.append(label)


# 1. hostname allowlist.  11-30: Yc()/o_/i_/ly  ->  12-01: Zc()/c_/d_/uy
patch(
    'function Zc(){return uy===null&&(uy=c_.includes(d_(location.hostname))),uy}',
    'function Zc(){return ' + ALLOWED_HOSTS +
    '.includes(location.hostname)||c_.includes(d_(location.hostname))}',
    'host allowlist')

# 2. Second job: activating a rank-2 job rewrites the character.
#    11-30: function qI(a){const e=   12-01: function BI(a){const e=
patch(
    'function BI(a){const e=',
    'function BI(a){a={...a};localActivateSecond(a);const e=',
    'second job load')

# 2b. Second job: the same activation on the character-persist path.
#     Upstream 6c3e015 patched two bundle sites: the character loader
#     (11-30 qI / 12-01 BI) and the character writer (io in both builds).
#     Without the writer patch, clearing Prontera Castle leaves the rank-2
#     promotion unapplied, so the character keeps its first job.
patch(
    'function io(a){const e=',
    'function io(a){if((a.stagesCleared??[]).includes("prt_castle"))localActivateSecond(a);const e=',
    'second job persist')

# 3. Prontera Castle unlocks for rank-2 jobs.
#    11-30 used Ie(); 12-01 uses _e().
patch(
    'c=!s.jobLvMin||a.jobLevel>=s.jobLvMin',
    'c=!s.jobLvMin||a.jobLevel>=s.jobLvMin||(s.id==="prt_castle"&&_e(a.job).rank===2)',
    'prt_castle unlock for rank 2')

# 4. Story-only stages stay closed until a rank-2 job is active.
patch(
    'h=!!s.storyOnly&&(!!a.promotion||',
    'h=!!s.storyOnly&&(!!localSecondJobId(a)||',
    'story-only stage gate')

# 5. Account-wide promotion summary uses the active rank-2 job.
patch(
    'a.flatMap(s=>s.promotion?[s.promotion]:[])',
    'a.flatMap(s=>localSecondJobId(s)?[localSecondJobId(s)]:[])',
    'promotion summary')

# 6. Job list shows the base job.
patch(
    'a.filter(s=>s.record.runs>0).map(s=>s.job)',
    'a.filter(s=>s.record.runs>0).map(s=>_e(s.job).base??s.job)',
    'job list base job')

# 7. Job level summary keeps the base job level.
patch(
    '...a.map(s=>s.jobLevel)',
    '...a.map(s=>Math.max(s.jobLevel,s.localSecondJob?.baseJobLevel??0))',
    'job level summary')

# 8. Never report negative gains.
#    11-30 used rk(); 12-01 uses hk().
patch(
    'jobLevelsGained:a.jobLevel-r',
    'jobLevelsGained:Math.max(0,a.jobLevel-r)',
    'jobLevelsGained clamp')
patch(
    'talentPoints:hk(a.jobLevel)-hk(r)',
    'talentPoints:Math.max(0,hk(a.jobLevel)-hk(r))',
    'talentPoints clamp')

# 9. A rank-2 job renders with its own appearance.
#    11-30: Ta(Ie(t.promotion),...)  12-01: La(_e(t.promotion),...)
patch(
    'return t!=null&&t.promotion?La(_e(t.promotion),t.look.gender):null',
    'const job=t?.promotion??(this.g.classDef.rank===2?this.g.classDef.id:null);'
    'return job?La(_e(job),t.look.gender):null',
    'promotion appearance')

# 10. Story reward is only granted without a promotion.
patch(
    'if(t.reward&&!a.promotion&&',
    'if(t.reward&&!localSecondJobId(a)&&',
    'story reward without promotion')

# 11. Tower eligibility recognises a real rank-2 job.
#    11-30: function Au(a){...}   12-01: function Pu(a){...}
patch(
    'function Pu(a){return!!a.promotion}',
    'function Pu(a){return!!a.promotion||(_e(a.job).rank??1)>=2}',
    'tower eligibility')

# 12. Specialization reset must be awaited before the UI updates.
patch(
    '()=>{var pe;X&&qw(-X);for(const de of Object.keys(t.talents))((pe=It[de])==null?void 0:pe.job)===t.job&&delete t.talents[de];delete t.spec,n(),Gh={reset:I},H.ui("ef_blessing",.3),Ja()}',
    'async()=>{try{await localResetSpecialization(t);n(),Gh={reset:I},H.ui("ef_blessing",.3),Ja()}catch(error){qe(P,Zs(error),[{label:d("Cerrar")}])}}',
    'specialization reset')

# The injected scripts reference the build's minified symbols.  The 12-01
# build renamed nearly every one of them, so the scripts are rewritten to the
# 12-01 names before being appended.  The map is produced by
# scripts/alias-map.py and checked against the pristine upstream bundle.
INJECTED = ['scripts/second-jobs.js', 'scripts/native-api.js',
            'scripts/native-simulation-api.js']
ALIASES = json.loads((ROOT / 'scripts/symbol-map-1201.json').read_text('utf8'))['renames']


def shadowed_names(src):
    """Names bound locally in the script, which must not be renamed."""
    names = set()
    for m in re.finditer(r'(?:const|let|var|function|class)\s+([A-Za-z_$][\w$]*)', src):
        names.add(m.group(1))
    for m in re.finditer(r'function\s+\w+\s*\(([^)]*)\)', src):
        for p in m.group(1).split(','):
            p = p.strip().split('=')[0].strip()
            if p:
                names.add(p)
    for m in re.finditer(r'\(([^()]*)\)\s*=>', src):
        for p in m.group(1).split(','):
            p = p.strip().split('=')[0].strip()
            if p and re.match(r'^[A-Za-z_$][\w$]*$', p):
                names.add(p)
    return names


def rename_build_symbols(src, aliases):
    """Rewrite free build symbols to their 12-01 names.

    Every 11-30 name maps to exactly one 12-01 name, so the rewrite is a
    single simultaneous pass.  Applying the rules one after another would
    let a rename cascade: the map contains chains such as Uc -> Wc -> Jc,
    where the 11-30 tower-limit helper `Uc` and the 11-30 save reader `Wc`
    are different symbols that happen to share a name in the 12-01 build.
    Renaming `Uc` to `Wc` first and then applying `Wc` -> `Jc` would rewrite
    the freshly produced `Wc` into the unrelated save reader.
    """
    local = shadowed_names(src)
    pairs = [(old, new) for old, new in sorted(aliases.items())
             if old != new and old not in local]
    if not pairs:
        return src
    # free identifier only: not a property access, not an object key.
    # A spread (`...Eh(...)`) is a free binding, not a member access, so
    # the leading dot of `...` must not disqualify the name.
    lookup = dict(pairs)
    pattern = re.compile(
        r'(?:(?<![A-Za-z0-9_$.])|(?<=\.\.))(' +
        '|'.join(re.escape(old) for old, _ in pairs) +
        r')(?![A-Za-z0-9_$])')
    return pattern.sub(lambda m: lookup[m.group(1)], src)


# Only second-jobs.js and story-save.js belong in the browser bundle; the
# native adapter scripts are appended to native-engine.mjs further down.
source += '\n' + rename_build_symbols(
    (ROOT / 'scripts/second-jobs.js').read_text('utf8'), ALIASES)
source += '\n' + rename_build_symbols(
    (ROOT / 'scripts/story-save.js').read_text('utf8'), ALIASES)

# 18. The party flow field.
#      The build's own flow field starts from the local player only, so a
#      monster whose target is a teammate behind a wall walks around the
#      wall towards the host instead of towards the teammate it is
#      chasing.  The module below keeps a distance field for every
#      teammate and puts the field of the target in place of the build's
#      own field for the moment of one call, so the direction a monster
#      walks is still computed by the code of the build.
#
#      The module is written against the walk grid it is given and names
#      no minified symbol of the build, so it is appended unchanged: the
#      alias map has nothing to rename in it, and a new official build
#      cannot rename the code away.
source += '\n' + (ROOT / 'scripts/party-flow.mjs').read_text('utf8')

#      The wiring, in the two places the build reads a gradient.
#
#      18a. A monster that cannot see its target walks down the gradient of
#           the build.  The gradient it walks down is now the one of the
#           target it is chasing: the field of the local player when the
#           target is the local player (the build's own field, unchanged),
#           and the field of the teammate when the target is a teammate.
#           The build's own `flowDir` computes the direction either way.
patch(
    'const A=this.walk.flowDir(p.x,p.y);A&&([j,N]=A)',
    'const A=localPartyFlowDirFor(this,p,b)??this.walk.flowDir(p.x,p.y);A&&([j,N]=A)',
    'party flow gradient')

#      18b. The fields of the party are rebuilt before the monsters move.
#           The build rebuilds its own field right after the player moves,
#           and the fields of the party are rebuilt in the same tick, one
#           field at a time so the cost stays close to the cost of the
#           build's own field.
patch(
    'updateEnemies(e,t){var c,u,h,m,f,g,y;const s=this.player;this.buildSeparation();',
    'updateEnemies(e,t){var c,u,h,m,f,g,y;const s=this.player;'
    'localPartyFlowUpdate(this);this.buildSeparation();',
    'party flow update')

# 12b. Story rewards: the server offers the reward, the client keeps it as a
#     preview until the normal save commits.
#     Upstream 6c3e015 (11-30 build) patched three bundle sites:
#       q3()  -> return the server offer when one is pending;
#       the save writer -> record what was actually sent;
#       the sent-guard -> a claimed reward must not be replayed as sent.
#     The 12-01 build renamed q3 to R3, the stage table St to pt, the
#     account-meta getter Wt to Kt, the guest flag Tt to Mt and the HTTP
#     error class Ot to Rt, so the anchors differ.
patch(
    'function R3(a,e){const t=pt[e],s=[];',
    'function R3(a,e){const offered=localStoryRewards(a,e);'
    'if(offered!==null)return offered;const t=pt[e],s=[];',
    'story offer preview')
patch(
    'rev:y.rev,sent:n,claim:',
    'rev:y.rev,sent:localStorySent(s,y),claim:',
    'story sent projection')
patch(
    'if(n===o.sent)return o.claim&&Ua(t.id,{...o,claim:void 0}),Promise.resolve();',
    'if(n===o.sent&&!o.claim)return Promise.resolve();',
    'story claim replay')

# 12c. Buying a pet accessory is a server operation, not a local purchase.
#     11-30 used N_() for the pet-accessory check and Lw() to spend kafra;
#     12-01 renamed them H_() and qw().
patch(
    'g.onclick=()=>{const y=g.dataset.acc;if(Ho()<Wn||!H_(y))return;qw(-Wn),H.ui("ef_coin",.5);',
    'g.onclick=async()=>{const y=g.dataset.acc;if(en()){g.disabled=true;'
    'try{await an({op:"petAccessory",pet:y})}catch(error){t=Fn(error.message);r();return}}'
    'else{if(Ho()<Wn||!H_(y))return;qw(-Wn)}H.ui("ef_coin",.5);',
    'pet accessory purchase')

# 13. Local operation id, so retries of an op are idempotent.
prefix = 'async function et(a,e,t,s=!1){if(!Zc())throw new Error("host");'
assert source.count(prefix) == 1, 'api wrapper anchor'
source = source.replace(prefix, prefix + (
    'let localOperationKey=null;'
    'if((e==="op"||e.startsWith("endless/"))&&t&&!["loot","tick","runstate"].includes(t.op)'
    '&&["127.0.0.1","localhost"].includes(location.hostname)){'
    'const k="local-operation:"+e+":"+JSON.stringify(t);localOperationKey=k;'
    'let id=sessionStorage.getItem(k);if(!id){id=crypto.randomUUID();sessionStorage.setItem(k,id)}'
    't={...t,wid:id};}'))

reply = 'if(!o.ok)throw new Rt(o.status,i);return i}'
assert source.count(reply) == 1, 'reply anchor'
source = source.replace(
    reply,
    'if(localOperationKey&&(o.ok||o.status<500))sessionStorage.removeItem(localOperationKey);' + reply)

# 13b. Story protocol: a run request declares that it speaks the story
#      protocol, and the reply is captured so the client can show the
#      server-offered reward as a preview.
#      Upstream 6c3e015 (11-30 build) patched the api wrapper and the
#      reply path; the 12-01 build renamed the stage table St to pt and
#      the HTTP error class Ot to Rt.
patch(
    prefix,
    prefix + 'const localRequestAccount=se;'
    'if(e==="run"&&pt[t?.stage]?.story)t={...t,storyProtocol:1};',
    'story protocol request')
patch(
    reply,
    'if(!o.ok)throw new Rt(o.status,i);'
    'if(e==="run")localCaptureStoryOffer(localRequestAccount,t,i);return i}',
    'story protocol reply')

# 14. Exports used by the server-side rules adapter.
#     Every name below was verified by reading the call site in the 12-01
#     build, not by assuming the import alias survived the rename:
#       items Ae, monsters Xe, stages pt, story We, prices hb,
#       weaponPrice Ml, drops qi, cardDrops dg, petDrops $n,
#       qualities Ue, gearCap Fl (Fl(i) is the per-run gear cap),
#       refine D_, refineOre pb (pb(type, level) picks the ore),
#       dropRate ry (ry(id, rate, isBoss)), quality BE, affixes Sh.
source += (
    '\nexport const preservedRules={items:Ae,monsters:Xe,stages:pt,story:We,prices:hb,'
    'weaponPrice:Ml,drops:qi,cardDrops:dg,petDrops:$n,qualities:Ue,gearCap:Fl(1)};'
    'export const preservationFunctions={refine:D_.toString(),refineOre:pb.toString(),'
    'dropRate:ry.toString(),quality:BE.toString(),affixes:Sh.toString()};\n')

# 14c. Reject stale save projections and log save conflicts.
#      Upstream 4da9241 (11-30 build) patched:
#        Qo(...): reject a revision that is not a safe integer, is negative,
#        or is older than the revision this device already has;
#        the 409 handler: log the conflict with operation id, phase and
#        revisions only.
#      The 12-01 build renamed the state reader from Wt to Kt, and the
#      pending-save list from wd to Sd, so the anchors differ. The
#      behaviour is the same: a reply that is older than what we already
#      confirmed must not roll the local state back.
patch(
    'function Qo(a,e,t){return(se==null?void 0:se.id)!==a?!1:',
    'function Qo(a,e,t){return(se==null?void 0:se.id)!==a||!Number.isSafeInteger(e)||e<0||e<Kt(a).rev?!1:',
    'stale save projection')
patch(
    'if(y.status===409&&(Sd=[]),y.status===409){',
    'if(y.status===409&&(Sd=[]),y.status===409){console.warn("coffee-save-conflict",'
    '{version:"save-order-2",code:y.code,wid:f.wid,baseRev:f.rev,localRev:Kt(t.id).rev,serverRev:y.body.rev});',
    'save conflict log')

# 14c. Replay an unconfirmed save instead of reporting a device conflict.
#      Upstream 5872b2a (11-30 build) kept the whole original save intent when
#      the delivery result is unknown: replaying an existing receipt is safe,
#      but a new wid with its old revision is not. The 12-01 build renamed the
#      pending-save variable (vd -> xd), the pending-save list (wd -> Sd), the
#      document getter (Wc -> Jc) and the state reader (Wt -> Kt), so the
#      anchors differ and the patch is applied here rather than by string
#      substitution on the old bundle.
patch(
    'let xd=null,Qw=!1,Sd=[];',
    'let xd=null,Qw=!1,Sd=[],localSaveRetry=null;',
    'save retry state')
patch(
    'if(ka!=null&&ka.ended&&!a||e&&Date.now()<Ty)return Promise.resolve();const t=se,s=Jc(),',
    'if(ka!=null&&ka.ended&&!a||e&&Date.now()<Ty)return Promise.resolve();'
    'if(localSaveRetry){const account=se;return localSaveRetry().then(reply=>{'
    'if(reply&&se===account&&!localSaveRetry)return Ys(a,e)})}const t=se,s=Jc(),',
    'save retry replay')
patch(
    'return xd=et("PUT","save",f,a&&g).then(y=>{var v;if(se!==t)return;',
    'const localSend=()=>xd=et("PUT","save",f,a&&g).then(y=>{var v;if(se!==t)return;'
    'localSaveRetry=null;if(y.rev<Kt(t.id).rev)return y;',
    'save retry send')
patch(
    'y.doc&&Qo(t.id,y.rev,y.doc)}).catch(y=>',
    'y.doc&&Qo(t.id,y.rev,y.doc);return y}).catch(y=>',
    'save retry reply')
patch(
    '}).catch(y=>{if(se===t&&(!(y instanceof Rt)||y.status>=500)',
    '}).catch(y=>{if(se===t&&y instanceof Rt&&y.status<500)localSaveRetry=null;'
    'if(se===t&&(!(y instanceof Rt)||y.status>=500)',
    'save retry known error')
patch(
    '}).finally(()=>xd=null),xd}',
    '}).finally(()=>xd=null);localSaveRetry=localSend;return localSend()}',
    'save retry keep intent')
patch(
    'function Zo(){',
    'function Zo(){localSaveRetry=null;',
    'save retry cleared on logout')
patch(
    'function yf(a){',
    'function yf(a){localSaveRetry=null;',
    'save retry cleared on account switch')
patch(
    'async function fl(){if(!se)return;const a=se,e=await et("GET","save");',
    'async function fl(){if(!se)return;if(localSaveRetry){await Ys(!0);if(localSaveRetry)return;}'
    'const a=se,e=await et("GET","save");',
    'save retry before load')

# 14e. Round the difficulty sum before it is sent.
#      `DT()` sums five normalised sliders and returns the sum.  The sum
#      of those divisions is not exact in binary floating point, so the
#      hardest difficulty arrives at the server as 2.5000000000000004
#      instead of 2.5.  The server clamps the multiplier it accepts to
#      the difficulty the client means, so a value a hair above the
#      limit is treated as a request for something the client never
#      asked for and the run is quietly downgraded.  Upstream fixed the
#      same thing the same way: round the sum to eight decimals, which is
#      far finer than any step of the sliders and leaves the difficulty
#      the player chose intact.
patch(
    'return t}const NT="ro-survivors.difficulty.v1"',
    'return Number(t.toFixed(8))}const NT="ro-survivors.difficulty.v1"',
    'difficulty sum rounding')

# 14d. Show why a loot settlement was rejected instead of a silent empty
#      result.  Upstream 6a13ae5 (11-30 build) returned the rejection code in
#      the loot reply and rendered it in the settlement panel.  The 12-01
#      build renamed the HTTP error type (Ot -> Rt), the pending-run clear
#      (nh -> rh), the empty granted receipt (mB -> vB) and the settlement
#      renderer (u4 -> f4).
patch(
    'if(s instanceof Rt&&s.status<500&&s.status!==429)return rh(a.key),vB',
    'if(s instanceof Rt&&s.status<500&&s.status!==429){'
    'const code=["clock","kills","bad","run","session","intent","authority"].includes(s.code)?s.code:"rejected";'
    'console.warn("coffee-loot-rejected",{version:"loot-summons-1",code});'
    'return rh(a.key),{...vB,localError:code}}',
    'loot rejection code')
patch(
    'function f4(a){var n;const e=document.getElementById("go-server-loot");if(!e)return;',
    'function f4(a){var n;const e=document.getElementById("go-server-loot");if(!e)return;'
    'if(a?.localError){e.textContent="戰利品結算未完成（"+a.localError+"）。請保留此錯誤代碼並更新遊戲。";return}',
    'loot rejection message')

# 14e. The jewels of a run are shown in the settlement panel.
#      The server settles the jewels of a run with the seed of the run
#      (the client never holds that seed), so it is the server that
#      reports them, in `granted.jewels`.  The panel only rendered the
#      gear, the cards, the eggs and the balls, so a run that dropped a
#      jewel showed nothing about it, and the player could not tell
#      what the run was worth.
#
#      The jewels of a run are the green ones, so they are listed with
#      the build's own names (`Yn`) and the build's own quality names
#      (`Ue`), the same way the Jeweler lists them.
#
#      The jewels are rendered by `BC`, the function that turns a
#      settlement into the items and the cards it shows.  `BC` is used
#      by the settlement panel of a solo run *and* by the panel of a
#      party run (the "Te llevas" box), so putting the jewels there
#      shows them in both places -- a party member has to see the
#      jewels that are its own, outside the Need/Greed buttons.
#
#      The jewels of a run are the green ones, so they are listed with
#      the build's own names (`Yn`) and the build's own quality names
#      (`Ue`), the same way the Jeweler lists them.
patch(
    'function BC(a){const e=a.gear.map',
    'function BC(a){const e2=o=>String(o??"").replace(/[&<>"]/g,i=>`&#${i.charCodeAt(0)};`),'
    'jw=Object.entries(a.jewels??{}).map(([i,r])=>{'
    'const l=na(i);return l?`<span style="color:${ia(l.quality)}">${e2(Ue[l.quality]?.name??"")}: ${e2(Yn(l))}</span>`:""}'
    ').filter(Boolean).join("");const e=a.gear.map',
    'settlement jewels escape')
patch(
    '(a.balls??[]).map(s=>`<img class="q3" src="${Ee(Fc[s]??Fc[0])}" title="${d(Xs[s]??"")}">`).join("")',
    '(a.balls??[]).map(s=>`<img class="q3" src="${Ee(Fc[s]??Fc[0])}" title="${d(Xs[s]??"")}">`).join("")+jw',
    'settlement jewels list')
patch(
    '(a.gear.some(o=>o.quality>=Gn)||a.cards.length||a.eggs.length||(n=a.balls)!=null&&n.length)',
    '(a.gear.some(o=>o.quality>=Gn)||a.cards.length||a.eggs.length||Object.keys(a.jewels??{}).length||(n=a.balls)!=null&&n.length)',
    'settlement jewels sound')
patch(
    'for(const i of o.balls??[])Xs[i]&&t.push(`<li>${e(d(Xs[i]))}</li>`)}if(!t.length)return;',
    'for(const i of o.balls??[])Xs[i]&&t.push(`<li>${e(d(Xs[i]))}</li>`);'
    'for(const[i,r]of Object.entries(o.jewels??{})){const l=na(i);'
    'l&&t.push(`<li style="color:${ia(l.quality)}">${e(Ue[l.quality]?.name??"")}: ${e(Yn(l))}</li>`)}}if(!t.length)return;',
    'pending jewels list')

# 14c. The run that ends while the server is still opening it.
#      `Z4` sets `ka` to the run it is opening and clears it when the
#      reply arrives.  `hB` is the "this run is over" hook: when the
#      player dies before the reply lands, `hB` finds `ka` still set and
#      only marks it ended.  The reply then arrives and stores the run
#      id in the account, so the client believes a run is open when the
#      player already left it -- and the next save carries a run proof
#      the server refuses, which the player sees as "bad".
#
#      Upstream fixed this by calling `hB` again once the reply has
#      arrived, when the run really did end in the meantime: the second
#      call finds no `ka` and clears the run the same way a finished run
#      normally does.  The 12-01 build has the same `g` (the run record)
#      and the same `hB`, so the anchor is the same one upstream used.
patch(
    '}),Di=0,{ok:!0,sl:o',
    '}),g.ended&&hB(a),Di=0,{ok:!0,sl:o',
    'run ended while opening')

# 14d. The server refuses a run of a tier-3 stage that the character
#      cannot pay for.
#
#      The gate of a tier-3 stage is a Gearscore requirement that grows
#      with the number of tier-3 conditions the run asks for:
#
#        need = ceil(gsMin * (1 + 0.2 * conditions))
#
#      (`Eu`, `Cu`, `Oi` in the 12-01 build).  The client checks it
#      before it asks the server (`L3`), but the server checks it too
#      now, because the client-side check is only a courtesy: a client
#      that asked the server directly could walk into a tier-3 stage
#      with no gear at all and take a run of Relics out of it.
#
#      The client had no answer for that refusal: every failed run
#      request ended in the same "Sin conexión" dialog, which is a lie
#      -- the connection is fine, the character is simply short of the
#      Gearscore the stage asks for.  The refusal carries the two
#      numbers the player needs (`need` and `gs`), so the dialog says
#      what is missing instead of blaming the network.
#
#      The three strings are the ones the official client already
#      translates ("Requisitos", "No puedo entrar en ese stage: {why}"
#      and "gearscore {gs} de {min}"), so no new text is introduced.
patch(
    'catch(p){if(ka!==g||se!==m)return{ok:!1,sl:!1};if(p instanceof Rt&&p.status===409)break;',
    'catch(p){if(ka!==g||se!==m)return{ok:!1,sl:!1};if(p instanceof Rt&&p.status===409)break;'
    'if(p instanceof Rt&&p.status===403&&p.code==="gsRequired")'
    'return ka=null,Ua(m.id,{...Kt(m.id),run:void 0,runStage:void 0,runKey:void 0,sl:!1,gk:void 0}),'
    '{ok:!1,sl:!1,gsNeed:p.body?.need,gsHave:p.body?.gs};',
    'run gate refusal')
patch(
    'if(!p.ok)return ve("loading"),p.old?(',
    'if(!p.ok)return ve("loading"),p.gsNeed!==void 0?'
    '(qe(d("Requisitos"),`<p>${d("No puedo entrar en ese stage: {why}",'
    '{why:d("gearscore {gs} de {min}",{gs:Math.floor(p.gsHave),min:p.gsNeed})})}</p>`,'
    '[{label:d("Vale"),primary:!0}]),void os(a.id)):p.old?(',
    'run gate refusal message')

# 14b. Local test hook: expose the lobby instance.
#      The Ms008 NPC is a canvas-space actor whose talk handler is only
#      reachable by walking to it, which no automated check can do.  The
#      hook is additive and only used by the loopback deployment.
patch(
    'const i=ce=new mU(n,Oc(e),o,e.name,Es);',
    'const i=ce=new mU(n,Oc(e),o,e.name,Es);window.__lobby=ce;',
    'lobby test hook')

# 14f. The Morroc Pyramid stage.
#      The build keeps the pyramid in its catalog (`We`) but, unlike every
#      other entry of that catalog, it does not expand it with `sn(...)`,
#      so it has no `map` and the client draws its card as "Próximamente":
#      the stage can be seen but not entered.  Giving it a playable
#      definition and expanding it with `sn(...)` is what opens it.
#
#      The stage itself is defined once, in `scripts/pyramid_data.py`, and
#      the server's own rule file (`client/rules.json`, written by
#      `scripts/add-pyramid-stage.py`) reads the very same definition, so
#      the client and the server settle the same run.
patch(
    '{id:"pyramid",name:"Pirámides de Morroc",place:"Desierto de Morroc",'
    'levels:"41–50",tier:3,monsters:["zombie","orc_skeleton"],'
    'minis:[{id:"ghostring"},{id:"deviling"}],mvp:{id:"osiris"},gsMin:1200}',
    '{id:"pyramid",name:"Pirámides de Morroc",place:"Desierto de Morroc",'
    'levels:"41–50",tier:3,gsMin:1200,...sn("pyramid")}',
    'pyramid catalog entry')

#      The race, the element and the size of the five new monsters of the
#      stage.  The build reads them from its kind table (`jr`) when it
#      draws the tooltip of a monster and when it decides the multiplier
#      of a hit against it.
patch(
    'baby_desert_wolf:te("brute","fire","small")',
    'baby_desert_wolf:te("brute","fire","small"),' + pyramid_data.js_kinds(),
    'pyramid monster kinds')

# 14g. The Orc Village stage.
#      The partner deployment has this stage and this deployment does
#      not.  Its art is already here -- the map (`gef_fild10`), the two
#      newcomers and the sounds came in with the asset import -- so what
#      is missing is only the rule data and the catalog entry.
#
#      The stage is defined once, in `scripts/orc_village_data.py`, and
#      the server's own rule file (`client/rules.json`, written by
#      `scripts/add-orc-village-stage.py`) reads the very same
#      definition.
#
#      The entry goes after `pyramid`, so the order of the catalog
#      follows the order of the stages and matches the partner
#      deployment's own catalog:
#
#          goblin_throne, pyramid, orc_village, labyrinth, glast_heim
#
#      The order is not cosmetic.  The unlock of a stage asks for the
#      MVP of the stage before it (`Ym` in the build), so putting this
#      entry in front of `pyramid` would make the Morroc Pyramid ask
#      for the Kobold Leader instead of the Goblin King -- a change to
#      a stage that is already deployed.  After `pyramid`, the ladder
#      is the one the partner deployment has and the one this
#      deployment already had.
patch(
    '{id:"pyramid",name:"Pirámides de Morroc",place:"Desierto de Morroc",'
    'levels:"41–50",tier:3,gsMin:1200,...sn("pyramid")}',
    '{id:"pyramid",name:"Pirámides de Morroc",place:"Desierto de Morroc",'
    'levels:"41–50",tier:3,gsMin:1200,...sn("pyramid")},'
    '{id:"orc_village",name:"Aldea orca",place:"Al oeste de Geffen",'
    'levels:"44–48",tier:3,gsMin:400,...sn("orc_village")}',
    'orc village catalog entry')

#      The race, the element and the size of the two newcomers of the
#      stage.  The build reads them from its kind table (`jr`) when it
#      draws the tooltip of a monster and when it decides the multiplier
#      of a hit against it.
patch(
    'baby_desert_wolf:te("brute","fire","small"),' + pyramid_data.js_kinds(),
    'baby_desert_wolf:te("brute","fire","small"),' + pyramid_data.js_kinds()
    + ',' + orc_village_data.js_kinds(),
    'orc village monster kinds')

# 15. Native engine: strip the upstream boot and wire the local simulation.
boot = 'LV().catch('
assert source.count(boot) == 1, 'boot anchor'
start = source.rindex(boot)
end = source.index(';export{', start)
native = (source[:start] + 'Promise.resolve()' + source[end:]).replace('from"./', 'from"./client/build/')
native += '\n' + rename_build_symbols((ROOT / 'scripts/native-api.js').read_text('utf8'), ALIASES)
native = native.replace(
    'this.world3d=new UE(this.map,document.getElementById("stage"))',
    'this.world3d=new NativeWorld(this.map)')
native = native.replace(
    'this.ambient=new _T(this.map),this.mapEffects=new yN(this.map)',
    'this.ambient=new NativeWorld(this.map),this.mapEffects=new NativeWorld(this.map)')
native = native.replace('this.player=new fc(t,s)', 'this.player=new NativeAvatar(t,s)')
native += '\n' + rename_build_symbols((ROOT / 'scripts/native-simulation-api.js').read_text('utf8'), ALIASES)
# The asset manifest of the build, so the rules can read the names of the
# items out of it.  The browser loads it in the browser; the server-side
# engine has no browser, so every settlement of a character that wears a
# piece of gear with an affix was refused with a TypeError.
native += '\n' + (ROOT / 'scripts/native-manifest.js').read_text('utf8')
(ROOT / 'native-engine.mjs').write_text(native, 'utf8')

# 16. index.html: keep every chunk filename in step with the new build.
html = (OFFICIAL / 'index.html').read_text('utf8')
html = re.sub(r'<link[^>]*href="https://fonts\.[^"]*"[^>]*>', '', html)
html = html.replace('<title>', '<meta name="local-build" content="7e733d390"><title>')
(client / 'index.html').write_text(html, 'utf8')

# 17. Copy every 12-01 chunk next to the generated main bundle.
#     Clear first, then copy, then re-emit the patched main bundle.
shutil.rmtree(client / 'build', ignore_errors=True)
(client / 'build').mkdir(parents=True)
for asset in (OFFICIAL / 'build').iterdir():
    shutil.copy2(asset, client / 'build' / asset.name)
main.write_text(source, 'utf8')

# 17b. The party cap of the client.
#      `soul_linker-JI7_ZzFw.js` exports the cap as `BY`, which sits in
#      the same constant block as the loot-card prices
#      (`FY=3, BY=3, jY=5, IY=5`).  The 12-01 build shipped three, so the
#      party panel never offered a fourth slot.  The server here settles a
#      party of four (`lobby.PARTY_MAX`), so the client has to be able to
#      ask for a fourth member: the constant is raised with it, or the
#      server refuses a party the client cannot even assemble.
#      The client's own party scale table has four entries and clamps to
#      the last one, so `pets.PARTY_SCALE` agrees with it.
party_chunk = client / 'build/soul_linker-JI7_ZzFw.js'
party_src = party_chunk.read_text('utf8')
old_party = 'FY=3,BY=3,jY=5,IY=5'
new_party = 'FY=3,BY=4,jY=5,IY=5'
assert party_src.count(old_party) == 1, 'party cap anchor'
party_chunk.write_text(party_src.replace(old_party, new_party), 'utf8')
patched.append('party cap')

# 17c. The assets of the upstream partner deployment.
#      `client/assets/manifest.json` is the hashed manifest of the official
#      site: `scripts/mirror-official.py` re-downloads that file, so the
#      extra assets cannot be written into it.  They are published through
#      a second manifest, `assets/manifest-philforge.json`, and the asset
#      manager merges the two when it loads.
#      The official manifest keeps every value it has: the merge prefers
#      the official one, so an asset the build asks for is still the
#      official file, and the upstream copy under a different path is only
#      reached through a name the official manifest does not use.
#      A missing overlay is not a broken deployment: the official assets
#      are then all there is.
overlay_old = 'this.manifest=await(await fetch(`${Ys}manifest.json${a}`)).json();const o=this.manifest;'
overlay_new = ('this.manifest=await(await fetch(`${Ys}manifest.json${a}`)).json();const o=this.manifest;'
               'try{const g=await(await fetch(`${Ys}manifest-philforge.json${a}`)).json(),'
               'X=(x,y)=>{if(!y||typeof y!=="object"||Array.isArray(y))return x;'
               'if(!x||typeof x!=="object"||Array.isArray(x))return y;const r={...x};'
               'for(const[k,v]of Object.entries(y))r[k]=k in x?X(x[k],v):v;return r};'
               'for(const[k,v]of Object.entries(g))o[k]=X(o[k],v)}'
               'catch(e){console.warn("philforge manifest",e)}')
assert party_src.count(overlay_old) == 1, 'overlay manifest anchor'
party_chunk.write_text(party_chunk.read_text('utf8').replace(overlay_old, overlay_new), 'utf8')
patched.append('philforge overlay manifest')

# 17d. The Morroc Pyramid stage in the shared bundle.
#      The shared bundle holds the four tables the stage needs:
#        u1  the playable stage table (exported as `pt`),
#        _l  the monster table (exported as `Xe`),
#        Ff  the drop table (exported as `qi`),
#        wX  the name of the maps (exported as `cK`).
#      Every anchor below was read out of the 12-01 bundle and is unique
#      in it.  The stage is defined once, in `scripts/pyramid_data.py`,
#      which the server's own rule file reads as well, so the client and
#      the server settle the very same run.
bundle_src = party_chunk.read_text('utf8')

# The stage itself.  It goes in front of `endless`, the last entry of
# the playable stage table, so the order of the table stays the order of
# the stages.
stage_old = ('},endless:{map:"endless",bgm:"endless",'
             'waves:[{from:0,to:1e9,pool:["poring"],perSecond:0,maxAlive:0}],'
             'bosses:[],runLength:1e9}}')
assert bundle_src.count(stage_old) == 1, 'pyramid stage anchor'
bundle_src = bundle_src.replace(
    stage_old,
    '},' + pyramid_data.js_stage() + ',' + stage_old[2:])
patched.append('pyramid stage')

# The five monsters of the stage.  They go after `zombie`, the monster of
# the same line the pyramid stands on.
monster_old = ('Q({id:"zombie",name:"Zombie",level:26,hp:2875,speed:55,'
               'damage:28,exp:15,radius:18,undead:!0})')
assert bundle_src.count(monster_old) == 1, 'pyramid monster anchor'
bundle_src = bundle_src.replace(
    monster_old, monster_old + ';' + pyramid_data.js_monsters())
patched.append('pyramid monsters')

# The gear of the stage: the five monsters and the MVP of the stage.
drop_old = 'zombie:[{id:2212,rate:30},{id:2608,rate:30}]'
assert bundle_src.count(drop_old) == 1, 'pyramid drop anchor'
bundle_src = bundle_src.replace(
    drop_old, drop_old + ',' + pyramid_data.js_drops())
patched.append('pyramid drops')

# The name of the map, the way the build names every other map.
name_old = 'goblin_pit:"Trono goblin",festival:"Louyang"}'
assert bundle_src.count(name_old) == 1, 'pyramid map name anchor'
bundle_src = bundle_src.replace(
    name_old,
    'goblin_pit:"Trono goblin",festival:"Louyang",'
    + pyramid_data.js_map_name() + '}')
patched.append('pyramid map name')

# 14g. The Orc Village stage, in the same four tables of the shared
#      bundle.  The anchors below are the ones the pyramid patch left
#      behind, so they are unique in the patched bundle as well.
#
# The stage itself.  It goes in front of the pyramid, so the order of
# the table stays the order of the stages.
orc_stage_old = '},' + pyramid_data.js_stage() + ',endless:{map:"endless"'
assert bundle_src.count(orc_stage_old) == 1, 'orc village stage anchor'
bundle_src = bundle_src.replace(
    orc_stage_old,
    '},' + orc_village_data.js_stage() + ',' + pyramid_data.js_stage()
    + ',endless:{map:"endless"')
patched.append('orc village stage')

# The two newcomers of the stage.  They go after `zombie`, the monster of
# the same line the pyramid stands on.
orc_monster_old = ('Q({id:"zombie",name:"Zombie",level:26,hp:2875,speed:55,'
                   'damage:28,exp:15,radius:18,undead:!0})')
assert bundle_src.count(orc_monster_old) == 1, 'orc village monster anchor'
bundle_src = bundle_src.replace(
    orc_monster_old,
    orc_monster_old + ';' + orc_village_data.js_monsters())
patched.append('orc village monsters')

# The gear of the two newcomers: the gear of the role each of them
# replaces, copied out of the drop table of the build.
orc_drop_old = 'zombie:[{id:2212,rate:30},{id:2608,rate:30}]'
assert bundle_src.count(orc_drop_old) == 1, 'orc village drop anchor'
bundle_src = bundle_src.replace(
    orc_drop_old, orc_drop_old + ',' + orc_village_data.js_drops())
patched.append('orc village drops')

# The name of the map, the way the build names every other map.
orc_name_old = 'pyramid:"Pirámides de Morroc"}'
assert bundle_src.count(orc_name_old) == 1, 'orc village map name anchor'
bundle_src = bundle_src.replace(
    orc_name_old,
    'pyramid:"Pirámides de Morroc",' + orc_village_data.js_map_name() + '}')
patched.append('orc village map name')

party_chunk.write_text(bundle_src, 'utf8')

(client / 'status.json').write_text('{"state":"ok"}', 'utf8')
(client / 'sw.js').write_text(
    "self.addEventListener('install',()=>self.skipWaiting());"
    "self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));", 'utf8')

print('Prepared official build 7e733d390 (2026-12-01) for loopback deployment')
print('patched:', ', '.join(patched))
