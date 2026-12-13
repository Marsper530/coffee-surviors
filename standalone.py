"""Loopback deployment backend for the preserved RO Survivors browser client."""
import asyncio
from collections import defaultdict, deque
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import re
import secrets
import subprocess
import time

from aiohttp import web, WSMsgType
import psycopg
import tower
import lobby as lobby_mod
import coop as coop_mod
import trade as trade_mod
import pets as pets_mod
import arena as arena_mod
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

ROOT=Path(__file__).resolve().parent
DSN=os.environ['DATABASE_URL']
BUILD='9742f92f6'
LOCAL_VERSION='second-jobs-1'
# The ops a client is allowed to send to the engine.
#
# The engine knows a few ops that grant loot -- `groupClaim` writes the
# items a member won into the account, and `groupLoot` computes the
# drops of a party run -- and the server is the only one that may call
# them.  A client that could call `groupClaim` directly would hand
# itself any piece of gear it liked, so the ops the client may send are
# named here and everything else is refused.
#
# `loot` is here because the client settles its own run with it, and
# the server computes the drops of that run with the run's own seed.
CLIENT_OPS={'loot','tick','gacha','gclaim','gloot','gpick','gview','mail','runstate',
            'sell','buy','buyWeapon','incense','refine','jcraft','jbreak','jset','junset',
            'towerReset','petAccessory','secondSpecReset'}
limits=defaultdict(deque)
RULES=json.loads((ROOT/'client/rules.json').read_text('utf8'))
lobbies=lobby_mod.LobbyRegistry()
coops=coop_mod.CoopRegistry()
trades=trade_mod.Registry()

def native(doc,body,run=None):
    result=subprocess.run(['node',str(ROOT/'scripts/native-ledger.mjs')],input=json.dumps({'doc':doc,'body':body,'run':run},default=str),capture_output=True,text=True,encoding='utf8',timeout=20)
    if result.returncode:
        # The engine refuses a settlement for a reason that the player only
        # ever sees as "bad".  The reason is written down here, so a refused
        # run can be traced to the field that caused it instead of guessing.
        detail=(result.stderr or '').strip()
        code,_,reason=detail.partition('|')
        if code not in ('bad','missing','unsupported'):code='native'
        print(f'native_rejected code={code} reason={reason or "-"} op={body.get("op")}',flush=True)
        if body.get('op') in ('storyOffers','storyValidate'):
            stage=body.get('stage');stage=stage if isinstance(stage,str) and stage in RULES['stages'] else 'invalid'
            print(f'story_rejected version=1 phase={body["op"]} stage={stage} code={code}',flush=True)
        raise Reject(code,501 if code=='unsupported' else 400)
    reply=json.loads(result.stdout)
    if body.get('op')=='secondJobsValidate' and (not isinstance(reply,dict) or type(reply.get('starterGrantsVersion')) is not int or reply['starterGrantsVersion']!=1):
        raise Reject('nativeVersion',503)
    if body.get('op')=='storyValidate' and (not isinstance(reply,dict) or type(reply.get('storyGrantsVersion')) is not int or reply['storyGrantsVersion']!=1):
        raise Reject('nativeVersion',503)
    return reply

def connect(): return psycopg.connect(DSN,row_factory=dict_row)
def password_hash(password,salt=None):
    salt=salt or secrets.token_hex(16)
    return salt+':'+hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=16384,r=8,p=1).hex()

class Reject(Exception):
    def __init__(self,code,status=400,**extra): self.body={'error':code,**extra}; self.status=status

def bounded(value,depth=0):
    if depth>32: raise Reject('bad')
    if isinstance(value,dict):
        if len(value)>10000: raise Reject('bad')
        for k,v in value.items():
            if not isinstance(k,str) or len(k)>200: raise Reject('bad')
            bounded(v,depth+1)
    elif isinstance(value,list):
        if len(value)>20000: raise Reject('bad')
        for v in value: bounded(v,depth+1)
    elif isinstance(value,str):
        if len(value)>4000000: raise Reject('bad')
    elif isinstance(value,(int,float)) and (not math.isfinite(value) or abs(value)>1e15): raise Reject('bad')
    elif value is not None and not isinstance(value,(bool,int,float)): raise Reject('bad')

def valid_doc(doc):
    if not isinstance(doc,dict) or len(doc)>300: raise Reject('bad')
    for k,v in doc.items():
        if not re.fullmatch(r'[\w.-]{1,160}',k) or not isinstance(v,str): raise Reject('bad')
        try: parsed=json.loads(v)
        except ValueError: raise Reject('bad')
        bounded(parsed)
        if k=='characters.v1':
            if not isinstance(parsed,list) or len(parsed)>15: raise Reject('bad')
            ids=[c.get('id') for c in parsed if isinstance(c,dict)]
            if len(ids)!=len(parsed) or len(set(ids))!=len(ids): raise Reject('bad')
    return doc

def write_account(con, aid, old_doc, engine_doc):
    """Write an engine result back to an account.

    The engine only writes the keys it owns, so the result is merged into
    the account it came from.  The tradable Kafra pile follows the
    balance: what the account earns from now on can be given away, what
    it had before is spent first.
    """
    doc=merged_doc(old_doc,engine_doc)
    con.execute('UPDATE localro.accounts SET doc=%s,rev=rev+1 WHERE id=%s',(Jsonb(doc),aid))
    trade_mod.sync_doc_kafra(con,aid,old_doc,doc)
    return doc

def merged_doc(original, engine_doc):
    """Put an engine result back into the account it came from.

    The engine only writes the keys it owns: everything else the account
    carries (`run.v1`, `custom.v1`, the state of a run in progress) has to
    survive the write, so the result is merged and not substituted.
    """
    merged=dict(original or {})
    for key,value in (engine_doc or {}).items():
        merged[key]=value
    return merged

async def trade_send(pid, frame):
    """Send a trade frame to a player that is in the plaza.

    The trade registry knows the socket of every player that is online,
    so a frame reaches the other side of a trade without going through
    the lobby.
    """
    side=trades.people.get(pid)
    if side is None or side.ws is None or side.ws.closed:return
    try:
        await side.ws.send_json(frame)
    except Exception:
        pass


async def trade_sweeper():
    """Drop the asks and the trades nobody finished.

    The client sends no frame while it waits, so the timeouts have to be
    checked on their own.
    """
    while True:
        await asyncio.sleep(5.0)
        try:
            await trade_mod.sweep(trades,trade_send)
        except Exception:
            pass


async def coop_sweeper():
    """Watch the cooperative settlements.

    Two jobs:

    1. Drop the group sessions that outlived their hard timeout.  A
       cooperative session is created when the leader proposes the trip.
       If nobody ever reports -- every member interrupts the game before
       the run even starts -- the session would stay in memory forever,
       so it has to be swept on its own.

    2. Grant the share of the members that never came back for it.
       The client claims the moment it sees the result of the
       arbitration, but a member that lost its connection, or that
       closed the tab, never claims at all.  Its loot would then be lost
       silently, so the server grants it after the claim grace and tells
       the member about it the next time it saves.
    """
    while True:
        await asyncio.sleep(30.0)
        try:
            await asyncio.to_thread(close_dead_groups)
        except Exception:
            pass
        try:
            await asyncio.to_thread(settle_expired_groups)
        except Exception:
            pass


def group_open(gk,roster):
    """Create the loot session of a trip and write it down.

    The session is stored the moment the trip is proposed, so a restart
    of the web process in the middle of the run still knows the roster
    and can finish the settlement.
    """
    session=coops.open_group(gk,roster)
    with connect() as con:
        group_store(con,session)
    return session

def group_restore_all():
    """Put the unfinished settlements back into memory after a restart.

    A web restart in the middle of a party run used to throw the shared
    drop pool away: the four players were left on a settlement that could
    never finish, and the game screen hung on "Repartiendo el botín".
    """
    with connect() as con:
        rows=con.execute('SELECT gk,state FROM localro.group_sessions WHERE settling').fetchall()
        for row in rows:
            try:
                session=coop_mod.GroupLoot.from_state(row['state'])
            except Exception:
                continue
            coops.restore(row['gk'],session)
    return len(rows)

def settle_expired_groups():
    """Grant the share of the members that never claimed it.

    A member that does not come back for its share within the claim
    grace gets it granted by the server, and the grant is marked as
    pending: the client shows it the next time it logs in, so the loot
    is visible instead of silently lost.
    """
    with connect() as con:
        rows=con.execute('''SELECT gk FROM localro.group_sessions
                            WHERE settling ORDER BY updated''').fetchall()
        for row in rows:
            gk=row['gk']
            session=group_restore(con,gk)
            if session is None:continue
            session.resolve()
            if not session.finalized:continue
            deadline=(session.finalized_at or session.created)+coop_mod.GROUP_CLAIM_GRACE
            if time.time()<deadline:continue
            for account in list(session.members):
                if account in session.claimed:continue
                grant_group_share(con,session,account,pending=True)
            group_store(con,session)


def close_dead_groups():
    """Close the settlements that outlived their hard timeout.

    A session that nobody ever reported from is thrown away after the
    hard timeout.  It has to be closed in the database too, or the
    deployment gate would wait for it forever.
    """
    with connect() as con:
        dead=coops.sweep()
        for gk in dead:
            con.execute('UPDATE localro.group_sessions SET settling=false,updated=now() WHERE gk=%s',(gk,))
        return dead


def client_reply(value):
    # The equipment UI reads uids even when no trading is available
    # locally.  A reply that already carries the real projection keeps
    # it: the idempotent replay of a write returns the stored reply, and
    # an empty projection there would wipe the tradable list the client
    # already has.
    existing=value.get('trade')
    if isinstance(existing,dict) and existing:
        return value|{'px':1}
    return value|{'px':1,'trade':{'uids':[],'bound':[],'cards':{},'ores':{},'kafra':0}}

