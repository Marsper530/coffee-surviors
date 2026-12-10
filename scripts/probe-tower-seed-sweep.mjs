// Sweeps the tower seed to find the runs the server refuses.
//
// The tower start works on the server and so does one replay of a real
// packet, but every production tower run dies with
//
//   tower_error stage=Could not find a source type for resource: [object Object]
//
// The seed is the only thing that differs between the two, so this walks
// a range of seeds and replays the same packet against each of them.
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

const docPath = process.argv[2] ?? '/tmp/tower-doc.json';
const packetPath = process.argv[3] ?? '/tmp/pkt-_JCdwh3-ziXk0j9imO2qRAEG7Nb0PEqb.json';
const count = Number(process.argv[4] ?? 60);
const doc = JSON.parse(await fs.readFile(docPath, 'utf8'));
const packet = JSON.parse(await fs.readFile(packetPath, 'utf8'))[0];
const charId = 'xtwpsxlcmx6xwahz';

// The server replays the moves the client sent.
function replay(game, packet) {
  game.replayMoves = [];
  const runs = packet.runs;
  for (let i = 0; i < runs.length; i += 3) {
    const [x, y, n] = runs.slice(i, i + 3);
    for (let k = 0; k < n; k++) game.replayMoves.push(x, y);
  }
  game.endless.scripted = packet.picks;
  const target = game.replayMoves.length / 2;
  while (game.moveTicks < target) {
    const before = game.moveTicks;
    game.tick(1 / 60);
    if (before === game.moveTicks) throw new Error('stalled');
  }
}

const fails = {};
let ok = 0;
for (let i = 0; i < count; i++) {
  const seed = 1 + Math.floor(Math.random() * 2147483646);
  try {
    const game = engine.nativeTower(doc, charId, seed, map, 1, sheets);
    replay(game, packet);
    ok++;
  } catch (error) {
    fails[error.message] = (fails[error.message] ?? 0) + 1;
  }
}
console.log(`${count} seeds: ${ok} ok, ${count - ok} failed`);
console.log('failures:', JSON.stringify(fails, null, 2));
process.exit(0);
