// The settlement of a second job character, end to end, with the real client.
//
// A rank-2 character earns job experience during a run, so the server only
// accepts the save of the character when the save proves that the run
// really happened.  This drives the real client through a real run that
// ends in death and shows whether the save the client sends carries that
// proof, and what the server answers.
//
// The account is a copy of a real rank-2 character in the disposable QA
// database: the production database is only ever read.
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const {execFileSync} = require('node:child_process');
const {chromium} = require('../var/qa/node_modules/playwright');

const url = process.env.COFFEE_UI_URL;
assert.ok(url && process.env.COFFEE_ISOLATED_TEST === '1', 'Requires a disposable UI service');

const root = path.resolve(__dirname, '..');
const COMPOSE = ['compose', '-p', 'coffee-survivors-qa', '-f', 'compose.qa.yaml'];
// The fixture is a copy of a real rank-2 character: the shape of a
// character that has already turned its second job, with the talents it
// really had.  It is committed, so the test does not depend on a file in
// /tmp that a restart would take away.
const DOC = path.join(root, 'scripts/fixtures/second-job-assassin.json');

function psql(sql) {
  // psql reads the statement from stdin when it is not a terminal, so the
  // document's own quotes cannot break the command line.
  return execFileSync('docker', [...COMPOSE, 'exec', '-T', 'db', 'psql', '-U', 'coffee',
    '-d', 'coffee', '-tA'], {input: sql, cwd: root, encoding: 'utf8'});
}

function passwordHash(password) {
  const salt = crypto.randomBytes(16).toString('hex');
  const derived = crypto.scryptSync(password, Buffer.from(salt, 'hex'), 64,
    {N: 16384, r: 8, p: 1}).toString('hex');
  return salt + ':' + derived;
}

