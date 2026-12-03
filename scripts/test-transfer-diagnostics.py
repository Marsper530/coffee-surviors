"""Failure-stage contracts; no Docker daemon shutdown or player-data writes."""
import concurrent.futures,contextlib,errno,importlib.util,io,json,subprocess,sys,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request,urlopen
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
spec=importlib.util.spec_from_file_location('transfer_diagnostics',ROOT/'scripts/transfer-ui.py');ui=importlib.util.module_from_spec(spec);spec.loader.exec_module(ui)
def reply(code=0,out='',err=''):return subprocess.CompletedProcess([],code,out,err)

class Diagnostics(unittest.TestCase):
    def runtime(self,results,code=None):
        with patch.object(ui,'docker_command',return_value='docker-test'),patch.object(ui.subprocess,'run',side_effect=results) as run:
            if code:
                with self.assertRaises(ui.TransferError) as caught:ui.check_runtime()
                self.assertEqual(caught.exception.code,code);self.assertFalse(caught.exception.unknown)
            else:self.assertEqual(ui.check_runtime(),'docker-test')
            return run.call_count

    def test_01_missing_cli_and_stale_path(self):
        with patch.object(ui.shutil,'which',return_value=None),patch.object(Path,'is_file',return_value=False):
            with self.assertRaises(ui.TransferError) as caught:ui.docker_command()
            self.assertEqual(caught.exception.code,'docker_missing')
        with patch.object(ui.shutil,'which',return_value=None),patch.object(Path,'is_file',return_value=True):self.assertTrue(ui.docker_command().endswith(('docker.exe','docker')))

    def test_01b_existing_bom_env_uses_supported_encoding(self):
        with tempfile.TemporaryDirectory() as directory,patch.object(ui,'ROOT',Path(directory)):
            (Path(directory)/'.env').write_bytes(b'\xef\xbb\xbfCOFFEE_PORT=8899\r\n')
            self.assertEqual(ui.game_url(),'http://127.0.0.1:8899/')

    def test_02_engine_unavailable_and_permission(self):
        self.assertEqual(self.runtime([reply(1,err='Cannot connect')],'docker_engine_unavailable'),1)
        self.assertEqual(self.runtime([reply(1,err='Access is denied')],'docker_permission'),1)

    def test_03_compose_and_services(self):
        self.runtime([reply(out='29'),reply(1)],'compose_missing')
        self.runtime([reply(out='29'),reply(out='2'),reply(1)],'game_check_failed')
        self.runtime([reply(out='29'),reply(out='2'),reply(out='db\n')],'game_not_running')
        self.assertEqual(self.runtime([reply(out='29'),reply(out='2'),reply(out='web\ndb\n')]),3)

    def test_04_probe_timeout_and_missing_executable(self):
        for error,code in [(subprocess.TimeoutExpired(['docker','info'],10),'docker_check_timeout'),(FileNotFoundError(),'docker_missing'),(PermissionError(),'docker_permission')]:
            with patch.object(ui.subprocess,'run',side_effect=error):
                with self.assertRaises(ui.TransferError) as caught:ui.docker_probe('docker',['info'])
                self.assertEqual(caught.exception.code,code)

    def test_05_backup_without_hardlinks_and_concurrent_publish(self):
        archive={'name':'qa','doc':{'characters.v1':'[]'}}
        with tempfile.TemporaryDirectory() as directory,patch.object(ui,'ROOT',Path(directory)),patch.object(ui.os,'link',side_effect=OSError(errno.EOPNOTSUPP,'unsupported')) as link:
            with concurrent.futures.ThreadPoolExecutor(2) as pool:list(pool.map(lambda _:ui.backup(archive),range(2)))
            ui.backup(archive);link.assert_not_called()
            files=list((Path(directory)/'var/transfers').glob('*.json'));self.assertEqual(len(files),1);self.assertEqual(json.loads(files[0].read_text('utf8')),archive)

    def test_06_backup_failure_never_submits_import(self):
        body={'archive':{},'name':'diagnosticqa','password':'NotForLogs123!','wid':'diagnostic-import'}
        with patch.object(ui,'parse_archive',return_value=({'doc':{}},{})),patch.object(ui,'check_runtime',return_value='docker'),patch.object(ui,'backup',side_effect=PermissionError(errno.EACCES,'private-path')),patch.object(ui.subprocess,'run') as run,contextlib.redirect_stdout(io.StringIO()) as output:
            with self.assertRaises(ui.TransferError) as caught:ui.execute_import(body)
            self.assertEqual(caught.exception.code,'backup_failed');self.assertFalse(caught.exception.unknown);run.assert_not_called()
            self.assertNotIn(body['password'],output.getvalue());self.assertNotIn('private-path',output.getvalue())

    def test_07_submitted_bad_reply_is_unknown(self):
        body={'archive':{},'name':'diagnosticqa','password':'NotForLogs123!','wid':'diagnostic-import'}
        with patch.object(ui,'parse_archive',return_value=({'doc':{}},{})),patch.object(ui,'check_runtime',return_value='docker'),patch.object(ui,'backup'),patch.object(ui.subprocess,'run',return_value=reply(1)):
            with self.assertRaises(ui.TransferError) as caught:ui.execute_import(body)
            self.assertEqual(caught.exception.code,'import_reply_invalid');self.assertTrue(caught.exception.unknown)

    def test_08_http_check_response_and_authorization(self):
        server=ui.TransferServer();thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            headers={'Origin':server.origin,'X-Transfer-Key':server.key,'Content-Type':'application/json'}
            with patch.object(ui,'check_runtime',side_effect=ui.TransferError('game_not_running','Start the local game')):
                req=Request(server.origin+'/check',data=b'{}',headers=headers)
                with self.assertRaises(HTTPError) as caught:urlopen(req)
                with caught.exception as response:
                    result=json.load(response);self.assertEqual(response.code,503);self.assertEqual(result['code'],'game_not_running');self.assertEqual(result['outcome'],'not_started')
            with patch.object(ui,'check_runtime',return_value='docker'):
                with urlopen(Request(server.origin+'/check',data=b'{}',headers=headers)) as response:self.assertTrue(json.load(response)['ok'])
            headers['X-Transfer-Key']='wrong'
            with self.assertRaises(HTTPError) as caught:urlopen(Request(server.origin+'/check',data=b'{}',headers=headers))
            caught.exception.close();self.assertEqual(caught.exception.code,403)
        finally:server.shutdown();server.server_close();thread.join()

if __name__=='__main__':unittest.main(verbosity=2)
