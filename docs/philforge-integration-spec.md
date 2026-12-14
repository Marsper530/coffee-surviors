# Integrating the partner deployment's features — the specification

Written on 2026-12-14, after the permission was settled and after the
two deployments were compared file by file.  Everything below is
measured, not assumed: the byte counts, the import counts and the
feature lists come out of the two shipped bundles and the two
repositories.

## 1. The permission

**The chain has one author at the top, and the permission is written
down.**

- **Reven4nt is the author who first opened the source**, and this
  repository's base is derived from it.  The whole chain — our base,
  the official build, the partner deployment — descends from that one
  author.
- **Phil Chang (`irons163` / `Unknown-ai-game`), the author of the
  partner deployment behind `ro.philforge.com`, has given his own
  written consent for his source to be used**, and the consent is
  published in his documents: his README carries *「Fork 後發佈自己的
  網頁版」*, which walks through creating a fork, pointing GitHub Pages
  at it, editing `main` and letting the fork deploy; and his server
  documentation allows `https://*.github.io` as an origin so every
  player's fork can join the same party service.  Forking, modifying
  and self-hosting are invited in as many words.

What the permission does **not** settle, kept here so it is not
mistaken for one:

- **The official build's own header still reserves the code.**  Every
  chunk of the preserved official build opens with *"(c) 2026
  Reven4nt. All rights reserved. Unauthorized copying, modification,
  hosting or redistribution of this code is prohibited."*  That header
  is in the untouched offline backup, so it is the original author's own
  notice.  A formal licence file is still the clean way to close it.
- **The art is Gravity's.**  The maps, sprites and sounds are Ragnarok
  Online client exports.  Neither Reven4nt nor Phil Chang can grant
  those, and neither has tried to.  They stay separable: everything
  lives under `client/assets/` at the paths the upstream manifest gives
  them, and the overlay manifest can be removed to leave the deployment
  exactly as the official build is.

## 2. The shape of the two deployments

The partner deployment is at **1.8.0 (2026-12-14)** and carries **75
`standalone-*.js` modules**.  This deployment is a single bundled
build.  The comparison is therefore between the two **shipped
bundles**.

| | Partner (`ro.philforge.com`) | Here (`8787`) |
| --- | --- | --- |
| `build/main-B5fPZH1M.js` | 1 991 155 bytes | 1 821 646 bytes (modified) |
| preserved official chunk | 1 806 935 bytes | 1 806 935 bytes |
| unminified `../standalone-*.js` import slots in the main bundle | **45** | **0** |
| `standalone-*.js` files present in the frontend directory | 75 | 0 |
| source branches | `dev` (development), `main`/`published` (releases) | — |

**The difference in form is the whole problem.**  The partner
deployment ships the official build *with the extension points left
open*: the main bundle keeps 45 named `import` statements pointing at
`../standalone-*.js`, and the modules are loaded at run time through
them.  Our bundle was minified with the slots closed — it has no
`import` statement at all, so there is nothing to import into as it
stands.

**Both are the same build.**  The partner's bundle carries the same
stage table, the same pets, the same tower, the same pyramid, and its
extra volume is the three-dimensional layer and the module call sites.
A spot check over the long lines of both files finds 676 of the
partner's 927 long lines present in ours; the 251 that are not are the
three-dimensional layer, the module glue and the module bodies.

## 3. What the partner deployment has that this deployment does not

| Feature | Partner | Here |
| --- | --- | --- |
| World boss (the Ant Queen), full-server health, last-hit and participation rewards | yes | no |
| Ant Hell (Ant Nest), the Ant Queen pet and its card | yes | no |
| PVP with gear: 1v1 and 2v2, quick match and directed challenge, summoned monsters | yes | no |
| Boss fury (enrage below half health) on the Geffen Floor 2 MVP | yes | no |
| T4 stage "Geffen Basement, Floor 2", with its cards and drops | yes | no |
| Orc Village, Forest Labyrinth, Glast Heim and Geffen Dungeon stages | yes | no |
| Awakening, falcon riding, mirrored images, card triggers, Biolab aura | yes | no |
| Save-code, save-history and save-transfer UI; item pages; jeweler; presets | yes | no |
| Advanced outfits and advanced skill names | yes | no |
| Four-player party, host handover, background handover, reconnect grace | yes | no (this deployment has its own four-player party) |
| Second job (14 jobs, 84 skills, 42 trees) | yes | yes |
| Pets, Endless Tower, arena, the pyramid stage | yes | yes |

## 4. The route in, and why it is not "copy the files"

Copying the 75 modules into `client/` would not work on its own, and the
reason is worth writing down before anyone tries it.

**The direction of the dependency is one way.**  The main bundle
**imports** named exports from the modules; the modules do **not**
import anything from the main bundle.  Checked on the `dev` branch:
`standalone-pyramid.js`, `standalone-boss-fury.js` and
`standalone-duel.js` import nothing from `build/main-*.js` at all —
`standalone-ant-hell.js` imports one constant from
`standalone-world-boss-protocol.js`, and that is all.  The modules are
plain function libraries that receive the live game object as an
argument:

    // in the partner's main bundle
    import { updatePyramidPartyFlow, pyramidPartyChaseTarget } from "../standalone-pyramid.js";

    // and the call sites, in the same two places we already patch
    updateEnemies(e,t){ ... updatePyramidPartyFlow(this); ... }
    chaseTarget(e){ ... s = pyramidPartyChaseTarget(this,e) ?? s; ... }

