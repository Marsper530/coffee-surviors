"""Module-scope binding and *declaration chain* analysis for the two builds.

Why chains matter.  Minified bundles pack many bindings into one statement:

    const Ut={...},cb={...},y_=[...],xl=60;
    ...vi=[...],bu=7555;

A single constant like `Tr=100` is not unique in a bundle of this size — many
symbols are `100`.  What *is* unique is the whole chain: the neighbours of a
binding in its statement travel with it when the build is rebuilt, so the
chain identifies the binding exactly.

This module therefore reports, for each module-scope binding, the chain it
belongs to, and exposes a content signature for that chain (identifiers
blanked, literals kept) so the 11-30 chain can be matched against the 12-01
one and the members mapped member-wise.
"""
import re

__all__ = ['code_positions', 'module_imports', 'module_chains',
           'module_bindings', 'chain_of', 'normalise_text']


def code_positions(src):
    """Yield (index, char) for code characters only."""
    n = len(src)
    i = 0
    prev = ''
    while i < n:
        c = src[i]
        if c in '"\'':
            q = c
            i += 1
            while i < n:
                if src[i] == '\\':
                    i += 2
                    continue
                if src[i] == q:
                    i += 1
                    break
                i += 1
            prev = '"'
            continue
        if c == '`':
            i += 1
            while i < n:
                if src[i] == '\\':
                    i += 2
                    continue
                if src[i] == '`':
                    i += 1
                    break
                i += 1
            prev = '`'
            continue
        if c == '/' and i + 1 < n and src[i + 1] == '/':
            j = src.find('\n', i)
            i = n if j < 0 else j + 1
            continue
        if c == '/' and i + 1 < n and src[i + 1] == '*':
            j = src.find('*/', i + 2)
            i = n if j < 0 else j + 2
            continue
        if c == '/' and (prev == '' or prev in '(,=:[!&|?{};+-*%~^<'):
            i += 1
            in_class = False
            while i < n:
                if src[i] == '\\':
                    i += 2
                    continue
                if src[i] == '[':
                    in_class = True
                elif src[i] == ']':
                    in_class = False
                elif src[i] == '/' and not in_class:
                    i += 1
                    break
                elif src[i] == '\n':
                    break
                i += 1
            while i < n and src[i].isalpha():
                i += 1
            prev = '/'
            continue
        if not c.isspace():
            yield i, c
            prev = c
        i += 1


def normalise_text(text):
    """Blank identifiers but keep literals, so two bindings can be compared."""
    text = re.sub(r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'|`(?:[^`\\]|\\.)*`',
                  lambda m: m.group(0), text)
    text = re.sub(r'(?<![A-Za-z0-9_$])[A-Za-z_$][\w$]*(?![A-Za-z0-9_$])', 'X', text)
    return re.sub(r'\s+', ' ', text).strip()


def module_imports(src):
    """alias -> export name, for module-scope static imports."""
    out = {}
    for m in re.finditer(r'import\{([^}]*)\}from"([^"]+)"', src):
        for part in m.group(1).split(','):
            part = part.strip()
            if not part:
                continue
            if ' as ' in part:
                exp, loc = part.split(' as ')
                out[loc.strip()] = exp.strip()
            else:
                out[part] = part
    return out


def _match_brace(src, open_idx):
    depth = 0
    i = open_idx
    n = len(src)
    while i < n:
        c = src[i]
        if c in '"\'':
            q = c
            i += 1
            while i < n:
                if src[i] == '\\':
                    i += 2
                    continue
                if src[i] == q:
                    break
                i += 1
        elif c == '`':
            i += 1
            while i < n:
                if src[i] == '\\':
                    i += 2
                    continue
                if src[i] == '`':
                    break
                i += 1
        elif c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return n


def _value_end(codes, start):
    depth = 0
    for idx, ch in codes[start:]:
        if ch in '([{':
            depth += 1
        elif ch in ')]}':
            if depth == 0:
                return idx
            depth -= 1
        elif depth == 0 and ch in ',;':
            return idx
    return None


