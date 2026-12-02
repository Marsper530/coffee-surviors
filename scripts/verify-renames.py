#!/usr/bin/env python3
"""Verify candidate 12-01 names for the injected scripts' build symbols.

Scope matters.  The injected scripts are appended to the *main* bundle, so a
symbol they reference resolves to a main-local name.  Some of those names are
imports of soul_linker exports:

    import{ca as Wv, ...} from"./soul_linker-....js"

so `Wv` is a main-local alias for whatever soul_linker export `ca` is.  When
the export is renamed, the alias changes too, and the definition to compare is
the soul_linker one — but the *name to use* is the 12-01 main-local alias.

This script therefore resolves, for each symbol:

  old main-local name -> (kind, definition text, underlying export)
  new candidate       -> (kind, definition text, underlying export)

and compares the complete definitions with identifiers blanked but literals
kept.  It then reports the name the injected script must use in the 12-01
build: a main-local name, or the 12-01 main-local alias of the export.

Usage: python3 scripts/verify-renames.py OLD NEW [OLD NEW ...]
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OLD_MAIN = (ROOT / 'reference/main.js').read_text('utf8', errors='replace')
NEW_MAIN = (ROOT / 'reference/official-2026.12.01/build/main-B5fPZH1M.js').read_text('utf8', errors='replace')
OLD_LINK = (ROOT / 'reference/shared.js').read_text('utf8', errors='replace')
NEW_LINK = (ROOT / 'reference/official-2026.12.01/build/soul_linker-JI7_ZzFw.js').read_text('utf8', errors='replace')
MAP = json.loads((ROOT / 'scripts/symbol-map-1201.json').read_text('utf8'))['renames']

KEYWORDS = set('''await break case catch class const continue debugger default delete do else
export extends false finally for function if implements import in instanceof let new null
package private protected public return static super switch this throw true try typeof var void while
yield of get set async undefined NaN Infinity'''.split())
IDENT = re.compile(r'[A-Za-z_$][\w$]*')


def strict(text):
    text = IDENT.sub(lambda m: m.group(0) if m.group(0) in KEYWORDS else 'X', text)
    return re.sub(r'\s+', ' ', text).strip()


def skip_value(src, i):
    n = len(src)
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
            depth = 0
            while i < n:
                d = src[i]
                if d in '"\'':
                    q = d
                    i += 1
                    while i < n and src[i] != q:
                        i += 2 if src[i] == '\\' else 1
                elif d == '`':
                    i += 1
                    while i < n and src[i] != '`':
                        i += 2 if src[i] == '\\' else 1
                elif d in '{[(':
                    depth += 1
                elif d in '}])':
                    depth -= 1
                    if depth == 0:
                        return i + 1
                i += 1
            return n
        if c in ';,\n':
            return i
        i += 1
    return n


def full_definition(src, name):
    """Complete definition text of `name` (function body or assigned value)."""
    m = re.search(r'function\s+' + re.escape(name) + r'\s*\(', src)
    if m:
        brace = src.find('{', m.end())
        if brace >= 0:
            return src[m.start():skip_value(src, brace)]
    m = re.search(r'(?<![A-Za-z0-9_$.])' + re.escape(name) + r'\s*=(?!=)', src)
    if m:
        return src[m.start():skip_value(src, m.end())]
    return None


def import_map(main):
    """main-local alias -> soul_linker export name."""
    out = {}
    for m in re.finditer(r'import\{([^}]*)\}from"\./(soul_linker[^"]*)"', main):
        for part in m.group(1).split(','):
            part = part.strip()
            if ' as ' in part:
                exp, loc = part.split(' as ')
                out[loc.strip()] = exp.strip()
            elif part:
                out[part] = part
    return out


def export_map(link):
    """soul_linker export name -> its local name inside the linker bundle."""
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


def resolve(name, main, link, main_imp, link_exp):
    """-> (kind, definition text, underlying export or None)."""
    # a main-local alias for a soul_linker export?
    if name in main_imp:
        export = main_imp[name]
        local = link_exp.get(export)
        if local:
            d = full_definition(link, local)
            if d is not None:
                return 'link', d, export
    d = full_definition(main, name)
    if d is not None:
        return 'main', d, None
    d = full_definition(link, name)
    if d is not None:
        return 'link', d, None
    return None, None, None


def main_name_for(kind, export, new_main, new_link, new_imp, new_exp):
    """The name the injected script must use in the 12-01 build."""
    if kind == 'main':
        return export  # already a main-local name
    # link symbol: find the 12-01 main-local alias of the same export
    if export is None:
        return None
    for alias, exp in new_imp.items():
        if exp == export:
            return alias
    return new_exp.get(export)


def main():
    args = sys.argv[1:]
    if len(args) % 2:
        print('usage: verify-renames.py OLD NEW [OLD NEW ...]')
        sys.exit(1)
    old_imp, new_imp = import_map(OLD_MAIN), import_map(NEW_MAIN)
    old_exp, new_exp = export_map(OLD_LINK), export_map(NEW_LINK)

    problems = 0
    for i in range(0, len(args), 2):
        old, new = args[i], args[i + 1]
        o_kind, o_def, o_export = resolve(old, OLD_MAIN, OLD_LINK, old_imp, old_exp)
        if o_def is None:
            print(f'{old:6} -> {new:6}  *** {old} not found in the 11-30 build ***')
            problems += 1
            continue
        n_kind, n_def, n_export = resolve(new, NEW_MAIN, NEW_LINK, new_imp, new_exp)
        if n_def is None:
            print(f'{old:6} -> {new:6}  *** {new} not found in the 12-01 build ***')
            problems += 1
            continue
        same = strict(o_def) == strict(n_def)
        # the name the injected script must use
        use = new if n_kind == 'main' else main_name_for(
            'link', n_export, NEW_MAIN, NEW_LINK, new_imp, new_exp)
        cur = MAP.get(old)
        verdict = 'MATCH  ' if same else 'DIFFER '
        note = 'map ok' if cur == use else f'map currently {cur!r}'
        print(f'{old:6} -> {use!s:6}  {verdict}  '
              f'11-30:{o_kind}({o_export or "-"}) 12-01:{n_kind}({n_export or "-"})   {note}')
        if not same:
            problems += 1
            print(f'        11-30: {o_def[:160]}')
            print(f'        12-01: {n_def[:160]}')
    print()
    print(f'{len(args) // 2} pairs checked, {problems} needing attention')


if __name__ == '__main__':
    main()
