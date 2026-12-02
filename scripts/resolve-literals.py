#!/usr/bin/env python3
"""Resolve build symbols by their literal signature.

For every symbol the injected scripts use, this compares the *literals* in its
11-30 definition (numbers and string literals, in order) with the literals in
each 12-01 definition, and reports the 12-01 symbol whose literals match.

Literals are what make a match unambiguous: the ore price table
`{[Ut.phracon]:15,[Ut.emveretarcon]:40,[Ut.oridecon]:350,[Ut.elunium]:250}`
and the gacha ball list `[25761,25764,25759]` have distinct literal
sequences, so each finds exactly one counterpart.  Identifier names are
ignored entirely, which is the point: the whole failure mode being hunted is
a name that survived but was rebound to something else.

Usage: python3 scripts/resolve-literals.py [SYMBOL ...]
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

LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'|`(?:[^`\\]|\\.)*`|(?<![\w$.])\d+(?:\.\d+)?(?![\w$])')
FUNC = re.compile(r'function\s+([A-Za-z_$][\w$]*)\s*\(')
ASSIGN = re.compile(r'(?<![A-Za-z0-9_$.])([A-Za-z_$][\w$]*)\s*=(?!=)')


def literals(text):
    return tuple(m.group(0) for m in LITERAL.finditer(text))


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


def definitions(src):
    """name -> definition text (the value expression, or the function body)."""
    out = {}
    for m in FUNC.finditer(src):
        body_start = src.find('{', m.end())
        if body_start < 0:
            continue
        out.setdefault(m.group(1), src[m.start():skip_value(src, body_start)])
    for m in ASSIGN.finditer(src):
        name = m.group(1)
        if name in out:
            continue
        end = skip_value(src, m.end())
        out.setdefault(name, src[m.start():end])
    return out


def import_map(main):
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


def link_alias_fn(main_imp, link_exp):
    exp_to_local = {}
    for alias, exp in main_imp.items():
        exp_to_local[exp] = alias

    def f(local):
        for exp, loc in link_exp.items():
            if loc == local:
                return exp_to_local.get(exp, exp)
        return local
    return f


def main():
    old_imp, new_imp = import_map(OLD_MAIN), import_map(NEW_MAIN)
    old_exp, new_exp = export_map(OLD_LINK), export_map(NEW_LINK)

    old_main_defs = definitions(OLD_MAIN)
    old_link_defs = definitions(OLD_LINK)
    new_main_defs = definitions(NEW_MAIN)
    new_link_defs = definitions(NEW_LINK)

    new_alias = link_alias_fn(new_imp, new_exp)

    # index 12-01 by literal signature
    index = {}
    for name, text in new_main_defs.items():
        index.setdefault(literals(text), []).append(('main', name))
    for name, text in new_link_defs.items():
        index.setdefault(literals(text), []).append(('link', new_alias(name)))

    targets = sys.argv[1:]
    for sym in targets:
        cur = MAP.get(sym)
        # locate the 11-30 definition, main scope first
        text = old_main_defs.get(sym)
        kind = 'main'
        if text is None:
            text = old_link_defs.get(sym)
            kind = 'link'
        if text is None:
            print(f'--- {sym} ---  NOT FOUND in the 11-30 build')
            print(f'  current map: {cur!r}')
            print()
            continue
        sig = literals(text)
        cands = index.get(sig, [])
        # unique alias set
        aliases = sorted({c[1] for c in cands})
        print(f'--- {sym} ---  ({kind}, {len(sig)} literals)')
        print(f'  11-30: {text[:110]}')
        if not aliases:
            print('  12-01 candidates: NONE (literals differ — the value changed)')
        elif len(aliases) == 1:
            only = aliases[0]
            ok = cur == only
            print(f'  => {sym} -> {only}   current map: {cur!r}   '
                  f'{"ok" if ok else "*** MISMATCH ***"}')
        else:
            print(f'  12-01 candidates: {aliases}')
            print(f'  current map: {cur!r}')
        print()


if __name__ == '__main__':
    main()
