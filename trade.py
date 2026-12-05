"""Server-side player trading: the state machine and the authoritative settlement.

The shipped 12-01 client speaks the trade protocol on the plaza socket:

  client -> server
    {t:"tradeReq", id:<other player id>}     ask to trade
    {t:"tradeReply", id:<asker id>, ok:<bool>}  answer the ask
    {t:"tradeOffer", o:<offer>}               set what you give
    {t:"tradeLock"}                           press OK
    {t:"tradeConfirm"}                        press "Comerciar"
    {t:"tradeCancel"}                         cancel
    {t:"tradeChat", text:<str>}               chat with the other side

  server -> client
    {t:"tradeAsk", id:<asker id>, name:<asker name>}
    {t:"tradeOpen", name:<other name>, allow:<trade projection>}
    {t:"tradeOffer", o:<offer>, free:[<uids>]}
    {t:"tradeState", me:{lock,ok}, them:{lock,ok}, mv:<int>, tv:<int>}
    {t:"tradeChat", name:<author name>, text:<str>, id:<author id>}
    {t:"tradeDone", give:<offer>, get:<offer>}
    {t:"tradeEnd", why:<reason>}

The offer shape the client builds is
    {gear:[{uid,itemId,cards,quality,refine,affixes,ilvl,tier}],
     cards:[[card id,count]], ores:[[ore id,count]], kafra:<int>}
Only the uids and the counts are taken from the client: the server owns the
accounts, so every value it shows and every item it moves comes from the
saved account, never from the client.

The rules the server enforces are the ones the shipped build states in its
own trading help text (the "Comercio" panel of the trade window):

  * every thing is worth 1.7x what the ore merchant pays for it, a piece
    also counts its socketed cards, and a Kafra point is worth 1;
  * a trade only goes through when both sides are worth the same, with a
    10% difference at most;
  * an account has to be three days old and can make five trades a day;
  * an offer holds at most five pieces and ten card stacks;
  * only what you earned in runs and never wore can be given: equipping a
    piece binds it, and what you receive in a trade is bound for good;
  * ores cannot be traded.

The account age is read from the account row, so it can be relaxed on a
private deployment with COFFEE_TRADE_MIN_ACCOUNT_DAYS.

The settlement is the authoritative part: the server re-checks every uid
and every count against the accounts as they are at that moment (under a
row lock), computes the two values with the engine's own merchant prices,
and writes both accounts in one transaction.
"""

import asyncio
import json
import os
import secrets
import time
from pathlib import Path

from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parent
RULES = json.loads((ROOT / 'client/rules.json').read_text('utf8'))

# The rules of the shipped trade window.
OFFER_GEAR_LIMIT = 5
OFFER_CARD_STACK_LIMIT = 10
VALUE_FACTOR = 1.7      # a thing is worth 1.7x what the merchant pays
BALANCE_FACTOR = 0.9    # the smaller side must reach 90% of the larger
TRADES_PER_DAY = 5
ASK_TIMEOUT = 30.0
SESSION_TIMEOUT = 300.0


def min_account_days():
    try:
        return max(0, int(os.environ.get('COFFEE_TRADE_MIN_ACCOUNT_DAYS', '3')))
    except ValueError:
        return 3


class TradeError(Exception):
    """A refusal.  `why` is the reason the client shows in its chat line."""

    def __init__(self, why, detail=''):
        super().__init__(why)
        self.why = why
        self.detail = detail


def empty_offer():
    return {'gear': [], 'cards': [], 'ores': [], 'kafra': 0}


# -- the account side of the ledger -------------------------------------

LEDGER_KEY = 'trade.v1'


def trade_ledger(con, aid):
    row = con.execute('SELECT value FROM localro.services WHERE account=%s AND key=%s',
                       (aid, LEDGER_KEY)).fetchone()
    return dict(row['value']) if row else {}


def seed_ledger(con, aid, balance):
    """Give a fresh account its tradable Kafra pile.

    Only the Kafra an account earns from now on can be given away: what
    it had before is spent first, in the shop, the blacksmith or the
    tower.  The pile therefore starts empty, unless a private deployment
    relaxes that with COFFEE_TRADE_SEED_KAFRA.
    """
    if con.execute('SELECT 1 FROM localro.services WHERE account=%s AND key=%s',
                   (aid, LEDGER_KEY)).fetchone():
        return
    seed = max(0, int(os.environ.get('COFFEE_TRADE_SEED_KAFRA', '0')))
    save_trade_ledger(con, aid, {'kafra': min(seed, int(balance or 0)), 'bound': [], 'days': {}})


