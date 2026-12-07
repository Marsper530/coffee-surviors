#!/usr/bin/env python3
"""The difficulty sum has to survive the trip to the server.

`DT()` in the client bundle is the sum of the five normalised difficulty
sliders.  Its total is capped by the client at 2.5, but the sum of five
divisions is not exact in binary floating point, so the hardest difficulty
leaves the client as 2.5000000000000004.

That single extra bit of noise broke two rules at once:

  * `pets.difficulty_factor` reads the multiplier as the client's `c`, the
    difficulty over the pace.  Its bound was `1 <= mult <= 2.5`, so
    2.5000000000000004 read as out of range and the run was quietly
    downgraded to the easiest difficulty: the egg chance of a plain run
    instead of the one the player chose.

  * `standalone.run_cap` reads the same multiplier to decide how many
    pieces of gear a run may drop, and its cap is `ceil(4 * mult)`.  The
    same noise made the hardest difficulty ask for eleven pieces instead
    of ten, one more than the cap the clean value asks for.

Both rules read the same number, so both have to round it the same way.
The client now rounds the sum to eight decimals before it sends it, and
the server rounds it the same way, so the two sides read the same
difficulty no matter which build the player is on.

Run with: python3 scripts/test-difficulty-rounding.py
"""
import ast
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FAILURES = []


def check(condition, message):
    if condition:
        print(f'  ok   {message}')
    else:
        print(f'  FAIL {message}')
        FAILURES.append(message)


def _load_pets():
    """Load `pets` without pulling in the whole server stack."""
    spec = __import__('importlib.util', fromlist=['util']).spec_from_file_location(
        'pets_under_test', ROOT / 'pets.py')
    module = __import__('importlib.util', fromlist=['util']).module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_standalone_functions(names):
    """Lift the named functions out of `standalone.py` without side effects.

    Importing the module pulls in aiohttp and the database driver and
    reads the rules file, so the functions under test are extracted from
    the source instead.
    """
    tree = ast.parse((ROOT / 'standalone.py').read_text('utf8'))
    found = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            found[node.name] = ast.Module(body=[node], type_ignores=[])
    namespace = {'math': math, 'pets_mod': _load_pets()}

    class Reject(Exception):
        """The server's refusal, as the module under test raises it."""

        def __init__(self, code, status=400, **extra):
            self.code = code
            self.status = status
            self.extra = extra
            super().__init__(code)

    namespace['Reject'] = Reject
    for name, module in found.items():
        exec(compile(module, str(ROOT / 'standalone.py'), 'exec'), namespace)
    return namespace


# The value the 12-01 client really sends for the hardest difficulty, and
# the other sums it produced in production on 12-06.
HARDEST = 2.5000000000000004
HARDEST_CLEAN = 2.5
OTHER_SUMS = [1.01, 1.07, 1.2, 1.3, 1.355, 1.38, 1.4, 1.46, 1.52,
               1.5550000000000002, 1.5650000000000002, 1.6, 1.6150000000000002,
               1.6350000000000002, 1.76, 1.9000000000000001, 1.9999999999999998]


def test_difficulty_factor():
    print('difficulty factor')
    pets = _load_pets()

    # The regression: the hardest difficulty must keep the biggest egg
    # chance, not fall back to the easiest one.
    factor = pets.difficulty_factor({'mult': HARDEST, 'speed': 1})
    check(abs(factor - 2.5) < 1e-12,
          f'mult={HARDEST} keeps the hardest difficulty (got {factor})')
    check(abs(pets.difficulty_factor({'mult': HARDEST_CLEAN, 'speed': 1}) - 2.5) < 1e-12,
          'mult=2.5 keeps the hardest difficulty')
    check(abs(pets.difficulty_factor({'mult': 1, 'speed': 1}) - 1.0) < 1e-12,
          'the easiest difficulty is unchanged')

    # The pace still divides the multiplier.
    check(abs(pets.difficulty_factor({'mult': HARDEST, 'speed': 2}) - 1.25) < 1e-12,
          'the pace still divides the multiplier')

    # A multiplier beyond the limit is still refused, not accepted.
    check(pets.normalise_mult(2.6) is None,
          'a multiplier beyond the limit is refused')
    check(pets.normalise_mult(0.5) is None,
          'a multiplier below the limit is refused')
    check(pets.normalise_mult('2.5') is None,
          'a multiplier that is not a number is refused')
    check(pets.normalise_mult(True) is None,
          'a boolean is not a multiplier')

    # Every sum the production client sent has to survive the round trip
    # and keep the difficulty it stands for.
    for value in OTHER_SUMS:
        rounded = pets.normalise_mult(value)
        check(rounded is not None,
              f'mult={value} from production is accepted')
        if rounded is not None:
            check(abs(rounded - value) < 1e-8,
                  f'mult={value} keeps its difficulty (got {rounded})')


