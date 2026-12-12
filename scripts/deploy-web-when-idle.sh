#!/usr/bin/env bash
# Wait until no cooperative run is in flight, then roll the production web
# container onto the freshly built image.
#
# Why the wait: the production web container holds the run websockets.
# Restarting it while a party is mid-stage drops the four players out of
# the run, and with the *old* code they could not reconnect (that is the
# bug this deployment fixes).  So the deployment waits for the table to
# be clear.
#
# A run is "in flight" when it has no `result` yet.  The reference table
# is read-only: this script never writes to the database.
#
# The window is 30 minutes, not "everything unsettled": a run that was
# abandoned (the interrupted party of 2026-12-12) never gets a `result`
# and would otherwise block the deployment forever.
set -u

cd /Users/wchen/coffee-survivors

MAX_WAIT="${MAX_WAIT:-2400}"   # give up after 40 minutes
POLL=20
waited=0

inflight() {
  docker exec coffee-survivors-db-1 psql -U coffee -d coffee -tAc \
    "SELECT count(*) FROM localro.runs
      WHERE result IS NULL AND started > now() - interval '30 minutes';" \
    2>/dev/null | tr -d '[:space:]'
}

# A cooperative settlement is a run of its own: the four players hand in
# their drops, pick Need/Greed/Pass and then claim their share.  The
# `result` of the runs is written before that happens, so waiting for
# `result IS NULL` was not enough: a restart in the middle of a
# settlement threw the shared drop pool away and the players were stuck
# on "Repartiendo el botin" forever.
settling() {
  docker exec coffee-survivors-db-1 psql -U coffee -d coffee -tAc \
    "SELECT count(*) FROM localro.group_sessions WHERE settling;" \
    2>/dev/null | tr -d '[:space:]'
}

while [ "$waited" -lt "$MAX_WAIT" ]; do
  n="$(inflight)"
  case "$n" in
    ''|*[!0-9]*) n=0 ;;
  esac
  g="$(settling)"
  case "$g" in
    ''|*[!0-9]*) g=0 ;;
  esac
  if [ "$n" -eq 0 ] && [ "$g" -eq 0 ]; then
    echo "$(date -u +%H:%M:%S) no run in flight -> building and deploying"
    # The image has to be rebuilt here: `up -d` only recreates the
    # container from the image that is already there, so a script that
    # only calls it rolls the old code back onto the new container.
    docker compose -f compose.yaml build web
    docker compose -f compose.yaml up -d web
    echo "--- new container coop.py sha ---"
    docker exec coffee-survivors-web-1 sha256sum /app/coop.py
    echo "--- health ---"
    for i in 1 2 3 4 5 6 7 8 9 10; do
      out="$(curl -s --max-time 5 http://127.0.0.1:8787/api/health)"
      case "$out" in
        *'"ok":true'*) echo "health ok: $out"; break ;;
      esac
      sleep 3
    done
    exit 0
  fi
  echo "$(date -u +%H:%M:%S) $n run(s) in flight, $g settlement(s) open -> waiting"
  sleep "$POLL"
  waited=$((waited + POLL))
done

echo "$(date -u +%H:%M:%S) gave up waiting after ${waited}s -> not deploying"
exit 1
