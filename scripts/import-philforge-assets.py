"""Import the extra assets of the upstream partner deployment, and keep them reachable.

The official 2026-12-01 build is preserved as it was published: its
`client/assets/manifest.json` is a hashed file of the official site, and
`scripts/mirror-official.py` re-downloads that file from the official
server.  Writing the new assets into it would therefore lose them on the
next mirror run, and it would break the hash the lock records.

So the new assets are imported as they are -- into `client/assets/`, at the
path the upstream manifest gives them -- and they are published through a
second manifest, `client/assets/manifest-philforge.json`.  That file holds
only what the official manifest does not have, and the client merges it
over the official one when it loads.  A key that the official manifest
already has keeps the official value: the official sprite of `osiris` is
the one the build asks for, and the upstream one is only a copy of it
under a different path.

The import is checked against `reference/philforge/assets-lock.json`:
every file is verified against its recorded hash before it is written,
and a file that is already there with the same bytes is left alone.

The upstream site is the GitHub Pages deployment of the partner's own
build of the game, and the assets come from the same game client the
official build was extracted from.  The licence of those assets is not
settled: see `reference/philforge/README.md`.

Developer tool: writes into `client/assets/`.  It never touches the
official manifest, the asset lock of the official build, or any data.
"""
import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'client/assets'
REFERENCE = ROOT / 'reference/philforge'
LOCK = REFERENCE / 'assets-lock.json'
UPSTREAM_MANIFEST = REFERENCE / 'manifest.json'
OVERLAY = ASSETS / 'manifest-philforge.json'
BASE = 'https://ro.philforge.com/'

# The categories the client reads out of the manifest.  Every one of them
# is a table of names, except `carts`, which is a list.
CATEGORIES = ('sprites', 'icons', 'sounds', 'bgm', 'maps', 'characters',
              'items', 'cards', 'equipment', 'carts', 'str', 'fxTextures')


def record(data):
    return {'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}


def is_missing(official, upstream):
    """The part of the upstream table the official manifest does not have.

    A table of names is compared key by key; a table of names inside a
    table of names (`characters.bodies`, `equipment.weapons`) is compared
    key by key as well, so a new job is picked up without the jobs of the
    official manifest being touched.  A key that exists on both sides is
    left to the official value, even when the two disagree: the build
    asks for the official one.
    """
    if isinstance(upstream, dict) and isinstance(official, dict):
        missing = {}
        for key, value in upstream.items():
            if key not in official:
                missing[key] = value
            elif isinstance(value, dict) and isinstance(official[key], dict):
                deeper = is_missing(official[key], value)
                if deeper:
                    missing[key] = deeper
        return missing
    if isinstance(upstream, list) and isinstance(official, list):
        return [item for item in upstream if item not in official]
    return {}


def overlay_manifest(official, upstream):
    """The overlay: what the client must learn beyond the official manifest."""
    overlay = {}
    for category in CATEGORIES:
        if category not in upstream:
            continue
        missing = is_missing(official.get(category), upstream[category])
        if missing:
            overlay[category] = missing
    return overlay


def fetch(url):
    request = urllib.request.Request(url, headers={'User-Agent': 'coffee-survivors-assets/1'})
    with urllib.request.urlopen(request, timeout=90) as response:
        return response.read()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true',
                        help='verify the imported files without writing anything')
    args = parser.parse_args()

    lock = json.loads(LOCK.read_text('utf8'))
    official = json.loads((ASSETS / 'manifest.json').read_text('utf8'))
    upstream = json.loads(UPSTREAM_MANIFEST.read_text('utf8'))

    written = 0
    identical = 0
    downloaded = 0
    problems = []
    for path, entry in sorted(lock['files'].items()):
        target = ASSETS / path
        expected = {'size': entry['size'], 'sha256': entry['sha256']}
        if target.exists():
            data = target.read_bytes()
            if record(data) == expected:
                identical += 1
                continue
            if args.check:
                problems.append({'path': path, 'error': 'the file on disk differs from the lock'})
                continue
            # A file of the official build is never replaced by an upstream
            # one: the official assets are the ones the build was verified
            # against.
            if path in official_paths(official):
                problems.append({'path': path, 'error': 'would replace an official asset'})
                continue
        if args.check:
            problems.append({'path': path, 'error': 'missing'})
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            try:
                data = fetch(entry['source_url'])
            except (urllib.error.URLError, OSError) as error:
                problems.append({'path': path, 'error': 'download failed: %s' % error})
                continue
            downloaded += 1
            if record(data) != expected:
                problems.append({'path': path, 'error': 'the downloaded file does not match the lock'})
                continue
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix='.philforge-',
                                         suffix='.part', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
        temporary.replace(target)
        written += 1

    overlay = overlay_manifest(official, upstream)
    if not args.check:
        OVERLAY.write_text(json.dumps(overlay, indent=1, ensure_ascii=False) + '\n', 'utf8')

    summary = {
        'locked_files': len(lock['files']),
        'already_there': identical,
        'written': written,
        'downloaded': downloaded,
        'overlay_categories': {k: len(v) for k, v in overlay.items()},
        'problems': problems,
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 1 if problems else 0


def official_paths(official):
    """The paths the official manifest points at."""
    paths = set()

    def walk(value):
        if isinstance(value, str):
            if '/' in value:
                paths.add(value)
        elif isinstance(value, dict):
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(official)
    return paths


if __name__ == '__main__':
    raise SystemExit(main())
