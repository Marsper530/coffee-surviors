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
SUITES="$WITH_BASE test-second-jobs.py test-bodyless-post.py"
# The transfer suite imports accounts into the database of the stack it
# runs against, so it runs on the host (the container has no Docker) and
# is told which throwaway project to talk to.  Without these it would
# resolve the production project and import into the players' database.
HOST_SUITES="test-transfer.py"

for suite in $SUITES $HOST_SUITES; do
  # The copy has to be checked: a suite that did not make it into the
  # container would otherwise be run from a path that is not there, and
  # the failure would say nothing about the reason.
  if ! $COMPOSE cp "scripts/$suite" "web:/app/scripts/$suite" >/dev/null 2>&1; then
    echo "===== $suite ====="
    echo "COULD NOT COPY scripts/$suite INTO THE CONTAINER; STOPPING."
    exit 1
  fi
  echo "===== $suite ====="
  case " $HOST_SUITES " in
    *" $suite "*)
      COMPOSE_PROJECT_NAME=coffee-arena-qa COMPOSE_FILE=compose.arena-qa.yaml \
        COFFEE_ISOLATED_TEST=1 COFFEE_GAME_PORT=8797 \
        python3 "scripts/$suite" 2>&1 | tail -25
      ;;
    *)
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
      ;;
  esac
  echo "----- end $suite -----"
  sleep 65
done
echo "===== ALL SUITES DONE ====="
