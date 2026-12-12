"""Cooperative party runs for the preserved RO Survivors client.

Two separate features live here, both recovered from the shipped 12-01
client bundle (client/build/main-B5fPZH1M.js):

1. The cooperative run room, served on /ws-run.

   The official client opens a *second* websocket when a party starts a
   shared run:

       DG() -> new URL("ws-run", document.baseURI) -> ws://<host>/ws-run?l=<lobby>

   That connection speaks its own protocol, separate from the plaza
   protocol used on /ws:

       client -> server   {t:"hello", v, name, look, x, y, f, key, run:true, hm:true, token?}
                         {t:"run",  d:<payload>}
                         {t:"chat", ch:"party", text}

       server -> client   {t:"runWelcome", me:<mid>, host:<mid>, mates:[<member>...]}
                         {t:"runJoin",  m:<member>}
                         {t:"runLeave", mid:<mid>}
                         {t:"runHost",  mid:<mid>}
                         {t:"run",      from:<mid>, d:<payload>}
                         {t:"chat",     name, text}

   The shipped backend routed /ws-run into the plaza handler, which knows
   none of these frames, so every party run silently degraded to a solo
   run ("No se puede conectar con el grupo: juegas solo.").

   Room identity is the *party*, not the group key: the run connection
   only carries the account token, so the server looks the player up in
   the plaza, finds their party and joins that party's room.  The group
   key (gk) is minted per trip and is used to key the end-of-run loot
   settlement, because that is the one place the client sends it back.

   Everything inside a room is a relay.  The host client owns the world
   and publishes the monster/hit frames; the replicas publish their own
   state.  The server only pairs the members, keeps the host role alive
   and forwards frames, because the loot arbitration between players is
   decided by the host client itself (roll / rollPick / rolled).

   The room state is deliberately kept out of the plaza roster: a run
   connection is not a plaza presence, and registering it as one used to
   overwrite the player's plaza entry and mute the plaza broadcasts.

2. The group loot settlement, served through the op endpoints
   gloot / gview / gpick / gclaim.

   When a party run ends, every member that finished normally calls
   {op:"gloot", key, kills, secs, disc, dr, ...} and receives the shared
   view.  The view lists the pooled drops and lets every member claim
   Need / Greed / Pass on each of them; gpick records the choices and
   gclaim grants the member their share of the authoritative account.

   The client reads the view as:

       {ready: bool, picks:{<idx>:{<dropIdx>:"need"|"greed"|"pass"}},
        result:{<dropIdx>:{win:<idx>, r:[[<idx>,<pick>,<roll>], ...]}},
        members:[{idx, name, me, done}], drops:[{kind, ref, quality}],
        left:<ms>, needsLeft:<int>}
"""

import asyncio
import json
import os
import secrets
import time

from lobby import drop_member_if_gone

# The cooperative room holds one run connection per party member.  A
# party has at most `lobby.PARTY_MAX` members, so the room cannot be
# larger than a party: the cap is the party cap, not a separate number.
MAX_ROOM_MEMBERS = 4
MAX_NEEDS = 2                  # the client shows at most two Need buttons
GROUP_REPORT_SECONDS = 90      # how long we wait for every member to report
# The upper bound for a member that never reported and never left the
# run.  It is only a safety net: a member that is still connected may be
# playing a stage that lasts 17 minutes, and its loot must not be lost
# while it is still playing.  The longest stage is 17 minutes (payon,
# 1020 s) plus the 30 s ready check, so 20 minutes is a safe ceiling.
GROUP_RUN_SECONDS = 1200
GROUP_PICK_SECONDS = 30        # the base time the pick phase stays open
# The official client says the time to choose "grows with what there is
# to distribute" ("el tiempo para elegir crece con lo que haya que
# repartir").  A fixed 30 s window is not enough for a real pool: a
# party run that drops nineteen items cannot be arbitrated in half a
# minute, and every member that did not click in time was pushed out of
# the pool instead of falling back to Greed.  The window therefore grows
# with the size of the pool.
GROUP_PICK_PER_DROP = 3        # extra seconds per drop in the pool
GROUP_PICK_MAX_SECONDS = 300   # the ceiling of the pick window
# The absolute lifetime of a group session.  It has to be longer than the
# longest run plus the settlement windows: the longest stage is 17 minutes
# (payon, 1020 s), so a session that was swept after 600 s was thrown away
# while the run was still going on, and the settlement of that run could
# never finish.
GROUP_HARD_TIMEOUT = 2400      # absolute lifetime of a group session
# How long a member has to claim its share after the arbitration.  When
# the window closes the server grants the share on its own and tells the
# player about it the next time it logs in, so a member that never comes
# back does not lose its loot.
#
# The grace is shortened by the test suite (COFFEE_GROUP_CLAIM_GRACE),
# so the pending hand-out can be verified without waiting three minutes.
GROUP_CLAIM_GRACE = int(os.environ.get('COFFEE_GROUP_CLAIM_GRACE') or 180)
GROUP_DROP_LIMIT = 200


