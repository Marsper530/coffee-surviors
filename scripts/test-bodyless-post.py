"""A POST that carries no body must not be answered with 400.

The client logs out with a bodyless POST.  The server used to read the
body as JSON, so an empty body raised and the logout was answered with
400.  The client ignored the error and went on, so the session stayed
alive and the token kept working.
"""
# The guard comes first: it has to refuse the production deployment
# before anything else is imported, because a missing module would
# otherwise hide the refusal behind an ImportError.
import sys
from pathlib import Path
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
BASE='http://127.0.0.1:8799'

import json
import os
import secrets
import sys
from pathlib import Path
import unittest
import urllib.error
import urllib.request
import qa_register

for _index, _argument in enumerate(sys.argv):
    if _argument.startswith('http'):
        BASE = _argument
        del sys.argv[_index]
        break

# The base URL is only known now, so the guard runs here: it has to
# refuse the production deployment before a single account is
# registered.
_guard.require_isolated_http(BASE)

import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0,str(_Path(__file__).resolve().parent))


def call(action, body=None, token=None, method='POST', raw=None):
    url = BASE + '/api/' + action
    data = None
    headers = {}
    if raw is not None:
        data = raw
    elif body is not None:
        data = json.dumps(body).encode()
        headers['content-type'] = 'application/json'
    if token:
        headers['x-session'] = token
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request) as response:
            return response.status, json.loads(response.read() or b'{}')
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b'{}')


class BodylessPost(unittest.TestCase):
    def test_01_logout_without_a_body_ends_the_session(self):
        name = ('bl' + secrets.token_hex(4))[:16]
        status, account = qa_register.register(call, {
            'name': name, 'password': 'LocalQA123!',
            'doc': {'characters.v1': json.dumps([]), 'account.v1': json.dumps({})},
        })
        self.assertEqual(status, 200)
        token = account['token']

        # The session works before the logout.
        status, _ = call('save', method='GET', token=token)
        self.assertEqual(status, 200)

        # The client logs out with no body at all.
        status, body = call('logout', token=token, raw=b'')
        self.assertEqual(status, 200, f'logout without a body was refused: {body}')

        # And the token does not work any more.
        status, body = call('save', method='GET', token=token)
        self.assertEqual(status, 401, f'the session survived the logout: {body}')

    def test_02_a_body_is_still_read(self):
        name = ('bl' + secrets.token_hex(4))[:16]
        status, account = qa_register.register(call, {
            'name': name, 'password': 'LocalQA123!',
            'doc': {'characters.v1': json.dumps([]), 'account.v1': json.dumps({})},
        })
        self.assertEqual(status, 200)
        # A body that is not JSON is still a malformed request.
        status, _ = call('save', token=account['token'], raw=b'not json',
                         method='PUT')
        self.assertIn(status, (400, 405))


if __name__ == '__main__':
    unittest.main(verbosity=2)
