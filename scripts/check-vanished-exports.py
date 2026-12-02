#!/usr/bin/env python3
"""Find injected-script symbols whose soul_linker export vanished in 12-01.

alias-map.py rule 1 maps a symbol through the *export name*: if 11-30 imported
alias `cb` from export `EE` and 12-01 still exports `EE`, the 12-01 local
alias for `EE` is the replacement.  When the export itself was renamed the
rule silently fails: the symbol keeps its old name, which in 12-01 may be a
completely different binding.  `Fu` hit exactly that case.

This script lists every symbol the injected scripts use whose 11-30 export no
longer exists in 12-01, and compares content between the two builds so the
correct replacement can be identified by evidence instead of by name.
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from define_map_lib import definitions, normalise  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OLD_MAIN = (ROOT / 'reference/main.js').read_text('utf8', errors='replace')
NEW_MAIN = (ROOT / 'reference/official-2026.12.01/build/main-B5fPZH1M.js').read_text('utf8', errors='replace')
OLD_LINK = (ROOT / 'reference/shared.js').read_text('utf8', errors='replace')
NEW_LINK = (ROOT / 'reference/official-2026.12.01/build/soul_linker-JI7_ZzFw.js').read_text('utf8', errors='replace')
INJECTED = ['scripts/second-jobs.js', 'scripts/native-api.js',
            'scripts/native-simulation-api.js']
MAP = json.loads((ROOT / 'scripts/symbol-map-1201.json').read_text('utf8'))['renames']


def import_map(main):
    out = {}
    for m in re.finditer(r'import\{([^}]*)\}from"\./(soul_linker[^"]*)"', main):
        for part in m.group(1).split(','):
            part = part.strip()
            if ' as ' in part:
                loc, exp = part.split(' as ')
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


def free_identifiers(src):
    src = re.sub(r'//[^\n]*', '', src)
    src = re.sub(r'/\*.*?\*/', '', src, flags=re.S)
    src = re.sub(r'"(?:[^"\\]|\\.)*"', '""', src)
    src = re.sub(r"'(?:[^'\\]|\\.)*'", "''", src)
    src = re.sub(r'`(?:[^`\\]|\\.)*`', '``', src)
    return {m.group(1) for m in
            re.finditer(r'(?<![A-Za-z0-9_$.])([A-Za-z_$][\w$]*)', src)}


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


def tables(src):
    out = {}
    for m in re.finditer(r'\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(\{|\[)', src):
        body = bracket_body(src, m.start(2))
        if body:
            norm, _h = normalise(body)
            out.setdefault(m.group(1), norm)
    return out


old_imp = import_map(OLD_MAIN)
new_imp = import_map(NEW_MAIN)
old_exp = export_map(OLD_LINK)
new_exp = export_map(NEW_LINK)

old_link_defs = definitions(OLD_LINK)
new_link_defs = definitions(NEW_LINK)
old_link_tables = tables(OLD_LINK)
new_link_tables = tables(NEW_LINK)

# index 12-01 soul_linker by normalised body / table content
new_fn_index = {}
for name, (_s, body) in new_link_defs.items():
    norm, _h = normalise(body)
    new_fn_index.setdefault(norm, []).append(name)
new_tbl_index = {}
for name, norm in new_link_tables.items():
    new_tbl_index.setdefault(norm, []).append(name)

used = set()
for rel in INJECTED:
    used |= free_identifiers((ROOT / rel).read_text('utf8'))

# export -> 12-01 local alias
new_exp_to_alias = {}
for alias, export in new_imp.items():
    new_exp_to_alias.setdefault(export, alias)

gone = []
for sym in sorted(used):
    if sym not in old_imp:
        continue
    old_export = old_imp[sym]
    if old_export in new_exp:
        continue                     # export survived
    gone.append((sym, old_export))

print("symbols whose 11-30 soul_linker export no longer exists in 12-01:")
print(f"{'sym':10} {'old export':11} {'11-30 kind':12} {'content match in 12-01 soul_linker':36} {'current map'}")
print("-" * 110)
fixed = {}
for sym, old_export in gone:
    local_old = old_exp.get(old_export)
    match = None
    kind = '?'
    if local_old:
        if local_old in old_link_tables:
            kind = 'table'
            norm = old_link_tables[local_old]
            cands = new_tbl_index.get(norm, [])
            if len(cands) == 1:
                # to the export name, then to the 12-01 local alias
                for e, l in new_exp.items():
                    if l == cands[0]:
                        match = new_exp_to_alias.get(e, cands[0])
                        break
                else:
                    match = cands[0]
        elif local_old in old_link_defs:
            kind = 'function'
            norm, _h = normalise(old_link_defs[local_old][1])
            cands = new_fn_index.get(norm, [])
            if len(cands) == 1:
                for e, l in new_exp.items():
                    if l == cands[0]:
                        match = new_exp_to_alias.get(e, cands[0])
                        break
                else:
                    match = cands[0]
    print(f"{sym:10} {old_export:11} {kind:12} {str(match):36} {MAP.get(sym, '-')}")
    if match:
        fixed[sym] = match

print()
print("resolvable by content:")
for sym, target in sorted(fixed.items()):
    print(f"  {sym:12} -> {target}")
print(f"total gone={len(gone)}, resolvable={len(fixed)}")
