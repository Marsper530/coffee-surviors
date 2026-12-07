"""Calling the server when it limits how many calls it accepts.

The server refuses more than 24 registrations and logins from one
address within a minute.  That limit is deliberate -- it is what keeps
a scripted client from filling the account table -- so a contract suite
has to live with it rather than ask for it to be raised.

Every suite registers one account per case and logs it in again, so a
suite that runs right after another one finds the window already partly
used and has to wait for it to pass.  The wait is the honest answer
here: the refusal is the server's own, and it says nothing about the
behaviour the suite means to check.

The window is a sliding one, so waiting a fixed 60 seconds is not
enough on its own: the last call of the previous suite is only out of
the window 60 seconds after it happened.  This retries until the
server answers, with a bound so a broken server still fails the suite
instead of hanging it.
"""
import time

# The server's limit, and how long a call stays in its window.
LIMIT=24
WINDOW=60

# Enough tries to outlast several windows, so a suite that follows
# other suites still gets its accounts.
ATTEMPTS=8

# The actions the limit applies to.
LIMITED=('register','login')


class RateLimited(Exception):
    """The server refused for the whole retry budget."""


def send(call, action, body, attempts=ATTEMPTS, sleep=15, log=None):
    """Call one of the limited actions, waiting out the rate limit.

    `call` is the suite's own `call(action, body)` helper, so this
    works with every suite's way of talking to the server.  It returns
    the `(status, body)` pair of the accepted call; it raises
    `RateLimited` when the server keeps refusing.
    """
    status=None
    for attempt in range(attempts):
        status,answer=call(action,body)
        if status!=429:
            return status,answer
        if log:
            log(f'  the server refused the {action} {attempt+1} times, waiting for the window')
        time.sleep(sleep)
    raise RateLimited(f'the server refused {attempts} {action} calls in a row')


def register(call, body, **kwargs):
    """Register one account, waiting out the rate limit if it bites."""
    return send(call,'register',body,**kwargs)


def login(call, body, **kwargs):
    """Log in, waiting out the rate limit if it bites."""
    return send(call,'login',body,**kwargs)