def ensure_trade_ledger(con, account):
    """Make sure the account has a trade ledger.

    The ledger holds what the account cannot give away any more (the gear
    that came in through a trade) and how many trades it has made today.
    """
    state,_=trade_mod.account_state(account['doc'])
    trade_mod.seed_ledger(con,account['id'],int(state.get('kafra') or 0))

def with_trade(con, aid, value):
    """Put the real trade projection into a reply.

    The client keeps its tradable list in `ni`, and it reads it from
    every save reply: an empty list is what used to make the trade window
    always empty.
    """
    row=con.execute('SELECT id,doc FROM localro.accounts WHERE id=%s',(aid,)).fetchone()
    if row is None:return value
    ensure_trade_ledger(con,row)
    return value|{'trade':trade_mod.trade_projection(con,row['id'],row['doc'])}

def save_reply(con,account,pending=None):
    # The `pending` list carries the loot of the settlements the member
    # never came back for.  The client shows it as "this run could not
    # be paid out at the end, it is in your account now", so a member
    # that was away when the settlement finished still sees what it
    # got instead of losing it silently.
    #
    # It is only filled in for the reply of a full save: the client
    # reads `pending` there, and nowhere else.  Putting it into every
    # reply would swallow the notice in a reply the client ignores.
    if pending is None:pending=[]
    return with_trade(con,account['id'],client_reply({k:account[k] for k in ('id','name','rev','doc','recovery')}))|{'pending':pending}

def character_pet(doc,character_id):
    """The pet a character takes along, if any."""
    for character in json.loads(doc.get('characters.v1','[]')):
        if character.get('id')==character_id and isinstance(character.get('pet'),str):
            return character['pet']
    return None

def account_secret(account):
    """A secret that only the server knows, per account.

    The egg roll is derived from the run, so a client could work out
    which runs drop an egg and pick the lucky ones.  The account's own
    salt is mixed into the roll, so the client cannot: it would need
    the salt, which never leaves the server.
    """
    stored=account['password_hash'] if isinstance(account,dict) else ''
    salt=stored.split(':')[0] if isinstance(stored,str) else ''
    return salt or 'anonymous'

def gear_score(doc,character_id):
    """The Gearscore of a character, from the original rule.

    The client never stores a Gearscore: it computes it from the
    equipped gear and the carried pet every time it draws the panel
    (`hl(char)` in the 12-01 build, `ul(char)` in 11-30).  The server
    used to read `char.gs`, a field the save format does not have, so
    every party panel showed `GS 0`.

    The number is asked of the engine because only the engine knows what
    a piece of gear is worth for a given job, and the stage unlock check
    compares a member's Gearscore against the stage's `gsMin`, so the
    server has to use the very same number the client shows.
    """
    try:
        reply=native(doc,{'op':'gearScore','char':character_id})
    except Reject:
        return 0
    value=reply.get('gs')
    return value if type(value) is int and value>=0 else 0

def stage_tier(stage):
    """The tier of a stage, from the rules of the build.

    The tier decides whether a stage has the raised requirement of a
    tier-3 run, and whether it drops Relics at all.  The rules file
    carries the same table the client shows, so the server knows the
    tier of a stage even when the engine cannot answer.
    """
    if not isinstance(stage,str):return 0
    for entry in RULES['story']:
        if entry.get('id')==stage or entry.get('story')==stage:
            tier=entry.get('tier')
            return tier if type(tier) is int else 0
    return 0

def run_gate(doc,character_id,stage,mask,easy=False):
    """The entry gate of a stage, from the original rule.

    The client checks a character's Gearscore against the `gsMin` of the
    stage before it lets the player in, and for a stage of tier 3 or
    more it raises that requirement with the number of tier-3
    conditions the run asks for:

        need = ceil(gsMin * (1 + 0.2 * conditions))

    (`Eu`, `Cu`, `Oi` and `zg` in the 12-01 build).  The number of
    conditions is the count of the four tier-3 checks (boss up,
    revenge, totem, caster), not the bitmask the client sends: `kN`
    turns the conditions into a bitmask on the way out and `Cu` turns
    them back into a count on the way in.

    The client-side check is only a courtesy -- a client that asked the
    server directly could walk into a tier-3 stage with no gear at all
    and take a run of Relics out of it -- so the server has to answer
    the same question with the same numbers.  The Gearscore comes from
    the very same rule the client shows (`hl`, the character and its
    pet), so the number the server refuses on is the number the player
    reads on the stage panel.

    `None` means the stage has no gate of its own (the endless tower,
    the arena), and the run is allowed.  It also means the engine could
    not answer, and then the gate is closed by the caller: a tier-3
    stage is never entered on a number the server could not check.
    """
    try:
        reply=native(doc,{'op':'runGate','char':character_id,'stage':stage,'mask':mask,'easy':easy})
    except Reject:
        return None
    if not isinstance(reply,dict):return None
    need=reply.get('need')
    gs=reply.get('gs')
    if need is None or type(need) is not int:return None
    if not isinstance(gs,(int,float)):return None
    return {'need':need,'gs':gs,'tier':reply.get('tier'),'conditions':reply.get('conditions')}

def player_gear_score(uid,char_id=None):
    """The Gearscore of the character the player is on.

    The account may own several characters, but the plaza and the party
    panel show the one the player is on.  `char_id` is that character;
    without it the first character of the save is used, which is only
    right for a player who never switched character.
    """
    with connect() as con:
        row=con.execute('SELECT doc FROM localro.accounts WHERE id=%s',(uid,)).fetchone()
    doc=row['doc'] if row else {}
    try:
        chars=json.loads(doc.get('characters.v1','[]'))
    except ValueError:
        chars=[]
    if not chars:return 0
    if char_id:
        for c in chars:
            if isinstance(c,dict) and c.get('id')==char_id:
                return gear_score(doc,char_id)
    return gear_score(doc,chars[0].get('id'))

def account_kills(con,aid):
    """The account's lifetime kill counters, per monster.

    The client keeps them in `achievements.v1` and uses them for the pet
    evolution ("defeat this monster N times").  The server counts them
    from the runs it settles, so an evolution cannot be forged with a
    doctored save.
    """
    row=con.execute('SELECT value FROM localro.services WHERE account=%s AND key=%s',(aid,'pet-kills')).fetchone()
    return dict(row['value']) if row and isinstance(row['value'],dict) else {}

def count_kills(con,aid,kills):
    """Add the kills of a settled run to the account's counters."""
    counts=account_kills(con,aid)
    changed=False
    for monster,count in (kills or {}).items():
        if type(count) is not int or count<=0:continue
        counts[monster]=counts.get(monster,0)+count
        changed=True
    if changed:
        con.execute('INSERT INTO localro.services VALUES(%s,%s,%s) ON CONFLICT(account,key) DO UPDATE SET value=EXCLUDED.value',(aid,'pet-kills',Jsonb(counts)))
    return counts

def settle_pets(doc,run,body,eggs):
    """Apply the pet eggs of a finished run to the account document.

    The server owns the collection: the eggs hatch into pets, the pet a
    character carries along grows more intimate and the whole map is
    written back to `pets.v1`.  The client's copy is a mirror.
    """
    pets=pets_mod.read_pets(doc.get('pets.v1'))
    now_ms=int(time.time()*1000)
    granted=pets_mod.grant_eggs(pets,RULES,eggs,now_ms)
    pet=character_pet(doc,run.get('character_id') if run else None)
    if pet:
        pets_mod.grow_intimacy(pets,pet,body.get('secs') or 0)
    doc=dict(doc)
    if pets or 'pets.v1' in doc:
        doc['pets.v1']=pets_mod.write_pets(pets)
    return doc,granted

def run_eggs_for(run,body,pets,players=1,secret=''):
    """The eggs a run awards, with the account's own pets excluded.

    The client rolls the egg once per kill with the difficulty factor
    over the party scale, so the server does exactly the same here: the
    client never rolls an egg itself while the server owns the drops.

    The roll is derived from the run id and the account's own salt, so
    the same run always gives the same answer and the settlement can be
    replayed, but a client cannot pick its lucky runs.
    """
    owned=set(pets)
    scale=pets_mod.party_scale(players)
    return pets_mod.run_eggs(RULES,run['stage'],body.get('kills') or {},owned,
                              run['request'] or {},scale,seed=run['id'],secret=secret)