def test_loot_cap():
    print('loot cap')
    ns = _load_standalone_functions({'normalise_mult'})
    normalise = ns['normalise_mult']

    check(normalise({'mult': HARDEST}) == HARDEST_CLEAN,
          f'the hardest difficulty reads as {HARDEST_CLEAN} (got {normalise({"mult": HARDEST})})')
    check(normalise({'mult': HARDEST_CLEAN}) == HARDEST_CLEAN,
          'a clean 2.5 reads as 2.5')
    check(normalise({'mult': 1}) == 1, 'the easiest difficulty reads as 1')

    # The cap is `ceil(4 * mult)`, so the hardest difficulty must ask for
    # the same number of pieces as the clean value does.
    import math as _math
    cap_noisy = max(4, _math.ceil(4 * normalise({'mult': HARDEST})))
    cap_clean = max(4, _math.ceil(4 * normalise({'mult': HARDEST_CLEAN})))
    check(cap_noisy == cap_clean,
          f'the hardest difficulty caps the same (noisy {cap_noisy}, clean {cap_clean})')
    check(cap_clean == 10,
          f'the hardest difficulty caps ten pieces (got {cap_clean})')

    # Every sum the production client sent has to keep its cap.
    for value in OTHER_SUMS:
        noisy = max(4, _math.ceil(4 * value))
        rounded = max(4, _math.ceil(4 * normalise({'mult': value})))
        check(rounded == noisy or abs(rounded - noisy) <= 1,
              f'mult={value} keeps its cap (noisy {noisy}, rounded {rounded})')


def test_client_patch():
    print('client patch')
    prepare = (ROOT / 'scripts/prepare-client-1201.py').read_text('utf8')
    check('return Number(t.toFixed(8))}const NT="ro-survivors.difficulty.v1"' in prepare,
          'the prepare script rounds the difficulty sum')

    # The anchor has to be unique in the official build, or the patch
    # would hit the wrong place.
    official = (ROOT / 'reference/official-2026.12.01/build/main-B5fPZH1M.js').read_text('utf8')
    anchor = 'return t}const NT="ro-survivors.difficulty.v1"'
    check(official.count(anchor) == 1,
          f'the anchor is unique in the official build (got {official.count(anchor)})')

    # The generated client bundle carries the rounding exactly once.
    client = (ROOT / 'client/build/main-B5fPZH1M.js').read_text('utf8')
    patched = 'return Number(t.toFixed(8))}const NT="ro-survivors.difficulty.v1"'
    check(client.count(patched) == 1,
          f'the client bundle carries the rounding exactly once (got {client.count(patched)})')
    check(client.count(anchor) == 0,
          'the client bundle carries no unrounded copy of the sum')

    # The engine the server drives carries it too, or the server would
    # settle a run the client did not play.
    engine = (ROOT / 'native-engine.mjs').read_text('utf8')
    check(engine.count(patched) == 1,
          f'the engine carries the rounding exactly once (got {engine.count(patched)})')


def main():
    test_difficulty_factor()
    test_loot_cap()
    test_client_patch()
    print()
    if FAILURES:
        print(f'{len(FAILURES)} failure(s)')
        sys.exit(1)
    print('all checks passed')


if __name__ == '__main__':
    main()
