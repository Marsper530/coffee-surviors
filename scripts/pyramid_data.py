"""The Morroc Pyramid stage, defined once.

The stage is written into two places, and they have to agree:

  * `scripts/prepare-client-1201.py` writes it into the official
    2026-12-01 build: the playable stage table (`u1` of the shared
    bundle, exported as `pt`), the monster table (`_l`, exported as
    `Xe`), the drop table (`Ff`, exported as `qi`), the map name table
    (`wX`, exported as `cK`), the catalog of the build (`We`, in the
    main bundle) and the tier-3 boss skill table (`S1`).
  * `scripts/add-pyramid-stage.py` writes it into `client/rules.json`,
    which is the server's own copy of the very same tables.

Why it is a regular stage and not a story stage
------------------------------------------------

The build keeps the pyramid in its catalog (`We`), next to
`goblin_throne` and `louyang`, and every other entry of that catalog is
expanded with `sn(...)`, which copies the fields of the playable stage
table:

    function sn(a){const e=pt[a],t=e.bosses.map(s=>({id:s.id,t:s.t}));
      return{monsters:[...new Set(e.waves.flatMap(s=>s.pool))],
             minis:t.slice(0,-1),mvp:t[t.length-1],map:e.map,
             storyOnly:e.storyOnly,season:e.season}}

The pyramid is the one entry that is not expanded, so it has no `map`,
and the stage card of the client renders it as "Próximamente" -- the
stage can be seen but not entered.  Giving it a playable definition and
expanding it with `sn(...)` is what opens it.

`We` is the catalog of *every* stage, not a story table: `geffen`,
`payon` and `goblin_throne` are in it too, and only the entries with a
`story:` field (`sunken` -> `sunken_story`, `prt_castle` -> `castle`)
are story stages.

A story stage would not work in this build either:

  * the engine only knows two story classes, `sunken` and `castle`
    (`this.script.story==="sunken"?new C8(this):this.script.story==="castle"&&new I8(this)`),
    so there is no generic story stage to hook the pyramid onto;
  * a story stage suppresses the jewels
    (`scripts/native-api.js`: `if(stage.arena||stage.season||stage.story)return out`),
    and the pyramid is a tier-3 stage, which is exactly where the
    jewels come from.

The stage that follows it is `louyang`, and it is not locked by the
pyramid: the unlock rule skips the MVP requirement for a season stage
(`Ym()`: `const i=s.season||o<0?null:We[o]`).

Where the numbers come from

  * The waves are the upstream partner build's (PhilForge, commit
    998eccb9118e2ede34d7cc06961ba078f38f1b91), which is the
    specification of the stage: its wave table names `mummy`, `isis`,
    `ancient_mummy`, `mimic` and `matyr`.  The weak fillers of that
    build (`familiar`, `drainliar`, `whisper` -- levels 9 to 14) are
    replaced by the undead line of this build (`zombie`, `skel_soldier`,
    `skel_archer` -- levels 26 to 27), which is the line the pyramid
    stands on, and the boundaries of the waves are the boundaries of the
    tier-3 line of this build, because the run is as long as a run of
    `geffen` is.

  * The difficulty of the stage is *not* copied from anywhere: the
    engine computes it, and this is how it computes it.

      - `mixPool` is the union of the pools of every wave of the stage
        (`this.mixPool=[...new Set(this.script.waves.flatMap(O=>O.pool))]`),
        so a monster of any wave can appear in any wave.
      - `spawnEnemy` then normalises the monster to the average of the
        wave it appears in:
            y=i.hp>0?M.hp/i.hp:1, p=i.damage>0?M.damage/i.damage:1,
            b=i.exp>0?M.exp/i.exp:1
        with `M` the average of the wave (`waveRef`).  The health of a
        monster therefore *is* the average of its wave, and its damage
        is the average of its wave: the numbers of the individual
        monsters do not decide the difficulty at all.
      - `mobCurve` replaces the curve of the stage with the curve of a
        referenced stage, scaled:
            function ff(t,e){const a=t.mobCurve,o=a&&u1[a.like];...
              const i=iw(t,e),n=Math.min(120,t.runLength,o.runLength),
                r=e<=n?e:n+(e-n)*(o.runLength-n)/Math.max(1,t.runLength-n),
                i=iw(o,r);
              return{hp:s.hp>0?i.hp*a.mult/s.hp:1, ...}

        so the difficulty of the pyramid is the difficulty of
        `payon_cave` at the mapped time, times `mult`.  The chain of
        the tier-3 line is one step at a time:
            geffen        1.3
            goblin_camp   1.3*1.15
            goblin_throne 1.3*1.15*1.1
            pyramid       1.3*1.15*1.1*1.05

    The health of the individual monsters is therefore a formality (the
    engine cancels it out), but it is kept sane -- a tier-3 number --
    so the numbers of the file mean something to a reader.

  * What the individual numbers *do* decide is the experience of the
    character and the jewels of the run:

      - the character gains the experience of the monster it killed, at
        the monster's own level (`this.charExp.kill(e.def.level,
        e.def.exp)`), so the five new monsters carry a level and an
        experience of the tier-3 line;
      - the jewels of a kill are the average experience of the wave
        times the jewel ramp, because the multiplier of the monster
        (`b`) cancels its own experience again
        (`gemMult=g.gems*(gemExp)*b`, and the value of the gem is
        `e.def.exp*e.gemMult`).

    The wave averages of the experience are therefore the numbers that
    decide the jewels, and they are the tier-3 baseline of the official
    build, one step on:

        wave   health   damage   experience   jewels
        0      4050     37.3     21.0         5.3
        1      4000     37.8     21.3         7.5
        2      4220     39.3     21.9         9.9
        3      4515     41.0     23.0         13.8
        4      4676     41.7     23.5         17.6
        5      4723     42.1     23.3         21.0

    which is `geffen` (3850-4475 health, 35.5-40 damage, 20-22.2
    experience) and `goblin_throne` (4130-5361 health, 37.8-44.8
    damage, 22-24.5 experience) with the pyramid's own monsters in it.

  * The boss health follows the official convention: the target health
    of the boss, divided by the 0.95 the engine takes off every
    monster (`bossHp:{kobold_leader:Math.round(185e4/.95)}`).  The
    engine multiplies that back onto the health of the monster, so the
    boss ends up with exactly the target health.

  * The gate, the levels and the tier are the build's own (`gsMin:1200`,
    levels 41-50, tier 3).

The licence of the upstream partner build is not settled (see
`reference/philforge/modules-lock.json`), so only its *data* is used
here.  The upstream behavioural modules are not vendored into the
official build.
"""