def save_trade_ledger(con, aid, ledger):
    con.execute(
        'INSERT INTO localro.services(account,key,value) VALUES(%s,%s,%s) '
        'ON CONFLICT(account,key) DO UPDATE SET value=EXCLUDED.value',
        (aid, LEDGER_KEY, Jsonb(ledger)))


# -- the offer ------------------------------------------------------------

def parse_offer(raw):
    """Read the client's offer and keep only what the server can check.

    The gear entries carry a whole item, but the server ignores everything
    but the uid: the item itself is read back from the account it belongs
    to, so a client cannot describe a piece that is worth more than it is.
    """
    if not isinstance(raw, dict):
        raise TradeError('missing')
    gear = raw.get('gear') or []
    cards = raw.get('cards') or []
    ores = raw.get('ores') or []
    if not isinstance(gear, list) or not isinstance(cards, list) or not isinstance(ores, list):
        raise TradeError('missing')
    if len(gear) > 50 or len(cards) > 50 or len(ores) > 50:
        raise TradeError('missing')
    uids = []
    for entry in gear:
        if not isinstance(entry, dict):
            raise TradeError('missing')
        uid = entry.get('uid')
        if not isinstance(uid, str) or not uid or len(uid) > 80:
            raise TradeError('missing')
        uids.append(uid)
    if len(set(uids)) != len(uids):
        raise TradeError('missing')
    if len(uids) > OFFER_GEAR_LIMIT:
        # The rules cap an offer at five pieces; a client that offers more
        # has the extra ones dropped rather than the trade refused.
        uids = uids[:OFFER_GEAR_LIMIT]
    stacks = []
    seen = set()
    for pair in cards:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise TradeError('missing')
        try:
            card_id = int(pair[0])
            count = int(pair[1])
        except (TypeError, ValueError):
            raise TradeError('missing')
        if card_id <= 0 or count <= 0 or count > 1000000:
            raise TradeError('missing')
        if card_id in seen:
            raise TradeError('missing')
        seen.add(card_id)
        stacks.append([card_id, count])
    if len(stacks) > OFFER_CARD_STACK_LIMIT:
        stacks = stacks[:OFFER_CARD_STACK_LIMIT]
    # Ores cannot be traded.  The client still lets a player pick them, so
    # they are dropped from the offer instead of refusing the whole trade.
    try:
        kafra = int(raw.get('kafra') or 0)
    except (TypeError, ValueError):
        raise TradeError('missing')
    if kafra < 0 or kafra > 100000000:
        raise TradeError('missing')
    return {'gear': uids, 'cards': stacks, 'ores': [], 'kafra': kafra}


def public_offer(offer, inventory_by_uid):
    """The offer as the client renders it (the gear needs its item back)."""
    gear = []
    for uid in offer['gear']:
        item = inventory_by_uid.get(uid)
        if item is None:
            continue
        gear.append({k: item.get(k) for k in
                     ('uid', 'itemId', 'cards', 'quality', 'refine', 'affixes', 'ilvl', 'tier')})
    return {'gear': gear, 'cards': [list(pair) for pair in offer['cards']],
            'ores': [], 'kafra': offer['kafra']}


# -- the account projection ----------------------------------------------

def account_state(doc):
    """The account projection the engine works on."""
    if not isinstance(doc,dict):
        raise ValueError('the document is not an object')
    account = json.loads(doc.get('account.v1') or '{}')
    characters = json.loads(doc.get('characters.v1') or '[]')
    if not isinstance(account,dict) or not isinstance(characters,list):
        raise ValueError('the document does not hold a usable projection')
    return account, characters


def equipped_uids(characters):
    uids = set()
    for character in characters:
        for uid in (character.get('equipped') or {}).values():
            if uid:
                uids.add(uid)
    return uids


def item_locked(item, worn, bound):
    """Whether a piece is out of reach for a trade.

    Starter gear, the gear that belongs to a character, protected gear,
    the gear that was worn, the gear that came in through a trade, the
    gear with a jewel in it and the gear with a card in it cannot be
    given away.
    """
    definition = RULES['items'].get(str(item.get('itemId')), {})
    if item.get('owner') or definition.get('starter'):
        return True
    uid = item.get('uid')
    if item.get('safe') or uid in worn or uid in bound:
        return True
    if item.get('jewels'):
        return True
    if any(card for card in (item.get('cards') or [])):
        return True
    return False


