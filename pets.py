"""Server-side pet eggs and the authoritative pet collection.

The shipped client never drops a pet egg while the server owns the drops:
in `serverDrops` mode the client skips its own egg roll (the `l` flag in
`killEnemy` includes `this.serverDrops`), so the server has to decide the
eggs, grant them and keep the account's pets.

What the client bundle does define is the rule set, and this module
mirrors it exactly:

    client/build/main-B5fPZH1M.js, `killEnemy`:

        const l=this.isStory||r.length>0||this.serverDrops
              ||!!this.script.season||!!this.script.arena;
        const c=i*(this.coop&&!e.elite&&!e.def.boss
                   ?1/this.coop.partyScale().count:1);
        const h=$n[e.def.id];
        h&&!h.from&&!h.secret&&!l&&!this.noEgg.has(h.id)
          &&ge()<un(!!e.def.boss)*c
          &&(this.noEgg.add(h.id),this.dropPickup("egg",...,h.egg,Gn));

    * `$n` is `petDrops`: the monster id is the pet id, and the entry
      carries the egg id, the accessory id and the `from` (evolution) and
      `secret` flags.
    * `!h.from`   - an evolved pet never hatches from an egg.
    * `!h.secret` - a secret pet never drops.
    * `!l`        - nothing drops in a story, festival (season) or arena
                    stage.
    * `noEgg`     - seeded with the pets the account already owns, so an
                    owned pet never drops again, and it grows during the
                    run, so a pet drops at most once per run.
    * `un(boss)`  - 1% for a boss, 0.1% for a normal monster.
    * `c`         - the difficulty factor (`Dr(difficulty)`), divided by
                    the party scale for the normal monsters of a party.

The account's pets live in the document key `pets.v1`, the same key the
client reads through its local-storage bridge (`kX()` collects it and
`Ln()` parses it), so the server is the only writer and the client is a
mirror:

    pets.v1 = {"pets": {"poring": {"intimacy": 250, "at": 1700000000000}}}

An egg is never a gear item: it is not in the inventory, it is not a
card and it has no uid.  It is a permission to own a pet, and the pet
itself is what the account stores.
"""
import hashlib
import json
import math
import random

# The client's own constants (main-B5fPZH1M.js):
#   un(boss) -> 0.01 : 0.001      egg chance per kill
#   D5       -> 250              intimacy of a freshly hatched pet
#   fb       -> 1000             intimacy cap
#   O_       -> 5                seconds of play per intimacy point
#   vw       -> 910              intimacy needed to evolve
#   gb       -> 750              intimacy needed to buy the accessory
#   Si       -> 5                kills needed to evolve
#   Wn       -> 200              price of the pet accessory
EGG_CHANCE_NORMAL = 0.001
EGG_CHANCE_BOSS = 0.01
# The hardest difficulty the client can ask for.  `DT()` sums five
# normalised sliders and its total is capped by the client at this value.
MAX_MULT = 2.5
# The room the floating point rounding of that sum needs.  The sum of the
# five divisions is not exact in binary floating point, so the hardest
# difficulty reaches the server as 2.5000000000000004.  That is the limit
# the player chose and not a request for more.
MULT_EPSILON = 1e-9
# The number of decimals the difficulty sum is rounded to.  The client
# rounds its own sum to this many decimals before it sends it, so the
# server rounds it the same way and both sides read the same difficulty.
MULT_DIGITS = 8
HATCH_INTIMACY = 250
MAX_INTIMACY = 1000
INTIMACY_PER_SECOND = 5
EVOLVE_INTIMACY = 910


def round_mult(value):
    """The difficulty sum as the server reads it.

    The client rounds the sum of the five difficulty sliders before it
    sends it, so the server rounds it the same way.  Without the
    rounding the sum of the hardest difficulty is 2.5000000000000004,
    which is a hair above the limit, and a rule that multiplies by the
    difficulty then buys one step more than the player asked for.
    """
    return round(value, MULT_DIGITS)


def normalise_mult(value):
    """The difficulty multiplier of a run, or None when it is not one.

    The multiplier the client sends is the normalised difficulty sum, so
    it has to sit in [1, 2.5].  The bound leaves room for the rounding
    of that sum: a value that sits a hair above the limit is the limit
    the player chose, not a request for a bigger multiplier.
    """
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    if not math.isfinite(value):
        return None
    mult = round_mult(value)
    if mult < 1:
        return 1 if mult >= 1 - MULT_EPSILON else None
    if mult > MAX_MULT:
        return MAX_MULT if mult <= MAX_MULT + MULT_EPSILON else None
    return mult
ACCESSORY_INTIMACY = 750
ACCESSORY_PRICE = 200
EVOLVE_KILLS = 5

# The client rounds the run time before it reports it, so its own
# intimacy can sit a point above the server's.  A point of slack keeps
# the evolution button honest at the threshold.
INTIMACY_SLACK = 2

