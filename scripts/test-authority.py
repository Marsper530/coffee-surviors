"""Owned synthetic saves only; real HTTP/PostgreSQL, original client projections."""
import copy
import json
import os
from pathlib import Path
import secrets
import sys
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request,urlopen
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parent))
ROOT=Path(__file__).resolve().parents[1]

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
from psycopg.types.json import Jsonb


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

class Authority(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assert os.environ.get('COFFEE_ISOLATED_TEST')=='1'
        # The fixture is read from the repository root, not from the
        # working directory: the suite runs inside a container, where the
        # working directory is not the directory the repository sits in.
        cls.f=json.loads((ROOT/'var/authority-fixtures.json').read_text('utf8'))

    def call(self,action,body=None,token=None,method=None):
        request=Request('http://127.0.0.1:8786/api/'+action,data=None if body is None else json.dumps(body).encode(),headers={'Content-Type':'application/json',**({'x-session':token} if token else {})},method=method)
        try:
            with urlopen(request,timeout=30) as r:return r.status,json.load(r)
        except HTTPError as e:return e.code,json.load(e)

    def account(self,doc=None):
        login={'name':'authqa'+secrets.token_hex(4),'password':secrets.token_hex(16)}
        # The server limits the registrations of one address to 24 a
        # minute, so a suite that runs after others in the same minute
        # has to wait for the window instead of failing.
        status,a=qa_register.register(self.call,login|{'doc':{}})
        self.assertEqual(status,200)
        with _server()() as con:
            con.execute('UPDATE localro.accounts SET doc=%s WHERE id=%s',(Jsonb(doc or self.f['doc']),a['id']))
        status,a=qa_register.login(self.call,login)
        self.assertEqual(status,200)
        return a,login

    def save(self,a,doc,**extra):
        body={'doc':doc,'rev':a['rev'],'wid':'authority-'+secrets.token_hex(12),**extra}
        first=self.call('save',body,a['token'],'PUT')
        if first[0]==200:self.assertEqual(self.call('save',body,a['token'],'PUT'),first)
        return first

    def test_01_original_discard_delete_wipe_reconnect(self):
        for op in ['discard','delete','wipe']:
            with self.subTest(op=op):
                a,login=self.account();extra={'drop':['authority-legacy']} if op=='discard' else {'wipe':True} if op=='wipe' else {}
                target=self.f['variants'][op]
                result=self.save(a,target,**extra);self.assertEqual(result[0],200,result[1])
                album=json.loads(target.get('account.v1','{}')).get('cards',{})
                if op=='discard':self.assertEqual(album.get('4001'),1)
                if op=='delete':self.assertNotIn('4002',album)
                status,saved=self.call('login',login);self.assertEqual(status,200)
                self.assertEqual(saved['doc'],target)
                if op=='wipe':
                    with _server()() as con:self.assertEqual(con.execute("SELECT count(*) AS n FROM localro.migrations WHERE account=%s AND version LIKE 'wipe:%%'",(a['id'],)).fetchone()['n'],1)

    def test_02_unproven_mutations_rejected_atomically(self):
        a,_=self.account()
        for mode in ['missing-drop','currency','quality','cards','foreign-drop','wipe-type','wipe-with-loot','internal']:
            doc=copy.deepcopy(a['doc']);extra={}
            account=json.loads(doc['account.v1'])
            if mode in ['missing-drop','foreign-drop']:
                account['inventory']=[i for i in account['inventory'] if i['uid']!='authority-legacy']
                if mode=='foreign-drop':extra={'drop':['not-owned']}
            elif mode=='currency':account['kafra']+=1
            elif mode=='quality':account['inventory'][0]['quality']=99
            elif mode=='cards':account['cards']['4001']=1
            elif mode=='wipe-type':extra={'wipe':1}
            elif mode=='wipe-with-loot':extra={'wipe':True}
            elif mode=='internal':
                self.assertEqual(self.call('op',{'op':'projectionNormalize','wid':'authority-internal'},a['token'])[0],501);continue
            doc['account.v1']=json.dumps(account)
            self.assertIn(self.save(a,doc,**extra)[0],(400,403),mode)
            self.assertEqual(self.call('save',token=a['token'])[1]['doc'],a['doc'])

    def test_03_pet_purchase_receipt_no_double_charge(self):
        a,login=self.account();body={'op':'petAccessory','pet':self.f['pet'],'wid':'authority-pet-'+secrets.token_hex(8)}
        status,first=self.call('op',body,a['token']);self.assertEqual(status,200,first)
        self.assertEqual(self.call('op',body,a['token']),(status,first))
        self.assertEqual(json.loads(first['doc']['account.v1'])['kafra'],10000-self.f['cost'])
        self.assertTrue(json.loads(first['doc']['pets.v1'])['pets'][self.f['pet']]['acc'])
        self.assertEqual(self.save(first|{'token':a['token']},first['doc'])[0],200)
        self.assertEqual(self.call('op',body|{'wid':'authority-pet-again'},a['token'])[0],400)
        self.assertEqual(self.call('op',body|{'pet':'foreign','wid':'authority-pet-foreign'},a['token'])[0],400)
        self.assertEqual(self.call('login',login)[1]['doc'],first['doc'])

    def test_04_legacy_canonicalization_backup_and_reentry(self):
        a,login=self.account(self.f['raw']);inventory=json.loads(a['doc']['account.v1'])['inventory']
        item=next(i for i in inventory if i['uid']=='authority-legacy');self.assertTrue(item['tier']);self.assertTrue(item['affixes'])
        self.assertEqual(self.save(a,a['doc'])[0],200)
        second=self.call('login',login)[1];self.assertEqual(second['doc'],a['doc'])
        with _server()() as con:
            rows=con.execute("SELECT before_doc FROM localro.migrations WHERE account=%s AND version='projection-normalize-1'",(a['id'],)).fetchall()
            self.assertEqual(len(rows),1);self.assertEqual(rows[0]['before_doc'],self.f['raw'])

if __name__=='__main__':unittest.main(verbosity=2)
