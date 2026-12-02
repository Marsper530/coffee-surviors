#!/usr/bin/env python3
"""Prototype: derive the 12-01 alias table using module-scope bindings."""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from module_map_lib import (module_bindings, module_imports,  # noqa: E402
                             normalise_text)

ROOT = Path(__file__).resolve().parents[1]
OLD = (ROOT / 'reference/main.js').read_text('utf8', errors='replace')
NEW = (ROOT / 'reference/official-2026.12.01/build/main-B5fPZH1M.js').read_text('utf8', errors='replace')
OLD_LINK = (ROOT / 'reference/shared.js').read_text('utf8', errors='replace')
NEW_LINK = (ROOT / 'reference/official-2026.12.01/build/soul_linker-JI7_ZzFw.js').read_text('utf8', errors='replace')
INJECTED = ['scripts/second-jobs.js', 'scripts/native-api.js',
            'scripts/native-simulation-api.js']
CURRENT = json.loads((ROOT / 'scripts/symbol-map-1201.json').read_text('utf8'))['renames']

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


def free_identifiers(src):
    out = set()
    src = re.sub(r'"(?:[^"\\]|\\.)*"', '""', src)
    src = re.sub(r"'(?:[^'\\]|\\.)*'", "''", src)
    src = re.sub(r'`(?:[^`\\]|\\.)*`', '``', src)
    for m in re.finditer(r'[A-Za-z_$][\w$]*', src):
        w = m.group(0)
        if w in KEYWORDS or w in HOST_GLOBALS:
            continue
        before = src[m.start() - 1] if m.start() else ''
        after = src[m.end()] if m.end() < len(src) else ''
        if before == '.' or after == ':':
            continue
        out.add(w)
    return out


def export_map(link):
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


def main():
    old_imp, new_imp = module_imports(OLD), module_imports(NEW)
    old_exp, new_exp = export_map(OLD_LINK), export_map(NEW_LINK)
    old_main = module_bindings(OLD)
    old_link = module_bindings(OLD_LINK)
    new_main = module_bindings(NEW)
    new_link = module_bindings(NEW_LINK)

    export_to_alias = {}
    for alias, exp in new_imp.items():
        export_to_alias.setdefault(exp, alias)

    # 12-01 index by normalised content -> names usable in main scope
    index = {}
    for name, (kind, text) in new_main.items():
        if kind == 'local':
            index.setdefault(normalise_text(text), set()).add(name)
    for exp, local in new_exp.items():
        if local not in new_link:
            continue
        kind, text = new_link[local]
        if kind != 'local':
            continue
        index.setdefault(normalise_text(text), set()).add(
            export_to_alias.get(exp, exp))

    used = set()
    for rel in INJECTED:
        used |= free_identifiers((ROOT / rel).read_text('utf8'))

    renames, unresolved = {}, []
    for sym in sorted(used):
        if sym in old_imp:
            export = old_imp[sym]
            if sym in new_imp and new_imp[sym] == export:
                continue
            local = old_exp.get(export)
            if local and local in old_link:
                key = normalise_text(old_link[local][1])
                cands = {c for c in index.get(key, set())
                         if c in new_main or c in new_imp}
                if len(cands) == 1:
                    renames[sym] = next(iter(cands))
                    continue
                if not cands:
                    unresolved.append((sym, f'export {export}: no content match'))
                    continue
            unresolved.append((sym, f'export {export}: ambiguous'))
            continue
        if sym in old_main:
            key = normalise_text(old_main[sym][1])
            cands = {c for c in index.get(key, set())
                     if c in new_main or c in new_imp}
            if len(cands) == 1:
                renames[sym] = next(iter(cands))
                continue
            if not cands:
                unresolved.append((sym, 'no content match'))
                continue
            unresolved.append((sym, f'ambiguous: {sorted(cands)[:6]}'))
            continue
        if sym in new_main or sym in new_imp:
            continue
        unresolved.append((sym, 'not a build symbol'))

    print(f'--- derived ({len(renames)}) ---')
    changed = []
    for s, t in sorted(renames.items()):
        cur = CURRENT.get(s)
        flag = 'ok' if cur == t else f'CHANGED (current {cur!r})'
        if cur != t:
            changed.append((s, cur, t))
        print(f'   {s:8} -> {t:8}   {flag}')
    print(f'\n--- unresolved ({len(unresolved)}) ---')
    for s, w in unresolved:
        print(f'   {s:8} {w}')
    print(f'\n--- differ from current map ({len(changed)}) ---')
    for s, cur, t in changed:
        print(f'   {s:8} {cur!r} -> {t!r}')


main()
