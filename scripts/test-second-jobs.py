"""Second-job integration contracts against disposable PostgreSQL accounts."""
import copy,json,os,secrets,subprocess,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
# These contracts write into the database they run against: they register
# accounts, settle runs and delete what they own.  They are meant to run
# inside a disposable deployment, never against the production one.  The
# guard runs before the modules it protects are imported, because a
# missing module would otherwise hide the refusal behind an ImportError.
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

# This suite runs against the deployment it is started in, so it takes
# no argument.  An argument would be read by `unittest` as the name of
# a test to run, which hides the mistake behind a run of a single
# failing test.  The guard refuses it instead.
_guard.base_url(__file__, accepts_base=False)
import qa_register
from importlib.util import spec_from_file_location,module_from_spec
spec=spec_from_file_location('contracts',Path(__file__).with_name('test-backend.py'));http=module_from_spec(spec);spec.loader.exec_module(http)
call=http.call
JOBS={'knight':'swordsman','crusader':'swordsman','wizard':'mage','sage':'mage','hunter':'archer','bard':'archer','priest':'acolyte','monk':'acolyte','assassin':'thief','rogue':'thief','blacksmith':'merchant','alchemist':'merchant','star_gladiator':'taekwon','soul_linker':'taekwon'}


_SERVER=[None]


def _server():
    """The server module, imported when it is first needed.

    It pulls in aiohttp, which the host does not have, so a module
    level import would fail there -- and the failure would hide the
    refusal of the production deployment behind a missing module.
    """
    if _SERVER[0] is None:
        from standalone import connect, native, password_hash
        _SERVER[0]=(connect, native, password_hash)
    return _SERVER[0]


def _jsonb():
    """The JSON type of the database driver, imported when it is needed.

    The driver is not installed on the host, so a module level import
    would fail there -- and the failure would hide the refusal of the
    production deployment behind a missing module.
    """
    from psycopg.types.json import Jsonb
    return Jsonb

