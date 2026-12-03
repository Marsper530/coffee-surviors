"""Real PostgreSQL credential recovery tests; creates/removes only random QA projects."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import re
import secrets
import subprocess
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
            'db':dict(image='postgres:18',environment=dict(POSTGRES_USER='coffee',POSTGRES_DB='coffee',POSTGRES_PASSWORD=password),volumes=['coffee-data:/var/lib/postgresql']),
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

    def test_healthy_check_is_read_only(self):
        self.assertEqual(self.quiet_repair(False),0)
        self.assertEqual(self.sql("SELECT rolpassword FROM pg_authid WHERE rolname='coffee'"),self.old_hash)
        self.assertEqual(self.run_command(self.compose+['ps','-q','web']),'')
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
