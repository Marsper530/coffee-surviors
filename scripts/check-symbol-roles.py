#!/usr/bin/env python3
"""Cross-check the injected scripts' build symbols against both soul_linker builds.

alias-map.py rule 1 assumes the *export names* from soul_linker are stable
between 11-30 and 12-01.  That assumption is false for the save-document
symbols: the alias names survived but were re-pointed at different exports.

This script matches the exported *definition bodies* between the two
soul_linker builds instead, so a symbol whose export moved is detected.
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


def import_map(main):
    """local alias -> export name, for soul_linker imports."""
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
    """export name -> local name."""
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
    out = set()
    for m in re.finditer(r'(?<![A-Za-z0-9_$.])([A-Za-z_$][\w$]*)', src):
        out.add(m.group(1))
    return out


old_imp = import_map(OLD_MAIN)
new_imp = import_map(NEW_MAIN)
old_exp = export_map(OLD_LINK)
new_exp = export_map(NEW_LINK)
new_exp_to_alias = {}
for alias, export in new_imp.items():
    new_exp_to_alias.setdefault(export, alias)

old_defs = definitions(OLD_LINK)
new_defs = definitions(NEW_LINK)

# index new soul_linker locals by normalised body
new_index = {}
for name, (_s, body) in new_defs.items():
    norm, _h = normalise(body)
    new_index.setdefault(norm, []).append(name)

used = set()
for rel in INJECTED:
    used |= free_identifiers((ROOT / rel).read_text('utf8'))

current = json.loads((ROOT / 'scripts/symbol-map-1201.json').read_text('utf8'))['renames']

print("symbol | old_export | new_alias(body-matched) | current_map | verdict")
print("-" * 96)
problems = []
for sym in sorted(used):
    if sym not in old_imp:
        continue                      # not a soul_linker import
    old_export = old_imp[sym]
    if sym in new_imp and new_imp[sym] == old_export:
        verdict = "ok (export stable)"
        print(f"{sym:12} {old_export:10} {'-':22} {current.get(sym,'-'):14} {verdict}")
        continue

    # Body-match the old export's definition into the new soul_linker.
    local_old = old_exp.get(old_export)
    target = None
    if local_old and local_old in old_defs:
        norm, _h = normalise(old_defs[local_old][1])
        cands = new_index.get(norm, [])
        if len(cands) == 1:
            new_export = None
            for e, l in new_exp.items():
                if l == cands[0]:
                    new_export = e
                    break
            target = new_exp_to_alias.get(new_export, cands[0]) if new_export else cands[0]

    mapped = current.get(sym)
    if target and mapped and mapped != target:
        problems.append((sym, old_export, mapped, target))
        verdict = "MISMATCH"
    elif mapped:
        verdict = "ok"
    else:
        verdict = "unmapped"
    print(f"{sym:12} {old_export:10} {str(target):22} {str(mapped):14} {verdict}")

print()
print("MISMATCHES (current map points at the wrong 12-01 symbol):")
for sym, old_export, mapped, target in problems:
    print(f"  {sym}: {old_export} -> current {mapped!r}, correct {target!r}")
print(f"total mismatches: {len(problems)}")