def module_chains(src):
    """-> list of chains; each chain is (names, body_text, start).

    A chain is the set of `name=value` declarators that share one statement.
    """
    codes = list(code_positions(src))
    n = len(codes)
    depth = 0
    paren = 0
    # positions of top-level statement separators
    stmt_start = 0
    chains = []
    i = 0
    # first pass: record top-level ';' positions
    semis = []
    d = 0
    p = 0
    for idx, ch in codes:
        if ch == '{':
            d += 1
        elif ch == '}':
            d -= 1
        elif ch == '(':
            p += 1
        elif ch == ')':
            p -= 1
        elif ch == ';' and d == 0 and p == 0:
            semis.append(idx)
    semis.append(len(src))

    for pos, ch in codes:
        if not (ch.isalpha() or ch in '_$'):
            continue
        # read the identifier
        j = pos
        while j < len(src) and (src[j].isalnum() or src[j] in '_$'):
            j += 1
        name = src[pos:j]
        if j >= len(src) or src[j] != '=' or src[j + 1] == '=':
            continue
        # must be at statement level (brace depth 0)
        # find the enclosing statement by scanning the code stream
        # locate the code index of `pos`
        continue

    # second pass: walk code positions, tracking depth, and collect declarators
    depth = 0
    paren = 0
    cur = []
    cur_start = None
    expecting_value = False
    i = 0
    while i < n:
        idx, ch = codes[i]
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
        elif ch == '(':
            paren += 1
        elif ch == ')':
            paren -= 1

        if depth == 0 and paren == 0:
            if ch.isalpha() or ch in '_$':
                j = i
                while j < n and (src[codes[j][0]].isalnum() or src[codes[j][0]] in '_$'):
                    j += 1
                word = src[idx:codes[j - 1][0] + 1]
                nxt = codes[j][1] if j < n else ''
                if nxt == '=' and j + 1 < n and codes[j + 1][1] != '=' \
                        and codes[j + 1][1] not in '=><!':
                    # a declarator: name=value
                    prev_ch = codes[i - 1][1] if i else ''
                    prev_word = _prev_word(src, idx)
                    if prev_ch in ('', ',', ';', '{', '}') or \
                            prev_word in ('const', 'let', 'var'):
                        value_start = codes[j + 1][0]
                        value_end = _value_end(codes, j + 1)
                        if value_end is not None:
                            if cur_start is None:
                                cur_start = idx
                            cur.append((word, src[idx:value_end]))
                            i = j + 1
                            continue
                i = j
                continue
            if ch == ';' and cur:
                chains.append(([x[0] for x in cur],
                               ','.join(x[1] for x in cur), cur_start))
                cur = []
                cur_start = None
                i += 1
                continue
        i += 1
    if cur:
        chains.append(([x[0] for x in cur], ','.join(x[1] for x in cur), cur_start))
    return chains


def _prev_word(src, idx):
    j = idx - 1
    while j >= 0 and src[j] in ' \t\r\n':
        j -= 1
    if j < 0 or not (src[j].isalnum() or src[j] in '_$'):
        return ''
    end = j
    while j >= 0 and (src[j].isalnum() or src[j] in '_$'):
        j -= 1
    return src[j + 1:end + 1]


def chain_of(src, sym):
    """The chain containing `sym`, or None."""
    for names, body, start in module_chains(src):
        if sym in names:
            return names, body, start
    return None


def module_bindings(src):
    """name -> ('import', export) | ('local', text) for module-scope bindings."""
    out = {}
    for name, export in module_imports(src).items():
        out[name] = ('import', export)

    codes = list(code_positions(src))
    n = len(codes)
    depth = 0
    paren = 0
    i = 0
    while i < n:
        idx, ch = codes[i]
        if depth != 0 or paren != 0:
            if ch == '{':
                depth += 1
            elif ch == '}':
                depth -= 1
            elif ch == '(':
                paren += 1
            elif ch == ')':
                paren -= 1
            i += 1
            continue
        if ch == '{':
            depth += 1
            i += 1
            continue
        if ch == '}':
            depth -= 1
            i += 1
            continue
        if ch == '(':
            paren += 1
            i += 1
            continue
        if ch == ')':
            paren -= 1
            i += 1
            continue
        if ch.isalpha() or ch in '_$':
            j = i
            while j < n and (src[codes[j][0]].isalnum() or src[codes[j][0]] in '_$'):
                j += 1
            word = src[idx:codes[j - 1][0] + 1]
            nxt = codes[j][1] if j < n else ''
            if word == 'function' or word == 'class':
                m = re.match(r'(?:function|class)\s+([A-Za-z_$][\w$]*)', src[idx:])
                if m and m.group(1) not in out:
                    name = m.group(1)
                    brace = src.find('{', idx + m.end())
                    if brace >= 0:
                        out[name] = ('local', src[idx:_match_brace(src, brace)])
                    else:
                        out[name] = ('local', src[idx:idx + m.end()])
                i = j
                continue
            if nxt == '=' and j + 1 < n and codes[j + 1][1] not in '=><!' \
                    and codes[j + 1][1] != '=':
                prev_ch = codes[i - 1][1] if i else ''
                prev_word = _prev_word(src, idx)
                if prev_ch in ('', ',', ';', '{', '}') or prev_word in ('const', 'let', 'var'):
                    value_start = codes[j + 1][0]
                    value_end = _value_end(codes, j + 1)
                    if value_end is not None and word not in out:
                        out[word] = ('local', src[idx:value_end])
                    i = j + 1
                    continue
            i = j
            continue
        i += 1
    return out
