# PhilForge assets

The extra assets of the upstream partner deployment
(<https://ro.philforge.com/>), the GitHub Pages deployment of Phil Chang's
own build of the game, imported into `client/assets/`.

## What is here

- `manifest.json` — the upstream asset manifest, as published
  (SHA-256 `56028c2e470ff758db0de82cabda702a9fb5db3a39ff21270fb21686fde23067`).
- `assets-lock.json` — the hash of every imported file, with the URL it came
  from. `scripts/import-philforge-assets.py` verifies a file against this
  lock before it writes it.

## Why they are not in the official manifest

`client/assets/manifest.json` is the hashed manifest of the official
2026-12-01 build. `scripts/mirror-official.py` re-downloads that file from
the official server, so anything written into it is lost on the next mirror
run and the hash the lock records no longer matches.

The imported assets are therefore published through a second manifest,
`client/assets/manifest-philforge.json`, which holds only what the official
manifest does not have. The client merges the two when it loads; the
official manifest keeps every value it has, so an asset the official build
asks for is still the official one.

## Licence — not settled

The upstream repository publishes **no licence file**: there is no `LICENSE`,
no `COPYING`, no licence in the repository metadata, and none was ever
deleted from the history. That is not a grant of permission, and the
README asks for forks to be published rather than granting a licence to
reuse the work.

The assets are a separate question from the code. They are game art of
Ragnarok Online, exported from a game client, and the upstream build
publishes four stage maps, twenty sprites and eighty sounds that the
official site does not serve at all.

Two facts that keep this honest here:

- The upstream build is a build of the *same* official build
  (`7e733d390`), and most of its assets are the official ones, byte for
  byte. The import only adds the difference.
- The imported files stay separable. Everything lives under
  `client/assets/` at the paths the upstream manifest gives them, and the
  overlay manifest can be removed to leave the deployment exactly as the
  official build is.

A licence should be asked for before this is published beyond the
development machine: the upstream README gives `hello@ro-survivors.com`,
and a request for a licence file settles both the code and the art at
once. The alternative, which does not depend on the answer, is to export
the same assets from a game client the player owns, through an export
pipeline of our own.

## Re-importing

```bash
python3 scripts/import-philforge-assets.py --check   # verify only
python3 scripts/import-philforge-assets.py            # write the files
```
