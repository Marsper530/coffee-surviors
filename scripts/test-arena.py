"""The Ms008 arena (stage `mvp_arena`) against a disposable HTTP/PostgreSQL stack.

The official 12-01 client finishes the challenge in five steps that the
local backend did not have at all, so the arena could not be completed:

    POST api/arena-prize {key, kills}  -> {got: 1|0}
    GET  api/mail                       -> {mail:[...], unread, pending}
    POST api/mail/read                  -> the same list
    POST api/mail/delete {id}           -> the same list
    POST api/op {op:"mail", id}         -> the claim, which grants the card

The rules the client states out loud (its own dialog: "Sin botín ni EXP
de personaje", and the 0.9.0 notes: "The Challenge gives no loot and no
character EXP") are the rules this suite pins down:

  * an arena run hands out no gear, no cards and no pet eggs;
  * an arena run is not a growth proof, so it cannot move a second job
    forward, while a run of a normal stage can;
  * the prize is one Baphomet Card [Prize] per account, delivered as a
    letter that the account claims exactly once;
  * the server decides whether the arena was won: the arena's own boss
    list, the kills the client reports and the time the run really took.

Usage:
    COFFEE_ISOLATED_TEST=1 COFFEE_API_BASE=http://127.0.0.1:8786/api/ \
        python3 scripts/test-arena.py
"""
import copy
import json
import os
from pathlib import Path
import secrets
import sys
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

# The guard runs before the modules it protects are imported: it has to
# refuse the production deployment before anything else can fail, because
# a missing module would otherwise hide the refusal behind an
# ImportError.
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

BASE = os.environ.get('COFFEE_API_BASE', 'http://127.0.0.1:8786/api/')

# The suite registers accounts and writes into the database it runs
# against, so it must not be aimed at the production deployment.  The
# check is by port, so 'localhost:8787' is refused as well.
#
# The check comes before the rules are read and before the modules are
# imported: a missing file or a missing module would otherwise hide the
# refusal behind an error of its own.
_guard.require_isolated_http(BASE)

import qa_register

RULES = json.loads((ROOT / 'client/rules.json').read_text('utf8'))
ARENA = RULES['stages']['mvp_arena']
BOSSES = [b['id'] for b in ARENA['bosses']]
PRIZE_CARD = 94147


def call(action, body=None, token=None, method=None):
    headers = {'Content-Type': 'application/json'}
    if token:
        headers['x-session'] = token
    request = Request(BASE + action,
                      data=None if body is None else json.dumps(body).encode(),
                      headers=headers,
                      method=method or ('POST' if body is not None else 'GET'))
    try:
        with urlopen(request, timeout=30) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        return error.code, json.load(error)


def character():
    """A minimal character the server accepts."""
    return {'id': 'arena-qa-' + secrets.token_hex(4), 'name': 'QA Arena',
            'job': 'swordsman', 'slot': 0, 'level': 1, 'exp': 0,
            'jobLevel': 1, 'jobExp': 0, 'talents': {}, 'equipped': {},
            'look': {'gender': 'm', 'hair': 0, 'hairColor': 0, 'cloth': 0}}


