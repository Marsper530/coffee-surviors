"""Pet egg contracts, against a disposable HTTP/PostgreSQL deployment only.

The rules come from the preserved client bundle
(client/build/main-B5fPZH1M.js):

  * the client never rolls an egg itself while the server owns the drops
    (the `l` flag in `killEnemy` includes `this.serverDrops`), so the
    server decides the eggs;
  * `un(boss)` is 1% for a boss and 0.1% for a normal monster, scaled by
    the difficulty factor (`Dr(difficulty)`) and, for the normal
    monsters of a party, divided by the party scale;
  * a pet the account already owns never drops again, and a pet drops at
    most once per run;
  * an evolved pet (`from`) and a secret pet never drop;
  * the story, festival (season) and arena stages never drop anything;
  * the eggs live in `pets.v1`, never in the inventory;
  * the client may not forge a pet, an intimacy or an accessory.

The egg roll belongs to the server: it is derived from the run and from a
salt only the server knows, so a client cannot work out which runs drop
an egg before it plays them.  The cases below are therefore honest
about that: they read the account's own salt out of the isolated
database, take the run id the server handed out and compute the exact
kill at which the server's roll succeeds.  A case that wants an egg
asks for exactly that many kills, so the drop is certain rather than
probable, and a case that wants no egg uses a stage that never drops
one.  Nothing is left to chance.

A forged pet is *ignored*, not refused: the client applies the pet
bonuses from its own copy, so a refused save would leave the forgery in
play.  The corrected collection travels back with the reply, and that is
what takes the forgery off the client's screen.

Every case runs on its own account, so no case inherits the pets of the
one before it.  The server also checks the run it settles: the reported
time has to fit in the time the run really took (`clock`) and the kills
have to fit in the reported time (`kills`), so the fixtures below keep
every run short and honest: a run of `n` kills is reported as the
seconds it really took, and the case waits for that time to pass.
"""
import json
import os
from pathlib import Path
import secrets
import sys
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

# The guard runs before the modules it protects are imported: it has to
# refuse the production deployment before anything else can fail, because
# a missing module would otherwise hide the refusal behind an
# ImportError.
def _load_guard(suite_file):
    import importlib.util
    import os
    here=os.path.dirname(os.path.abspath(suite_file))
    for candidate in (here,os.path.dirname(here),os.path.dirname(os.path.dirname(here))):
        path=os.path.join(candidate,'qa-guard.py')
        if os.path.isfile(path):
            spec=importlib.util.spec_from_file_location('qa_guard',path)
            module=importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    raise RuntimeError(
        "qa-guard.py is not next to this suite.  A suite has to be run from "
        "the repository's scripts/ directory (or from a container that has "
        "it in scripts/), not copied somewhere else.")
_guard=_load_guard(__file__)

# The root is found by looking for the repository the suite belongs to,
# not by counting the levels above this file: a suite that was copied
# somewhere else would otherwise read the wrong directory.
ROOT = Path(_guard.find_root(__file__))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts'))

# The guard runs before the rules are read and before the modules are
# imported: a missing file or a missing module would otherwise hide the
# refusal of the production deployment behind an error of its own.
_guard.require_isolated_env()

# This suite runs against the deployment it is started in, so it takes
# no argument.  An argument would be read by `unittest` as the name of
# a test to run, which hides the mistake behind a run of a single
# failing test.  The guard refuses it instead.
_guard.base_url(__file__, accepts_base=False)

# The address of the server inside the container.
BASE = os.environ.get('COFFEE_UI_URL', 'http://127.0.0.1:8786').rstrip('/') + '/api/'

RULES = json.loads((ROOT / 'client/rules.json').read_text('utf8'))

import pets as pets_mod
import qa_register

EGG = {pet: entry['egg'] for pet, entry in RULES['petDrops'].items()}

# The hardest difficulty the client can ask for: the normalised
# difficulty sum (`DT()`) never leaves [1, 2.5], and 2.5 is the top of
# that range, so the egg chance is the biggest one a client can buy.
MAX_MULT = 2.5


def stage_monsters(stage):
    """Every monster the stage can spawn: its waves and its bosses."""
    definition = RULES['stages'][stage]
    pool = {m for wave in definition.get('waves', []) for m in wave.get('pool', [])}
    pool |= {boss['id'] for boss in definition.get('bosses', [])}
    return pool