def new_group_key():
    """Mint the key that identifies one cooperative trip."""
    return secrets.token_urlsafe(18)


# ----------------------------------------------------------------------
# Cooperative run rooms
# ----------------------------------------------------------------------

class CoopMember:
    """One player inside a cooperative run."""

    __slots__ = ('mid', 'pid', 'name', 'look', 'ws', 'joined')

    def __init__(self, mid, pid, name, look, ws):
        self.mid = mid
        self.pid = pid
        self.name = name
        self.look = look
        self.ws = ws
        self.joined = time.time()

    def view(self):
        return {'mid': self.mid, 'name': self.name, 'look': self.look}


class CoopRoom:
    """The shared run of one party."""

    def __init__(self, party):
        self.party = party
        self.host = party.leader_mid
        self.members = {}         # mid -> CoopMember
        # The members that interrupted the game on purpose.  They said
        # goodbye first (`{k:"bye"}`), so the run is over for everybody
        # and the host role must not be handed over.
        self.quit = set()
        self.created = time.time()

    def leader_present(self):
        return any(m.mid == self.host for m in self.members.values())

    def promote(self):
        """Hand the host role to whoever is left, if the host went away."""
        if self.leader_present():
            return self.host
        for mid in sorted(self.members):
            self.host = mid
            return mid
        return self.host


class CoopRegistry:
    """Every cooperative run and group loot session on this server."""

    def __init__(self):
        self.rooms = {}           # id(party) -> CoopRoom
        self.groups = {}          # gk -> GroupLoot

    def room_for_party(self, party):
        room = self.rooms.get(id(party))
        if room is None:
            room = CoopRoom(party)
            self.rooms[id(party)] = room
        return room

    def group(self, gk):
        return self.groups.get(gk)

    def restore(self, gk, session):
        """Put a stored settlement back into memory after a restart.

        The settlement used to live only in this process, so a restart
        in the middle of a party run threw the shared drop pool away and
        the four players were left on a settlement that could never
        finish.  The session is stored in the database, so it can be
        picked up again.
        """
        self.groups[gk]=session
        return session

    def open_group(self, gk, roster):
        """Create the loot session for a trip, with a fixed member list.

        The roster is fixed when the leader proposes the trip, so a
        member that never reports their kills cannot block the payout
        forever: the session expires and the rest is split.
        """
        session = self.groups.get(gk)
        if session is not None:
            return session
        session = GroupLoot(gk, roster)
        self.groups[gk] = session
        return session

    def sweep(self):
        """Drop the group sessions that outlived their hard timeout.

        A session is created when the trip is proposed.  If nobody ever
        reports -- every member quits before the run even starts -- the
        session would stay in memory forever.
        """
        dead = [gk for gk, session in self.groups.items() if session.timed_out()]
        for gk in dead:
            self.groups.pop(gk, None)
        return dead

    def stats(self):
        return {
            'rooms': len(self.rooms),
            'members': sum(len(r.members) for r in self.rooms.values()),
            'groups': len(self.groups),
        }


async def send_json(ws, payload):
    if ws is None or ws.closed:
        return
    try:
        await ws.send_str(json.dumps(payload))
    except Exception:
        pass


async def relay(room, sender_mid, payload):
    """Forward a frame to every other member of the room."""
    data = json.dumps(payload)
    for mid, member in list(room.members.items()):
        if mid == sender_mid:
            continue
        ws = member.ws
        if ws is None or ws.closed:
            continue
        try:
            await ws.send_str(data)
        except Exception:
            pass


