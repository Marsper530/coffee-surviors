#!/usr/bin/env python3
"""Resolve the injected scripts' build symbols to their 12-01 names.

The injected scripts are appended to the main bundle, so a symbol they
reference resolves in the bundle's module scope.  Module scope is what makes
this safe: a name that also exists as a function-local elsewhere in the
bundle is a different binding, and renaming to that would silently change
behaviour.

Resolution is by *content*, not by name:

  1. find the 11-30 module-scope binding (this catches `const Ut={...},cb={...}`
     and bare `bu=7555` assignments that a `const name` regex misses),
  2. blank the identifiers but keep every literal,
  3. find the 12-01 module-scope binding with identical content,
  4. report the name the injected script must use.

For a symbol that 11-30 imports from soul_linker, the definition lives in the
soul_linker bundle, so both sides are compared there and the reported name is
the 12-01 *main-local alias* of the matching export.

Usage: python3 scripts/resolve-module.py [SYMBOL ...]
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from module_map_lib import (module_bindings, module_imports,  # noqa: E402
                             normalise_text)

ROOT = Path(__file__).resolve().parents[1]
OLD_MAIN = (ROOT / 'reference/main.js').read_text('utf8', errors='replace')
NEW_MAIN = (ROOT / 'reference/official-2026.12.01/build/main-B5fPZH1M.js').read_text('utf8', errors='replace')
OLD_LINK = (ROOT / 'reference/shared.js').read_text('utf8', errors='replace')
NEW_LINK = (ROOT / 'reference/official-2026.12.01/build/soul_linker-JI7_ZzFw.js').read_text('utf8', errors='replace')
MAP = json.loads((ROOT / 'scripts/symbol-map-1201.json').read_text('utf8'))['renames']


def export_map(link):
    """export name -> local name inside the linker bundle."""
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


def build(src_main, src_link, link_side_alias):
    """-> (main_bindings, link_bindings, link_local_by_name)."""
    main_b = module_bindings(src_main)
    link_b = module_bindings(src_link)
    return main_b, link_b


def main():
    old_main_b = module_bindings(OLD_MAIN)
    old_link_b = module_bindings(OLD_LINK)
    new_main_b = module_bindings(NEW_MAIN)
    new_link_b = module_bindings(NEW_LINK)

    old_imp = module_imports(OLD_MAIN)
    new_imp = module_imports(NEW_MAIN)
    old_exp = export_map(OLD_LINK)
    new_exp = export_map(NEW_LINK)

    # 12-01 index: normalised content -> candidate names to use in main scope
    index = {}
    for name, (kind, text) in new_main_b.items():
        if kind != 'local':
            continue
        index.setdefault(normalise_text(text), []).append(name)
    # soul_linker bindings, reported under their 12-01 main-local alias
    export_to_alias = {}
    for alias, exp in new_imp.items():
        export_to_alias.setdefault(exp, alias)
    for exp, local in new_exp.items():
        if local not in new_link_b:
            continue
        kind, text = new_link_b[local]
        if kind != 'local':
            continue
        alias = export_to_alias.get(exp, exp)
        index.setdefault(normalise_text(text), []).append(alias)

    targets = sys.argv[1:]
    for sym in targets:
        cur = MAP.get(sym)
        # 11-30 definition
        scope = None
        text = None
        if sym in old_imp:
            exp = old_imp[sym]
            local = old_exp.get(exp)
            if local and local in old_link_b:
                scope = 'link'
                text = old_link_b[local][1]
        if text is None and sym in old_main_b:
            scope = 'main'
            text = old_main_b[sym][1]
        if text is None:
            print(f'{sym:6}  *** not found in the 11-30 module scope ***')
            continue
        key = normalise_text(text)
        cands = sorted(set(index.get(key, [])))
        print(f'{sym:6} [{scope:4}]  -> {", ".join(cands) if cands else "NO MATCH"}'
              f'   map={cur!r}')
        if len(cands) == 1:
            only = cands[0]
            print(f'       {"ok" if cur == only else "*** MISMATCH -> use " + only + " ***"}')
        elif cands:
            print(f'       ambiguous; current map {cur!r}')


if __name__ == '__main__':
    main()
