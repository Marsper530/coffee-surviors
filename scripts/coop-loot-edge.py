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
        # The picks are *kept*: a pick belongs to the drop it was made
        # on, and the late report only appends new drops.  Clearing them
        # forced everybody to click through the whole pool again in the
        # short window that reopened, and the members that were not
        # watching the screen lost their choices for good.
        check('晚回報後舊的選擇被保留',
              view['picks'].get('0', {}).get('0') == 'greed',
              json_dumps(view['picks']))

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


def test_member_records_have_the_same_fields():
    print()
    print('=== 7. 每個成員記錄的欄位一致 ===', flush=True)
    session = make_session()
    try:
        # A member that was not in the roster when the trip started still
        # gets a slot, so their loot is not silently lost.  That record
        # must carry the same fields as the roster members: `all_done()`
        # reads `quit` on every member, and a missing key would turn the
        # whole settlement into a 500.
        session.contribute(3, 'Carol', [drop(ref=3102)])
        for account in (1, 2, 3):
            member = session.members[account]
            missing = [f for f in ('idx', 'account', 'name', 'done', 'gone',
                                   'picks', 'awarded', 'report', 'quit', 'gone_at')
                       if f not in member]
            check('成員 %d 的記錄欄位齊全' % account, not missing,
                  '缺: %s' % missing)
        # The roster members carry the fields too.
        for account in (1, 2):
            member = session.members[account]
            check('roster 成員 %d 有 quit 欄位' % account, 'quit' in member,
                  str(sorted(member.keys())))
        check('all_done() 不會因為缺欄位而爆', isinstance(session.all_done(), bool))
    finally:
        pass


def test_still_playing_member_is_not_given_up_on():
    print()
    print('=== 8. 還在打的成員不會被別人回報拖掉 ===', flush=True)
    # This is the bug that lost loot: the report window was global.  The
    # first member to report opened a window, and when it closed every
    # member that was still playing was dropped from the settlement --
    # even though a stage lasts 17 minutes.
    session = make_session()
    clock = FakeClock(session)
    try:
        # Alice dies early and reports.
        session.contribute(1, 'Alice', [drop(ref=1202)])
        # Bob is still playing.  He never left, so his record has no
        # grace period running.
        check('Bob 還沒回報', session.members[2]['done'] is False)

        # The old global window (90 s) closes.
        clock.advance(coop.GROUP_REPORT_SECONDS + 1)
        check('90 秒後 Bob 仍被視為可回報',
              session.member_expired(session.members[2]) is False,
              'deadline=%s' % session.member_deadline(session.members[2]))
        view = session.view(1)
        check('90 秒後結算仍未 ready（Bob 還在打）', view['ready'] is False,
              str(view['ready']))
        check('90 秒後結算仍未仲裁', view['result'] is None,
              json_dumps(view['result']))

        # Bob keeps playing and reports 10 minutes later: his loot must
        # not be lost.
        clock.advance(600)
        session.contribute(2, 'Bob', [drop(ref=2102)])
        view = session.view(1)
        check('Bob 晚回報後池子裡有兩件掉落', len(view['drops']) == 2,
              json_dumps(view['drops']))
        check('Bob 晚回報後結算 ready', view['ready'] is True, str(view['ready']))

        # Both pick, and the pool is arbitrated with both drops.
        session.pick(1, {'0': 'greed', '1': 'greed'})
        session.pick(2, {'0': 'greed', '1': 'greed'})
        view = session.view(1)
        check('兩件掉落都被仲裁', bool(view['result']) and
              '0' in view['result'] and '1' in view['result'],
              json_dumps(view['result']))
        total = 0
        for member in (1, 2):
            total += len(session.award(member))
        check('兩件掉落都被發放（沒有遺失）', total == 2, str(total))
    finally:
        clock.restore()


