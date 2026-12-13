# The pyramid stage — a specification for the server side

Checked against the build of 2026-12-13 (`7e733d390`) and the rule file
of this repository.  Everything below is measured, not assumed: the
numbers come out of the build's own stage table and the engine's own
rules.

## 1. What is already here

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

## 2. What is missing, and why the stage cannot be played

**The stage table of the server has no pyramid.**  `client/rules.json`
has fourteen entries in `stages`; `pyramid` is not one of them.  The
server resolves a stage against that table, so a run of the pyramid is
refused before it starts.  The build's stage table has fourteen stages
too, and `pyramid` is not one of *those* either: the build keeps the
pyramid in its **story** table, next to `prt_castle` and `louyang`,
while the stages it can be played as are the other thirteen.

**The build's pyramid has no `map` field.**  Every other stage of the
build names its map (`gef_fild08`, `gef_fild09_sur`, `goblin_pit`,
`prt_throne`, `festival`, ...).  The pyramid names none.  The client
loads the map of a stage with `re.loadMap(m.map)`, and the map is
looked up in the asset manifest by that name.  The manifest has
`pyramid`, so the art is reachable — but nothing in the build asks for
it.

So the stage is **half defined**: the client knows what to fight and
the server has no stage to run it in.  Opening it is a decision about
what the stage *is*, not about wiring the art up.

## 3. The three decisions that have to be made first

### 3.1 Is the pyramid a stage of a run, or a story stage?

The build puts it in the story table, so the client never offers it as
a stage to pick.  Two ways to open it:

- **(a) As a story stage**, like `prt_castle`: the client plays it
  through the story protocol (`storyProtocol: 1`), the server settles
  it with `storyOffers` / `storyValidate`, and it is not a normal
  expedition.  This is the way the build means it to be.
- **(b) As an expedition stage**, by adding it to `stages`: the client
  would have to be changed as well, because the build does not offer
  it.

Option (a) needs no change to the client.  Option (b) needs one, and
that is a change to the official build, which this deployment does not
do for anything else.

**Recommended: (a).**  It is the build's own arrangement, and it does
not touch the official build.

### 3.2 Where does the map come from?

Under (a) the stage is a story stage, and the story stages that exist
are `prt_castle` (map `prt_throne`) and `sunken_story` (map
`sunken_deck`).  The map of the pyramid has to be named by something the
client reads.  Three ways:

1. **Give the build's pyramid a `map` field** — a one-line change to
   `client/build/main-B5fPZH1M.js` and the same line in
   `soul_linker-JI7_ZzFw.js` if it is there too, then re-sign the
   asset lock.  The stage would then load `maps/pyramid/map.json` from
   the overlay manifest.  This is the smallest change, and it changes
   the official build in one place, in a way that is testable.
2. **Add a second manifest of stages** — more machinery, more surface.
3. **Reuse the map of another stage** — the stage would play on the
   wrong ground.  Not acceptable.

**Recommended: 1.**  It is the same kind of change this deployment has
already made to the build (the tier-3 gate, the jewel settlement, the
philforge overlay), and it is one field.

### 3.3 What is the gate?

The build gives the stage `gsMin: 1200` and levels `41–50`.  That is a
**tier-3 stage with a Gearscore gate of 1200**, and the tier-3 gate
taxes it further: the requirement is `ceil(gsMin * (1 + 0.2 * conditions))`.

For scale, the measured numbers of this deployment:

| | GS |
|---|---|
| tier-2 Legendary set, bare | 399 |
| tier-3 Relic set, bare | 568 |
| tier-3 Relic set, one row of jewels | 614 |
| tier-3 Relic set, two rows of jewels | 661 |
| the other tier-3 stages | 280 / 310 / 340 |

So a player needs **1200 GS**, which is nearly twice a fully jewelled
Relic set.  The pyramid is meant to be the end of the tier-3 line, and
the gate says so.  Two questions follow:

- **Is 1200 reachable?**  A player has to raise the Gearscore of a
  single character far past anything this deployment has measured.
  The gate is the build's own, so keeping it is the honest default.
- **What does the stage give?**  This is the part that has to be
  answered before the stage is worth opening.  The other three tier-3
  stages have no special reward: the conditions of a tier-3 run are a
  pure threshold tax, and the measurements found no reward attached to
  them.  If the pyramid is the reward for the whole tier-3 line, it
  should **pay more than the three stages it replaces** — otherwise a
  player who can enter it has nothing to gain.

## 4. What a stage definition has to contain

The shape is taken from the tier-3 stages that work, and from the two
story stages that exist.

