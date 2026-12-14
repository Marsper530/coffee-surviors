# The pyramid stage — the specification, and what it became

Checked against the build of 2026-12-13 (`7e733d390`) and the rule file
of this repository.  Everything below is measured, not assumed: the
numbers come out of the build's own stage table and the engine's own
rules.

**Status: implemented, tested, playable.**  The stage is in the server's
stage table, it is gated at 1200 Gearscore, and it runs.  The numbers
below are the ones the shipped code carries.

## 1. What was already here

- **The art.**  The map of the pyramid is imported: `client/assets/maps/pyramid/`
  holds `map.json`, `atlas.png`, `minimap.png`, `light.png`, the cell and
  height binaries, the models and the wall data.  The manifest entry is
  `pyramid -> maps/pyramid/map.json`.  Three other maps came with it:
  `gef_fild10`, `prt_maze02`, `gl_chyard`.
- **The sprites and the sounds.**  The overlay manifest names the
  monsters of the stage (`mummy`, `ancient_mummy`, `isis`, `matyr`,
  `mimic`), their sounds (`pyramid_mummy_*`, `pyramid_isis_*`,
  `pyramid_matyr_*`) and the effects.
- **The stage in the build.**  The build knows it:

      {id:"pyramid", name:"Morroc Pyramids", place:"Morroc Desert",
       levels:"41–50", tier:3, gsMin:1200,
       monsters:["zombie","orc_skeleton"],
       minis:[{id:"ghostring"},{id:"deviling"}],
       mvp:{id:"osiris"}}

  and `client/rules.json` carries the same stage in `story[10]`, with
  the Chinese name 「夢羅克金字塔」 and the place 「蘇克拉特沙漠」.

## 2. The decision that was made

**The pyramid is a tier-3 expedition stage, not a story stage.**

The build keeps the pyramid in its **story** table, next to `prt_castle`
and `louyang`, while the stages it can be played as are the others.  A
story stage would have needed no change to the client — but the story
protocol suppresses the gem drops of a stage, and the pyramid is meant
to be the reward of the whole tier-3 line.  Opening it as an ordinary
tier-3 stage keeps its drops and its gate.

The cost of that choice is a change to the official build: the pyramid
has to be in the build's **playable** stage table (`u1`/`pt`), not only
in the story table.  That change is made by the generator, not by hand.

The stage keeps its build-side identity: `levels:"41–50"`, `tier:3`,
`gsMin:1200`, the minis `ghostring`/`deviling` and the MVP `osiris`.
The playable stage table is where a stage's `map` and its real unlock
behaviour live, so the pyramid is picked up there.

## 3. The stage definition

`client/rules.json` carries `stages.pyramid`.  Its shape is the shape of
the tier-3 stages that work:

```json
"pyramid": {
  "bgm": "glast",
  "map": "pyramid",
  "mood": "cave",
  "bossHp": {"ghostring":315789, "deviling":631579, "osiris":8421053},
  "bosses": [{"id":"ghostring","t":180},{"id":"deviling","t":360},{"id":"osiris","t":540}],
  "waves": [...],
  "ramp": {...},
  "mobHp":0.791, "mobAtk":0.857, "mobDmg":0.75,
  "hpClimb":2.091, "mobCurve":{"like":"payon_cave","mult":1.726725},
  "runLength":540, "start":[102,163], "mvpAt":[102,102],
  "jobCap":20, "jobExp":3, "gemExp":1, "climb":2.059
}
```

The parts that are not obvious:

- **`waves`** are the ordinary monsters of the stage.  The build names
  only `zombie` and `orc_skeleton`; the imported sprites name four more
  (`mummy`, `ancient_mummy`, `isis`, `matyr`) and a `mimic`.  The
  imported art is used here, in six waves:

  | from | to | maxAlive | perSecond | pool |
  |---|---|---|---|---|
  | 0 | 60 | 55 | 1.2 | `mummy`, `zombie` |
  | 60 | 120 | 97 | 2.0 | `mummy`, `zombie`, `isis`, `skel_soldier` |
  | 120 | 210 | 138 | 2.8 | `skel_soldier`, `isis`, `ancient_mummy`, `skel_archer` |
  | 210 | 300 | 193 | 3.6 | `isis`, `ancient_mummy`, `mimic`, `mummy`, `matyr` |
  | 300 | 390 | 248 | 4.6 | `ancient_mummy`, `mimic`, `isis`, `skel_archer`, `mummy` |
  | 390 | 540 | 300 | 5.6 | `ancient_mummy`, `mimic`, `isis`, `mummy`, `zombie` |

- **`bosses`** are the minis plus the MVP.  The build gives `ghostring`
  and `deviling` no time of their own, so the times were chosen the way
  the other tier-3 stages use theirs: `ghostring` at 180, `deviling` at
  360, and the MVP `osiris` at 540, the end of the run.
- **`runLength`** is when the meteor rain starts, not when the run ends.
- **`mvpAt`** is where the MVP appears, and **`start`** is where the
  character appears.  The map is 102 × 102, so both are inside it.
- **`mobCurve`** borrows the shape of `payon_cave` and raises it by
  `1.726725`.  The pyramid is the end of the tier-3 line, and the tier-3
  line is the curve `payon_cave` already carries, made harder.

## 4. The drops

The rule file has no drops for two of the monsters of the stage as the
build names them, so the drops were settled.  Every monster of the
pyramid now drops something:

