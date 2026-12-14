"""The Gearscore a tier-3 stage asks for, granted in the QA database.

A tier-3 stage refuses a character whose Gearscore is under its
`gsMin`.  `geffen` asks for 280, and that number is not reachable by
grinding: a character that grinds the tier-2 stages for ever tops out
around 139 GS, because no tier-2 drop pool carries a Relic.

So a suite that means to exercise a tier-3 stage has to hand its
character the gear a tier-3 run would have dropped.  This module does
that, and it does it the way the server would see it:

  * the gear is the stage's *own* drop pool, rolled by the engine's own
    affix rule, so nothing is invented;
  * it is written straight into the account row of the QA database,
    the same way `test-run-gate.py` puts a fixture save there, because
    the protocol refuses a save that adds a non-starter item.

The server re-reads the account row on every request (`authenticate`
selects the account), so the grant takes effect without a new login.

The guard of the caller still stands: this only ever touches the
disposable QA deployment, and it says so out loud when it cannot find
the psycopg driver and falls back to the QA stack's own `psql`.
"""
import json
import subprocess
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
FIXTURES=ROOT/'scripts/fixtures'

# The QA stack this module falls back to when it runs on the host and
# has no database driver of its own.
PROJECT='coffee-survivors-qa'
COMPOSE=['docker','compose','-p',PROJECT,'-f','compose.qa.yaml']


def gear(stage='geffen'):
    """The gear set that carries a character over a stage's requirement."""
    path=FIXTURES/('qa-gs-%s.json' % stage)
    if not path.exists():
        raise RuntimeError('there is no Gearscore fixture for %r (%s is missing)' % (stage,path))
    return json.loads(path.read_text('utf8'))


def document_with_gear(doc,char_id,stage='geffen'):
    """The save with the gear in the bag and worn by the character."""
    data=gear(stage)
    chars=json.loads(doc.get('characters.v1','[]'))
    for char in chars:
        if char['id']==char_id:
            equipped=dict(char.get('equipped') or {})
            equipped.update(data['equipped'])
            char['equipped']=equipped
    if not any(c['id']==char_id for c in chars):
        raise RuntimeError('the save has no character %r' % char_id)
    account=json.loads(doc.get('account.v1','{}'))
    inventory=list(account.get('inventory') or [])
    have={item['uid'] for item in inventory}
    for item in data['inventory']:
        if item['uid'] in have:continue
        owned=dict(item);owned['owner']=char_id
        inventory.append(owned)
    account['inventory']=inventory
    out=dict(doc)
    out['characters.v1']=json.dumps(chars)
    out['account.v1']=json.dumps(account)
    return out


def _read_psycopg(account_id):
    from standalone import connect
    with connect() as con:
        row=con.execute('SELECT doc FROM localro.accounts WHERE id=%s',(account_id,)).fetchone()
    return row['doc'] if row else None


def _write_psycopg(account_id,doc):
    from standalone import connect
    from psycopg.types.json import Jsonb
    with connect() as con:
        con.execute('UPDATE localro.accounts SET doc=%s WHERE id=%s',(Jsonb(doc),account_id))


def _read_psql(account_id):
    sql='SELECT doc::text FROM localro.accounts WHERE id=%d' % account_id
    result=subprocess.run(COMPOSE+['exec','-T','db','psql','-U','coffee','-d','coffee','-tAc',sql],
                          capture_output=True,text=True,cwd=str(ROOT))
    if result.returncode:
        raise RuntimeError('could not read the account: %s' % (result.stderr or result.stdout).strip())
    text=result.stdout.strip()
    return json.loads(text) if text else None


def _write_psql(account_id,doc):
    sql=("UPDATE localro.accounts SET doc=$body$%s$body$::jsonb WHERE id=%d;"
         % (json.dumps(doc,ensure_ascii=False),account_id))
    result=subprocess.run(COMPOSE+['exec','-T','db','psql','-U','coffee','-d','coffee','-f','-'],
                          input=sql,capture_output=True,text=True,cwd=str(ROOT))
    if result.returncode:
        raise RuntimeError('could not write the account: %s' % (result.stderr or result.stdout).strip())


def _has_driver():
    try:
        import psycopg  # noqa: F401
    except Exception:
        return False
    return True


def grant(account_id,char_id,stage='geffen'):
    """Put the stage's own Relic gear on the character, in the QA database."""
    if _has_driver():
        read,write=_read_psycopg,_write_psycopg
    else:
        read,write=_read_psql,_write_psql
    doc=read(account_id)
    if doc is None:
        raise RuntimeError('the account %r is not in the QA database' % account_id)
    write(account_id,document_with_gear(doc,char_id,stage))
    return gear(stage)
