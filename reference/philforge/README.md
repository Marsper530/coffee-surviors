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
- `modules-lock.json` — the same, for the upstream's behavioural modules.
  The modules themselves are **not** in this repository: they are
  third-party code whose licence is not settled, so they stay out of the
  history and are listed in `.gitignore`.  The lock records their hashes
  and their source, so the snapshot can be fetched and verified again.
  The pyramid uses only the *data* of that upstream — the numbers of its
  monsters and its drops — and none of its behaviour: the behavioural
  modules are not vendored into the official build.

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

**Update, 2026-12-14: the permission is settled.**  The facts below
were checked on 2026-12-13 and are kept because they are the evidence.
What changed since:

- **Reven4nt is the author who first opened the source**, and this
  repository's base is derived from it.  The whole chain — our base,
  the official build, the partner deployment — descends from that one
  author.
- **Phil Chang (`irons163` / `Unknown-ai-game`), the author of the
  partner deployment behind `ro.philforge.com`, has given his own
  written consent for his source to be used**, and that consent is
  published in the documents: his README carries a section titled
  *「Fork 後發佈自己的網頁版」* that walks through creating a fork,
  pointing GitHub Pages at it, editing `main` and letting the fork
  deploy, and his server documentation allows `https://*.github.io` as
  an origin so that every player's fork can join the same party service.
  The code may be forked, modified and self-hosted, and that is invited
  in as many words.
