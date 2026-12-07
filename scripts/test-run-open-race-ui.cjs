// The race between a run that ends and a run that is still being opened.
//
// `Z4` opens a run: it sets `ka` to the run it is asking the server for
// and clears `ka` when the answer arrives.  `hB` is the game's "this run
// is over" hook.  While the request is still in flight `hB` cannot do
// anything about the account, so it only marks the pending run as ended
// (`ka.ended = true`).
//
// The player dies in the meantime.  The character grows, and the save
// that carries that growth is the one the server checks: a second job
// character may only grow in a run the server can see, so the save has
// to carry the run as its proof.  While the run is still being opened
// there is no proof yet, so the save waits (`Ys` does nothing while
// `ka.ended`).
//
// The answer then arrives and the client stores the run id in the
// account state -- and that run is one the player already left.  The
// waiting save now goes out without the proof, so the server refuses it
// with "bad": the native engine names the field `character.growth`.  The
// player sees the refusal instead of the result of the run.
//
// The fix is the guard upstream shipped: after the answer arrives, if
// the run really did end while it was being opened, `hB` is called again.
// `ka` is null by then, so `hB` takes its normal path and moves the run
// from `run` to `claim` -- the proof the save needs.
//
// This drives the real client and the real server.  The run request is
// held back, the run is ended while it waits (through the game's own
// settlement function, `Rw`, which grows the character and calls `hB`),
// and the waiting save is left behind.  Then the answer is released and
// the save is inspected: it has to carry the run proof and the server
// has to answer 200.
//
// The suite also runs the same flow against the bundle *without* the
// guard.  That variant has to fail with "bad" -- otherwise this test
// would pass for the wrong reason and would not notice the guard being
// removed again.
//
// Requires a disposable deployment:
//   COFFEE_UI_URL=http://127.0.0.1:8799/ COFFEE_ISOLATED_TEST=1 \
//     node scripts/test-run-open-race-ui.cjs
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
const BUNDLE = path.join(root, 'client/build/main-B5fPZH1M.js');
const GUARD = 'g.ended&&hB(a),Di=0';
const STAGE = 'prontera';
const CHARACTER_NAME = 'Race QA';
const CHARACTER_ID = 'race-qa-mage';
// The real character: a copy of a player who has already turned their
// second job, with the talents they really had.
const REAL_FIXTURE = path.join(root, 'scripts/fixtures/second-job-assassin.json');
const REAL_CHARACTER_NAME = 'Race Real';
const REAL_CHARACTER_ID = 'race-real-assassin';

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

function removeAccount(accountId) {
  // The account is disposable, but the rows that point at it have to go
  // first: the foreign keys would refuse the delete of the account.
  for (const table of ['migrations', 'services', 'writes', 'names', 'runs', 'sessions']) {
    psql(`DELETE FROM localro.${table} WHERE account=${accountId}`);
  }
  psql(`DELETE FROM localro.accounts WHERE id=${accountId}`);
}

// The character the suite plays: a second job character, because that is
// where the missing run proof is refused.  A first job character may
// grow without a proof, so it would not notice anything.
function secondJobDoc() {
  const fixtures = JSON.parse(fs.readFileSync(path.join(root, 'var/starter-projections.json'), 'utf8'));
  const projection = fixtures.find(c => c.job === 'mage' && c.gender === 'm');
  assert.ok(projection, 'The starter projections must hold a mage');
  const doc = JSON.parse(JSON.stringify(projection.after));
  const characters = JSON.parse(doc['characters.v1']);
  const character = characters[0];
  character.id = CHARACTER_ID;
  character.name = CHARACTER_NAME;
  // The client reads the record of every character when it sums the
  // account up, so a character without one cannot even be loaded.
  character.record = {bestTime: 0, bestLevel: 1, bestKills: 0, totalKills: 0, runs: 0, wins: 0};
  character.createdAt = Date.now();
  // A first job at the top of its tree, with the promotion that asks
  // the server to make it a second job.
  character.jobLevel = 50;
  character.promotion = 'sage';
  doc['characters.v1'] = JSON.stringify(characters);
  return doc;
}

// The same race, but with a real character: one that has already turned
// its second job, with the talents it really had.  A synthetic character
// can hide a difference between the two rank-2 shapes -- the real one
// carries the talents of a second job, and the server checks those when
// the character grows.
function realCharacterDoc() {
  const doc = JSON.parse(fs.readFileSync(REAL_FIXTURE, 'utf8'));
  const characters = JSON.parse(doc['characters.v1']);
  const character = characters[0];
  assert.ok(character.localSecondJob,
    'The fixture must hold a character that has turned its second job');
  character.id = REAL_CHARACTER_ID;
  character.name = REAL_CHARACTER_NAME;
  doc['characters.v1'] = JSON.stringify(characters);
  return doc;
}