class Arena(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assert os.environ.get('COFFEE_ISOLATED_TEST') == '1', \
            'Requires a disposable QA database'
        cls.password = secrets.token_hex(16)

    # -- helpers ---------------------------------------------------------
    def connect(self):
        """A direct connection to the disposable database.

        Inside the container the server's own connection is used, so the
        test cannot drift onto another database than the one it talks to
        over HTTP.  Outside it, the QA DSN of the stack is used.
        """
        if os.environ.get('DATABASE_URL'):
            from standalone import connect as server_connect
            return server_connect()
        import psycopg
        import psycopg.rows
        dsn = os.environ.get('COFFEE_QA_DSN',
                              'postgresql://coffee:qaLocalPass@127.0.0.1:15432/coffee')
        return psycopg.connect(dsn, row_factory=psycopg.rows.dict_row)

    def account(self, doc=None):
        """A fresh account with one character."""
        if doc is None:
            doc = {'characters.v1': json.dumps([character()]),
                   'account.v1': json.dumps({'inventory': [], 'cards': {}, 'kafra': 0,
                                             'materials': {}, 'unlocks': []})}
        login = {'name': 'ar' + secrets.token_hex(6), 'password': self.password}
        status, account = qa_register.register(call, login | {'doc': doc})
        self.assertEqual(status, 200, account)
        return account, login

    def snapshot(self, token):
        status, state = call('save', token=token)
        self.assertEqual(status, 200, state)
        return state

    def start(self, account, stage='mvp_arena', **extra):
        """Start a run the way the official client does."""
        body = {'stage': stage,
                'char': json.loads(account['doc']['characters.v1'])[0]['id'],
                'key': 'arena-' + secrets.token_hex(8), 'mult': 1, 'speed': 1}
        body.update(extra)
        status, run = call('run', body, account['token'])
        self.assertEqual(status, 200, run)
        return body['key'], run['run'], run

    def boss_kills(self):
        return {boss: 1 for boss in BOSSES}

    def age(self, account_id, key, minutes=2):
        """Make the run look like it really lasted."""
        with self.connect() as con:
            con.execute("UPDATE localro.runs SET started=now()-interval '%s minutes' "
                        "WHERE account=%s AND key=%s", (minutes, account_id, key))

    def second_job_account(self):
        """An account whose character is a real second job.

        A new account may not bring a promoted character, so the
        promotion is written into the document and the server's own
        migration turns it into a second job on the next login.
        """
        account, login = self.account()
        with self.connect() as con:
            from psycopg.types.json import Jsonb
            doc = con.execute('SELECT doc FROM localro.accounts WHERE id=%s',
                              (account['id'],)).fetchone()['doc']
            characters = json.loads(doc['characters.v1'])
            characters[0]['promotion'] = 'knight'
            characters[0]['jobLevel'] = 50
            doc['characters.v1'] = json.dumps(characters)
            con.execute('UPDATE localro.accounts SET doc=%s WHERE id=%s',
                        (Jsonb(doc), account['id']))
        status, state = call('login', login)
        self.assertEqual(status, 200, state)
        promoted = json.loads(state['doc']['characters.v1'])[0]
        self.assertEqual(promoted['job'], 'knight')
        self.assertEqual(promoted['jobLevel'], 1)
        return state, login

    # -- the cap of an arena run ----------------------------------------
    def test_01_arena_run_has_an_empty_cap(self):
        account, _ = self.account()
        key, run_id, _ = self.start(account)
        status, run = call('run', {'stage': 'mvp_arena',
                                   'char': json.loads(account['doc']['characters.v1'])[0]['id'],
                                   'key': key, 'mult': 1, 'speed': 1}, account['token'])
        self.assertEqual(status, 200, run)
        self.assertEqual(run['cap'], {'mob': 0, 'card': 0, 'boss': {}})

    def test_02_arena_refuses_a_difficulty_or_a_party_slate(self):
        account, _ = self.account()
        for extra in ({'mult': 2}, {'speed': 2}, {'easy': True}, {'t3': 1}, {'sl': True}):
            with self.subTest(extra=extra):
                body = {'stage': 'mvp_arena',
                        'char': json.loads(account['doc']['characters.v1'])[0]['id'],
                        'key': 'arena-' + secrets.token_hex(8)}
                body.update(extra)
                status, reply = call('run', body, account['token'])
                self.assertNotEqual(status, 200, (extra, reply))

    # -- the settlement of an arena run --------------------------------
    def test_03_arena_settlement_grants_nothing(self):
        account, _ = self.account()
        before = json.loads(self.snapshot(account['token'])['doc']['account.v1'])
        key, _, _ = self.start(account)
        body = {'op': 'loot', 'key': key, 'secs': 5,
                'kills': {'poring': 3}, 'dr': {}}
        status, reply = call('op', body, account['token'])
        self.assertEqual(status, 200, reply)
        self.assertEqual(reply['granted'], {'gear': [], 'cards': [], 'eggs': []})
        album = json.loads(reply['doc']['account.v1'])
        # The account keeps what it had: the starter gear of the new
        # character and nothing else.  The arena adds no gear, no card
        # and no pet egg.
        self.assertEqual(album.get('cards'), {})
        self.assertEqual(album.get('inventory'), before.get('inventory'))

    def test_04_arena_settlement_with_drops_is_refused(self):
        account, _ = self.account()
        key, _, _ = self.start(account)
        for drops in ({'poring': [1, 0]}, {'poring': [0, 1]}):
            with self.subTest(drops=drops):
                body = {'op': 'loot', 'key': key, 'secs': 5,
                        'kills': {'poring': 3}, 'dr': drops}
                status, reply = call('op', body, account['token'])
                self.assertEqual(status, 400, reply)
                self.assertEqual(reply.get('error'), 'bad')

    def test_05_arena_settlement_refuses_a_monster_the_stage_cannot_produce(self):
        account, _ = self.account()
        key, _, _ = self.start(account)
        # `picky` is not one of the arena's monsters: the arena waves are
        # porings and its bosses are the forty MVPs and bosses.
        body = {'op': 'loot', 'key': key, 'secs': 5,
                'kills': {'picky': 1}, 'dr': {}}
        status, reply = call('op', body, account['token'])
        self.assertEqual(status, 400, reply)

    # -- the prize ------------------------------------------------------
    def test_06_the_prize_needs_every_boss_and_a_real_elapsed_time(self):
        account, _ = self.account()
        key, _, _ = self.start(account)
        # The boss wave starts a minute into the run, so a run that just
        # started cannot have defeated the bosses.
        status, reply = call('arena-prize', {'key': key, 'kills': self.boss_kills()},
                             account['token'])
        self.assertEqual(status, 400, reply)
        # A run that really lasted long enough, but that did not defeat
        # every boss, is refused as well.
        self.age(account['id'], key)
        kills = self.boss_kills()
        kills.pop(BOSSES[0])
        status, reply = call('arena-prize', {'key': key, 'kills': kills}, account['token'])
        self.assertEqual(status, 400, reply)

    def test_07_the_prize_is_one_letter_per_account_and_is_claimed_once(self):
        account, _ = self.account()
        key, _, _ = self.start(account)
        self.age(account['id'], key)
        status, reply = call('arena-prize', {'key': key, 'kills': self.boss_kills()},
                             account['token'])
        self.assertEqual(status, 200, reply)
        self.assertEqual(reply, {'got': 1})
        # A second win grants nothing: the prize is one per account.
        key2, _, _ = self.start(account)
        self.age(account['id'], key2)
        status, reply = call('arena-prize', {'key': key2, 'kills': self.boss_kills()},
                             account['token'])
        self.assertEqual(status, 200, reply)
        self.assertEqual(reply, {'got': 0})

        # The letter waits in the mail carrier.
        status, mailbox = call('mail', token=account['token'])
        self.assertEqual(status, 200, mailbox)
        self.assertEqual(len(mailbox['mail']), 1)
        letter = mailbox['mail'][0]
        self.assertEqual(mailbox['unread'], 1)
        self.assertEqual(mailbox['pending'], 1)
        self.assertEqual(letter['attach']['cards'], {str(PRIZE_CARD): 1})
        self.assertFalse(letter['claimed'])

        # Reading it does not take it.
        status, mailbox = call('mail/read', {}, account['token'])
        self.assertEqual(status, 200, mailbox)
        self.assertTrue(mailbox['mail'][0]['read'])
        self.assertFalse(mailbox['mail'][0]['claimed'])

        # It cannot be thrown away before it is collected.
        status, reply = call('mail/delete', {'id': letter['id']}, account['token'])
        self.assertEqual(status, 409, reply)

        # The claim puts the card into the album of the account.
        status, reply = call('op', {'op': 'mail', 'id': letter['id']}, account['token'])
        self.assertEqual(status, 200, reply)
        self.assertEqual(reply['granted']['cards'], [PRIZE_CARD])
        album = json.loads(reply['doc']['account.v1'])
        self.assertEqual(album['cards'][str(PRIZE_CARD)], 1)
        # The card survives a reconnect.
        status, state = call('save', token=account['token'])
        self.assertEqual(status, 200, state)
        self.assertEqual(json.loads(state['doc']['account.v1'])['cards'][str(PRIZE_CARD)], 1)

        # A second claim grants nothing and hands out no second card.
        status, reply = call('op', {'op': 'mail', 'id': letter['id']}, account['token'])
        self.assertEqual(status, 200, reply)
        self.assertEqual(reply['granted']['cards'], [])
        self.assertEqual(json.loads(reply['doc']['account.v1'])['cards'][str(PRIZE_CARD)], 1)

        # Now it can be thrown away, and the mail carrier is empty again.
        status, mailbox = call('mail/delete', {'id': letter['id']}, account['token'])
        self.assertEqual(status, 200, mailbox)
        self.assertEqual(mailbox['mail'], [])

    def test_08_the_prize_needs_an_arena_run(self):
        account, _ = self.account()
        key, _, _ = self.start(account, stage='prontera')
        status, reply = call('arena-prize', {'key': key, 'kills': self.boss_kills()},
                             account['token'])
        self.assertEqual(status, 403, reply)

    def test_09_a_forged_clock_is_refused(self):
        account, _ = self.account()
        key, _, _ = self.start(account)
        self.age(account['id'], key)
        # More kills than the elapsed time could carry.
        kills = self.boss_kills()
        kills['poring'] = 10 ** 6
        status, reply = call('arena-prize', {'key': key, 'kills': kills}, account['token'])
        self.assertEqual(status, 400, reply)

    # -- the growth proof ------------------------------------------------
    def test_10_an_arena_run_is_not_a_growth_proof(self):
        state, login = self.second_job_account()
        token = state['token']
        character_id = json.loads(state['doc']['characters.v1'])[0]['id']

        # A run of a normal stage proves that the character grew, so the
        # second job may move forward.
        key, run_id, _ = self.start(state, stage='prontera')
        doc = copy.deepcopy(state['doc'])
        characters = json.loads(doc['characters.v1'])
        characters[0]['jobExp'] = 25
        doc['characters.v1'] = json.dumps(characters)
        body = {'rev': state['rev'], 'doc': doc, 'run': run_id,
                'wid': 'arena-' + secrets.token_hex(12)}
        status, reply = call('save', body, token, 'PUT')
        self.assertEqual(status, 200, reply)
        saved = json.loads(self.snapshot(token)['doc']['characters.v1'])[0]
        self.assertEqual(saved['jobExp'], 25)

        # The very same change with an arena run as the proof is refused:
        # the challenge gives no character EXP, so it proves nothing.
        state = self.snapshot(token)
        key, run_id, _ = self.start({'doc': state['doc'], 'token': token}, stage='mvp_arena')
        doc = copy.deepcopy(state['doc'])
        characters = json.loads(doc['characters.v1'])
        characters[0]['jobExp'] = 900
        doc['characters.v1'] = json.dumps(characters)
        body = {'rev': state['rev'], 'doc': doc, 'run': run_id,
                'wid': 'arena-' + secrets.token_hex(12)}
        status, reply = call('save', body, token, 'PUT')
        self.assertEqual(status, 400, reply)
        self.assertEqual(reply.get('error'), 'bad')
        saved = json.loads(self.snapshot(token)['doc']['characters.v1'])[0]
        self.assertEqual(saved['jobExp'], 25)


if __name__ == '__main__':
    unittest.main()
