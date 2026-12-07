"""Story offer/claim contracts with original projections and isolated PostgreSQL."""
import concurrent.futures
import copy
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import unittest
from urllib.error import HTTPError
from urllib.request import Request,urlopen
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'scripts'))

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

# This suite takes no argument: it runs against the deployment it is
# started in.  An argument is a mistake, and `unittest` would read it
# as the name of a test to run, which hides the mistake behind a run of
# a single failing test.  The guard refuses it instead.
_guard.base_url(__file__, accepts_base=False)

import qa_register



_SERVER=[None]


def _server():
    """The server module, imported when it is first needed.

    It pulls in aiohttp, which the host does not have, so a module
    level import would fail there -- and the failure would hide the
    refusal of the production deployment behind a missing module.
    """
    if _SERVER[0] is None:
        from standalone import connect, native, Reject
        _SERVER[0]=(connect, native, Reject)
    return _SERVER[0]


def _native():
    """The native call of the server, imported when it is first needed."""
    return _server()[1]


def _reject():
    """The refusal of the server, imported when it is first needed."""
    return _server()[2]

class Story(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assert os.environ.get('COFFEE_ISOLATED_TEST')=='1'
        cls.fixtures=json.loads((ROOT/'var/story-fixtures.json').read_text('utf8'))
        assert len(cls.fixtures)==46

    def call(self,action,body=None,token=None,method=None):
        req=Request('http://127.0.0.1:8786/api/'+action,data=None if body is None else json.dumps(body).encode(),headers={'Content-Type':'application/json',**({'x-session':token} if token else {})},method=method)
        try:
            with urlopen(req,timeout=30) as response:return response.status,json.load(response)
        except HTTPError as error:return error.code,json.load(error)

    def setup_case(self,stage='prt_castle',skip=False,win=True):
        fixture=copy.deepcopy(next(f for f in self.fixtures if f['stage']==stage));doc=fixture['before']
        if skip:
            chars=json.loads(doc['characters.v1']);other=copy.deepcopy(chars[0]);other.update(id='previous-story',slot=1,stagesCleared=[stage],equipped={},storyWeapon=True,storyWeaponIds=[1110]);chars.append(other);doc['characters.v1']=json.dumps(chars)
        name='storyqa'+secrets.token_hex(4);password=secrets.token_hex(16)
        status,account=qa_register.register(self.call,dict(name=name,password=password,doc=doc));self.assertEqual(status,200)
        body=dict(stage=stage,char=fixture['char'],key='story-'+secrets.token_hex(8),storyProtocol=1,**({'skip':True} if skip else {}))
        status,run=self.call('run',body,account['token']);self.assertEqual(status,200,run)
        self.assertEqual(self.call('run',body,account['token']),(status,run),'Run retry must keep its original offer')
        projected=subprocess.run(['node',str(ROOT/'scripts/test-story-rules.mjs'),'--project'],input=json.dumps(dict(doc=doc,char=fixture['char'],stage=stage,offers=run['storyOffers'],promotion=fixture.get('promotion'),skip=skip,win=win)),text=True,encoding='utf8',capture_output=True,timeout=30)
        self.assertEqual(projected.returncode,0)
        return account,run,json.loads(projected.stdout),dict(name=name,password=password),fixture

    def save(self,account,run,doc,**extra):
        body=dict(rev=0,doc=doc,run=run['run'],wid='story-'+secrets.token_hex(12));body.update(extra)
        return self.call('save',body,account['token'],'PUT')

    def snapshot(self,account):
        status,state=self.call('save',token=account['token']);self.assertEqual(status,200);return state

    def test_01_both_stories_save_replay_and_reconnect(self):
        for stage in ['sunken_story','prt_castle']:
            with self.subTest(stage=stage):
                a,run,doc,login,fixture=self.setup_case(stage)
                body=dict(rev=0,doc=doc,run=run['run'],wid='story-'+secrets.token_hex(12))
                first=self.call('save',body,a['token'],'PUT');self.assertEqual(first[0],200,first[1]);self.assertEqual(len(first[1]['storyItems']),1)
                self.assertEqual(self.call('save',body,a['token'],'PUT'),first)
                status,state=qa_register.login(self.call,login);self.assertEqual(status,200)
                self.assertEqual(state['rev'],1);self.assertEqual(state['doc'],doc)
                self.assertEqual(self.call('op',dict(op='runstate',key='unused'),a['token'])[1]['s'],'open')
                with _server()[0]() as con:self.assertTrue(con.execute('SELECT result FROM localro.runs WHERE id=%s',(run['run'],)).fetchone()['result']['settled'])

    def test_02_reject_forged_reward_and_internal_rule_calls(self):
        a,run,original,_,fixture=self.setup_case()
        old_uids={i['uid'] for i in json.loads(a['doc']['account.v1'])['inventory']}
        for kind in ['quality','affixes','item','cards','quantity','owner','refine','currency','instant-win','flag-type']:
            doc=copy.deepcopy(original);account=json.loads(doc['account.v1']);item=next(i for i in account['inventory'] if i['uid'] not in old_uids)
            if kind=='quality':item['quality']=99
            if kind=='affixes':item['affixes']=[{'stat':'dmg','value':999}]
            if kind=='item':item['itemId']=1201
            if kind=='cards':item['cards']=[4001]
            if kind=='quantity':account['inventory'].append(dict(item,uid='second-reward'))
            if kind=='owner':item['owner']='foreign'
            if kind=='refine':item['refine']=20
            if kind=='currency':account['kafra']+=100
            if kind=='flag-type':item['safe']='yes'
            if kind=='instant-win':
                chars=json.loads(doc['characters.v1']);chars[0]['record']['totalTime']=0;chars[0]['record']['totalKills']=0;doc['characters.v1']=json.dumps(chars)
            doc['account.v1']=json.dumps(account)
            self.assertIn(self.save(a,run,doc)[0],(400,403),kind);self.assertEqual(self.snapshot(a)['rev'],0)
        for op in ['storyValidate','storyOffers']:
            self.assertEqual(self.call('op',dict(op=op,next=original,offer={'version':1,'offers':[]},wid='story-internal-'+secrets.token_hex(8)),a['token'])[0],501)
        self.assertEqual(self.call('save',dict(rev=0,doc=original,run=run['run'],wid='story-no-auth'),'','PUT')[0],401)
        status,other=qa_register.register(self.call,dict(name='storyqa'+secrets.token_hex(4),password=secrets.token_hex(16),doc={}));self.assertEqual(status,200)
        self.assertIn(self.save(other,run,original)[0],(400,403))
        self.assertEqual(self.call('save',dict(rev=0,doc=original,storyItems=[item],wid='story-forged-proof'),a['token'],'PUT')[0],403)

    def test_03_concurrent_claim_and_changed_uid_cannot_grant_twice(self):
        a,run,doc,_,_=self.setup_case('sunken_story')
        with concurrent.futures.ThreadPoolExecutor(2) as pool:results=list(pool.map(lambda _:self.save(a,run,doc),range(2)))
        self.assertEqual(sorted(r[0] for r in results),[200,409]);state=self.snapshot(a)
        account=json.loads(doc['account.v1']);item=next(i for i in account['inventory'] if i['uid']==next(r[1]['storyItems'][0]['uid'] for r in results if r[0]==200));account['inventory'].append(dict(item,uid='again-reward'));doc['account.v1']=json.dumps(account)
        self.assertIn(self.save(a,run,doc,rev=state['rev'])[0],(400,403));self.assertEqual(self.snapshot(a),state)
        reset=copy.deepcopy(state['doc']);chars=json.loads(reset['characters.v1']);chars[0]['stagesCleared']=[];chars[0].pop('storyWeapon',None);chars[0].pop('storyWeaponIds',None);reset['characters.v1']=json.dumps(chars)
        self.assertEqual(self.call('save',dict(doc=reset,rev=state['rev'],wid='story-reset-flags'),a['token'],'PUT')[0],400)
        status,new_run=self.call('run',dict(stage='sunken_story',char=json.loads(state['doc']['characters.v1'])[0]['id'],key='new-story-run-after-claim',storyProtocol=1),a['token'])
        self.assertEqual(status,200);self.assertEqual(new_run['storyOffers'],[])

    def test_04_skip_requires_another_completed_character(self):
        for stage in ['sunken_story','prt_castle']:
            a,run,doc,_,_=self.setup_case(stage,skip=True);self.assertEqual(self.save(a,run,doc)[0],200)
        a,_,_,_,fixture=self.setup_case()
        self.assertEqual(self.call('run',dict(stage='prt_castle',char=fixture['char'],key='skip-no-prior',skip=True,storyProtocol=1),a['token'])[0],400)
        self.assertEqual(self.snapshot(a)['rev'],0)

    def test_05_legacy_pending_claim_keeps_uid_and_uses_server_attributes(self):
        a,run,doc,_,_=self.setup_case()
        with _server()[0]() as con:
            con.execute('DELETE FROM localro.services WHERE account=%s AND key=%s',(a['id'],'story-offer:'+run['run']))
        inventory=json.loads(doc['account.v1']);old={i['uid'] for i in json.loads(a['doc']['account.v1'])['inventory']};item=next(i for i in inventory['inventory'] if i['uid'] not in old);uid=item['uid'];item['affixes']=[{'legacy':'old-client-roll'}];doc['account.v1']=json.dumps(inventory)
        status,saved=self.save(a,run,doc);self.assertEqual(status,200,saved)
        self.assertEqual(saved['storyItems'][0]['uid'],uid);self.assertEqual(saved['storyItems'][0]['affixes'],[])
        state=self.snapshot(a);self.assertEqual(next(i for i in json.loads(state['doc']['account.v1'])['inventory'] if i['uid']==uid),saved['storyItems'][0])
        with _server()[0]() as con:
            archived=con.execute('SELECT before_doc FROM localro.migrations WHERE account=%s AND version=%s',(a['id'],'story-claim:'+run['run'])).fetchone()
            self.assertEqual(archived['before_doc'],doc)

    def test_06_mixed_versions_fail_closed(self):
        fixture=self.fixtures[0];status,a=qa_register.register(self.call,dict(name='storyqa'+secrets.token_hex(4),password=secrets.token_hex(16),doc=fixture['before']));self.assertEqual(status,200)
        self.assertEqual(self.call('run',dict(stage=fixture['stage'],char=fixture['char'],key='old-story-protocol'),a['token'])[0],426)
        for version in [None,True,2]:
            reply={'storyGrantsVersion':version,'doc':{},'items':[]}
            with patch('standalone.subprocess.run',return_value=subprocess.CompletedProcess([],0,json.dumps(reply),'')):
                with self.assertRaises(_reject()) as caught:_native()({},dict(op='storyValidate'))
            self.assertEqual(caught.exception.status,503)

    def test_07_loss_and_unchanged_exit_close_without_grant(self):
        for stage in ['sunken_story','prt_castle']:
            a,run,doc,_,_=self.setup_case(stage,win=False)
            status,reply=self.save(a,run,doc);self.assertEqual(status,200,reply);self.assertEqual(reply['storyItems'],[])
            self.assertEqual(json.loads(self.snapshot(a)['doc']['account.v1']),json.loads(a['doc']['account.v1']))
            a,run,_,_,_=self.setup_case(stage)
            status,reply=self.save(a,run,a['doc']);self.assertEqual(status,200,reply);self.assertEqual(reply['storyItems'],[])


if __name__=='__main__':unittest.main(verbosity=2,failfast=True)
