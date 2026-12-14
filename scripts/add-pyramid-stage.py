#!/usr/bin/env python3
"""Write the Morroc Pyramid stage into the server's own rule file.

`client/rules.json` is the server's copy of the tables of the build: the
same stage table, the same monster table, the same drop table and the
same catalog.  The client plays the tables of the build
(`client/build/*.js`, patched by `scripts/prepare-client-1201.py`) and
the server settles a run with the tables of this file, so both have to
hold the same stage.

The stage itself is defined once, in `scripts/pyramid_data.py`, which
both this script and the generator of the build read.  Nothing here is
a number of its own.

What this script writes

  * `stages.pyramid` -- the stage, the way the build holds a stage.
  * `monsters` -- the five monsters of the stage.
  * `drops` -- the gear of those five monsters, and the gear of the
    MVP of the stage.
  * `story` -- the catalog entry of the stage, the one the client shows
    as the card of the stage and the one the server reads the tier and
    the Gearscore requirement of.

Usage:
    python3 scripts/add-pyramid-stage.py [--dry-run]
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pyramid_data  # noqa: E402

RULES = ROOT / 'client/rules.json'


def build(rules):
    """The rule file with the pyramid in it.  Returns the new file."""
    stage = pyramid_data.stage()

    # The stage itself.
    rules['stages'][pyramid_data.CATALOG['id']] = stage

    # The monsters of the stage.  The server looks the boss of a stage
    # up in this table (`RULES['monsters'][b['id']]`) and the drop
    # simulation of the build looks the gear of a mob up in the drop
    # table of the build, which is the same table.
    for monster in pyramid_data.MONSTERS:
        rules['monsters'][monster['id']] = dict(monster)

    # The gear of the stage.  Every piece has to be an item the rule
    # file knows, or the settlement of a run would drop something the
    # server cannot price.
    for monster_id, drops in pyramid_data.DROPS.items():
        for drop in drops:
            if str(drop['id']) not in rules['items']:
                raise SystemExit(
                    f'pyramid: the item {drop["id"]} of {monster_id} is not '
                    'in the rule file')
        rules['drops'][monster_id] = [dict(drop) for drop in drops]

    # The catalog entry of the stage.  The build computes it from the
    # stage table (`sn`), so it is written here the same way: the
    # monsters of the stage are the monsters of its waves, its minis
    # are its bosses but the last, and its MVP is its last boss.
    entry = pyramid_data.catalog_entry()
    story = rules['story']
    for index, existing in enumerate(story):
        if existing.get('id') == entry['id']:
            story[index] = entry
            break
    else:
        story.append(entry)

    return rules


def main():
    rules = json.loads(RULES.read_text('utf8'))
    rules = build(rules)

    stage = rules['stages'][pyramid_data.CATALOG['id']]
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
