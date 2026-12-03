// Read-only HTTP + browser decoding of the actual runtime-created image paths.
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const {createHash}=require('node:crypto');
const {readFileSync}=require('node:fs');
const path=require('node:path');
const {chromium}=require('../var/qa/node_modules/playwright');
const root=path.resolve(__dirname,'..');
(async()=>{
  const base=new URL(process.env.COFFEE_ASSET_URL||'http://127.0.0.1:8787/');
  assert.ok(['127.0.0.1','localhost'].includes(base.hostname));
  const {paths}=JSON.parse(execFileSync(process.execPath,['scripts/asset-dependencies.mjs'],{cwd:root,encoding:'utf8'}));
  assert.equal(paths.length,32);
  const lock=JSON.parse(readFileSync(path.join(root,'reference/assets-lock.json'),'utf8'));
  const browser=await chromium.launch({channel:'chrome',headless:true});
  try{
    const page=await browser.newPage({viewport:{width:1000,height:560},deviceScaleFactor:1});
    const checks=[],errors=[];
    page.on('pageerror',error=>errors.push(error.message));
    page.on('response',response=>{
      const name=new URL(response.url()).pathname.slice(1);
      if(paths.includes(name))checks.push(response.body().then(body=>{
        assert.equal(response.status(),200,name);
        assert.match(response.headers()['content-type'],/^image\/png/);
        assert.equal(createHash('sha256').update(body).digest('hex'),lock.files[name].sha256,name);
        return name;
      }));
    });
    await page.goto(new URL('status.json',base).href);
    await page.setContent('<meta charset="utf-8"><style>body{font:14px sans-serif;background:#eef2fa;color:#243653;margin:20px}h1{font-size:22px}main{display:grid;grid-template-columns:repeat(8,1fr);gap:10px}figure{margin:0;background:white;border:1px solid #c5d0e0;border-radius:7px;text-align:center;padding:10px 4px}img{width:48px;height:48px;image-rendering:pixelated}figcaption{margin-top:6px}</style><h1>補齊的戰鬥素材 · 32 張</h1><main>'+paths.map(name=>'<figure><img src="'+new URL(name,base).href+'"><figcaption>'+path.basename(name)+'</figcaption></figure>').join('')+'</main>');
    await page.waitForFunction(()=>[...document.images].length===32&&[...document.images].every(image=>image.complete&&image.naturalWidth===24&&image.naturalHeight===24));
    assert.equal(new Set(await Promise.all(checks)).size,32);
    assert.equal(errors.length,0);
    await page.screenshot({path:path.join(root,'var/runitems-assets-preview.png'),fullPage:true});
    console.log('PASS: 32 real HTTP 200 PNG responses match lock hashes and decode at 24x24; preview captured');
  }finally{await browser.close()}
})().catch(error=>{console.error(error.message);process.exit(1)});
