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

# How long to wait between two tries.  The window frees one call every
# `WINDOW/LIMIT` seconds -- 2.5 seconds here -- so a wait of 15 seconds
# frees about six calls.  A wait that is shorter than that only
# wastes time; a suite that needs many accounts has to wait for the
# window to move, not for the clock to tick.
SLEEP=15

# Enough tries to outlast several windows, so a suite that follows
# other suites still gets its accounts.  Eight tries of 15 seconds are
# 105 seconds of waiting, which frees about 42 calls: enough for the
# largest suite here (`test-starter-entry.py` needs 36 calls), with
# room to spare.
ATTEMPTS=8

# The number of calls a single wait frees, used to say how long a suite
# has to wait for its accounts.
PER_WAIT=int(LIMIT*SLEEP/WINDOW)

# The longest a suite may have to wait for its accounts.  A suite that
# needs more calls than the window holds has to wait for the window to
# move, and the wait is not the product's business: it is the price of
# running many cases against one address.
MAX_WAIT=600

# The actions the limit applies to.
LIMITED=('register','login')


class RateLimited(Exception):
    """The server refused for the whole retry budget."""


def send(call, action, body, attempts=ATTEMPTS, sleep=SLEEP, log=None):
    """Call one of the limited actions, waiting out the rate limit.

    `call` is the suite's own `call(action, body)` helper, so this
    works with every suite's way of talking to the server.  It returns
    the `(status, body)` pair of the accepted call; it raises
    `RateLimited` when the server keeps refusing.

        "their window out.  This is the server's own limit, not a defect "
    so the message says so: a reader who sees it has to know that the
    answer is to wait, not to look for a bug in the product.
    """
    status=None
    for attempt in range(attempts):
        status,answer=call(action,body)
        if status!=429:
            return status,answer
        if log:
            log(f'  the server refused the {action} {attempt+1} times, waiting for the window')
        # The last try waits longer than the others: it is the one that
        # has to free a call out of a window that is already full, and
        # a short wait would simply be refused again.
        time.sleep(sleep * 2 if attempt == attempts - 1 else sleep)
    raise RateLimited(
        'the server refused %d %s calls in a row.  It allows %d of them '
        'per %d seconds from one address, and this suite needs more than '
        'that; run it on its own, or after the other suites have waited '
        "their window out.  This is the server's own limit, not a defect "
        'of the product.'
        % (attempts, action, LIMIT, WINDOW))


def register(call, body, **kwargs):
    """Register one account, waiting out the rate limit if it bites."""
    return send(call,'register',body,**kwargs)


def login(call, body, **kwargs):
    """Log in, waiting out the rate limit if it bites."""
    return send(call,'login',body,**kwargs)

def plan(calls):
    """How long a suite that makes `calls` limited calls has to wait.

    The window holds `LIMIT` calls and frees one every
    `WINDOW/LIMIT` seconds, so a suite that needs more than the window
    holds waits for the window to move.  The plan is what the suite
    needs, so a suite that asks for its plan before it starts can say
    how long the run will take instead of discovering it by waiting.
    """
    if calls <= LIMIT:
        return 0
    extra = calls - LIMIT
    return int(-(-extra * WINDOW // LIMIT))
