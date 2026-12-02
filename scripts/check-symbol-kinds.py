#!/usr/bin/env python3
"""Report what each injected-script symbol actually is in the prepared engine.

The injected rules adapter (scripts/native-api.js) was written against the
11-30 build.  Where a symbol was renamed *and* changed kind (constant table
became a function, or vice versa) the alias map can map it to the wrong
thing, which surfaces as a native-engine error rather than a clear message.

For every build symbol the injected scripts use, print the kind it has in
11-30 and in the prepared 12-01 engine, and flag kind changes.
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from define_map_lib import definitions, normalise  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OLD_MAIN = (ROOT / 'reference/main.js').read_text('utf8', errors='replace')
ENGINE = (ROOT / 'native-engine.mjs').read_text('utf8', errors='replace')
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


def kind_of(src, name):
    """Classify a top-level binding: function / const-table / number / class / missing."""
    if re.search(r'function\s+' + re.escape(name) + r'\s*\(', src):
        return 'function'
    if re.search(r'\bclass\s+' + re.escape(name) + r'\b', src):
        return 'class'
    m = re.search(r'\b(?:const|let|var)\s+' + re.escape(name) + r'\s*=', src)
    if not m:
        return 'missing'
    tail = src[m.end():m.end() + 120].lstrip()
    if tail.startswith('(') or tail.startswith('async'):
        return 'arrow'
    if re.match(r'-?\d', tail):
        return 'number'
    if re.match(r'["\']', tail):
        return 'string'
    if re.match(r'\[', tail):
        return 'array'
    if re.match(r'\{', tail):
        return 'object'
    return 'expression'


old_imp = import_map(OLD_MAIN)
used = set()
for rel in INJECTED:
    used |= free_identifiers((ROOT / rel).read_text('utf8'))

print(f"{'symbol':10} {'11-30 kind':14} {'12-01 name':14} {'12-01 kind':12} note")
print("-" * 78)
issues = []
for sym in sorted(used):
    if sym in ('export', 'import', 'const', 'let', 'var', 'function', 'return',
               'if', 'else', 'for', 'while', 'try', 'catch', 'throw', 'new',
               'typeof', 'structuredClone', 'JSON', 'Math', 'Object', 'Array',
               'Number', 'String', 'Boolean', 'Date', 'Promise', 'Error',
               'Set', 'Map', 'Symbol', 'RegExp', 'Function', 'crypto', 'Buffer',
               'process', 'globalThis', 'window', 'document', 'localStorage',
               'sessionStorage', 'console', 'Intl', 'Reflect', 'Proxy',
               'BigInt', 'undefined', 'null', 'true', 'false', 'in', 'of',
               'this', 'async', 'await', 'class', 'extends', 'super', 'void',
               'delete', 'instanceof', 'switch', 'case', 'default', 'break',
               'continue', 'yield', 'static', 'get', 'set'):
        continue
    old_kind = kind_of(OLD_MAIN, sym)
    if old_kind == 'missing':
        continue
    target = MAP.get(sym, sym)
    new_kind = kind_of(ENGINE, target)
    note = ''
    if new_kind == 'missing':
        note = 'MISSING IN ENGINE'
        issues.append((sym, target, old_kind, new_kind))
    elif old_kind in ('number', 'object', 'array', 'string') and new_kind in ('function', 'arrow'):
        note = 'KIND CHANGED const->fn'
        issues.append((sym, target, old_kind, new_kind))
    elif old_kind in ('function', 'arrow') and new_kind in ('number', 'object', 'array', 'string'):
        note = 'KIND CHANGED fn->const'
        issues.append((sym, target, old_kind, new_kind))
    print(f"{sym:10} {old_kind:14} {target:14} {new_kind:12} {note}")

print()
print("ISSUES:")
for sym, target, ok, nk in issues:
    print(f"  {sym:12} -> {target:12} 11-30={ok:9} 12-01={nk}")
print(f"total: {len(issues)}")