# --- the stage -------------------------------------------------------------

# The map of the pyramid: `client/assets/maps/pyramid/map.json`, 102x102
# cells, collision and altitude at 204x204.  The map names its own start
# point, `[102, 163]`, in the units of the collision grid, and that point
# is walkable.  The engine only reads the start point of the *stage* for a
# stage that is not a story stage, so the stage has to name it as well.
MAP = 'pyramid'

# `glast` is a track of the official manifest
# (`client/assets/manifest.json` -> `bgm/glast.mp3`), and the official
# story uses it too (`H.music("glast")`).
BGM = 'glast'

# The mood of the stage: the atmosphere of the build (`gloom` for the
# sunken ship, `cave` for the payon cave, `sewer` for the sewers).  The
# pyramid is a dark place under the desert.
MOOD = 'cave'

# The start point of the stage and the place the MVP appears, in the
# units the engine uses: the units of the collision grid of the map
# (204x204), the same units the map itself uses and the same units the
# other stages use (`louyang` names [136,164], which is what its map
# names too).  Both points are walkable and in the same connected region
# as the rest of the map, so neither the player nor the MVP can start
# inside a wall.
START = [102, 163]
MVP_AT = [102, 102]

# The waves of the upstream partner build, with its weak fillers replaced
# by the undead line of this build, on the boundaries of the tier-3 line
# (the boundaries of `geffen`, whose run is also 540 seconds long).
WAVES = [
    {'from': 0, 'to': 60, 'pool': ['mummy', 'zombie'],
     'perSecond': 1.2, 'maxAlive': 55},
    {'from': 60, 'to': 120, 'pool': ['mummy', 'zombie', 'isis', 'skel_soldier'],
     'perSecond': 2, 'maxAlive': 97},
    {'from': 120, 'to': 210,
     'pool': ['skel_soldier', 'isis', 'ancient_mummy', 'skel_archer'],
     'perSecond': 2.8, 'maxAlive': 138},
    {'from': 210, 'to': 300,
     'pool': ['isis', 'ancient_mummy', 'mimic', 'mummy', 'matyr'],
     'perSecond': 3.6, 'maxAlive': 193},
    {'from': 300, 'to': 390,
     'pool': ['ancient_mummy', 'mimic', 'isis', 'skel_archer', 'mummy'],
     'perSecond': 4.6, 'maxAlive': 248},
    {'from': 390, 'to': 540,
     'pool': ['ancient_mummy', 'mimic', 'isis', 'mummy', 'zombie'],
     'perSecond': 5.6, 'maxAlive': 300},
]

