#!/usr/bin/env python3
"""Resolve injected-script symbols to their 12-01 counterparts by content.

alias-map.py maps symbols by *name*.  That breaks whenever the 11-30
soul_linker export was renamed in 12-01: the old local alias then silently
points at a different binding (`Fu` became the constant 200, `cb` became a
different table).  The resulting runtime failure is a confusing
'bad'/'missing'/'native' instead of a clear message.

This resolver ignores names entirely.  For every symbol the injected scripts
use it:

  1. finds the 11-30 binding (soul_linker export or main-bundle local),
  2. takes its *content* with identifiers blanked but literals kept verbatim,
  3. finds the 12-01 binding with identical content,
  4. reports the 12-01 local alias.

Keeping literals verbatim is what makes this exact: two price tables with the
same shape but different numbers do not match.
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
INJECTED = ['scripts/second-jobs.js', 'scripts/native-api.js',
            'scripts/native-simulation-api.js']
MAP = json.loads((ROOT / 'scripts/symbol-map-1201.json').read_text('utf8'))['renames']

KEYWORDS = set('''await break case catch class const continue debugger default delete do else
export extends false finally for function if implements import in instanceof let new null
package private protected public return static super switch this throw true try typeof var void while
yield of get set async undefined NaN Infinity'''.split())
IDENT = re.compile(r'[A-Za-z_$][\w$]*')
STRING = re.compile(r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'|`(?:[^`\\]|\\.)*`')
NUMBER = re.compile(r'\b\d+(?:\.\d+)?\b')


def strict(body):
    """Blank identifiers, keep literals verbatim."""
    text = STRING.sub(lambda m: m.group(0), body)
    text = NUMBER.sub(lambda m: m.group(0), text)

    def ident(m):
        w = m.group(0)
        return w if w in KEYWORDS else 'X'

    text = IDENT.sub(ident, text)
    text = re.sub(r'\s+', ' ', text)
    return text.strip()


def import_map(main):
    out = {}
    for m in re.finditer(r'import\{([^}]*)\}from"\./(soul_linker[^"]*)"', main):
        for part in m.group(1).split(','):
            part = part.strip()
            if ' as ' in part:
                # `exp as loc`: the EXPORT is named exp, bound LOCALLY as loc.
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


def bracket_body(src, open_idx):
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
        elif c in '{[':
            depth += 1
        elif c in '}]':
            depth -= 1
            if depth == 0:
                return src[open_idx:i + 1]
        i += 1
    return ''


def bindings(src):
    """name -> content string, for object/array tables and functions.

    Minified bundles assign plenty of module-level tables without a
    declaration keyword (`cb={...}`), so the keyword is optional here.
    """
    out = {}
    for m in re.finditer(r'(?<![A-Za-z0-9_$.])([A-Za-z_$][\w$]*)\s*=\s*(\{|\[)', src):
        body = bracket_body(src, m.start(2))
        if body:
            out.setdefault(m.group(1), body)
    for m in re.finditer(r'function\s+([A-Za-z_$][\w$]*)\s*\(', src):
        name = m.group(1)
        out.setdefault(name, src[m.start():m.start() + 2000])
    return out


def free_identifiers(src):
    src = re.sub(r'//[^\n]*', '', src)
    src = re.sub(r'/\*.*?\*/', '', src, flags=re.S)
    src = re.sub(r'"(?:[^"\\]|\\.)*"', '""', src)
    src = re.sub(r"'(?:[^'\\]|\\.)*'", "''", src)
    src = re.sub(r'`(?:[^`\\]|\\.)*`', '``', src)
    return {m.group(1) for m in
            re.finditer(r'(?<![A-Za-z0-9_$.])([A-Za-z_$][\w$]*)', src)}


old_imp = import_map(OLD_MAIN)
new_imp = import_map(NEW_MAIN)
old_exp = export_map(OLD_LINK)
new_exp = export_map(NEW_LINK)

old_bind = bindings(OLD_MAIN)
old_link_bind = bindings(OLD_LINK)
new_bind = bindings(NEW_MAIN)
new_link_bind = bindings(NEW_LINK)

# 12-01 soul_linker local name -> the alias main.js imports it under
new_local_to_alias = {}
for alias, export in new_imp.items():
    local = new_exp.get(export)
    if local:
        new_local_to_alias[local] = alias

# index 12-01 candidates by strict content
new_index = {}
for name, body in new_bind.items():
    new_index.setdefault(strict(body), []).append(('main', name))
for name, body in new_link_bind.items():
    new_index.setdefault(strict(body), []).append(('link', name))

used = set()
for rel in INJECTED:
    used |= free_identifiers((ROOT / rel).read_text('utf8'))

NOISE = {'screen', 'seed', 'sheets', 'slot', 'sounds', 'sprites', 'starts', 'talents',
         'textures', 'ticker', 'time', 'uid', 'values', 'verified', 'version', 'wave',
         'width', 'win', 'action', 'actions', 'activate', 'add', 'affixes', 'amount',
         'attack', 'balls', 'base', 'baseExp', 'baseJobExp', 'baseJobLevel', 'baseTalents',
         'cache', 'canonical', 'cap', 'card', 'cards', 'cast', 'castle', 'changed',
         'chars', 'cid', 'claim', 'code', 'constructor', 'cost', 'count', 'counts',
         'currency', 'def', 'delay', 'destroy', 'die', 'dir', 'dirs', 'doc', 'dup',
         'duration', 'eggs', 'eligible', 'equipped', 'frames', 'frags', 'gacha', 'gear',
         'granted', 'height', 'heightAt', 'hole', 'holes', 'ilvl', 'in', 'incense',
         'index', 'isNew', 'jobExp', 'jobLevel', 'jobs', 'kind', 'learned', 'length',
         'loadout', 'map', 'max', 'min', 'mob', 'mvps', 'name', 'nameF', 'ncard',
         'owned', 'owner', 'pair', 'pose', 'progress', 'project', 'promotion', 'quality',
         'rank', 're', 'remove', 'revive', 'run', 'rush', 'selected', 'seen', 'seed',
         'stage', 'status', 'texture', 'tier', 'type', 'update', 'wave', 'win'}

print(f"{'sym':10} {'11-30 binding':22} {'12-01 alias':14} {'current map':12} verdict")
print("-" * 92)
results = {}
for sym in sorted(used):
    if sym in NOISE or len(sym) <= 1:
        continue
    if sym in old_imp:
        old_export = old_imp[sym]
        local = old_exp.get(old_export)
        body = old_link_bind.get(local)
        origin = f'soul_linker:{old_export}'
    else:
        body = old_bind.get(sym)
        origin = f'main:{sym}'
        if body is None:
            continue
    if not body:
        continue
    key = strict(body)
    cands = new_index.get(key, [])
    alias = None
    if len(cands) == 1:
        where, name = cands[0]
        if where == 'link':
            alias = new_local_to_alias.get(name)
        else:
            alias = name
    elif len(cands) > 1:
        aliases = set()
        for where, name in cands:
            aliases.add(new_local_to_alias.get(name) if where == 'link' else name)
        alias = '/'.join(sorted(a for a in aliases if a)) if len(aliases) == 1 else None
    cur = MAP.get(sym, '-')
    if alias is None:
        verdict = 'NO UNIQUE MATCH'
    elif cur == alias:
        verdict = 'ok'
    elif cur == '-':
        verdict = 'UNMAPPED'
        results[sym] = alias
    else:
        verdict = 'MISMATCH'
        results[sym] = alias
    print(f"{sym:10} {origin:22} {str(alias):14} {str(cur):12} {verdict}")

print()
print("needs a map entry (or correction):")
for sym, alias in sorted(results.items()):
    cur = MAP.get(sym)
    mark = 'add' if cur is None else 'fix'
    print(f"  {mark} {sym:12} -> {alias:12} (current {cur!r})")
print(f"total: {len(results)}")
