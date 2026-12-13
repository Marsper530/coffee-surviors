"""Audit or acquire the preserved build's declared AND runtime-created asset paths.

Developer tool: requires Node, curl, and Pillow. Does not update the game build.
Use --check to verify without downloading or rewriting the asset lock.
"""
import argparse
import base64
import concurrent.futures
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tempfile
from urllib.parse import unquote, urljoin, urlsplit
import xml.etree.ElementTree as ET

from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
ARCHIVE=ROOT/'reference/official-2026.12.01'
BASE='https://www.ro-survivors.com/'
BUILD='7e733d390'
EXTENSIONS=re.compile(r'\.(?:json|png|svg|ico|webp|jpg|jpeg|wav|mp3|ogg|bin|glb|gltf|wasm|woff2?)$',re.I)
# The files the local build is allowed to change, so they are not
# verified against the historical official hash and never overwritten.
#
#   build/main-B5fPZH1M.js       the tier-3 entry gate and the jewel
#                                settlement of the server
#   build/soul_linker-JI7_ZzFw.js the overlay of the partner deployment
#                                (the philforge manifest merge)
#   index.html, sw.js, status.json  produced by prepare-client
GENERATED={'build/main-B5fPZH1M.js','build/soul_linker-JI7_ZzFw.js','index.html','sw.js','status.json'}
IMAGE_FORMATS={'.png':'PNG','.jpg':'JPEG','.jpeg':'JPEG','.webp':'WEBP','.ico':'ICO'}


def strings(value):
    if isinstance(value,str):yield value
    elif isinstance(value,dict):
        for item in value.values():yield from strings(item)
    elif isinstance(value,list):
        for item in value:yield from strings(item)


def safe_path(path):
    parsed=urlsplit(path);decoded=unquote(path)
    if (parsed.scheme or parsed.netloc or parsed.query or parsed.fragment or '\\' in decoded
        or ':' in decoded or any(ord(c)<32 for c in decoded) or PurePosixPath(decoded).is_absolute()
        or '..' in PurePosixPath(decoded).parts or not decoded):
        raise ValueError('Invalid relative asset path')
    return path


def record(data):return {'size':len(data),'sha256':hashlib.sha256(data).hexdigest()}


def validate(path,data,expected=None):
    suffix=PurePosixPath(path).suffix.lower()
    if not data and not (suffix=='.bin' and expected and expected['size']==0):raise ValueError('Empty asset')
    if suffix in IMAGE_FORMATS:
        with Image.open(io.BytesIO(data)) as image:
            if image.format!=IMAGE_FORMATS[suffix]:raise ValueError('Image format does not match extension')
            image.verify()
    elif suffix=='.svg':
        if ET.fromstring(data).tag.split('}')[-1]!='svg':raise ValueError('Invalid SVG')
    elif suffix=='.json':json.loads(data)
    elif suffix not in ('.html','.htm') and data.lstrip().lower().startswith((b'<!doctype html',b'<html')):raise ValueError('HTML returned instead of asset')
    result=record(data)
    if expected is not None and result!=expected:raise ValueError('Preserved asset hash mismatch')
    return result


def references(path,data):
    if not path.endswith('.json'):return set()
    parsed=json.loads(data);values=list(strings(parsed))
    if path.endswith('/models.json'):
        values.append('models.bin')
        values.extend('water/w'+str(i)+'.jpg' for i in range((parsed.get('water') or {}).get('frames',0)))
        for theme,water in parsed.get('themeWater',{}).items():
            values.extend('water_'+theme+'/w'+str(i)+'.jpg' for i in range(water.get('frames',0)))
    return {safe_path(urljoin(path,p)) for p in values if EXTENSIONS.search(p) and '://' not in p and not p.startswith('data:')}


def runtime_dependencies():
    result=subprocess.run(['node',str(ROOT/'scripts/asset-dependencies.mjs')],cwd=ROOT,capture_output=True,text=True,encoding='utf8',timeout=30)
    if result.returncode:raise ValueError('Could not resolve preserved runtime asset definitions')
    return json.loads(result.stdout)


