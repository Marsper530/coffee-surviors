"""The entry gate of a tier-3 stage, over real HTTP.

The client refuses to open a run of a tier-3 stage without the
Gearscore the stage asks for, and the requirement grows with the number
of tier-3 conditions the run is played with:

    need = ceil(gsMin * (1 + 0.2 * conditions))

The client-side check is only a courtesy, though: a client that asked
the server directly could walk into a tier-3 stage with no gear at all
and take a run of Relics out of it.  The server therefore asks the
engine for the same number and refuses the run when it is short of it.

This checks that the refusal happens over HTTP, that it carries the two
numbers the player needs, that it leaves no run behind, and that the
stages that never had a gate are still open.

Usage:  python3 scripts/test-run-gate.py
Env:    COFFEE_API_BASE (default http://127.0.0.1:8786/api/)
"""
import copy
import json
import os
import secrets
import sys
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request,urlopen

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))


def _load_guard(suite_file):
    """The guard runs before the third-party modules are imported."""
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
        'qa-guard.py is not next to this suite.  A suite has to be run from '
        "the repository's scripts/ directory (or from a container that has "
        'it in scripts/), not copied somewhere else.')
_guard=_load_guard(__file__)

# This suite registers accounts and opens runs, so it writes into the
# database it runs against.  It is meant to run inside a disposable
# deployment, never against the production one.
if os.environ.get('COFFEE_ISOLATED_TEST')!='1':
    raise RuntimeError('Disposable deployment required: set COFFEE_ISOLATED_TEST=1')
import qa_register

BASE=_guard.base_url(__file__)
# The suite writes into the database it talks to, so it must not be aimed
# at the production deployment.
_guard.require_isolated_http(BASE)

# The character the gate is checked with.  It is the fixture of the
# other suites: a real character of a real save, with no gear, so its
# Gearscore is 0 and no tier-3 stage can be entered with it.
FIXTURE=Path(__file__).resolve().parent/'fixtures/qa-account-coffeeqa1202.json'


def call(action,body=None,token=None,method=None):
    headers={'Content-Type':'application/json'}
    if token:headers['x-session']=token
    req=Request(BASE+action,data=None if body is None else json.dumps(body).encode(),
                headers=headers,method=method or ('POST' if body is not None else 'GET'))
    try:
        with urlopen(req,timeout=30) as r:return r.status,json.load(r)
    except HTTPError as e:return e.code,json.load(e)


def _server():
    """The server module, imported when it is first needed."""
    from standalone import connect
    return connect


def _jsonb():
    """The JSON type of the database driver, imported when it is needed."""
    from psycopg.types.json import Jsonb
    return Jsonb


class RunGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        status,account=qa_register.register(call,{'name':'qg'+secrets.token_hex(5),
                                                   'password':'LocalQA123!','doc':{}})
        assert status==200,account
        cls.token=account['token'];cls.aid=account['id']
        fixture=json.loads(FIXTURE.read_text('utf8'))
        doc=copy.deepcopy(fixture['doc'])
        doc={k:v for k,v in doc.items() if not k.startswith('run.')}
        cls.cid=json.loads(doc['characters.v1'])[0]['id']
        with _server()() as con:
            con.execute('UPDATE localro.accounts SET doc=%s WHERE id=%s',
                        (_jsonb()(doc),cls.aid))
        # The character has no gear, so its Gearscore is 0.
        # `storyProtocol` is the flag the client sends for a stage that
        # belongs to a story; the server only asks for it there, so it
        # is harmless on the others.
        def gate_run(stage,**extra):
            return call('run',{'stage':stage,'char':cls.cid,
                               'key':'gate-'+secrets.token_hex(6),
                               'mult':1,'speed':1,
                               'storyProtocol':1}|extra,cls.token)
        cls.gate_run=staticmethod(gate_run)

    def test_01_a_tier3_stage_is_refused(self):
        """A tier-3 stage asks for its Gearscore, and the server enforces it."""
        status,body=self.gate_run('geffen')
        self.assertEqual(status,403,body)
        self.assertEqual(body['error'],'gsRequired')
        self.assertEqual(body['stage'],'geffen')
        self.assertEqual(body['need'],280,'geffen asks for 280 without checks')
        self.assertEqual(body['gs'],0,'the character has no gear')
        self.assertEqual(body['conditions'],0)

    def test_02_the_requirement_grows_with_the_conditions(self):
        """The four tier-3 checks raise the requirement by 20% each."""
        for mask,conditions,need in [(0,0,280),(1,1,336),(3,2,392),(7,3,448),(15,4,504)]:
            status,body=self.gate_run('geffen',t3=mask)
            self.assertEqual(status,403,(mask,body))
            self.assertEqual(body['need'],need,'mask %d'%mask)
            self.assertEqual(body['conditions'],conditions,'mask %d'%mask)

    def test_03_every_tier3_stage_has_its_own_requirement(self):
        for stage,need in [('geffen',280),('goblin_camp',310),('goblin_throne',340),('pyramid',1200)]:
            status,body=self.gate_run(stage)
            self.assertEqual(status,403,(stage,body))
            self.assertEqual(body['need'],need,stage)

    def test_04_the_lower_stages_are_still_open(self):
        """The gate is the one of the tier-3 stages, and no more."""
        for stage in ['prontera','sewer','sunken','byalan','payon','payon_cave','prt_castle','louyang']:
            status,body=self.gate_run(stage)
            self.assertEqual(status,200,(stage,body))
            self.assertIn('run',body)

    def test_05_the_endless_tower_and_the_arena_are_open(self):
        """Neither of them has a requirement of its own."""
        for stage in ['endless','mvp_arena']:
            status,body=self.gate_run(stage)
            self.assertEqual(status,200,(stage,body))

    def test_06_a_refused_run_leaves_nothing_behind(self):
        """The run is refused before it is written, so it cannot be settled."""
        key='gate-leftover-'+secrets.token_hex(6)
        status,body=call('run',{'stage':'geffen','char':self.cid,'key':key,
                                'mult':1,'speed':1,'storyProtocol':1},self.token)
        self.assertEqual(status,403,body)
        with _server()() as con:
            row=con.execute('SELECT id FROM localro.runs WHERE account=%s AND key=%s',
                            (self.aid,key)).fetchone()
            self.assertIsNone(row,'a refused run must leave no row behind')

    def test_07_the_tier3_conditions_of_a_lower_stage_are_ignored(self):
        """A client cannot ask for the tier-3 odds on a stage without them.

        The client counts its conditions only where they exist
        (`this.t3n = this.t3Loot ? Cu(this.difficulty) : 0`), so a
        request for four checks on a tier-1 stage is four checks the
        client itself would never make.
        """
        status,body=self.gate_run('byalan',t3=15)
        self.assertEqual(status,200,body)

    def test_08_the_easy_mode_has_no_tier3_condition(self):
        """The easy mode drops all four checks, so the plain number is asked."""
        status,body=self.gate_run('geffen',t3=15,easy=True)
        self.assertEqual(status,403,body)
        self.assertEqual(body['need'],280,'the easy mode asks for the plain number')
        self.assertEqual(body['conditions'],0)

    def test_09_a_mask_outside_the_mask_is_refused(self):
        for mask in [-1,16,1.5,'3',None]:
            status,body=self.gate_run('geffen',t3=mask)
            self.assertIn(status,(400,403),(mask,body))
            if mask is not None:
                self.assertEqual(body['error'],'bad',mask)


if __name__=='__main__':
    unittest.main()
