#!/usr/bin/env python3
"""Compare constant tables between the 11-30 and 12-01 builds.

The alias mapper can only rename a symbol when it finds the same *shape* in
the new build.  A table whose name survived but whose contents changed roles
(e.g. `cb` was the ore price table in 11-30 and something else in 12-01)
is invisible to a name-based check, so compare the tables' literal contents
instead.
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from define_map_lib import normalise  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OLD = (ROOT / 'reference/main.js').read_text('utf8', errors='replace')
NEW = (ROOT / 'reference/official-2026.12.01/build/main-B5fPZH1M.js').read_text('utf8', errors='replace')
OLD_LINK = (ROOT / 'reference/shared.js').read_text('utf8', errors='replace')
NEW_LINK = (ROOT / 'reference/official-2026.12.01/build/soul_linker-JI7_ZzFw.js').read_text('utf8', errors='replace')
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


def tables(src):
    """name -> normalised literal body, for object/array constants."""
    out = {}
    for m in re.finditer(r'\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(\{|\[)', src):
        name = m.group(1)
        open_idx = m.start(2)
        # find matching close bracket
        depth = 0
        i = open_idx
        while i < len(src):
            c = src[i]
            if c in '"\'':
                q = c
                i += 1
                while i < len(src) and src[i] != q:
                    if src[i] == '\\':
                        i += 1
                    i += 1
            elif c == '`':
                i += 1
                while i < len(src) and src[i] != '`':
                    if src[i] == '\\':
                        i += 1
                    i += 1
            elif c in '{[':
                depth += 1
            elif c in '}]':
                depth -= 1
                if depth == 0:
                    break
            i += 1
        body = src[open_idx:i + 1]
        if len(body) < 400000:
            norm, _h = normalise(body)
            out.setdefault(name, norm)
    return out


old_imp = import_map(OLD)
new_imp = import_map(NEW)
old_exp = export_map(OLD_LINK)
new_exp = export_map(NEW_LINK)
new_exp_to_alias = {}
for alias, export in new_imp.items():
    new_exp_to_alias.setdefault(export, alias)

old_tables = tables(OLD)
new_tables = tables(NEW)
# also tables inside the soul_linker chunk
old_link_tables = tables(OLD_LINK)
new_link_tables = tables(NEW_LINK)

# combine: a table may live in main.js or in soul_linker
def lookup_all(tbls, link_tbls, name):
    if name in tbls:
        return tbls[name]
    return link_tbls.get(name)

symbols = ['cb', 'Dc', 'bu', 'vi', 'tR', 'M5', 'Tr', 'Ar', 'Hl', 'l_', 'nb',
           'jf', 'zE', 'NE', 'St', 'Xe', 'qi', 'og', 'Ae', 'We', 'na', 'wb',
           'It', 'PL', 'qL', 'ao', 'ds', 'xa', 'Eh', 'xm', 'Br', 'Fi', '$c']

print(f"{'sym':6} {'11-30 export':12} {'11-30 table?':13} {'12-01 alias':12} {'match in 12-01?':16} verdict")
print("-" * 84)
issues = []
for sym in symbols:
    old_export = old_imp.get(sym, '-')
    old_norm = lookup_all(old_tables, old_link_tables, sym)
    # what is sym bound to in 12-01?
    if sym in new_imp:
        new_export = new_imp[sym]
        new_alias_for_export = new_exp_to_alias.get(new_export, '-')
        # the table body of that export in the new soul_linker
        local = new_exp.get(new_export)
        new_norm = new_link_tables.get(local) if local else None
        if new_norm is None:
            new_norm = new_tables.get(sym)
    else:
        new_alias_for_export = '-'
        new_norm = new_tables.get(sym)
    if old_norm is None:
        print(f"{sym:6} {old_export:12} {'(no table)':13} {new_alias_for_export:12} {'-':16} (function/other)")
        continue
    # is there a 12-01 table with the same normalised content?
    hits = [n for n, v in new_tables.items() if v == old_norm]
    link_hits = [n for n, v in new_link_tables.items() if v == old_norm]
    allhits = hits + link_hits
    same_name_ok = (new_norm is not None and new_norm == old_norm)
    verdict = 'ok' if same_name_ok else 'MISMATCH'
    if not same_name_ok:
        issues.append((sym, old_export, new_alias_for_export, allhits[:4]))
    print(f"{sym:6} {old_export:12} {'yes':13} {new_alias_for_export:12} {str(allhits[:3]):16} {verdict}")

print()
print("MISMATCHES:")
for sym, old_export, alias, hits in issues:
    print(f"  {sym}: 11-30 export {old_export}; 12-01 alias {alias}; same-content tables: {hits}")
print(f"total: {len(issues)}")
