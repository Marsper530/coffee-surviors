"""The Ms008 challenge (stage `mvp_arena`): its prize and its letter.

The official client finishes an arena run in three steps that the local
backend did not have at all, so the arena could not be completed:

    POST api/arena-prize {key, kills}  -> {got: 1|0}
    GET  api/mail                       -> {mail:[...], unread, pending}
    POST api/mail/read                  -> the same list
    POST api/mail/delete {id}           -> the same list
    POST api/op {op:"mail", id}         -> the claim, which grants the card

The client calls `arena-prize` with the kills of the run when the arena
was won, and then expects the prize to arrive as a letter that the mail
carrier hands out.  Before this module the letter carrier was an empty
shell and `arena-prize` did not exist, so a won arena ended in a request
that the server could not answer.

The letter carries the Baphomet Card [Prize].  The card is 94147: the
build maps that id onto the album card 4147 (`Ku={94147:4147}`), which is
the Baphomet card the client shows as "Baphomet Card [Prize]" and the
card whose picture it draws in the arena dialog.

The prize is one per account, so the letter is keyed by the account: a
second win finds the letter already there and grants nothing.

The arena itself gives no loot and no character EXP (the client says so
in its own dialog: "Sin botín ni EXP de personaje"), so the settlement
of an arena run is refused by `standalone.run_cap`, which gives the
arena an empty cap, and the run is not a growth proof.
"""
import json
import time

from psycopg.types.json import Jsonb

STAGE = 'mvp_arena'
PRIZE_CARD = 94147
MAIL_ID = 1
MAIL_KEY = 'ms008-prize-v1'


def _bosses(stage):
    return list(stage.get('bosses') or [])


def award(con, account, run, kills, stage, reject):
    """The prize of a won arena run.

    The letter is only written when the run really was an arena run that
    lasted long enough for the boss wave and that defeated every boss
    the arena brings together.  The client reports the kills, so the
    server checks them against the stage it owns: the arena's own boss
    list, not the list the client sends.
    """
    if run is None or run['stage'] != STAGE:
        raise reject('run', 403)
    elapsed = time.time() - run['started'].timestamp()
    if not isinstance(kills, dict) or any(type(n) is not int or n < 0 for n in kills.values()):
        raise reject('kills')
    bosses = _bosses(stage)
    if not bosses:
        raise reject('stage')
    # The boss wave of the arena starts a minute into the run, so a run
    # that is younger than that cannot have defeated the bosses.
    if elapsed < max(b['t'] for b in bosses):
        raise reject('clock')
    if sum(kills.values()) > max(100, elapsed * 100):
        raise reject('clock')
    if any(kills.get(b['id'], 0) < 1 for b in bosses):
        raise reject('kills')
    return {'got': int(make_letter(con, account['id']))}


def make_letter(con, account_id):
    """Write the prize letter, once.

    The insert is the lock: a second win finds the row already there and
    grants nothing, so the prize stays one per account even when two
    runs of the same account are settled at the same time.
    """
    letter = {
        'id': MAIL_ID, 'kind': 'gift', 'at': int(time.time() * 1000),
        'read': False, 'claimed': False,
        'title': {'es': 'Desafío de Ms008', 'en': "Ms008's Challenge", 'zh': 'Ms008 的挑戰'},
        'body': {'es': 'Has vencido a todos los jefes.',
                 'en': 'You defeated every boss.',
                 'zh': '你擊敗了所有頭目。請領取巴風特卡片［獎品］。'},
        'attach': {'cards': {str(PRIZE_CARD): 1}, 'bound': True},
    }
    sent = con.execute(
        'INSERT INTO localro.services(account,key,value) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING RETURNING key',
        (account_id, MAIL_KEY, Jsonb(letter))).fetchone()
    return sent is not None


def letter_of(con, account_id):
    row = con.execute('SELECT value FROM localro.services WHERE account=%s AND key=%s',
                      (account_id, MAIL_KEY)).fetchone()
    return row['value'] if row else None


def save_letter(con, account_id, letter):
    con.execute('UPDATE localro.services SET value=%s WHERE account=%s AND key=%s',
                (Jsonb(letter), account_id, MAIL_KEY))


def view(con, account):
    """The letter carrier: the letters the account may still read."""
    letter = letter_of(con, account['id'])
    visible = bool(letter) and not letter.get('deleted')
    letters = [letter] if visible else []
    return {'mail': letters,
            'unread': sum(1 for x in letters if not x.get('read')),
            'pending': sum(1 for x in letters if not x.get('claimed'))}


def read(con, account, body, reject):
    """Mark the letter as read."""
    letter = letter_of(con, account['id'])
    if not letter or letter.get('deleted'):
        raise reject('missing', 404)
    if body.get('id') is not None and body['id'] != MAIL_ID:
        raise reject('missing', 404)
    letter['read'] = True
    save_letter(con, account['id'], letter)
    return view(con, account)


def delete(con, account, body, reject):
    """Throw the letter away, once it has been collected."""
    letter = letter_of(con, account['id'])
    if not letter or letter.get('deleted'):
        raise reject('missing', 404)
    if type(body.get('id')) is not int or body['id'] != MAIL_ID:
        raise reject('missing', 404)
    if not letter.get('claimed'):
        raise reject('pending', 409)
    letter['deleted'] = True
    save_letter(con, account['id'], letter)
    return view(con, account)


def claim(con, account, body, reject):
    """Collect the prize of the letter.

    The card goes into the album of the account, so the claim is a write
    of the document and not of the letter alone.  The claim is idempotent:
    a second claim of a letter that was already collected grants nothing
    and refuses nothing, so a reply that was lost on the way does not
    cost the player the prize nor hand it out twice.
    """
    letter = letter_of(con, account['id'])
    if not letter or letter.get('deleted'):
        raise reject('missing', 404)
    if type(body.get('id')) is not int or body['id'] != MAIL_ID:
        raise reject('missing', 404)
    doc = dict(account['doc'])
    if letter.get('claimed'):
        return doc, []
    bag = json.loads(doc.get('account.v1', '{}'))
    cards = bag.setdefault('cards', {})
    cards[str(PRIZE_CARD)] = cards.get(str(PRIZE_CARD), 0) + 1
    doc['account.v1'] = json.dumps(bag, separators=(',', ':'), ensure_ascii=False)
    letter.update(claimed=True, read=True)
    save_letter(con, account['id'], letter)
    return doc, [PRIZE_CARD]
