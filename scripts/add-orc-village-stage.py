#!/usr/bin/env python3
"""Write the Orc Village stage into the server's own rule file.

`client/rules.json` is the server's copy of the tables of the build: the
same stage table, the same monster table, the same drop table and the
same catalog.  The client plays the tables of the build
(`client/build/*.js`, patched by `scripts/prepare-client-1201.py`) and
the server settles a run with the tables of this file, so both have to
hold the same stage.

The stage itself is defined once, in `scripts/orc_village_data.py`,
which both this script and the generator of the build read.  Nothing
here is a number of its own.

What this script writes

  * `stages.orc_village` -- the stage, the way the build holds a stage.
  * `monsters` -- the two newcomers of the stage, `orc_baby` and
    `orc_archer`.
  * `drops` -- the gear of the two newcomers, which is the gear of the
    role each of them replaces (`kobold_3` and `goblin_archer`), so
    that the stage gives the same loot as the roles it stands on.
  * `story` -- the catalog entry of the stage, the one the client shows
    as the card of the stage and the one the server reads the tier and
    the Gearscore requirement of.

Usage:
    python3 scripts/add-orc-village-stage.py [--dry-run]
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

import orc_village_data  # noqa: E402

RULES = ROOT / 'client/rules.json'


def build(rules):
    """The rule file with the stage in it.  Returns the new file."""
    stage = orc_village_data.stage()

    # The stage itself.
    rules['stages'][orc_village_data.CATALOG['id']] = stage

    # The newcomers of the stage.  The server looks the boss of a stage
    # up in this table (`RULES['monsters'][b['id']]`) and the drop
    # simulation of the build looks the gear of a mob up in the drop
    # table of the build, which is the same table.
    for monster in orc_village_data.MONSTERS:
        rules['monsters'][monster['id']] = dict(monster)

    # The gear of the two newcomers.  Every piece has to be an item the
    # rule file knows, or the settlement of a run would drop something
    # the server cannot price.
    for monster_id, source in orc_village_data.GEAR_SOURCES.items():
        if source not in rules['drops']:
            raise SystemExit(
                f'orc_village: the gear source {source} of {monster_id} '
                'is not in the rule file')
        rules['drops'][monster_id] = [dict(drop)
                                     for drop in rules['drops'][source]]

    # The catalog entry of the stage.  The build computes it from the
    # stage table (`sn`), so it is written here the same way: the
    # monsters of the stage are the monsters of its waves, its minis
    # are its bosses but the last, and its MVP is its last boss.
    #
    # The entry goes after `pyramid`, so the order of the catalog is the
    # order of the stages and the same order the client shows.  The
    # order is not cosmetic: the unlock of a stage asks for the MVP of
    # the stage before it, so an entry in front of `pyramid` would
    # change the requirement of a stage that is already deployed.
    entry = orc_village_data.catalog_entry()
    story = rules['story']
    after = orc_village_data.AFTER
    # The entry is placed after the stage it stands behind, and it is
    # placed there every time, so a rule file that already holds the
    # entry in the wrong place is corrected rather than kept.
    for index, existing in enumerate(story):
        if existing.get('id') == entry['id']:
            del story[index]
            break
    for index, existing in enumerate(story):
        if existing.get('id') == after:
            story.insert(index + 1, entry)
            break
    else:
        story.append(entry)

    return rules


def main():
    rules = json.loads(RULES.read_text('utf8'))
    rules = build(rules)

    stage = rules['stages'][orc_village_data.CATALOG['id']]
    print(f"stage {stage['map']}: {len(stage['waves'])} waves, "
          f"{len(stage['bosses'])} bosses, run {stage['runLength']}s, "
          f"tier-3 mult {stage['mobCurve']['mult']}")

    if '--dry-run' in sys.argv:
        print(json.dumps(stage, ensure_ascii=False, indent=1))
        return

    RULES.write_text(
        json.dumps(rules, ensure_ascii=False, indent=1, sort_keys=True), 'utf8')
    print(f'wrote {RULES.relative_to(ROOT)}')

    # The arena lists every boss of every stage of the build, so a new
    # stage adds its bosses to it.  The arena is written by its own
    # script, which has to run after this one.
    print('now run scripts/add-mvp-arena.py to refresh the arena')


if __name__ == '__main__':
    main()
