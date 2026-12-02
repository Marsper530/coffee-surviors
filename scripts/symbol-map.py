"""Map the build identifiers that the deployment scripts depend on.

The upstream build renames every minified identifier between releases,
so the scripts injected into the bundle cannot keep using the 11-30
names.

Two signals are combined:

1. Import aliases.  Both builds import the same modules and the
   *exported* name is stable across the release, so matching on
   (module, exported name) maps an alias exactly.

2. Locally defined symbols.  The definition site is located through the
   rare string literals it contains: those literals are part of the data
   model and survive the rename, so the definition can be found again in
   the new build.  The identifier that occupies the same role there is
   the new name.

Result is written to scripts/symbol-map-1201.json.
"""
from pathlib import Path
import json
import re
from collections import defaultdict

ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT / 'reference/main.js'
NEW = ROOT / 'reference/official-2026.12.01/build/main-B5fPZH1M.js'
OUT = ROOT / 'scripts/symbol-map-1201.json'

old = OLD.read_text('utf8')
new = NEW.read_text('utf8')

INJECTED = [
    ROOT / 'scripts/second-jobs.js',
    ROOT / 'scripts/native-api.js',
    ROOT / 'scripts/native-simulation-api.js',
]

KEYWORDS = set(
    'function const let var return if else for of in new await async true false '
    'null undefined delete typeof class Object Array Math JSON Promise Error '
    'console crypto sessionStorage localStorage document window export import '
    'from as setTimeout clearTimeout structuredClone Number String Boolean Map '
    'Set WeakMap Date Symbol RegExp parseInt parseFloat isNaN void do switch '
    'case break continue default try catch finally throw yield static get set '
    'extends super instanceof this Proxy'.split())


def strip_comments(src):
    src = re.sub(r'/\*.*?\*/', '', src, flags=re.S)
    return re.sub(r'(?m)^\s*//.*$', '', src)


def import_aliases(src):
    """local alias -> (module basename, exported name)"""
    out = {}
    for m in re.finditer(r'import\s*\{([^}]*)\}\s*from\s*"([^"]*)"', src):
        mod = m.group(2).split('/')[-1].split('-')[0]
        for part in m.group(1).split(','):
            part = part.strip()
            if not part:
                continue
            if ' as ' in part:
                orig, alias = part.split(' as ')
                out[alias.strip()] = (mod, orig.strip())
            else:
                out[part] = (mod, part)
    return out


def build_symbols(src):
    """Identifiers that the bundle itself declares at the top level."""
    out = set()
    for m in re.finditer(
            r'(?:^|[;{}\n])\s*(?:const|let|var|function|class)\s+([A-Za-z_$][A-Za-z0-9_$]*)',
            src):
        out.add(m.group(1))
    return out


def definition_span(src, sym):
    """(start, end) of the definition that binds `sym`, or None."""
    best = None
    for m in re.finditer(r'function\s+' + re.escape(sym) + r'\s*\(', src):
        start = src.index('{', m.end() - 1)
        depth, i = 0, start
        while i < len(src):
            c = src[i]
            if c == '{':
                depth += 1
            elif c == '}':
                depth -= 1
                if depth == 0:
                    break
            i += 1
        span = (m.start(), i + 1)
        if best is None or span[1] - span[0] > best[1] - best[0]:
            best = span
    for m in re.finditer(r'(?:const|let|var)\s+' + re.escape(sym) + r'\s*=', src):
        start = m.end()
        depth, i = 0, start
        while i < len(src):
            c = src[i]
            if c in '([{':
                depth += 1
            elif c in ')]}':
                depth -= 1
            elif depth == 0 and c in ';,':
                break
            i += 1
        span = (m.start(), i)
        if best is None or span[1] - span[0] > best[1] - best[0]:
            best = span
    return best


LITERAL = re.compile(r'"([^"\\]{3,60})"')


def literals_of(text):
    return set(LITERAL.findall(text))


def main():
    # ---- 1. import aliases -------------------------------------------------
    old_imp, new_imp = import_aliases(old), import_aliases(new)
    reverse = defaultdict(list)
    for alias, (mod, exported) in new_imp.items():
        reverse[(mod, exported)].append(alias)
    mapping = {}
    for alias, (mod, exported) in old_imp.items():
        hits = reverse.get((mod, exported), [])
        if len(hits) == 1:
            mapping[alias] = hits[0]
    print(f'import aliases mapped: {len(mapping)}')

    # ---- 2. locally defined symbols ---------------------------------------
    # index the new build by the rare literals it contains
    literal_positions = defaultdict(list)
    for m in LITERAL.finditer(new):
        literal_positions[m.group(1)].append(m.start())

    candidates = set()
    for path in INJECTED:
        src = strip_comments(path.read_text('utf8'))
        own = set(re.findall(r'(?:function|const|let|var|class)\s+([A-Za-z_$][A-Za-z0-9_$]*)', src))
        for m in re.finditer(r'(?<![A-Za-z0-9_$.\'"])([A-Za-z_$][A-Za-z0-9_$]*)', src):
            name = m.group(1)
            if name in KEYWORDS or name in own:
                continue
            candidates.add(name)

    old_top = build_symbols(old)
    old_top |= set(re.findall(r'(?<![A-Za-z0-9_$])[A-Za-z_$][A-Za-z0-9_$]*(?=\s+as\s)', old))
    candidates &= old_top
    candidates -= set(mapping)
    print(f'local candidates: {len(candidates)}')

    unresolved = []
    for sym in sorted(candidates):
        span = definition_span(old, sym)
        if span is None:
            unresolved.append((sym, 'no-definition'))
            continue
        body = old[span[0]:span[1]]
        lits = literals_of(body)
        # anchor on the rarest literal that occurs a handful of times
        anchors = sorted(lits, key=lambda s: len(literal_positions.get(s, [])))
        hit = None
        for anchor in anchors[:3]:
            positions = literal_positions.get(anchor, [])
            if not positions or len(positions) > 40:
                continue
            for pos in positions:
                window = new[max(0, pos - 400):pos + 400]
                if lits and len(lits & literals_of(window)) >= max(1, len(lits) - 1):
                    hit = pos
                    break
            if hit is not None:
                break
        if hit is None:
            unresolved.append((sym, 'no-anchor'))
            continue
        # find the new definition that contains this anchor
        window = new[max(0, hit - 600):hit + 600]
        best = None
        for m in re.finditer(r'(?:function\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*\(|(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*=)', window):
            name = m.group(1) or m.group(2)
            cand_body = window[m.start():]
            if lits and len(lits & literals_of(cand_body)) >= max(1, len(lits) - 1):
                best = name
                break
        if best is None or best == sym:
            unresolved.append((sym, 'ambiguous'))
            continue
        mapping[sym] = best

    OUT.write_text(json.dumps(mapping, indent=1, sort_keys=True), 'utf8')
    print(f'\ntotal mapped: {len(mapping)}  unresolved: {len(unresolved)}\n')
    for sym in sorted(mapping):
        print(f'  {sym:6} -> {mapping[sym]}')
    if unresolved:
        print('\nunresolved:')
        for sym, why in unresolved:
            print(f'  {sym:6} {why}')


if __name__ == '__main__':
    main()
