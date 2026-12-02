#!/usr/bin/env python3
"""Resolve every build-provided symbol the injected scripts use, with detail.

The injected scripts (native-api.js, native-simulation-api.js, second-jobs.js)
reference symbols that live in the official build.  Between the 11-30 and
12-01 builds many of those were renamed, and the alias mapper works by name,
so a rename that happens to collide with a surviving name silently rebinds
the reference to the wrong thing.

This prints, for each such symbol, the 11-30 definition and the 12-01
definition that has byte-identical content (identifiers blanked, literals
kept), so the mapping can be reviewed before it is applied.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

INJECTED = ['scripts/second-jobs.js', 'scripts/native-api.js',
            'scripts/native-simulation-api.js']
MAP = json.loads((ROOT / 'scripts/symbol-map-1201.json').read_text('utf8'))['renames']

# symbols that are local to the injected scripts themselves
LOCAL = set()
for rel in INJECTED:
    src = (ROOT / rel).read_text('utf8')
    for m in re.finditer(r'(?:const|let|var|function)\s+([A-Za-z_$][\w$]*)', src):
        LOCAL.add(m.group(1))
    for m in re.finditer(r'export function\s+([A-Za-z_$][\w$]*)', src):
        LOCAL.add(m.group(1))

# JS keywords / globals that are not build symbols
BUILTIN = set('''await break case catch class const continue debugger default delete do else
export extends false finally for function if implements import in instanceof let new null
package private protected public return static super switch this throw true try typeof var void while
yield of get set async undefined NaN Infinity Array Object String Number Boolean Math JSON Date
Map Set WeakMap WeakSet Promise Proxy Reflect Symbol Error TypeError RangeError console
document window navigator location history localStorage sessionStorage fetch
structuredClone isNaN parseInt parseFloat encodeURIComponent decodeURIComponent
require process globalThis crypto alert confirm prompt setTimeout setInterval
clearTimeout clearInterval queueMicrotask requestAnimationFrame performance'''.split())

# symbols the injected scripts define as arrow helpers inside functions
LOCAL |= {'fail', 'integer', 'character', 'item', 'pay', 'canonical', 'same',
          'baseTalents', 'status', 'result', 'next', 'before', 'definition',
          'old', 'expected', 'dependencies', 't', 'talent', 'x', 'i', 'c', 'a',
          'b', 'e', 's', 'n', 'o', 'm', 'r', 'u', 'v', 'y', 'z', 'w', 'k'}


def used_symbols():
    out = set()
    for rel in INJECTED:
        src = (ROOT / rel).read_text('utf8')
        src = re.sub(r'//[^\n]*', '', src)
        src = re.sub(r'/\*.*?\*/', '', src, flags=re.S)
        src = re.sub(r'"(?:[^"\\]|\\.)*"', '""', src)
        src = re.sub(r"'(?:[^'\\]|\\.)*'", "''", src)
        src = re.sub(r'`(?:[^`\\]|\\.)*`', '``', src)
        out |= {m.group(1) for m in
                re.finditer(r'(?<![A-Za-z0-9_$.])([A-Za-z_$][\w$]*)', src)}
    return out - LOCAL - BUILTIN


targets = sorted(used_symbols())
print(f"{len(targets)} build-provided symbols used by the injected scripts\n")
proc = subprocess.run(
    [sys.executable, str(ROOT / 'scripts/resolve-symbols.py')] + targets,
    capture_output=True, text=True)
print(proc.stdout)
if proc.stderr:
    print(proc.stderr, file=sys.stderr)