That is the same shape as what this deployment already does.  Our
`scripts/party-flow.mjs` is written against the very same two anchors:
`localPartyFlowUpdate` replaces `updatePyramidPartyFlow`, and
`localPartyFlowDirFor` replaces `pyramidPartyChaseTarget`.  **We
already wrote this integration by hand** — for the party flow field,
and it passes in a real party run.

So the integration is not "re-open 45 slots".  It is: add the module
file, add one `import` line, and add the call sites.  Three routes
follow, and only one of them is worth taking.

### Route A — take the partner's bundle wholesale

Replace our `build/main-B5fPZH1M.js` with the partner's, and take their
75 modules with it.

- *For:* every feature arrives at once, already working, already
  proven by them.
- *Against:* it discards **all** of this deployment's own work — the
  pyramid stage, the arena, the four-player party, the tower, the
  second job, the native engine and every rule fix since 12-01 — and it
  would also drag in their deployment assumptions (their lobby server,
  their Supabase chat, their party service at `party.philforge.com`).
  It also means shipping their build, not ours.

**Rejected.**  It trades the whole deployment for a feature list.

### Route B — add the modules to our own bundle, one feature at a time

Take our bundle as it is, and for each feature: add the module file
under `client/`, add the one `import` line, and add the call sites.
Our own bundle stays ours, with every fix in it, and each feature
arrives testable on its own.

- *For:* our bundle keeps every fix; nothing is discarded; the
  difference from the partner's build is exactly the difference we
  intend, and each of our anchors is verified against **our** bundle,
  the same way `scripts/anchor-map-1201.py` already does.
- *Against:* the call sites are in minified code, so each one needs an
  anchor verified against our bundle; and a module that reaches into
  the game's internals may depend on a shape our bundle has changed.
  That is checked per module, not assumed.

**This is the route.**  It is the same shape of work as the 12-01
upgrade, and the same verification discipline applies.

### Route C — implement each feature ourselves

What was already done for the party flow field, and it is the fallback
for any module whose call sites do not survive our bundle's changes.

- *For:* no dependency on the partner's build shape at all.
- *Against:* far more work per feature, and it throws away their
  reviewed logic.

**Rejected as the default**, kept as the route for features whose
binding does not hold.

## 5. The order of work

The features are not equal.  Some are pure client behaviour over a
stage we already have; some need a server; one needs a shared service.
The order below goes from "no server, no new data" to "a service of its
own".

**Step 1 — Re-open the slots and prove the binding.**  Add the 45
`import` statements to our bundle, with the modules absent, and prove
the game still boots.  Then add **one** module — the smallest that
exports something we already want — and prove it binds and runs.
Nothing else is attempted until this works.  This is the step that
either makes the whole plan cheap or kills it, so it goes alone.

**Step 2 — The features that are client behaviour over data we already
have.**  Boss fury, card triggers, mirrored images, the Biolab aura,
advanced skills and names, awakening, the falcon, presets, item pages,
the jeweler.  Each is a module plus a mount point, and each is
testable in the browser without a server change.

**Step 3 — The stages.**  Orc Village, Forest Labyrinth, Glast Heim,
Geffen Dungeon, Geffen Basement Floor 2, Ant Hell.  Each brings a map,
sprites, sounds and a stage entry.  The map and sprite art is what
`scripts/import-philforge-assets.py` already imports; the stage entry
has to be written into our rule file, the way `scripts/pyramid_data.py`
does for the pyramid.

**Step 4 — The PVP and duel protocol.**  This is not a client feature.
It needs an authoritative service, a protocol, a room lifecycle and
the anti-cheat stance this deployment already has to take for its own
party.  It is the largest piece of work and it is deliberately last of
the gameplay features.

**Step 5 — The world boss.**  It needs a service that holds a
full-server health pool across every session, which is a different
kind of thing from this deployment's party service: the party service
holds a room, the world boss holds a global.  It also brings a pet, a
card and a set of rewards, each of which touches the settlement path
that this deployment already changed.

**Step 6 — The save fidelity work.**  The partner's save code,
save history and save transfer are three modules and a format, and the
format has to survive the server's own save path, which refuses a save
that adds a non-starter item.  This is the same constraint the pyramid
fixture ran into.

## 6. The rules that stay in force

- The pyramid must keep coming from `scripts/pyramid_data.py`; the
  generator is the only thing that may write into `client/build/`.
- The native engine and the server files are `COPY`ed into the image,
  so a change to them needs a rebuild and a restart, not a restart
  alone.
- The production database is read-only.  Every test that writes runs
  against the one-off QA compose project, and the QA stack is torn down
  with `down -v` afterwards.
- The production environment needs a real-player pass; an automated
  pass on the QA stack does not replace it.
- The assets stay separable.  If the overlay manifest is removed, the
  deployment is exactly the official build.

## 7. What is still open

- **The licence file.**  The permission is settled for the partner's
  source; a licence file for the official chunks, and for the art, is
  still worth asking for.  The upstream README gives
  `hello@ro-survivors.com`.
- **The art.**  Gravity's, and no permission in this chain covers it.
- **Which features to take.**  The list in §3 is what exists, not what
  this deployment should take.  Some of it may not fit — the partner's
  party, lobby and chat are built on their own services, and this
  deployment has its own four-player party that already passes its
  regression.  The order in §5 is a proposal, not a decision.