async def join(room, member):
    """Add a member and tell everybody about it."""
    # A member that reconnects is not the member that said goodbye: the
    # interruption is a fact about one connection, not about the player.
    # Without this, a party that runs twice would carry the goodbye of
    # the first run into the second one.
    room.quit.discard(member.mid)
    room.members[member.mid] = member
    mates = [m.view() for mid, m in room.members.items() if mid != member.mid]
    await send_json(member.ws, {
        't': 'runWelcome', 'me': member.mid, 'host': room.host, 'mates': mates,
    })
    await relay(room, member.mid, {'t': 'runJoin', 'm': member.view()})


async def leave(room, member, quit=False):
    """Remove a member and, when the host is gone, hand the role over.

    `quit` is true when the member interrupted the game on purpose.  The
    host role is *not* handed over then: the client that interrupted the
    game ends the run for everybody, and the client that would take over
    cancels its own countdown as soon as it hears `runHost`.  Handing the
    role over would leave the remaining members in a run that nobody
    ever ends.
    """
    current = room.members.get(member.mid)
    if current is not None and current.ws is not member.ws:
        # A newer connection took this slot already; do not evict it.
        # The caller must not treat this member as gone either: it is
        # still playing, on the other connection.
        return False
    room.members.pop(member.mid, None)
    await relay(room, member.mid, {'t': 'runLeave', 'mid': member.mid})
    if not room.members:
        # The room is empty: the next trip starts from scratch.
        room.quit.clear()
        return True
    if member.mid == room.host and not quit:
        room.promote()
        await relay(room, member.mid, {'t': 'runHost', 'mid': room.host})
    return True


async def quit_run(room, member, registry):
    """A member interrupted the game on purpose.

    The client says goodbye (`{k:"bye"}`) before it closes the socket, so
    the server learns about the interruption *before* the socket closes.
    That matters twice:

      * the host role is not handed over, so the remaining members keep
        their own countdown and the run really ends;
      * the group settlement is told that this member will never report
        its drops, so it does not wait for a report that is never coming.

    The goodbye is relayed to the other members first: the official
    client starts its own countdown when it reads it, and it must not
    read the `runHost` that would cancel that countdown.
    """
    room.quit.add(member.mid)
    await relay(room, member.mid, {'t': 'run', 'from': member.mid, 'd': {'k': 'bye'}})
    session = registry.group(getattr(room.party, 'gk', None))
    if session is not None:
        session.quit(member.pid)


def member_look(player, party_member, client_look=None):
    """The appearance the client needs to draw a party member.

    The client sends its own canonical look in the run hello frame -- the
    same shape it uses for its own sprite (job, equip, gender, hair,
    hairColor, cloth, promotion).  That look is preferred, because the
    sprite loader needs exactly those fields; a look built from the
    account record is not enough (it has no `equip`, and the loader then
    throws and no avatar is drawn at all).

    The plaza connection is usually already gone when the run connection
    arrives (the official client replaces the plaza session with the run
    session), so the live player object is often gone too.  The party
    member record and the plaza player are only fallbacks.
    """
    look = {}
    if isinstance(client_look, dict):
        look.update(client_look)
    if player is not None and isinstance(player.look, dict):
        for k, v in player.look.items():
            if look.get(k) is None:
                look[k] = v
    if party_member:
        saved = party_member.get('look')
        if isinstance(saved, dict):
            for k, v in saved.items():
                if look.get(k) is None:
                    look[k] = v
        if look.get('job') is None:
            look['job'] = party_member.get('job')
        if look.get('promotion') is None:
            look['promotion'] = party_member.get('promotion')
        if look.get('gender') is None:
            look['gender'] = party_member.get('gender')
    if look.get('job') is None:
        look['job'] = 'swordsman'
    # The sprite loader is called as Ta(job, look, look.equip): a missing
    # or non-object `equip` makes it throw and the mate stays invisible.
    if not isinstance(look.get('equip'), dict):
        look['equip'] = {}
    return look


