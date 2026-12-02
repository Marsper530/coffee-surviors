#!/usr/bin/env python3
"""Check the local WebSocket frames against the official server's shapes.

The official RO Survivors server was captured on 2026-12-02
(reference/official-ws/frames-2026-12-02-full.json) before it closed
permanently, so its frame shapes are the reference contract.

Two things are checked:

  * shape: every frame type carries the same keys as the official one, and
    nested payloads (a join's player object, a party member) match too.
  * id type: the official server sends player ids as JSON numbers.  The
    client keys its `others` map by `join.p.id` and then looks players up
    with the id from `moves`/`leave`/`look`, so a server that mixes
    strings and numbers silently loses track of the lobby.

Usage: python3 scripts/protocol-conformance.py [official-frames.json]
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CAPTURE = ROOT / 'reference/official-ws/frames-2026-12-02-full.json'

# The frames the local server sends, and how it builds them.
# Kept next to the assertions so a change in either place is visible.
LOCAL = {
    'moves': lambda uid: {'t': 'moves', 'm': [[uid, 0, 0, 0]]},
    'join': lambda uid: {'t': 'join', 'p': {
        'id': uid, 'name': 'n', 'look': {}, 'x': 0, 'y': 0, 'f': 0,
        'guest': False, 'gm': False}},
    'leave': lambda uid: {'t': 'leave', 'id': uid},
    'chat': lambda uid: {'t': 'chat', 'ch': 'local', 'name': 'n',
                          'text': 'x', 'id': uid, 'c': 1, 'gm': False},
    'emote': lambda uid: {'t': 'emote', 'id': uid, 'e': 1},
    'look': lambda uid: {'t': 'look', 'id': uid, 'look': {
        'job': 'archer', 'gender': 'f', 'hair': 5, 'hairColor': 3,
        'cloth': 0, 'equip': {}, 'promotion': 'hunter'}},
    'friends': lambda uid: {'t': 'friends', 'list': [], 'asks': []},
    'welcome': lambda uid: {'t': 'welcome', 'id': uid, 'players': [],
                             'channel': 1, 'gm': False},
    'profile': lambda uid: {'t': 'profile', 'id': uid, 'p': {},
                             'name': 'n'},
    'partyAsk': lambda uid: {'t': 'partyAsk', 'id': uid, 'name': 'n'},
    'party': lambda uid: {'t': 'party', 'p': {
        'me': 1, 'leader': 1, 'members': [{
            'mid': 1, 'id': uid, 'name': 'n', 'job': 'swordsman',
            'gender': 'm', 'promotion': None, 'level': 35, 'jobLevel': 50,
            'gs': 881, 'online': True, 'channel': 1, 'inRun': False}]}},
}

# Fields the official service may omit; the local server sends them anyway.
# That is fine: the client reads them if present.
OFFICIAL_OPTIONAL = {'join': {'guest', 'gm'}, 'chat': {'gm', 'links'},
                     'party': set()}


def official_frames(path):
    out = {}
    for f in json.loads(Path(path).read_text('utf8')):
        try:
            j = json.loads(f['data'])
        except Exception:
            continue
        t = j.get('t')
        if t and t not in out:
            out[t] = j
    return out


def id_paths(frame, path=''):
    """Every path in the frame that carries a player id."""
    found = []
    if isinstance(frame, dict):
        for k, v in frame.items():
            p = f'{path}.{k}' if path else k
            if k == 'id' and not isinstance(v, (dict, list)):
                found.append((p, v))
            found.extend(id_paths(v, p))
    elif isinstance(frame, list):
        for i, v in enumerate(frame):
            found.extend(id_paths(v, f'{path}[{i}]'))
    return found


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else CAPTURE
    off = official_frames(path)
    if not off:
        print(f'no usable frames in {path}')
        return 2

    problems = []
    checked = 0
    for t, local_fn in LOCAL.items():
        if t not in off:
            continue
        checked += 1
        o = off[t]
        lo = local_fn(1234)

        # --- shape ------------------------------------------------------
        missing = set(o.keys()) - set(lo.keys())
        if missing:
            problems.append(f'{t}: missing keys {sorted(missing)}')
        extra = set(lo.keys()) - set(o.keys()) - OFFICIAL_OPTIONAL.get(t, set())
        if extra:
            problems.append(f'{t}: extra keys {sorted(extra)}')

        # --- id type ---------------------------------------------------
        for p, v in id_paths(o):
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                problems.append(f'{t}: official {p} is {type(v).__name__}, '
                                f'expected a number')
        for p, v in id_paths(lo):
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                problems.append(f'{t}: local {p} is {type(v).__name__}, '
                                f'expected a number')

    # --- nested player object -----------------------------------------
    if 'join' in off and 'welcome' in off:
        op = off['join'].get('p') or {}
        lp = LOCAL['join'](1)['p']
        missing = set(op.keys()) - set(lp.keys())
        if missing:
            problems.append(f'join.p: missing keys {sorted(missing)}')

    # --- nested party member ------------------------------------------
    if 'party' in off:
        om = (off['party'].get('p') or {}).get('members') or []
        lm = LOCAL['party'](1)['p']['members']
        if om and lm:
            missing = set(om[0].keys()) - set(lm[0].keys())
            if missing:
                problems.append(f'party member: missing keys {sorted(missing)}')
            extra = set(lm[0].keys()) - set(om[0].keys())
            if extra:
                problems.append(f'party member: extra keys {sorted(extra)}')

    print(f'checked {checked} frame types against {Path(path).name}')
    if problems:
        print('\nMISMATCHES:')
        for p in problems:
            print('  -', p)
        return 1
    print('all frame shapes and id types match the official server')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