def validate_projection(old_doc,new_doc,story_items=(),drop=None,wipe=False,kills=None):
    """Check a client's save against the server's own state.

    Returns the pet collection the server accepts and whether the
    server had to correct the client's document.  The correction travels
    back with the reply, because the client applies the pet bonuses from
    its own copy: a save that is merely accepted would leave a forged
    pet in play.
    """
    old=json.loads(old_doc.get('account.v1','{}'));new=json.loads(new_doc.get('account.v1','{}'))
    if drop is None:drop=[]
    if not isinstance(drop,list) or len(drop)>100 or any(not isinstance(uid,str) or len(uid)>80 for uid in drop):raise Reject('bad')
    if type(wipe) is not bool:raise Reject('bad')
    old_chars={c['id']:c for c in json.loads(old_doc.get('characters.v1','[]'))}
    char_list=json.loads(new_doc.get('characters.v1','[]'))
    chars={c['id']:c for c in char_list}
    deleted=set(old_chars)-set(chars)
    if wipe:
        if chars or new.get('inventory') or new.get('cards') or pets_mod.read_pets(new_doc.get('pets.v1')):raise Reject('authority',403)
        old={}
    # The pets belong to the server.  A client may propose one thing
    # only: a legal evolution, which the server checks against its own
    # intimacy and its own kill counters.  The intimacy and the accessory
    # stay the server's, so neither can be forged with a doctored save.
    # A proposal that is not allowed is ignored rather than refused: the
    # client applies the pet bonuses from its own copy, so a refused save
    # would leave the forgery in play.  The corrected collection goes
    # back with the reply instead.
    old_pets=pets_mod.read_pets(old_doc.get('pets.v1'))
    new_pets=pets_mod.read_pets(new_doc.get('pets.v1'))
    accepted_pets=pets_mod.merge_pets(RULES,old_pets,new_pets,kills,wipe,
                                      now_ms=int(time.time()*1000))
    for field,default in [('kafra',0),('materials',{}),('jewels',{}),('dust',0),('unlocks',[])]:
        if old.get(field,default)!=new.get(field,default):raise Reject('authority',403)
    before={x['uid']:x for x in old.get('inventory',[])}
    after={x['uid']:x for x in new.get('inventory',[])}
    removed=set(before)-set(after)
    if len(after)!=len(new.get('inventory',[])):raise Reject('authority',403)
    for uid in removed:
        if uid not in drop and before[uid].get('owner') not in deleted:raise Reject('authority',403)
        if any(uid in c.get('equipped',{}).values() for c in chars.values()):raise Reject('authority',403)
    existing=set(old_chars)
    story_grants={item['uid']:item for item in story_items}
    for uid,item in after.items():
        if uid in before:
            for field in ('itemId','quality','affixes','ilvl','tier','refine','owner'):
                if item.get(field)!=before[uid].get(field):raise Reject('authority',403)
        else:
            if uid in story_grants:
                if item!=story_grants[uid]:raise Reject('authority',403)
                continue
            definition=RULES['items'].get(str(item.get('itemId')),{})
            owner=item.get('owner')
            # The shipped character creator may supply a starter without an owner field.
            candidates=[c for cid,c in chars.items() if cid not in existing and (not definition.get('jobs') or c['job'] in definition['jobs'])]
            if not definition.get('starter') or not candidates or owner is not None and not any(c['id']==owner for c in candidates):raise Reject('authority',403)
            if item.get('quality',0)!=0 or item.get('affixes',[]):raise Reject('authority',403)
    def total_cards(account):
        counts={}
        for key,count in account.get('cards',{}).items():
            if type(count) is not int or count<0:raise Reject('authority',403)
            counts[str(key)]=count
        for item in account.get('inventory',[]):
            for card in item.get('cards',[]):
                if card:counts[str(card)]=counts.get(str(card),0)+1
        return {k:v for k,v in counts.items() if v}
    # Character deletion destroys its bound starter gear; explicit discards
    # return socketed cards through the original K5/Ku builder.
    retained=old|{'inventory':[item for item in old.get('inventory',[]) if item['uid'] not in removed or item.get('owner') not in deleted or item['uid'] in drop]}
    if total_cards(retained)!=total_cards(new):raise Reject('authority',403)
    # The server's own pet collection replaces the client's copy, so the
    # client cannot forge an intimacy or an accessory.  The key itself is
    # the client's business: the client keeps it after a run and drops it
    # on a wipe, so the server only rewrites the collection when the two
    # really differ.
    corrected=False
    if wipe:
        # A wipe clears the whole account, pets included.
        if 'pets.v1' in new_doc:
            new_doc.pop('pets.v1')
            corrected=True
    else:
        server_pets=pets_mod.write_pets(accepted_pets)
        client_pets=pets_mod.read_pets(new_doc.get('pets.v1'))
        if client_pets!=accepted_pets or new_doc.get('pets.v1') is None and accepted_pets:
            new_doc['pets.v1']=server_pets
            corrected=True
    # A character may only carry a pet the account actually owns.  The
    # field is dropped rather than the save refused, for the same reason
    # the collection is ignored instead of refused: the client applies
    # the pet bonuses from its own copy, so a refused save would leave
    # the forgery in play.
    pet_removed=False
    for character in char_list:
        pet=character.get('pet')
        if pet is not None and pet not in accepted_pets:
            character.pop('pet',None)
            pet_removed=True
    if pet_removed:
        # Only the characters that actually carried a forged pet are
        # rewritten: the rest of the document is the client's own bytes,
        # and the client compares them to decide whether it has to save
        # again.
        new_doc['characters.v1']=json.dumps(char_list,separators=(',',':'),ensure_ascii=False)
        corrected=True
    return accepted_pets,corrected

def authenticate(con,token):
    digest=hashlib.sha256(token.encode()).hexdigest()
    row=con.execute('SELECT a.* FROM localro.accounts a JOIN localro.sessions s ON s.account=a.id WHERE s.token=%s AND s.expires>now() FOR UPDATE OF a',(digest,)).fetchone()
    if not row: raise Reject('session',401)
    return upgrade_projection(con,upgrade_second_jobs(con,row))

def upgrade_projection(con,a):
    version='projection-normalize-1'
    if not json.loads(a['doc'].get('characters.v1','[]')):return a
    if con.execute('SELECT 1 FROM localro.services WHERE account=%s AND key=%s',(a['id'],version)).fetchone():return a
    result=native(a['doc'],{'op':'projectionNormalize'})
    if type(result.get('projectionVersion')) is not int or result['projectionVersion']!=1:raise Reject('nativeVersion',503)
    if result['doc']!=a['doc']:
        con.execute('INSERT INTO localro.migrations(account,version,before_doc) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING',(a['id'],version,Jsonb(a['doc'])))
        a=con.execute('UPDATE localro.accounts SET doc=%s,rev=rev+1 WHERE id=%s RETURNING *',(Jsonb(result['doc']),a['id'])).fetchone()
    con.execute('INSERT INTO localro.services VALUES(%s,%s,%s)',(a['id'],version,Jsonb({'version':1})))
    return a

def upgrade_second_jobs(con,a):
    chars=json.loads(a['doc'].get('characters.v1','[]'))
    if not any(c.get('promotion') and c.get('jobLevel',0)>=50 for c in chars):return a
    result=native(a['doc'],{'op':'secondJobsMigrate'})
    if not result['changed']:return a
    con.execute('INSERT INTO localro.migrations(account,version,before_doc) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING',(a['id'],LOCAL_VERSION,Jsonb(a['doc'])))
    return con.execute('UPDATE localro.accounts SET doc=%s,rev=rev+1 WHERE id=%s RETURNING *',(Jsonb(result['doc']),a['id'])).fetchone()

def story_offer(con,account,run,legacy=False):
    key='story-offer:'+run['id']
    row=con.execute('SELECT value FROM localro.services WHERE account=%s AND key=%s',(account['id'],key)).fetchone()
    if row:return row['value']
    value=native(account['doc'],{'op':'storyOffers','stage':run['stage'],'char':run['character_id'],'skip':run['request'].get('skip') is True})
    if type(value.get('version')) is not int or value['version']!=1:raise Reject('nativeVersion',503)
    if legacy:value=value|{'legacy':True}
    claimed=con.execute('SELECT 1 FROM localro.services WHERE account=%s AND key=%s',
                        (account['id'],'story-claimed:'+run['character_id']+':'+run['stage'])).fetchone()
    if claimed:value=value|{'offers':[]}
    con.execute('INSERT INTO localro.services VALUES(%s,%s,%s)',(account['id'],key,Jsonb(value)))
    return value

def run_seed(account,run):
    """The seed of a run, kept by the server.

    Every roll of the settlement is a pure function of the seed, the
    monster and the index of the drop, so the same run always settles
    the same way.  The seed is derived from the run id and the account's
    own salt, so a client cannot work out which runs are lucky and pick
    them: it would need the salt, which never leaves the server.

    The seed is deliberately *not* handed to the client.  The official
    client switches to its own seeded drop protocol as soon as the run
    reply carries both a cap and a seed, and that protocol reports the
    drops in the indexed shape (`dropsIdx`), which is a different
    message from the count shape (`dropsBy`) the server speaks.  A
    client on the seeded protocol would send a settlement the server
    refuses, and the player would lose the loot of the run.
    """
    raw='%s|%s|%s'%(run['id'],account_secret(account),run['stage'])
    return int.from_bytes(hashlib.sha256(raw.encode()).digest()[:4],'big')|1

def run_reply(con,account,run):
    result={'run':run['id'],'cap':run_cap(run['stage'],run['request']),'inc':0}
    if RULES['stages'][run['stage']].get('story'):
        offered=story_offer(con,account,run)
        result|={'storyOffersVersion':offered['version'],'storyOffers':offered['offers']}
    return result

def group_run(con,aid,key):
    """The run record behind a group loot request."""
    r=con.execute('SELECT * FROM localro.runs WHERE account=%s AND key=%s FOR UPDATE',(aid,key)).fetchone()
    if not r:raise Reject('run',403)
    gk=r['request'].get('party')
    if not isinstance(gk,str) or not gk:raise Reject('group',403)
    return r,gk

def group_store(con,session):
    """Write the settlement down, so a restart can pick it up.

    The settlement used to live only in the memory of the web process.
    A restart in the middle of a party run threw the shared drop pool
    away, and the four players were left on a settlement that could
    never finish: the client waits for a `result` that the server no
    longer knows how to produce, so the game screen hangs on
    "Repartiendo el botín".

    The client polls the view every three seconds, so the state is only
    written when it actually changed: a poll that finds the same
    settlement must not touch the database.
    """
    state=session.to_state()
    if getattr(session,'_stored',None)==state:return False
    con.execute('''INSERT INTO localro.group_sessions(gk,state,settling) VALUES(%s,%s,%s)
                   ON CONFLICT(gk) DO UPDATE SET state=EXCLUDED.state,settling=EXCLUDED.settling,updated=now()''',
                (session.gk,Jsonb(state),not session.complete()))
    session._stored=state
    return True

def group_restore(con,gk):
    """The settlement of a trip, from memory or from the database."""
    session=coops.group(gk)
    if session is not None:return session
    row=con.execute('SELECT state FROM localro.group_sessions WHERE gk=%s',(gk,)).fetchone()
    if not row:return None
    try:
        session=coop_mod.GroupLoot.from_state(row['state'])
    except Exception:
        return None
    coops.restore(gk,session)
    return session