def trade_projection(con, aid, doc):
    """What the account may give away, and what it may not.

    The client reads this from every save reply and from the `allow`
    field of the tradeOpen frame, so it has to be the real list: an empty
    one is what used to make the trade window always empty.

    `uids` are the pieces that can be given away and `bound` are the ones
    that cannot.  The client marks the bound ones with its "No
    comerciable" tag, so `bound` has to carry every piece that is out of
    reach, not only the ones a trade bound.
    """
    state, characters = account_state(doc)
    ledger = trade_ledger(con, aid)
    bound = set(ledger.get('bound') or [])
    worn = equipped_uids(characters)
    uids = []
    locked = []
    for item in state.get('inventory') or []:
        uid = item.get('uid')
        if not isinstance(uid, str) or not uid:
            continue
        if item_locked(item, worn, bound):
            locked.append(uid)
            continue
        uids.append(uid)
    cards = {}
    for card_id, count in (state.get('cards') or {}).items():
        try:
            count = int(count)
        except (TypeError, ValueError):
            continue
        if count > 0:
            cards[str(card_id)] = count
    return {
        'uids': uids,
        'bound': locked,
        'cards': cards,
        'ores': {},          # ores cannot be traded
        'kafra': int(ledger.get('kafra') or 0),
    }


def offer_view(con, account_row, offer):
    """The offer as the other side sees it, with the real gear in it."""
    state, _ = account_state(account_row['doc'])
    inventory = {item.get('uid'): item for item in (state.get('inventory') or [])}
    return public_offer(offer, inventory)


def safe_value(native, con, account_row, offer):
    """The worth of an offer, ignoring what the account no longer holds.

    A piece that was equipped, sold or given away in the meantime is not
    part of the offer any more, so it does not count towards the value:
    the trade is refused later, when both accounts are locked.
    """
    state, _ = account_state(account_row['doc'])
    held = {item.get('uid') for item in (state.get('inventory') or [])}
    cards = {str(card_id): count for card_id, count in (state.get('cards') or {}).items()}
    gear = [uid for uid in offer['gear'] if uid in held]
    stacks = [[card_id, count] for card_id, count in offer['cards']
              if int(cards.get(str(card_id), 0)) >= count]
    try:
        reply = native(account_row['doc'], {
            'op': 'tradeValue', 'uids': gear,
            'cards': stacks, 'kafra': offer['kafra']})
    except Exception as error:
        print('trade_value_failed aid=%s gear=%s cards=%s error=%s'
              % (account_row.get('id'), gear, stacks, error), flush=True)
        return 0
    return int(reply['value'])


def session_values(con, native, session):
    """The worth of both offers, as the accounts see them."""
    values = {}
    for pid, side in session.sides.items():
        row = con.execute('SELECT * FROM localro.accounts WHERE id=%s', (side.aid,)).fetchone()
        if row is None:
            values[pid] = 0
            continue
        values[pid] = safe_value(native, con, row, session.offers[pid])
    return values


def load_account(con, aid):
    row = con.execute('SELECT * FROM localro.accounts WHERE id=%s', (aid,)).fetchone()
    return row


def account_row(con, aid):
    """The account of a player, as it is saved."""
    return con.execute('SELECT * FROM localro.accounts WHERE id=%s', (aid,)).fetchone()


def allow_projection(con, account):
    """The projection the trade window opens with.

    The client reads the tradable list from here: `uids` are the pieces it
    may offer, `cards` the card stacks it may offer, `kafra` the Kafra it
    may hand over, and `free` the pieces that do not count towards the
    value of the trade.

    The card stacks are a list of pairs here, while the save reply carries
    them as a mapping: the client reads the two shapes differently, so
    they cannot be the same value.
    """
    projection = trade_projection(con, account['id'], account['doc'])
    cards = [[int(card_id), count] for card_id, count in projection['cards'].items()]
    return {
        'uids': list(projection['uids']),
        'bound': list(projection['bound']),
        'cards': cards,
        'ores': {},
        'kafra': int(projection['kafra']),
        'free': [],
    }


