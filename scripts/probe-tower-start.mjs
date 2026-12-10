// Reproduces the Endless Tower start on the server side.
//
// The tower runs the game with the real engine but without a browser: the
// sprites come from the caller and the map comes from the assets.  The
// production log says the tower never starts:
//
//   tower_error stage=Could not find a source type for resource: [object Object]
//
// which is a PixiJS asset error, so this reproduces the start and prints
// where it comes from.
import './native-host.mjs';
import fs from 'node:fs/promises';
import {resolve, dirname} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const engine = await import(pathToFileURL(resolve(root, 'native-engine.mjs')).href);

const assets = resolve(root, 'client/assets');
const manifest = JSON.parse(await fs.readFile(resolve(assets, 'manifest.json'), 'utf8'));
const sheets = {};
for (const [key, path] of Object.entries(manifest.sprites)) {
  sheets[key] = JSON.parse(await fs.readFile(resolve(assets, path), 'utf8'));
}
const base = resolve(assets, 'maps/endless');
const meta = JSON.parse(await fs.readFile(resolve(base, 'map.json'), 'utf8'));
const mask = await fs.readFile(resolve(base, meta.collision.file));
const map = {...meta, walk: {w: meta.collision.w, h: meta.collision.h, mask: new Uint8Array(mask)},
  warps: meta.warps ?? [], fires: meta.fires ?? [], lights: meta.lights ?? [],
  name: 'endless', ambient: null};

const CHAR_ID = 'tower-probe-0';
function document() {
  const character = {id: CHAR_ID, slot: 0, name: 'Tower QA', job: 'swordsman',
    level: 50, jobLevel: 50, jobExp: 0, talents: {}, equipped: {},
    look: {gender: 'm', hair: 0, hairColor: 0, cloth: 0}};
  return {
    'characters.v1': JSON.stringify([character]),
    'account.v1': JSON.stringify({inventory: [], cards: {}, kafra: 0, materials: {}, unlocks: []}),
  };
}

const doc = document();
const info = engine.nativeTowerInfo(doc, CHAR_ID);
console.log('info:', JSON.stringify({char: info.char, max: info.max, eligible: info.eligible,
  progress: info.progress}));

try {
  const game = engine.nativeTower(doc, CHAR_ID, 12345, map, 1, sheets);
  console.log('tower started:', JSON.stringify({
    state: game.state, ticks: game.moveTicks,
    claim: engine.nativeTowerClaim(game),
  }));
} catch (error) {
  console.log('tower start failed:', error.message);
  console.log(error.stack);
}
process.exit(0);
