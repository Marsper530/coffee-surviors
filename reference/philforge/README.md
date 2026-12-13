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

## Licence — what the upstream actually says

Checked on 2026-12-13 against both upstream repositories, their whole
history, every tag, and the GitHub API metadata.

**No licence file, in either of them.**  `hauserJr/coffee-surviors`
(the Coffee 1.0 server) and `Unknown-ai-game/ro-survivors-github-page`
(the partner deployment behind `ro.philforge.com`) publish no `LICENSE`,
no `COPYING`, no licence in the repository metadata, and neither ever
deleted one from its history.  The only licence files that ever appeared
in either history belong to vendored third-party code.

**What the partner deployment does say is an invitation to fork.**
Its README has a section titled *「Fork 後發佈自己的網頁版」* that walks
through creating a fork, pointing GitHub Pages at it, editing `main` and
letting the fork deploy, and its server documentation allows
`https://*.github.io` as an origin so that every player's fork can join
the same party service.  So: the code may be forked, modified and
self-hosted, and that is invited in as many words.

**What nobody says is "non-commercial".**  There is no such wording in
either repository, in any of their documentation, or in the legal notice
of the official build.  The rule of thumb that the absence of a licence
leaves the work in the author's hands is the right one; there is no
separate commercial clause to breach, and no permission that names a
use either.

**What the official build carries is stricter than the repositories.**
Every one of the fifteen chunks of the preserved official build
(`7e733d390`) opens with:

    RO Survivors (https://ro-survivors.com) - (c) 2026 Reven4nt.
    All rights reserved.  Unauthorized copying, modification, hosting or
    redistribution of this code is prohibited.

That header is in the untouched offline backup, so it is the official
author's own notice and not something the deployments added.  The
deployment repositories redistribute the build without it, which is a
fact about them and not a permission from anyone.  Two of the fifteen
chunks are modified in this repository: the main bundle (the tier-3
entry gate and the jewel settlement) and the shared bundle (the
overlay of the partner deployment).

**The assets are a separate question from the code.**  They are game art
of Ragnarok Online, exported from a game client, and the upstream build
publishes four stage maps, twenty sprites and eighty sounds that the
official site does not serve at all.  The Coffee 1.0 repository does not
carry them: `client/assets/maps/pyramid/` is empty there.  Whatever the
code repositories permit, neither of them grants anything over the art,
which is owned by Gravity.

Two facts that keep this separable here:

- The upstream build is a build of the *same* official build
  (`7e733d390`), and most of its assets are the official ones, byte for
  byte.  The import only adds the difference.
- The imported files stay separable. Everything lives under
  `client/assets/` at the paths the upstream manifest gives them, and the
  overlay manifest can be removed to leave the deployment exactly as the
official build is.

So the honest position is not "the licence forbids this" and not "the
licence allows this".  It is: the code may be forked, modified and
self-hosted by the invitation of the partner deployment, but no licence
file has ever been issued for either repository or for the art, and the
official build's own header reserves the code.  A licence file should be
asked for before this is published beyond the development machine.  The
upstream README gives `hello@ro-survivors.com`, and a request for a
licence file settles both the code and the art at once.  The alternative,
which does not depend on the answer, is to export the same assets from a
game client the player owns, through an export pipeline of our own.

## Re-importing

```bash
python3 scripts/import-philforge-assets.py --check   # verify only
python3 scripts/import-philforge-assets.py            # write the files
```
