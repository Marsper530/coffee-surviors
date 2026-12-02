"""Resolve the build identifiers that the injected scripts depend on.

The upstream build renames every minified identifier between releases,
so the scripts injected into the bundle cannot keep using the 11-30
names.

A renamed identifier is still *used* in the same way, and the code
around a call site usually carries property accesses, string literals
and numbers that the rename does not touch.  So for every symbol the
11-30 build is searched for the call sites where it is used, each call
site is turned into a pattern in which only identifiers are wildcarded,
and that pattern is looked up in the 12-01 build.  When the call site
matches exactly once, the identifier standing there is the new name.

Several call sites have to agree before a pair is accepted.

Result is merged into scripts/symbol-map-1201.json.
"""
from pathlib import Path
import json
import re
from collections import Counter

ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT / 'reference/main.js'
NEW = ROOT / 'reference/official-2026.12.01/build/main-B5fPZH1M.js'
MAP = ROOT / 'scripts/symbol-map-1201.json'

old = OLD.read_text('utf8')
new = NEW.read_text('utf8')
mapping = json.loads(MAP.read_text('utf8'))

TOKEN = re.compile(r'''
    (?P<string>"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')
  | (?P<prop>\.[A-Za-z_$][A-Za-z0-9_$]*)
  | (?P<ident>[A-Za-z_$][A-Za-z0-9_$]*)
  | (?P<other>\S)
''', re.X)

KEEP_LITERAL = set(
    'function const let var return if else for of in new await async true false '
    'null undefined delete typeof class Object Array Math JSON Promise Error '
    'console crypto sessionStorage localStorage document window export import '
    'from as setTimeout clearTimeout structuredClone Number String Boolean Map '
    'Set WeakMap Date Symbol RegExp parseInt parseFloat isNaN void do switch '
    'case break continue default try catch finally throw yield static get set '
    'extends super instanceof this Proxy'.split())


def shape(text):
    out = []
    for m in TOKEN.finditer(text):
        kind = m.lastgroup
        value = m.group(0)
        if kind in ('string', 'prop'):
            out.append(re.escape(value))
        elif kind == 'ident':
            out.append(value if value in KEEP_LITERAL else r'[A-Za-z_$][A-Za-z0-9_$]*')
        else:
            out.append(re.escape(value))
    return ''.join(out)


def has_literal(text):
    for m in TOKEN.finditer(text):
        if m.lastgroup in ('string', 'prop'):
            return True
        if m.lastgroup == 'other' and m.group(0).isdigit():
            return True
    return False


def call_sites(sym, src, limit=40):
    """(offset, window) pairs where `sym` is used."""
    out = []
    for m in re.finditer(r'(?<![A-Za-z0-9_$])' + re.escape(sym) + r'(?![A-Za-z0-9_$])', src):
        out.append(m.start())
        if len(out) >= limit:
            break
    return out


def resolve(sym):
    votes = Counter()
    for at in call_sites(sym, old):
        for width in (14, 22, 34, 50):
            left = old[max(0, at - width):at]
            right = old[at + len(sym):at + len(sym) + width]
            if not (has_literal(left) or has_literal(right)):
                continue
            pattern = shape(left) + re.escape(sym) + shape(right)
            try:
                rx = re.compile(pattern)
            except re.error:
                continue
            hits = list(rx.finditer(new))
            if len(hits) != 1:
                continue
            mm = re.match(r'[A-Za-z_$][A-Za-z0-9_$]*', new[hits[0].start() + len(left):])
            if mm:
                votes[mm.group(0)] += 1
            break
    if not votes:
        return None, 'no-votes'
    best, count = votes.most_common(1)[0]
    if count < 2 and len(votes) > 1:
        return None, f'weak {dict(votes)}'
    if best == sym:
        return None, 'same-name'
    return best, f'{count} vote(s)'


TARGETS = [
    'Ao', 'Au', 'Bc', 'Cl', 'Ep', 'Ew', 'Gd', 'Hd', 'Is', 'Km', 'Mh', 'Pt',
    'Qo', 'Uc', 'We', 'Wi', 'Xm', 'Xn', 'Yo', 'Ys', 'Zd', '__', 'hg', 'io',
    'it', 'js', 'lb', 'mv', 'ox', 'qw', 'se', 'tS', 'wb', 'xn', 'Og', 'ds',
    'cb', 'db', 'bu', 'na', 'et', 'c', 'k', 'o', 's', 'x', 'y', 'b', 'v',
]

changed = 0
for sym in TARGETS:
    if sym in mapping:
        continue
    name, why = resolve(sym)
    if name:
        mapping[sym] = name
        changed += 1
        print(f'  {sym:6} -> {name:6} ({why})')
    else:
        print(f'  {sym:6} -> <unresolved> ({why})')

MAP.write_text(json.dumps(mapping, indent=1, sort_keys=True), 'utf8')
print(f'\nresolved {changed} new pairs, map now has {len(mapping)}')