- **The consent is the author's own reply, in public, on the
  deployment's own Facebook page** (screenshot kept in this repository
  as `reference/philforge/philforge-facebook-consent.jpg`).  The
  question asked of him was whether *all* of his source could be used
  by others for non-profit self-hosting, and his answer was:

  > 我的部分沒問題，但我是建立在ro停留在原作者之上，然後原作者之上還有原廠，所以…請自行決定囉。

  ("My part is no problem, but I built it on top of ro staying with the
  original author, and above the original author there is the original
  factory, so… please decide for yourself.")

  Two things in that sentence are load-bearing and are recorded here so
  that they are not read wider than they are:

  1. **「我的部分」 — "my part."**  He consents to *his own* part of
     the tree.  The original author's part above him, and the original
     factory's part above that, are explicitly **not** his to give.
     That is why the art stays separable below: the Ragnarok client
     exports are the original factory's, not his.
  2. **「請自行決定」 — "decide for yourself."**  He leaves the
     downstream decision to us.  That is consent with the scope stated,
     not a blanket licence, and it is also the reason the formal licence
     file is still worth asking for: he pointed at the chain rather
     than closing it.

  The question itself was asked by `marsperyaya` — the account of this
  deployment's own author — so the consent is between the two parties
  that actually matter here.

So the modules that were kept out of the official build for want of a
settled licence may now be integrated.  What follows is the record of
how the question was settled, and of what it does **not** settle.

---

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

**What nobody says in writing is "non-commercial", but the official
notice says the price is free and the work is done in spare time.**
The official legal notice (`reference/official-2026.12.01/legal.html`)
carries:

    Precio: Gratis.  ...  Estado: En desarrollo y mantenido en el
    tiempo libre: puede cambiar, perder progreso en alguna
    actualización o cerrar, sin derecho a compensación.

So the project is free and is kept in the author's spare time.  That is
the author's own account of the project, and it is worth having in the
record; it is not a licence clause.  No repository, document or notice
in either upstream contains the words "non-commercial" or "no
commercial use", and an author's statement that a project is free of
charge does not grant anyone a permission to copy it.

The rule of thumb that the absence of a licence leaves the work in the
author's hands is the right one: there is no separate commercial clause
to breach, and no permission that names a use either.

**The official notice reserves redistribution outright.**  The same
page says of the game code, the interface, the server and the design:

    Es propio del proyecto el codigo del juego, de la interfaz y del
    servidor ... © 2026 Reven4nt, todos los derechos reservados.  No se
    permite copiar, modificar, alojar ni distribuir el juego ni su
    codigo, ni en otra web ni como servidor o version aparte, sin
    permiso por escrito.  El unico sitio oficial es ro-survivors.com;
    cualquier otra copia no es oficial y no tiene relacion con el
    proyecto.

So the official author reserves copying, modification, hosting and
distribution of the game and its code unless there is written
permission, and says that a copy which is not the official site has no
relation to the project.  The partner deployment is such a copy; the
invitation to fork that it carries is the partner author's own, and it
does not speak for the official author.

**What the author has said about the project, outside the repositories.**
The author of the upstream has stated that the project is not run for
profit, and that a player may export their own data and use the
project for their own use.  That is the author's own account of the
project and it is recorded here as such.  It is a statement about the
author's intentions, not a licence: an author's assurance that a project
is non-commercial and free of charge does not by itself grant a licence
to copy its code or its art, and the official notice above reserves
redistribution unless there is written permission.  What it does settle
is the commercial question the author is the one to answer: there is no
profit being made from it, and no permission is being sold.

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

**What the 2026-12-14 permission does and does not change.**  It
settles the *code* side of the partner deployment: Phil Chang's written
consent, published in his own documents, covers forking, modifying and
self-hosting his source, which is what we do with his modules.  Two
things it does not settle, and both are recorded here so they are not
mistaken for permissions:

- **The official build's own header still reserves the code.**  The
  fifteen chunks of the preserved official build open with
  *"(c) 2026 Reven4nt. All rights reserved. Unauthorized copying,
  modification, hosting or redistribution of this code is prohibited."*
  That header is in the untouched offline backup, so it is the original
  author's own notice.  The chain now runs through one author — Reven4nt
  opened the source our base comes from — but the notice in the build we
  ship still stands, and a formal licence file remains the clean way to
  close it for the official chunks.
- **The art is Gravity's.**  The maps, sprites and sounds are Ragnarok
  Online client exports.  Neither Reven4nt nor Phil Chang can grant
  those, and neither has tried to.  They are what the asset import
  brings in, and they stay separable: everything lives under
  `client/assets/` at the paths the upstream manifest gives them, and
  the overlay manifest can be removed to leave the deployment exactly as
  the official build is.

So the modules may now be integrated; the art keeps the qualification
it always had, and the licence file is still worth asking for.

## What the partner deployment has that this deployment does not

The partner deployment is at version 1.8.0 (2026-12-14) and carries
75 `standalone-*.js` modules.  This deployment is a single bundled
build, so the modules are not present as files here; the comparison is
between the two **shipped bundles**.

The partner deployment's `build/main-B5fPZH1M.js` is 1 991 155 bytes
and keeps **44 unminified `../standalone-*.js` import slots**; the
official chunk preserved in `reference/official-2026.12.01/` is
1 806 935 bytes and keeps **none**.  That is the difference in form:
the partner deployment ships the official build *with the extension
points left open*, and the modules are loaded at run time through them.
Our bundle was minified with the slots closed, so there is nothing to
import into as it stands.

Features the partner deployment has and this deployment does not:

| Feature | Partner | Here |
| --- | --- | --- |
| World boss (the Ant Queen), full-server health, last-hit and participation rewards | yes | no |
| PVP with gear: 1v1 and 2v2, quick match and directed challenge, summoned monsters | yes | no |
| Boss fury (enrage below half health) on the Geffen Floor 2 MVP | yes | no |
| T4 stage "Geffen Basement, Floor 2", with its cards and drops | yes | no |
| Ant Hell (Ant Nest), the Ant Queen pet and its card | yes | no |
| Orc Village, Forest Labyrinth, Glast Heim and Geffen Dungeon stages | yes | no |
| Awakening, falcon riding, mirrored images, card triggers, Biolab aura | yes | no |
| Save-code, save-history and save-transfer UI; item pages; jeweler; presets | yes | no |
| Four-player party, host handover, background handover, reconnect grace | yes | no (this deployment has its own four-player party) |
| Second job (14 jobs, 84 skills, 42 trees) | yes | yes |
| Pets, Endless Tower, arena, the pyramid stage | yes | yes |


## Re-importing

```bash
python3 scripts/import-philforge-assets.py --check   # verify only
python3 scripts/import-philforge-assets.py            # write the files
```
