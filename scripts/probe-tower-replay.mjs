// Reproduces the Endless Tower replay that the production server refuses.
//
// The tower starts fine, but the production log says the run dies with
//
//   tower_error stage=Could not find a source type for resource: [object Object]
//
// which is a PixiJS asset error.  The client keeps playing on its own, so
// the player sees a run that ends with "the connection to the server was
// interrupted".  This replays the start and then ticks the game, the way
// the server does when the client sends its moves.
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

const docPath = process.argv[2];
const charId = process.argv[3] ?? 'xtwpsxlcmx6xwahz';
const doc = docPath ? JSON.parse(await fs.readFile(docPath, 'utf8')) : {
  'characters.v1': JSON.stringify([{id: charId, slot: 0, name: 'Tower QA', job: 'assassin',
    level: 50, jobLevel: 50, jobExp: 0, talents: {}, equipped: {},
    look: {gender: 'm', hair: 0, hairColor: 0, cloth: 0}}]),
  'account.v1': JSON.stringify({inventory: [], cards: {}, kafra: 0, materials: {}, unlocks: []}),
};

const info = engine.nativeTowerInfo(doc, charId);
console.log('info:', JSON.stringify({max: info.max, eligible: info.eligible, progress: info.progress}));

const game = engine.nativeTower(doc, charId, 4242, map, 1, sheets);
console.log('started, state =', game.state);

const ticks = Number(process.argv[4] ?? 60 * 30);
try {
  for (let i = 0; i < ticks; i++) game.tick(1 / 60);
  console.log('ticked', ticks, 'frames, state =', game.state);
  console.log('claim:', JSON.stringify(engine.nativeTowerClaim(game)));
} catch (error) {
  console.log('tick failed after', game.moveTicks, 'frames:');
  console.log('  message:', error.message);
  console.log(error.stack);
}
process.exit(0);