def test_quit_does_not_wait_for_the_grace_period():
    print()
    print('=== 9. 明確中斷的成員不等寬限期 ===', flush=True)
    session = make_session()
    clock = FakeClock(session)
    try:
        session.contribute(1, 'Alice', [drop(ref=1202)])
        # Bob interrupts the game: it said goodbye, so it will never
        # report.  The settlement must not wait for it.
        session.quit(2)
        check('Bob 被標記為中斷', session.members[2]['quit'] is True)
        check('Bob 不需要等寬限期',
              session.member_expired(session.members[2]) is False)
        view = session.view(1)
        check('中斷的成員不阻擋結算 ready', view['ready'] is True,
              str(view['ready']))
        check('結算已進入挑選階段（result 還是 None）',
              view['result'] is None, json_dumps(view['result']))
        # The pick phase can run without Bob.
        session.pick(1, {'0': 'greed'})
        view = session.view(1)
        check('中斷的成員不阻擋仲裁', bool(view['result']),
              json_dumps(view['result']))
    finally:
        clock.restore()


def test_quit_member_never_reports():
    print()
    print('=== 10. 明確中斷的成員永遠不回報 ===', flush=True)
    session = make_session()
    clock = FakeClock(session)
    try:
        session.quit(1)
        session.quit(2)
        check('全員中斷：結算視為 ready', session.all_done() is True)
        check('全員中斷：結算被仲裁', bool(session.view(1)['result']),
              json_dumps(session.view(1)['result']))
        # The session does not wait forever for a report that is never
        # coming.
        check('中斷的成員不需要回報期限',
              session.report_expired() is True)
    finally:
        clock.restore()


def test_leave_does_not_evict_a_newer_connection():
    print()
    print('=== 11. 舊連線關閉不會踢掉新連線 ===', flush=True)
    # The official client replaces the plaza session with the run session.
    # When the old run socket dies after the new one arrived, the member
    # is still playing: it must not be marked as gone, or the settlement
    # gives up on a member that is still in the game.
    import asyncio

    class FakeMember:
        def __init__(self, mid, ws):
            self.mid = mid
            self.ws = ws
            self.pid = mid
            self.name = 'M%d' % mid
            self.look = {}

    class FakeRoom:
        def __init__(self):
            self.members = {}
            self.host = 1
            self.quit = set()
            self.party = None

        def promote(self):
            for mid in sorted(self.members):
                self.host = mid
                return mid
            return self.host

    async def run_it():
        room = FakeRoom()
        old_ws = object()
        new_ws = object()
        old = FakeMember(1, old_ws)
        new = FakeMember(1, new_ws)
        room.members[1] = new
        # The stale socket closes now.
        evicted = await coop.leave(room, old)
        return evicted, room

    evicted, room = asyncio.run(run_it())
    check('舊連線關閉時不會踢掉新連線', evicted is False, str(evicted))
    check('新連線仍在房間裡', 1 in room.members, str(sorted(room.members)))


def test_unpicked_member_falls_back_to_greed():
    print()
    print('=== 12. 沒選的成員自動視為 Greed ===', flush=True)
    # This is the official rule: "Quien no elige a tiempo va a Greed".
    # A member that reported its drops but never picked (it closed the
    # game, lost its connection, or was not watching the screen) was
    # pushed out of the pool silently and got nothing at all.
    session = make_session()
    clock = FakeClock(session)
    try:
        session.contribute(1, 'Alice', [drop(ref=1202)])
        session.contribute(2, 'Bob', [drop(ref=2102)])
        # Alice picks, Bob never picks.
        session.pick(1, {'0': 'greed'})
        check('Bob 還沒選時結算仍未仲裁',
              session.view(1)['result'] is None,
              json_dumps(session.view(1)['result']))
        # The pick window closes.
        clock.advance(session.pick_window() + 1)
        view = session.view(1)
        check('挑選視窗到期後仲裁完成', bool(view['result']),
              json_dumps(view['result']))
        # Bob fell back to Greed, so he is in the pool for the drop.
        entry = view['result'].get('0') or {}
        check('Bob 也參與了仲裁（自動 Greed）',
              any(row[0] == 1 for row in entry.get('r') or []),
              json_dumps(entry))
        # Whether Bob won the roll or not, he is not excluded from the
        # pool any more.
        check('Bob 不是被排除在池子外',
              1 in [row[0] for row in entry.get('r') or []],
              json_dumps(entry))
    finally:
        clock.restore()