def group_receipt(session,granted):
    """The record of what a member was granted from a settlement."""
    return {'stage':session.stage or '','granted':granted}

def grant_group_share(con,session,aid,pending=False):
    """Grant a member its share of the shared pool.

    The write is idempotent: the grant is written to `group_grants`
    with the receipt, so a repeated claim answers with the same loot
    instead of granting it twice.  `pending` marks a grant that the
    member never came back for: the loot is in its account, and the
    client is told about it the next time it saves.
    """
    account=con.execute('SELECT * FROM localro.accounts WHERE id=%s',(aid,)).fetchone()
    if account is None:return None
    awarded=session.award(aid)
    # The pet eggs are not gear: they are granted into the account's pet
    # collection, not into its inventory.
    eggs=[drop['ref'] for drop in awarded if drop.get('kind')=='egg']
    gear=[drop for drop in awarded if drop.get('kind')!='egg']
    # A member that won nothing still gets a successful, empty grant: the
    # client renders "you got nothing this time" and must not see an error.
    result=native(account['doc'],{'op':'groupClaim','drops':gear,'jewels':session.jewels(aid)})
    # The eggs are part of the same write as the gear, so the account's
    # revision moves exactly once.
    doc=merged_doc(account['doc'],result['doc'])
    if eggs:
        # The eggs hatch into the account's pet collection, and the pet
        # the member carried along grows more intimate with the run.
        report=session.report(aid) or {}
        doc,granted=settle_pets(doc,{'character_id':report.get('character_id')},
                                {'secs':report.get('secs') or 0},eggs)
        result['granted']['eggs']=granted
    write_account(con,aid,account['doc'],doc)
    session.claimed.add(aid)
    receipt=group_receipt(session,result['granted'])
    session.grants[aid]=receipt
    con.execute('''INSERT INTO localro.group_grants(gk,account,receipt,pending,served) VALUES(%s,%s,%s,%s,0)
                   ON CONFLICT(gk,account) DO UPDATE SET receipt=EXCLUDED.receipt,pending=EXCLUDED.pending''',
                (session.gk,aid,Jsonb(receipt),pending))
    return result['granted']

def pending_group_loot(con,aid):
    """The loot of the settlements this member never came back for.

    The client shows it as "this run could not be paid out at the end,
    it is in your account now", so the member sees what it got even
    though the settlement happened while it was away.
    """
    rows=con.execute('''SELECT receipt FROM localro.group_grants
                        WHERE account=%s AND pending AND served=0
                        ORDER BY created''',(aid,)).fetchall()
    if not rows:return []
    out=[]
    for row in rows:
        receipt=row['receipt'] if isinstance(row['receipt'],dict) else {}
        granted=receipt.get('granted') or {}
        if not granted.get('gear') and not granted.get('cards') and not granted.get('eggs') and not granted.get('balls') and not granted.get('jewels'):
            continue
        out.append({'stage':receipt.get('stage') or '','granted':granted})
    con.execute('UPDATE localro.group_grants SET served=1,served_at=now() WHERE account=%s AND pending AND served=0',(aid,))
    return out

def group_loot(con,account,op,body,aid):
    """The cooperative loot settlement (gloot / gview / gpick / gclaim).

    gloot contributes this member's share of the drop pool and returns the
    shared view.  gview reads the view, gpick records the Need/Greed/Pass
    choices and gclaim grants the member the items they won.

    The authoritative items are only written to the account by gclaim, so
    the group session never touches a save on its own.  Every step is
    written to the database, so a restart of the web process does not
    throw the settlement away.
    """
    gk=body.get('gk')
    if op=='gloot':
        r,gk=group_run(con,aid,body.get('key'))
        session=group_restore(con,gk)
        if session is None:raise Reject('group',403)
        validate_run(r,body)
        result=native(account['doc'],dict(body,op='groupLoot'),
                      r|{'cap':run_cap(r['stage'],r['request']),
                         'seed':run_seed(account,r),
                         'elapsed':max(0,time.time()-r['started'].timestamp())})
        drops=result.get('drops') or []
        # The pet eggs are decided by the server and enter the shared
        # pool like any other drop, so the members arbitrate them with
        # the Need/Greed buttons.  A pet the account already owns never
        # drops, so only the owner's own eggs are offered.
        pets=pets_mod.read_pets(account['doc'].get('pets.v1'))
        eggs=run_eggs_for(r,body,pets,players=session.party_size(),secret=account_secret(account))
        for egg in eggs:drops.append({'kind':'egg','ref':egg,'quality':0})
        session.contribute(aid,account['name'],drops,
                           report={'character_id':r['character_id'],'secs':body.get('secs') or 0},
                           jewels=result.get('jewels') or {})
        session.stage=r['stage']
        group_store(con,session)
        return {'view':session.view(aid)}
    if not isinstance(gk,str) or not gk:raise Reject('group',403)
    session=group_restore(con,gk)
    if session is None:raise Reject('group',403)
    if op=='gview':
        view=session.view(aid)
        group_store(con,session)
        return {'view':view}
    if op=='gpick':
        picks=body.get('picks')
        if not isinstance(picks,dict):raise Reject('bad')
        if session.pick(aid,picks) is None:raise Reject('group',403)
        group_store(con,session)
        return {'view':session.view(aid)}
    # gclaim
    if aid in session.claimed:
        # The claim is idempotent: the reply of the first claim may
        # have been lost (the web process restarted, the connection
        # broke), and the member must see its loot either way.  The
        # stored receipt answers with the same loot, and nothing is
        # granted a second time.
        receipt=session.grants.get(aid) or con.execute(
            'SELECT receipt FROM localro.group_grants WHERE gk=%s AND account=%s',(gk,aid)).fetchone()
        granted=(receipt.get('granted') if isinstance(receipt,dict) else None) or {'gear':[],'cards':[],'eggs':[],'balls':[]}
        account=con.execute('SELECT * FROM localro.accounts WHERE id=%s',(aid,)).fetchone()
        return save_reply(con,account)|{'granted':granted,'view':session.view(aid),'again':True}
    granted=grant_group_share(con,session,aid)
    if granted is None:raise Reject('group',403)
    account=con.execute('SELECT * FROM localro.accounts WHERE id=%s',(aid,)).fetchone()
    group_store(con,session)
    return save_reply(con,account)|{'granted':granted,'view':session.view(aid)}

