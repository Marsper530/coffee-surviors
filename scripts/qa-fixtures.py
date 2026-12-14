"""Copy the fixtures and the contract suites into a running QA container.

The image never carries `var/`: the Dockerfile copies only the server,
the engine and the client, and `var/` holds generated fixtures that
live on the host.  A suite that reads one of them therefore fails in a
freshly built container -- and it fails in a way that looks like a
product defect, because the missing file only turns the expected
refusal into a different refusal.

The suites also need a fixture *account*.  `test-second-jobs.py` and
`test-backend.py` copy their state from the account `coffeeqa1202`,
which lives in the database of the deployment they run against.  In the
production database that account is one of many; in a disposable QA
volume it does not exist at all, and the suites fail with a
`TypeError` that says nothing about the product.  The account is
therefore seeded from `scripts/fixtures/qa-account-coffeeqa1202.json`,
a copy taken from the production database.

`test-starter-entry.py` is the sharpest example.  Its fourth case
checks that a half-deployed server refuses a settlement.  It runs the
previous rules through `var/starter-compat-bridge.mjs`; when that file
is absent the bridge cannot start, the engine says `native` instead of
answering, and the case reports `400 != 503` -- a refusal that has
nothing to do with the rule it means to test.

This copies the fixtures the suites read, and the suites themselves,
so a run either has what it needs or fails on the suite's own terms.
The fixtures are regenerated from the client by
`scripts/test-starter-rules.mjs` and its siblings, so they are copied
from the host rather than invented here.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

# The fixtures each suite reads, and the suite that produces them.
FIXTURES={
    'var/starter-projections.json':'scripts/test-starter-rules.mjs',
    'var/starter-compat-bridge.mjs':'scripts/test-starter-rules.mjs',
    'var/starter-compat-engine.mjs':'scripts/test-starter-rules.mjs',
    'var/authority-fixtures.json':'scripts/test-authority-rules.mjs',
    'var/story-fixtures.json':'scripts/test-story-rules.mjs',
    # The story suite writes this engine only when it is *not* asked to
    # project a single settlement.  `test-second-jobs.py` calls it with
    # `--project`, which reads the engine instead of writing it: without
    # the file the projection dies with ERR_MODULE_NOT_FOUND, and the
    # castle case reports a module error where it means to report a
    # settlement.  It is the same missing-fixture trap as the starter
    # bridge above.
    'var/story-test-engine.mjs':'scripts/test-story-rules.mjs',
    'var/equipment-fixtures.json':'scripts/test-equipment-rules.mjs',
    # The Gearscore a tier-3 stage asks for.  `test-loot.py` and
    # `test-loot-timer.py` run in a tier-3 stage, and a character with
    # no gear cannot enter one -- so they need the stage's own Relics,
    # which the generator rolls with the engine's own affix rule.
    'scripts/fixtures/qa-gs-geffen.json':'scripts/gen-gs-fixture.mjs',
    # The account fixture itself: `test-run-gate.py` reads it to get a
    # character with no gear, so its Gearscore is 0 and a tier-3 stage
    # refuses the run.  Without the file the suite fails on the missing
    # module instead of on the refusal it means to check.
    'scripts/fixtures/qa-account-coffeeqa1202.json':'scripts/fixtures/qa-account-coffeeqa1202.json',
}

# The suites that read a fixture, so they are copied along with it.
#
# Every suite listed here has to run *inside* the container: it opens the
# database of the deployment directly.  A suite that needs a websocket
# client (`websocket-client`) does not belong in this list, because the
# image does not install it -- `requirements.txt` carries the server's
# own dependencies only.  The websocket suites run on the host against
# the published port of the QA stack instead.
SUITES=[
    'scripts/test-starter-entry.py',
    'scripts/test-authority.py',
    'scripts/test-story.py',
    'scripts/test-equipment-http.py',
    'scripts/test-large-import-login.py',
    'scripts/test-loot.py',
    'scripts/test-pets.py',
    'scripts/test-native-pipe.py',
    'scripts/test-second-jobs.py',
    'scripts/test-second-job-rules.mjs',
    'scripts/test-story-rules.mjs',
    # `test-second-jobs.py` imports the HTTP helper from `test-backend.py`
    # by path, so that file is a dependency of the suite rather than a
    # suite of its own.  Without it the suite cannot even be imported.
    'scripts/test-backend.py',
    'scripts/qa_register.py',
    # The helper that puts the tier-3 Relics on the character of a
    # suite, in the database of the deployment it runs against.
    'scripts/qa_gs.py',
    # Every suite that writes into the database loads the guard before it
    # imports anything else, so the guard has to be next to it in the
    # container.  Without this file the suites fail on the missing
    # module instead of refusing the production deployment.
    'scripts/qa-guard.py',
]


# The account the suites copy their state from.  It has to exist in the
# database they run against, or they fail before they test anything.
FIXTURE_ACCOUNT='coffeeqa1202'
ACCOUNT_FIXTURE='scripts/fixtures/qa-account-coffeeqa1202.json'


def seed_account(project,compose_file,service):
    """Put the fixture account into the database of the deployment."""
    path=ROOT/ACCOUNT_FIXTURE
    if not path.exists():
        print(f'FAILED  {ACCOUNT_FIXTURE} is missing',file=sys.stderr)
        return 1
    fixture=json.loads(path.read_text('utf8'))
    doc=json.dumps(fixture['doc'],ensure_ascii=False)
    password_hash=fixture['password_hash'].replace("'","''")
    # The rows that point at the account go first: the foreign keys
    # refuse the delete of the account while they are there, and the
    # account is recreated with a new id on every seed.
    sql=("DELETE FROM localro.migrations WHERE account IN "
         "(SELECT id FROM localro.accounts WHERE name='%s');\n"
         "DELETE FROM localro.services WHERE account IN "
         "(SELECT id FROM localro.accounts WHERE name='%s');\n"
         "DELETE FROM localro.writes WHERE account IN "
         "(SELECT id FROM localro.accounts WHERE name='%s');\n"
         "DELETE FROM localro.names WHERE account IN "
         "(SELECT id FROM localro.accounts WHERE name='%s');\n"
         "DELETE FROM localro.runs WHERE account IN "
         "(SELECT id FROM localro.accounts WHERE name='%s');\n"
         "DELETE FROM localro.sessions WHERE account IN "
         "(SELECT id FROM localro.accounts WHERE name='%s');\n"
         "DELETE FROM localro.accounts WHERE name='%s';\n"
         "INSERT INTO localro.accounts(name,password_hash,doc) "
         "VALUES('%s','%s',$body$%s$body$::jsonb);\n"
         %(FIXTURE_ACCOUNT,FIXTURE_ACCOUNT,FIXTURE_ACCOUNT,FIXTURE_ACCOUNT,
           FIXTURE_ACCOUNT,FIXTURE_ACCOUNT,FIXTURE_ACCOUNT,
           FIXTURE_ACCOUNT,password_hash,doc))
    # The statement goes in over stdin: the document's own quotes cannot
    # break the command line.
    result=subprocess.run(compose(project,compose_file,'db',workdir=None)
                          +['psql','-U','coffee','-d','coffee','-f','-'],
                          input=sql,capture_output=True,text=True)
    if result.returncode:
        print(f'FAILED  could not seed {FIXTURE_ACCOUNT}: '
              f'{(result.stderr or result.stdout).strip()}',file=sys.stderr)
        return 1
    print(f'seeded: {FIXTURE_ACCOUNT}')
    return 0


def compose(project,compose_file,service,workdir='/app'):
    """The compose command for one project, as a list.

    The work directory is set only for the services that have one: the
    database container has no `/app`, so `chdir` to it fails and the
    command never starts.
    """
    cmd=['docker','compose','-p',project]
    if compose_file:
        cmd+=['-f',compose_file]
    cmd+=['exec','-T']
    if workdir:
        cmd+=['-w',workdir]
    return cmd+[service]


def copy_in(project,compose_file,service,source,destination):
    # `docker cp` refuses a destination whose directory does not exist, and
    # the image carries no `scripts/fixtures/` at all: the fixtures are
    # generated on the host and copied in.
    parent=os.path.dirname(destination)
    if parent:
        made=subprocess.run(compose(project,compose_file,service)
                            +['mkdir','-p',parent],capture_output=True,text=True)
        if made.returncode:
            return False,'could not create %s: %s' % (parent,(made.stderr or made.stdout).strip())
    cmd=['docker','compose','-p',project]
    if compose_file:
        cmd+=['-f',compose_file]
    cmd+=['cp',str(source),f'{service}:{destination}']
    result=subprocess.run(cmd,capture_output=True,text=True)
    if result.returncode:
        return False,(result.stderr or result.stdout).strip()
    return True,''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project',default='coffee-survivors-qa')
    parser.add_argument('--compose-file',default='compose.qa.yaml')
    parser.add_argument('--service',default='web')
    parser.add_argument('--check',action='store_true',
                        help='report what is missing without copying anything')
    args=parser.parse_args()

    # The image has no `var/` at all, so the directory has to exist
    # before a file can be copied into it.
    if not args.check:
        made=subprocess.run(compose(args.project,args.compose_file,args.service)
                            +['mkdir','-p','/app/var'],capture_output=True,text=True)
        if made.returncode:
            print(f'FAILED  could not create /app/var: {(made.stderr or made.stdout).strip()}',file=sys.stderr)
            return 1

    missing=[]
    for fixture,producer in FIXTURES.items():
        path=ROOT/fixture
        if not path.exists():
            missing.append((fixture,producer))
            continue
        if args.check:
            print(f'present: {fixture}')
            continue
        ok,error=copy_in(args.project,args.compose_file,args.service,path,f'/app/{fixture}')
        if not ok:
            print(f'FAILED  {fixture}: {error}',file=sys.stderr)
            return 1
        print(f'copied: {fixture}')

    if args.check:
        print(f'present: {ACCOUNT_FIXTURE}')

    for suite in SUITES:
        path=ROOT/suite
        if not path.exists():
            continue
        if args.check:
            print(f'present: {suite}')
            continue
        ok,error=copy_in(args.project,args.compose_file,args.service,path,f'/app/{suite}')
        if not ok:
            print(f'FAILED  {suite}: {error}',file=sys.stderr)
            return 1
        print(f'copied: {suite}')

    if not args.check:
        # The account goes in after the files: the suites need both.
        if seed_account(args.project,args.compose_file,args.service):
            return 1

    if missing:
        print(file=sys.stderr)
        print('missing fixtures:',file=sys.stderr)
        for fixture,producer in missing:
            print(f'  {fixture}  (produce it with: node {producer})',file=sys.stderr)
        return 1
    return 0


if __name__=='__main__':
    raise SystemExit(main())