def merge_doc(original, engine_doc):
    """Put the engine's result back into the account it came from.

    The engine only writes the two keys it owns: everything else the
    account carries (`run.v1`, `custom.v1`, the run state of a session in
    progress) has to survive the write, so the result is merged and not
    substituted.
    """
    merged = dict(original or {})
    for key, value in (engine_doc or {}).items():
        merged[key] = value
    return merged


def sync_doc_kafra(con, aid, old_doc, new_doc):
    """Keep the tradable Kafra pile in step with a written account."""
    before, _ = account_state(old_doc)
    after, _ = account_state(new_doc)
    sync_kafra_pool(con, aid, int(before.get('kafra') or 0), int(after.get('kafra') or 0))


def offer_value(native, con, account_row, offer):
    """The worth of an offer, with the engine's own merchant prices.

    A thing is worth 1.7x what the ore merchant pays for it, a piece also
    counts its socketed cards, and a Kafra point is worth 1.
    """
    try:
        reply = native(account_row['doc'], {
            'op': 'tradeValue', 'uids': offer['gear'],
            'cards': offer['cards'], 'kafra': offer['kafra']})
    except Exception:
        # The engine refuses an offer that names something the account does
        # not hold; that is a missing item, not a server fault.
        raise TradeError('missing')
    return int(reply['value'])


def sync_kafra_pool(con, aid, before, after):
    """Keep the tradable Kafra pile in step with the account balance.

    The account currency lives in two piles: what the account already had
    can be spent on everything but not traded, and what it earns from now
    on (sales, mail, trades) is tradable.  Spending uses the old pile
    first, so the tradable pile survives a purchase.
    """
    delta = int(after) - int(before)
    if delta == 0:
        return
    ledger = trade_ledger(con, aid)
    pool = int(ledger.get('kafra') or 0)
    if delta > 0:
        pool += delta
    else:
        spend = -delta
        legacy = max(0, int(before) - pool)
        taken = min(legacy, spend)
        spend -= taken
        pool = max(0, pool - spend)
    balance = int(after)
    ledger['kafra'] = max(0, min(pool, balance))
    save_trade_ledger(con, aid, ledger)


# -- validation -----------------------------------------------------------

def check_tradable(con, account, offer):
    """Check the offer against the account as it is right now.

    This is what makes the server authoritative: the client says what it
    wants to give, and the server looks it up in the saved account.
    """
    aid = account['id']
    state, characters = account_state(account['doc'])
    ledger = trade_ledger(con, aid)
    bound = set(ledger.get('bound') or [])
    worn = equipped_uids(characters)
    inventory = {item.get('uid'): item for item in (state.get('inventory') or [])}
    for uid in offer['gear']:
        item = inventory.get(uid)
        if item is None:
            raise TradeError('missing')
        if item_locked(item, worn, bound):
            raise TradeError('missing')
    for card_id, count in offer['cards']:
        if int((state.get('cards') or {}).get(str(card_id), 0)) < count:
            raise TradeError('missing')
    if offer['kafra'] > int(state.get('kafra') or 0):
        raise TradeError('missing')
    if offer['kafra'] > int(ledger.get('kafra') or 0):
        raise TradeError('missing')


def trim_offer(con, account, offer):
    """The part of an offer the account can really give away.

    The client builds its offer from what the server told it it may
    give, but the server still checks the offer against the account: a
    piece that was equipped, protected or bound in the meantime is not
    part of the offer any more.
    """
    state, characters = account_state(account['doc'])
    ledger = trade_ledger(con, account['id'])
    bound = set(ledger.get('bound') or [])
    worn = equipped_uids(characters)
    inventory = {item.get('uid'): item for item in (state.get('inventory') or [])}
    gear = []
    for uid in offer['gear'][:OFFER_GEAR_LIMIT]:
        item = inventory.get(uid)
        if item is None:
            continue
        if item_locked(item, worn, bound):
            continue
        gear.append(uid)
    cards = []
    for card_id, count in offer['cards'][:OFFER_CARD_STACK_LIMIT]:
        if int((state.get('cards') or {}).get(str(card_id), 0)) >= count:
            cards.append([card_id, count])
    kafra = min(offer['kafra'],
                int(ledger.get('kafra') or 0),
                int(state.get('kafra') or 0))
    return {'gear': gear, 'cards': cards, 'ores': [], 'kafra': kafra}


