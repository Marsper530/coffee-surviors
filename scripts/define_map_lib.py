"""Shared helpers: locate build definitions and normalise identifiers."""
import re

KEYWORDS = set('''await break case catch class const continue debugger default delete do else
enum export extends false finally for function if implements import in instanceof interface let new null
package private protected public return static super switch this throw true try typeof var void while with
yield of get set async'''.split())

IDENT = re.compile(r'[A-Za-z_$][\w$]*')
STRING = re.compile(r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'|`(?:[^`\\]|\\.)*`')
NUMBER = re.compile(r'\b\d+(?:\.\d+)?\b')


def definitions(src):
    """Return {name: (start, body)} for every top-level-ish definition."""
    out = {}
    for m in re.finditer(r'function\s+([A-Za-z_$][\w$]*)\s*\(([^)]*)\)\s*\{', src):
        name = m.group(1)
        end = match_brace(src, m.end() - 1)
        out.setdefault(name, (m.start(), src[m.start():end]))
    for m in re.finditer(r'(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?!\s*(?:function|async))', src):
        name = m.group(1)
        # only simple literal/object/arrow values; skip complex expressions
        tail = src[m.end():m.end() + 400]
        stop = re.search(r'[;,\n](?![^\n]*\()', tail)
        if stop:
            out.setdefault(name, (m.start(), src[m.start():m.start() + m.end() - 1 + stop.start()]))
    return out


def match_brace(src, open_idx):
    depth = 0
    i = open_idx
    n = len(src)
    while i < n:
        c = src[i]
        if c in '"\'':
            i = skip_string(src, i)
            continue
        if c == '`':
            i = skip_template(src, i)
            continue
        if c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return n


def skip_string(src, i):
    q = src[i]
    i += 1
    while i < len(src):
        if src[i] == '\\':
            i += 2
            continue
        if src[i] == q:
            return i + 1
        i += 1
    return i


def skip_template(src, i):
    i += 1
    while i < len(src):
        if src[i] == '\\':
            i += 2
            continue
        if src[i] == '`':
            return i + 1
        i += 1
    return i


def normalise(body):
    """Replace identifiers with a placeholder, keeping structure and literals."""
    # protect strings
    holes = []

    def stash(m):
        holes.append(m.group(0))
        return f'\x00{len(holes) - 1}\x00'

    text = STRING.sub(stash, body)

    # property accesses and object keys keep their name
    text = re.sub(r'(\.\s*)([A-Za-z_$][\w$]*)', r'\1\2', text)

    def ident(m):
        w = m.group(0)
        if w in KEYWORDS:
            return w
        if w.isdigit():
            return w
        # object literal key  {name: ... } or quoted already handled
        return 'X'

    text = IDENT.sub(ident, text)
    text = re.sub(r'\s+', ' ', text)
    return text, holes