```json
"pyramid": {
  "bgm": "<a track of the imported set>",
  "map": "pyramid",
  "story": "pyramid_story",
  "bossHp": {...},
  "bosses": [{"id":"ghostring","t":180},{"id":"deviling","t":360}],
  "rare": {"id":"osiris","t":540},
  "waves": [...],
  "ramp": {...},
  "mobHp": ..., "mobAtk": ..., "mobDmg": ...,
  "hpClimb": ..., "mobCurve": ...,
  "runLength": ..., "start": ..., "jobCap": ..., "jobExp": ...,
  "gemExp": ..., "climb": ...
}
```

Notes on the parts that are not obvious:

- **`story` points at another stage.**  `sunken` points at `sunken_story`
  and `prt_castle` is its own story.  The pyramid needs a companion
  stage for the story protocol, the way `sunken_story` is one for
  `sunken`.
- **`rare` is the MVP.**  The rare boss of a stage is the one the
  incense makes appear; it is in neither the waves nor the boss list,
  and the server has to know it, because the client never drops from
  it otherwise.  `osiris` is the MVP of the stage.
- **`waves`** are the ordinary monsters of the stage, and the build
  names only two: `zombie` and `orc_skeleton`.  The imported sprites
  name four more (`mummy`, `ancient_mummy`, `isis`, `matyr`) and a
  `mimic`, so the waves are where the imported art is used.
- **`bosses`** are the minis.  The build gives `ghostring` and
  `deviling` no time of their own, so the times have to be chosen.
  The other tier-3 stages use 180 / 360 / 540 for their minis.
- **`runLength`** is when the meteor rain starts, not when the run
  ends.

## 5. What has to be settled about the drops

The rule file has no drops for two of the monsters of the stage:

| monster | drops in the rule file |
|---|---|
| `zombie` | `head_mid#2212`, `acc#2608` |
| `orc_skeleton` | **none** |
| `ghostring` (mini) | `head_top#2274`, `armor#2336` |
| `deviling` (mini) | `head_top#2255` |
| `osiris` (MVP) | **none** |

An ordinary monster with no drop is not an error in itself, but the
MVP of the stage dropping nothing means the stage gives no gear at all
beyond what the mobs drop.  Given that the gate is 1200 GS and the
stage is the end of the tier-3 line, the drops are part of the reward
and cannot be left empty by accident.

Also: the rule file gives `osiris` no `lootRolls`, so it drops one
piece, which is the official rule ("each boss drops at most one").

## 6. The unlock flow

- The story stages are unlocked by the story itself: the server grants
  the next story stage through `storyOffers` after a run, and the
  client's story protocol drives it.  The pyramid would be granted the
  same way, once the three tier-3 stages are done.
- The server also has a `pyramid` story entry already in `rules.json`
  — but the **server's** story table is `RULES['story']`, which is the
  *list of stages*, and the pyramid is in it.  What is missing is the
  stage the run is played in.
- `storyOffers` asks the engine, so the offer of the pyramid will come
  from the engine once the stage exists.

## 7. The work, in order

1. **Decide (a) or (b)** — story stage or expedition stage.  This
   decides everything else.  Recommended: (a).
2. **Decide the map question** — recommended: give the build's pyramid
   its `map` field, one line in the build, then re-sign the asset lock
   (the build is a local product, so the lock does not cover it, but
   the mirror check must still pass).
3. **Write the stage definition** in `client/rules.json` — the shape of
   section 4, with the waves, the minis, the times, the `map` and the
   `story` companion.
4. **Write the companion story stage** (`pyramid_story`) and the story
   script, if the story protocol needs one.
5. **Settle the drops** of the stage, especially the MVP.
6. **Write the server side**: the stage must be in `stages`, the run
   must be gated by 1200 GS, and the story protocol must apply.
7. **Test it**: a run of the pyramid on the QA stack
   (`docker compose -p coffee-survivors-qa -f compose.qa.yaml up -d`),
   with the gate refused below 1200 and accepted above it, and the
   story settlement granting what it should.  The QA stack has to be
   taken down with `down -v` afterwards.

## 8. What is not decided by this document

- **The difficulty of the stage.**  The gate of 1200 GS is the build's,
  but the difficulty curve of the stage (`mobHp`, `mobAtk`, `ramp`,
  `runLength`) is a design decision that has to be played, not derived.
- **The reward.**  What the stage gives in exchange for the three
  tier-3 stages it replaces.  Section 3.3 sets out the question; the
  answer is not a measurement.
- **Whether the stage is opened at all.**  Everything here is a
  specification for the case that it is.