def dispatch(method,action,b,token):
    with connect() as con:
        if action=='health': return {'ok':True,'build':BUILD,'localVersion':LOCAL_VERSION,'database':'PostgreSQL','version':con.execute('SHOW server_version').fetchone()['server_version']}
        if action in ('register','login'):
            name=b.get('name','');password=b.get('password','')
            if not isinstance(name,str) or not re.fullmatch(r'\w{3,16}',name) or not isinstance(password,str) or not 8<=len(password)<=128: raise Reject('bad')
            if action=='register':
                doc=valid_doc(b.get('doc',{}))
                try: a=con.execute('INSERT INTO localro.accounts(name,password_hash,doc) VALUES(%s,%s,%s) RETURNING *',(name,password_hash(password),Jsonb(doc))).fetchone()
                except psycopg.errors.UniqueViolation: raise Reject('nameTaken',409)
            else:
                a=con.execute('SELECT * FROM localro.accounts WHERE lower(name)=lower(%s) FOR UPDATE',(name,)).fetchone()
                saved=a['password_hash'] if a else '0'*32+':'+'0'*128
                if not hmac.compare_digest(saved,password_hash(password,saved.split(':')[0])) or not a: raise Reject('credentials',401)
            if action=='register':native({}, {'op':'secondJobsValidate','next':doc})
            a=upgrade_projection(con,upgrade_second_jobs(con,a))
            raw=secrets.token_urlsafe(32)
            con.execute('INSERT INTO localro.sessions(token,account) VALUES(%s,%s)',(hashlib.sha256(raw.encode()).hexdigest(),a['id']))
            return save_reply(con,a)|{'token':raw}
        if action in ('visit','crash'): return {'ok':True}
        if action=='lobbies':return {'lobbies':lobbies.stats()}
        a=authenticate(con,token); aid=a['id']
        if action=='logout':
            con.execute('DELETE FROM localro.sessions WHERE token=%s',(hashlib.sha256(token.encode()).hexdigest(),));return {'ok':True}
        if action=='save' and method=='GET': return save_reply(con,a,pending_group_loot(con,aid))
        if action=='save' and method=='PUT':
            wid=b.get('wid');digest=hashlib.sha256(json.dumps(b,sort_keys=True,separators=(',',':')).encode()).hexdigest()
            if not isinstance(wid,str) or not re.fullmatch('[a-zA-Z0-9_-]{8,80}',wid): raise Reject('bad')
            old=con.execute('SELECT digest,reply FROM localro.writes WHERE account=%s AND wid=%s',(aid,wid)).fetchone()
            if old:
                if old['digest']!=digest: raise Reject('intent',409)
                # The replay hands back the stored reply, but the trade
                # projection is recomputed: the client keeps its tradable
                # list from every reply, so a stored projection that is
                # stale would wipe the list the client already has.
                return with_trade(con,aid,client_reply(old['reply']))
            if b.get('rev')!=a['rev']:
                base=b.get('rev')
                print(f'save_conflict code=revision wid={wid} base={base if type(base) is int else "invalid"} current={a["rev"]}',flush=True)
                raise Reject('conflict',409,rev=a['rev'],doc=a['doc'])
            if 'doc' in b: doc=valid_doc(b['doc'])
            else:
                patch=b.get('patch')
                if not isinstance(patch,dict): raise Reject('bad')
                doc=dict(a['doc'])
                for k,v in patch.items():
                    if v is None: doc.pop(k,None)
                    else: doc[k]=v
                valid_doc(doc)
            proof=None
            if b.get('run'):
                if not isinstance(b['run'],str) or not 1<=len(b['run'])<=80:raise Reject('bad')
                proof=con.execute('SELECT * FROM localro.runs WHERE id=%s AND account=%s',(b['run'],aid)).fetchone()
            elif isinstance(b.get('rk'),dict):
                if not isinstance(b['rk'].get('key'),str) or not 1<=len(b['rk']['key'])<=80:raise Reject('bad')
                proof=con.execute('SELECT * FROM localro.runs WHERE key=%s AND account=%s',(b['rk'].get('key'),aid)).fetchone()
            if b.get('run') and not proof:raise Reject('run',403)
            story_items=[]
            if b.get('run') and proof and RULES['stages'][proof['stage']].get('story'):
                offered=story_offer(con,a,proof,legacy=True)
                claim_key='story-claimed:'+proof['character_id']+':'+proof['stage']
                claimed=con.execute('SELECT 1 FROM localro.services WHERE account=%s AND key=%s',(aid,claim_key)).fetchone()
                validation=native(a['doc'],{'op':'storyValidate','next':doc,'char':proof['character_id'],'stage':proof['stage'],
                    'offer':offered,'consumed':bool(proof['result'] or claimed),'skip':proof['request'].get('skip') is True,'elapsed':max(0,time.time()-proof['started'].timestamp())})
                if offered.get('legacy') and validation['doc']!=doc:
                    con.execute('INSERT INTO localro.migrations(account,version,before_doc) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING',
                                (aid,'story-claim:'+proof['id'],Jsonb(doc)))
                doc=validation['doc'];story_items=validation['items']
                if story_items:con.execute('INSERT INTO localro.services VALUES(%s,%s,%s)',(aid,claim_key,Jsonb({'run':proof['id'],'uids':[item['uid'] for item in story_items]})))
            accepted_pets,corrected=validate_projection(a['doc'],doc,story_items,drop=b.get('drop',[]),wipe=b.get('wipe',False),kills=account_kills(con,aid))
            if b.get('wipe'):
                con.execute('INSERT INTO localro.migrations(account,version,before_doc) VALUES(%s,%s,%s)',(aid,'wipe:'+wid,Jsonb(a['doc'])))
            # A run proves that the character grew, but the Ms008 challenge
            # is not one of those runs: the client says out loud that the
            # arena gives no character EXP ("Sin botín ni EXP de
            # personaje"), so an arena run is a valid proof that a run
            # happened and nothing more.  Without this the arena would be
            # a free way to level a character and to promote a second
            # job, which is exactly what the challenge forbids.
            arena_run=bool(proof and RULES['stages'][proof['stage']].get('arena'))
            native(a['doc'],{'op':'secondJobsValidate','next':doc,'castle':bool(proof and proof['stage']=='prt_castle'),'growth':bool(proof) and not arena_run,'storyItems':story_items})
            before_chars={c['id']:c for c in json.loads(a['doc'].get('characters.v1','[]'))}
            for character in json.loads(doc.get('characters.v1','[]')):
                before=before_chars.get(character['id'])
                if before and before['job']!=character['job']:
                    con.execute('INSERT INTO localro.migrations(account,version,before_doc) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING',(aid,LOCAL_VERSION+':'+character['id'],Jsonb(a['doc'])))
            if b.get('run'):
                run=con.execute('SELECT * FROM localro.runs WHERE id=%s AND account=%s FOR UPDATE',(b['run'],aid)).fetchone()
                if not run: raise Reject('run',403)
                con.execute('UPDATE localro.runs SET result=coalesce(result,%s) WHERE id=%s',(Jsonb({'settled':True}),run['id']))
            row=con.execute('UPDATE localro.accounts SET doc=%s,rev=rev+1 WHERE id=%s RETURNING *',(Jsonb(doc),aid)).fetchone()
            reply=with_trade(con,aid,client_reply({'rev':row['rev']}))
            # The client keeps its own copy of the pet collection and
            # applies the pet bonuses from it, so a forged pet survives
            # a save that is merely accepted.  The authoritative
            # document goes back with the reply: the client replaces
            # its copy with it, and the forgery is off the screen.
            if corrected:
                reply['doc']=row['doc']
            if proof and RULES['stages'][proof['stage']].get('story'):reply['storyItems']=story_items
            con.execute('INSERT INTO localro.writes VALUES(%s,%s,%s,%s)',(aid,wid,digest,Jsonb(reply)))
            return reply
        if action in ('enter','env','questions/decline'):return {'ok':True}
        if action=='name':
            name=b.get('name');cid=b.get('char')
            if not isinstance(name,str) or not 1<=len(name)<=24 or not isinstance(cid,str):raise Reject('bad')
            try:
                con.execute('DELETE FROM localro.names WHERE account=%s AND character_id=%s',(aid,cid))
                con.execute('INSERT INTO localro.names VALUES(%s,%s,%s)',(name.casefold(),aid,cid))
            except psycopg.errors.UniqueViolation:raise Reject('nameTaken',409)
            return {'ok':True}
        if action=='run':
            stage=b.get('stage');cid=b.get('char');key=b.get('key') or secrets.token_hex(10)
            chars=json.loads(a['doc'].get('characters.v1','[]'))
            if not isinstance(stage,str) or not any(c['id']==cid for c in chars):raise Reject('bad')
            if RULES['stages'].get(stage,{}).get('story') and (type(b.get('storyProtocol')) is not int or b['storyProtocol']!=1):raise Reject('storyVersion',426)
            # The tier-3 conditions of the run travel as a bitmask of the
            # four tier-3 difficulties (boss up, revenge, totem, caster).
            # The mask decides the weight of the relic odds, so a client
            # that could send anything could ask for the best odds in the
            # game: only a whole number inside the mask is accepted, and
            # the bit that is not there is not there.
            t3=b.get('t3')
            if t3 is not None and (type(t3) is not int or t3<0 or t3>15):raise Reject('bad')
            # The entry gate of the stage, enforced on the server.
            #
            # The client refuses to start a tier-3 run without the
            # Gearscore the stage asks for, and the requirement grows
            # with the number of tier-3 conditions the run asks for.
            # That check lives in the client, so a client that skipped
            # it could take a run of Relics out of a stage it had no
            # business entering.  The server asks the engine for the
            # same number the client shows and refuses the run when it
            # is short of it.
            #
            # Only a stage of tier 3 or more is gated here.  The lower
            # stages keep the gate the client has always had, and
            # locking them on the server would lock out the accounts
            # that are still earning their way up.
            gate=run_gate(a['doc'],cid,stage,t3 or 0,b.get('easy') is True)
            tier=stage_tier(stage)
            if gate is None:
                # The engine could not answer the question.  A tier-3
                # stage is the one stage where the answer decides
                # whether the run drops Relics at all, so a stage that
                # cannot be checked is not entered: the gate is closed
                # rather than opened on a number nobody verified.
                if tier>=3:
                    print(f'run_gate_unavailable aid={aid} stage={stage}',flush=True)
                    raise Reject('gateUnavailable',503,stage=stage)
            elif tier>=3 and gate['gs']<gate['need']:
                print(f'run_gate_refused aid={aid} stage={stage} gs={gate["gs"]:.1f} need={gate["need"]} conditions={gate["conditions"]}',flush=True)
                raise Reject('gsRequired',403,stage=stage,need=gate['need'],gs=math.floor(gate['gs']),conditions=gate['conditions'])
            old=con.execute('SELECT * FROM localro.runs WHERE account=%s AND key=%s',(aid,key)).fetchone()
            if old:
                if old['stage']!=stage or old['character_id']!=cid or old['request']!=b:raise Reject('intent',409)
                return run_reply(con,a,old)
            # A run that carries a group key is a party run, and the group
            # key has to be one the server minted for a roster this
            # account is on.  The client sends the key back, so without
            # this check a client could put a key it was never given
            # into its run and land in the shared pool of somebody else's
            # trip -- and settle for loot it never fought for.
            gk=b.get('party')
            if gk is not None:
                if not isinstance(gk,str) or not gk:raise Reject('party',403)
                session=group_restore(con,gk)
                if session is None or aid not in session.members:
                    print(f'run_party_refused aid={aid} gk={gk}',flush=True)
                    raise Reject('party',403)
            rid=secrets.token_urlsafe(24)
            con.execute('INSERT INTO localro.runs(id,account,key,character_id,stage,request) VALUES(%s,%s,%s,%s,%s,%s)',(rid,aid,key,cid,stage,Jsonb(b)))
            current=con.execute('SELECT * FROM localro.runs WHERE id=%s',(rid,)).fetchone()
            return run_reply(con,a,current)|{'inc':0}
        if action=='arena-prize':
            # The client asks for the prize of the Ms008 challenge when it
            # won the arena.  The server decides whether it was won: the
            # arena's own boss list, the kills the client reports and the
            # time the run really took.  The prize is one letter per
            # account, so a second win grants nothing.
            run=con.execute('SELECT * FROM localro.runs WHERE account=%s AND key=%s',(aid,b.get('key'))).fetchone()
            return arena_mod.award(con,a,run,b.get('kills'),RULES['stages'][arena_mod.STAGE],Reject)
        if action=='rare':return {'rare':False}
        if action=='op':
            op=b.get('op')
            if op in ('storyValidate','storyOffers','projectionNormalize'):raise Reject('unsupported',501)
            # The engine knows a few ops that the client must never reach
            # on its own: the ones that grant loot (`groupClaim`,
            # `groupLoot`) and the ones the server calls itself.  A
            # client that could call `groupClaim` could hand itself any
            # piece of gear it likes, so the ops the client is allowed to
            # send are named here.  Everything else is refused.
            if op not in CLIENT_OPS:raise Reject('unsupported',501)
            if op=='tick':return {'ok':True}
            if op=='gacha' and 'ball' not in b:
                # Reading the summon status is not a transaction. Viewing the
                # NPC must not advance the authoritative save revision.
                return {'gacha':native(a['doc'],b)['gacha']}
            if op in ('gloot','gview','gpick','gclaim'):
                return group_loot(con,a,op,b,aid)
            if op=='mail':
                # Collecting the prize of the letter carrier.  The card
                # goes into the album of the account, so this is a write
                # of the document: the claim of a letter that was already
                # collected grants nothing and writes nothing.
                doc,cards=arena_mod.claim(con,a,b,Reject)
                if doc!=a['doc']:
                    doc=write_account(con,aid,a['doc'],doc)
                    a=con.execute('SELECT * FROM localro.accounts WHERE id=%s',(aid,)).fetchone()
                return save_reply(con,a)|{'granted':{'gear':[],'cards':cards,'eggs':[]}}
            if op=='runstate':
                r=con.execute('SELECT result FROM localro.runs WHERE account=%s AND key=%s',(aid,b.get('key'))).fetchone()
                return {'s':'done' if r and r['result'] else 'open'}
            if op=='loot':
                r=con.execute('SELECT * FROM localro.runs WHERE account=%s AND key=%s FOR UPDATE',(aid,b.get('key'))).fetchone()
                if not r:raise Reject('run',403)
                intent=hashlib.sha256(json.dumps(b,sort_keys=True,separators=(',',':')).encode()).hexdigest()
                if r['result'] and 'granted' in r['result']:
                    if r['result'].get('intent')!=intent:raise Reject('intent',409)
                    return save_reply(con,a)|{'granted':r['result']['granted'],'again':True}
                validate_run(r,b)
                result=native(a['doc'],b,r|{'cap':run_cap(r['stage'],r['request']),
                                           'seed':run_seed(a,r),
                                           'elapsed':max(0,time.time()-r['started'].timestamp())})
                # The server owns the pet eggs: the client does not drop
                # them while the server owns the drops, so the server
                # decides them here and writes the pets into the account.
                # The eggs are part of the same write as the gear and the
                # cards, so the account's revision moves exactly once.
                doc=merged_doc(a['doc'],result['doc'])
                pets=pets_mod.read_pets(doc.get('pets.v1'))
                eggs=run_eggs_for(r,b,pets,secret=account_secret(a))
                doc,granted=settle_pets(doc,r,b,eggs)
                result['granted']['eggs']=granted
                doc=write_account(con,aid,a['doc'],doc)
                count_kills(con,aid,b.get('kills') or {})
                a=con.execute('SELECT * FROM localro.accounts WHERE id=%s',(aid,)).fetchone()
                receipt={'granted':result['granted'],'intent':intent}
                con.execute('UPDATE localro.runs SET result=%s WHERE id=%s',(Jsonb(receipt),r['id']))
                return save_reply(con,a)|{'granted':result['granted']}
            wid=b.get('wid')
            if wid is not None and (not isinstance(wid,str) or not re.fullmatch('[a-zA-Z0-9_-]{8,80}',wid)):raise Reject('bad')
            digest=None;old=None
            if wid:
                digest=hashlib.sha256(json.dumps(b,sort_keys=True,separators=(',',':')).encode()).hexdigest()
                old=con.execute('SELECT digest,reply FROM localro.writes WHERE account=%s AND wid=%s',(aid,wid)).fetchone()
                if old:
                    if old['digest']!=digest:raise Reject('intent',409)
                    # The replay hands back the stored reply, but the
                    # trade projection is recomputed: the client keeps its
                    # tradable list from every reply, so a stored
                    # projection that is stale would wipe the list the
                    # client already has.
                    return with_trade(con,aid,client_reply(old['reply']))
            result=native(a['doc'],b)
            doc=write_account(con,aid,a['doc'],result.pop('doc'))
            a=con.execute('SELECT * FROM localro.accounts WHERE id=%s',(aid,)).fetchone()
            reply=save_reply(con,a)|result
            if wid:
                con.execute('INSERT INTO localro.writes VALUES(%s,%s,%s,%s)',(aid,wid,digest,Jsonb(reply)))
            return reply
        if action=='mail':return arena_mod.view(con,a)
        if action=='mail/read':return arena_mod.read(con,a,b,Reject)
        if action=='mail/delete':return arena_mod.delete(con,a,b,Reject)
        if action=='presets' or action.startswith('presets/'):
            cid=b.get('char');chars=json.loads(a['doc'].get('characters.v1','[]'))
            if not any(c['id']==cid for c in chars):raise Reject('missing',404)
            key='presets:'+cid
            row=con.execute('SELECT value FROM localro.services WHERE account=%s AND key=%s',(aid,key)).fetchone()
            slots=row['value'] if row else [None]*10
            if action=='presets':return {'presets':slots}
            if action=='presets/forget':slots=[None]*10
            else:
                slot=b.get('slot')
                if type(slot) is not int or not 0<=slot<10:raise Reject('bad')
                if action=='presets/save':
                    value=b.get('data')
                    if value is not None and (not isinstance(value,dict) or len(json.dumps(value))>4096):raise Reject('tooBig')
                    slots[slot]={'data':value,'name':slots[slot].get('name') if slots[slot] else None,'at':int(time.time()*1000)} if value is not None else None
                elif action=='presets/rename':
                    value=b.get('name')
                    if not slots[slot] or value is not None and (not isinstance(value,str) or len(value)>40):raise Reject('bad')
                    slots[slot]['name']=value
                else:raise Reject('bad')
            con.execute('INSERT INTO localro.services VALUES(%s,%s,%s) ON CONFLICT(account,key) DO UPDATE SET value=EXCLUDED.value',(aid,key,Jsonb(slots)))
            return {'ok':True,'name':b.get('name')}
        if action=='endless':return {k:v for k,v in native(a['doc'],{'op':'towerInfo','char':b.get('char')}).items() if k!='doc'}
        if action.startswith('endless/'):
            operation={'endless/upgrade':'towerUpgrade','endless/skills':'towerSkills','endless/floors/reset':'towerReset'}.get(action)
            if not operation:raise Reject('bad')
            wid=b.get('wid')
            if wid is not None and (not isinstance(wid,str) or not re.fullmatch('[a-zA-Z0-9_-]{8,80}',wid)):raise Reject('bad')
            digest=None;old=None
            if wid:
                digest=hashlib.sha256(json.dumps({'action':action,**b},sort_keys=True,separators=(',',':')).encode()).hexdigest()
                old=con.execute('SELECT digest,reply FROM localro.writes WHERE account=%s AND wid=%s',(aid,wid)).fetchone()
                if old:
                    if old['digest']!=digest:raise Reject('intent',409)
                    return old['reply']
            result=native(a['doc'],b|{'op':operation})
            doc=write_account(con,aid,a['doc'],result.pop('doc'))
            row=con.execute('SELECT * FROM localro.accounts WHERE id=%s',(aid,)).fetchone()
            reply=save_reply(con,row)|result
            if wid:
                con.execute('INSERT INTO localro.writes VALUES(%s,%s,%s,%s)',(aid,wid,digest,Jsonb(reply)))
            return reply
        if action=='ladder':return {'rows':[],'me':[],'season':'local'}
        raise Reject('unsupported',501)