async def websocket(request, lobbies, registry, bounded, authenticate, Reject):
    """The /ws-run endpoint: one cooperative run room per party."""
    from aiohttp import web, WSMsgType

    ws = web.WebSocketResponse(max_msg_size=32768, heartbeat=30)
    await ws.prepare(request)
    try:
        lobby_id = int(request.query.get('l') or 1)
    except (TypeError, ValueError):
        await ws.close(code=1008)
        return ws
    lobby = lobbies.lobby(lobby_id)

    uid = None
    room = None
    member = None
    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            try:
                data = json.loads(msg.data)
                bounded(data)
                if uid is None:
                    if data.get('t') != 'hello':
                        await ws.close(code=1008)
                        break
                    token = data.get('token')
                    if not isinstance(token, str) or not token:
                        # Guests cannot join a party, so they cannot run one.
                        await ws.close(code=1000)
                        break
                    uid = await asyncio.to_thread(authenticate, token)
                    party = lobby.party_of(uid)
                    if party is None:
                        # Not in a party, so this is not a shared run.
                        await ws.close(code=1000)
                        break
                    party_member = party.members.get(uid)
                    if party_member is None:
                        await ws.close(code=1000)
                        break
                    room = registry.room_for_party(party)
                    # A member that reconnects is still one member.  Its
                    # own previous connection is still counted in the room
                    # until the server reaps it, so counting every slot
                    # would refuse the reconnect in a room that is full:
                    # the fourth member that joins fills the room, and from
                    # then on *every* reconnect of *every* member was
                    # refused with a plain close.  The official client
                    # answers an unknown close with "retry", so the player
                    # saw "Se ha perdido la conexión con el grupo.
                    # Reconectando..." and never came back, while the
                    # others kept playing a run it was no longer part of.
                    #
                    # The room holds one connection per member, so the
                    # member's own stale slot must not count against the
                    # cap; the connection replaces it further down, in
                    # `join()`.
                    others = sum(1 for mid in room.members
                                 if mid != party_member['mid'])
                    if others >= MAX_ROOM_MEMBERS:
                        await ws.close(code=1000)
                        break
                    player = lobby.find_player(uid)
                    # The client sends its own appearance in the hello frame.
                    # It is the only look guaranteed to have the fields the
                    # sprite loader needs, so it wins over the stored one.
                    client_look = data.get('look')
                    member = CoopMember(party_member['mid'], uid, party_member['name'],
                                        member_look(player, party_member, client_look), ws)
                    # The member is now present through the run connection.
                    # The plaza socket may already be gone at this point (the
                    # official client replaces the plaza session with the run
                    # session), so this is what keeps the party alive.
                    party.enter_run(uid)
                    await join(room, member)
                else:
                    kind = data.get('t')
                    if kind == 'run':
                        payload = data.get('d')
                        if isinstance(payload, dict):
                            if payload.get('k') == 'bye':
                                # The member interrupted the game on purpose.
                                # The client says goodbye *before* it closes the
                                # socket, and the other members start their own
                                # countdown when they read it.  The host role
                                # must not be handed over: the client that
                                # would take over cancels its countdown as
                                # soon as it hears `runHost`, and the run
                                # would never end.
                                await quit_run(room, member, registry)
                            else:
                                await relay(room, member.mid,
                                            {'t': 'run', 'from': member.mid, 'd': payload})
                    elif kind == 'chat':
                        text = str(data.get('text') or '')[:500]
                        if text:
                            await relay(room, member.mid,
                                        {'t': 'chat', 'name': member.name, 'text': text})
            except (ValueError, Reject):
                await ws.close(code=1008)
                break
    finally:
        if member is not None and room is not None:
            # A member that said goodbye is already out of the room; the
            # host role was not handed over, because the run is over for
            # everybody.
            quitting = member.mid in room.quit
            evicted = await leave(room, member, quit=quitting)
            if not evicted:
                # A newer connection took this slot over: this socket is
                # the stale one.  The member is still playing, so it must
                # not be marked as gone -- otherwise the settlement would
                # give up on a member that is still in the game.
                pass
            else:
                # The member lost its run connection.  If the plaza
                # connection is gone too, the member is dropped after a
                # grace period.
                party = room.party
                party.leave_run(member.pid)
                # The official client only reports its drops when it dies
                # (or wins); a player that leaves the run early never calls
                # gloot.  Mark it as gone so the settlement does not wait
                # for a report that is never coming -- but it keeps a grace
                # period, because the report is a plain HTTP call: a player
                # whose connection hiccuped can still report its drops.
                #
                # A member that said goodbye already told the settlement
                # that it will never report, so it is not marked again.
                gk = getattr(party, 'gk', None)
                session = registry.group(gk) if gk else None
                if session is not None and not quitting:
                    session.abandon(member.pid)
                asyncio.create_task(drop_member_if_gone(lobby, party, member.pid))
    return ws


# ----------------------------------------------------------------------
# Group loot settlement
# ----------------------------------------------------------------------

