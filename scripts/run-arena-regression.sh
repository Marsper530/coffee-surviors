#!/bin/sh
# Run the regression suites of the throwaway arena QA stack, one after
# the other.  The server refuses more than 24 registrations per minute
# and per address, so the suites wait between each other.
#
# The suites that take the address of the server as their first
# argument are given the address of the container, which is the one
# they can reach.
set -u
cd /Users/wchen/coffee-survivors
COMPOSE="docker compose -p coffee-arena-qa -f compose.arena-qa.yaml"
BASE="http://127.0.0.1:8786"
WITH_BASE="test-coop-pets.py test-gearscore.py test-loot-timer.py test-party-cap.py test-party.py test-plaza-character.py"
SUITES="$WITH_BASE test-second-jobs.py test-transfer.py test-bodyless-post.py"

for suite in $SUITES; do
  $COMPOSE cp "scripts/$suite" "web:/app/scripts/$suite" >/dev/null 2>&1
  echo "===== $suite ====="
  case " $WITH_BASE " in
    *" $suite "*)
      $COMPOSE exec -T web env COFFEE_ISOLATED_TEST=1 COFFEE_API_BASE="$BASE/api/" \
        python "scripts/$suite" "$BASE" 2>&1 | tail -25
      ;;
    *)
      $COMPOSE exec -T web env COFFEE_ISOLATED_TEST=1 COFFEE_API_BASE="$BASE/api/" \
        python "scripts/$suite" 2>&1 | tail -25
      ;;
  esac
  echo "----- end $suite -----"
  sleep 65
done
echo "===== ALL SUITES DONE ====="