# The client's party scale (`x$` in the bundle): the number of players
# maps to the number of monsters that share the drops, so every member
# of a party gets the same total as a solo player.  The client reads
# `x$[Math.min(players(), x$.length-1)]` and the table is
#
#   x$ = [{count:1}, {count:1}, {count:2}, {count:2.75}]
#
# so a solo player reads the second entry (count 1), a duo the third
# (count 2) and a trio the last one (count 2.75).  A fourth player
# reads the last entry too.
#
#   players() -> 1 : count 1
#   players() -> 2 : count 2
#   players() -> 3 : count 2.75
#   players() -> 4 : count 2.75   (the table ends there)
PARTY_SCALE = (1.0, 2.0, 2.75, 2.75)


def party_scale(players):
    """The client's `partyScale().count` for a party of this size."""
    count = max(1, int(players or 1))
    return PARTY_SCALE[min(count, len(PARTY_SCALE)) - 1]


def read_pets(value):
    """Read the pets map out of a `pets.v1` document value."""
    if not isinstance(value, str):
        return {}
    try:
        parsed = json.loads(value)
    except ValueError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    pets = parsed.get('pets')
    return pets if isinstance(pets, dict) else {}


def write_pets(pets):
    """Serialise the pets map back into a `pets.v1` document value."""
    return json.dumps({'pets': pets or {}}, separators=(',', ':'), ensure_ascii=False)


def pet_by_egg(rules, egg):
    """The pet an egg hatches into, or None."""
    for pet, entry in (rules.get('petDrops') or {}).items():
        if entry.get('egg') == egg:
            return pet
    return None


def eligible_pet(rules, monster):
    """The pet a monster drops, if that monster may drop one at all.

    An evolved pet has a `from` (it is born by evolving the previous
    pet) and a secret pet never drops; the client checks both.
    """
    entry = (rules.get('petDrops') or {}).get(monster)
    if not entry or entry.get('from') or entry.get('secret'):
        return None
    return entry


def stage_drops_eggs(rules, stage):
    """Whether a stage drops anything at all.

    The client's `l` flag covers the story stages, the festival (season)
    and the arena: none of them drop gear, cards or eggs.
    """
    definition = (rules.get('stages') or {}).get(stage) or {}
    if definition.get('story') or definition.get('storyOnly'):
        return False
    if definition.get('season') or definition.get('arena'):
        return False
    return True


def difficulty_factor(request):
    """The client's `c`: the difficulty multiplier over the pace.

    The client sends `mult` (the normalised difficulty sum, `DT()`) and
    `speed` (the pace) with the run and computes `Dr(difficulty) =
    DT(difficulty) / pace`.

    `DT()` is the sum of five normalised sliders, so it never leaves the
    range [1, 2.5].  The range is clamped here as well: a client that
    asked for a bigger multiplier would buy itself a bigger egg chance.

    The bound has to leave room for the rounding of the sum.  The sum of
    the five divisions is not exact in binary floating point, so the
    hardest difficulty reaches the server as 2.5000000000000004.  A
    comparison without room for that error reads the value as out of
    range and quietly downgrades the run to the easiest difficulty, and
    the player gets the egg chance of a plain run instead of the one they
    chose.  The client now rounds the sum before it sends it, but an
    older client still does not, so the server accepts a value that sits
    a hair above the limit as the limit it means.
    """
    mult = normalise_mult(request.get('mult', 1))
    if mult is None:
        mult = 1
    pace = request.get('speed', 1)
    if pace not in (1, 2, 3):
        pace = 1
    return mult / pace


def egg_chance(monster, factor, scale=1):
    """The chance of one egg from one kill of this monster."""
    chance = EGG_CHANCE_BOSS if monster.get('boss') else EGG_CHANCE_NORMAL
    chance *= factor
    if scale > 1 and not monster.get('boss'):
        # In a party the normal monsters are shared: every player gets
        # the same total of eggs, so the per-player chance is divided.
        chance /= scale
    if chance > 0.999:
        chance = 0.999
    return chance


def roll(seed, monster, index=0, secret=''):
    """A reproducible random number for one kill of one monster.

    The client rolls its eggs with the plain `Math.random`, but the
    server has to be able to answer the same run twice with the same
    answer, so the roll is derived from the run instead: the seed is
    the run id and the index is the kill.

    The account's salt is mixed in, so the client cannot work out which
    runs will drop an egg before it plays them and pick the lucky ones:
    it would need the salt, which never leaves the server.
    """
    if seed is None:
        return random.random()
    digest = hashlib.sha256(f'{secret}|{seed}|{monster}|{index}'.encode()).digest()
    return int.from_bytes(digest[:8], 'big') / float(1 << 64)