(async () => {
  const doc = JSON.parse(fs.readFileSync(DOC, 'utf8'));
  const character = JSON.parse(doc['characters.v1']).find(c => c.localSecondJob);
  assert.ok(character, 'The fixture must hold a rank-2 character');
  // The fixture carries the snapshot of the run that failed in production.
  // The client would resume it instead of starting a new run, so the
  // snapshot is dropped: this test drives a run of its own.
  for (const key of Object.keys(doc)) if (key.startsWith('run.v1.')) delete doc[key];
  const name = 'qarank2' + crypto.randomBytes(3).toString('hex');
  const password = crypto.randomBytes(16).toString('hex');

  const inserted = psql(
    "INSERT INTO localro.accounts(name,password_hash,doc) VALUES" +
    "('" + name + "','" + passwordHash(password) + "',$body$" + JSON.stringify(doc) +
    "$body$::jsonb) RETURNING id;");
  const accountId = inserted.split('\n')[0].trim();
  assert.match(accountId, /^\d+$/, 'The QA account must have been created');
  console.log(`QA account ${name} (id ${accountId}), character ${character.id} job=${character.job}`);

  const browser = await chromium.launch({channel: 'chrome', headless: true});
  const saves = [], ops = [], errors = [];
  // The moment this run starts, so the server log of this run can be told
  // apart from the log of the earlier ones.
  const logSince = new Date(Date.now() - 5000).toISOString();
  try {
    const page = await browser.newPage({viewport: {width: 1480, height: 1050}, locale: 'zh-TW'});
    await page.addLocatorHandler(page.getByRole('button', {name: '現在不要', exact: true}), b => b.click());
    page.on('pageerror', e => errors.push(e.stack));
    page.on('request', r => {
      if (r.url().endsWith('/api/save') && r.method() === 'PUT') {
        let body = null;
        try { body = r.postDataJSON(); } catch {}
        saves.push({keys: body ? Object.keys(body) : [], run: body?.run ?? null,
          rev: body?.rev ?? null, doc: body?.doc ?? null});
      }
      if (r.url().endsWith('/api/op')) {
        let body = null;
        try { body = r.postDataJSON(); } catch {}
        ops.push({op: body?.op ?? null, keys: body ? Object.keys(body) : []});
      }
    });
    page.on('response', async r => {
      if (r.url().endsWith('/api/save') && r.request().method() === 'PUT') {
        let body = null;
        try { body = await r.json(); } catch {}
        saves[saves.length - 1].status = r.status();
        saves[saves.length - 1].reply = body;
      }
      if (r.url().endsWith('/api/op') && ops.length) {
        let body = null;
        try { body = await r.json(); } catch {}
        ops[ops.length - 1].status = r.status();
        ops[ops.length - 1].reply = body;
      }
    });

    const bundle = fs.readFileSync(path.join(root, 'client/build/main-B5fPZH1M.js'), 'utf8') +
      '\nexport const lootQA={game:()=>W,finish:Pc,save:Ys,doc:Jc,meta:()=>Kt(se.id),token:()=>se.token,' +
      'runKey:()=>Kt(se.id).runKey,claim:()=>Kt(se.id).claim};';
    await page.route('**/build/main-B5fPZH1M.js',
      r => r.fulfill({contentType: 'text/javascript', body: bundle}));

    await page.goto(url);
    await page.getByRole('button', {name: '我已有帳號', exact: true}).click();
    await page.locator('#sp-login [name=username]').fill(name);
    await page.locator('#sp-login [name=password]').fill(password);
    const logged = page.waitForResponse(r => r.url().endsWith('/api/login'));
    await page.locator('#sp-login button[type=submit]').click();
    assert.equal((await logged).status(), 200);
    await page.waitForFunction(() => {
      const b = document.getElementById('sp-play');
      return b && !b.disabled && !b.textContent.includes('載入');
    }, {}, {timeout: 45000});
    await page.locator('#sp-play').click();

    const start = page.getByRole('button', {name: '開始遊戲', exact: true});
    if (await start.isVisible()) await start.click();

    // The account already has the character, so the slot list offers it.
    // The slots are divs, not buttons: the name lives in .slot-name.
    const slot = page.locator('#slots .slot').filter({has: page.locator('.slot-name', {hasText: character.name})});
    await slot.first().waitFor({timeout: 20000});
    await slot.first().click();
    await page.locator('#btn-play').click();

    // The plaza: stand next to the captain and ask for a stage.
    await page.waitForFunction(() => {
      const l = window.__lobby;
      return !!(l && l.npcs && l.npcs.some(n => n.id === 'captain'));
    }, {timeout: 60000});
    await page.evaluate(() => {
      const l = window.__lobby;
      const c = l.npcs.find(n => n.id === 'captain');
      l.player.x = c.x; l.player.y = c.y + 60;
    });
    const talk = page.getByRole('button', {name: '與隊長交談 空格', exact: true});
    await talk.waitFor({timeout: 20000});
    await talk.click();
    await page.getByRole('button', {name: /普隆德拉原野/}).click();
    const started = page.waitForResponse(r => r.url().endsWith('/api/run') &&
      r.request().method() === 'POST', {timeout: 20000}).catch(() => null);
    await page.getByRole('button', {name: '出發', exact: true}).click();
    await page.getByRole('button', {name: '前往野外', exact: true}).click();
    const run = await started;
    assert.ok(run, 'The departure UI did not send its run request');
    assert.equal(run.status(), 200);
    const runReply = await run.json();
    console.log('run request answered:', JSON.stringify(runReply).slice(0, 200));

    await page.locator('#hud').waitFor({state: 'visible', timeout: 20000});
    await page.evaluate(async () => {
      window.lootQA = (await import('/build/main-B5fPZH1M.js')).lootQA;
    });
    await page.waitForTimeout(1500);

    const before = saves.length;
    // The run ends in death: the character earns job experience, so the
    // save of the character is the one the server checks.
    await page.evaluate(() => lootQA.finish(false));
    await page.waitForTimeout(6000);

    console.log('\n--- the save requests the client sent ---');
    for (const save of saves) {
      console.log('  status=%s keys=%s run=%s', save.status ?? '-',
        JSON.stringify(save.keys), JSON.stringify(save.run));
    }
    console.log('\n--- the operations the client sent ---');
    for (const op of ops) {
      console.log('  op=%s status=%s keys=%s', op.op, op.status ?? '-', JSON.stringify(op.keys));
    }

    const lastSave = saves[saves.length - 1];
    const loot = ops.filter(o => o.op === 'loot').pop();
    const text = await page.locator('#go-server-loot').innerText().catch(() => '');
    console.log('\n--- what the player sees ---');
    console.log('  ', text.replace(/\s+/g, ' ').slice(0, 200));
    // The server log of this run only: the log of the whole container
    // holds the refusals of the earlier runs, which would look like
    // failures of this one.
    const logLines = execFileSync('docker', [...COMPOSE, 'logs', '--no-color', '--since', logSince, 'web'],
      {cwd: root, encoding: 'utf8'}).split('\n');
    console.log('\n--- the server log of this run ---');
    console.log(logLines.filter(l => l.includes('rejected') ||
      l.includes('conflict')).join('\n'));
    console.log('page errors:', errors.length);

    // The settlement of a rank-2 character has to be accepted.  A save
    // that is refused with "bad" is what the player sees as a lost run,
    // so the save has to carry the run proof and the server has to
    // answer 200.
    const refused = saves.filter(s => s.status === 400 || s.reply?.error === 'bad');
    assert.equal(refused.length, 0,
      'the settlement of the rank-2 character must not be refused: ' +
      JSON.stringify(refused.map(s => ({status: s.status, error: s.reply?.error}))));
    assert.ok(lastSave, 'the client must have saved the character');
    assert.equal(lastSave.status, 200,
      'the save of the rank-2 character must be accepted: ' + JSON.stringify(lastSave.reply));
    assert.ok(lastSave.run, 'the save must carry the run proof');
    assert.ok(loot, 'the client must have sent the loot of the run');
    assert.equal(loot.status, 200,
      'the loot of the run must be accepted: ' + JSON.stringify(loot.reply));
    assert.equal(errors.length, 0, 'the page must not raise an error');
    // The player must not be shown a refusal.
    assert.ok(!/bad|失敗|錯誤|拒絕/.test(text),
      'the player must not be shown a refusal: ' + text);

    fs.writeFileSync(path.join(root, 'var/second-job-settlement.json'), JSON.stringify({
      saves: saves.map(s => ({status: s.status, keys: s.keys, run: s.run, error: s.reply?.error})),
      ops: ops.map(o => ({op: o.op, status: o.status, error: o.reply?.error})),
      text, pageErrors: errors,
    }, null, 2));
    console.log('\nPASS: the settlement of a rank-2 character is accepted;');
    console.log('      the save carries the run proof and the server answers 200.');
  } finally {
    await browser.close();
    console.log('\n--- the QA account is disposable; remove it ---');
    // The account is disposable, but the rows that point at it have to go
    // first: the foreign keys would refuse the delete of the account.
    for (const table of ['migrations', 'services', 'writes', 'names', 'runs', 'sessions']) {
      psql(`DELETE FROM localro.${table} WHERE account=${accountId}`);
    }
    console.log(psql('DELETE FROM localro.accounts WHERE id=' + accountId));
  }
})().catch(e => { console.error(e.stack); process.exit(1); });
