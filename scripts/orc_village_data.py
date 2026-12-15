"""The Orc Village stage, defined once.

The stage is written into two places, and they have to agree:

  * `scripts/prepare-client-1201.py` writes it into the official
    2026-12-01 build: the playable stage table (`u1` of the shared
    bundle, exported as `pt`), the monster table (`_l`, exported as
    `Xe`), the drop table (`Ff`, exported as `qi`), the map name table
    (`wX`, exported as `cK`) and the catalog of the build (`We`, in the
    main bundle).
  * `scripts/add-orc-village-stage.py` writes it into
    `client/rules.json`, which is the server's own copy of the very
    same tables.

Why this stage and not another one
---------------------------------

The partner deployment (PhilForge) has four stages this deployment
does not: Orc Village, the Forest Labyrinth, Glast Heim and the
Geffen Basement Floor 2.  Of those, Orc Village is the one whose art
is **already imported here**: the map (`gef_fild10`), the two new
monsters (`orc_baby`, `orc_archer`) and the sounds came in with
`scripts/import-philforge-assets.py` and are listed in
`client/assets/manifest-philforge.json`.  What is missing is only the
rule data, and the rule data is what this file holds.

It is also the one with no dependency on another stage, so it can be
played on its own, and it is a tier-3 stage, so it does not need the
jewel rule of tier 4 to be settled first.

Where the numbers come from
---------------------------

The waves and the two new monsters are the partner deployment's own
(`standalone-orc-village.js`, PhilForge commit
`998eccb9118e2ede34d7cc06961ba078f38f1b91`), which is the
specification of the stage.  The partner's module states the intent
plainly:

  * "Orc Baby and Orc Archer take over the combat budget of the
    Kobold and Goblin/Kobold Archer roles they replace, so the stage's
    difficulty curve is unchanged."  The two newcomers therefore take
    the role of `kobold_3` and `goblin_archer` in the wave table, and
    the gear of those two roles is what they drop.
  * "Orc Village is a Lv 44-48 stage, but most of its residents keep
    the low levels they have elsewhere (Prontera Castle uses the same
    orcs).  Base EXP halves for every level the character is above the
    monster, so these levels apply only to kills on this stage."

The difficulty of the stage is **not** copied from the partner: the
engine computes it, and this is how it computes it.

  * `mixPool` is the union of the pools of every wave of the stage
    (`this.mixPool=[...new Set(this.script.waves.flatMap(O=>O.pool))]`),
    so a monster of any wave can appear in any wave.
  * `spawnEnemy` then normalises the monster to the average of the
    wave it appears in:
        y=i.hp>0?M.hp/i.hp:1, p=i.damage>0?M.damage/i.damage:1,
        b=i.exp>0?M.exp/i.exp:1
    with `M` the average of the wave (`waveRef`).  The health of a
    monster therefore *is* the average of its wave, and its damage is
    the average of its wave: the numbers of the individual monsters do
    not decide the difficulty at all.
  * `mobCurve` replaces the curve of the stage with the curve of a
    referenced stage, scaled:
        function ff(t,e){const a=t.mobCurve,o=a&&u1[a.like];...
    The stage therefore names a stage it borrows its curve from, and a
    multiplier.

So the curve of this stage is the curve of `geffen` scaled, the way
`goblin_camp` and `goblin_throne` do it, because the Orc Village is
the same line of content: the Geffen field.  The numbers that are
*not* computed by the engine -- the wave table, the boss schedule, the
boss health, the starting cell and the run length -- are the ones the
partner's module and its deployment carry, and they are set here.

The level of the stage is 44-48 in the partner's catalog, and the
Gearscore gate is 400.  The gate is not copied blindly: the partner
runs a different gear table, so the gate here is the one this
deployment's own tier-3 line uses for a stage of that position.  The
`tier` is 3, which is what the partner's catalog says.

The monsters of the stage
-------------------------

`orc_warrior`, `orc_lady` and `orc_skeleton` already exist in this
build -- Prontera Castle uses the same orcs.  Only the two newcomers
are added:

  * `orc_baby` -- takes the role of `kobold_3` (Kobold, level 34).
  * `orc_archer` -- takes the role of `goblin_archer` (Goblin Archer,
    level 34), and it is a ranged monster.

Their health and damage are the numbers of the partner's module, and
their gear is the gear of the role they replace, so that the stage
gives the same loot as the roles it stands on.

The level table
---------------

`ORC_VILLAGE_MOB_LEVELS` of the partner sets the level of every
resident of the stage, which applies to the experience of the kill and
nothing else:

    orc_skeleton: 44, orc_warrior: 45, orc_lady: 46,
    orc_baby: 47, orc_archer: 48

The partner states the rule itself: "Base EXP halves for every level
the character is above the monster, so these levels apply only to
kills on this stage.  They do not change monster strength, which comes
from the stage's own scaling."  This build has the same rule, in
`scripts/native-api.js`, so the table is carried over as it is.
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

MAP = 'gef_fild10'
BGM = 'orc_village'
START = [200, 186]
RUN_LENGTH = 720
JOB_CAP = 20
JOB_EXP = 3
MOOD = 'field'

# The curve the stage borrows.  The Geffen field is the line this stage
# stands on, the way `geffen` itself does.
MOB_CURVE = {'like': 'goblin_camp', 'mult': 1.5}

MOB_HP = 0.791
MOB_ATK = 0.857
MOB_DMG = 0.75
CLIMB = 2.059
HP_CLIMB = 2.091
GEM_EXP = 0.68

RAMP = {
    'hp': 0.104,
    'damage': 0.3,
    'gems': 0.25,
    'full': 450,
    'early': {'hp': 0.24, 'until': 60},
}

# The wave table, the partner's own (`ORC_VILLAGE_WAVES`).
WAVES = [
    {'from': 0, 'to': 90, 'pool': ['orc_warrior', 'orc_lady', 'orc_baby'],
     'perSecond': 1.2, 'maxAlive': 55},
    {'from': 90, 'to': 180,
     'pool': ['orc_warrior', 'orc_lady', 'orc_archer', 'orc_skeleton'],
     'perSecond': 2, 'maxAlive': 97},
    {'from': 180, 'to': 330,
     'pool': ['orc_warrior', 'orc_lady', 'orc_skeleton', 'orc_archer'],
     'perSecond': 2.8, 'maxAlive': 138},
    {'from': 330, 'to': 480,
     'pool': ['orc_warrior', 'orc_lady', 'orc_archer', 'orc_skeleton', 'orc_baby'],
     'perSecond': 3.6, 'maxAlive': 193},
    {'from': 480, 'to': 600,
     'pool': ['orc_warrior', 'orc_lady', 'orc_skeleton', 'orc_archer', 'orc_baby'],
     'perSecond': 4.6, 'maxAlive': 248},
    {'from': 600, 'to': 720,
     'pool': ['orc_warrior', 'orc_lady', 'orc_skeleton', 'orc_archer'],
     'perSecond': 5.6, 'maxAlive': 300},
]

# The bosses of the stage and the second at which each one arrives.
BOSSES = [
    {'id': 'kobold_leader', 't': 180},
    {'id': 'high_orc', 't': 390},
]

MVP_AT = [180, 390]

# The catalog entry of the build: the stage card the client shows.
CATALOG = {
    'id': 'orc_village',
    'name': 'Aldea orca',
    'place': 'Al oeste de Geffen',
    'levels': '44–48',
    'tier': 3,
    'gsMin': 400,
}

# The Chinese names of the stage, the ones the rule file of this
# deployment already carries.  The build shows the Spanish names of the
# partner and translates them in the shared bundle; the rule file of
# the server carries the Chinese ones, like every other stage of it.
NAME_ZH = '獸人村'
PLACE_ZH = '吉芬西側'

# The stage this one stands behind in the catalog.
#
# The order of the catalog is not cosmetic: the unlock of a stage asks
# for the MVP of the stage before it (`Ym` in the build), so where the
# entry goes decides which boss a player has to beat first.
#
# The partner deployment's own catalog runs:
#
#     goblin_throne, pyramid, orc_village, labyrinth, glast_heim
#
# so this stage goes after `pyramid`.  Placing it before would make the
# Morroc Pyramid -- a stage that is already deployed -- ask for the
# Kobold Leader instead of the Goblin King.
#
# This is the position in the catalog only.  It is not part of the
# catalog entry itself, so it never reaches the rule file.
AFTER = 'pyramid'

# The two newcomers.  The rest of the residents already exist.
MONSTERS = [
    {'id': 'orc_baby', 'name': 'Orc Baby', 'level': 47, 'hp': 4800,
     'speed': 105, 'damage': 42, 'exp': 23, 'radius': 15},
    {'id': 'orc_archer', 'name': 'Orc Archer', 'level': 48, 'hp': 5250,
     'speed': 60, 'damage': 45, 'exp': 25, 'radius': 16,
     'ranged': {'range': 380, 'cd': 4.3, 'warn': 0, 'windup': .3,
                'radius': 0, 'fx': 'fx_arrow', 'arrow': 560}},
]

# The gear of the two newcomers: the gear of the role each of them
# replaces, so that the stage gives the same loot as the roles it
# stands on.  Cards are not aliased, the partner says so too.
GEAR_SOURCES = {
    'orc_baby': 'kobold_3',
    'orc_archer': 'goblin_archer',
}

# The level of every resident of the stage.  It applies to the
# experience of the kill and to nothing else.
MOB_LEVELS = {
    'orc_skeleton': 44,
    'orc_warrior': 45,
    'orc_lady': 46,
    'orc_baby': 47,
    'orc_archer': 48,
}

# The kind table of the build holds the race, the element and the size
# of a monster, which is what the tooltip of the monster and the
# multiplier of a hit against it are read from.
#
# The two newcomers are read out of the partner's own bundle, which is
# the build that defines them:
#
#     orc_baby:   te("demihuman", "earth", "small")
#     orc_archer: te("demihuman", "earth", "medium")
#
# The race is not cosmetic: the multiplier of a hit against a monster is
# read from it, so a newcomer written as a `brute` would take a
# different share of a hit than the one the partner gives it.
KINDS = {
    'orc_baby': ('demihuman', 'earth', 'small'),
    'orc_archer': ('demihuman', 'earth', 'medium'),
}

# The health of the bosses, taken from the line of this build: the
# bosses of this stage are the bosses of the Geffen field, so their
# health is the health they have in `geffen`.
BOSS_HP = {
    'kobold_leader': 789474,
    'high_orc': 1473684,
}

# The drop table of the pristine build, read once, so that the gear of
# the two newcomers can be copied out of it.
_SOURCE_ENTRIES = None
_PRISTINE = ROOT / 'reference/official-2026.12.01/build/soul_linker-JI7_ZzFw.js'


def _read_source_entries():
    """Read the drop table of the pristine build.

    The drop table of the build is the table `Ff` of the shared bundle,
    which is written as `monsterId:[{id:..,rate:..},...]`.  The entries
    of the two roles this stage stands on are read out of it, so the
    copy written into the build is a copy of the entries the build
    itself holds, and the server's copy is the same entries.

    The table is written in the build's own form, where the keys of an
    object are not quoted, so it is read with a small reader of its own
    and not with a JSON parser.
    """
    global _SOURCE_ENTRIES
    if _SOURCE_ENTRIES is not None:
        return
    import re

    source = _PRISTINE.read_text('utf8')
    entries = {}
    for name in GEAR_SOURCES.values():
        found = re.search(
            r'(?<![A-Za-z0-9_])' + re.escape(name) + r':(\[[^\]]*\])',
            source)
        if not found:
            raise KeyError(
                'the drop table of the build has no %r' % (name,))
        entries[name] = _parse_entries(found.group(1))
    _SOURCE_ENTRIES = entries


def _parse_entries(text):
    """Read the entries of the drop table of the build.

    The form is `[{id:1355,rate:5},{id:2316,rate:3}]`: a list of
    objects with the keys `id` and `rate` and no quotes on the keys.
    """
    import re

    entries = []
    for match in re.finditer(r'\{id:(\d+),rate:([^}]+)\}', text):
        entries.append({'id': int(match.group(1)),
                        'rate': float(match.group(2))})
    if not entries:
        raise ValueError('the drop entries %r could not be read' % (text,))
    return entries


def _js_number(value):
    """A number the way the build writes it.

    The build writes the numbers of a stage with the shortest form that
    round-trips, so a float that is whole is written whole.  The
    generator writes the same form, so the stage the build ends up with
    is the stage this file describes.
    """
    if isinstance(value, bool):
        raise TypeError('bool is not a number')
    if isinstance(value, int):
        return str(value)
    if value == int(value) and abs(value) < 1e15:
        return str(int(value))
    return repr(value)


def _js(value):
    """A value as the build writes it: a JSON body without the quotes
    on the keys."""
    if isinstance(value, dict):
        return '{' + ','.join(
            '%s:%s' % (key, _js(value[key])) for key in value) + '}'
    if isinstance(value, list):
        return '[' + ','.join(_js(item) for item in value) + ']'
    if isinstance(value, bool):
        return '!0' if value else '!1'
    if isinstance(value, str):
        return '"%s"' % value.replace('\\', '\\\\').replace('"', '\\"')
    if isinstance(value, (int, float)):
        return _js_number(value)
    raise TypeError('cannot write %r as the build writes it' % (value,))


def stage():
    """The stage, the way the rule file of the server holds a stage."""
    return {
        'map': MAP,
        'bgm': BGM,
        'start': list(START),
        'runLength': RUN_LENGTH,
        'jobCap': JOB_CAP,
        'jobExp': JOB_EXP,
        'mood': MOOD,
        'climb': CLIMB,
        'hpClimb': HP_CLIMB,
        'mobHp': MOB_HP,
        'mobAtk': MOB_ATK,
        'mobDmg': MOB_DMG,
        'gemExp': GEM_EXP,
        'mobCurve': dict(MOB_CURVE),
        'ramp': json_copy(RAMP),
        'waves': json_copy(WAVES),
        'bosses': json_copy(BOSSES),
        'bossHp': dict(BOSS_HP),
        'mvpAt': list(MVP_AT),
    }


def json_copy(value):
    """A deep copy of the rule data, so that a caller cannot change
    the source of the file."""
    if isinstance(value, dict):
        return {key: json_copy(value[key]) for key in value}
    if isinstance(value, list):
        return [json_copy(item) for item in value]
    return value


def wave_pool():
    """Every monster of the stage, in the order the waves name them."""
    pool = []
    for wave in WAVES:
        for monster in wave['pool']:
            if monster not in pool:
                pool.append(monster)
    return pool


def catalog_entry():
    """The catalog entry of the build, the stage card the client shows.

    The build computes it from the stage table (`sn`), so it is written
    here the same way: the monsters of the stage are the monsters of its
    waves, its minis are its bosses but the last, and its MVP is its
    last boss.
    """
    return {
        'id': CATALOG['id'],
        'name': NAME_ZH,
        'place': PLACE_ZH,
        'levels': CATALOG['levels'],
        'tier': CATALOG['tier'],
        'gsMin': CATALOG['gsMin'],
        'monsters': wave_pool(),
        'minis': [{'id': boss['id'], 't': boss['t']} for boss in BOSSES[:-1]],
        'mvp': {'id': BOSSES[-1]['id'], 't': BOSSES[-1]['t']},
        'map': MAP,
    }


def js_stage():
    """The stage as the `u1` entry of the build."""
    waves = ','.join(
        '{from:%s,to:%s,pool:[%s],perSecond:%s,maxAlive:%s}' % (
            wave['from'], wave['to'],
            ','.join('"%s"' % name for name in wave['pool']),
            _js_number(wave['perSecond']), wave['maxAlive'])
        for wave in WAVES)
    bosses = ','.join(
        '{id:"%s",t:%s}' % (boss['id'], boss['t']) for boss in BOSSES)
    boss_hp = ','.join(
        '"%s":%s' % (name, value) for name, value in BOSS_HP.items())
    return (
        'orc_village:{map:"%s",bgm:"%s",start:[%s,%s],mvpAt:[%s,%s],waves:[%s],'
        'runLength:%s,jobCap:%s,jobExp:%s,mood:"%s",bosses:[%s],'
        'ramp:{hp:%s,damage:%s,gems:%s,full:%s,early:{hp:%s,until:%s}},'
        'climb:%s,hpClimb:%s,mobHp:%s,mobAtk:%s,mobDmg:%s,gemExp:%s,'
        'mobCurve:{like:"%s",mult:%s},bossHp:{%s}}' % (
            MAP, BGM, START[0], START[1], MVP_AT[0], MVP_AT[1], waves,
            RUN_LENGTH, JOB_CAP, JOB_EXP, MOOD, bosses,
            _js_number(RAMP['hp']), _js_number(RAMP['damage']),
            _js_number(RAMP['gems']), RAMP['full'],
            _js_number(RAMP['early']['hp']), RAMP['early']['until'],
            _js_number(CLIMB), _js_number(HP_CLIMB),
            _js_number(MOB_HP), _js_number(MOB_ATK), _js_number(MOB_DMG),
            _js_number(GEM_EXP),
            MOB_CURVE['like'],
            _js_number(MOB_CURVE['mult']),
            boss_hp))


def js_monsters():
    """The two newcomers as the `Q()` calls of the build."""
    return ';'.join('Q(%s)' % _js(monster) for monster in MONSTERS)


def js_kinds():
    """The two newcomers as the entries of the kind table of the build."""
    return ','.join(
        '%s:te("%s","%s","%s")' % (mid, kind[0], kind[1], kind[2])
        for mid, kind in KINDS.items())


def js_drops():
    """The gear of the two newcomers as the entries of the drop table.

    The gear of a newcomer is the gear of the role it replaces, so the
    drop table of the build gains a **copy** of that role's entries.
    The partner's module does the same thing at run time
    (`registerOrcVillageGearDrops`): it copies the entries of the
    source role, so that the stage gives the same loot as the role it
    stands on, without the source role losing anything.

    The copy is made here, at generation time, out of the drop table of
    the pristine bundle, so the build holds the entries and the server
    holds the same entries in `client/rules.json`.  The two cannot
    drift, because both are copies of the same source.
    """
    return ','.join(
        '%s:%s' % (mid, _js(source_entries(source)))
        for mid, source in GEAR_SOURCES.items())


def source_entries(source):
    """The entries of the drop table of the build for the given role.

    The drop table of the pristine bundle is the source of truth.  It is
    read here, once, so that the copy written into the build is the
    copy of the entries the build itself holds.
    """
    if _SOURCE_ENTRIES is None:
        _read_source_entries()
    if source not in _SOURCE_ENTRIES:
        raise KeyError('the drop table of the build has no %r' % (source,))
    return _SOURCE_ENTRIES[source]


def js_map_name():
    """The name of the map, for the map name table of the build."""
    return 'orc_village:"%s"' % CATALOG['name']
