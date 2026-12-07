"""Ephemeral loopback-only operator UI. Never serves game administration publicly."""
import argparse,hashlib,hmac,json,os,re,secrets,shutil,subprocess,sys,tempfile,threading,webbrowser
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from transfer_archive import parse_archive,ArchiveError,MAX_BYTES

ROOT=Path(__file__).resolve().parents[1]
ASSETS=ROOT/'tools/character-transfer'
class TransferError(ArchiveError):
    def __init__(self,code,message,status=503,unknown=False):super().__init__(message);self.code=code;self.status=status;self.unknown=unknown

def docker_command():
    command=shutil.which('docker')
    if command:return command
    candidates=[Path('/usr/local/bin/docker'),Path('/opt/homebrew/bin/docker'),Path('/Applications/Docker.app/Contents/Resources/bin/docker')]
    if os.name=='nt':candidates.insert(0,Path(os.environ.get('ProgramFiles','C:/Program Files'))/'Docker/Docker/resources/bin/docker.exe')
    for path in candidates:
        if path.is_file():return str(path)
    raise TransferError('docker_missing','找不到 Docker 指令。若已安裝 Docker Desktop，請先開啟它，再關閉並重新開啟搬家工具。')

def docker_probe(command,args):
    try:return subprocess.run([command,*args],cwd=ROOT,capture_output=True,text=True,encoding='utf8',errors='replace',timeout=10)
    except FileNotFoundError:raise TransferError('docker_missing','找不到 Docker 指令。請重新開啟 Docker Desktop 與搬家工具。') from None
    except PermissionError:raise TransferError('docker_permission','無法執行 Docker 指令，請確認目前帳戶可使用 Docker Desktop。') from None
    except subprocess.TimeoutExpired:raise TransferError('docker_check_timeout','Docker 狀態檢查逾時，尚未開始匯入。請等引擎啟動後再試。') from None

def check_runtime():
    command=docker_command()
    info=docker_probe(command,['info','--format','{{.ServerVersion}}'])
    if info.returncode:
        error=info.stderr.lower()
        if 'access is denied' in error or 'permission denied' in error:
            raise TransferError('docker_permission','Docker 已安裝，但目前帳戶無權連線到引擎。請確認 Docker Desktop 已開啟，且這個帳戶可執行 docker info。')
        raise TransferError('docker_engine_unavailable','Docker 指令已安裝，但無法連上引擎。請開啟 Docker Desktop，等到 Engine running／引擎執行中後再試。')
    compose=docker_probe(command,['compose','version','--short'])
    if compose.returncode:raise TransferError('compose_missing','Docker 引擎已啟動，但無法使用 Docker Compose。請確認安裝的是含 Compose 的 Docker Desktop。')
    services=docker_probe(command,['compose','ps','--status','running','--services'])
    if services.returncode:raise TransferError('game_check_failed','Docker 引擎已啟動，但無法檢查本機遊戲。請從完整專案資料夾執行 Start-Coffee 啟動檔。')
    if not {'web','db'}<=set(services.stdout.splitlines()):
        raise TransferError('game_not_running','Docker 引擎已啟動，但本機遊戲或資料庫尚未啟動。請先執行 Start-Coffee.cmd（Windows）或 Start-Coffee.command（Mac），等到顯示 Coffee RO 網址後再匯入。')
    return command
class TransferServer(ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self,port=0):
        super().__init__(('127.0.0.1',port),Handler)
        self.key=secrets.token_urlsafe(32);self.origin=f'http://127.0.0.1:{self.server_port}'
        self.slots=threading.BoundedSemaphore(2)

def game_url():
    env=ROOT/'.env';port='8787'
    if env.exists():
        for line in env.read_text('utf-8-sig').splitlines():
            if line.startswith('COFFEE_PORT=') and line[12:].isdigit():port=line[12:]
    # A disposable stack publishes its own port, so the environment may
    # name it.  The production port stays the default.
    override=os.environ.get('COFFEE_GAME_PORT','').strip()
    if override.isdigit():port=override
    return f'http://127.0.0.1:{port}/'

def backup(archive):
    raw=json.dumps(archive,ensure_ascii=False,indent=2).encode();fingerprint=hashlib.sha256(raw).hexdigest()
    directory=ROOT/'var/transfers';directory.mkdir(parents=True,exist_ok=True)
    path=directory/(fingerprint+'.json')
    with tempfile.NamedTemporaryFile(dir=directory,delete=False) as stream:
        temporary=Path(stream.name);stream.write(raw);stream.flush();os.fsync(stream.fileno())
    try:
        # A complete file is published atomically, including on exFAT/FAT volumes
        # without hard-link support. Concurrent publishers have identical bytes:
        # the destination is the SHA-256 of this exact archive.
        if path.exists():
            if path.read_bytes()!=raw:raise ArchiveError('備份檔案校驗失敗，未開始匯入。')
        else:os.replace(temporary,path)
    finally:temporary.unlink(missing_ok=True)