# The minis of the stage are the two the official build names for it
# (`ghostring` and `deviling`), and the MVP is `osiris`, which the build
# also names.  The times are the tier-3 times of the official build
# (180 and 360 for the minis, 540 for the last boss of the stage, which
# is the length of the run).
BOSSES = [
    {'t': 180, 'id': 'ghostring'},
    {'t': 360, 'id': 'deviling'},
    {'t': 540, 'id': 'osiris'},
]

# The target health of each boss, before the 0.95 of the engine.
# `ghostring` and `deviling` are tier-1 and tier-2 monsters of the
# build (28e3 and 58500 health), far too soft for the last stage of the
# tier-3 line, so they are lifted to the tier-3 range (3e5 and 6e5, the
# range of the minis of `geffen` and `payon_cave`).  The MVP of the
# pyramid is the last boss of the tier-3 line, so it is tougher than the
# throne boss (`goblin_king_t`, 5e6).
BOSS_HP_TARGET = {
    'ghostring': 300000,
    'deviling': 600000,
    'osiris': 8000000,
}

# The difficulty of the stage: the tier-3 shape of the official build.
RAMP = {'hp': 0.104, 'damage': 0.3, 'gems': 0.25, 'full': 450,
        'early': {'hp': 0.24, 'until': 60}}
CLIMB = 2.059
HP_CLIMB = 2.091
MOB_HP = 0.791
MOB_ATK = 0.857
MOB_DMG = 0.75
# The mob curve of the tier-3 line, one step further on: `geffen` is
# 1.3, `goblin_camp` 1.3*1.15, `goblin_throne` 1.3*1.15*1.1 and the
# pyramid is the stage after the throne.
MOB_CURVE = {'like': 'payon_cave', 'mult': round(1.3 * 1.15 * 1.1 * 1.05, 9)}
MOB_CURVE_JS = '1.3*1.15*1.1*1.05'
GEM_EXP = 1
RUN_LENGTH = 540
JOB_CAP = 20
JOB_EXP = 3

# The catalog entry of the stage, as the official build holds it.  The
# build fills the catalog from the stage table (`sn`), so the monsters
# of the stage are the monsters of its waves, its minis are its bosses
# but the last, and its MVP is its last boss.
CATALOG = {
    'id': 'pyramid',
    'name': 'Pirámides de Morroc',
    'place': 'Desierto de Morroc',
    'levels': '41–50',
    'tier': 3,
    'gsMin': 1200,
}

# The Chinese names of the stage, the ones the rule file of this
# deployment already carries.
NAME_ZH = '夢羅克金字塔'
PLACE_ZH = '蘇克拉特沙漠'

# --- the monsters ----------------------------------------------------------

# The five monsters of the upstream partner build, scaled to the tier-3
# line of this build: the engine cancels their health and their damage
# out, but their level and their experience are what the character earns
# and what the jewels of the wave are built from.  Their sprites and
# sounds are in `client/assets/sprites/pyramid/` and
# `client/assets/sounds/pyramid/`, published through the overlay
# manifest `client/assets/manifest-philforge.json`.
#
# `matyr` keeps the shape of the upstream monster: the fast one, and the
# soft one.  `isis` is not undead, as upstream has it.
MONSTERS = [
    {'id': 'mummy', 'name': 'Mummy', 'level': 38, 'hp': 4600, 'speed': 55,
     'damage': 40, 'exp': 24, 'radius': 18, 'undead': True},
    {'id': 'ancient_mummy', 'name': 'Ancient Mummy', 'level': 40, 'hp': 5400,
     'speed': 90, 'damage': 46, 'exp': 28, 'radius': 18, 'undead': True},
    {'id': 'isis', 'name': 'Isis', 'level': 39, 'hp': 5000, 'speed': 82,
     'damage': 43, 'exp': 26, 'radius': 18},
    {'id': 'matyr', 'name': 'Matyr', 'level': 37, 'hp': 3800, 'speed': 118,
     'damage': 34, 'exp': 20, 'radius': 15},
    {'id': 'mimic', 'name': 'Mimic', 'level': 40, 'hp': 5200, 'speed': 110,
     'damage': 44, 'exp': 27, 'radius': 17},
]

