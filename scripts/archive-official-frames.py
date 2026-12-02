#!/usr/bin/env python3
"""Archive the live official capture as the site approaches its shutdown.

The official RO Survivors service shuts down permanently at 03:00 GMT+8 on
2026-12-03, so anything captured before then is the only reference copy
that will ever exist.  The capture daemon writes the frames it has seen
to /tmp/official_frames.json; this script copies that file into
reference/official-ws/ on a schedule and keeps a per-minute history, so
the frames survive even if the browser is closed or the machine reboots.

Usage: python3 scripts/archive-official-frames.py [--once]
"""
import json
import shutil
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = Path('/tmp/official_frames.json')
OUT = ROOT / 'reference/official-ws'
TZ = timezone(timedelta(hours=8))
INTERVAL = 30


def archive_once():
    if not SRC.exists():
        return 0
    try:
        frames = json.loads(SRC.read_text('utf8'))
    except Exception:
        return 0
    if not frames:
        return 0

    now = datetime.now(TZ)
    stamp = now.strftime('%Y-%m-%d %H%M%S')
    history = OUT / 'history'
    history.mkdir(parents=True, exist_ok=True)

    # per-minute snapshot, so the newest frames are never lost
    snap = history / f'frames-{now.strftime("%Y-%m-%d %H%M")}.json'
    if not snap.exists():
        shutil.copy2(SRC, snap)

    # the running archive, replaced atomically
    latest = OUT / 'frames-latest.json'
    tmp = OUT / 'frames-latest.json.tmp'
    tmp.write_text(json.dumps(frames, ensure_ascii=False), 'utf8')
    tmp.replace(latest)

    return len(frames)


def main():
    once = '--once' in sys.argv
    while True:
        n = archive_once()
        print(f"{datetime.now(TZ):%H:%M:%S} archived {n} frames", flush=True)
        if once:
            return 0
        time.sleep(INTERVAL)


if __name__ == '__main__':
    raise SystemExit(main())
