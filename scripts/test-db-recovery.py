"""Real PostgreSQL credential recovery tests; creates/removes only random QA projects."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('repair_db',ROOT/'scripts/repair-db.py')
tool=importlib.util.module_from_spec(spec);spec.loader.exec_module(tool)


class Recovery(unittest.TestCase):
    def setUp(self):
        self.project='coffee-recovery-qa-'+secrets.token_hex(6)
        self.folder=ROOT/'var'/self.project;self.folder.mkdir(parents=True)
        self.file=self.folder/'compose.json'
        self.old=secrets.token_hex(32);self.new=secrets.token_hex(32)
        self.compose=['docker','compose','-f',str(self.file),'-p',self.project]
        self.configure(self.old)
        if self._testMethodName=='test_first_start_builds_and_initializes_database':
            self.volume=self.project+'_coffee-data'
            self.addCleanup(self.cleanup)
            return
        self.run_command(self.compose+['up','-d','db'])
        self.volume=self.inspect_volume()
        self.addCleanup(self.cleanup)
        import time
        for _ in range(40):
            final_process=subprocess.run(self.compose+['exec','-T','db','cat','/proc/1/comm'],capture_output=True)
            result=subprocess.run(self.compose+['exec','-T','db','pg_isready','-U','coffee','-d','coffee'],capture_output=True)
            if final_process.stdout.strip()==b'postgres' and result.returncode==0:break
            time.sleep(.5)
        else:self.fail('Isolated PostgreSQL did not start')
        self.sql("CREATE TABLE recovery_sentinel(id integer PRIMARY KEY, amount bigint NOT NULL); INSERT INTO recovery_sentinel VALUES(1,1234567)")
        self.old_hash=self.sql("SELECT rolpassword FROM pg_authid WHERE rolname='coffee'")

    def configure(self,password):
        config=dict(name=self.project,services={
            'db':dict(image='postgres:18',environment=dict(POSTGRES_USER='coffee',POSTGRES_DB='coffee',POSTGRES_PASSWORD=password),volumes=['coffee-data:/var/lib/postgresql'],
                      healthcheck=dict(test=['CMD-SHELL','pg_isready -h 127.0.0.1 -U coffee -d coffee'],interval='1s',timeout='3s',retries=40)),
            'web':dict(image='coffee-survivors-web:latest',environment=dict(DATABASE_URL='postgresql://coffee:'+password+'@db:5432/coffee'))},volumes={'coffee-data':{}})
        self.file.write_text(json.dumps(config),'utf8')

    def run_command(self,args,data=None):
        result=subprocess.run(args,input=data,capture_output=True,cwd=ROOT,timeout=120)
        self.assertEqual(result.returncode,0,'Isolated command failed (output hidden to protect credentials)')
        return result.stdout.decode('utf8').strip()

    def sql(self,statement,database='coffee'):
        return self.run_command(self.compose+['exec','-T','db','psql','-X','-U','coffee','-d',database,'-Atqc',statement])

    def inspect_volume(self):
        cid=self.run_command(self.compose+['ps','-q','db'])
        info=json.loads(self.run_command(['docker','inspect',cid]))[0]
        return next(m['Name'] for m in info['Mounts'] if m['Destination']=='/var/lib/postgresql')

    def assert_preserved(self):
        self.assertEqual(self.sql('SELECT amount FROM recovery_sentinel WHERE id=1'),'1234567')
        self.assertEqual(self.inspect_volume(),self.volume)

    def quiet_repair(self,apply):
        output=io.StringIO()
        try:
            with contextlib.redirect_stdout(output),contextlib.redirect_stderr(output):return tool.repair(self.compose,apply)
        finally:
            self.assertNotIn(self.old,output.getvalue());self.assertNotIn(self.new,output.getvalue())

    def cleanup(self):
        self.assertRegex(self.project,r'^coffee-recovery-qa-[0-9a-f]{12}$')
        self.assertTrue(self.volume.startswith(self.project+'_'))
        self.run_command(self.compose+['down','-v','--remove-orphans'])
        if getattr(self,'image',None):
            self.assertRegex(self.image,r'^coffee-recovery-qa-[0-9a-f]{12}-web:qa$')
            exists=subprocess.run(['docker','image','inspect',self.image],capture_output=True)
            if exists.returncode==0:self.run_command(['docker','image','rm',self.image])

    def test_healthy_check_is_read_only(self):
        self.assertEqual(self.quiet_repair(False),0)
        self.assertEqual(self.sql("SELECT rolpassword FROM pg_authid WHERE rolname='coffee'"),self.old_hash)
        self.assertEqual(self.run_command(self.compose+['ps','-q','web']),'')
        self.assert_preserved()

    def test_windows_startup_automatically_recovers_existing_database(self):
        self.configure(self.new)
        self.enable_current_build()
        shim=self.folder/'bin';shim.mkdir()
        (shim/'py.cmd').write_text('@echo off\n"%COFFEE_QA_PYTHON%" -X utf8 "%~4" %5 %6\n','ascii')
        env=dict(os.environ,COMPOSE_FILE=str(self.file),COMPOSE_PROJECT_NAME=self.project,
                 COFFEE_QA_PYTHON=sys.executable,PATH=str(shim)+os.pathsep+os.environ['PATH'])
        env_path=ROOT/'.env';env_before=env_path.read_bytes() if env_path.exists() else None
        # This test never creates or replaces the real project's environment.
        self.assertIsNotNone(env_before,'Use the existing workspace environment; do not create a real .env in this test')
        def start():
            result=subprocess.run(['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',str(ROOT/'Start-Coffee.ps1')],
                                  cwd=ROOT,env=env,capture_output=True,text=True,encoding='utf8',errors='replace',timeout=300)
            self.assertNotIn(self.old,result.stdout+result.stderr);self.assertNotIn(self.new,result.stdout+result.stderr)
            self.assertEqual(result.returncode,0,'Real Windows startup failed; output hidden to protect credentials')
            self.assertEqual(env_path.read_bytes(),env_before)
        start();self.assertEqual(tool.probe(self.compose),'ok');self.assert_preserved()
        after_hash=self.sql("SELECT rolpassword FROM pg_authid WHERE rolname='coffee'")
        self.assertNotEqual(after_hash,self.old_hash)
        def receipts():
            return [p for p in (ROOT/'var/recovery').glob('*/credential-before.json') if json.loads(p.read_text('utf8'))['project']==self.project]
        self.assertEqual(len(receipts()),1)
        start();self.assertEqual(tool.probe(self.compose),'ok');self.assert_preserved()
        self.assertEqual(self.sql("SELECT rolpassword FROM pg_authid WHERE rolname='coffee'"),after_hash)
        self.assertEqual(len(receipts()),1,'Healthy repeated startup must not rotate credentials or create a second repair backup')
        # Exercise the rebuilt service through its real account/save lifecycle.
        client='''import json,secrets
from urllib.request import Request,urlopen
def call(path,body=None,token=None,method=None):
 headers={'Content-Type':'application/json'}
 if token:headers['x-session']=token
 req=Request('http://127.0.0.1:8786/api/'+path,data=None if body is None else json.dumps(body).encode(),headers=headers,method=method)
 with urlopen(req,timeout=30) as response:return json.load(response)
name='startup'+secrets.token_hex(4);password=secrets.token_hex(16)
call('register',dict(name=name,password=password,doc={}))
logged=call('login',dict(name=name,password=password));token=logged['token']
before=call('save',token=token);doc=dict(before['doc']);doc['run.v1.startup-qa']=json.dumps({'saved':True})
saved=call('save',dict(rev=before['rev'],doc=doc,wid='startup-'+secrets.token_hex(12)),token,'PUT')
assert saved['rev']==before['rev']+1
call('logout',{},token)
again=call('login',dict(name=name,password=password));latest=call('save',token=again['token'])
assert latest['doc']==doc and latest['rev']==saved['rev']
print('STARTUP_ACCOUNT_SAVE_RECONNECT=PASS')
'''
        self.assertIn('STARTUP_ACCOUNT_SAVE_RECONNECT=PASS',self.run_command(self.compose+['exec','-T','web','python','-c',client]))

    def enable_current_build(self):
        config=json.loads(self.file.read_text('utf8'))
        self.image=self.project+'-web:qa'
        config['services']['web'].update(image=self.image,build={'context':str(ROOT)})
        self.file.write_text(json.dumps(config),'utf8')

    def test_first_start_builds_and_initializes_database(self):
        self.enable_current_build()
        output=io.StringIO()
        with contextlib.redirect_stdout(output):self.assertEqual(tool.startup(self.compose),0)
        self.assertNotIn(self.old,output.getvalue())
        self.assertEqual(self.inspect_volume(),self.volume)
        self.assertEqual(self.sql('SELECT count(*) FROM localro.accounts'),'0')
        self.assertEqual(tool.probe(self.compose),'ok')

    def test_non_password_failure_does_not_change_credentials(self):
        self.configure(self.new)
        with patch.object(tool,'probe',side_effect=tool.RecoveryError('Database probe failed for a reason other than password authentication')):
            with self.assertRaisesRegex(tool.RecoveryError,'other than password'):self.quiet_repair(True)
        self.assertEqual(self.sql("SELECT rolpassword FROM pg_authid WHERE rolname='coffee'"),self.old_hash)
        self.assert_preserved()

    def test_password_mismatch_repair_backup_restore_and_web_connect(self):
        self.configure(self.new)
        self.assertEqual(self.quiet_repair(False),2)
        self.assertEqual(self.sql("SELECT rolpassword FROM pg_authid WHERE rolname='coffee'"),self.old_hash)
        self.assertEqual(self.quiet_repair(True),0)
        self.assertEqual(tool.probe(self.compose),'ok');self.assert_preserved()
        receipts=[]
        for filename in (ROOT/'var/recovery').glob('*/credential-before.json'):
            if json.loads(filename.read_text('utf8'))['project']==self.project:receipts.append(filename)
        self.assertEqual(len(receipts),1)
        dump=receipts[0].with_name('coffee-before.dump').read_bytes()
        self.sql('CREATE DATABASE recovery_restore')
        self.run_command(self.compose+['exec','-T','db','pg_restore','-U','coffee','-d','recovery_restore'],dump)
        self.assertEqual(self.sql('SELECT amount FROM recovery_sentinel WHERE id=1','recovery_restore'),'1234567')
        self.run_command(self.compose+['exec','-T','web','python','-c',"from standalone import connect;c=connect();c.close()"])

    def test_failed_backup_does_not_change_password(self):
        self.configure(self.new)
        original_run=subprocess.run
        def fail_dump(args,**kwargs):
            if 'pg_dump' in args:return subprocess.CompletedProcess(args,1,stderr=b'Injected backup failure')
            return original_run(args,**kwargs)
        with patch.object(tool.subprocess,'run',side_effect=fail_dump):
            with self.assertRaisesRegex(tool.RecoveryError,'backup failed'):self.quiet_repair(True)
        self.assertEqual(self.sql("SELECT rolpassword FROM pg_authid WHERE rolname='coffee'"),self.old_hash)
        self.assert_preserved()

    def test_failed_post_change_verification_restores_original_credential(self):
        self.configure(self.new)
        original_probe=tool.probe;calls=0
        def fail_verification(compose):
            nonlocal calls
            calls+=1
            return 'password' if calls==2 else original_probe(compose)
        with patch.object(tool,'probe',side_effect=fail_verification):
            with self.assertRaisesRegex(tool.RecoveryError,'original credential was restored'):self.quiet_repair(True)
        self.assertEqual(self.sql("SELECT rolpassword FROM pg_authid WHERE rolname='coffee'"),self.old_hash)
        self.assert_preserved()

    def test_web_start_failure_is_not_reported_as_complete(self):
        self.configure(self.new)
        config=json.loads(self.file.read_text('utf8'))
        config['services']['web']['command']=['python','-c','raise SystemExit(1)']
        self.file.write_text(json.dumps(config),'utf8')
        with self.assertRaisesRegex(tool.RecoveryError,'web HTTP health did not pass'):self.quiet_repair(True)
        self.assertEqual(tool.probe(self.compose),'ok');self.assert_preserved()


if __name__=='__main__':unittest.main(verbosity=2,failfast=True)