def check_eligibility(con, account, side_name='', young='young', limit='limit'):
    """The account age and the daily trade limit.

    `young` and `limit` name the refusal the client shows: the reason is
    the same, but the player has to be told whose account it is.
    """
    days = min_account_days()
    row = con.execute('SELECT created_at FROM localro.accounts WHERE id=%s',
                      (account['id'],)).fetchone()
    if row is not None and days:
        age = (time.time() - row['created_at'].timestamp()) / 86400.0
        if age < days:
            raise TradeError(young)
    ledger = trade_ledger(con, account['id'])
    today = time.strftime('%Y-%m-%d', time.gmtime())
    if int((ledger.get('days') or {}).get(today, 0)) >= TRADES_PER_DAY:
        raise TradeError(limit)


# -- the session ----------------------------------------------------------

class Side:
    __slots__ = ('pid', 'aid', 'name', 'ws')

    def __init__(self, pid, aid, name, ws=None):
        self.pid = pid
        self.aid = aid
        self.name = name
        self.ws = ws


class Session:
    """One trade between two players."""

    def __init__(self, a, b, timeout=SESSION_TIMEOUT):
        self.sides = {a.pid: a, b.pid: b}
        self.partner = {a.pid: b.pid, b.pid: a.pid}
        self.offers = {a.pid: empty_offer(), b.pid: empty_offer()}
        self.locked = {a.pid: False, b.pid: False}
        self.confirmed = {a.pid: False, b.pid: False}
        self.done = False
        self.deadline = time.time() + timeout

    def side(self, pid):
        return self.sides.get(pid)

    def state_frame(self, pid):
        other = self.partner[pid]
        return {
            't': 'tradeState',
            'me': {'lock': self.locked[pid], 'ok': self.confirmed[pid]},
            'them': {'lock': self.locked[other], 'ok': self.confirmed[other]},
        }


class Registry:
    """The open trades and the pending asks.

    The people are the two sides that are currently online: the plaza
    socket knows the player, and the account behind it is the one the
    server writes.
    """

    def __init__(self):
        self.sessions = {}     # pid -> Session
        self.asks = {}         # askee pid -> [asker pid, deadline]
        self.people = {}       # pid -> Side

    def person(self, pid, aid, name, ws=None):
        side = self.people.get(pid)
        if side is None:
            side = Side(pid, aid, name, ws)
            self.people[pid] = side
        else:
            side.aid = aid
            side.name = name
            if ws is not None:
                side.ws = ws
        return side

    def session_of(self, pid):
        session = self.sessions.get(pid)
        return session if session is not None and not session.done else None

    def is_busy(self, pid):
        return self.session_of(pid) is not None or pid in self.asks

    def ask(self, asker_pid, askee_pid):
        """Open a pending ask."""
        if asker_pid == askee_pid:
            raise TradeError('same')
        if self.is_busy(asker_pid) or self.is_busy(askee_pid):
            raise TradeError('busy')
        if asker_pid not in self.people or askee_pid not in self.people:
            raise TradeError('gone')
        self.asks[askee_pid] = [asker_pid, time.time() + ASK_TIMEOUT]

    def open_session(self, asker_pid, askee_pid):
        """Start the trade between two players that agreed to it."""
        session = Session(self.people[asker_pid], self.people[askee_pid])
        self.sessions[asker_pid] = session
        self.sessions[askee_pid] = session
        return session

    def take_ask(self, askee_pid, asker_pid):
        """Take a pending ask, if it is the one that is being answered."""
        pending = self.asks.pop(askee_pid, None)
        if pending is None or pending[0] != asker_pid:
            raise TradeError('gone')

    def reply(self, askee_pid, asker_pid, ok):
        self.take_ask(askee_pid, asker_pid)
        if not ok:
            raise TradeError('declined')
        session = Session(self.people[asker_pid], self.people[askee_pid])
        self.sessions[asker_pid] = session
        self.sessions[askee_pid] = session
        return session

    def close(self, session):
        for pid in list(session.sides):
            self.sessions.pop(pid, None)

    def forget(self, pid):
        """Drop a player that left the plaza.

        The asks that name them are dropped too, in both directions: an
        ask waiting for them, and the asks they made that nobody answered
        yet.
        """
        self.people.pop(pid, None)
        self.asks.pop(pid, None)
        for askee, pending in list(self.asks.items()):
            if pending[0] == pid:
                self.asks.pop(askee, None)
        self.sessions.pop(pid, None)

    def expire_sessions(self):
        """Drop the trades nobody finished, and report them."""
        now = time.time()
        expired = []
        seen = set()
        for session in list(self.sessions.values()):
            if id(session) in seen:
                continue
            if session.deadline < now:
                seen.add(id(session))
                expired.append(session)
        for session in expired:
            self.close(session)
        return expired

    def expire(self):
        """Drop the asks nobody answered, and report them."""
        now = time.time()
        expired = []
        for askee in list(self.asks):
            if self.asks[askee][1] < now:
                asker = self.asks.pop(askee)[0]
                expired.append((askee, asker))
        return expired


