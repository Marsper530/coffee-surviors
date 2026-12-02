#!/usr/bin/env python3
"""Resolve the injected scripts' build symbols to their 12-01 names by content.

The injected scripts (native-api.js, native-simulation-api.js, second-jobs.js)
reference symbols that live in the official build.  The 12-01 upgrade renamed
many of them, and the alias mapper works by *name*, so a rename that collides
with a surviving name silently rebinds the reference to a different thing.

This resolver ignores names.  For every symbol the injected scripts use it:

  1. locates the 11-30 binding, keeping the whole *declaration run* it sits in
     (minified code packs `a=[..],b=[[..]],c=7555` into one statement, and the
     siblings matter: a table and its price constant travel together),
  2. blanks identifiers but keeps every literal verbatim,
  3. finds the 12-01 run with identical content,
  4. reports the member-wise rename.

Keeping literals verbatim is what makes this exact: two tables with the same
shape but different numbers do not match.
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
ASSIGN = re.compile(r'(?<![A-Za-z0-9_$.])([A-Za-z_$][\w$]*)\s*=(?!=)')


def strict(body):
    text = IDENT.sub(lambda m: m.group(0) if m.group(0) in KEYWORDS else 'X', body)
    return re.sub(r'\s+', ' ', text).strip()


def skip_value(src, i):
    """End index of the value expression starting at i."""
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


def decl_runs(src):
    """-> list of (members, body).  A run is a comma-separated `name=value` chain."""
    out = []
    i = 0
    n = len(src)
    while i < n:
        m = ASSIGN.search(src, i)
        if not m:
            break
        members = [(m.group(1), src[m.start():skip_value(src, m.end())])]
        j = skip_value(src, m.end())
        while j < n and src[j] == ',':
            k = j + 1
            while k < n and src[k] in ' \t':
                k += 1
            m2 = ASSIGN.match(src, k)
            if not m2:
                break
            vend = skip_value(src, m2.end())
            members.append((m2.group(1), src[m2.start():vend]))
            j = vend
        out.append(([x[0] for x in members], ','.join(x[1] for x in members)))
        i = max(j, m.end()) + 1
    return out


def import_map(main):
    """local alias -> export name, for `import{exp as loc}`."""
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
    """export name -> local name, for `export{local as exp}`."""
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
    """soul_linker local name -> the alias main.js imports it under."""
    exp_to_local = {}
    for alias, exp in main_imp.items():
        exp_to_local[exp] = alias

    def f(local):
        for exp, loc in link_exp.items():
            if loc == local:
                return exp_to_local.get(exp, exp)
        return local
    return f


def build_index(main_src, link_src, alias_of_link):
    """strict content -> list of (members, rename dict, kind)."""
    index = {}

    def add(src, kind, alias_of):
        for members, body in decl_runs(src):
            rename = {m: alias_of(m) for m in members}
            index.setdefault(strict(body), []).append((members, rename, kind))

    add(main_src, 'main', lambda m: m)
    add(link_src, 'link', alias_of_link)
    return index


def snippet(src, name, limit=150):
    m = re.search(r'(?<![A-Za-z0-9_$.])' + re.escape(name) + r'\s*=(?!=)', src)
    if m:
        return src[m.start():m.start() + limit].replace('\n', ' ')
    m = re.search(r'function\s+' + re.escape(name) + r'\s*\(', src)
    if m:
        return src[m.start():m.start() + limit].replace('\n', ' ')
    return '(not found)'


def find_run(src, sym):
    """The declaration run containing sym (first match wins)."""
    for members, body in decl_runs(src):
        if sym in members:
            return members, body
    return None


def main():
    old_imp = import_map(OLD_MAIN)
    new_imp = import_map(NEW_MAIN)
    old_exp = export_map(OLD_LINK)
    new_exp = export_map(NEW_LINK)

    old_index = build_index(OLD_MAIN, OLD_LINK, link_alias_fn(old_imp, old_exp))
    new_index = build_index(NEW_MAIN, NEW_LINK, link_alias_fn(new_imp, new_exp))

    for sym in sys.argv[1:]:
        cur = MAP.get(sym)
        # prefer main scope: the engine is main-bundle + injected script
        hit = find_run(OLD_MAIN, sym)
        kind = 'main'
        if hit is None:
            hit = find_run(OLD_LINK, sym)
            kind = 'link'
        if hit is None:
            print(f'--- {sym} ---  (no 11-30 declaration run found)')
            print(f'  current map: {cur!r}')
            print()
            continue
        members, body = hit
        print(f'--- {sym} ---')
        src = OLD_MAIN if kind == 'main' else OLD_LINK
        print(f'  11-30 ({kind}): {snippet(src, sym)}')
        cands = old_index.get(strict(body), [])
        cands = [c for c in cands if len(c[0]) == len(members)]
        if not cands:
            print('  12-01 candidates: NONE')
            print(f'  current map: {cur!r}')
            print()
            continue
        # prefer a 'main' candidate, then any
        cands.sort(key=lambda c: 0 if c[2] == kind else 1)
        new_members, rename, new_kind = cands[0]
        print(f'  12-01 ({new_kind}): ' +
              ', '.join(f'{o}->{n}' for o, n in zip(members, new_members)))
        for old_m, new_m in zip(members, new_members):
            if old_m != sym:
                continue
            ok = MAP.get(old_m) == new_m
            print(f'  => {old_m} -> {new_m}   current map: {MAP.get(old_m)!r}   '
                  f'{"ok" if ok else "*** MISMATCH ***"}')
        print()


if __name__ == '__main__':
    main()
