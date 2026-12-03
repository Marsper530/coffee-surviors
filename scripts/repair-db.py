"""Verify or repair this project's database credentials without deleting its volume."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid
from urllib.parse import unquote,urlsplit

ROOT=Path(__file__).resolve().parents[1]
PROBE='''import os,sys,psycopg
try:
 with psycopg.connect(os.environ['DATABASE_URL'],connect_timeout=5) as con:
  con.execute('SELECT 1').fetchone()
 print('COFFEE_AUTH_OK')
except Exception as error:
 if getattr(error,'sqlstate',None)=='28P01' or 'password authentication failed' in str(error).lower():
  print('COFFEE_AUTH_PASSWORD');sys.exit(20)
 print('COFFEE_AUTH_OTHER');sys.exit(21)
'''
HEALTH='''import json,sys
from urllib.request import urlopen
try:
 with urlopen('http://127.0.0.1:8786/api/health',timeout=2) as response:result=json.load(response)
 if result.get('ok') is not True or result.get('database')!='PostgreSQL':sys.exit(1)
 print('COFFEE_WEB_HTTP_OK')
except Exception:sys.exit(1)
'''


class RecoveryError(Exception):pass


def execute(args,*,data=None,check=True,timeout=60):
    result=subprocess.run(args,cwd=ROOT,input=data,capture_output=True,text=True,encoding='utf8',timeout=timeout)
    if check and result.returncode:
        # Docker output may contain environment values. Never echo it here.
        raise RecoveryError('Command failed (exit %s); no credentials printed.'%result.returncode)
    return result


def probe(compose):
    result=execute(compose+['run','--rm','--no-deps','-T','--entrypoint','python','web','-c',PROBE],check=False)
    if result.returncode==0 and 'COFFEE_AUTH_OK' in result.stdout:return 'ok'
    if 'COFFEE_AUTH_PASSWORD' in result.stdout:return 'password'
    raise RecoveryError('Database probe failed for a reason other than password authentication; no password changed.')


def target_config(compose):
    config=json.loads(execute(compose+['config','--format','json']).stdout)
    services=config.get('services',{})
    db=services.get('db',{});web=services.get('web',{})
    db_env=db.get('environment',{});web_env=web.get('environment',{})
    uri=urlsplit(web_env.get('DATABASE_URL',''))
    password=db_env.get('POSTGRES_PASSWORD','')
    if (db_env.get('POSTGRES_USER')!='coffee' or db_env.get('POSTGRES_DB')!='coffee'
        or uri.hostname!='db' or uri.username!='coffee' or uri.path!='/coffee'
        or unquote(uri.password or '')!=password):
        raise RecoveryError('Unexpected database target/configuration; no password changed.')
    if not isinstance(password,str) or not 16<=len(password)<=1024 or any(c in password for c in '\r\n\0'):
        raise RecoveryError('Expected a strong, single-line project database password; no password changed.')
    return config,password


def startup(compose):
    # Build before probing: a fresh installation has no web image yet. Bring up
    # only the database until its persisted credentials have been verified.
    target_config(compose)
    print('STARTUP_BUILDING_CURRENT_WEB',flush=True)
    execute(compose+['build','web'],timeout=600)
    print('STARTUP_WAITING_FOR_DATABASE',flush=True)
    execute(compose+['up','-d','--wait','--wait-timeout','90','db'],timeout=120)
    return repair(compose,True,rebuild=False)


def repair(compose,apply=False,*,rebuild=True):
    config,password=target_config(compose)
    ids=execute(compose+['ps','-q','db']).stdout.split()
    if len(ids)!=1:raise RecoveryError('Start the existing db service first; no volume will be created or deleted by this tool.')
    container=json.loads(execute(['docker','inspect',ids[0]]).stdout)[0]
    labels=container.get('Config',{}).get('Labels',{})
    expected_volume=config.get('volumes',{}).get('coffee-data',{}).get('name')
    mounts=[m for m in container.get('Mounts',[]) if m.get('Destination')=='/var/lib/postgresql']
    if (labels.get('com.docker.compose.project')!=config['name'] or labels.get('com.docker.compose.service')!='db'
        or len(mounts)!=1 or mounts[0].get('Type')!='volume' or mounts[0].get('Name')!=expected_volume):
        raise RecoveryError('Existing database volume does not match this project; no password changed.')
    print('PROJECT_AND_EXISTING_VOLUME=VERIFIED',flush=True)
    state=probe(compose)
    print('CONFIGURED_DATABASE_AUTH='+('PASS' if state=='ok' else 'PASSWORD_MISMATCH'),flush=True)
    if not apply:
        if state!='ok':print('Run this tool with --repair to back up and synchronize credentials.',flush=True)
        return 0 if state=='ok' else 2
    if state=='password':
        psql=compose+['exec','-T','db','psql','-X','-U','coffee','-d','coffee','-v','ON_ERROR_STOP=1']
        old_hash=execute(psql+['-Atqc',"SELECT coalesce(rolpassword,'') FROM pg_authid WHERE rolname='coffee'"]).stdout.strip()
        if old_hash and not (old_hash.startswith('SCRAM-SHA-256$') or re.fullmatch(r'md5[0-9a-f]{32}',old_hash)):
            raise RecoveryError('Unexpected credential format; no password changed.')
        backup_dir=ROOT/'var'/'recovery'/uuid.uuid4().hex
        backup_dir.mkdir(parents=True)
        dump_path=backup_dir/'coffee-before.dump'
        with dump_path.open('xb') as stream:
            result=subprocess.run(compose+['exec','-T','db','pg_dump','-U','coffee','-d','coffee','-Fc'],cwd=ROOT,stdout=stream,stderr=subprocess.PIPE,timeout=120)
        if result.returncode or not dump_path.stat().st_size:
            raise RecoveryError('Database backup failed; no password changed.')
        receipt={'project':config['name'],'volume':expected_volume,'role':'coffee','before_verifier':old_hash,
                 'dump_sha256':hashlib.sha256(dump_path.read_bytes()).hexdigest()}
        with (backup_dir/'credential-before.json').open('x',encoding='utf8') as stream:json.dump(receipt,stream)
        print('PRIVATE_BACKUP='+str(backup_dir.relative_to(ROOT)),flush=True)
        try:
            # psql prompts read stdin; its password command encrypts before sending SQL.
            execute(psql+['-c',r'\password coffee'],data=password+'\n'+password+'\n')
            if probe(compose)!='ok':raise RecoveryError('Verification failed after synchronization.')
        except Exception:
            literal="'"+old_hash.replace("'","''")+"'" if old_hash else 'NULL'
            try:
                execute(psql+['-f','-'],data='ALTER ROLE coffee PASSWORD '+literal+';\n')
                restored=execute(psql+['-Atqc',"SELECT coalesce(rolpassword,'') FROM pg_authid WHERE rolname='coffee'"]).stdout.strip()
                if restored!=old_hash:raise RecoveryError('Credential rollback verification failed.')
            except Exception:
                raise RecoveryError('Synchronization failed; automatic credential rollback also failed. Keep the private backup; do not delete the volume.') from None
            raise RecoveryError('Synchronization failed; original credential was restored. Database rows were not changed.') from None
        print('DATABASE_CREDENTIAL_SYNC=PASS',flush=True)
    try:
        execute(compose+['up','-d','--no-deps',*(['--build'] if rebuild else []),'--force-recreate','--timeout','45','web'],timeout=300)
    except Exception:
        raise RecoveryError('Database authentication is valid, but the web rebuild/start failed. Keep .env and the private backup; inspect Start-Coffee output.') from None
    for _ in range(20):
        health=execute(compose+['exec','-T','web','python','-c',HEALTH],check=False,timeout=10)
        if health.returncode==0 and 'COFFEE_WEB_HTTP_OK' in health.stdout:break
        time.sleep(.5)
    else:
        raise RecoveryError('Database authentication is valid, but web HTTP health did not pass. Keep .env and the private backup; inspect web logs.')
    print('WEB_REBUILT_WITH_CURRENT_CONFIG=PASS',flush=True)
    print('WEB_HTTP_AND_DATABASE_HEALTH=PASS',flush=True)
    print('Existing database volume and player records were retained.',flush=True)
    return 0


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--repair',action='store_true',help='Back up, synchronize a proven password mismatch, and recreate web')
    mode.add_argument('--startup',action='store_true',help='Build current web, start db, automatically repair proven credential mismatches, and verify web health')
    parser.add_argument('-f','--file',action='append',default=[])
    parser.add_argument('-p','--project-name')
    args=parser.parse_args()
    compose=['docker','compose']
    for filename in args.file:compose+=['-f',filename]
    if args.project_name:compose+=['-p',args.project_name]
    try:return startup(compose) if args.startup else repair(compose,args.repair)
    except (RecoveryError,subprocess.TimeoutExpired,FileNotFoundError,json.JSONDecodeError):
        error=sys.exc_info()[1]
        print('RECOVERY_FAILED: '+str(error) if isinstance(error,RecoveryError) else 'RECOVERY_FAILED: command unavailable, invalid configuration, or timeout; no secrets printed.',file=sys.stderr)
        return 1


if __name__=='__main__':raise SystemExit(main())
