"""Actual creator-built starter projections, HTTP saves and first-run authorization."""
import concurrent.futures
import copy
import json
import os
from pathlib import Path
import secrets
import sys
import unittest
from unittest.mock import patch
import subprocess
import time
from urllib.error import HTTPError
from urllib.request import Request,urlopen

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'scripts'))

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


class StarterEntry(unittest.TestCase):
    def call(self,action,body=None,token=None,method=None):
        headers={'Content-Type':'application/json'}
        if token:headers['x-session']=token
        req=Request('http://127.0.0.1:8786/api/'+action,data=None if body is None else json.dumps(body).encode(),headers=headers,method=method)
        try:
            with urlopen(req,timeout=30) as r:return r.status,json.load(r)
        except HTTPError as e:return e.code,json.load(e)

    def register(self):
        """Register the account of this case.

        The server limits the registrations of one address to 24 a
        minute.  This suite alone registers nineteen accounts -- nine
        jobs times two genders -- so it can run into the limit of the
        suites that ran before it in the same minute.  Waiting for the
        window is the honest answer: the refusal is the server's, and
        it is not a defect of the starter rules this suite checks.
        """
        body=dict(name='starter'+secrets.token_hex(4),password='SyntheticStarterQAOnly!',doc={})
        status,r=qa_register.register(self.call,body)
        self.assertEqual(status,200,r);return r['token']

    @classmethod
    def setUpClass(cls):
        if os.environ.get('COFFEE_ISOLATED_TEST')!='1':raise RuntimeError('Disposable deployment required')
        cls.fixtures=json.loads((ROOT/'var/starter-projections.json').read_text('utf8'))
        assert len(cls.fixtures)==18
        # Every case registers an account and logs it in again, and the
        # server allows 24 of those a minute from one address.  The
        # suite therefore has to wait for the window to move, and it
        # says so up front instead of the reader wondering why the run
        # takes a minute.
        wait=qa_register.plan(len(cls.fixtures)*2)
        if wait:print(f'  this suite needs {len(cls.fixtures)*2} registrations and logins, so it waits about {wait} seconds for the rate limit',flush=True)

    def save(self,doc,token,wid=None,rev=0):
        return self.call('save',dict(doc=doc,rev=rev,wid=wid or 'starter-'+secrets.token_hex(12)),token,'PUT')

    def test_01_all_nine_jobs_both_genders_save_and_enter_first_stage(self):
        for case in self.fixtures:
            with self.subTest(job=case['job'],gender=case['gender']):
                token=self.register();wid='starter-'+secrets.token_hex(12)
                status,saved=self.save(case['after'],token,wid);self.assertEqual(status,200,saved)
                self.assertEqual(self.save(case['after'],token,wid),(status,saved))
                status,state=self.call('save',token=token);self.assertEqual(status,200,state);self.assertEqual(state['doc'],case['after'])
                removed=copy.deepcopy(case['after']);removed_chars=json.loads(removed['characters.v1']);removed_chars[0]['equipped']={};removed['characters.v1']=json.dumps(removed_chars)
                status,unequipped=self.save(removed,token,rev=state['rev']);self.assertEqual(status,200,unequipped)
                status,reequipped=self.save(case['after'],token,rev=unequipped['rev']);self.assertEqual(status,200,reequipped)
                char=json.loads(state['doc']['characters.v1'])[0]
                inventory=json.loads(state['doc']['account.v1'])['inventory']
                self.assertTrue(char['starterGiven']);self.assertTrue(all(item['owner']==char['id'] for item in inventory))
                run=dict(stage='prontera',char=char['id'],key='starter-run-'+secrets.token_hex(8),mult=1)
                status,started=self.call('run',run,token);self.assertEqual(status,200,started)
                self.assertEqual(self.call('run',run,token)[1]['run'],started['run'])
                self.assertEqual(self.call('run',run|{'char':'foreign'},token)[0],400)
                self.assertEqual(self.call('run',run)[0],401)
        print('PASS: 9 jobs x 2 genders; true starter saves, replay and first-stage authorization',flush=True)

    def test_02_forged_grants_rejected_without_partial_save(self):
        token=self.register();case=next(c for c in self.fixtures if c['job']=='archer' and c['gender']=='m')
        for kind in ('quantity','unlisted-shield','foreign-owner','refine','tier','quality','extra-field'):
            doc=copy.deepcopy(case['after']);account=json.loads(doc['account.v1']);item=account['inventory'][0]
            if kind=='quantity':account['inventory'].append(dict(item,uid='extra-starter'))
            if kind=='unlisted-shield':account['inventory'].append(dict(uid='extra-shield',itemId=2101,cards=[],owner=json.loads(doc['characters.v1'])[0]['id']))
            if kind=='foreign-owner':item['owner']='foreign-character'
            if kind=='refine':item['refine']=20
            if kind=='tier':item['tier']=8
            if kind=='quality':item['quality']=4
            if kind=='extra-field':item['jewels']=['g.int.0']
            doc['account.v1']=json.dumps(account)
            self.assertIn(self.save(doc,token)[0],(400,403),kind)
            self.assertEqual(self.call('save',token=token)[1]['doc'],{},kind)
        status,saved=self.save(case['after'],token);self.assertEqual(status,200,saved)
        doc=copy.deepcopy(case['after']);account=json.loads(doc['account.v1']);account['inventory'][0].pop('owner');doc['account.v1']=json.dumps(account)
        self.assertEqual(self.save(doc,token,rev=saved['rev'])[0],403)

    def test_03_concurrent_creation_commits_only_once(self):
        token=self.register();doc=self.fixtures[0]['after']
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            results=list(pool.map(lambda _:self.save(doc,token),range(2)))
        self.assertEqual(sorted(r[0] for r in results),[200,409])
        self.assertEqual(self.call('save',token=token)[1]['doc'],doc)

    def test_04_partial_deployment_fails_closed(self):
        from standalone import native,Reject
        # The previous rules are run through a bridge that lives in
        # `var/`, and `var/` is not part of the image.  Without the
        # bridge the engine cannot start, so the refusal this case is
        # about never happens: the case would report a plain `400`
        # instead of the `503` it is looking for, which reads like a
        # product defect rather than a missing fixture.  Say so.
        bridge=ROOT/'var/starter-compat-bridge.mjs'
        self.assertTrue(bridge.exists(),
            'the previous rules are missing: run `node scripts/test-starter-rules.mjs` '
            'and copy `var/` into the container with `python scripts/qa-fixtures.py`')
        actual_run=subprocess.run
        def previous_validator(args,**kwargs):
            if args[0]=='node':return actual_run(['node',str(ROOT/'var/starter-compat-bridge.mjs')],**kwargs)
            return actual_run(args,**kwargs)
        with patch('standalone.subprocess.run',side_effect=previous_validator):
            with self.assertRaises(Reject) as caught:native({},dict(op='secondJobsValidate',next={}))
        self.assertEqual(caught.exception.status,503)
        self.assertEqual(caught.exception.body['error'],'nativeVersion')
        for result in ({'ok':True},{'ok':True,'starterGrantsVersion':True},{'ok':True,'starterGrantsVersion':2}):
            completed=subprocess.CompletedProcess([],0,json.dumps(result),'')
            with patch('standalone.subprocess.run',return_value=completed):
                with self.assertRaises(Reject) as caught:native({},dict(op='secondJobsValidate',next={}))
            self.assertEqual(caught.exception.status,503)
            self.assertEqual(caught.exception.body['error'],'nativeVersion')


if __name__=='__main__':unittest.main(verbosity=2,failfast=True)
