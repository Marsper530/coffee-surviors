"""Copy the fixtures and the contract suites into a running QA container.

The image never carries `var/`: the Dockerfile copies only the server,
the engine and the client, and `var/` holds generated fixtures that
live on the host.  A suite that reads one of them therefore fails in a
freshly built container -- and it fails in a way that looks like a
product defect, because the missing file only turns the expected
refusal into a different refusal.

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
}

# The suites that read a fixture, so they are copied along with it.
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
]


def compose(project,compose_file,service):
    """The compose command for one project, as a list."""
    cmd=['docker','compose','-p',project]
    if compose_file:
        cmd+=['-f',compose_file]
    return cmd+['exec','-T','-w','/app',service]


def copy_in(project,compose_file,service,source,destination):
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

    if missing:
        print(file=sys.stderr)
        print('missing fixtures:',file=sys.stderr)
        for fixture,producer in missing:
            print(f'  {fixture}  (produce it with: node {producer})',file=sys.stderr)
        return 1
    return 0


if __name__=='__main__':
    raise SystemExit(main())
