"""Real loopback HTTP + Docker PostgreSQL imports. Disposable accounts only."""
import concurrent.futures,copy,hashlib,hmac,importlib.util,json,os,secrets,subprocess,sys,threading,unittest
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
# This suite imports accounts into the database of the deployment it runs
# against, twice over: once over HTTP and once through `docker compose
# exec`.  Both have to be a throwaway stack, so the guard comes first: it
# has to refuse the production deployment before anything else is
# imported, because a missing module would otherwise hide the refusal.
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
_guard.require_isolated_compose()
from transfer_archive import parse_archive,ArchiveError
spec=importlib.util.spec_from_file_location('transfer_ui',ROOT/'scripts/transfer-ui.py');ui=importlib.util.module_from_spec(spec);spec.loader.exec_module(ui)

def dbdoc(name):
    code="from standalone import connect;import json;row=connect().execute('SELECT doc FROM localro.accounts WHERE name=%s',("+repr(name)+",)).fetchone();print(json.dumps(row['doc'] if row else None))"
    return json.loads(subprocess.check_output(['docker','compose','exec','-T','web','python','-c',code],cwd=ROOT,text=True,encoding='utf8'))

class Transfers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=ui.TransferServer();threading.Thread(target=cls.server.serve_forever,daemon=True).start();cls.base=cls.server.origin
        cls.doc={k:v for k,v in dbdoc('coffeeqa1202').items() if not k.startswith('run.')}
        cls.archive={'format':'coffee-ro-save','version':1,'name':'transferqa','source':{'origin':'https://www.ro-survivors.com','build':'7e733d390'},'doc':cls.doc,'token':'MUST_NOT_BACKUP','recovery':'MUST_NOT_BACKUP'}
        cls.archive['sha256']=hashlib.sha256(json.dumps(cls.doc,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
    @classmethod
    def tearDownClass(cls):cls.server.shutdown();cls.server.server_close()
    def call(self,path,body,headers=None):
        h={'Content-Type':'application/json','Origin':self.base,'X-Transfer-Key':self.server.key};h.update(headers or {})
        request=Request(self.base+path,data=json.dumps(body).encode(),headers=h)
        try:
            with urlopen(request,timeout=40) as r:return r.status,json.load(r)
        except HTTPError as e:
            with e:return e.code,json.load(e)
    def intent(self):return {'archive':self.archive,'name':'tr'+secrets.token_hex(5),'password':'TransferQA1202!','wid':'transfer-'+secrets.token_hex(12)}

    def test_01_preview_and_private_backup_sanitization(self):
        status,result=self.call('/preview',{'archive':self.archive});self.assertEqual(status,200,result);self.assertEqual(result['summary']['count'],1)
        clean,_=parse_archive(self.archive);self.assertNotIn('token',clean);self.assertNotIn('recovery',clean)
        for kind in ('checksum','duplicate','unsupported','nonfinite','format'):
            bad=copy.deepcopy(self.archive)
            if kind=='checksum':bad['sha256']='0'*64
            if kind=='duplicate':bad.pop('sha256');chars=json.loads(bad['doc']['characters.v1']);bad['doc']['characters.v1']=json.dumps(chars*2)
            if kind=='unsupported':bad.pop('sha256');chars=json.loads(bad['doc']['characters.v1']);chars[0]['job']='unknown_job';bad['doc']['characters.v1']=json.dumps(chars)
            if kind=='nonfinite':bad.pop('sha256');bad['doc']['extra.v1']='{"value":NaN}'
            if kind=='format':bad['version']=99
            self.assertEqual(self.call('/preview',{'archive':bad})[0],400,kind)

    def test_02_import_login_and_exact_document_roundtrip(self):
        body=self.intent();status,result=self.call('/import',body);self.assertEqual(status,200,result);self.assertFalse(result['again']);self.assertEqual(dbdoc(body['name']),self.doc)
        req=Request(ui.game_url()+'api/login',data=json.dumps({'name':body['name'],'password':body['password']}).encode(),headers={'Content-Type':'application/json'})
        with urlopen(req) as r:login=json.load(r)
        self.assertEqual(login['doc'],self.doc)
        req=Request(ui.game_url()+'api/save',headers={'x-session':login['token']})
        with urlopen(req) as r:self.assertEqual(json.load(r)['doc'],self.doc)
        clean,_=parse_archive(self.archive);raw=json.dumps(clean,ensure_ascii=False,indent=2).encode();path=ROOT/'var/transfers'/(hashlib.sha256(raw).hexdigest()+'.json')
        self.assertEqual(path.read_bytes(),raw);self.assertNotIn(b'MUST_NOT_BACKUP',raw);self.assertNotIn(body['password'].encode(),raw)

    def test_03_replay_changed_intent_and_existing_account(self):
        body=self.intent();self.assertEqual(self.call('/import',body)[0],200)
        status,result=self.call('/import',body);self.assertEqual(status,200,result);self.assertTrue(result['again'])
        self.assertEqual(self.call('/import',body|{'password':'ChangedQA1202!'})[0],400)
        self.assertEqual(self.call('/import',body|{'name':body['name'].upper(),'wid':'different-operation'})[0],400)
        self.assertEqual(dbdoc(body['name']),self.doc)

    def test_04_concurrent_replay_single_commit(self):
        body=self.intent()
        with concurrent.futures.ThreadPoolExecutor(2) as pool:results=list(pool.map(lambda _:self.call('/import',body),range(2)))
        self.assertEqual([s for s,r in results],[200,200],results);self.assertEqual(sorted(r['again'] for s,r in results),[False,True]);self.assertEqual(dbdoc(body['name']),self.doc)

    def test_05_concurrent_distinct_intents_no_overwrite(self):
        body=self.intent();other=body|{'wid':'different-'+secrets.token_hex(8)}
        with concurrent.futures.ThreadPoolExecutor(2) as pool:results=list(pool.map(lambda b:self.call('/import',b),[body,other]))
        self.assertEqual(sorted(s for s,r in results),[200,400],results);self.assertEqual(dbdoc(body['name']),self.doc)

    def test_06_local_authorization_and_bad_credentials(self):
        body=self.intent()
        self.assertEqual(self.call('/import',body,{'X-Transfer-Key':'wrong'})[0],403)
        self.assertEqual(self.call('/import',body,{'Origin':'https://example.invalid'})[0],403)
        self.assertEqual(self.call('/preview',{'archive':self.archive},{'Host':'attacker.invalid'})[0],403)
        self.assertEqual(self.call('/import',body|{'password':'short'})[0],400)
        self.assertIsNone(dbdoc(body['name']))
        response=urlopen(self.base+'/');self.assertIn("frame-ancestors 'none'",response.headers['Content-Security-Policy']);response.close()

if __name__=='__main__':unittest.main(verbosity=2)
