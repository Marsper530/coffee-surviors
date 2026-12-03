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
import secrets
import time

from lobby import drop_member_if_gone

MAX_ROOM_MEMBERS = 10          # client constant Dk in the official build
MAX_NEEDS = 2                  # the client shows at most two Need buttons
GROUP_PICK_SECONDS = 30        # how long the pick phase stays open
GROUP_HARD_TIMEOUT = 600       # absolute lifetime of a group session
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
    room.members[member.mid] = member
    mates = [m.view() for mid, m in room.members.items() if mid != member.mid]
    await send_json(member.ws, {
        't': 'runWelcome', 'me': member.mid, 'host': room.host, 'mates': mates,
    })
    await relay(room, member.mid, {'t': 'runJoin', 'm': member.view()})


async def leave(room, member):
    """Remove a member and, when the host is gone, hand the role over."""
    current = room.members.get(member.mid)
    if current is not None and current.ws is not member.ws:
        # A newer connection took this slot already; do not evict it.
        return
    room.members.pop(member.mid, None)
    await relay(room, member.mid, {'t': 'runLeave', 'mid': member.mid})
    if not room.members:
        return
    if member.mid == room.host:
        room.promote()
        await relay(room, member.mid, {'t': 'runHost', 'mid': room.host})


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
                    if len(room.members) >= MAX_ROOM_MEMBERS:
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
            await leave(room, member)
            # The member lost its run connection.  If the plaza connection
            # is gone too, the member is dropped after a grace period.
            party = room.party
            party.leave_run(member.pid)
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
                'done': False, 'picks': {}, 'awarded': [],
            }
        self.drops = []           # [{kind, ref, quality, item?}]
        self.results = {}         # drop index -> {win, r}
        self.created = time.time()
        self.deadline = None
        self.claimed = set()      # accounts that already took their share

    # -- contributions ------------------------------------------------

    def contribute(self, account, name, drops):
        """Add one member's share of the pool."""
        member = self.members.get(account)
        if member is None:
            # A member that was not in the roster when the trip started
            # still gets a slot, so their loot is not silently lost.
            member = {'idx': len(self.members), 'account': account, 'name': name,
                      'done': False, 'picks': {}, 'awarded': []}
            self.members[account] = member
        elif name and not member['name']:
            member['name'] = name
        if member['done']:
            return member
        member['done'] = True
        for drop in drops:
            if len(self.drops) >= GROUP_DROP_LIMIT:
                break
            self.drops.append(drop)
        if self.deadline is None:
            self.deadline = time.time() + GROUP_PICK_SECONDS
        self.resolve()
        return member

    def all_done(self):
        return bool(self.members) and all(m['done'] for m in self.members.values())

    def expired(self):
        if self.deadline is None:
            return False
        if time.time() >= self.deadline:
            return True
        return time.time() - self.created > GROUP_HARD_TIMEOUT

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

    def all_picked(self):
        if not self.drops:
            return True
        for member in self.members.values():
            if not member['done']:
                return False
            for index in range(len(self.drops)):
                if index not in member['picks']:
                    return False
        return True

    def resolve(self):
        """Award every drop following the need-before-greed rule."""
        if not self.drops:
            return
        if not self.all_done() and not self.expired():
            return
        if self.results and not self.all_picked():
            # Every drop is already awarded; only late picks remain.
            return
        for index in range(len(self.drops)):
            if index in self.results:
                continue
            entries = []
            for member in self.members.values():
                choice = member['picks'].get(index)
                if choice in ('need', 'greed'):
                    entries.append((member['idx'], choice))
            if not entries:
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
        if self.deadline is not None:
            left = max(0, int((self.deadline - time.time()) * 1000))
        mine = self.members.get(account)
        needs_left = MAX_NEEDS
        if mine is not None:
            needs_left = MAX_NEEDS - sum(1 for c in mine['picks'].values() if c == 'need')
        return {
            'ready': self.all_done(),
            'picks': picks,
            'result': {str(k): v for k, v in self.results.items()} if self.results else None,
            'members': members,
            'drops': [{'kind': d['kind'], 'ref': d['ref'], 'quality': d['quality']}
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
