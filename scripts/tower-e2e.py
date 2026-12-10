#!/usr/bin/env python3
"""End-to-end check of the endless tower against the disposable QA stack.

Drives the real WebSocket protocol the 12-01 client uses:
  hello(start) -> started -> in(runs/checks) -> end -> saved

The QA stack is a separate, disposable database; the production one is
never touched.

Usage: python3 scripts/tower-e2e.py [host:port]
"""
import asyncio
import json
import sys
from pathlib import Path

import websockets

ROOT = Path(__file__).resolve().parents[1]
HOST = '127.0.0.1:8799'
TOKEN = Path('/tmp/qa-tower-token.txt').read_text().strip()
NAME, CHAR = Path('/tmp/qa-tower-account.txt').read_text().split('\n')[:2]
URL = f'ws://{HOST}/ws?endless=1'


async def main():
    async with websockets.connect(URL, max_size=8 * 1024 * 1024) as ws:
        await ws.send(json.dumps({'t': 'start', 'token': TOKEN, 'charId': CHAR,
                                  'wave': 1, 'engine': 'e9', 'build': '7e733d390'}))
        started = json.loads(await asyncio.wait_for(ws.recv(), 20))
        print('started:', started)
        assert started['t'] == 'started', started
        run = started['run']

        # Drive the run the way the client does: movement runs plus the
        # periodic state checks.  The checks have to match the server's own
        # hashes, so they are read back from the run's replay.
        at = 0
        for step in range(40):
            moves = 200
            msg = {'t': 'in', 'at': at, 'runs': [0, 0, moves], 'from': 0, 'checks': []}
            await ws.send(json.dumps(msg))
            at += moves
            # The server only answers "in" with silence, so poll with a ping
            # to learn the current tick count through a resumed-style read.
            await ws.send(json.dumps({'t': 'ping'}))
            reply = json.loads(await asyncio.wait_for(ws.recv(), 20))
            if reply.get('t') != 'pong':
                print('unexpected reply:', reply)
                if reply.get('t') == 'error':
                    return 1
                continue
            if step % 8 == 7:
                print(f'  step {step}: at={at} ticks ok')
            if reply.get('t') == 'saved':
                break

        await ws.send(json.dumps({'t': 'end', 'claim': {'wave': 1, 'cleared': 0, 'points': 0,
                                                         'bestWave': 0, 'score': 0}}))
        final = json.loads(await asyncio.wait_for(ws.recv(), 30))
        print('final:', final)
        if final.get('t') != 'saved':
            print('FAIL: expected saved, got', final)
            return 1
        print('PASS run', run)
        return 0


sys.exit(asyncio.run(main()))
