#!/usr/bin/env python3
"""Regression for the three cooperative-settlement edge paths.

The happy path (both members report, both pick, both claim) is covered by
scripts/coop-loot-e2e.py against a live server.  These three paths are
about a member that *never* reports, which is the case that used to
freeze the settlement forever, so they are exercised directly on the
GroupLoot state machine with a controlled clock:

  1. a member that leaves the run (abandon) does not end the settlement
     right away: the report window is still open and it may still report.
  2. the report window closes: the straggler is given up on and the
     settlement can finally be arbitrated.
  3. a member that reports *after* the settlement was finalized (and
     nobody claimed yet) reopens the arbitration, so its drops are not
     lost.  Once somebody claimed, the awards are frozen.

Usage:  python3 scripts/coop-loot-edge.py
"""

import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import coop

RESULTS = []


def check(label, ok, detail=''):
    print(('  PASS  ' if ok else '  FAIL  ') + label +
          (('  -- ' + detail) if (detail and not ok) else ''), flush=True)
    RESULTS.append(bool(ok))
    return ok


def drop(kind='gear', ref=1202, quality=0):
    return {'kind': kind, 'ref': ref, 'quality': quality, 'item': {}}


class FakeClock:
    """A controllable clock, so the deadlines do not need real waiting."""

    def __init__(self, session):
        self.now = session.created
        self.session = session
        # The session reads time.time(); rebind it to our clock.
        self._real = time.time
        time.time = self.now_time

    def now_time(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds

    def restore(self):
        time.time = self._real


def make_session():
    roster = [(1, 'Alice'), (2, 'Bob')]
    session = coop.GroupLoot('gk-test', roster)
    return session


def test_abandon_keeps_report_window_open():
    print('=== 1. 中途離線不會立刻結束結算 ===', flush=True)
    session = make_session()
    clock = FakeClock(session)
    try:
        # Alice reports normally.
        session.contribute(1, 'Alice', [drop()])
        view = session.view(1)
        check('Alice 回報後結算還沒開始', view['result'] is None,
              str(view['result']))
        check('Alice 回報後 ready 為 False（Bob 還沒回報）',
              view['ready'] is False, str(view['ready']))

        # Bob leaves the run without reporting.
        session.abandon(2)
        view = session.view(1)
        check('Bob 離線後結算仍未仲裁', view['result'] is None,
              str(view['result']))
        check('Bob 離線後 ready 仍為 False（報告窗口還沒到期）',
              view['ready'] is False, str(view['ready']))
        check('Bob 離線後仍列在成員名單中',
              len(view['members']) == 2, str(len(view['members'])))
        check('Bob 的成員記錄標記為已完成回報之外',
              view['members'][1]['done'] is False,
              json_dumps(view['members'][1]))
    finally:
        clock.restore()


def json_dumps(value):
    import json
    return json.dumps(value)


def test_report_window_expiry():
    print()
    print('=== 2. 報告窗口到期：放棄未回報者，結算可以進行 ===', flush=True)
    session = make_session()
    clock = FakeClock(session)
    try:
        session.contribute(1, 'Alice', [drop()])
        session.abandon(2)
        check('到期前結算仍未仲裁', session.view(1)['result'] is None)

        # The report window closes.
        clock.advance(coop.GROUP_REPORT_SECONDS + 1)
        view = session.view(1)
        check('到期後 ready 變成 True', view['ready'] is True, str(view['ready']))
        check('到期後仍還沒仲裁（要等所有人選完）',
              view['result'] is None, str(view['result']))
        check('到期後 Bob 被視為離線（不再阻擋）',
              view['members'][1]['done'] is False,
              json_dumps(view['members'][1]))

        # Alice picks everything.  Bob is gone and his report window
        # closed, so he can never pick: the settlement must not wait for
        # a pick that is never coming.
        session.pick(1, {'0': 'greed'})
        view = session.view(1)
        check('離線者不會再阻擋仲裁', bool(view['result']),
              str(view['result']))

        # The pick window closes and the drop is awarded.
        clock.advance(coop.GROUP_PICK_SECONDS + 1)
        view = session.view(1)
        check('挑選窗口到期後仲裁完成', bool(view['result']),
              json_dumps(view['result']))
        check('Alice 拿到那件裝備', view['result'].get('0', {}).get('win') == 0,
              json_dumps(view['result'].get('0')))
        awarded = session.award(1)
        check('award() 回傳 Alice 的那件裝備', len(awarded) == 1,
              str(len(awarded)))
    finally:
        clock.restore()


def test_late_report_reopens():
    print()
    print('=== 3. 晚回報會重新開放仲裁 ===', flush=True)
    session = make_session()
    clock = FakeClock(session)
    try:
        session.contribute(1, 'Alice', [drop(ref=1202)])
        session.abandon(2)
        clock.advance(coop.GROUP_REPORT_SECONDS + 1)
        session.pick(1, {'0': 'greed'})
        clock.advance(coop.GROUP_PICK_SECONDS + 1)
        view = session.view(1)
        check('先完成一次仲裁', bool(view['result']), json_dumps(view['result']))
        check('第一次仲裁只有一件掉落',
              len(view['drops']) == 1, str(len(view['drops'])))

        # Bob finally reports, after the settlement was finalized but
        # before anybody claimed.
        session.contribute(2, 'Bob', [drop(ref=2102)])
        view = session.view(1)
        check('晚回報後仲裁被重新開放（result 回到 None）',
              view['result'] is None, json_dumps(view['result']))
        check('晚回報後池子裡有兩件掉落', len(view['drops']) == 2,
              json_dumps(view['drops']))
        check('晚回報後舊的選擇被清除',
              not view['picks'].get('0'), json_dumps(view['picks']))

        # Both pick again and the pool is arbitrated with both drops.
        session.pick(1, {'0': 'greed', '1': 'greed'})
        session.pick(2, {'0': 'greed', '1': 'greed'})
        view = session.view(1)
        check('重新仲裁後 result 有兩件掉落',
              bool(view['result']) and '0' in view['result'] and '1' in view['result'],
              json_dumps(view['result']))
        total = 0
        for member in (1, 2):
            total += len(session.award(member))
        check('兩件掉落都被發放（沒有遺失）', total == 2, str(total))
    finally:
        clock.restore()


def test_claim_freezes_awards():
    print()
    print('=== 4. 有人 claim 之後，獎勵就凍結 ===', flush=True)
    session = make_session()
    clock = FakeClock(session)
    try:
        session.contribute(1, 'Alice', [drop(ref=1202)])
        session.abandon(2)
        clock.advance(coop.GROUP_REPORT_SECONDS + 1)
        session.pick(1, {'0': 'greed'})
        clock.advance(coop.GROUP_PICK_SECONDS + 1)
        view = session.view(1)
        check('仲裁完成', bool(view['result']), json_dumps(view['result']))
        session.claimed.add(1)

        # A late report must not reopen a settlement that was paid out.
        session.contribute(2, 'Bob', [drop(ref=2102)])
        view = session.view(1)
        check('已 claim 之後，晚回報不會重開仲裁',
              bool(view['result']), json_dumps(view['result']))
        check('已 claim 之後，獎勵維持凍結',
              len(session.award(1)) == 1, str(len(session.award(1))))
    finally:
        clock.restore()


def test_hard_timeout():
    print()
    print('=== 5. 整體 hard timeout ===', flush=True)
    session = make_session()
    clock = FakeClock(session)
    try:
        check('剛建立時尚未逾時', session.timed_out() is False)
        clock.advance(coop.GROUP_HARD_TIMEOUT + 1)
        check('超過 hard timeout 後逾時', session.timed_out() is True)
    finally:
        clock.restore()


def test_need_limit():
    print()
    print('=== 6. Need 上限（客戶端只給 2 顆） ===', flush=True)
    session = make_session()
    try:
        session.contribute(1, 'Alice', [drop(), drop(), drop(), drop()])
        session.contribute(2, 'Bob', [drop()])
        session.pick(1, {'0': 'need', '1': 'need', '2': 'need', '3': 'need'})
        view = session.view(1)
        needs = sum(1 for c in view['picks'].get('0', {}).values() if c == 'need')
        check('Alice 最多只有 2 個 Need', needs <= coop.MAX_NEEDS, str(needs))
        check('view 的 needsLeft 與之一致',
              view['needsLeft'] == max(0, coop.MAX_NEEDS - needs),
              '%s vs %s' % (view['needsLeft'], needs))
    finally:
        pass


def main():
    test_abandon_keeps_report_window_open()
    test_report_window_expiry()
    test_late_report_reopens()
    test_claim_freezes_awards()
    test_hard_timeout()
    test_need_limit()
    print()
    failed = [i for i, ok in enumerate(RESULTS) if not ok]
    print('%d/%d 通過' % (len(RESULTS) - len(failed), len(RESULTS)), flush=True)
    return 0 if not failed else 1


if __name__ == '__main__':
    raise SystemExit(main())
