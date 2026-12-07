"""Consume actual client-generated equipment projections in an isolated HTTP/DB service."""
import json
import os
from pathlib import Path
import secrets
import sys
import unittest
from urllib.error import HTTPError
from urllib.request import Request,urlopen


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

# The root is found by looking for the repository the suite belongs to,
# not by counting the levels above this file: a suite that was copied
# somewhere else would otherwise read the wrong directory.
ROOT=Path(_guard.find_root(__file__));sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'scripts'))
_guard.require_isolated_env()

import qa_register
from standalone import connect,valid_doc
from psycopg.types.json import Jsonb

# The projection lists what the account may give away (`uids`) and what it
# may not (`bound`).  A piece is out of reach when it is starter gear, when
# it belongs to a character, when it is worn, when it carries a card or a
# jewel, or when a trade bound it.  The client refuses those itself (it
# shows the "No comerciable" tag), so the server has to list them as
# bound.  This assertion predates the trade implementation and still
# expected an empty list for every case.
def expected_trade(doc, items):
    """The projection the server owes for a document, from the rules."""
    account = json.loads(doc.get('account.v1') or '{}')
    characters = json.loads(doc.get('characters.v1') or '[]')
    worn = set()
    for character in characters:
        for uid in (character.get('equipped') or {}).values():
            if uid:
                worn.add(uid)
    uids = []
    bound = []
    for item in account.get('inventory') or []:
        uid = item.get('uid')
        if not isinstance(uid, str) or not uid:
            continue
        definition = items.get(str(item.get('itemId')), {})
        locked = (bool(item.get('owner')) or bool(definition.get('starter'))
                  or bool(item.get('safe')) or uid in worn
                  or bool(item.get('jewels'))
                  or any(card for card in (item.get('cards') or [])))
        (bound if locked else uids).append(uid)
    return dict(uids=uids, bound=bound, cards={}, ores={}, kafra=0)


EMPTY = dict(uids=[], bound=[], cards={}, ores={}, kafra=0)


class EquipmentHTTP(unittest.TestCase):
    def call(self,action,body=None,token=None,method=None):
        headers={'Content-Type':'application/json'}
        if token:headers['x-session']=token
        req=Request('http://127.0.0.1:8786/api/'+action,data=None if body is None else json.dumps(body).encode(),headers=headers,method=method)
        try:
            with urlopen(req,timeout=30) as r:return r.status,json.load(r)
        except HTTPError as e:return e.code,json.load(e)

    def test_all_class_gender_slot_save_and_reconnect(self):
        self.assertEqual(os.environ.get('COFFEE_ISOLATED_TEST'),'1','Requires a dedicated QA database')
        fixtures=json.loads((ROOT/'var/equipment-fixtures.json').read_text('utf8'))
        self.assertGreaterEqual(len(fixtures),460)
        items=json.loads((ROOT/'client/rules.json').read_text('utf8'))['items']
        name='equipqa'+secrets.token_hex(4);password='EquipmentQA-'+secrets.token_hex(8)
        status,login=qa_register.register(self.call,dict(name=name,password=password,doc={}))
        self.assertEqual(status,200,login);self.assertEqual(login['trade'],EMPTY)
        token=login['token'];aid=login['id']
        for index,case in enumerate(fixtures):
            with self.subTest(job=case['job'],gender=case['gender'],slot=case['slot']):
                with connect() as con:
                    con.execute('UPDATE localro.accounts SET doc=%s,rev=rev+1 WHERE id=%s',(Jsonb(valid_doc(case['before'])),aid))
                status,state=self.call('save',token=token);self.assertEqual(status,200,state);self.assertEqual(state['trade'],expected_trade(case['before'],items))
                for label in ('unequipped','after'):
                    body=dict(doc=case[label],rev=state['rev'],wid='equip-'+secrets.token_hex(12))
                    status,state=self.call('save',body,token,'PUT');self.assertEqual(status,200,state);self.assertEqual(state['trade'],expected_trade(case[label],items))
                    self.assertEqual(self.call('save',body,token,'PUT'),(status,state))
                    self.assertEqual(self.call('save',body|{'rev':-1},token,'PUT')[0],409)
                status,restored=self.call('save',token=token);self.assertEqual(status,200,restored);self.assertEqual(restored['doc'],case['after'])
            if (index+1)%50==0:print('Completed equipment HTTP cases:',index+1,flush=True)
        print('PASS complete class/gender/slot HTTP cases:',len(fixtures),flush=True)
        self.assertEqual(self.call('logout',{},token)[0],200)
        self.assertEqual(self.call('save',token=token)[0],401)
        status,relogin=qa_register.login(self.call,dict(name=name,password=password));self.assertEqual(status,200,relogin)
        self.assertEqual(relogin['doc'],case['after']);self.assertEqual(relogin['trade'],expected_trade(case['after'],items));token=relogin['token']
        # Previously committed receipts may contain the old malformed projection.
        with connect() as con:
            con.execute("UPDATE localro.writes SET reply=jsonb_set(reply,'{trade}','{}'::jsonb) WHERE account=%s AND wid=%s",(aid,body['wid']))
        status,replay=self.call('save',body,token,'PUT');self.assertEqual(status,200,replay);self.assertEqual(replay['trade'],expected_trade(case['after'],items))
        self.assertEqual(self.call('save')[0],401)


if __name__=='__main__':unittest.main(verbosity=2,failfast=True)
