#!/usr/bin/env python3
"""Show how each build symbol used by the injected scripts resolves in the engine.

The alias mapper works on names.  When a symbol's role changed between builds
the name may still resolve, but to a different thing (e.g. `og` was the
card-drop table in 11-30 and is a function in 12-01).  Such a symbol fails
at runtime with a confusing "missing"/"bad"/crash instead of a clear error.

For every symbol the injected scripts use, print the definition it resolves
to in the prepared engine so the mismatch can be spotted by reading.
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from define_map_lib import definitions, match_brace, skip_string, skip_template  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ENGINE = (ROOT / 'native-engine.mjs').read_text('utf8', errors='replace')
INJECTED = ['scripts/second-jobs.js', 'scripts/native-api.js',
            'scripts/native-simulation-api.js']
MAP = json.loads((ROOT / 'scripts/symbol-map-1201.json').read_text('utf8'))['renames']

# Symbols the 12-01 prepare step already verified by reading the call sites.
PRESERVED = {
    'Ae': 'items table', 'Xe': 'monsters table', 'pt': 'stages table',
    'We': 'story table', 'hb': 'prices', 'Ml': 'weaponPrice', 'qi': 'drops',
    'dg': 'cardDrops', '$n': 'petDrops', 'Ue': 'qualities', 'Fl': 'gearCap',
    'D_': 'refine', 'pb': 'refineOre', 'ry': 'dropRate', 'BE': 'quality',
    'Sh': 'affixes',
}


def free_identifiers(src):
    src = re.sub(r'//[^\n]*', '', src)
    src = re.sub(r'/\*.*?\*/', '', src, flags=re.S)
    src = re.sub(r'"(?:[^"\\]|\\.)*"', '""', src)
    src = re.sub(r"'(?:[^'\\]|\\.)*'", "''", src)
    src = re.sub(r'`(?:[^`\\]|\\.)*`', '``', src)
    return {m.group(1) for m in
            re.finditer(r'(?<![A-Za-z0-9_$.])([A-Za-z_$][\w$]*)', src)}


def import_map(src):
    out = {}
    for m in re.finditer(r'import\{([^}]*)\}from"([^"]+)"', src):
        for part in m.group(1).split(','):
            part = part.strip()
            if ' as ' in part:
                loc, exp = part.split(' as ')
                out[loc.strip()] = (exp.strip(), m.group(2))
            elif part:
                out[part] = (part, m.group(2))
    return out


def snippet(src, name, limit=150):
    m = re.search(r'function\s+' + re.escape(name) + r'\s*\(', src)
    if m:
        end = match_brace(src, m.end() - 1)
        return src[m.start():min(end, m.start() + limit)].replace('\n', ' ')
    m = re.search(r'\b(?:const|let|var)\s+' + re.escape(name) + r'\s*=', src)
    if m:
        return src[m.start():m.start() + limit].replace('\n', ' ')
    return '(no definition found)'


used = set()
for rel in INJECTED:
    used |= free_identifiers((ROOT / rel).read_text('utf8'))

imps = import_map(ENGINE)
local_defs = definitions(ENGINE)

print(f"{'sym':10} {'resolves to':12} {'source':28} definition")
print("-" * 120)
unresolved = []
for sym in sorted(used):
    target = MAP.get(sym, sym)
    if sym in PRESERVED:
        print(f"{sym:10} {target:12} {'(preservedRules)':28} {PRESERVED[sym]}")
        continue
    if target in imps:
        exp, mod = imps[target]
        print(f"{sym:10} {target:12} {('import ' + exp + ' from ' + mod)[-28:]:28} "
              f"{snippet(ENGINE, target)}")
    elif target in local_defs:
        print(f"{sym:10} {target:12} {'local definition':28} {snippet(ENGINE, target)}")
    elif re.search(r'\b(?:const|let|var)\s+' + re.escape(target) + r'\s*=', ENGINE):
        print(f"{sym:10} {target:12} {'local const':28} {snippet(ENGINE, target)}")
    else:
        print(f"{sym:10} {target:12} {'*** NOT BOUND ***':28} ")
        unresolved.append(sym)

print()
print("NOT BOUND in the engine:", unresolved)
