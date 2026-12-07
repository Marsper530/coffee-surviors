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
"""
import os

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
