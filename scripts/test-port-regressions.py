#!/usr/bin/env python3
"""Regression tests for the three 12-01 port mechanisms that broke silently.

Each of these was a real defect during the upstream 6c3e015 port, and each
fails in a way that no HTTP or UI test notices:

  1. The symbol rename must be a *simultaneous* substitution.  Applying the
     rules one after another lets a rename cascade through the map, so a
     11-30 symbol can be rewritten into a completely unrelated 12-01 symbol.
  2. The symbol scanner must not read string, template-literal or regex
     literal contents as identifiers.  A character class such as
     ``[a-zA-Z0-9_-]`` contains two ordinary-looking identifiers, and
     renaming those corrupts the pattern.
  3. The second-job persist patch must be present in both generated
     artifacts, and the specialization reset price must be the renamed
     constant.  Before the fix, ``pay(wb)`` resolved to an unrelated number
     formatter and the whole paid path returned ``missing`` forever.

Run with: python3 scripts/test-port-regressions.py
"""
import ast
import importlib.util
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load(path, name):
    """Load a script's module without executing its top-level pipeline."""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _functions(path, names, extra_globals=None):
    """Extract specific functions from a script by AST, without side effects.

    Importing the prepare script directly runs the whole build pipeline, so
    the functions under test are lifted out of the source instead.
    """
    tree = ast.parse(Path(path).read_text('utf8'))
    namespace = {'re': re}
    if extra_globals:
        namespace.update(extra_globals)
    found = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            found[node.name] = ast.Module(body=[node], type_ignores=[])
        elif isinstance(node, ast.Assign) and extra_globals:
            for target in node.targets:
                if getattr(target, 'id', None) in extra_globals:
                    found[target.id] = ast.Module(body=[node], type_ignores=[])
    for name, module in found.items():
        exec(compile(module, path, 'exec'), namespace)
    return namespace


FAILURES = []


def check(condition, message):
    if condition:
        print(f'  ok   {message}')
    else:
        print(f'  FAIL {message}')
        FAILURES.append(message)


# --------------------------------------------------------------------------
# 1. The rename must be simultaneous.
# --------------------------------------------------------------------------
def test_simultaneous_rename():
    print('simultaneous rename')
    ns = _functions(ROOT / 'scripts/prepare-client-1201.py',
                    {'shadowed_names', 'rename_build_symbols'})
    rename = ns['rename_build_symbols']

    # The real chain in the shipped map: Uc -> Wc -> Jc.  A sequential
    # rewrite would turn `Uc` into `Wc` and then rewrite that fresh `Wc`
    # into `Jc`, so both symbols would collapse onto the save reader.
    renames = {'Uc': 'Wc', 'Wc': 'Jc'}
    check(rename('f(Uc,Wc)', renames) == 'f(Wc,Jc)',
          'a chain rename does not cascade onto a freshly written name')

    # The same must hold for the other chain in the shipped map.
    renames = {'Iu': 'Du', 'Du': 'Du'}
    check(rename('f(Iu,Du)', renames) == 'f(Du,Du)',
          'the Iu/Du chain is applied in one pass')

    # A property access is not a free binding and must not be rewritten.
    check(rename('a.Uc', renames) == 'a.Uc',
          'a property access is left alone')

    # A spread is a free binding, not a property access.
    check(rename('f(...Uc)', {'Uc': 'Wc'}) == 'f(...Wc)',
          'a spread argument is rewritten')

    # A name bound locally in the script shadows the build symbol.
    check(rename('function g(Uc){return Uc}', {'Uc': 'Wc'}) == 'function g(Uc){return Uc}',
          'a locally bound parameter is not renamed')

    # The map really does contain a chain, so this test is not vacuous.
    aliases = json.loads((ROOT / 'scripts/symbol-map-1201.json').read_text('utf8'))['renames']
    chains = [(old, new) for old, new in aliases.items()
              if new in aliases and aliases[new] != new]
    check(bool(chains), f'the shipped map contains a rename chain ({chains})')

    # And the shipped map carries the specialization reset price.
    check(aliases.get('wb') == 'Sb',
          'the specialization reset price maps to the 12-01 constant')


# --------------------------------------------------------------------------
# 2. The scanner must ignore literal contents.
# --------------------------------------------------------------------------
def test_literal_scanner():
    print('literal scanner')
    spec = importlib.util.spec_from_file_location('alias_map', ROOT / 'scripts/alias-map.py')
    alias_map = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(alias_map)
    free = alias_map.free_identifiers

    check('Wc' not in free('const s="Wc";'), 'a string literal is not an identifier')
    check('Wc' not in free('const s=`Wc`;'), 'a template literal is not an identifier')
    check('Wc' not in free('const r=/[Wc]/g;'), 'a regex literal is not an identifier')
    check('zA' not in free('const r=/[a-zA-Z0-9_-]/g;'),
          'a character class does not leak identifiers')
    check('Wc' in free('const q=a/Wc;'), 'division is not mistaken for a regex')

    # Object keys are not free bindings; the ternary true branch is.
    check('Or' not in free('const o={Or:1};'), 'an object key is not an identifier')
    check('Or' in free('const v=c?Or:0;'), 'a ternary true branch is an identifier')

    # A spread is a free binding.
    check('Eh' in free('f(...Eh)'), 'a spread argument is an identifier')

    # A property access is not.
    check('Uc' not in free('a.Uc'), 'a property access is not an identifier')


# --------------------------------------------------------------------------
# 3. The generated artifacts must carry the port.
# --------------------------------------------------------------------------
def test_generated_artifacts():
    print('generated artifacts')
    engine = (ROOT / 'native-engine.mjs').read_text('utf8')
    client = (ROOT / 'client/build/main-B5fPZH1M.js').read_text('utf8')

    # The second-job persist patch (upstream 6c3e015 patched the character
    # writer, not only the loader).  Without it, clearing Prontera Castle
    # leaves the rank-2 promotion unapplied.
    persist = 'function io(a){if((a.stagesCleared??[]).includes("prt_castle"))localActivateSecond(a);'
    check(engine.count(persist) == 1, 'the engine carries the second-job persist patch')
    check(client.count('stagesCleared??[]).includes("prt_castle"))localActivateSecond(a)') == 1,
          'the client bundle carries the second-job persist patch')

    # The specialization reset price must be the renamed constant.
    check(engine.count('pay(Sb)') == 1, 'the engine pays the renamed reset price')
    check(engine.count('pay(wb)') == 0, 'the engine does not pay the number formatter')
    check(engine.count('const Sb=200') == 1, 'the renamed reset price exists in the engine')
    check(engine.count('function wb(') == 1,
          'the unrelated number formatter still exists, which is why the alias matters')

    # The loader patch from the same upstream commit.
    check(engine.count('function BI(a){a={...a};localActivateSecond(a);') == 1,
          'the engine carries the second-job loader patch')
    check(client.count('function BI(a){a={...a};localActivateSecond(a);') == 1,
          'the client bundle carries the second-job loader patch')

    # The story protocol gate from upstream 6c3e015.
    check('storyProtocol' in engine, 'the engine understands the story protocol')


def main():
    test_simultaneous_rename()
    test_literal_scanner()
    test_generated_artifacts()
    if FAILURES:
        print(f'\nFAIL: {len(FAILURES)} regression check(s) failed')
        return 1
    print('\nPASS: rename, literal scanner and second-job persist regressions')
    return 0


if __name__ == '__main__':
    sys.exit(main())