def test_unpicked_member_can_win_the_roll():
    print()
    print('=== 13. 沒選的成員也能贏到掉落 ===', flush=True)
    # The whole point of the fallback: the member that never clicked is
    # still a full participant.  Before the fix it could never win
    # anything, so a run that was interrupted lost its share.
    session = make_session()
    clock = FakeClock(session)
    try:
        session.contribute(1, 'Alice', [drop(ref=1202)])
        session.contribute(2, 'Bob', [drop(ref=2102)])
        session.pick(1, {'0': 'greed'})
        clock.advance(session.pick_window() + 1)
        view = session.view(1)
        entry = view['result'].get('0') or {}
        winner = entry.get('win')
        check('仲裁有贏家', winner in (0, 1), json_dumps(entry))
        total = 0
        for member in (1, 2):
            total += len(session.award(member))
        # Both members contributed one drop, so the pool holds two drops
        # and both of them have to be awarded: none of them may vanish.
        check('兩件掉落都有發給人（沒有消失）', total == 2, str(total))
    finally:
        clock.restore()


def test_pick_window_grows_with_the_pool():
    print()
    print('=== 14. 挑選時間隨掉落數量增加 ===', flush=True)
    # The official client: "el tiempo para elegir crece con lo que haya
    # que repartir".  A fixed 30 s window was not enough for a pool of
    # nineteen items, and everybody who did not click in time was pushed
    # out of the pool.
    session = make_session()
    clock = FakeClock(session)
    try:
        session.contribute(1, 'Alice', [drop(ref=1202)])
        session.contribute(2, 'Bob', [drop(ref=2102)])
        small = session.pick_window()
        # The pool holds one drop from each member, so the window is the
        # base time plus the per-drop allowance.
        check('小池子的視窗符合公式',
              small == coop.GROUP_PICK_SECONDS +
              coop.GROUP_PICK_PER_DROP * len(session.drops), str(small))

        # A big pool: nineteen drops, like the run that failed.
        big = coop.GroupLoot('gk-big', [(1, 'Alice'), (2, 'Bob')])
        big.contribute(1, 'Alice', [drop(ref=1202 + i) for i in range(19)])
        big.contribute(2, 'Bob', [drop(ref=2202 + i) for i in range(19)])
        big_window = big.pick_window()
        check('大池子的視窗比較長', big_window > small,
              '%d vs %d' % (big_window, small))
        check('大池子的視窗有上限',
              big_window <= coop.GROUP_PICK_MAX_SECONDS, str(big_window))
        check('十九件掉落至少給 60 秒',
              big_window >= 60, str(big_window))
    finally:
        clock.restore()


def test_quit_member_still_keeps_its_report():
    print()
    print('=== 15. 說了再見但已回報的成員仍保留戰利品 ===', flush=True)
    # The official rule: "Lo que ganes es tuyo aunque te hayas ido
    # antes o se te haya cortado la conexión".  A member that said
    # goodbye *after* it reported its drops keeps its share.
    session = make_session()
    clock = FakeClock(session)
    try:
        session.contribute(1, 'Alice', [drop(ref=1202)])
        session.contribute(2, 'Bob', [drop(ref=2102)])
        session.quit(2)
        session.pick(1, {'0': 'greed'})
        clock.advance(session.pick_window() + 1)
        view = session.view(1)
        entry = view['result'].get('0') or {}
        check('Bob 仍然參與仲裁（已回報就保留戰利品）',
              any(row[0] == 1 for row in entry.get('r') or []),
              json_dumps(entry))
    finally:
        clock.restore()


def main():
    test_abandon_keeps_report_window_open()
    test_report_window_expiry()
    test_late_report_reopens()
    test_claim_freezes_awards()
    test_hard_timeout()
    test_need_limit()
    test_member_records_have_the_same_fields()
    test_still_playing_member_is_not_given_up_on()
    test_quit_does_not_wait_for_the_grace_period()
    test_quit_member_never_reports()
    test_leave_does_not_evict_a_newer_connection()
    test_unpicked_member_falls_back_to_greed()
    test_unpicked_member_can_win_the_roll()
    test_pick_window_grows_with_the_pool()
    test_quit_member_still_keeps_its_report()
    print()
    failed = [i for i, ok in enumerate(RESULTS) if not ok]
    print('%d/%d 通過' % (len(RESULTS) - len(failed), len(RESULTS)), flush=True)
    return 0 if not failed else 1


if __name__ == '__main__':
    raise SystemExit(main())