def normalise_mult(request):
    """The difficulty multiplier of a run, as the server understands it.

    The client sends the sum of the five difficulty sliders.  That sum is
    not exact in binary floating point, so the hardest difficulty arrives
    as 2.5000000000000004 instead of 2.5.  A comparison without room
    for that error reads the value as out of range and quietly downgrades
    the run to the easiest difficulty, so the player loses the egg
    chance of the difficulty they chose.  The client now rounds the sum
    before it sends it, but an older client still does not, so a value
    that sits a hair above the limit is accepted as the limit it means.

    The value that comes back is the one the rules are applied to, so
    every rule reads the same difficulty.
    """
    mult = request.get('mult', 1)
    if type(mult) not in (int, float) or not math.isfinite(mult):
        raise Reject('bad')
    mult = pets_mod.round_mult(mult)
    if not 1 <= mult <= 20:
        raise Reject('bad')
    return mult


def run_cap(stage,request):
    if stage not in RULES['stages']:raise Reject('stage')
    definition=RULES['stages'][stage]
    mult=normalise_mult(request)
    if definition.get('arena'):
        # The Ms008 challenge gives no loot and no character EXP: the
        # client says so in its own dialog ("Sin botín ni EXP de
        # personaje").  The cap is what the client uses to decide how
        # many drops a monster may give, so an empty cap is how the
        # server says the same thing.  Without it the arena would hand
        # out the loot of a regular stage, which the client never
        # asked for and never shows.
        #
        # The arena is played at the normal speed, without a difficulty
        # and without a party slate of its own, so a request that asks
        # for any of those is refused instead of being quietly
        # normalized: a client that can change the rules of the
        # challenge can also change what it is worth.
        #
        # The difficulty of the challenge is its own ceiling of one: the
        # client plays the arena at the plain difficulty and shows it
        # that way ("Sin límite de tiempo, sin dificultad y a velocidad
        # normal"), so a request that asks for more is refused with the
        # difficulty limit rather than as a malformed request.
        #
        # The comparison is made on the value the client sent, not on the
        # rounded one: the arena is the one place where the exact
        # difficulty matters, and a request that asks for anything above
        # the plain one is refused however small the difference is.
        if request.get('mult',1)!=1:raise Reject('difficultyLimit',409,limit=1)
        if request.get('speed',1)!=1 or request.get('easy') or request.get('t3') or request.get('sl'):
            raise Reject('bad')
        return {'mob':0,'card':0,'boss':{}}
    bosses=list(definition.get('bosses',[]))
    # The rare boss of a stage is in neither the waves nor the boss list:
    # the client adds it to the script of the run when the incense makes it
    # appear, so it is fought and its kill is reported like any other boss.
    # The cap is what the client uses to decide how many drops a boss may
    # give, so the server has to know the boss too: without it the client
    # never drops from it and the server has no limit for it either.
    rare=definition.get('rare')
    if isinstance(rare,dict) and rare.get('id'):bosses.append({'id':rare['id']})
    return {'mob':max(4,math.ceil(4*mult)),'card':4,'boss':{RULES['monsters'][b['id']].get('group',b['id']):max(1,RULES['monsters'][b['id']].get('lootRolls',1)) for b in bosses}}