# -- the settlement -------------------------------------------------------

def _new_uid(existing):
    while True:
        uid = secrets.token_hex(8)
        if uid not in existing:
            return uid


def settle(con, native, session):
    """Exchange the two offers, or refuse the trade.

    Both accounts are locked, both offers are checked again against the
    accounts as they are right now, and both sides are written in one
    transaction: a trade either happens completely or not at all.
    """
    ids = sorted(side.aid for side in session.sides.values())
    rows = {}
    for aid in ids:
        row = con.execute('SELECT * FROM localro.accounts WHERE id=%s FOR UPDATE',
                          (aid,)).fetchone()
        if row is None:
            raise TradeError('gone')
        rows[aid] = row
    for side in session.sides.values():
        check_tradable(con, rows[side.aid], session.offers[side.pid])

    # The values come from the engine's own merchant prices, so the number
    # the client shows is the number the server balances with.
    values = {}
    for pid, side in session.sides.items():
        offer = session.offers[pid]
        try:
            reply = native(rows[side.aid]['doc'], {
                'op': 'tradeValue', 'uids': offer['gear'],
                'cards': offer['cards'], 'kafra': offer['kafra']})
        except Exception as error:
            print('trade_value_failed aid=%s error=%s' % (side.aid, error), flush=True)
            raise TradeError('missing')
        values[pid] = int(reply['value'])
    first, second = (values[pid] for pid in list(session.sides)[:2])
    # The client refuses the same way: the smaller side has to reach 90%
    # of the larger one.
    if min(first, second) < max(first, second) * BALANCE_FACTOR - 1e-9:
        raise TradeError('balance')

    # The gear that changes hands is taken from the other account, so the
    # receiving side is given exactly what the giving side has.
    inventories = {}
    for side in session.sides.values():
        state, _ = account_state(rows[side.aid]['doc'])
        inventories[side.pid] = {item.get('uid'): item
                                 for item in (state.get('inventory') or [])}

    docs = {}
    received = {}
    given = {}
    got = {}
    for pid, side in session.sides.items():
        other_pid = session.partner[pid]
        give = session.offers[pid]
        get = session.offers[other_pid]
        other_inventory = inventories[other_pid]
        own_inventory = inventories[pid]
        existing = set(own_inventory)
        gear = []
        new_uids = []
        for uid in get['gear']:
            item = other_inventory.get(uid)
            if item is None:
                raise TradeError('missing')
            copy = dict(item)
            # The marks of the account it came from do not travel with it:
            # a piece that was worn or protected there is not worn or
            # protected here.
            copy.pop('owner', None)
            copy.pop('safe', None)
            # A uid that the receiving account already uses has to be
            # replaced, so the two inventories cannot end up with the same
            # uid in them.
            if copy.get('uid') in existing:
                copy['uid'] = _new_uid(existing)
            existing.add(copy['uid'])
            gear.append(copy)
            new_uids.append(copy['uid'])
        try:
            reply = native(rows[side.aid]['doc'], {
                'op': 'tradeApply',
                'give': {'gear': give['gear'], 'cards': give['cards'], 'kafra': give['kafra']},
                'get': {'gear': gear, 'cards': get['cards'], 'kafra': get['kafra']}})
        except Exception as error:
            # The engine refuses an offer the account cannot honour; the
            # trade does not happen and nothing is written.
            print('trade_apply_failed aid=%s error=%s' % (side.aid, error), flush=True)
            raise TradeError('missing')
        docs[side.aid] = merge_doc(rows[side.aid]['doc'], reply['doc'])
        received[side.aid] = new_uids
        # What each side gave and what it received, in the shape the
        # client renders in the tradeDone line.
        given[pid] = [own_inventory[uid] for uid in give['gear'] if uid in own_inventory]
        got[pid] = gear

    for aid, doc in docs.items():
        con.execute('UPDATE localro.accounts SET doc=%s, rev=rev+1 WHERE id=%s',
                    (Jsonb(doc), aid))
    for side in session.sides.values():
        ledger = trade_ledger(con, side.aid)
        # The Kafra points of a trade come out of the tradable pile and
        # the ones that come in join it, so what the account received in a
        # trade can be given away again.
        before = int((account_state(rows[side.aid]['doc'])[0]).get('kafra') or 0)
        after = int((account_state(docs[side.aid])[0]).get('kafra') or 0)
        pool = int(ledger.get('kafra') or 0) - session.offers[side.pid]['kafra']
        pool += session.offers[session.partner[side.pid]]['kafra']
        ledger['kafra'] = max(0, min(pool, after))
        bound = set(ledger.get('bound') or [])
        # What came in through a trade is bound to the account for good.
        bound.update(received[side.aid])
        ledger['bound'] = sorted(bound)
        today = time.strftime('%Y-%m-%d', time.gmtime())
        days = dict(ledger.get('days') or {})
        days[today] = int(days.get(today, 0)) + 1
        ledger['days'] = days
        save_trade_ledger(con, side.aid, ledger)
    session.done = True
    return {
        'values': values,
        'give': {pid: {'gear': given[pid], 'cards': [list(pair) for pair in session.offers[pid]['cards']],
                       'ores': [], 'kafra': session.offers[pid]['kafra']}
                 for pid in session.sides},
        'get': {pid: {'gear': got[pid], 'cards': [list(pair) for pair in session.offers[session.partner[pid]]['cards']],
                      'ores': [], 'kafra': session.offers[session.partner[pid]]['kafra']}
                for pid in session.sides},
    }


