"""The guard that keeps a test away from the production deployment.

Two kinds of test touch the database of the deployment they run
against: the ones that talk to it over HTTP, and the ones that open the
database directly.  Both can write, and both would write into the
production database if they were pointed at it.

The HTTP ones default to the QA stack and take the base URL as their
first argument, so a mistyped argument is enough to aim them at
production.  The ones that open the database directly have no argument
at all: they use `DATABASE_URL`, which the environment may well hold
the production value.

So the guard has two halves:

  * `require_isolated_http(base)` refuses a base URL that points at the
    production port.  The QA stack answers on 8799 and 8800; production
    answers on 8787.
  * `require_isolated_env()` refuses to run unless the environment says
    the deployment is disposable.

The point is to fail loudly, before a single row is written, rather
than to leave a test account and a run behind in the database of the
players.

A suite loads this module before it imports anything else, so that a
missing dependency cannot hide the refusal behind an ImportError.  The
loader is `load_guard()`, below; it looks for this file next to the
suite and says so plainly when it is not there.
"""
import os
import sys

# The port the production deployment publishes on.  The QA stack uses
# 8799 and 8800 for the same container.
PRODUCTION_PORT=8787

# The environment variable the disposable suites are run with.
ISOLATED_ENV='COFFEE_ISOLATED_TEST'


def require_isolated_http(base):
    """Refuse a base URL that points at the production deployment."""
    if not base:
        raise RuntimeError('No base URL: a disposable deployment is required')
    text=str(base)
    # Only the port decides here: the host may be 127.0.0.1 in both
    # cases, and the deployment is told apart by the port it publishes.
    port=None
    for part in text.split('/'):
        if ':' in part:
            tail=part.rsplit(':',1)[1]
            if tail.isdigit():
                port=int(tail)
                break
    if port==PRODUCTION_PORT:
        raise RuntimeError(
            'This test writes into the database it runs against, and %r is the '
            'production deployment.  Point it at the QA stack (127.0.0.1:8799) '
            'instead.' % text)
    return text


def require_isolated_ui(base):
    """Refuse a UI base URL that points at the production deployment.

    The browser suites open a page and then log in, so they write too.
    They carry the URL in `COFFEE_UI_URL` and two of them derive a second
    origin from it by replacing the host name with 'localhost', so the
    check has to look at the port of every URL it is given.
    """
    for candidate in base:
        require_isolated_http(candidate)
    return base


def require_isolated_env():
    """Refuse to run unless the environment declares the deployment disposable."""
    if os.environ.get(ISOLATED_ENV)!='1':
        raise RuntimeError(
            'Disposable deployment required: set %s=1' % ISOLATED_ENV)


# The Compose project of the production deployment.  Compose derives the
# project name from the directory, so the checkout that runs the game is
# the one that owns this name.
PRODUCTION_PROJECT='coffee-survivors'


def require_isolated_compose():
    """Refuse to run unless Compose is aimed at a throwaway project.

    Some suites shell out to `docker compose exec`, which writes into the
    database of whichever project the command resolves to.  Without
    `COMPOSE_PROJECT_NAME` that is the production project, so the
    environment has to name a different one.
    """
    project=os.environ.get('COMPOSE_PROJECT_NAME','').strip()
    if not project:
        raise RuntimeError(
            'Disposable deployment required: set COMPOSE_PROJECT_NAME to a '
            'throwaway Compose project (the production one is %r).'
            % PRODUCTION_PROJECT)
    if project==PRODUCTION_PROJECT:
        raise RuntimeError(
            'COMPOSE_PROJECT_NAME=%r is the production deployment.  Point it '
            'at a throwaway Compose project instead.' % project)
    return project


def load_guard(suite_file=None):
    """Load this module for a suite and return it.

    The suite calls this before it imports anything else, so that a
    missing dependency cannot hide the refusal behind an ImportError.
    The file is looked for next to the suite, one level up and two
    levels up: the suite may live in `scripts/` or be copied into a
    container's `scripts/` directory.

    When the file cannot be found the error says so, because the
    alternative is a bare ImportError that looks like a broken
    environment rather than a suite that was run from the wrong place.
    """
    import importlib.util
    here=os.path.dirname(os.path.abspath(suite_file or __file__))
    for candidate in (here,os.path.dirname(here),os.path.dirname(os.path.dirname(here))):
        path=os.path.join(candidate,'qa-guard.py')
        if os.path.isfile(path):
            spec=importlib.util.spec_from_file_location('qa_guard',path)
            module=importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    raise RuntimeError(
        'qa-guard.py is not next to this suite.  A suite has to be run '
        'from the repository\'s scripts/ directory (or from a container '
        'that has it in scripts/), not copied somewhere else.')


def find_root(suite_file):
    """The root of the repository a suite belongs to.

    A suite derives its root from its own path, which breaks when the
    file is copied somewhere else: the root then points at the wrong
    directory and every file the suite reads -- the rules, the
    fixtures -- is missing.  The error that follows names a path that
    makes no sense to the reader, so the root is found by looking for
    the marker of the repository instead.
    """
    here=os.path.dirname(os.path.abspath(suite_file))
    for candidate in (here,os.path.dirname(here),os.path.dirname(os.path.dirname(here)),
                      os.path.dirname(os.path.dirname(os.path.dirname(here)))):
        if os.path.isfile(os.path.join(candidate,'client','rules.json')):
            return candidate
    raise RuntimeError(
        'This suite has to be run from the repository: the client rules '
        'were not found next to it.  Copying a suite somewhere else '
        'breaks it, because it reads the rules and the fixtures from '
        'the repository it belongs to.')


def base_url(suite_file, argv=None, env_var='COFFEE_API_BASE',
             default='http://127.0.0.1:8786/api/', accepts_base=True):
    """The address a suite runs against, and the arguments it accepts.

    A suite takes the address as its first argument, so it can be
    pointed at a throwaway stack; the environment variable is the way
    to say the same thing to a suite that runs inside a container.

    Any argument that the suite does not take is a mistake, and it has
    to be reported as one.  A suite that runs under `unittest.main()`
    reads the leftover arguments as the names of the tests to run, so
    an address that was handed to a suite which does not take one turns
    into a run of a single test that fails with a message about a
    missing attribute -- or, when the class setup fails as well, into
    a handful of errors that all say the same thing.  None of that
    says anything about the product, so the argument is refused here.
    """
    argv=list(sys.argv[1:] if argv is None else argv)
    extra=[a for a in argv if not a.startswith('-')]
    if extra and not accepts_base:
        raise RuntimeError(
            'This suite takes no argument: it runs against the deployment '
            'it is started in.  It was given: %s.' % ', '.join(extra))
    if len(extra)>1:
        raise RuntimeError(
            'This suite takes one argument, the address to run against; '
            'it was given %d.  Extra arguments were: %s.'
            % (len(extra), ', '.join(extra)))
    if extra:
        return extra[0]
    return os.environ.get(env_var, default)
