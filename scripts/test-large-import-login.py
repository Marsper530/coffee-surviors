"""Large-save lifecycle against a disposable HTTP/PostgreSQL deployment only."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import secrets
import sys
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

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
_guard.require_isolated_env()

from standalone import connect


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class LargeImportLogin(unittest.TestCase):
    def test_import_migrate_save_transaction_replay_and_reconnect(self):
        self.assertEqual(os.environ.get('COFFEE_ISOLATED_TEST'), '1', 'Use a fresh isolated database/container')
        doc = load('pipe_fixture', 'test-native-pipe.py').document()
        account = json.loads(doc['account.v1']); account['kafra'] = 1000
        doc['account.v1'] = json.dumps(account)
        original = copy.deepcopy(doc)
        name = 'largeqa' + secrets.token_hex(4)
        password = 'SyntheticQA-' + secrets.token_hex(8)
        importer = load('large_importer', 'import-save.py')
        intent = dict(name=name, password=password, wid='large-import-' + secrets.token_hex(8), doc=doc)
        self.assertTrue(importer.import_account(intent)['ok'])
        self.assertTrue(importer.import_account(intent)['again'])

        def call(action, body=None, token=None, method=None):
            headers = {'Content-Type': 'application/json'}
            if token:
                headers['x-session'] = token
            request = Request('http://127.0.0.1:8786/api/' + action,
                              data=None if body is None else json.dumps(body).encode(),
                              headers=headers, method=method)
            try:
                with urlopen(request, timeout=30) as response:
                    value = json.load(response)
                    if action in ('login', 'save', 'op'):
                        # The trade projection lists what the account may
                        # give away (`uids`) and what it may not (`bound`).
                        # The starter gear of the thirteen imported
                        # characters cannot be traded, so it is all bound
                        # and nothing is tradeable.
                        trade = value['trade']
                        self.assertEqual(trade['uids'], [])
                        self.assertEqual(trade['cards'], {})
                        self.assertEqual(trade['ores'], {})
                        self.assertEqual(trade['kafra'], 0)
                        self.assertEqual(len(trade['bound']), 39)
                    return response.status, value
            except HTTPError as error:
                return error.code, json.load(error)

        status, login = call('login', dict(name=name, password=password))
        self.assertEqual(status, 200, login)
        token = login['token']
        status, saved = call('save', token=token)
        self.assertEqual(status, 200, saved)
        self.assertEqual(saved['doc']['stages-seen.v1.pipe-qa-0'], original['stages-seen.v1.pipe-qa-0'])
        chars = json.loads(saved['doc']['characters.v1'])
        self.assertEqual(len(chars), 13)
        self.assertTrue(all(c['job'] == 'knight' and c['jobLevel'] == 1 for c in chars))
        with connect() as con:
            rows = con.execute('SELECT version,before_doc FROM localro.migrations WHERE account=%s', (login['id'],)).fetchall()
        # The account went through two upgrades: the second-job migration
        # and the projection normalization.  The second-job one keeps the
        # document exactly as it was imported; the normalization keeps the
        # document as it was before that step.
        versions = {row['version']: row['before_doc'] for row in rows}
        self.assertIn('second-jobs-1', versions)
        self.assertEqual(versions['second-jobs-1'], original)
        for version, before in versions.items():
            self.assertEqual(sorted(before), sorted(original), version)
        chars[0]['spec'] = 0
        updated = copy.deepcopy(saved['doc']); updated['characters.v1'] = json.dumps(chars)
        status, saved = call('save', dict(doc=updated, rev=saved['rev'], wid='large-save-' + secrets.token_hex(8)), token, 'PUT')
        self.assertEqual(status, 200, saved)
        operation = dict(op='secondSpecReset', char=chars[0]['id'], wid='large-reset-' + secrets.token_hex(8))
        status, result = call('op', operation, token)
        self.assertEqual(status, 200, result)
        self.assertEqual(json.loads(result['doc']['account.v1'])['kafra'], 800)
        self.assertEqual(result['doc']['stages-seen.v1.pipe-qa-0'], original['stages-seen.v1.pipe-qa-0'])
        with connect() as con:
            con.execute("UPDATE localro.writes SET reply=jsonb_set(reply,'{trade}','{}'::jsonb) WHERE account=%s AND wid=%s", (login['id'], operation['wid']))
        self.assertEqual(call('op', operation, token), (status, result))
        self.assertEqual(call('op', operation | {'char': 'foreign'}, token)[0], 409)
        self.assertEqual(call('save')[0], 401)
        self.assertEqual(call('login', dict(name=name, password='WrongSyntheticPassword!'))[0], 401)
        self.assertEqual(call('logout', {}, token)[0], 200)
        self.assertEqual(call('save', token=token)[0], 401)
        status, login = call('login', dict(name=name, password=password))
        self.assertEqual(status, 200, login)
        self.assertEqual(login['doc'], result['doc'])
        status, restored = call('save', token=login['token'])
        self.assertEqual(status, 200, restored)
        self.assertEqual(restored['doc'], result['doc'])
        with connect() as con:
            # The account is not migrated again: the upgrades already ran
            # when it was imported, and nothing since then has added one.
            self.assertEqual(con.execute('SELECT count(*) AS n FROM localro.migrations WHERE account=%s', (login['id'],)).fetchone()['n'], len(versions))


if __name__ == '__main__':
    unittest.main(verbosity=2)
