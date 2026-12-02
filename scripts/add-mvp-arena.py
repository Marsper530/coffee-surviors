"""Add the Ms008 arena (stage id `mvp_arena`) to client/rules.json.

Ms008 is the official 1.0 "The Last Ride" NPC in the Prontera plaza.
Pressing space next to her opens a challenge that is a separate arena
mode rather than one of the regular story stages, so the local backend
has to know about it explicitly.

The definition is copied from the official 2026-12-01 build
(reference/official-2026.12.01/build/soul_linker-JI7_ZzFw.js), which
builds it as:

    const SO = "mvp_arena", wO = 60, MO = [25e4, 15e5];
    const Ub = [...new Set(Object.values(u1).flatMap(t => [
        ...t.bosses.map(e => e.id), ...t.rare ? [t.rare.id] : []]))]
        .filter(t => t !== "goblin_king_t" && monsters[t]?.boss);
    function CO() {                       // boss hp scaled onto a log scale
        const hp = Ub.map(n => monsters[n].hp);
        const e = Math.log(Math.min(...hp));
        const a = Math.max(1e-9, Math.log(Math.max(...hp)) - e);
        const [o, s] = MO;
        return Object.fromEntries(Ub.map(n => [n,
            Math.round((o + (Math.log(monsters[n].hp) - e) / a * (s - o)) / .95)]));
    }
    u1[SO] = {
        map: "endless", bgm: "endless", runLength: 1e9, charExp: 0,
        waves: [{from: 0, to: 45, pool: ["poring"], perSecond: 8, maxAlive: 90},
                {from: 45, to: 1e9, pool: ["poring"], perSecond: 0, maxAlive: 0}],
        bosses: Ub.map(t => ({t: wO, id: t})),
        bossHp: CO(), gemExp: 12,
        arena: {theme: "prontera", eliteEvery: 2.9, chestCost: 1}
    };

The live official service confirms the rules shown to the player:
45 seconds of porings with elite porings dropping a 1 zeny chest, every
MVP and boss (40 of them) appearing together at minute one, no time
limit and no difficulty, playable in a party, and a Baphomet card
[Prize] per account once all bosses are defeated.

Usage:  python3 scripts/add-mvp-arena.py [--dry-run]
"""
from pathlib import Path
import json
import math
import sys

ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / 'client/rules.json'

STAGE_ID = 'mvp_arena'
BOSS_AT = 60          # every MVP and boss appears together at minute one
HP_LOW, HP_HIGH = 25e4, 15e5
ELITE_EVERY = 2.9
CHEST_COST = 1


def boss_ids(rules):
    """The official Ub set: every boss used by a stage, minus goblin_king_t."""
    ids = set()
    for stage in rules['stages'].values():
        for boss in stage.get('bosses') or []:
            ids.add(boss['id'] if isinstance(boss, dict) else boss)
        rare = stage.get('rare')
        if rare:
            ids.add(rare['id'])
    monsters = rules['monsters']
    return sorted(
        mid for mid in ids
        if mid != 'goblin_king_t' and monsters.get(mid, {}).get('boss'))


def boss_hp(rules, ids):
    """The official CO() log-scale boss hp mapping."""
    monsters = rules['monsters']
    hp = [monsters[mid]['hp'] for mid in ids]
    low = math.log(min(hp))
    span = max(1e-9, math.log(max(hp)) - low)
    return {
        mid: round((HP_LOW + (math.log(monsters[mid]['hp']) - low) / span *
                    (HP_HIGH - HP_LOW)) / .95)
        for mid in ids
    }


def build_stage(rules):
    ids = boss_ids(rules)
    return {
        'map': 'endless',
        'bgm': 'endless',
        'runLength': 1000000000,
        'charExp': 0,
        'waves': [
            {'from': 0, 'to': 45, 'pool': ['poring'], 'perSecond': 8, 'maxAlive': 90},
            {'from': 45, 'to': 1000000000, 'pool': ['poring'], 'perSecond': 0, 'maxAlive': 0},
        ],
        'bosses': [{'t': BOSS_AT, 'id': mid} for mid in ids],
        'bossHp': boss_hp(rules, ids),
        'gemExp': 12,
        'arena': {'theme': 'prontera', 'eliteEvery': ELITE_EVERY, 'chestCost': CHEST_COST},
    }


def main():
    rules = json.loads(RULES.read_text('utf8'))
    stage = build_stage(rules)
    print(f"stage {STAGE_ID}: {len(stage['bosses'])} bosses, "
          f"boss hp {min(stage['bossHp'].values())}..{max(stage['bossHp'].values())}")
    if '--dry-run' in sys.argv:
        print(json.dumps(stage, ensure_ascii=False, indent=1)[:1200])
        return
    if STAGE_ID in rules['stages']:
        print(f'{STAGE_ID} already present, replacing')
    rules['stages'][STAGE_ID] = stage
    RULES.write_text(json.dumps(rules, ensure_ascii=False, indent=1, sort_keys=True), 'utf8')
    print(f'wrote {RULES.relative_to(ROOT)}')


if __name__ == '__main__':
    main()