function servedBundle(variant) {
  const bundle = fs.readFileSync(BUNDLE, 'utf8');
  // The hooks are the game's own functions: `Rw` settles a run (it grows
  // the character and calls the "the run is over" hook `hB`), `st` reads
  // a character, `Ys` saves and `Kt` reads the account state.
  const exports = '\nexport const raceQA={' +
    'meta:()=>se?Kt(se.id):null,' +
    'char:id=>st(id),' +
    'endRun:(character,result)=>Rw(character,result),' +
    'save:()=>Ys()' +
    '};\n';
  if (variant === 'patched') {
    assert.equal(bundle.split(GUARD).length - 1, 1,
      'The bundle under test must carry the guard exactly once');
    return bundle + exports;
  }
  // The bundle as it was before the guard: the same bytes without it.
  const unguarded = bundle.replace(GUARD, 'Di=0');
  assert.notEqual(unguarded, bundle, 'The guard has to be removed for this variant');
  assert.equal(unguarded.split(GUARD).length - 1, 0);
  return unguarded + exports;
}

// The result of a run that ended in death: the character grows, the run
// is over.  This is what the game's own settlement does.
function endedRun() {
  return {
    time: 30, level: 2, kills: 5, bossKills: 0, mvps: [], stage: STAGE, win: false,
    loot: [], cards: [], eggs: [], baseExp: 0, jobExp: 30, killsBy: {poring: 5},
  };
}

async function playVariant(variant, characterKind = 'synthetic') {
  const name = 'raceqa' + crypto.randomBytes(4).toString('hex');
  const password = crypto.randomBytes(16).toString('hex');
  const real = characterKind === 'real';
  const doc = real ? realCharacterDoc() : secondJobDoc();
  const characterName = real ? REAL_CHARACTER_NAME : CHARACTER_NAME;
  const characterId = real ? REAL_CHARACTER_ID : CHARACTER_ID;

  const inserted = psql(
    "INSERT INTO localro.accounts(name,password_hash,doc) VALUES" +
    "('" + name + "','" + passwordHash(password) + "',$body$" + JSON.stringify(doc) +
    "$body$::jsonb) RETURNING id;");
  const accountId = inserted.split('\n')[0].trim();
  assert.match(accountId, /^\d+$/, 'The QA account must have been created');

  const browser = await chromium.launch({channel: 'chrome', headless: true});
  const saves = [], dialogs = [], errors = [];
  try {
    const page = await browser.newPage({viewport: {width: 1480, height: 1050}, locale: 'zh-TW'});
    await page.addLocatorHandler(page.getByRole('button', {name: '現在不要', exact: true}), b => b.click());
    page.on('pageerror', e => errors.push(e.stack));
    page.on('dialog', async d => {dialogs.push(d.message()); await d.dismiss();});
    page.on('request', r => {
      if (r.url().endsWith('/api/save') && r.method() === 'PUT') {
        let body = null;
        try { body = r.postDataJSON(); } catch {}
        saves.push({keys: body ? Object.keys(body) : [], run: body?.run ?? null,
          rk: body?.rk ?? null, rev: body?.rev ?? null});
      }
    });
    page.on('response', async r => {
      if (r.url().endsWith('/api/save') && r.request().method() === 'PUT' && saves.length) {
        let body = null;
        try { body = await r.json(); } catch {}
        saves[saves.length - 1].status = r.status();
        saves[saves.length - 1].error = body?.error ?? null;
      }
    });

    // The run request is held back, so the game is still opening the run
    // when the run is declared over.
    let announceRun = null, releaseRun = null;
    const runArrived = new Promise(resolve => {announceRun = resolve;});
    const gate = new Promise(resolve => {releaseRun = resolve;});
    await page.route('**/api/run', async route => {
      announceRun();
      await gate;
      await route.continue();
    });

    await page.route('**/build/main-B5fPZH1M.js',
      r => r.fulfill({contentType: 'text/javascript', body: servedBundle(variant)}));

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
    const slot = page.locator('#slots .slot').filter({has: page.locator('.slot-name', {hasText: characterName})});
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

    // The request is on its way but held back: the run is being opened.
    await runArrived;
    await page.evaluate(async () => {
      window.raceQA = (await import('/build/main-B5fPZH1M.js')).raceQA;
    });

    // The run ends while the server is still opening it.  The game's own
    // settlement does this: it grows the character and calls the "the run
    // is over" hook, which finds the run that is being opened and marks
    // it as ended.
    const growth = await page.evaluate(([id, result]) => {
      const character = window.raceQA.char(id);
      if (!character) throw new Error('the character is not loaded');
      const before = {jobLevel: character.jobLevel, jobExp: character.jobExp};
      window.raceQA.endRun(character, result);
      return {before, after: {jobLevel: character.jobLevel, jobExp: character.jobExp}};
    }, [characterId, endedRun()]);
    console.log(`[${variant}] the character grew: jobLevel ${growth.before.jobLevel} -> ${growth.after.jobLevel}, jobExp ${growth.before.jobExp} -> ${growth.after.jobExp}`);
    console.log(`[${variant}] character: ${characterName} (${characterKind})`);
    assert.notDeepEqual(growth.after, growth.before, 'The character has to grow in the run');

    // The save that carries that growth waits: the run is still being
    // opened, so there is no proof to send yet.
    const beforeRace = saves.length;
    await page.evaluate(() => window.raceQA.save());
    await page.waitForTimeout(1200);
    const during = saves.length - beforeRace;
    console.log(`[${variant}] saves while the run was being opened: ${during}`);

    // Now the answer arrives.
    releaseRun();
    const run = await started;
    assert.ok(run, 'The departure UI did not send its run request');
    assert.equal(run.status(), 200);
    const runReply = await run.json();
    assert.ok(runReply.run, 'The run must have an id');
    console.log(`[${variant}] run ${runReply.run}`);

    // The account state after the race.
    const meta = await page.evaluate(() => window.raceQA.meta());
    console.log(`[${variant}] account state: run=${meta.run ?? '-'} claim=${meta.claim ?? '-'}`);

    // The waiting save goes out now.
    const before = saves.length;
    await page.evaluate(() => window.raceQA.save());
    await page.waitForTimeout(2500);

    const mine = saves.slice(before);
    console.log(`[${variant}] the save of the grown character:`);
    for (const save of mine) {
      console.log(`  status=${save.status ?? '-'} error=${save.error ?? '-'} run=${JSON.stringify(save.run)} keys=${JSON.stringify(save.keys)}`);
    }
    console.log(`[${variant}] dialogs: ${JSON.stringify(dialogs)}`);
    console.log(`[${variant}] page errors: ${errors.length}`);

    return {meta, saves: mine, during, dialogs, errors, runId: runReply.run};
  } finally {
    await browser.close();
    console.log(`[${variant}] the QA account is disposable; remove it`);
    removeAccount(accountId);
  }
}

