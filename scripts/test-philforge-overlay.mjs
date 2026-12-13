// The assets of the upstream partner deployment, and the way the client and
// the server read them.
//
// The official asset manifest is a hashed file of the official site, and the
// mirror re-downloads it, so the extra assets cannot be written into it.
// They are published through a second manifest, and both the client and the
// server merge the two.
//
// The merge has one rule that matters: the official manifest keeps every
// value it has.  The upstream sprite of `osiris` is a second copy of the
// official one, and the official build asks for the official one.  A merge
// that let the upstream value win would replace a verified asset with a
// copy of it.
//
// This suite runs on the host against the generated engine: it writes no
// data anywhere and needs no database.
import './native-host.mjs';
import assert from 'node:assert/strict';
import {readFileSync, existsSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {resolve, dirname} from 'node:path';
import {fileURLToPath} from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const engine = await import(resolve(root, 'native-engine.mjs'));

const officialBytes = readFileSync(resolve(root, 'client/assets/manifest.json'));
const official = JSON.parse(officialBytes.toString('utf8'));
const overlay = JSON.parse(readFileSync(resolve(root, 'client/assets/manifest-philforge.json'), 'utf8'));
const merged = engine.nativeServerManifest();

// The official manifest is the file of the official site, untouched: the
// mirror verifies it against the hash the asset lock records.
const lock = JSON.parse(readFileSync(resolve(root, 'reference/assets-lock.json'), 'utf8'));
assert.equal(lock.files['assets/manifest.json'].size, officialBytes.length,
  'the official manifest must be the size the lock records');
assert.equal(lock.files['assets/manifest.json'].sha256,
  createHash('sha256').update(officialBytes).digest('hex'),
  'the official manifest must be the file of the official site');

// The official values win.
for (const category of ['sprites', 'icons', 'sounds', 'bgm', 'maps', 'items', 'cards']) {
  for (const [key, value] of Object.entries(official[category])) {
    assert.deepEqual(merged[category][key], value,
      `${category}.${key} must keep the official value`);
  }
}

// The overlay brings what the official manifest does not have.
assert.equal(merged.maps.pyramid, 'maps/pyramid/map.json', 'the pyramid map is reachable');
assert.equal(merged.sprites.mummy, 'sprites/pyramid/mummy.json', 'the pyramid sprites are reachable');
assert.ok(Object.keys(merged.sounds).length > Object.keys(official.sounds).length,
  'the upstream sounds are reachable');
assert.ok(Object.keys(merged.cards).length > Object.keys(official.cards).length,
  'the upstream cards are reachable');

// The upstream sprite of `osiris` is a copy of the official one under
// another path, and the official path is the one the build asks for.  The
// overlay therefore does not carry `osiris` at all: there is nothing for
// the merge to decide.
assert.equal(overlay.sprites.osiris, undefined, 'the overlay does not carry osiris at all');

// Every path the merged manifest names has to be on disk: a manifest that
// names a file that is not there is a 404 waiting for the player.
const missing = [];
for (const value of Object.values(merged)) {
  const walk = (node) => {
    if (typeof node === 'string') {
      if (/\.(?:json|png|jpg|jpeg|wav|mp3|ogg|svg|webp|bin|glb|gltf|wasm|woff2?)$/i.test(node)
          && node.includes('/')
          && !existsSync(resolve(root, 'client/assets', node))) missing.push(node);
    } else if (node && typeof node === 'object') {
      for (const item of Object.values(node)) walk(item);
    }
  };
  walk(value);
}
assert.deepEqual([...new Set(missing)], [], 'every path of the merged manifest has to be on disk');

console.log('philforge overlay: the official manifest keeps its values, the new assets are reachable');
process.exit(0);
