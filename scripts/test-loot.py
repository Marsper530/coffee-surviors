"""Loot contracts against a disposable HTTP/PostgreSQL deployment only."""
import concurrent.futures
import importlib.util
import json
import os
from pathlib import Path
import secrets
import sys
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'scripts'))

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
_guard.require_isolated_env()

import qa_register
import qa_gs

class LootContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assert os.environ.get('COFFEE_ISOLATED_TEST')=='1'
        cls.base=os.environ.get('COFFEE_UI_URL','http://127.0.0.1:8786').rstrip('/')+'/api/'
        spec=importlib.util.spec_from_file_location('loot_fixture',ROOT/'scripts/test-native-pipe.py')
        fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
        cls.doc=fixture.document(False)
        cls.doc.pop('stages-seen.v1.pipe-qa-0')
        cls.cid=json.loads(cls.doc['characters.v1'])[0]['id']
        cls.name='lootqa'+secrets.token_hex(4);cls.password=secrets.token_hex(16)
        status,cls.account=qa_register.register(cls.call,dict(name=cls.name,password=cls.password,doc=cls.doc))
        assert status==200,cls.account
        cls.token=cls.account['token']
        # Two of the cases below run in `geffen`, which is a tier-3 stage
        # and refuses a character whose Gearscore is under its 280.  A
        # character that grinds the tier-2 stages tops out around 139 GS,
        # so the gear has to be handed to it: the stage's own Relics,
        # rolled by the engine's own affix rule.
        qa_gs.grant(cls.account['id'],cls.cid,'geffen')

    @classmethod
    def call(cls,action,body=None,token=None,method=None):
        headers={'Content-Type':'application/json'}
        if token:headers['x-session']=token
        req=Request(cls.base+action,data=None if body is None else json.dumps(body).encode(),headers=headers,method=method)
        try:
            with urlopen(req,timeout=30) as r:return r.status,json.load(r)
        except HTTPError as e:
            with e:return e.code,json.load(e)

    def snapshot(self):
        status,value=self.call('save',token=self.token);self.assertEqual(status,200,value);return value

    def start(self,stage='prontera'):
        key='loot-'+secrets.token_hex(12)
        status,value=self.call('run',dict(stage=stage,char=self.cid,key=key,mult=1),self.token)
        self.assertEqual(status,200,value);return key

    def test_01_summon_gear_card_atomic_replay_and_relogin(self):
        before=self.snapshot();key=self.start()
        body=dict(op='loot',key=key,secs=1,kills={'poring':2,'dragon_fly':1,'chonchon':6},dr={'poring':[1,1],'dragon_fly':[1,0]})
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            results=list(pool.map(lambda _:self.call('op',body,self.token),range(2)))
        self.assertTrue(all(s==200 for s,r in results),results)
        first=next(r for s,r in results if not r.get('again'));again=next(r for s,r in results if r.get('again'))
        self.assertEqual(first['granted'],again['granted']);self.assertEqual(len(first['granted']['gear']),2)
        self.assertEqual(len(first['granted']['cards']),1)
        self.assertEqual(first['rev'],before['rev']+1)
        account=json.loads(first['doc']['account.v1']);ids={g['uid'] for g in first['granted']['gear']}
        self.assertTrue(ids<={g['uid'] for g in account['inventory']})
        card=str(first['granted']['cards'][0]);self.assertEqual(account['cards'][card],1)
        self.assertEqual(self.snapshot()['doc'],first['doc'])
        self.assertEqual(self.call('op',body|{'secs':2},self.token)[0],409)
        self.assertEqual(self.call('save',dict(doc=first['doc'],rev=first['rev'],wid='loot-save-'+secrets.token_hex(8)),self.token,'PUT')[0],200)
        self.assertEqual(self.call('logout',{},self.token)[0],200)
        self.assertEqual(self.call('save',token=self.token)[0],401)
        status,login=qa_register.login(self.call,dict(name=self.name,password=self.password));self.assertEqual(status,200,login)
        type(self).token=login['token'];self.assertEqual(login['doc'],first['doc'])

    def test_02_other_original_summon_registries(self):
        for stage,mobs in [('byalan',{'kraken_leg':1}),('geffen',{'argiope_egg':1,'kobold_banner':1,'kobold_runner':1})]:
            with self.subTest(stage=stage):
                status,value=self.call('op',dict(op='loot',key=self.start(stage),secs=0,kills=mobs,dr={}),self.token)
                self.assertEqual(status,200,value)

    def test_02b_summon_that_names_its_target_in_the_action(self):
        # The Argiope egg sac hatches into a spider, and that name is
        # written only inside the action.  The client reports the kill of
        # the spider like any other, so the settlement used to be refused
        # with `bad` and the whole run was lost.
        status,value=self.call('op',dict(op='loot',key=self.start('geffen'),secs=0,kills={'argiope_spawn':1},dr={}),self.token)
        self.assertEqual(status,200,value)
        # The spider is a monster of Geffen, so no other stage may claim it.
        status,value=self.call('op',dict(op='loot',key=self.start('payon'),secs=0,kills={'argiope_spawn':1},dr={}),self.token)
        self.assertEqual(status,400,value)

    def test_02c_the_rare_boss_of_a_stage(self):
        # The rare boss of a stage is in neither the waves nor the boss
        # list: the client adds it to the script of the run when the
        # incense makes it appear, it is fought like any other boss and
        # its kill is reported like any other monster.  A pool that does
        # not know it refused the whole settlement with `bad`, so the
        # player lost the loot of the run they had earned.
        status,value=self.call('op',dict(op='loot',key=self.start('louyang'),secs=0,kills={'dark_snake_lord':1},dr={}),self.token)
        self.assertEqual(status,200,value)
        # The rare boss belongs to Louyang, so no other stage may claim it.
        status,value=self.call('op',dict(op='loot',key=self.start('payon'),secs=0,kills={'dark_snake_lord':1},dr={}),self.token)
        self.assertEqual(status,400,value)

    def test_03_rejections_do_not_grant_or_write(self):
        for kills,dr,seconds in [({'kraken_leg':1},{},0),({'unknown':1},{},0),({'chonchon':-1},{},0),({'poring':1},{'poring':[2,0]},0),({'poring':1},{},900)]:
            with self.subTest(kills=kills,seconds=seconds):
                key=self.start();before=self.snapshot()
                self.assertEqual(self.call('op',dict(op='loot',key=key,secs=seconds,kills=kills,dr=dr),self.token)[0],400)
                self.assertEqual(self.snapshot()['doc'],before['doc']);self.assertEqual(self.snapshot()['rev'],before['rev'])
        body=dict(op='loot',key=self.start(),secs=0,kills={},dr={})
        self.assertEqual(self.call('op',body)[0],401)
        status,other=qa_register.register(self.call,dict(name='lootqa'+secrets.token_hex(4),password=secrets.token_hex(16),doc={}))
        self.assertEqual(status,200);self.assertEqual(self.call('op',body,other['token'])[0],403)

if __name__=='__main__':unittest.main(verbosity=2)