def run_eggs(rules, stage, kills, owned, request, scale=1, seed=None, secret=''):
    """The eggs a finished run awards.

    `kills` is the reported kill count per monster, `owned` the pets the
    account already has.  A pet drops at most once per run and never
    drops again once the account owns it, exactly like the client's
    `noEgg` set.
    """
    if not stage_drops_eggs(rules, stage):
        return []
    factor = difficulty_factor(request or {})
    eggs = []
    # The pets the account owns are a set of names, the same shape as
    # the client's `noEgg`: a name that is already in it never drops.
    owned = set(owned or ())
    for monster, count in sorted((kills or {}).items()):
        if type(count) is not int or count <= 0:
            continue
        entry = eligible_pet(rules, monster)
        if entry is None:
            continue
        if monster in owned:
            continue
        definition = (rules.get('monsters') or {}).get(monster)
        if not definition:
            continue
        chance = egg_chance(definition, factor, scale)
        if chance <= 0:
            continue
        # The client rolls once per kill and stops at the first egg, so
        # the server rolls once per kill too: the same run always gives
        # the same answer, and a pet drops at most once.
        for index in range(1, count + 1):
            if roll(seed, monster, index, secret) < chance:
                owned.add(monster)
                eggs.append(entry['egg'])
                break
    return eggs


def grant_eggs(pets, rules, eggs, now_ms):
    """Hatch the eggs into pets.

    A pet the account already owns stays as it is: the egg only ever
    creates a pet that is missing.
    """
    granted = []
    for egg in eggs:
        pet = pet_by_egg(rules, egg)
        if pet is None or pet in pets:
            continue
        pets[pet] = {'intimacy': HATCH_INTIMACY, 'at': int(now_ms)}
        granted.append(egg)
    return granted


def grow_intimacy(pets, pet, seconds):
    """Raise the intimacy of the pet a character takes along.

    The client does this in `z_(pet, time, eggs)` when a run ends, so the
    server does it too and the client's copy stays a mirror.
    """
    if not pet or pet not in pets:
        return None
    record = pets.get(pet)
    if not isinstance(record, dict):
        return None
    gain = int(seconds) // INTIMACY_PER_SECOND
    if gain <= 0:
        return None
    record['intimacy'] = min(MAX_INTIMACY, int(record.get('intimacy') or 0) + gain)
    return pet


def evolution_allowed(rules, pets, pet, kills):
    """Whether the account may evolve into this pet.

    The client checks the same three things in `kw(pet, kills, pets)`:
    the pet evolves from another one, that parent is loyal enough and
    the monster was defeated often enough.

    The parent intimacy comes from the server's own collection and the
    kill counters from the server's own run reports, so an evolution
    cannot be forged with a doctored save.
    """
    entry = (rules.get('petDrops') or {}).get(pet)
    if not entry or not entry.get('from'):
        return False
    if pet in pets:
        return False
    parent = entry['from']
    record = pets.get(parent)
    if not isinstance(record, dict):
        return False
    if int(record.get('intimacy') or 0) + INTIMACY_SLACK < EVOLVE_INTIMACY:
        return False
    return int((kills or {}).get(pet) or 0) >= EVOLVE_KILLS


def merge_pets(rules, server_pets, client_pets, kills, wipe=False, now_ms=0):
    """The pet collection the server accepts from a client save.

    The server owns the collection.  A client may not invent a pet, may
    not forge an intimacy and may not buy an accessory without paying
    for it through the server.  The only change a client may propose is
    a legal evolution, which the server checks against its own intimacy
    and its own kill counters.

    The intimacy and the accessory of a pet the account already owns
    stay the server's: the client grows the intimacy locally when a run
    ends (`z_`) and the server grows it when it settles the same run,
    so the two agree to within a point, and the server's is the one that
    counts.  The accessory is the server's alone, because only the paid
    operation (`petAccessory`) can set it.

    A pet the client drops is not removed: the server keeps it, because
    the client's document is a mirror of the server's collection and a
    stale mirror must never cost the account a pet.

    Nothing here refuses a save.  A refused save would leave the client
    holding the forgery it tried to upload, and the client applies the
    pet bonuses from its own copy, so a refusal would hand the player
    the very pet it tried to forge.  The server ignores the proposal
    instead, and the corrected collection travels back with the save
    reply, which is what actually takes the forgery off the screen.
    """
    accepted = {}
    for pet, record in (server_pets or {}).items():
        if isinstance(record, dict):
            accepted[pet] = dict(record)
    if wipe:
        # The client drops its whole collection when it wipes the account
        # (`F_()` removes `pets.v1`), so the server does the same.
        return {}
    for pet, record in (client_pets or {}).items():
        if pet not in (rules.get('petDrops') or {}) or not isinstance(record, dict):
            # A pet the game does not even know: ignored.
            continue
        if pet in accepted:
            # The intimacy and the accessory are the server's: a claim
            # the server did not earn is ignored.
            continue
        if not evolution_allowed(rules, accepted, pet, kills):
            # The pet is not in the account and the server does not allow
            # it yet: the client invented it, so it never materialises.
            continue
        accepted[pet] = {'intimacy': HATCH_INTIMACY, 'at': int(now_ms)}
    return accepted
