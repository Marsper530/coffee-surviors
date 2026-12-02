"""Resolve the 11-30 build symbols used by the injected scripts to 12-01.

The injected scripts (second-jobs.js, native-api.js, native-simulation-api.js)
are appended to the main bundle, so every build symbol they reference must
resolve in the bundle's top-level scope.  The 2026-12-01 build renamed nearly
every minified identifier, so the scripts need a per-build alias table.

Resolution rules, in order:

  1. Import aliases.  Both builds import the same *export names* from
     soul_linker, but under different local aliases.  If the 11-30 bundle
     bound local alias `Ie` to export `j`, then the 12-01 bundle's local
     alias for export `j` is the replacement.  This is exact: the export
     names are the stable contract, the local aliases are not.

  2. Local function definitions.  Bodies are identical apart from renamed
     identifiers, so normalising identifiers to a placeholder makes them
     comparable and yields an exact match.

  3. Local constant tables, matched by normalised literal content.

Matching runs against the *pristine* upstream 12-01 bundle
(reference/official-2026.12.01), because the prepare script rewrites a few
function bodies and would otherwise break exact body matching.
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from define_map_lib import definitions, normalise  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OLD = (ROOT / 'reference/main.js').read_text('utf8', errors='replace')
NEW = (ROOT / 'reference/official-2026.12.01/build/main-B5fPZH1M.js').read_text('utf8', errors='replace')
INJECTED = ['scripts/second-jobs.js', 'scripts/native-api.js',
            'scripts/native-simulation-api.js']

IDENT = re.compile(r'[A-Za-z_$][\w$]*')
KEYWORDS = set('''await break case catch class const continue debugger default delete do else
enum export extends false finally for function if implements import in instanceof interface let new null
package private protected public return static super switch this throw true try typeof var void while with
yield of get set async undefined NaN Infinity'''.split())

HOST_GLOBALS = set('''window document globalThis location history navigator fetch
console JSON Math Object Array String Number Boolean Date Promise Error TypeError Map Set WeakMap
WeakSet Symbol RegExp Function Intl Reflect Proxy BigInt
localStorage sessionStorage performance crypto structuredClone requestAnimationFrame
setTimeout setInterval clearTimeout clearInterval
alert prompt confirm Buffer process require module exports
import export default'''.split())


def strip_comments(src):
    src = re.sub(r'/\*.*?\*/', '', src, flags=re.S)
    src = re.sub(r'(^|[^:"\'`])//[^\n]*', r'\1', src)
    return src


def free_identifiers(src):
    """Identifiers used as values (not property names, not object keys)."""
    out = set()
    src = re.sub(r'"(?:[^"\\]|\\.)*"', '""', src)
    src = re.sub(r"'(?:[^'\\]|\\.)*'", "''", src)
    src = re.sub(r'`(?:[^`\\]|\\.)*`', '``', src)
    for m in IDENT.finditer(src):
        w = m.group(0)
        if w in KEYWORDS or w in HOST_GLOBALS:
            continue
        before = src[m.start() - 1] if m.start() else ''
        after = src[m.end()] if m.end() < len(src) else ''
        if before == '.' or after == ':':
            continue
        out.add(w)
    return out


def import_bindings(src):
    """local alias -> export name, for every static import in the bundle."""
    binds = {}
    for m in re.finditer(r'import\{([^}]*)\}from"([^"]+)"', src):
        for part in m.group(1).split(','):
            p = part.strip()
            if not p:
                continue
            if ' as ' in p:
                o, a = p.split(' as ')
                binds[a.strip()] = o.strip()
            else:
                binds[p] = p
    return binds


def local_names(src):
    names = set()
    for m in re.finditer(r'(?:const|let|var|function|class)\s+([A-Za-z_$][\w$]*)', src):
        names.add(m.group(1))
    return names


def const_tables(src):
    out = {}
    for m in re.finditer(r'(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?!\s*(?:function|async))', src):
        name = m.group(1)
        tail = src[m.end():m.end() + 3000]
        depth = 0
        end = None
        for i, ch in enumerate(tail):
            if ch in '([{':
                depth += 1
            elif ch in ')]}':
                depth -= 1
                if depth == 0 and i > 0:
                    end = i
                    break
            elif ch == ';' and depth == 0:
                end = i
                break
        if end is None or end < 3:
            continue
        norm, _ = normalise(tail[:end])
        out.setdefault(norm, []).append(name)
    return out



# Symbols whose 12-01 target cannot be derived automatically because the
# upstream build contains several functions with an identical body.  Each
# entry was confirmed by reading the 11-30 call site and the 12-01
# counterpart, not by guessing.
MANUAL = {
    'Gd': 'Vd',    # Gd(a){return HU(a)}        -> Vd(a){return GU(a)}   card sell price
    'Zd': 'R5',    # Zd(a){return j5(a)}        -> R5(a)               refineable slot
    'Km': 'Ym',    # Km(a,e,t) stage unlock     -> Ym(a,e,t)
    'qw': 'Rw',    # qw(a,e) run record         -> Rw(a,e)
    'Cl': 'Al',    # const Cl=500               -> const Al=500
    'We': 'We',    # stages table, name kept
    'Is': 'Is',    # game class alias, name kept

    # The doc store moved symbols between builds.  These two are the save
    # document loader and getter used by the injected rules adapter:
    #   11-30: Fu(doc) loads the doc, Wc() returns it
    #   12-01: Uu(doc) loads the doc, Jc() returns it
    # The alias names survived in 12-01 but were re-pointed at *different*
    # exports, so the "alias survived unchanged" rule above cannot see the
    # move: Fu is now soul_linker's c8 (the constant 200) and Wc now points
    # at the loader instead of the getter.  Both were confirmed by reading
    # the 12-01 call sites (Uu(t)/Uu({}) and sent:JSON.stringify(Jc())).
    'Fu': 'Uu',    # doc loader      -> doc loader
    'Wc': 'Jc',    # doc getter      -> doc getter
}

def main():
    old_imports = import_bindings(OLD)
    new_imports = import_bindings(NEW)
    new_locals = local_names(NEW)
    old_locals = local_names(OLD)

    # export name -> local alias in 12-01
    new_by_export = {}
    for alias, export in new_imports.items():
        new_by_export.setdefault(export, alias)

    old_defs = definitions(OLD)
    new_defs = definitions(NEW)
    new_fn_index = {}
    for name, (_s, body) in new_defs.items():
        norm, _h = normalise(body)
        new_fn_index.setdefault(norm, []).append(name)
    new_const_index = const_tables(NEW)

    used = {}
    for rel in INJECTED:
        src = strip_comments((ROOT / rel).read_text('utf8'))
        for w in free_identifiers(src):
            used.setdefault(w, set()).add(rel)

    renames = {}
    unresolved = []
    for sym in sorted(used):
        if sym in old_imports:
            export = old_imports[sym]
            if sym in new_imports:
                continue                       # alias survived unchanged
            if export in new_by_export:
                renames[sym] = new_by_export[export]
                continue
            unresolved.append((sym, f'export "{export}" has no 12-01 import alias'))
            continue
        if sym in old_defs:
            norm, holes = normalise(old_defs[sym][1])
            cands = new_fn_index.get(norm, [])
            if len(cands) == 1:
                renames[sym] = cands[0]
                continue
            if len(cands) > 1:
                unresolved.append((sym, f'function body ambiguous: {cands[:8]}'))
                continue
            cands2 = new_const_index.get(norm, [])
            if len(cands2) == 1:
                renames[sym] = cands2[0]
                continue
            unresolved.append((sym, 'no body match'))
            continue
        if sym in old_locals and sym not in new_locals:
            unresolved.append((sym, 'local const in 11-30 with no match in 12-01'))
            continue
        if sym in new_locals or sym in new_imports:
            continue
        unresolved.append((sym, 'not a build symbol'))

    # Manual overrides win over the automatic derivation.
    for sym, target in MANUAL.items():
        if sym in used:
            renames[sym] = target

    # Every rename must land on a name that actually exists in 12-01 scope.
    bad = []
    for old, new in renames.items():
        if new not in new_imports and new not in new_locals:
            bad.append((old, new, 'target missing from 12-01 scope'))
    for old, new, why in bad:
        renames.pop(old)
        unresolved.append((old, why))

    out = ROOT / 'scripts/symbol-map-1201.json'
    out.write_text(json.dumps({
        'renames': renames,
        'unresolved': dict(unresolved),
        'used': {s: sorted(v) for s, v in used.items()},
    }, indent=1, ensure_ascii=False), 'utf8')

    print(f'--- renames ({len(renames)}) ---')
    for s, t in sorted(renames.items()):
        mark = '' if s != t else '  (unchanged)'
        print(f'   {s:8} -> {t:8}   [{" ,".join(x.split("/")[-1] for x in used[s])}]{mark}')
    print(f'\n--- unresolved ({len(unresolved)}) ---')
    for s, w in unresolved:
        print(f'   {s:8} {w}')
    print(f'\n-> {out}')


if __name__ == '__main__':
    main()