# -- the frames ------------------------------------------------------------

async def _send(send, pid, frame):
    """Send one frame to one player, if it is still there."""
    try:
        await send(pid, frame)
    except Exception:
        pass


async def end_session(session, send, why):
    """Close a trade and tell both sides why."""
    for pid in list(session.sides):
        await _send(send, pid, {'t': 'tradeEnd', 'why': why})


def _values(con, native, session):
    """The worth of both offers, as the accounts see them."""
    return session_values(con, native, session)


def _values_of(connect, native, session):
    """The worth of both offers, read over a connection of their own."""
    with connect() as con:
        return _values(con, native, session)


async def send_state(connect, native, session, send):
    """Tell both sides what the two offers are worth.

    The value comes from the engine's own merchant prices, so the number
    the client shows is the number the server balances with.
    """
    values = await asyncio.to_thread(_values_of, connect, native, session)
    for pid in list(session.sides):
        other = session.partner[pid]
        frame = session.state_frame(pid)
        frame['mv'] = int(values.get(pid, 0))
        frame['tv'] = int(values.get(other, 0))
        await _send(send, pid, frame)


def _check_trade(con, registry, asker_pid, askee_pid):
    """Check both accounts before the trade window opens.

    Both accounts are checked again before the window opens: an account
    that became too young, or that ran out of trades, does not get a
    window it cannot use.
    """
    for who, other in ((asker_pid, askee_pid), (askee_pid, asker_pid)):
        row = account_row(con, registry.people[who].aid)
        check_eligibility(con, row,
                          young='young' if who == asker_pid else 'youngThem',
                          limit='limit' if who == asker_pid else 'limitThem')


def _allows(con, registry, asker_pid, askee_pid):
    """What each side may give away, for the two windows."""
    allows = {}
    for who in (asker_pid, askee_pid):
        allows[who] = allow_projection(con, account_row(con, registry.people[who].aid))
    return allows


def _take_offer(con, session, pid, raw):
    """Read the client's offer and keep only what the account can give."""
    offer = parse_offer(raw)
    row = account_row(con, session.side(pid).aid)
    offer = trim_offer(con, row, offer)
    return offer, offer_view(con, row, offer)


def _settle_trade(connect, native, session):
    """Exchange the two offers, or refuse the trade.

    The connection is opened here: the settlement locks both accounts and
    writes them in one transaction, so it cannot share a connection with
    anything else.
    """
    with connect() as con:
        return settle(con, native, session)


