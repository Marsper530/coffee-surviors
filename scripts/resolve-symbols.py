#!/usr/bin/env python3
"""Resolve arbitrary 11-30 build symbols to their 12-01 names.

`alias-map.py` derives the map for the symbols used by the injected
scripts.  The rule harnesses added by upstream 6c3e015 (the equipment,
story and authority checks) re-export *bundle* symbols from the generated
native engine, and they were written against the 11-30 build.  The 12-01
build renamed nearly every one of those symbols, so the harnesses have to
name the 12-01 symbols instead.

The three matching rules of alias-map.py are reused verbatim: linker
symbols are matched by definition, local bindings by declaration chain,
and module-scope functions by body.  Nothing here is guessed by hand.

Usage:
    python3 scripts/resolve-symbols.py RI G5 lI ...
"""
import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from module_map_lib import module_chains, module_imports, normalise_text  # noqa: E402

# alias-map.py has a hyphen in its name, so it cannot be imported normally.
_spec = importlib.util.spec_from_file_location('alias_map', HERE / 'alias-map.py')
alias_map = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(alias_map)

OLD = alias_map.OLD
NEW = alias_map.NEW


def build_indexes():
    old_imports = module_imports(OLD)
    new_imports = module_imports(NEW)
    old_exports = alias_map.export_map(alias_map.OLD_LINK)
    new_exports = alias_map.export_map(alias_map.NEW_LINK)

    new_by_export = {}
    for alias, export in new_imports.items():
        new_by_export.setdefault(export, alias)

    new_link_index = {}
    for export, local in new_exports.items():
        text = alias_map.definition(alias_map.NEW_LINK, local)
        if text is None:
            continue
        new_link_index.setdefault(normalise_text(text), []).append(export)

    old_chain_of = {}
    for names, body, _start in module_chains(OLD):
        for n in names:
            old_chain_of.setdefault(n, (names, body))

    old_fn_text = {}
    import re
    for m in re.finditer(r'function\s+([A-Za-z_$][\w$]*)\s*\(', OLD):
        name = m.group(1)
        brace = OLD.find('{', m.end())
        if brace < 0:
            continue
        old_fn_text.setdefault(name, OLD[brace:alias_map._match_brace(OLD, brace)])

    return (old_imports, old_exports, new_by_export, new_link_index,
            old_chain_of, old_fn_text)


def resolve(sym, ctx):
    (old_imports, old_exports, new_by_export, new_link_index,
     old_chain_of, old_fn_text) = ctx

    # rule 1: soul-linker symbol, matched by definition
    if sym in old_imports:
        export = old_imports[sym]
        local = old_exports.get(export)
        text = alias_map.definition(alias_map.OLD_LINK, local) if local else None
        if text is None:
            return None, f'linker export "{export}" not found'
        cands = new_link_index.get(normalise_text(text), [])
        if export in cands:
            cands = [export]
        aliases = {new_by_export.get(e, e) for e in cands}
        if len(aliases) == 1:
            return next(iter(aliases)), 'linker'
        if not cands:
            return None, f'linker export "{export}": no content match'
        return None, f'linker export "{export}": ambiguous'

    # rule 2: local binding, matched by declaration chain
    hit = old_chain_of.get(sym)
    if hit is not None:
        names, body = hit
        cands = alias_map.chain_index(NEW).get(normalise_text(body), [])
        if len(cands) == 1:
            new_names = cands[0]
            if len(new_names) == len(names):
                return dict(zip(names, new_names))[sym], 'chain'
            return None, 'chain length changed'
        if not cands:
            return None, 'chain not found in 12-01'
        return None, f'chain ambiguous: {len(cands)} candidates'

    # rule 3: module-scope function, matched by body
    body = old_fn_text.get(sym)
    if body is not None:
        cands = alias_map.function_index(NEW).get(normalise_text(body), [])
        if len(cands) == 1:
            return cands[0], 'function'
        if not cands:
            return None, 'function body not found in 12-01'
        return None, f'function body ambiguous: {len(cands)} candidates'

    return None, 'no module-scope declaration found'


def main():
    symbols = sys.argv[1:]
    if not symbols:
        print('usage: resolve-symbols.py SYM...', file=sys.stderr)
        return 2
    ctx = build_indexes()
    for sym in symbols:
        target, how = resolve(sym, ctx)
        if target:
            print(f'{sym:8} -> {target:8}  ({how})')
        else:
            print(f'{sym:8} !! {how}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