def validate_run(run,body):
    stage=RULES['stages'].get(run['stage'])
    if not stage:raise Reject('stage')
    seconds=body.get('secs');kills=body.get('kills')
    # The stage timer (`runLength`) is when the meteor rain starts, not
    # when the run has to end: a player who survives the rain keeps
    # playing and settles the stage later.  The old bound refused such a
    # settlement with `bad`, so the client showed "戰利品結算未完成
    # （bad）" and the player lost the loot of the run they earned.
    # What still stands is the wall clock below: a run cannot claim more
    # seconds than really elapsed.
    if type(seconds) not in (int,float) or not math.isfinite(seconds) or seconds<0 or not isinstance(kills,dict):raise Reject('bad')
    elapsed=time.time()-run['started'].timestamp()
    speed=run['request'].get('speed',1)
    if type(speed) is not int or speed not in (1,2,3) or seconds>elapsed*speed+10:raise Reject('clock')
    # Membership (including skill summons) is checked by the original rule
    # registry in nativeTransaction before any loot or account write commits.
    if any(type(n) is not int or n<0 for n in kills.values()):raise Reject('kills')
    if sum(kills.values())>max(100,seconds*100):raise Reject('kills')

async def api(request):
    try:
        origin=request.headers.get('Origin')
        if origin and origin!=f'{request.scheme}://{request.host}':raise Reject('origin',403)
        action=request.match_info['action']
        if request.method not in ('GET','POST','PUT'):raise Reject('method',405)
        if action in ('register','login'):
            q=limits[request.remote];now=time.monotonic()
            while q and q[0]<now-60:q.popleft()
            if len(q)>=24:raise Reject('rate',429)
            q.append(now)
        # A POST that carries no body is a request with no fields, not a
        # malformed one: the client sends the logout that way.  Reading
        # the body as JSON made the server answer 400 and leave the
        # session alive, so logging out looked like it worked and the
        # token kept working.
        if request.method=='GET': b=dict(request.query)
        else:
            raw=await request.text()
            b=json.loads(raw) if raw.strip() else {}
        if not isinstance(b,dict):raise Reject('bad')
        bounded(b)
        value=await asyncio.to_thread(dispatch,request.method,action,b,request.headers.get('x-session',''))
        return web.json_response(value,headers={'Cache-Control':'no-store'})
    except Reject as e:return web.json_response(e.body,status=e.status)
    except (ValueError,TypeError,KeyError,OverflowError) as e:
        # A malformed request and a bug in the server look the same from
        # the outside, so the kind of failure is written down: without it
        # a server-side mistake is indistinguishable from a bad request.
        print(f'api_rejected code=bad action={request.match_info.get("action")} type={type(e).__name__} detail={e!r}',flush=True)
        return web.json_response({'error':'bad'},status=400)
    except Exception as e:
        print(f'api_error stage={request.match_info.get("action")} type={type(e).__name__}',flush=True)
        return web.json_response({'error':'server'},status=500)