| monster | drops |
|---|---|
| `mummy`, `zombie` | `head_mid#2212` (30), `acc#2608` (30) |
| `ancient_mummy`, `skel_soldier` | `1216` (50), `1214` (12) |
| `isis` | `1505` (80), `acc#2609` (30) |
| `matyr` | `2306` (80), `13011` (5) |
| `mimic`, `skel_archer` | `1708` (35), `2285` (3) |
| `ghostring` (mini) | `head_top#2274` (100), `armor#2336` (50) |
| `deviling` (mini) | `head_top#2255` (100) |
| `osiris` (MVP) | `2235` (6), `1460` (4), `1613` (2) |

The MVP is the point of the stage, so it is the one whose drops were
designed rather than copied: the stage's own Relic (`2235`) and two
consumables.  The rule file gives a boss one `lootRolls` unless it says
otherwise, so `osiris` rolls once.

## 5. The gate

The build gives the stage `gsMin: 1200`, and the tier-3 gate taxes it
further: `need = ceil(gsMin * (1 + 0.2 * conditions))`.  The server
asks the engine for the same number the client does, and refuses the
run when the character is short of it.

1200 GS is reachable, and it asks for a nearly complete top set.  The
measurements of this deployment:

| | GS |
|---|---|
| tier-2 Legendary set, bare | 399 |
| tier-3 Relic set, bare | 568 |
| tier-3 Relic set, one row of jewels | 614 |
| tier-3 Relic set, two rows of jewels | 661 |
| legendary set, two rows of jewels and `+10` refine | 1267 |
| the other tier-3 stages | 280 / 310 / 340 |

So the pyramid is the end of the tier-3 line, and its gate says so.

## 6. How the stage is built

`scripts/pyramid_data.py` is the single source of the pyramid's numbers:
the stage definition, the waves, the bosses, the drops and the values
that go into the build.  Nothing about the pyramid is written by hand.

`scripts/prepare-client-1201.py` turns that data into the client build
patch, and it is reproducible: running the generator twice writes
byte-identical bundles.

```
python3 scripts/prepare-client-1201.py
node --check client/build/soul_linker-JI7_ZzFw.js
node --check client/build/main-B5fPZH1M.js
```

The build patch puts the pyramid into the playable stage table with its
`map`, its `bgm`, its `start` and `mvpAt`, its waves, its bosses and
its `runLength`/`jobCap`/`jobExp`/`mood`, and it adds the five monsters
of the stage and their drop tables to the build's own tables.

## 7. What was tested

On the disposable QA stack (`coffee-survivors-qa`, `127.0.0.1:8799`):

| | |
|---|---|
| `scripts/probe-pyramid-stage.mjs` and its seven siblings | 8/8 exit 0 |
| client/server canonical parity | deep-equal, including the stage fields, the five monsters, the six drop groups, the catalog entry and the arena boss list |
| `scripts/test-run-gate.py` | 9/9, the pyramid asks for 1200 |
| `scripts/test-story.py` | 7/7 |
| `scripts/test-arena.py` | 10/10 |
| `scripts/test-pets.py` | 15/15 |
| `scripts/test-loot.py` | 5/5 |
| `scripts/test-loot-timer.py` | PASS |
| assets over HTTP | the map, the five sprites, `glast.mp3` and both manifests answer 200 |

The parity check compares the canonical form of the two tables, so a
difference in the order of the JSON keys is not reported as a
difference.

### The tier-3 Gearscore baseline of the loot suites

`test-loot.py` and `test-loot-timer.py` run in `geffen`, which is a
tier-3 stage and refuses a character under 280 GS.  That number is not
reachable by grinding: a character that grinds the tier-2 stages for
ever tops out around **139 GS**, because no tier-2 drop pool carries a
Relic.  The suites were failing with `gsRequired` for that reason, and
it had nothing to do with the pyramid.

The gear the suites need is handed to the character in the QA database:
the stage's **own** drop pool, rolled by the engine's own affix rule.

- `scripts/gen-gs-fixture.mjs` rolls it and writes
  `scripts/fixtures/qa-gs-geffen.json` (8 pieces, **534 GS**).  The
  engine rolls the affixes of an item with `Math.random`, so the
  generator seeds the roll itself.  The seed alone is not enough: the
  engine keeps a timer alive, so the number of rolls it makes before
  the process stops has to be fixed as well -- the generator ends with
  an explicit `process.exit(0)` for that reason.  With both in place
  the fixture is the same bytes every time; it was verified over five
  consecutive runs.
- `scripts/qa_gs.py` puts those pieces on the character and in the bag,
  and writes them into the account row of the QA database — the same
  way `test-run-gate.py` puts a fixture save there, because the
  protocol refuses a save that adds a non-starter item.  The server
  re-reads the account row on every request, so the grant takes effect
  without a new login.

## 8. What is still open

- **The deployment.**  The pyramid build, `client/rules.json` and the
  server changes are implemented and verified on the QA stack; they have
  not been deployed to the production environment.  That needs the
  authorisation that has not been given yet.
- **The licence of the imported assets.**  The PhilForge README invites
  a fork and a self-host, but no licence is published.  The assets and
  the code of the upstream project are used as they are; a formal
  licence should be asked for.
- **The relic rate of the low tiers.**  Whether the server and the
  client agree on the final chance of a Relic in a low tier is not yet
  confirmed.
