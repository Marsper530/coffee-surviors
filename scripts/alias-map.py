#!/usr/bin/env python3
"""Resolve the 11-30 build symbols used by the injected scripts to 12-01.

The injected scripts (second-jobs.js, native-api.js, native-simulation-api.js)
are appended to the main bundle, so every build symbol they reference must
resolve in the bundle's *module* scope.  Module scope is what makes this
safe: a name that also exists as a function-local elsewhere in the bundle is
a different binding, and renaming to that would silently change behaviour.

Two rules, in order.

  1. Soul-linker symbols, matched by content.

     Both builds import the same *export names* from soul_linker, but the
     export a name refers to can change, and the export names themselves get
     reassigned between builds.  The stable identity of a linker symbol is
     therefore its *definition*, not its export name: the 11-30 linker
     definition is matched against the 12-01 linker definitions, and the
     replacement is the local alias the 12-01 main bundle gives the
     matching export.

     This matters concretely.  The save-document loader and getter were
     linker exports dC and dD in 11-30, and dD and dE in 12-01 — the exports
     shifted.  Matching by export name gives the wrong answer twice over;
     matching by definition gives the loader and getter correctly.

  2. Local bindings, matched by declaration chain.

     Minified bundles pack many bindings into one statement:

         const Ut={...},cb={...},y_=[...],xl=60;
         ...vi=[...],bu=7555;

     A single value like `Tr=100` is not unique in a bundle this size, but
     the chain it belongs to is: the neighbouring declarations travel with it
     when the build is rebuilt.  Chains are compared with identifiers blanked
     and literals kept, and matched member-wise.

     Rule 2 matters more than it looks.  The 12-01 build reuses names: `cb`
     is still a module binding there, but it is now an unrelated empty
     array, so the injected script's `cb` (the ore price table) silently
     became the wrong table.  Chain matching catches that, because the whole
     chain moved together.

Matching runs against the *pristine* upstream 12-01 bundle
(reference/official-2026.12.01), because the prepare script rewrites a few
function bodies and would otherwise break exact matching.

Entries in MANUAL are applied last and win.  Each one was confirmed by
reading the 11-30 call site and the 12-01 counterpart, not by guessing.
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from module_map_lib import module_chains, module_imports, normalise_text  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OLD = (ROOT / 'reference/main.js').read_text('utf8', errors='replace')
NEW = (ROOT / 'reference/official-2026.12.01/build/main-B5fPZH1M.js').read_text('utf8', errors='replace')
OLD_LINK = (ROOT / 'reference/shared.js').read_text('utf8', errors='replace')
NEW_LINK = (ROOT / 'reference/official-2026.12.01/build/soul_linker-JI7_ZzFw.js').read_text('utf8', errors='replace')
INJECTED = ['scripts/second-jobs.js', 'scripts/native-api.js',
            'scripts/native-simulation-api.js', 'scripts/story-save.js']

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

MANUAL = {
    'Gd': 'Vd',    # Gd(a){return HU(a)}        -> Vd(a){return GU(a)}   card sell price
    'Zd': 'au',    # Zd(a){return j5(a)}        -> au(a){return R5(a)}   refineable slot
    'Km': 'Ym',    # Km(a,e,t) stage unlock     -> Ym(a,e,t)
    'qw': 'Rw',    # qw(a,e) run record         -> Rw(a,e)
    'Cl': 'Al',    # const Cl=500               -> const Al=500
    'wb': 'Sb',    # const wb=200               -> const Sb=200   spec reset price
    'We': 'We',    # stages table, name kept
    'Is': 'Is',    # game class alias, name kept
    # Skill tables and the summon registry.  Their bodies are large object
    # literals, so declaration-chain matching does not apply; each entry was
    # confirmed by comparing the table's own top-level keys and the call
    # sites that read them.
    'Sc': 'Ec',    # const Sc={eclipse:...}  -> const Ec={eclipse:...}   skill table
    'WF': 'QF',    # const WF={kobold_leader:[...]} -> const QF={...}      skill table
    'w1': 'S1',    # const w1={gef_argiope:[...]} -> const S1={...}       skill table
    '_h': 'Dh',    # const _h=new Map          -> const Dh=new Map        summon registry
    # Linker symbols whose 12-01 body drifted, so content matching failed
    # and they silently bound to an unrelated same-named export.
    'PE': 'BE',    # quality roll   Xb -> Jb   (12-01 main alias of export dl)
    'sy': 'ry',    # drop rate      OX -> QX   (12-01 main alias of export g4)
    'Or': 'Fr',    # quality tier 2 SU -> TU   (12-01 main alias of export cA)
    'ay': 'iy',    # quality tier 1 MJ -> qJ   (12-01 main alias of export g2)
    # The story-reward protocol module (scripts/story-save.js) reads the
    # account-local meta store and the guest flag.  Both moved in 12-01.
    'Wt': 'Kt',    # account meta getter  const Wt=a=>Ji -> const Kt=a=>Ji
    'Tt': 'Mt',    # guest/offline flag   export cS (yX) -> export cT (EX)
    'Ot': 'Rt',    # HTTP error class     class Ot extends Error -> class Rt
    # The tower upgrade table.  Both builds hold the same twenty entries
    # with the same ids, but the name moved and the old name was taken by
    # an unrelated constant in 12-01, so content matching could not find
    # it and the symbol silently bound to that constant.  The tower
    # upgrade then threw on every click instead of buying the upgrade.
    'jf': 'Rf',    # const jf=[{id:"damage",...}] -> const Rf=[{id:"damage",...}]
}


def strip_comments(src):
    src = re.sub(r'/\*.*?\*/', '', src, flags=re.S)
    src = re.sub(r'(^|[^:"\'`])//[^\n]*', r'\1', src)
    return src


def strip_regex_literals(src):
    """Blank out regex literals so their contents are not read as identifiers.

    A character class such as ``[a-zA-Z0-9_-]`` is not code, but the
    scanner would read ``zA`` and ``Z0`` inside it as two ordinary
    identifiers and match them against unrelated build symbols.  Renaming
    those then corrupts the pattern into an invalid range, so the literal
    has to be removed before the symbol scan.

    A slash only starts a regex where a value may begin: after an
    operator, an opening bracket, a comma or the start of the input.  A
    slash after an identifier, a literal or a closing bracket is
    division.
    """
    out = []
    i = 0
    n = len(src)
    while i < n:
        c = src[i]
        if c == '/' and _regex_can_start(src, i):
            j = _skip_regex(src, i)
            if j > i:
                # Replace the literal with spaces of the same length so that
                # every following offset stays valid and no token is joined
                # to its neighbour.
                out.append(' ' * (j - i))
                i = j
                continue
        out.append(c)
        i += 1
    return ''.join(out)


def _regex_can_start(src, i):
    """True when the slash at ``i`` begins a regex literal, not division."""
    k = i - 1
    while k >= 0 and src[k] in ' \t\n\r':
        k -= 1
    if k < 0:
        return True
    c = src[k]
    if c in '([{,;=:!&|?+-*%^~<>':
        return True
    if c == '/':
        # A comment was already stripped, so this is division or a regex
        # after a keyword; treat the keyword case below separately.
        return False
    # After a word character it is division, unless that word is a keyword
    # that can precede an expression (`return`, `typeof`, `case`, ...).
    j = k
    while j >= 0 and (src[j].isalnum() or src[j] in '_$'):
        j -= 1
    word = src[j + 1:k + 1]
    return word in KEYWORDS


def _skip_regex(src, i):
    """Return the index just past the regex literal starting at ``i``."""
    n = len(src)
    j = i + 1
    in_class = False
    while j < n:
        c = src[j]
        if c == '\\':
            j += 2
            continue
        if c == '[':
            in_class = True
        elif c == ']':
            in_class = False
        elif c == '/' and not in_class:
            j += 1
            while j < n and src[j] in 'gimsuyd':
                j += 1
            return j
        elif c in '\n':
            return i
        j += 1
    return i


def free_identifiers(src):
    """Identifiers used as values (not property names, not object keys)."""
    out = set()
    src = re.sub(r'"(?:[^"\\]|\\.)*"', '""', src)
    src = re.sub(r"'(?:[^'\\]|\\.)*'", "''", src)
    src = re.sub(r'`(?:[^`\\]|\\.)*`', '``', src)
    # A regex literal is not code: its contents must not be read as symbols.
    src = strip_regex_literals(src)
    for m in IDENT.finditer(src):
        w = m.group(0)
        if w in KEYWORDS or w in HOST_GLOBALS:
            continue
        before = src[m.start() - 1] if m.start() else ''
        after = src[m.end()] if m.end() < len(src) else ''
        if before == '.':
            # `a.b` is a property access, but `...b` is a spread of a real
            # binding.  Treating the spread as a property access hid build
            # symbols (Eh, the gear constructor) from the map.
            if src[m.start() - 2:m.start()] != '..':
                continue
        # `key:` is an object key, but `?key:` is the true branch of a ternary.
        # Skipping the latter hid real build symbols (Or, ay) from the map.
        if after == ':':
            prev = src[:m.start()].rstrip()
            if not prev.endswith('?'):
                continue
        out.add(w)
    return out


def export_map(link):
    """export name -> local name inside the soul_linker bundle."""
    out = {}
    m = re.search(r'export\{([^}]*)\}', link)
    if not m:
        return out
    for part in m.group(1).split(','):
        part = part.strip()
        if ' as ' in part:
            loc, exp = part.split(' as ')
            out[exp.strip()] = loc.strip()
        elif part:
            out[part] = part
    return out


def _match_brace(src, open_idx):
    depth = 0
    i = open_idx
    n = len(src)
    while i < n:
        c = src[i]
        if c in '"\'':
            q = c
            i += 1
            while i < n and src[i] != q:
                i += 2 if src[i] == '\\' else 1
        elif c == '`':
            i += 1
            while i < n and src[i] != '`':
                i += 2 if src[i] == '\\' else 1
        elif c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return n


def _value_end(src, i):
    n = len(src)
    depth = 0
    while i < n:
        c = src[i]
        if c in '"\'':
            q = c
            i += 1
            while i < n and src[i] != q:
                i += 2 if src[i] == '\\' else 1
            i += 1
            continue
        if c == '`':
            i += 1
            while i < n and src[i] != '`':
                i += 2 if src[i] == '\\' else 1
            i += 1
            continue
        if c in '{[(':
            depth += 1
        elif c in '}])':
            if depth == 0:
                return i
            depth -= 1
        elif depth == 0 and c in ',;\n':
            return i
        i += 1
    return n


def definition(src, name):
    """The complete definition text of `name` in `src`, or None."""
    m = re.search(r'function\s+' + re.escape(name) + r'\s*\(', src)
    if m:
        brace = src.find('{', m.end())
        if brace >= 0:
            return src[m.start():_match_brace(src, brace)]
    m = re.search(r'(?<![A-Za-z0-9_$.])' + re.escape(name) + r'\s*=(?!=)', src)
    if m:
        return src[m.start():_value_end(src, m.end())]
    return None


def chain_index(src):
    """normalised chain body -> list of member lists."""
    idx = {}
    for names, body, _start in module_chains(src):
        idx.setdefault(normalise_text(body), []).append(names)
    return idx


def function_index(src):
    """normalised function body -> list of function names."""
    idx = {}
    for m in re.finditer(r'function\s+([A-Za-z_$][\w$]*)\s*\(', src):
        name = m.group(1)
        brace = src.find('{', m.end())
        if brace < 0:
            continue
        body = src[brace:_match_brace(src, brace)]
        idx.setdefault(normalise_text(body), []).append(name)
    return idx


def main():
    old_imports = module_imports(OLD)
    new_imports = module_imports(NEW)
    old_exports = export_map(OLD_LINK)
    new_exports = export_map(NEW_LINK)

    # export name -> the local alias the 12-01 main bundle gives it
    new_by_export = {}
    for alias, export in new_imports.items():
        new_by_export.setdefault(export, alias)

    # 12-01 linker definitions, keyed by normalised content
    new_link_index = {}
    for export, local in new_exports.items():
        text = definition(NEW_LINK, local)
        if text is None:
            continue
        new_link_index.setdefault(normalise_text(text), []).append(export)

    old_chain_of = {}
    for names, body, _start in module_chains(OLD):
        for n in names:
            old_chain_of.setdefault(n, (names, body))
    new_index = chain_index(NEW)

    # 12-01 module-scope functions, matched by normalised body
    new_fn_index = function_index(NEW)
    old_fn_text = {}
    for m in re.finditer(r'function\s+([A-Za-z_$][\w$]*)\s*\(', OLD):
        name = m.group(1)
        brace = OLD.find('{', m.end())
        if brace < 0:
            continue
        old_fn_text.setdefault(name, OLD[brace:_match_brace(OLD, brace)])

    used = {}
    for rel in INJECTED:
        src = strip_comments((ROOT / rel).read_text('utf8'))
        for w in free_identifiers(src):
            used.setdefault(w, set()).add(rel)

    renames = {}
    unresolved = []
    for sym in sorted(used):
        # ---- rule 1: a soul_linker symbol, matched by definition -------
        if sym in old_imports:
            export = old_imports[sym]
            local = old_exports.get(export)
            text = definition(OLD_LINK, local) if local else None
            if text is None:
                unresolved.append((sym, f'linker export "{export}" not found'))
                continue
            cands = new_link_index.get(normalise_text(text), [])
            # Prefer the export whose *name* is unchanged: identical bodies do
            # occur (the linker has several one-line helpers with the same
            # shape), and a surviving export name is the stronger identity.
            if export in cands:
                cands = [export]
            aliases = {new_by_export.get(e, e) for e in cands}
            if len(aliases) == 1:
                renames[sym] = next(iter(aliases))
                continue
            if not cands:
                unresolved.append((sym, f'linker export "{export}": no content match'))
                continue
            unresolved.append((sym, f'linker export "{export}": ambiguous'))
            continue

        # ---- rule 2: a local binding, matched by declaration chain -----
        hit = old_chain_of.get(sym)
        if hit is not None:
            names, body = hit
            cands = new_index.get(normalise_text(body), [])
            if len(cands) == 1:
                new_names = cands[0]
                if len(new_names) == len(names):
                    renames[sym] = dict(zip(names, new_names))[sym]
                    continue
                unresolved.append((sym, 'chain length changed'))
                continue
            if not cands:
                unresolved.append((sym, 'chain not found in 12-01'))
                continue
            unresolved.append((sym, f'chain ambiguous: {len(cands)} candidates'))
            continue

        # ---- rule 3: a module-scope function, matched by body ----------
        body = old_fn_text.get(sym)
        if body is not None:
            cands = new_fn_index.get(normalise_text(body), [])
            if len(cands) == 1:
                renames[sym] = cands[0]
                continue
            if not cands:
                unresolved.append((sym, 'function body not found in 12-01'))
                continue
            unresolved.append((sym, f'function body ambiguous: {len(cands)} candidates'))
            continue

        unresolved.append((sym, 'no module-scope declaration found'))

    # Manual overrides win over the automatic derivation.
    for sym, target in MANUAL.items():
        if sym in used:
            renames[sym] = target

    # Every rename must land on a name that exists in the 12-01 build.
    # A name is usable if the 12-01 main bundle imports it, or defines it
    # (as a function or as an assignment).  Checking only the multi-declarator
    # chains would miss plain function declarations such as `Au` -> `Pu`.
    new_imports_set = set(new_imports)

    def usable(name):
        if name in new_imports_set:
            return True
        if definition(NEW, name) is not None:
            return True
        # A class declaration is a module-scope binding too.  The HTTP error
        # class moved from Ot to Rt, and Rt is declared with `class`, which
        # `definition()` does not recognise.
        if re.search(r'(?<![A-Za-z0-9_$])class\s+' + re.escape(name) + r'(?![A-Za-z0-9_$])', NEW):
            return True
        # a soul_linker export alias, e.g. a function that only exists there
        return name in set(new_by_export.values())

    for old, new in list(renames.items()):
        if not usable(new):
            renames.pop(old)
            unresolved.append((old, f'target "{new}" missing from 12-01 scope'))

    out = ROOT / 'scripts/symbol-map-1201.json'
    out.write_text(json.dumps({
        'renames': renames,
        'unresolved': dict(unresolved),
        'used': {s: sorted(v) for s, v in used.items()},
    }, indent=1, ensure_ascii=False), 'utf8')

    print(f'--- renames ({len(renames)}) ---')
    for s, t in sorted(renames.items()):
        mark = '' if s != t else '  (unchanged)'
        print(f'   {s:8} -> {t:8}   [{",".join(x.split("/")[-1] for x in used[s])}]{mark}')
    print(f'\n--- unresolved ({len(unresolved)}) ---')
    for s, w in unresolved:
        print(f'   {s:8} {w}')


if __name__ == '__main__':
    main()
