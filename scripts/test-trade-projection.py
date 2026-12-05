"""The real equipment UI consumes these fields even when trading is unavailable."""
import os
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault('DATABASE_URL', 'postgresql://unused')
import trade as trade_mod
from standalone import save_reply, client_reply


class StubResult:
    def __init__(self, row=None):
        self.row = row

    def fetchone(self):
        return self.row


class StubConnection:
    """A connection that holds no ledger and writes nothing.

    The projection only needs the trade ledger of the account, so a
    connection that answers "nothing is stored" is enough to check the
    shape the client reads.
    """

    def execute(self, *args, **kwargs):
        return StubResult(None)


class TradeProjection(unittest.TestCase):
    def account(self):
        return dict(id=1, name='contractqa', rev=0, doc={}, recovery='declined')

    def reply(self):
        return save_reply(StubConnection(), self.account())

    def test_empty_projection_matches_equipment_and_inventory_consumers(self):
        trade = self.reply()['trade']
        self.assertEqual(trade, dict(uids=[], bound=[], cards={}, ores={}, kafra=0))

    def test_projection_is_not_shared_mutable_state(self):
        one = self.reply()['trade']
        two = self.reply()['trade']
        one['uids'].append('synthetic')
        one['cards']['synthetic'] = 1
        self.assertEqual(two['uids'], [])
        self.assertEqual(two['cards'], {})

    def test_legacy_receipt_projection_does_not_change_saved_result(self):
        original = dict(rev=7, doc={'account.v1': '{}'}, trade={}, result={'paid': 200})
        repaired = client_reply(original)
        self.assertEqual(repaired['rev'], original['rev'])
        self.assertEqual(repaired['doc'], original['doc'])
        self.assertEqual(repaired['result'], original['result'])
        self.assertEqual(repaired['trade'],
                         dict(uids=[], bound=[], cards={}, ores={}, kafra=0))
        self.assertEqual(original['trade'], {})

    def test_allow_projection_carries_the_cards_as_pairs(self):
        """The client reads the two card shapes differently.

        The save reply carries the card stacks as a mapping, and the
        trade window reads them as a list of pairs, so they cannot be
        the same value.
        """
        con = StubConnection()
        account = self.account()
        projection = trade_mod.allow_projection(con, account)
        self.assertIsInstance(projection['cards'], list)
        self.assertEqual(projection['cards'], [])
        self.assertEqual(projection['uids'], [])
        self.assertEqual(projection['bound'], [])

    def test_starter_and_worn_gear_is_bound(self):
        """The client marks the bound pieces, so the list has to be real."""
        doc = {
            'account.v1': '{"inventory":[{"uid":"worn","itemId":2355,"cards":[]},'
                          '{"uid":"starter","itemId":1101,"cards":[],"owner":"c1"}],'
                          '"cards":{},"kafra":0,"materials":{},"unlocks":[],"jewels":{}}',
            'characters.v1': '[{"id":"c1","equipped":{"weapon":"worn"}}]',
        }
        projection = trade_mod.trade_projection(StubConnection(), 1, doc)
        self.assertEqual(projection['uids'], [])
        self.assertEqual(sorted(projection['bound']), ['starter', 'worn'])

    def test_gear_with_a_card_or_a_jewel_is_bound(self):
        """A piece with something in it cannot be given away."""
        doc = {
            'account.v1': '{"inventory":[{"uid":"socketed","itemId":2355,"cards":[1]},'
                          '{"uid":"jewelled","itemId":2355,"cards":[],"jewels":["g.int.3"]},'
                          '{"uid":"plain","itemId":2355,"cards":[]}],'
                          '"cards":{},"kafra":0,"materials":{},"unlocks":[],"jewels":{}}',
            'characters.v1': '[]',
        }
        projection = trade_mod.trade_projection(StubConnection(), 1, doc)
        self.assertEqual(projection['uids'], ['plain'])
        self.assertEqual(sorted(projection['bound']), ['jewelled', 'socketed'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