async def socket(request):
    if request.query.get('endless')=='1':return await tower.websocket(request,connect,authenticate,Reject)
    ws=web.WebSocketResponse(max_msg_size=32768,heartbeat=30)
    await ws.prepare(request)
    lobby_id=int(request.query.get('l') or 1)
    uid=None
    player=None
    lobby=lobbies.lobby(lobby_id)
    try:
        async for msg in ws:
            if msg.type!=WSMsgType.TEXT:continue
            try:
                data=json.loads(msg.data);bounded(data)
                if uid is None:
                    if data.get('t')!='hello':await ws.close(code=1008);break
                    def auth():
                        with connect() as con:return authenticate(con,data.get('token',''))['id']
                    uid=await asyncio.to_thread(auth)
                    # The client names the character it is playing in the
                    # hello frame, so that is the character the server has to
                    # show.  Taking the first character of the account instead
                    # made a player who picked another character see the
                    # wrong name over their own sprite in the plaza.
                    def profile():
                        with connect() as con:
                            row=con.execute('SELECT doc FROM localro.accounts WHERE id=%s',(uid,)).fetchone()
                        doc=row['doc'] if row else {}
                        chars=json.loads(doc.get('characters.v1','[]'))
                        wanted=data.get('name')
                        if isinstance(wanted,str):wanted=wanted.casefold()
                        ch=next((c for c in chars if isinstance(c.get('name'),str) and c['name'].casefold()==wanted),None)
                        if ch is None and chars:ch=chars[0]
                        if ch:
                            char_id=ch.get('id')
                            look=ch.get('look') or {}
                            return {'name':ch.get('name'),'look':look,
                                    'job':ch.get('job'),'equip':ch.get('equipped') or {},
                                    'promotion':ch.get('promotion'),
                                    'gender':look.get('gender'),
                                    'level':ch.get('level') or 1,
                                    'jobLevel':ch.get('jobLevel') or 0,
                                    # The Gearscore is computed, not stored: the
                                    # save format has no `gs` field, so the
                                    # server asks the original rule for it.
                                    'gs':gear_score(doc,ch.get('id')),
                                    'charId':char_id}
                        return {'name':None,'look':{},'job':None,'equip':{},
                                'promotion':None,'gender':None,'level':1,'jobLevel':0,'gs':0,
                                'charId':None}
                    prof=await asyncio.to_thread(profile)
                    name=prof['name'] or f'guest-{uid}'
                    look={'job':prof['job'],'equip':prof['equip'],**(prof['look'] or {})}
                    player=lobby_mod.Player(uid,name,look,0,0,0,1,ws,
                                            job=prof['job'],gender=prof['gender'],
                                            promotion=prof['promotion'],
                                            level=prof['level'],gs=prof['gs'],
                                            job_level=prof['jobLevel'],
                                            char_id=prof.get('charId'))
                    lobby.add(player)
                    lobbies.track(lobby_id,player)
                    # The trade registry needs to know who is online: a
                    # trade is between two players in the plaza.
                    trades.person(uid,uid,player.name,ws)
                    peers=[p.public() for p in lobby.members(1) if p.id!=uid]
                    await ws.send_json({'t':'welcome','id':uid,'players':peers,'channel':1,'gm':False})
                    await ws.send_json({'t':'friends','list':[],'asks':[]})
                    # Send the party state right after the welcome.
                    #
                    # The official client keeps its party view in memory and
                    # never asks for it again, and it does not send
                    # `partyLeave` when a cooperative run ends: the plaza
                    # socket is simply closed and reopened.  Without this
                    # frame the client comes back believing it is on its
                    # own while the server still counts it as a member, so
                    # invitations are refused with `inparty` and a member
                    # that accepts one is silently added to the old roster.
                    # The frame is what makes both sides agree again.
                    party=lobby.party_of(uid)
                    if party is None:
                        await ws.send_json({'t':'party','p':None})
                    else:
                        await ws.send_json({'t':'party','p':lobby.party_view(party,for_pid=uid)})
                    await lobby_mod.broadcast(lobby,1,{'t':'join','p':player.public()},exclude=uid)
                else:
                    kind=data.get('t')
                    if kind=='channels':
                        await ws.send_json({'t':'channels','c':lobby.roster(),'me':player.channel})
                    elif kind=='hop':
                        target=int(data.get('n') or 1)
                        if target<1 or target>lobby_mod.CHANNEL_COUNT:
                            await ws.send_json({'t':'hopErr','e':'full'})
                            continue
                        if lobby.count(target)>=lobby_mod.CHANNEL_CAPACITY:
                            await ws.send_json({'t':'hopErr','e':'full'})
                            continue
                        old=player.channel
                        moved,lobby_old=lobby.move_channel(uid,target)
                        if old!=target:
                            await lobby_mod.broadcast(lobby,old,{'t':'leave','id':uid})
                            await lobby_mod.broadcast(lobby,target,{'t':'join','p':player.public()},exclude=uid)
                            await ws.send_json({'t':'status','s':{'state':'ok'}})
                    elif kind=='move':
                        player.x=int(data.get('x') or 0);player.y=int(data.get('y') or 0);player.f=int(data.get('f') or 0)
                        await lobby_mod.broadcast(lobby,player.channel,{'t':'moves','m':[[uid,player.x,player.y,player.f]]},exclude=uid)
                    elif kind=='chat':
                        text=str(data.get('text') or '')[:500]
                        if text:
                            await lobby_mod.broadcast(lobby,player.channel,{'t':'chat','ch':data.get('ch') or 'local','name':player.name,'text':text,'id':uid,'c':player.channel,'gm':False})
                    elif kind=='emote':
                        await lobby_mod.broadcast(lobby,player.channel,{'t':'emote','id':uid,'e':data.get('e')})
                    elif kind=='look':
                        # The client sends its appearance when it changes, and
                        # expects the server to rebroadcast it so the other
                        # players' sprites update.
                        look=data.get('look')
                        if isinstance(look,dict):
                            player.look=look
                            await lobby_mod.broadcast(lobby,player.channel,{'t':'look','id':uid,'look':look},exclude=uid)
                    elif kind=='profile':
                        prof=data.get('p')
                        if isinstance(prof,dict):
                            # The profile is the character sheet, not the
                            # appearance.  It used to overwrite player.look,
                            # which then made the sprite loader throw and
                            # left the player invisible (no avatar, no name
                            # label) both in the plaza and in a run.
                            player.profile=prof
                            # The client sends its sheet whenever its gear
                            # changes, so this is the moment to refresh the
                            # Gearscore the party panel shows.
                            player.gs=await asyncio.to_thread(player_gear_score,uid,player.char_id)
                            await lobby_mod.broadcast(lobby,player.channel,{'t':'profile','id':uid,'p':prof,'name':player.name},exclude=uid)
                            # A member that changes its gear changes the
                            # score the party panel shows for it, so the
                            # party state is published again.
                            party=lobby.party_of(uid)
                            if party is not None:
                                await lobby_mod.broadcast_party(lobby,party)
                    elif kind=='partyInvite':
                        target=lobby.find_player(int(data.get('id') or 0))
                        if target is None:
                            await ws.send_json({'t':'partyErr','why':'gone','name':''})
                        elif lobby.party_of(target.id) is not None:
                            await ws.send_json({'t':'partyErr','why':'inparty','name':target.name})
                        else:
                            lobby.invites[target.id]=uid
                            await target.ws.send_json({'t':'partyAsk','id':uid,'name':player.name})
                    elif kind=='partyReply':
                        inviter=lobby.find_player(lobby.invites.pop(uid,None))
                        ok=bool(data.get('ok'))
                        if inviter is None:
                            await ws.send_json({'t':'partyErr','why':'gone','name':player.name})
                        elif not ok:
                            await inviter.ws.send_json({'t':'partyErr','why':'declined','name':player.name})
                        else:
                            party=lobby.party_of(inviter.id)
                            if party is None:
                                party=lobby.create_party(inviter)
                            if len(party.members)>=lobby_mod.PARTY_MAX:
                                await inviter.ws.send_json({'t':'partyErr','why':'full','name':player.name})
                            else:
                                lobby.add_to_party(party,player)
                                await lobby_mod.broadcast_party(lobby,party)
                    elif kind=='partyLeave':
                        party=lobby.party_of(uid)
                        if party is not None:
                            lobby.remove_from_party(party,uid)
                            await ws.send_json({'t':'party','p':None})
                            if party.members:
                                await lobby_mod.broadcast_party(lobby,party)
                            else:
                                await lobby_mod.broadcast_all(lobby,{'t':'party','p':None})
                    elif kind=='partyKick':
                        party=lobby.party_of(uid)
                        if party is None or party.leader_pid!=uid:
                            await ws.send_json({'t':'partyErr','why':'leader','name':player.name})
                        else:
                            mid=int(data.get('mid') or 0)
                            victim=next((m for m in party.members.values() if m['mid']==mid),None)
                            if victim is not None:
                                vplayer=lobby.find_player(victim['pid'])
                                lobby.remove_from_party(party,victim['pid'])
                                if vplayer is not None and vplayer.ws is not None:
                                    await vplayer.ws.send_json({'t':'party','p':None})
                                await lobby_mod.broadcast_party(lobby,party) if party.members else await lobby_mod.broadcast_all(lobby,{'t':'party','p':None})
                    elif kind=='partyLead':
                        party=lobby.party_of(uid)
                        if party is None or party.leader_pid!=uid:
                            await ws.send_json({'t':'partyErr','why':'leader','name':player.name})
                        else:
                            mid=int(data.get('mid') or 0)
                            target=next((m for m in party.members.values() if m['mid']==mid),None)
                            if target is not None:
                                party.leader_pid=target['pid'];party.leader_mid=target['mid']
                                lobby.parties.pop(uid,None)
                                lobby.parties[target['pid']]=party
                                await lobby_mod.broadcast_party(lobby,party)
                    elif kind=='partyReady':
                        party=lobby.party_of(uid)
                        if party is None:
                            await ws.send_json({'t':'partyErr','why':'gone','name':player.name})
                        else:
                            ready=list(party.ready or [])
                            mid=party.members.get(uid,{}).get('mid')
                            if data.get('ok'):
                                if mid is not None and mid not in ready:ready.append(mid)
                            else:
                                ready=[m for m in ready if m!=mid]
                            party.ready=ready
                            await lobby_mod.broadcast_all(lobby,{'t':'partyCheck','trip':party.trip,'ready':ready})
                    elif kind in ('tradeReq','tradeReply','tradeOffer','tradeLock',
                                  'tradeConfirm','tradeCancel','tradeChat'):
                        await trade_mod.handle_frame(trades,uid,data,trade_send,connect,native)
                    elif kind=='partyGo':
                        party=lobby.party_of(uid)
                        if party is None:
                            await ws.send_json({'t':'partyErr','why':'gone','name':player.name})
                        elif party.leader_pid!=uid:
                            await ws.send_json({'t':'partyErr','why':'leader','name':player.name})
                        else:
                            # Official frame (captured live from ro-survivors.com):
                            #   out {"t":"partyGo","trip":{"stage":"mvp_arena",
                            #        "diff":{"count":1,"damage":1,"hp":1,"speed":1,
                            #                "events":1,"bank":0}}}
                            # The leader proposes the trip, everybody in the party
                            # is asked to ready up, and the server answers with
                            #   in {"t":"partyCheck","trip":...,"ready":[<mid>,...]}
                            # followed by
                            #   in {"t":"partyCheckEnd","why":"timeout"}
                            # when the check expires.
                            trip=data.get('trip') or {}
                            # The cooperative run needs a group key: the client
                            # hands it back with the run request and with the
                            # end-of-run loot settlement, so it must be minted
                            # here and published in the partyStart frame.
                            gk=coop_mod.new_group_key()
                            trip['gk']=gk
                            party.gk=gk
                            party.trip=trip
                            party.ready=[]
                            # The roster is fixed with the trip, so a member that
                            # never reports its kills cannot block the payout.
                            roster=[(pid,member['name']) for pid,member in party.members.items()]
                            await asyncio.to_thread(group_open,gk,roster)
                            await lobby_mod.broadcast_all(lobby,{'t':'partyCheck','trip':trip,'ready':[]})
                            # The ready check must NOT be awaited here: this handler
                            # runs inside the `async for msg in ws` read loop, so
                            # awaiting 30s would stop reading the leader's own
                            # socket. The leader's `partyReady` would then never be
                            # processed, the check would always time out, and any
                            # later partyLead/partyKick from the same connection
                            # would sit unread in the buffer.
                            # Run the wait as a background task instead.
                            asyncio.create_task(lobby_mod.await_ready_check(lobby,party,trip))
            except (ValueError,Reject):await ws.close(code=1008);break
    finally:
        if player is not None:
            party=lobby.party_of(uid)
            if party is not None:
                # The official client closes the plaza socket *before* it opens
                # the cooperative run socket (the run session replaces the
                # plaza session).  Removing the member here would dissolve the
                # party before the run connection can find it, so the member
                # keeps its seat for a grace period and is dropped only if
                # neither connection comes back.
                asyncio.create_task(lobby_mod.drop_member_if_gone(lobby,party,uid))
            lobby.invites.pop(uid,None)
            lobby.remove(uid)
            lobbies.untrack(uid)
            # A player that left the plaza cannot be traded with.
            trades.forget(uid)
            await lobby_mod.broadcast(lobby,player.channel,{'t':'leave','id':uid})
    return ws

async def index(request):return web.FileResponse(ROOT/'client/index.html')

@web.middleware
async def no_store_for_client_assets(request, handler):
    """Never let the browser cache the client bundle.

    The upstream build ships every chunk under a content hash, but the
    prepared 12-01 build rewrites the bundle in place, so the filename stays
    the same while the content changes.  A cached copy then silently runs
    stale code, which is very hard to spot.  Game assets (images, audio) are
    still cached.
    """
    response=await handler(request)
    path=request.path
    if path=='/' or path.startswith('/build/') or path.endswith(('.html','.json')):
        response.headers['Cache-Control']='no-store, must-revalidate'
        response.headers['Pragma']='no-cache'
    return response

def main():
    with connect() as con:con.execute((ROOT/'standalone-schema.sql').read_text('utf8'))
    # The settlements that were open when the web process stopped are put
    # back into memory here.  Without this a restart in the middle of a
    # party run threw the shared drop pool away, and the four players
    # were left on a settlement that could never finish.
    try:
        restored=group_restore_all()
        if restored:print(f'group_sessions restored={restored}',flush=True)
    except Exception as e:
        print(f'group_restore_failed type={type(e).__name__}',flush=True)
    app=web.Application(client_max_size=8*1024*1024,middlewares=[no_store_for_client_assets])
    app.router.add_route('*','/api/{action:.*}',api)
    app.router.add_get('/ws',socket)
    # The cooperative run connection has its own protocol and its own room
    # state.  It used to share the plaza handler, which ignored every
    # runWelcome/runJoin frame and, worse, registered the same account in
    # the plaza roster a second time: closing the run connection then
    # removed the player from the plaza and silenced its broadcasts.
    def run_auth(token):
        # The cooperative run connection only carries the account token;
        # the party is looked up in the plaza by that account id.
        with connect() as con:return authenticate(con,token)['id']
    app.router.add_get('/ws-run',lambda request: coop_mod.websocket(request,lobbies,coops,bounded,run_auth,Reject))
    app.router.add_get('/',index)
    app.router.add_static('/',ROOT/'client',show_index=False)
    # The trade timeouts are checked on their own: the client sends no
    # frame while it waits for an answer.
    #
    # The startup handler is awaited, so it must not hand back the task:
    # it only has to start it.  Handing back a task that never ends would
    # hold the whole startup, and the socket would never be bound.
    async def start_trade_sweeper(app):
        app['trade_sweeper']=asyncio.ensure_future(trade_sweeper())
    app.on_startup.append(start_trade_sweeper)
    # The same for the cooperative loot sessions: nothing in the client
    # protocol asks the server to drop them.
    async def start_coop_sweeper(app):
        app['coop_sweeper']=asyncio.ensure_future(coop_sweeper())
    app.on_startup.append(start_coop_sweeper)
    web.run_app(app,host='0.0.0.0',port=8786,access_log=None)

if __name__=='__main__':main()