def execute_import(body):
    archive,summary=parse_archive(body.get('archive'))
    if not isinstance(body.get('name'),str) or not re.fullmatch('[A-Za-z0-9_]{3,16}',body['name']):raise ArchiveError('本機帳號須為 3–16 個英文字母、數字或底線。')
    if not isinstance(body.get('password'),str) or not 8<=len(body['password'])<=128:raise ArchiveError('本機密碼須為 8–128 個字元。')
    if not isinstance(body.get('wid'),str) or not re.fullmatch('[a-zA-Z0-9_-]{8,80}',body['wid']):raise ArchiveError('匯入操作識別資料不合法。')
    command=check_runtime()
    try:backup(archive)
    except OSError as error:
        print(f'transfer_error stage=backup type={type(error).__name__} errno={error.errno}',flush=True)
        raise TransferError('backup_failed','無法在專案的 var/transfers 資料夾保存備份，尚未開始匯入。請把完整專案解壓縮到可寫入的本機資料夾後再試。',500) from None
    envelope={k:body[k] for k in ('name','password','wid')}|{'doc':archive['doc']}
    try:result=subprocess.run([command,'compose','exec','-T','web','python','scripts/import-save.py'],cwd=ROOT,input=json.dumps(envelope,ensure_ascii=True),capture_output=True,text=True,encoding='utf8',errors='replace',timeout=30)
    except FileNotFoundError:raise TransferError('docker_missing','找不到 Docker 指令。請重新開啟 Docker Desktop 與搬家工具。') from None
    except PermissionError:raise TransferError('docker_permission','無法執行 Docker 指令，請確認目前帳戶可使用 Docker Desktop。') from None
    try:value=json.loads(result.stdout)
    except ValueError:raise TransferError('import_reply_invalid','未收到本機遊戲的匯入回覆。請確認 Start-Coffee 啟動已完成，並以同一操作重試；請勿重建或刪除資料庫。',unknown=True) from None
    if not isinstance(value,dict):raise TransferError('import_reply_invalid','本機遊戲的匯入回覆格式不正確，請更新完整遊戲專案後重試。',unknown=True)
    if result.returncode or not value.get('ok'):raise ArchiveError(value.get('error','匯入未完成，請以相同操作重試。'))
    return value

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def send(self,status,data,content_type='application/json; charset=utf-8'):
        raw=data if isinstance(data,bytes) else json.dumps(data,ensure_ascii=False).encode()
        self.send_response(status);self.send_header('Content-Type',content_type);self.send_header('Content-Length',str(len(raw)))
        self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.end_headers();self.wfile.write(raw)
    def local(self):return self.headers.get('Host')==f'127.0.0.1:{self.server.server_port}'
    def do_GET(self):
        if not self.local():return self.send(403,{'ok':False,'error':'僅供本機使用。'})
        names={'/':('index.html','text/html; charset=utf-8'),'/app.js':('app.js','text/javascript; charset=utf-8'),'/style.css':('style.css','text/css; charset=utf-8'),'/export-official.js':('export-official.js','text/javascript; charset=utf-8')}
        if self.path not in names:return self.send(404,{'ok':False,'error':'找不到頁面。'})
        filename,mime=names[self.path];return self.send(200,(ASSETS/filename).read_bytes(),mime)
    def do_POST(self):
        if not self.local() or self.headers.get('Origin')!=self.server.origin or not hmac.compare_digest(self.headers.get('X-Transfer-Key',''),self.server.key):return self.send(403,{'ok':False,'error':'此頁的啟動授權已失效，請重新開啟搬家工具。'})
        if self.headers.get('Content-Type','').split(';')[0]!='application/json':return self.send(415,{'ok':False,'error':'不支援的內容格式。'})
        if not self.server.slots.acquire(blocking=False):return self.send(429,{'ok':False,'error':'正在處理匯入，請稍候重試。'})
        try:
            length=int(self.headers.get('Content-Length','0'))
            if not 0<length<=MAX_BYTES:return self.send(413,{'ok':False,'error':'存檔超過大小限制。'})
            self.connection.settimeout(15)
            body=json.loads(self.rfile.read(length))
            if not isinstance(body,dict):raise ArchiveError('請提供正確的存檔資料。')
            if self.path=='/check':
                check_runtime();return self.send(200,{'ok':True,'message':'Docker 引擎、本機遊戲與資料庫皆已啟動，可以匯入。'})
            if self.path=='/preview':
                archive,summary=parse_archive(body.get('archive'));return self.send(200,{'ok':True,'summary':summary,'gameUrl':game_url()})
            if self.path=='/import':return self.send(200,execute_import(body))
            return self.send(404,{'ok':False,'error':'找不到操作。'})
        except TransferError as e:
            print(f'transfer_error code={e.code}',flush=True)
            return self.send(e.status,{'ok':False,'code':e.code,'outcome':'unknown' if e.unknown else 'not_started','error':str(e)})
        except ArchiveError as e:return self.send(400,{'ok':False,'error':str(e)})
        except subprocess.TimeoutExpired:return self.send(504,{'ok':False,'code':'import_timeout','outcome':'unknown','error':'匯入結果尚未確認。請保留本頁並重試，工具會確認同一筆操作。'})
        except (ValueError,TypeError,RecursionError,UnicodeError):return self.send(400,{'ok':False,'error':'存檔格式不正確，請重新選擇官網匯出檔。'})
        except Exception as error:
            print(f'transfer_error stage=request type={type(error).__name__}',flush=True)
            return self.send(500,{'ok':False,'code':'transfer_internal','error':'搬家工具發生未預期錯誤。請保留此頁，並提供錯誤代碼及工具視窗最後的 transfer_error 訊息；不要提供密碼或完整存檔。'})
        finally:self.server.slots.release()

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--no-browser',action='store_true');parser.add_argument('--port',type=int,default=0);args=parser.parse_args()
    server=TransferServer(args.port)
    # The launch secret is passed only to the browser fragment, never in logs.
    print('咖啡 RO 角色搬家工具已啟動。請保留此視窗，完成後按 Ctrl+C 結束。',flush=True)
    print(server.origin,flush=True)
    if not args.no_browser:webbrowser.open(server.origin+'/#'+server.key)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()