def acquire(path,out,expected,check=False):
    safe_path(path);destination=out/path
    if not destination.resolve().is_relative_to(out.resolve()):raise ValueError('Asset escaped output directory')
    if destination.exists():
        data=destination.read_bytes()
        if path in GENERATED:return data,None,False
        try:return data,validate(path,data,expected),False
        except (ValueError,OSError,ET.ParseError):
            if check:raise
    elif path in GENERATED:raise ValueError('Generated client missing; run scripts/prepare-client.py first')
    if check:raise ValueError('Missing asset')
    destination.parent.mkdir(parents=True,exist_ok=True)
    # A failed/HTML/truncated download never overwrites an existing local file.
    with tempfile.NamedTemporaryFile(dir=destination.parent,prefix='.asset-',suffix='.part',delete=False) as stream:temporary=Path(stream.name)
    try:
        curl='curl.exe' if os.name=='nt' else 'curl'
        result=subprocess.run([curl,'--fail','--location','--proto','=https','--proto-redir','=https','--max-redirs','3',
                               '--silent','--show-error','--retry','2','--max-time','60',BASE+path,'-o',str(temporary)],capture_output=True,timeout=200)
        if result.returncode:raise ValueError('Download failed (curl exit %s)'%result.returncode)
        data=temporary.read_bytes();entry=validate(path,data,expected)
        temporary.replace(destination)
        return data,entry,True
    finally:temporary.unlink(missing_ok=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--check',action='store_true');args=parser.parse_args()
    lock_path=ROOT/'reference/assets-lock.json';lock=json.loads(lock_path.read_text('utf8'))
    if lock.get('build')!=BUILD:raise ValueError('Unexpected preserved build')
    dynamic=runtime_dependencies()
    for path,digest in dynamic['sources'].items():
        # A source the local build is allowed to change is not verified
        # against the historical official hash: it is a local product.
        if path.removeprefix('client/') in GENERATED:continue
        if lock['files'][path.removeprefix('client/')]['sha256']!=digest:raise ValueError('Runtime source differs from preserved build')
    shell=json.loads(base64.b64decode(re.search(r"atob\('([^']+)'",(ARCHIVE/'sw.js').read_text('utf8'))[1]))
    manifest=json.loads((ARCHIVE/'manifest.json').read_text('utf8'))
    queue=set(lock['files'])|{p for p,_ in shell}|set(dynamic['paths'])|{'assets/manifest.json','legal.html','credits.html','talents.html','favicon.ico','splash/geffen.jpg','splash/geffen-mask.svg'}
    queue.update('assets/'+p for p in strings(manifest) if EXTENSIONS.search(p))
    rules=json.loads((ROOT/'client/rules.json').read_text('utf8'))
    queue.update('assets/stages/'+v['id']+'.jpg' for v in rules['story'])
    seen=set();records=dict(lock['files']);failed=[];downloaded=[]
    def work(path):
        try:return path,acquire(path,ROOT/'client',lock['files'].get(path),args.check),None
        except (ValueError,OSError,ET.ParseError,subprocess.TimeoutExpired) as error:return path,None,type(error).__name__+': '+str(error)
    while queue-seen:
        batch=sorted(queue-seen);queue=set();seen.update(batch)
        if not args.check:
            # Prepare directories serially. On Windows, resolving a nonexistent
            # path while another worker creates its parent can give a transient
            # noncanonical result; do not loosen the containment check for it.
            out=(ROOT/'client').resolve()
            for parent in sorted({(out/safe_path(path)).parent for path in batch}):
                if not parent.resolve().is_relative_to(out):raise ValueError('Asset parent escaped output directory')
                parent.mkdir(parents=True,exist_ok=True)
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            for path,result,error in pool.map(work,batch):
                if error:failed.append({'path':path,'error':error});continue
                data,entry,changed=result
                if entry is not None:records[path]=entry
                if changed:downloaded.append(path)
                queue.update(references(path,data))
        print(json.dumps({'checked':len(seen),'next':len(queue-seen),'downloaded':len(downloaded),'failed':len(failed)}),flush=True)
    report={'build':BUILD,'checked':len(seen),'dynamic':dynamic,'downloaded':downloaded,'failed':failed,'generated_hash_exclusions':sorted(GENERATED)}
    (ROOT/'var').mkdir(exist_ok=True)
    (ROOT/'var/asset-mirror-result.json').write_text(json.dumps(report,indent=2),'utf8')
    if failed:
        print(json.dumps(failed,indent=2));return 1
    if not args.check:
        lock.update(files=records,failed=[],runtimeDependencies=dynamic)
        lock_path.write_text(json.dumps(lock,indent=2),'utf8')
    print('PASS: preserved asset dependency closure, image decoding and immutable hashes; generated client hashes excluded')
    return 0


if __name__=='__main__':raise SystemExit(main())
