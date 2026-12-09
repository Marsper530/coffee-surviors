// The asset manifest of the build, on the server.
//
// The browser loads the manifest in the browser: the asset manager fetches
// `manifest.json` and the rules read the names of the items, of the cards
// and of the equipment out of it while they build the summary of a
// character -- the label of every affix of every piece of gear is written
// there.
//
// The server-side engine has no browser, so the manifest was never loaded
// and `Ma.manifest` stayed `undefined`.  The read of `manifest.items` then
// threw a TypeError, every settlement of a character that wears a piece of
// gear with an affix was refused with it, and the server could only log
// "native_rejected code=native reason=-" without a reason, because a
// TypeError is not one of the reasons the engine names.
//
// The file that is read is the one the client is served, so the names are
// the names of the build.
//
// The manifest is read once, when the engine is loaded, and a deployment
// whose manifest cannot be read falls back to empty tables instead of
// failing: the labels of the gear then read "#1202" rather than the name of
// the item, which is what the server already showed, and a settlement is
// never refused over a label.
//
// `re` is the asset manager of the build in both the 11-30 and the 12-01
// engine -- the local name of the `Ma` export of the shared bundle -- so
// this file needs no renaming for either build.
import {readFileSync} from "node:fs";

// The manifest sits next to the engine in the image (`/app/client/assets`)
// and one level up from the probes, which write their engine into `var/`.
const MANIFEST_CANDIDATES = [
  "./client/assets/manifest.json",
  "../client/assets/manifest.json",
];

const EMPTY_MANIFEST = {sprites: {}, icons: {}, sounds: {}, bgm: {}, maps: {},
                        characters: {}, items: {}, cards: {}, equipment: {},
                        carts: [], str: {}, fxTextures: {}};

function nativeReadServerManifest() {
  for (const candidate of MANIFEST_CANDIDATES) {
    let text;
    try {
      text = readFileSync(new URL(candidate, import.meta.url), "utf8");
    } catch (error) {
      if (error && error.code === "ENOENT") continue;
      throw error;
    }
    // A manifest that cannot be parsed is a broken deployment, not a
    // missing file: say so instead of settling with no names.
    return JSON.parse(text);
  }
  return null;
}

const serverManifest = nativeReadServerManifest() ?? EMPTY_MANIFEST;
if (!serverManifest.items) serverManifest.items = {};

if (!serverManifest.items || Object.keys(serverManifest.items).length === 0) {
  process.stderr.write("native_manifest_missing path=client/assets/manifest.json\n");
}

// The manifest of the asset manager, so the rules can read the names out of
// it.  This is the very object the browser fills with `load()`.
re.manifest = serverManifest;

export function nativeServerManifest() {
  return serverManifest;
}