def droppable(stage):
    """The monsters of this stage whose egg may drop at all."""
    return [monster for monster in sorted(stage_monsters(stage))
            if pets_mod.eligible_pet(RULES, monster) is not None]



_SERVER=[None]


def _server():
    """The server module, imported when it is first needed.

    It pulls in aiohttp, which the host does not have, so a module
    level import would fail there -- and the failure would hide the
    refusal of the production deployment behind a missing module.
    """
    if _SERVER[0] is None:
        from standalone import connect
        _SERVER[0]=connect
    return _SERVER[0]

class PetCase(unittest.TestCase):
    # The number of cases of this suite, used to plan the wait for the rate limit.
    cases=15
    """One account per case: nothing is shared between the cases."""

    @classmethod
    def setUpClass(cls):
        # Every case registers an account and logs it in again, and the
        # server allows 24 of those a minute from one address.  The
        # suite therefore has to wait for the window to move, and it
        # says so up front instead of the reader wondering why the run
        # takes a minute.
        wait=qa_register.plan(cls.cases*2)
        if wait:print(f'  this suite needs {cls.cases*2} registrations and logins, so it waits about {wait} seconds for the rate limit',flush=True)

    def setUp(self):
        assert os.environ.get('COFFEE_ISOLATED_TEST') == '1'
        self.base = BASE
        doc = {
            'characters.v1': json.dumps([dict(
                id='petqa-' + secrets.token_hex(4), name='Pet QA', job='swordsman',
                slot=0, level=1, exp=0, jobLevel=50, jobExp=0, talents={}, equipped={},
                look=dict(gender='m', hair=0, hairColor=0, cloth=0))]),
            'account.v1': json.dumps(dict(inventory=[], cards={}, kafra=1000,
                                                materials={}, unlocks=[])),
        }
        self.doc = doc
        self.cid = json.loads(doc['characters.v1'])[0]['id']
        self.name = 'petqa' + secrets.token_hex(4)
        self.password = 'petqa-' + secrets.token_hex(6)
        status, account = self.register()
        assert status == 200, account
        self.token = account['token']

    def register(self):
        """Register the account of this case.

        The server limits the registrations of one address to 24 a
        minute, and a whole suite registers one account per case, so a
        suite that runs twice in a row has to wait for the window to
        pass instead of failing.
        """
        body = dict(name=self.name, password=self.password, doc=self.doc)
        status, account = qa_register.register(self.call, body)
        return status, account

    def call(self, action, body=None, token=None, method=None):
        headers = {'Content-Type': 'application/json'}
        if token:
            headers['x-session'] = token
        req = Request(self.base + action,
                      data=None if body is None else json.dumps(body).encode(),
                      headers=headers, method=method)
        try:
            with urlopen(req, timeout=30) as r:
                return r.status, json.load(r)
        except HTTPError as e:
            with e:
                return e.code, json.load(e)

    # -- the isolated database ----------------------------------------

    def salt(self):
        """The account's own salt: the seed of its egg rolls."""
        with _server()() as con:
            row = con.execute('SELECT password_hash FROM localro.accounts WHERE name=%s',
                              (self.name,)).fetchone()
        return row['password_hash'].split(':')[0]

    def seed_pets(self, pets):
        """Put a collection into the server's own account row.

        The intimacy of a pet is grown by the runs the server settles,
        one point every five seconds, so a case that needs a Loyal
        parent cannot wait for it.  The server's own collection is
        seeded with the state those runs would have left behind, which
        is the state the client mirrors.
        """
        with _server()() as con:
            con.execute('UPDATE localro.accounts SET doc=jsonb_set(doc,%s,%s) WHERE name=%s',
                        ('{pets.v1}', json.dumps(json.dumps({'pets': pets}, separators=(',', ':'))),
                         self.name))
            con.execute('UPDATE localro.accounts SET rev=rev+1 WHERE name=%s', (self.name,))

    # -- helpers ------------------------------------------------------

    def snapshot(self):
        status, value = self.call('save', token=self.token)
        self.assertEqual(status, 200, value)
        return value

    def pets(self, doc):
        return json.loads(doc.get('pets.v1') or '{"pets":{}}').get('pets') or {}

    def start(self, stage='prontera', **extra):
        """Open a run and take the run id the server hands out."""
        key = 'pet-' + secrets.token_hex(12)
        # The Ms008 challenge has a ceiling of one of its own: the client
        # plays the arena at the plain difficulty ("sin dificultad"), so
        # a run of the arena is opened at the plain difficulty too.
        mult = 1 if RULES['stages'][stage].get('arena') else MAX_MULT
        body = dict(stage=stage, char=self.cid, key=key, mult=mult)
        body.update(extra)
        status, value = self.call('run', body, self.token)
        self.assertEqual(status, 200, value)
        self.run_id = value['run']
        self.started = time.time()
        return key

    def loot(self, key, kills, secs=None, **extra):
        """Settle a run.

        The server checks the report against the run: the reported time
        has to fit in the time the run really took, and the kills have
        to fit in the reported time.  The case therefore waits for the
        time the run really needs before it reports it.
        """
        total = sum(kills.values())
        if secs is None:
            secs = max(10, -(-total // 100))
        waited = secs - 10 - (time.time() - self.started)
        if waited > 0:
            time.sleep(waited + 0.2)
        body = dict(op='loot', key=key, secs=secs, kills=kills, disc=0)
        body.update(extra)
        return self.call('op', body, self.token)

    def save_doc(self, doc, **extra):
        """Save a document and return the reply.

        The reply carries the server's own document when the server had
        to correct the client's one: that is how a forged pet leaves the
        client's screen.
        """
        current = self.snapshot()
        body = dict(doc=doc, rev=current['rev'], wid='pet-save-' + secrets.token_hex(8))
        body.update(extra)
        return self.call('save', body, self.token, 'PUT')

    def put_pets(self, pets):
        """Write a pet collection straight into the account document."""
        doc = dict(self.snapshot()['doc'])
        doc['pets.v1'] = json.dumps({'pets': pets}, separators=(',', ':'))
        return self.save_doc(doc)

    def equip(self, pet):
        """Make a character carry a pet."""
        doc = dict(self.snapshot()['doc'])
        characters = json.loads(doc['characters.v1'])
        characters[0]['pet'] = pet
        doc['characters.v1'] = json.dumps(characters)
        return self.save_doc(doc)

    def first_drop(self, monster, stage='prontera'):
        """The kill at which the server's roll drops this monster's egg.

        The server rolls once per kill and stops at the first egg, so the
        exact kill is known: the case plays exactly that many kills and
        the drop is certain, not probable.
        """
        self.assertIn(monster, stage_monsters(stage),
                      f'{monster} does not spawn in {stage}')
        definition = RULES['monsters'][monster]
        chance = pets_mod.egg_chance(definition,
                                     pets_mod.difficulty_factor({'mult': MAX_MULT}), 1)
        if chance <= 0:
            return None
        salt = self.salt()
        for index in range(1, 4001):
            if pets_mod.roll(self.run_id, monster, index, salt) < chance:
                return index
        self.fail(f'no roll drops {monster} within 4000 kills')

    def best_monster(self, stage='prontera', exclude=()):
        """The monster of this stage whose egg drops the soonest.

        Every candidate is a legal monster of the stage, so the run the
        case plays is legal too.
        """
        candidates = [m for m in droppable(stage) if m not in exclude]
        self.assertTrue(candidates, f'no droppable monster in {stage}')
        best = None
        for monster in candidates:
            index = self.first_drop(monster, stage)
            if index is not None and (best is None or index < best[1]):
                best = (monster, index)
        self.assertIsNotNone(best, f'no monster of {stage} drops an egg')
        return best

    def drop_egg(self, monster=None, stage='prontera'):
        """Play a run that drops exactly one egg of the given monster."""
        key = self.start(stage)
        if monster is None:
            monster, index = self.best_monster(stage)
        else:
            index = self.first_drop(monster, stage)
        self.assertIsNotNone(index, f'{monster} cannot drop an egg')
        status, value = self.loot(key, {monster: index})
        self.assertEqual(status, 200, value)
        return value

    # -- the cases ----------------------------------------------------

    def test_01_egg_drops_into_the_collection_not_the_inventory(self):
        before = self.snapshot()
        key = self.start()
        monster, index = self.best_monster()
        status, value = self.loot(key, {monster: index})
        self.assertEqual(status, 200, value)
        self.assertEqual(value['granted']['eggs'], [EGG[monster]], value['granted'])
        pets = self.pets(value['doc'])
        self.assertIn(monster, pets)
        self.assertEqual(pets[monster]['intimacy'], 250)
        account = json.loads(value['doc']['account.v1'])
        # The egg is not gear: it is not in the inventory and it is not a card.
        for item in account['inventory']:
            self.assertNotEqual(item.get('itemId'), EGG[monster])
        self.assertNotIn(str(EGG[monster]), account.get('cards', {}))
        self.assertEqual(value['rev'], before['rev'] + 1)

    def test_02_the_egg_survives_a_reload(self):
        value = self.drop_egg()
        self.assertEqual(len(value['granted']['eggs']), 1)
        monster = pets_mod.pet_by_egg(RULES, value['granted']['eggs'][0])
        self.assertEqual(self.call('logout', {}, self.token)[0], 200)
        self.assertEqual(self.call('save', token=self.token)[0], 401)
        status, login = qa_register.login(self.call, dict(name=self.name, password=self.password))
        self.assertEqual(status, 200, login)
        self.token = login['token']
        self.assertIn(monster, self.pets(login['doc']))

    def test_03_a_pet_the_account_owns_never_drops_again(self):
        value = self.drop_egg('lunatic')
        self.assertEqual(value['granted']['eggs'], [EGG['lunatic']])
        # The account owns the lunatic now: it never drops again, while
        # the other pet of the stage still does.
        key = self.start()
        lunatic = self.first_drop('lunatic')
        other, index = self.best_monster(exclude=('lunatic',))
        status, value = self.loot(key, {'lunatic': lunatic, other: index})
        self.assertEqual(status, 200, value)
        self.assertNotIn(EGG['lunatic'], value['granted']['eggs'])
        self.assertEqual(value['granted']['eggs'], [EGG[other]], value['granted'])

    def test_04_a_pet_drops_at_most_once_per_run(self):
        # A run that keeps killing the same monster long after its first
        # egg still grants exactly one egg.
        key = self.start()
        monster, index = self.best_monster()
        status, value = self.loot(key, {monster: index + 20})
        self.assertEqual(status, 200, value)
        self.assertEqual(value['granted']['eggs'], [EGG[monster]], value['granted'])
        # The same run answered again with the very same body replays
        # the settlement: the run is settled once.
        status, value = self.loot(key, {monster: index + 20})
        self.assertEqual(status, 200, value)
        self.assertEqual(value.get('again'), True, value)
        self.assertEqual(value['granted']['eggs'], [EGG[monster]], value['granted'])

    def test_05_an_evolved_pet_and_a_secret_pet_never_drop(self):
        # `mastering` evolves from `poring` and `dark_snake_lord` is
        # secret: neither of them ever hatches from an egg.
        for stage, monster in (('prontera', 'mastering'),
                               ('mvp_arena', 'dark_snake_lord')):
            with self.subTest(monster=monster):
                key = self.start(stage)
                status, value = self.loot(key, {monster: 5})
                self.assertEqual(status, 200, value)
                self.assertEqual(value['granted']['eggs'], [], value['granted'])

    def test_06_a_story_or_arena_or_festival_stage_never_drops(self):
        # The story stages need the story protocol; the arena and the
        # festival are ordinary stages.  Every case kills a monster the
        # stage really spawns, so the run itself is legal.
        cases = (('sunken_story', 'whisper', dict(storyProtocol=1)),
                 ('prt_castle', 'orc_warrior', dict(storyProtocol=1)),
                 ('mvp_arena', 'poring', {}),
                 ('louyang', 'kapha', {}))
        for stage, monster, extra in cases:
            with self.subTest(stage=stage):
                key = self.start(stage, **extra)
                status, value = self.loot(key, {monster: 20})
                self.assertEqual(status, 200, value)
                self.assertEqual(value['granted']['eggs'], [], value['granted'])

    def test_07_the_intimacy_grows_with_the_run(self):
        # The pet the character carries along grows one point every five
        # seconds of play.
        value = self.drop_egg('poring')
        self.assertEqual(value['granted']['eggs'], [EGG['poring']])
        status, value = self.equip('poring')
        self.assertEqual(status, 200, value)
        carried = json.loads(self.snapshot()['doc']['characters.v1'])[0]
        self.assertEqual(carried.get('pet'), 'poring')
        before = self.pets(self.snapshot()['doc'])['poring']['intimacy']
        key = self.start()
        status, value = self.loot(key, {'poring': 1})
        self.assertEqual(status, 200, value)
        after = self.pets(value['doc'])['poring']['intimacy']
        self.assertEqual(after, before + 2)

    def test_08_a_client_cannot_forge_a_pet(self):
        before = self.pets(self.snapshot()['doc'])
        for pets in ({'lunatic': {'intimacy': 1000, 'at': 1}},
                     {'not_a_pet': {'intimacy': 1000, 'at': 1}}):
            with self.subTest(pets=pets):
                status, value = self.put_pets(pets)
                self.assertEqual(status, 200, value)
                # The forgery is ignored and the server's own collection
                # comes back, so the pet never exists.
                self.assertEqual(self.pets(value['doc']), before)
                self.assertNotIn('lunatic', self.pets(value['doc']))
                self.assertNotIn('not_a_pet', self.pets(value['doc']))

    def test_09_a_client_cannot_forge_an_intimacy_or_an_accessory(self):
        self.drop_egg('poring')
        before = self.pets(self.snapshot()['doc'])
        for pets in ({'poring': {'intimacy': 1000, 'at': 1}},
                     {'poring': {'intimacy': 250, 'at': 1, 'acc': True}}):
            with self.subTest(pets=pets):
                status, value = self.put_pets(pets)
                self.assertEqual(status, 200, value)
                self.assertEqual(self.pets(value['doc']), before)

    def test_10_an_illegal_evolution_is_ignored(self):
        # `mastering` evolves from `poring`: the parent must be Loyal
        # (910) and the monster must have been defeated five times.
        self.drop_egg('poring')
        before = self.pets(self.snapshot()['doc'])
        self.assertIn('poring', before)
        status, value = self.put_pets({'mastering': {'intimacy': 250, 'at': 1}})
        self.assertEqual(status, 200, value)
        self.assertNotIn('mastering', self.pets(value['doc']))
        # The parent survives the rejected proposal.
        self.assertIn('poring', self.pets(value['doc']))

    def test_11_a_legal_evolution_is_accepted(self):
        # `mastering` evolves from `poring`: the parent must be Loyal
        # (910) and the monster must have been defeated five times.  The
        # server counts the kills of the runs it settles, so the account
        # defeats `mastering` five times first, and the parent's intimacy
        # is the state those runs would have left behind.
        self.drop_egg('poring')
        self.seed_pets({'poring': {'intimacy': 910, 'at': 1}})
        key = self.start('prontera')
        status, value = self.loot(key, {'mastering': 5})
        self.assertEqual(status, 200, value)
        # The evolution is legal now.
        status, value = self.put_pets({'mastering': {'intimacy': 250, 'at': 1}})
        self.assertEqual(status, 200, value)
        self.assertIn('mastering', self.pets(value['doc']))
        # The parent stays: the client keeps it ("El de antes se queda").
        self.assertIn('poring', self.pets(value['doc']))

    def test_12_the_egg_is_never_a_gear_item(self):
        value = self.drop_egg('poring')
        account = json.loads(value['doc']['account.v1'])
        for item in account['inventory']:
            self.assertNotEqual(item.get('itemId'), EGG['poring'])
        self.assertNotIn(str(EGG['poring']), account.get('cards', {}))

    def test_13_a_character_cannot_carry_a_pet_it_does_not_own(self):
        # The client applies the pet bonuses from its own copy, so a
        # character that carries a pet the account does not own is
        # corrected rather than refused.
        status, value = self.equip('mastering')
        self.assertEqual(status, 200, value)
        characters = json.loads(value['doc']['characters.v1'])
        self.assertNotIn('pet', characters[0])

    def test_14_the_egg_drops_from_a_boss_too(self):
        # A boss has a ten times bigger chance: `moonlight` is a boss of
        # `payon_cave`.
        value = self.drop_egg('moonlight', stage='payon_cave')
        self.assertEqual(value['granted']['eggs'], [EGG['moonlight']], value['granted'])
        self.assertIn('moonlight', self.pets(value['doc']))

    def test_15_the_egg_drops_from_a_stage_that_is_not_the_first_one(self):
        # The rule is the rule everywhere: `poporing` drops in `payon`.
        value = self.drop_egg('poporing', stage='payon')
        self.assertEqual(value['granted']['eggs'], [EGG['poporing']], value['granted'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