class SecondJobs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.name='sjqa'+secrets.token_hex(4)
        with _server()[0]() as con:
            cls.original=copy.deepcopy(con.execute("SELECT doc FROM localro.accounts WHERE name='coffeeqa1202'").fetchone()['doc'])
            base=json.loads(cls.original['characters.v1'])[0]
            cls.chars=[]
            for index,(job,parent) in enumerate(JOBS.items()):
                c=copy.deepcopy(base);c.update(id='second-'+job,name='QA '+job,slot=index,job=parent,promotion=job,jobLevel=50,jobExp=0,talents={},equipped={},starterGiven=True,stagesCleared=['prt_castle'])
                c.pop('spec',None);c.pop('localSecondJob',None)
                if job=='crusader':c['talents']={'swordsman.0.sword_mastery':1}
                cls.chars.append(c)
            cls.original['characters.v1']=json.dumps(cls.chars)
            account=json.loads(cls.original['account.v1']);account['kafra']=1000;cls.original['account.v1']=json.dumps(account)
            cls.aid=con.execute('INSERT INTO localro.accounts(name,password_hash,doc) VALUES(%s,%s,%s) RETURNING id',(cls.name,_server()[2]('SecondQA1202!'),_jsonb()(cls.original))).fetchone()['id']
        status,cls.login=qa_register.login(call,{'name':cls.name,'password':'SecondQA1202!'});assert status==200,cls.login
        cls.token=cls.login['token']

    def snapshot(self):
        status,s=call('save',token=self.token);self.assertEqual(status,200,s);return s

    def write(self,s,doc,**extra):
        return call('save',{'doc':doc,'rev':s['rev'],'wid':'second-'+secrets.token_hex(12),**extra},self.token,'PUT')

    def test_01_fourteen_migrations_preserve_and_repeat(self):
        after=self.snapshot();chars=json.loads(after['doc']['characters.v1'])
        self.assertEqual(len(chars),14)
        for old,new in zip(self.chars,chars):
            self.assertEqual(new['job'],old['promotion']);self.assertEqual(new['jobLevel'],1);self.assertEqual(new['jobExp'],0)
            for key,value in old.items():
                if key not in ('job','promotion','jobLevel','jobExp'):self.assertEqual(new[key],value,key)
        self.assertEqual({k:v for k,v in self.original.items() if k!='characters.v1'},{k:v for k,v in after['doc'].items() if k!='characters.v1'})
        self.assertEqual(self.snapshot()['rev'],after['rev'])
        with _server()[0]() as con:
            rows=con.execute('SELECT before_doc FROM localro.migrations WHERE account=%s',(self.aid,)).fetchall()
            self.assertEqual(len(rows),1);self.assertEqual(rows[0]['before_doc'],self.original)

    def test_02_real_talent_and_specialization_persistence(self):
        s=self.snapshot();doc=copy.deepcopy(s['doc']);chars=json.loads(doc['characters.v1'])
        c=next(c for c in chars if c['job']=='wizard');c['spec']=0;c['talents']={'wizard.0.s1':1}
        doc['characters.v1']=json.dumps(chars);status,r=self.write(s,doc);self.assertEqual(status,200,r)
        status,r=qa_register.login(call,{'name':self.name,'password':'SecondQA1202!'});self.assertEqual(status,200,r)
        c=next(c for c in json.loads(r['doc']['characters.v1']) if c['job']=='wizard');self.assertEqual(c['spec'],0);self.assertEqual(c['talents'],{'wizard.0.s1':1})

    def test_03_forgery_stale_and_ownership(self):
        for mutation in ('job','points','branch','level','metadata','stale'):
            s=self.snapshot();doc=copy.deepcopy(s['doc']);chars=json.loads(doc['characters.v1']);c=next(c for c in chars if c['job']=='wizard')
            if mutation=='job':c['job']='knight'
            if mutation=='points':c['talents']['wizard.0.p0']=3
            if mutation=='branch':c['talents']={'wizard.1.s1':1}
            if mutation=='level':c['jobLevel']=50
            if mutation=='metadata':c['localSecondJob']['base']='thief'
            if mutation=='stale':c['job']='mage';c['promotion']='wizard'
            doc['characters.v1']=json.dumps(chars);status,_=self.write(s,doc);self.assertEqual(status,400,mutation);self.assertEqual(self.snapshot()['doc'],s['doc'])
        self.assertEqual(call('op',{'op':'secondSpecReset','char':'foreign','wid':'second-foreign-reset'},self.token)[0],400)
        self.assertEqual(call('save',{'rev':0,'doc':{},'wid':'second-unauth-save'},method='PUT')[0],401)

    def test_04_specialization_reset_atomic_and_idempotent(self):
        s=self.snapshot();body={'op':'secondSpecReset','char':'second-wizard','wid':'second-reset-once'}
        status,result=call('op',body,self.token);self.assertEqual(status,200,result)
        self.assertEqual(call('op',body,self.token),(status,result))
        self.assertEqual(call('op',body|{'char':'second-sage'},self.token)[0],409)
        after=self.snapshot();self.assertEqual(json.loads(after['doc']['account.v1'])['kafra'],json.loads(s['doc']['account.v1'])['kafra']-200)
        c=next(c for c in json.loads(after['doc']['characters.v1']) if c['job']=='wizard');self.assertNotIn('spec',c);self.assertEqual(c['talents'],{})

    def test_05_no_second_job_at_registration(self):
        self.assertEqual(call('register',{'name':'sjqa'+secrets.token_hex(4),'password':'SecondQA1202!','doc':self.snapshot()['doc']})[0],400)

    def test_06_castle_transition_and_stale_projection(self):
        # Prontera Castle is a story stage, so the run has to speak the story
        # protocol and the settlement has to carry the server-offered reward.
        # The projection is the original game's own settlement path.
        doc=copy.deepcopy(self.original);c=copy.deepcopy(next(c for c in self.chars if c['promotion']=='wizard'))
        c.pop('promotion');c['stagesCleared']=[];doc['characters.v1']=json.dumps([c])
        name='sjcastle'+secrets.token_hex(3)
        with _server()[0]() as con:
            aid=con.execute('INSERT INTO localro.accounts(name,password_hash,doc) VALUES(%s,%s,%s) RETURNING id',(name,_server()[2]('SecondQA1202!'),_jsonb()(doc))).fetchone()['id']
        status,s=qa_register.login(call,{'name':name,'password':'SecondQA1202!'});self.assertEqual(status,200,s);token=s['token']
        promoted=copy.deepcopy(doc);pending=copy.deepcopy(c);pending['promotion']='wizard';pending['stagesCleared']=['prt_castle'];promoted['characters.v1']=json.dumps([pending])
        migrated=_server()[1](promoted,{'op':'secondJobsMigrate'})['doc']
        body={'rev':s['rev'],'doc':migrated,'wid':'second-castle-gate'}
        self.assertEqual(call('save',body,token,'PUT')[0],400)
        self.assertEqual(call('save',body|{'run':self.login['id']},token,'PUT')[0],400)
        status,run=call('run',{'stage':'prt_castle','char':c['id'],'key':'second-castle-run','storyProtocol':1},token);self.assertEqual(status,200,run)
        projected=subprocess.run(['node',str(Path(__file__).with_name('test-story-rules.mjs')),'--project'],
            input=json.dumps(dict(doc=doc,char=c['id'],stage='prt_castle',offers=run['storyOffers'],promotion='wizard')),
            text=True,encoding='utf8',capture_output=True,timeout=30)
        self.assertEqual(projected.returncode,0,projected.stderr)
        settled=json.loads(projected.stdout)
        status,saved=call('save',body|{'doc':settled,'run':run['run']},token,'PUT');self.assertEqual(status,200,saved)
        self.assertEqual(len(saved['storyItems']),1)
        status,current=call('save',token=token);self.assertEqual(status,200)
        character=json.loads(current['doc']['characters.v1'])[0]
        self.assertEqual(character['job'],'wizard');self.assertEqual(character['jobLevel'],1);self.assertEqual(character['jobExp'],0)
        # A stale projection that keeps the settled reward is rejected by the
        # second-job validator, and dropping the granted reward is an
        # authority violation.  Both must leave the stored save untouched.
        stale=copy.deepcopy(current['doc']);chars=json.loads(stale['characters.v1']);chars[0]['job']='mage';stale['characters.v1']=json.dumps(chars)
        self.assertEqual(call('save',{'rev':current['rev'],'doc':stale,'wid':'second-stale-job'},token,'PUT')[0],400)
        dropped=copy.deepcopy(current['doc']);account=json.loads(dropped['account.v1']);account['inventory']=[i for i in account['inventory'] if i['uid']!=saved['storyItems'][0]['uid']];dropped['account.v1']=json.dumps(account)
        self.assertEqual(call('save',{'rev':current['rev'],'doc':dropped,'wid':'second-drop-reward'},token,'PUT')[0],403)
        with _server()[0]() as con:
            rows=con.execute('SELECT version,before_doc FROM localro.migrations WHERE account=%s',(aid,)).fetchall()
        self.assertTrue(any(r['before_doc']==doc for r in rows),rows)

    def test_07_a_rank_two_character_needs_the_proof_of_its_run(self):
        """The growth of a second-job character has to be paid for by a run.

        A character that has really turned its second job grows its job
        level and its job experience during a run.  The server checks
        that: the growth of a rank-2 character has to carry the proof of
        a run, exactly like the promotion to a second job does.

        Without the proof the save is refused with `bad`
        (`character.growth`), and the run is never marked as settled:
        the player loses the run they just played.  This is the shape of
        the reports that were still unexplained: the refused save left
        no row behind, and the run of the player stayed unsettled.

        The party runs are the same case: their loot is shared and each
        member claims their share, but the character that grew during
        the trip is saved with the proof of its run, exactly like the
        solo one.
        """
        # A character that has really turned its second job: the server
        # checks the talents of the second job when the character grows.
        # The shape is the one a player really has: the `promotion`
        # field is gone (the job itself is the rank-2 one) and the
        # second job is recorded in `localSecondJob`.
        with _server()[0]() as con:
            base=copy.deepcopy(con.execute("SELECT doc FROM localro.accounts WHERE name='coffeeqa1202'").fetchone()['doc'])
        character=json.loads(base['characters.v1'])[0]
        character.update(id='party-rank-two',name='QA Party',slot=0,job='assassin',
                         jobLevel=49,jobExp=11940,
                         localSecondJob={'version':1,'base':'thief','baseJobLevel':50,'baseJobExp':0},
                         talents={'thief.0.s1':1},equipped={},starterGiven=True,
                         stagesCleared=['prontera','sewer','sunken_story','sunken','byalan','payon',
                                        'payon_cave','prt_castle','geffen','goblin_camp','goblin_throne'])
        character.pop('promotion',None)
        base['characters.v1']=json.dumps([character])
        account=json.loads(base['account.v1']);account['kafra']=1000;base['account.v1']=json.dumps(account)
        name='partyqa'+secrets.token_hex(4)
        with _server()[0]() as con:
            aid=con.execute('INSERT INTO localro.accounts(name,password_hash,doc) VALUES(%s,%s,%s) RETURNING id',
                            (name,_server()[2]('PartyQA1202!'),_jsonb()(base))).fetchone()['id']
        status,s=call('login',{'name':name,'password':'PartyQA1202!'});self.assertEqual(status,200,s);token=s['token']

        # The member opens a party run.
        body={'stage':'sunken','char':character['id'],'key':'party-run-0001','mult':1,'speed':1,
              'sl':True,'sd':True,'vd':True,'party':'party-group-0001'}
        status,run=call('run',body,token);self.assertEqual(status,200,run)

        # The character grew during the trip.
        grown=copy.deepcopy(s['doc']);chars=json.loads(grown['characters.v1'])
        chars[0]['jobLevel']=49;chars[0]['jobExp']=11970
        grown['characters.v1']=json.dumps(chars)

        # The save of the grown character, without a proof of the run:
        # the server has to refuse it, because the growth of a rank-2
        # character has to be paid for by a run.
        status,refused=call('save',{'rev':s['rev'],'doc':grown,'wid':'party-no-proof'},token,'PUT')
        self.assertEqual(status,400,refused)
        self.assertEqual(refused.get('error'),'bad')
        # The refused save left no row behind, and the run of the player
        # stays unsettled: this is what a player sees as a lost run.
        with _server()[0]() as con:
            row=con.execute('SELECT result FROM localro.runs WHERE account=%s AND key=%s',(aid,'party-run-0001')).fetchone()
        self.assertIsNone(row['result'],'a refused save must leave the run unsettled')

        # With the proof of the run, the same save is accepted.
        status,saved=call('save',{'rev':s['rev'],'doc':grown,'wid':'party-with-proof','run':run['run']},token,'PUT')
        self.assertEqual(status,200,saved)
        with _server()[0]() as con:
            row=con.execute('SELECT result FROM localro.runs WHERE account=%s AND key=%s',(aid,'party-run-0001')).fetchone()
        self.assertIsNotNone(row['result'],'the run has to be marked as settled')
        # The cleanup: the account and everything that points at it.
        with _server()[0]() as con:
            for table in ('migrations','services','writes','names','runs','sessions'):
                con.execute(f'DELETE FROM localro.{table} WHERE account=%s',(aid,))
            con.execute('DELETE FROM localro.accounts WHERE id=%s',(aid,))

if __name__=='__main__':unittest.main(verbosity=2)