(async () => {
  const patched = await playVariant('patched');

  // The save that had to wait must really have waited.
  assert.equal(patched.during, 0,
    'While the run is being opened the save has to wait for the proof');

  // The guard has to be what makes the difference.
  assert.equal(patched.meta.run, undefined,
    'A run that ended while it was being opened must not stay in the account state');
  assert.equal(patched.meta.claim, patched.runId,
    'The finished run has to be kept as the proof the save needs');
  const refused = patched.saves.filter(s => s.status === 400 || s.error === 'bad');
  assert.equal(refused.length, 0,
    'The save of the grown character must not be refused: ' + JSON.stringify(refused));
  assert.ok(patched.saves.some(s => s.run === patched.runId),
    'The save has to carry the run proof: ' + JSON.stringify(patched.saves));
  assert.equal(patched.dialogs.length, 0,
    'The player must not be shown a refusal: ' + JSON.stringify(patched.dialogs));

  const unguarded = await playVariant('unguarded');
  assert.equal(unguarded.meta.run, unguarded.runId,
    'Without the guard the stale run stays in the account state');
  assert.equal(unguarded.meta.claim, undefined,
    'Without the guard there is no proof for the save');
  const broken = unguarded.saves.filter(s => s.status === 400 || s.error === 'bad');
  assert.ok(broken.length > 0,
    'Without the guard the save of the grown character must be refused');

  // The same race, with a character that has really turned its second
  // job.  A synthetic character can hide a difference between the two
  // rank-2 shapes: the real one carries the talents of a second job, and
  // the server checks those when the character grows.
  console.log('\n--- the same race, with the real character ---');
  const realPatched = await playVariant('patched', 'real');
  assert.equal(realPatched.during, 0,
    'While the run is being opened the save has to wait for the proof');
  assert.equal(realPatched.meta.run, undefined,
    'A run that ended while it was being opened must not stay in the account state');
  assert.equal(realPatched.meta.claim, realPatched.runId,
    'The finished run has to be kept as the proof the save needs');
  const realRefused = realPatched.saves.filter(s => s.status === 400 || s.error === 'bad');
  assert.equal(realRefused.length, 0,
    'The save of the real character must not be refused: ' + JSON.stringify(realRefused));
  assert.ok(realPatched.saves.some(s => s.run === realPatched.runId),
    'The save of the real character has to carry the run proof: ' + JSON.stringify(realPatched.saves));
  assert.equal(realPatched.dialogs.length, 0,
    'The player must not be shown a refusal: ' + JSON.stringify(realPatched.dialogs));

  const realUnguarded = await playVariant('unguarded', 'real');
  const realBroken = realUnguarded.saves.filter(s => s.status === 400 || s.error === 'bad');
  assert.ok(realBroken.length > 0,
    'Without the guard the save of the real character must be refused too');

  console.log('\nPASS: a run that ends while it is being opened keeps its proof,');
  console.log('      the save carries it and the server answers 200; without the');
  console.log('      guard the same save is refused with "bad".');
  console.log('      The same holds for a character that has really turned its');
  console.log('      second job.');
})().catch(e => { console.error(e.stack); process.exit(1); });
