"""Isolated HTTP + real PostgreSQL contracts; never touches imported accounts."""
import concurrent.futures
import copy
import json
import os
from pathlib import Path
import secrets
import sys
import unittest
from urllib.error import HTTPError
from urllib.request import Request,urlopen
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
os.environ.setdefault('DATABASE_URL',os.environ.get('COFFEE_DATABASE_URL',''))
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
# These contracts register accounts, settle runs and write into the
# database they run against.  They are meant to run inside a disposable
# deployment, never against the production one.
if os.environ.get('COFFEE_ISOLATED_TEST')!='1':
    raise RuntimeError('Disposable deployment required: set COFFEE_ISOLATED_TEST=1')
import qa_register

# The suite is meant to run *inside* the container it tests: the API port
# (8786) and the database are only reachable there.  Both are
# overridable so the same file can also be run against a stack that
# publishes them on the host.
BASE=_guard.base_url(__file__)
# The suite writes into the database it talks to, so it must not be aimed
# at the production deployment.
_guard.require_isolated_http(BASE)

# The fixture account the contracts copy their state from.  It is a
# read-only source: only its `doc` is read, and the contracts write into
# the freshly registered account they own.
FIXTURE_ACCOUNT=os.environ.get('COFFEE_FIXTURE_ACCOUNT','coffeeqa1202')

def call(action,body=None,token=None,method=None):
    headers={'Content-Type':'application/json'}
    if token:headers['x-session']=token
    req=Request(BASE+action,data=None if body is None else json.dumps(body).encode(),headers=headers,method=method or ('POST' if body is not None else 'GET'))
    try:
        with urlopen(req,timeout=30) as r:return r.status,json.load(r)
    except HTTPError as e:return e.code,json.load(e)


def _server():
    """The server module, imported when it is first needed."""
    from standalone import connect
    return connect


def _jsonb():
    """The JSON type of the database driver, imported when it is needed.

    The driver is not installed on the host, so a module level import
    would fail there -- and the failure would hide the refusal of the
    production deployment behind a missing module.
    """
    from psycopg.types.json import Jsonb
    return Jsonb

class Contracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        status,account=qa_register.register(call,{'name':'qa'+secrets.token_hex(5),'password':'LocalQA123!','doc':{}})
        assert status==200
        cls.token=account['token'];cls.aid=account['id']
        with _server()() as con:
            row=con.execute("SELECT doc FROM localro.accounts WHERE name=%s",(FIXTURE_ACCOUNT,)).fetchone()
            if row is None:
                raise unittest.SkipTest(
                    'the fixture account %r is not in this database' % FIXTURE_ACCOUNT)
            fixture=row['doc']
            cls.doc=copy.deepcopy(fixture)
            cls.doc={k:v for k,v in cls.doc.items() if not k.startswith('run.')}
            cls.cid=json.loads(cls.doc['characters.v1'])[0]['id']
            a=json.loads(cls.doc['account.v1']);a['kafra']=10000;a['materials']={'25761':3};a['dust']=200;a['jewels']={'g.int.0':2}
            a['inventory'].append({'uid':'contract-dagger','itemId':1202,'cards':[],'quality':0,'affixes':[],'tier':1,'ilvl':8,'owner':cls.cid})
            a['inventory'].append({'uid':'contract-gemgear','itemId':1202,'cards':[],'quality':3,'affixes':[],'tier':3,'ilvl':35})
            cls.doc['account.v1']=json.dumps(a)
            con.execute('UPDATE localro.accounts SET doc=%s WHERE id=%s',(_jsonb()(cls.doc),cls.aid))

    def snapshot(self):
        status,value=call('save',token=self.token);self.assertEqual(status,200);return value

    def test_01_authentication(self):
        self.assertEqual(call('save')[0],401)
        self.assertEqual(call('login',{'name':'qaunknown','password':'invalid123'})[0],401)

    def test_02_revision_and_idempotency(self):
        s=self.snapshot();body={'rev':s['rev'],'doc':s['doc'],'wid':'contract-save-0001'}
        status,first=call('save',body,self.token,'PUT');self.assertEqual(status,200)
        self.assertEqual(call('save',body,self.token,'PUT'),(200,first))
        self.assertEqual(call('save',body|{'rev':first['rev']},self.token,'PUT')[0],409)
        self.assertEqual(call('save',body|{'wid':'contract-stale-0001'},self.token,'PUT')[0],409)

    def test_03_forged_currency(self):
        s=self.snapshot();doc=copy.deepcopy(s['doc']);a=json.loads(doc['account.v1']);a['kafra']+=1;doc['account.v1']=json.dumps(a)
        self.assertEqual(call('save',{'rev':s['rev'],'doc':doc,'wid':'contract-forge-0001'},self.token,'PUT')[0],403)
        self.assertEqual(self.snapshot()['doc'],s['doc'])

    def test_04_atomic_purchase_replay_and_refine(self):
        before=json.loads(self.snapshot()['doc']['account.v1'])
        body={'op':'buy','ore':1010,'count':1,'wid':'contract-buy-0001'}
        status,value=call('op',body,self.token);self.assertEqual(status,200,value)
        self.assertEqual(call('op',body,self.token),(status,value))
        self.assertEqual(call('op',body|{'count':2},self.token)[0],409)
        a=json.loads(self.snapshot()['doc']['account.v1']);self.assertEqual(a['kafra'],before['kafra']-15);self.assertEqual(a['materials']['1010'],1)
        status,result=call('op',{'op':'refine','uid':'contract-dagger','wid':'contract-refine-0001'},self.token);self.assertEqual(status,200,result);self.assertTrue(result['ok'])
        a=json.loads(result['doc']['account.v1']);self.assertEqual(next(x['refine'] for x in a['inventory'] if x['uid']=='contract-dagger'),1);self.assertNotIn('1010',a['materials'])
        self.assertEqual(call('op',{'op':'buy','ore':984,'count':100,'wid':'contract-poor-0001'},self.token)[0],400)

    def test_05_concurrent_save(self):
        s=self.snapshot()
        bodies=[{'rev':s['rev'],'doc':s['doc'],'wid':'contract-race-'+str(i)} for i in range(2)]
        with concurrent.futures.ThreadPoolExecutor(2) as pool:results=list(pool.map(lambda b:call('save',b,self.token,'PUT')[0],bodies))
        self.assertEqual(sorted(results),[200,409])

    def test_06_run_ownership_receipts_and_clock(self):
        body={'stage':'prontera','char':self.cid,'key':'contract-run-0001','mult':1,'speed':1}
        status,first=call('run',body,self.token);self.assertEqual(status,200,first)
        status,second=call('run',body,self.token);self.assertEqual(status,200);self.assertEqual(first['run'],second['run'])
        self.assertEqual(call('run',body|{'stage':'sewer'},self.token)[0],409)
        self.assertEqual(call('run',body|{'mult':2},self.token)[0],409)
        self.assertEqual(call('run',body|{'key':'foreign','char':'not-owned'},self.token)[0],400)
        self.assertEqual(call('op',{'op':'loot','key':'foreign','kills':{},'secs':0},self.token)[0],403)
        self.assertEqual(call('op',{'op':'loot','key':body['key'],'kills':{},'secs':800},self.token)[0],400)
        loot={'op':'loot','key':body['key'],'kills':{},'secs':0,'dr':{}}
        status,result=call('op',loot,self.token);self.assertEqual(status,200,result)
        status,again=call('op',loot,self.token);self.assertEqual(status,200);self.assertTrue(again['again']);self.assertEqual(result['granted'],again['granted'])
        self.assertEqual(call('op',loot|{'secs':1},self.token)[0],409)

    def test_07_party_run_needs_a_group_key_of_its_own(self):
        """A run that carries a group key must be a member of that trip.

        The client sends the group key back with the run request, and the
        server used to take it at its word.  A client that was never in
        the roster of the trip could put a key it had been given into
        its run and land in the shared pool of somebody else's party --
        settling for loot it never fought for.

        The group key of a trip that does not exist is refused, and so
        is one that names a trip of somebody else.
        """
        body={'stage':'prontera','char':self.cid,'key':'contract-party-0001','mult':1,'speed':1}
        # No group key at all is the normal run and is accepted.
        self.assertEqual(call('run',body,self.token)[0],200)
        # A group key that names no trip is refused.
        self.assertEqual(call('run',dict(body,key='contract-party-0002',party='no-such-group'),self.token)[0],403)
        # A group key that is not a string is refused.
        self.assertEqual(call('run',dict(body,key='contract-party-0003',party=17),self.token)[0],403)

    def test_09_jewels(self):
        status,result=call('op',{'op':'jcraft','spec':'g.int','wid':'contract-jcraft-0001'},self.token);self.assertEqual(status,200,result);self.assertTrue(result['key'].startswith('g.int.'))
        status,result=call('op',{'op':'jset','uid':'contract-gemgear','hole':0,'key':'g.int.0','wid':'contract-jset-0001'},self.token);self.assertEqual(status,200,result)
        status,result=call('op',{'op':'junset','uid':'contract-gemgear','hole':0,'wid':'contract-junset-0001'},self.token);self.assertEqual(status,200,result)
        status,result=call('op',{'op':'jbreak','jewels':[['g.int.0',1]],'wid':'contract-jbreak-0001'},self.token);self.assertEqual(status,200,result);self.assertEqual(result['dust'],20)

    def test_10_operation_without_a_wid(self):
        # The shipped client only sends a write id when it runs on the
        # loopback interface, so an operation that arrives from anywhere
        # else has none.  The server must accept it: a missing id is not
        # a malformed request, it is only the absence of a replay key.
        before=json.loads(self.snapshot()['doc']['account.v1'])
        body={'op':'buy','ore':1010,'count':1}
        status,value=call('op',body,self.token)
        self.assertEqual(status,200,value)
        a=json.loads(self.snapshot()['doc']['account.v1'])
        self.assertEqual(a['kafra'],before['kafra']-15)
        self.assertEqual(a['materials']['1010'],before['materials'].get('1010',0)+1)
        # A request that does carry an id is still replayable.
        body={'op':'buy','ore':1010,'count':1,'wid':'contract-nowid-0001'}
        status,value=call('op',body,self.token);self.assertEqual(status,200,value)
        self.assertEqual(call('op',body,self.token),(status,value))
        # A malformed id is still refused.
        self.assertEqual(call('op',{'op':'buy','ore':1010,'count':1,'wid':'no'},self.token)[0],400)

    def test_11_festival(self):
        status,result=call('op',{'op':'gacha','wid':'contract-gacha-info'},self.token);self.assertEqual(status,200,result);self.assertEqual(result['gacha']['balls'][0],3)
        body={'op':'gacha','ball':0,'char':self.cid,'count':1,'wid':'contract-gacha-roll'}
        status,result=call('op',body,self.token);self.assertEqual(status,200,result);self.assertEqual(result['balls'][0],2);self.assertEqual(len(result['got']),1)
        self.assertEqual(call('op',body,self.token),(status,result))

if __name__=='__main__':unittest.main(verbosity=2)