# The race, the element and the size of the five monsters, the way the
# build holds them in its kind table (`jr`).  The build reads the table
# when it draws the tooltip of a monster and when it decides the
# multiplier of a hit (`wS`): the element of a monster decides what it
# is weak to and what it resists, and the holy skills hit an undead
# monster for 1.5x.
#
# The two mummies are of the undead line of the pyramid, so they are
# undead and are hit hard by the holy skills.  `isis` is not undead,
# as upstream has it: it is of the earth of the desert.  `matyr` is the
# dark fox, and `mimic` is the chest that pretends to be a monster.
KINDS = {
    'mummy': ('undead', 'undead', 'medium'),
    'ancient_mummy': ('undead', 'undead', 'medium'),
    'isis': ('brute', 'earth', 'medium'),
    'matyr': ('brute', 'shadow', 'small'),
    'mimic': ('brute', 'earth', 'medium'),
}

# --- the drops -------------------------------------------------------------

# The upstream partner build maps every monster of the stage onto the gear
# of the wave role it replaces, so that the stage keeps the reward of the
# waves it took their place from.  Cards are not aliased: a Mummy must
# never award an unrelated monster's card, and the build has no card for
# the five monsters of the stage, so they drop no card at all.  The
# bosses of the stage have their own cards in the build.
#
# `isis` is the snake woman of the stage and takes the role of
# `orc_skeleton`, which has no drops of its own in this build; it
# borrows the gear of the skeleton an orc skeleton is.
GEAR_SOURCES = {
    'mummy': 'zombie',
    'ancient_mummy': 'skel_soldier',
    'isis': 'skeleton',
    'matyr': 'baby_desert_wolf',
    'mimic': 'skel_archer',
}

# The gear of those sources, in the rule file of the build:
#   zombie            2212 head_mid (30), 2608 acc (30)
#   skel_soldier      1216 Stiletto (50), 1214 Dagger (12)
#   skel_archer       1708 bow (35), 2285 head_top (3)
#   baby_desert_wolf  2306 armor (80), 13011 dagger (5)
#   skeleton          1505 club (80), 2609 acc (30)
DROPS = {
    'mummy': [{'id': 2212, 'rate': 30}, {'id': 2608, 'rate': 30}],
    'ancient_mummy': [{'id': 1216, 'rate': 50}, {'id': 1214, 'rate': 12}],
    'isis': [{'id': 1505, 'rate': 80}, {'id': 2609, 'rate': 30}],
    'matyr': [{'id': 2306, 'rate': 80}, {'id': 13011, 'rate': 5}],
    'mimic': [{'id': 1708, 'rate': 35}, {'id': 2285, 'rate': 3}],
    # The MVP of the stage.  A tier-3 MVP drops one piece of gear (the
    # rule of the build: each boss drops at most one), and the pieces
    # are the ones of the tier-3 line: the head of `goblin_king`, the
    # sword of `goblin_king_t` and the rare staff of `kobold_leader`.
    'osiris': [{'id': 2235, 'rate': 6}, {'id': 1460, 'rate': 4},
               {'id': 1613, 'rate': 2}],
}


def boss_hp():
    """The boss health of the stage, the way the build writes it.

    The official build writes the target health of a boss divided by the
    0.95 of the difficulty (`bossHp:{kobold_leader:Math.round(185e4/.95)}`),
    so this returns the same numbers.
    """
    return {mid: round(value / .95) for mid, value in BOSS_HP_TARGET.items()}


def wave_pool():
    """Every monster of the stage, in the order the waves name them."""
    pool = []
    for wave in WAVES:
        for monster in wave['pool']:
            if monster not in pool:
                pool.append(monster)
    return pool


