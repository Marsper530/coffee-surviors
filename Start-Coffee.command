#!/bin/bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
trap 'result=$?; if [ "$result" -ne 0 ]; then printf "\nStartup failed. See the player guide. Press Enter to close.\n"; read -r answer; fi' EXIT
if ! command -v python3 >/dev/null 2>&1; then
  printf 'Install Python 3 for macOS first: https://www.python.org/downloads/macos/\n'
  exit 1
fi
if ! command -v docker >/dev/null 2>&1; then
  printf 'Install and open Docker Desktop for Mac first: https://docs.docker.com/desktop/setup/install/mac-install/\n'
  exit 1
fi
python3 -X utf8 scripts/prepare-client.py
python3 - <<'PY'
from pathlib import Path
import secrets
path=Path('.env')
if not path.exists():
    with path.open('x') as stream:stream.write('COFFEE_DB_PASSWORD='+secrets.token_hex(32)+'\nCOFFEE_PORT=8787\n')
PY
python3 -X utf8 scripts/repair-db.py --startup
python3 - <<'PY'
from pathlib import Path
port='8786'
for line in Path('.env').read_text('utf-8-sig').splitlines():
    if line.startswith('COFFEE_PORT=') and line[12:].isdigit():port=line[12:]
print('Coffee RO: http://127.0.0.1:'+port+'/')
PY