class GroupLoot:
    """The shared drop pool of one finished party run."""

    def __init__(self, gk, roster):
        self.gk = gk
        self.members = {}         # account -> member record
        for index, entry in enumerate(roster):
            account, name = entry[0], entry[1]
            self.members[account] = {
                'idx': index, 'account': account, 'name': name,
                'done': False, 'gone': False, 'picks': {}, 'awarded': [],
                'report': None,
                # The jewels of this member's own run.  The official rule
                # gives one jewel to each player of a group, outside the
                # Need/Greed buttons, so they are not part of the shared
                # pool: every member keeps its own set and is granted
                # its own.
                'jewels': {},
                # The member interrupted the game on purpose.  It said
                # goodbye first, so it will never report its drops and
                # it must not hold the settlement back.
                'quit': False,
                # When the member left the run.  Every member has its own
                # grace period, counted from the moment *it* left: the
                # members that are still playing must not be given up on
                # just because somebody else reported first.
                'gone_at': None,
            }
        self.drops = []           # [{kind, ref, quality, item?}]
        self.results = {}         # drop index -> {win, r}
        self.created = time.time()
        # There is no global report deadline.  Every member has its own
        # grace period (see `member_deadline`), because a single global
        # window would give up on the members that are still playing.
        self.pick_deadline = None     # when the pick phase closes
        self.claimed = set()      # accounts that already took their share
        self.finalized = False    # the awards are frozen
        # When the arbitration produced its result.  A member that never
        # comes back for its share is granted it after this moment plus
        # the claim grace, so its loot is not lost.
        self.finalized_at = None
        # The receipt of every member that took (or was given) its share.
        # It makes a repeated claim answer with the same loot instead of
        # an error: the reply of the first claim can be lost when the web
        # process restarts, and the player must still see its loot.
        self.grants = {}
        # The stage the trip was played on.  It only labels the pending
        # notice of a run that could not be claimed.
        self.stage = None

    # -- contributions ------------------------------------------------

    def party_size(self):
        """How many members share the pool.

        The client divides the normal monster drops by the party size, so
        every member gets the same total of eggs as when playing solo.
        """
        return max(1,len(self.members))

    def contribute(self, account, name, drops, report=None, jewels=None):
        """Add one member's share of the pool.

        `report` carries what the member's run looked like (the
        character it played and how long it lasted).  The server needs
        it to grow the intimacy of the pet the member carried along.

        `jewels` are the member's own jewels.  They are not part of the
        shared pool: the official rule drops one jewel for each player
        of the group, outside the Need/Greed arbitration.
        """
        member = self.members.get(account)
        if member is None:
            # A member that was not in the roster when the trip started
            # still gets a slot, so their loot is not silently lost.
            # Every member record carries the same fields, so `all_done()`
            # never trips over a missing key.
            member = {'idx': len(self.members), 'account': account, 'name': name,
                      'done': False, 'gone': False, 'picks': {}, 'awarded': [],
                      'report': None, 'quit': False, 'gone_at': None, 'jewels': {}}
            self.members[account] = member
        elif name and not member['name']:
            member['name'] = name
        if member['done']:
            return member
        late = member['gone']
        member['done'] = True
        member['gone'] = False
        # The member is back: its own grace period no longer runs.
        member['gone_at'] = None
        if report:
            member['report'] = report
        if jewels:
            for code, count in jewels.items():
                member['jewels'][code] = member['jewels'].get(code, 0) + count
        for drop in drops:
            if len(self.drops) >= GROUP_DROP_LIMIT:
                break
            self.drops.append(drop)
        if late:
            # A member that was given up on finally reported.  Its drops
            # joined the pool after the settlement may have started, so the
            # arbitration is reopened as long as nobody claimed yet.
            self.reopen()
        self.resolve()
        return member

    def reopen(self):
        """Undo a premature settlement so a late report is not lost.

        The picks of the members are *kept*.  A pick belongs to the drop
        it was made on, and the late report only appends new drops to the
        pool, so the choices that were already made still say something
        about the same items.  Clearing them forced every member to
        click through the whole pool again in the short window that
        reopened, and the members that were not looking at the screen
        lost their choices for good.
        """
        if self.claimed:
            # Somebody already took their share: the awards are frozen.
            return False
        if not self.finalized:
            # The settlement never happened, so the picks are still valid.
            return False
        self.finalized = False
        self.finalized_at = None
        self.results = {}
        self.pick_deadline = None
        self.grants = {}
        for member in self.members.values():
            member['awarded'] = []
        return True

    def abandon(self, account):
        """A member left the run without reporting its drops.

        The official client only reports its drops when it *dies* (or
        wins): a player that quits the run never calls gloot, so without
        this the settlement would wait for a report that never comes.

        The member is only *counted* as gone for the pick phase; the
        report phase still waits for it, because a member that reconnects
        can still report its drops (the report is a plain HTTP call, it
        does not need the run socket) and its loot must not be lost.
        """
        member = self.members.get(account)
        if member is None or member['done']:
            return None
        member['gone'] = True
        # The grace period of *this* member starts now.  It is counted
        # per member, not for the whole group: a member that reports
        # first must not give up on the members that are still playing.
        member['gone_at'] = time.time()
        self.resolve()
        return member

    def quit(self, account):
        """A member interrupted the game on purpose.

        It said goodbye, so it will never report its drops: it does not
        have to wait for the grace period.  The other members keep their
        own grace periods -- they may still be playing and may still
        report their own drops.
        """
        member = self.members.get(account)
        if member is None or member['done']:
            return None
        member['quit'] = True
        member['gone'] = True
        member['gone_at'] = time.time()
        self.resolve()
        return member

    def all_done(self):
        if not self.members:
            return False
        # A member that abandoned the run is only counted as gone once its
        # own grace period closed: until then it may still report its
        # drops.  A member that said goodbye is never coming back with a
        # report, so it does not have to wait at all.
        return all(m['done'] or m['quit'] or self.member_expired(m)
                   for m in self.members.values())

    def member_deadline(self, member):
        """When this member's report is expected at the latest.

        The grace period is counted per member, from the moment *that*
        member left the run.  A single global deadline would give up on
        the members that are still playing: the first member to report
        opens a window, and a stage can last 17 minutes, so everybody
        else would be dropped from the settlement while they were still
        fighting -- and their loot would be lost.
        """
        gone_at = member.get('gone_at')
        if gone_at is not None:
            return gone_at + GROUP_REPORT_SECONDS
        # The member never left: it may still be playing.  The ceiling is
        # the length of the longest stage plus the ready check.
        return self.created + GROUP_RUN_SECONDS

    def member_expired(self, member):
        """This member will never report its drops any more."""
        return time.time() >= self.member_deadline(member)

    def report_expired(self):
        """No member can still report: the stragglers are gone."""
        if not self.members:
            return True
        # A member that said goodbye will never report, so it does not
        # hold the window open.
        return all(m['quit'] or self.member_expired(m)
                   for m in self.members.values())

    def expire_stragglers(self):
        """Give up on the members that did not report in time.

        The official client only reports its drops when it *dies* (or
        wins), so a player that quits the run, loses its connection or
        simply stalls would otherwise block the settlement forever.
        """
        changed = False
        for member in self.members.values():
            if member['done'] or member['gone']:
                continue
            if not self.member_expired(member):
                continue
            member['gone'] = True
            changed = True
        return changed

    def pick_window(self):
        """How long the pick phase stays open for the current pool.

        The official client grows the time to choose with the number of
        items that have to be distributed, so the server does the same:
        a pool of nineteen items needs more than the half minute of a
        pool of two.
        """
        seconds = GROUP_PICK_SECONDS + GROUP_PICK_PER_DROP * len(self.drops)
        return min(GROUP_PICK_MAX_SECONDS, max(GROUP_PICK_SECONDS, seconds))

    def pick_expired(self):
        """The pick phase closed: award whatever was picked."""
        if self.pick_deadline is None:
            return False
        return time.time() >= self.pick_deadline

    def timed_out(self):
        """The whole session died: nobody will ever report again."""
        return time.time() - self.created > GROUP_HARD_TIMEOUT

    def complete(self):
        """Every member took (or was given) its share.

        The session is done then, so it does not have to be restored
        after a restart of the web process any more.
        """
        if not self.members:
            return False
        return self.finalized and all(m['account'] in self.claimed
                                      for m in self.members.values())

    # -- picks --------------------------------------------------------

    def pick(self, account, picks):
        member = self.members.get(account)
        if member is None:
            return None
        for raw_index, choice in picks.items():
            if choice not in ('need', 'greed', 'pass'):
                continue
            try:
                index = int(raw_index)
            except (TypeError, ValueError):
                continue
            if not 0 <= index < len(self.drops):
                continue
            member['picks'][index] = choice
        # A member may hold at most MAX_NEEDS need picks.
        needs = [i for i, c in member['picks'].items() if c == 'need']
        for index in needs[MAX_NEEDS:]:
            member['picks'][index] = 'greed'
        self.resolve()
        return member

    def pickers_done(self):
        """Every member that is still in the run has picked every drop."""
        if not self.drops:
            return True
        for member in self.members.values():
            if member['gone'] or not member['done']:
                continue
            for index in range(len(self.drops)):
                if index not in member['picks']:
                    return False
        return True

    def resolve(self):
        """Award every drop following the need-before-greed rule.

        The award must not happen before every member had the chance to
        pick: the official client claims the moment it sees a `result`
        in the view, so a premature award would close the pick phase for
        the players that did not pick yet.

        The settlement runs in two phases:

          1. the *report* phase: every member hands in its own drops.  The
             pool is only complete when everybody reported, so the pick
             phase must not open before that.
          2. the *pick* phase: every member picks Need / Greed / Pass on
             each drop.  When everybody picked, or the pick window closed,
             the drops are awarded.
        """
        if self.finalized:
            return
        self.expire_stragglers()
        if not self.all_done():
            # Still waiting for the other members to report their drops.
            return
        if self.pick_deadline is None:
            # The pick phase opens now: every member can see the whole pool.
            self.pick_deadline = time.time() + self.pick_window()
        if not self.pickers_done() and not self.pick_expired():
            # The window is open but somebody did not pick yet.
            return
        # The official rule: "Quien no elige a tiempo va a Greed" --
        # whoever does not choose in time falls back to Greed.  A member
        # that reported its drops but never picked (it closed the game,
        # lost its connection, or was simply not watching the screen)
        # must still take part in the arbitration with a Greed.  Without
        # this it was pushed out of the pool silently and got nothing,
        # even though it had played the whole run.
        for member in self.members.values():
            if not member['done']:
                continue
            for index in range(len(self.drops)):
                member['picks'].setdefault(index, 'greed')
        for index in range(len(self.drops)):
            if index in self.results:
                continue
            entries = []
            for member in self.members.values():
                choice = member['picks'].get(index)
                if choice in ('need', 'greed'):
                    entries.append((member['idx'], choice))
            if not entries:
                # Everybody passed on this drop.  The client looks the drop
                # up in `result` and renders the winner; without an entry it
                # would show the Need/Greed/Pass buttons again, even though
                # the settlement is already over.
                self.results[index] = {'win': -1, 'r': []}
                continue
            needs = [e for e in entries if e[1] == 'need']
            pool = needs if needs else [e for e in entries if e[1] == 'greed']
            winner, rolls = _roll(pool)
            self.results[index] = {
                'win': winner,
                'r': [[idx, choice, rolls.get(idx, 0)] for idx, choice in entries],
            }
        for member in self.members.values():
            member['awarded'] = [i for i, r in self.results.items() if r['win'] == member['idx']]
        self.finalized = True
        self.finalized_at = time.time()

    # -- view ---------------------------------------------------------

    def view(self, account):
        self.resolve()
        members = []
        for member in sorted(self.members.values(), key=lambda m: m['idx']):
            members.append({
                'idx': member['idx'],
                'name': member['name'],
                'me': member['account'] == account,
                'done': member['done'],
            })
        picks = {}
        for member in self.members.values():
            if member['picks']:
                picks[str(member['idx'])] = {str(k): v for k, v in member['picks'].items()}
        left = 0
        if self.pick_deadline is not None:
            left = max(0, int((self.pick_deadline - time.time()) * 1000))
        mine = self.members.get(account)
        needs_left = MAX_NEEDS
        if mine is not None:
            needs_left = MAX_NEEDS - sum(1 for c in mine['picks'].values() if c == 'need')
        # The client reads `result` as "the settlement is over": as soon as
        # it is truthy it claims its share immediately.  An empty dict is
        # falsy in JavaScript, so a pool where everybody passed would never
        # be claimed at all.  The sentinel key "-1" is never read by the
        # client (it only looks up drop indices), it just makes the value
        # truthy.
        if self.finalized:
            result = {str(k): v for k, v in self.results.items()}
            if not result:
                result = {'-1': {'win': -1, 'r': []}}
        else:
            result = None
        return {
            # `ready` gates the whole pick UI: the client shows "waiting for
            # the others" while it is false.  It only turns true once the
            # whole pool is known, because the client renders the drop list
            # from this very view: opening the pick phase early would show
            # an incomplete pool and the late drops would never be picked.
            'ready': self.all_done(),
            'picks': picks,
            'result': result,
            'members': members,
            # The client enables the Need button per drop with `drop.need`,
            # and it only colours a drop when `drop.kind === "gear"`.
            'drops': [{'kind': d['kind'], 'ref': d['ref'], 'quality': d['quality'],
                       # The client shows the Need button for the gear and
                       # for the pet eggs ("anyone can Need cards and
                       # eggs"), but a card stays a Greed-or-nothing drop.
                       'need': d['kind'] in ('gear','egg')}
                      for d in self.drops],
            'left': left,
            'needsLeft': max(0, needs_left),
        }

    def award(self, account):
        """The drops this member won, ready to be granted to the account."""
        member = self.members.get(account)
        if member is None:
            return []
        self.resolve()
        awarded = []
        for index in member.get('awarded', []):
            if index < len(self.drops):
                awarded.append(self.drops[index])
        return awarded

    def report(self, account):
        """What this member's run looked like, if it reported one."""
        member = self.members.get(account)
        return member.get('report') if member else None

    def jewels(self, account):
        """The jewels this member's own run dropped.

        They are not part of the shared pool: every player of a group
        gets one jewel per boss, outside the Need/Greed arbitration.
        """
        member = self.members.get(account)
        return dict(member.get('jewels') or {}) if member else {}

    # -- persistence ---------------------------------------------------

    def to_state(self):
        """The whole session as plain data, so it can be stored.

        The settlement used to live only in the memory of the web
        process.  A restart in the middle of a settlement threw the
        shared drop pool away, and the four players were left on a
        settlement that could never finish: the client waits for a
        `result` that the server no longer knows how to produce.  The
        state is written down on every step instead, so a restart picks
        the settlement up where it was.
        """
        return {
            'gk': self.gk,
            'stage': self.stage,
            'created': self.created,
            'pick_deadline': self.pick_deadline,
            'finalized': self.finalized,
            'finalized_at': self.finalized_at,
            'claimed': sorted(self.claimed),
            'grants': {str(k): v for k, v in self.grants.items()},
            'results': {str(k): v for k, v in self.results.items()},
            'members': [
                {
                    'account': member['account'],
                    'name': member['name'],
                    'idx': member['idx'],
                    'done': member['done'],
                    'gone': member['gone'],
                    'quit': member['quit'],
                    'gone_at': member['gone_at'],
                    'picks': {str(k): v for k, v in member['picks'].items()},
                    'awarded': list(member['awarded']),
                    'report': member['report'],
                    'jewels': dict(member.get('jewels') or {}),
                }
                for member in self.members.values()
            ],
            'drops': self.drops,
        }

    @classmethod
    def from_state(cls, state):
        """Rebuild a session from the stored state."""
        session = cls(state['gk'], [])
        session.stage = state.get('stage')
        session.created = float(state.get('created') or time.time())
        session.pick_deadline = state.get('pick_deadline')
        session.finalized = bool(state.get('finalized'))
        session.finalized_at = state.get('finalized_at')
        session.claimed = set(state.get('claimed') or [])
        session.grants = {int(k): v for k, v in (state.get('grants') or {}).items()}
        session.results = {int(k): v for k, v in (state.get('results') or {}).items()}
        session.drops = list(state.get('drops') or [])
        session.members = {}
        for entry in state.get('members') or []:
            account = entry['account']
            session.members[account] = {
                'idx': entry.get('idx', len(session.members)),
                'account': account,
                'name': entry.get('name') or '',
                'done': bool(entry.get('done')),
                'gone': bool(entry.get('gone')),
                'quit': bool(entry.get('quit')),
                'gone_at': entry.get('gone_at'),
                'picks': {int(k): v for k, v in (entry.get('picks') or {}).items()},
                'awarded': list(entry.get('awarded') or []),
                'report': entry.get('report'),
                'jewels': dict(entry.get('jewels') or {}),
            }
        return session


def _roll(pool):
    """Roll for a drop: the highest roll wins, ties are re-rolled."""
    rolls = {}
    while True:
        rolls = {idx: secrets.randbelow(100) + 1 for idx, _ in pool}
        best = max(rolls.values())
        winners = [idx for idx, value in rolls.items() if value == best]
        if len(winners) == 1:
            return winners[0], rolls
        # Ties are re-rolled, exactly like the client's own resolveRoll.
        for idx in winners:
            rolls[idx] = secrets.randbelow(100) + 1