def stage():
    """The stage, as the rule file writes it."""
    return {
        'map': MAP,
        'bgm': BGM,
        'mood': MOOD,
        'start': list(START),
        'mvpAt': list(MVP_AT),
        'waves': [dict(wave) for wave in WAVES],
        'bosses': [dict(boss) for boss in BOSSES],
        'bossHp': boss_hp(),
        'ramp': dict(RAMP),
        'climb': CLIMB,
        'hpClimb': HP_CLIMB,
        'mobHp': MOB_HP,
        'mobAtk': MOB_ATK,
        'mobDmg': MOB_DMG,
        'mobCurve': dict(MOB_CURVE),
        'gemExp': GEM_EXP,
        'runLength': RUN_LENGTH,
        'jobCap': JOB_CAP,
        'jobExp': JOB_EXP,
    }


def catalog_entry():
    """The catalog entry of the stage, the way the build computes it.

    The build fills the catalog from the stage table (`sn`), so the
    monsters of the stage are the monsters of its waves, its minis are
    its bosses but the last, and its MVP is its last boss.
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


# --- the JavaScript of the build -------------------------------------------

def _js_number(value):
    """A number, the way the build writes them."""
    if isinstance(value, bool):
        raise TypeError('a boolean is not a number')
    if isinstance(value, int):
        return str(value)
    if float(value).is_integer():
        return str(int(value))
    text = repr(float(value))
    if text.startswith('0.'):
        return '.' + text[2:]
    if text.startswith('-0.'):
        return '-' + text[2:]
    return text


def _js(value):
    """A JavaScript literal, the way the build writes them."""
    if isinstance(value, bool):
        return '!0' if value else '!1'
    if isinstance(value, dict):
        return '{' + ','.join('%s:%s' % (key, _js(value[key])) for key in value) + '}'
    if isinstance(value, list):
        return '[' + ','.join(_js(item) for item in value) + ']'
    if isinstance(value, str):
        return '"%s"' % value
    if isinstance(value, (int, float)):
        return _js_number(value)
    raise TypeError('cannot write %r as a JavaScript literal' % (value,))


def js_stage():
    """The stage as an entry of the playable stage table of the build.

    The build writes the fields of a stage in the order of its own
    tables, and the numbers of the boss health as the arithmetic of the
    build (`Math.round(185e4/.95)`), so the numbers of the stage stay
    readable in the bundle.
    """
    waves = ','.join(
        '{from:%d,to:%d,pool:[%s],perSecond:%s,maxAlive:%d}' % (
            wave['from'], wave['to'],
            ','.join('"%s"' % monster for monster in wave['pool']),
            _js_number(wave['perSecond']), wave['maxAlive'])
        for wave in WAVES)
    bosses = ','.join('{t:%d,id:"%s"}' % (boss['t'], boss['id'])
                      for boss in BOSSES)
    boss_hp = ','.join(
        '%s:Math.round(%s/.95)' % (mid, _js_number(target))
        for mid, target in BOSS_HP_TARGET.items())
    return (
        'pyramid:{map:"%s",bgm:"%s",start:[%d,%d],mvpAt:[%d,%d],waves:[%s],'
        'runLength:%d,jobCap:%d,jobExp:%d,mood:"%s",bosses:[%s],'
        'ramp:{hp:%s,damage:%s,gems:%s,full:%d,early:{hp:%s,until:%d}},'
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
            MOB_CURVE_JS,
            boss_hp))


def js_monsters():
    """The monsters as the `Q()` calls of the build."""
    return ';'.join('Q(%s)' % _js(monster) for monster in MONSTERS)


def js_kinds():
    """The monsters as the entries of the kind table of the build.

    The build holds the race, the element and the size of a monster in
    its kind table (`jr`), which is what the tooltip of the monster and
    the multiplier of a hit against it are read from.
    """
    return ','.join(
        '%s:te("%s","%s","%s")' % (mid, kind[0], kind[1], kind[2])
        for mid, kind in KINDS.items())


def js_drops():
    """The drops as the entries of the drop table of the build."""
    return ','.join('%s:%s' % (mid, _js(DROPS[mid])) for mid in DROPS)


def js_map_name():
    """The name of the map, for the map name table of the build."""
    return 'pyramid:"%s"' % CATALOG['name']