async def handle_frame(registry, pid, data, send, connect, native):
    """One frame of the trade protocol.

    `send` is the way a frame reaches a player, `connect` opens a
    database connection and `native` runs the engine.
    """
    kind = data.get('t')

    # An ask that nobody answered is dropped before anything else, so a
    # late reply does not open a trade out of nowhere.
    for askee, asker in registry.expire():
        await _send(send, asker, {'t': 'tradeEnd', 'why': 'timeout'})

    if kind == 'tradeReq':
        target = data.get('id')
        if not isinstance(target, int):
            return
        try:
            def work():
                with connect() as con:
                    asker = registry.people.get(pid)
                    askee = registry.people.get(target)
                    if asker is None or askee is None:
                        raise TradeError('gone')
                    check_eligibility(con, account_row(con, asker.aid))
                    check_eligibility(con, account_row(con, askee.aid),
                                      young='youngThem', limit='limitThem')
                    registry.ask(pid, target)
            await asyncio.to_thread(work)
        except TradeError as error:
            await _send(send, pid, {'t': 'tradeEnd', 'why': error.why})
            return
        await _send(send, target, {'t': 'tradeAsk', 'id': pid,
                                   'name': registry.people[pid].name})
        return

    if kind == 'tradeReply':
        asker = data.get('id')
        if not isinstance(asker, int):
            return
        ok = bool(data.get('ok'))
        try:
            registry.take_ask(pid, asker)
        except TradeError as error:
            await _send(send, asker, {'t': 'tradeEnd', 'why': error.why})
            return
        if not ok:
            await _send(send, asker, {'t': 'tradeEnd', 'why': 'declined'})
            return
        try:
            def work():
                with connect() as con:
                    _check_trade(con, registry, asker, pid)
                    session = registry.open_session(asker, pid)
                    allows = _allows(con, registry, asker, pid)
                    return session, allows
            session, allows = await asyncio.to_thread(work)
        except TradeError as error:
            await _send(send, asker, {'t': 'tradeEnd', 'why': error.why})
            await _send(send, pid, {'t': 'tradeEnd', 'why': error.why})
            return
        for who, other in ((asker, pid), (pid, asker)):
            await _send(send, who, {'t': 'tradeOpen',
                                    'name': registry.people[other].name,
                                    'allow': allows[who]})
        await send_state(connect, native, session, send)
        return

    session = registry.session_of(pid)
    if session is None:
        return

    if kind == 'tradeOffer':
        try:
            def work():
                with connect() as con:
                    return _take_offer(con, session, pid, data.get('o'))
            offer, view = await asyncio.to_thread(work)
        except TradeError as error:
            await _send(send, pid, {'t': 'tradeEnd', 'why': error.why})
            return
        session.offers[pid] = offer
        await _send(send, session.partner[pid],
                    {'t': 'tradeOffer', 'o': view, 'free': []})
        await send_state(connect, native, session, send)
        return

    if kind == 'tradeLock':
        session.locked[pid] = True
        await send_state(connect, native, session, send)
        return

    if kind == 'tradeConfirm':
        session.confirmed[pid] = True
        if not all(session.confirmed.values()):
            await send_state(connect, native, session, send)
            return
        try:
            result = await asyncio.to_thread(_settle_trade, connect, native, session)
        except TradeError as error:
            registry.close(session)
            await end_session(session, send, error.why)
            return
        registry.close(session)
        for who in list(session.sides):
            await _send(send, who, {'t': 'tradeDone',
                                    'give': result['give'][who],
                                    'get': result['get'][who]})
        return

    if kind == 'tradeCancel':
        registry.close(session)
        await end_session(session, send, 'cancel')
        return

    if kind == 'tradeChat':
        text = str(data.get('text') or '')[:500]
        if not text:
            return
        side = session.side(pid)
        await _send(send, session.partner[pid],
                    {'t': 'tradeChat', 'name': side.name, 'text': text, 'id': pid})
        return


async def sweep(registry, send):
    """Drop the asks and the trades nobody finished.

    The client sends no frame while it waits, so the timeouts have to be
    checked on their own.
    """
    for askee, asker in registry.expire():
        await _send(send, asker, {'t': 'tradeEnd', 'why': 'timeout'})
    for session in registry.expire_sessions():
        await end_session(session, send, 'timeout')
