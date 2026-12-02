"""Locate each 11-30 patch anchor inside the 12-01 build.

Minified identifiers are renamed between upstream releases, so an anchor
cannot be carried over literally.  The anchor's *structure* is unchanged
though, so the anchor is reduced to a skeleton (identifiers -> _) and
searched for in the 12-01 build.  When a skeleton occurs more than once,
the candidate whose surrounding code best matches the 11-30 context
wins.

The output is a translation table consumed by prepare-client-1201.py.
"""
from pathlib import Path
import json
import re

ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT / 'reference/main.js'
NEW = ROOT / 'reference/official-2026.12.01/build/main-B5fPZH1M.js'
OUT = ROOT / 'scripts/anchor-map-1201.json'

old = OLD.read_text('utf8')
new = NEW.read_text('utf8')

IDENT = re.compile(r'[A-Za-z_$][A-Za-z0-9_$]*')
KEYWORDS = {
    'if', 'else', 'for', 'while', 'return', 'const', 'let', 'var', 'function',
    'new', 'class', 'extends', 'super', 'this', 'null', 'true', 'false',
    'undefined', 'typeof', 'instanceof', 'in', 'of', 'await', 'async', 'try',
    'catch', 'finally', 'throw', 'do', 'switch', 'case', 'break', 'continue',
    'default', 'delete', 'void', 'yield', 'static', 'get', 'set', 'export',
    'import', 'from', 'as',
}


def skeleton(text):
    return IDENT.sub(lambda m: m.group(0) if m.group(0) in KEYWORDS else '_', text)


ANCHORS = [
    'function Yc(){return ly===null&&(ly=o_.includes(i_(location.hostname))),ly}',
    'function qI(a){const e=',
    'c=!s.jobLvMin||a.jobLevel>=s.jobLvMin',
    'h=!!s.storyOnly&&(!!a.promotion||',
    'a.flatMap(s=>s.promotion?[s.promotion]:[])',
    'a.filter(s=>s.record.runs>0).map(s=>s.job)',
    '...a.map(s=>s.jobLevel)',
    'jobLevelsGained:a.jobLevel-r',
    'talentPoints:rk(a.jobLevel)-rk(r)',
    'return t!=null&&t.promotion?Ta(Ie(t.promotion),t.look.gender):null',
    'if(t.reward&&!a.promotion&&',
    'function Au(a){return!!a.promotion}',
    'async function et(a,e,t,s=!1){if(!Yc())throw new Error("host");',
    'if(!o.ok)throw new Ot(o.status,i);return i}',
    'this.world3d=new OE(this.map,document.getElementById("stage"))',
    'this.ambient=new LT(this.map),this.mapEffects=new hN(this.map)',
    'this.player=new Hu(t,s)',
    '$V().catch(',
]

# Symbols that only exist in the preservedRules export block.
RULE_SYMBOLS = {
    'items': 'Ae', 'monsters': 'Xe', 'stages': 'St', 'story': 'We',
    'prices': 'cb', 'weaponPrice': 'xl', 'drops': 'qi', 'cardDrops': 'og',
    'petDrops': '$n', 'qualities': 'Ue', 'gearCap': 'Nl(1)',
    'refine': '__', 'refineOre': 'db', 'dropRate': 'sy', 'quality': 'PE',
    'affixes': 'wh',
}


def score(ctx_old, ctx_new):
    """Similarity of two context windows, ignoring identifiers."""
    a = set(re.findall(r'"[^"]*"|\'[^\']*\'', ctx_old))
    b = set(re.findall(r'"[^"]*"|\'[^\']*\'', ctx_new))
    if not a:
        return 0
    return len(a & b) / len(a | b)


def locate(anchor):
    skel = skeleton(anchor)
    hits = []
    start = 0
    while True:
        p = new.find(skel, start)
        if p < 0:
            break
        hits.append(p)
        start = p + 1
        if len(hits) > 20:
            break
    if not hits:
        return None
    oidx = old.find(anchor)
    ctx_old = old[max(0, oidx - 300):oidx + len(anchor) + 300]
    best, best_score = None, -1.0
    for p in hits:
        ctx_new = new[max(0, p - 300):p + len(skel) + 300]
        s = score(ctx_old, ctx_new)
        if s > best_score:
            best, best_score = p, s
    # the anchor in the new build has the same length as its skeleton only
    # when no identifier was renamed; recover the real extent by walking
    # the new text while the skeleton keeps matching.
    p = best
    real = new[p:p + len(skel)]
    # widen: identifiers may be longer or shorter than the placeholder
    i, j = 0, 0
    while i < len(skel) and j < len(new):
        if skel[i] == '_':
            if not re.match(r'[A-Za-z_$]', new[j]):
                break
            j += 1
            while j < len(new) and re.match(r'[A-Za-z0-9_$]', new[j]):
                j += 1
            i += 1
        else:
            if new[j] != skel[i]:
                break
            i += 1
            j += 1
    real = new[p:j]
    return real, best_score, len(hits)


table = {}
for anchor in ANCHORS:
    res = locate(anchor)
    if res is None:
        print(f'NO MATCH   : {anchor[:56]}')
        table[anchor] = None
        continue
    real, s, n = res
    table[anchor] = real
    flag = 'OK  ' if skeleton(real) == skeleton(anchor) else 'DIFF'
    print(f'{flag} ({n} hits, score {s:.2f}) {anchor[:44]:46} -> {real[:56]}')

# preservedRules symbols: locate the export block in both builds.
print('\n--- preservedRules symbols ---')
old_block = old.find('export const preservedRules')
new_block = new.find('export const preservedRules')
if old_block < 0 or new_block < 0:
    print('  preservedRules block not found in one of the builds')
else:
    def symbols_after(src, pos):
        chunk = src[pos:pos + 600]
        return dict(re.findall(r'(\w+):([A-Za-z_$][A-Za-z0-9_$]*)', chunk))
    olds = symbols_after(old, old_block)
    news = symbols_after(new, new_block)
    mapped = {}
    for key, sym in olds.items():
        if key not in news:
            print(f'  MISSING in 12-01: {key} ({sym})')
            continue
        mapped[key] = news[key]
    table['__preservedRules__'] = mapped
    for k, v in mapped.items():
        print(f'  {k:14} {olds[k]:6} -> {v}')

OUT.write_text(json.dumps(table, indent=1), 'utf8')
print(f'\nwrote {OUT.name}')
