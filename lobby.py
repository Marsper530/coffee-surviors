"""Lobby presence for the preserved RO Survivors plaza client.

Protocol recovered from the shipped official client build 9742f92f6
(reference/main.js) and the live official service at ro-survivors.com.

Official contract, as consumed by the client:

  Client -> server
    {t:"hello", v:16, cn:<chat channel ids>, chl:[...], lang, key, token?}
    {t:"channels"}                      -> request the channel roster
    {t:"hop", n:<channel id>}           -> switch channel inside the lobby
    {t:"move", x:<int>, y:<int>, f:<int>} -> position update
    {t:"chat", ch:<channel>, text}
    {t:"emote", e:<id>}
    {t:"profile", p:{...}}

  Party (recovered from official build 7e733d390, client class KG / NG):
    {t:"partyInvite", id:<player id>}   -> ask a player to join your party
    {t:"partyReply", ok:<bool>}         -> answer an invite
    {t:"partyLeave"}
    {t:"partyKick", mid:<member id>}
    {t:"partyLead", mid:<member id>}
    {t:"partyReady", ok:<bool>}         -> ready check for a trip
    {t:"partyGo", trip:<...>}           -> start the party trip
    {t:"partyJoinFar", name:<name>}     -> join a party in another lobby
    {t:"partyReplyFar", name:<name>, ok:<bool>}
    {t:"partyInviteFar", name:<name>}

  Server -> client
    {t:"welcome", id:<own id>, players:[<player>...], channel:<id>, gm?:bool}
    {t:"channels", c:[[<channel id>, <player count>], ...], me:<channel id>}
    {t:"join", p:<player>}
    {t:"leave", id:<player id>}
    {t:"moves", m:[[<id>, <x>, <y>, <f>], ...]}
    {t:"chat", ch, name, text, id, c, gm, links?}
    {t:"friends", list:[], asks:[]}
    {t:"party", p:<party view>}         -> full party state, see below
    {t:"partyAsk", id:<inviter id>, name:<inviter name>}
    {t:"partyErr", why:<reason>, name:<name>}
    {t:"partyCheck", trip, ready}
    {t:"partyCheckEnd", why, name}
    {t:"partyStart", trip}

  Party view shape (client reads view.me / view.leader / view.members):
    {me:<member id>, leader:<member id>, members:[
       {mid, id, name, job, gender, promotion, level, gs,
        online, channel, inRun}, ...]}

The channel roster is an array of [id, count] pairs. The shipped local
backend answered with a list of objects, which the client's renderChannels
could not read, so the panel stayed on "Cargando..." forever.

A player object needs: id, name, look, x, y, f. `look` is the character
appearance object the client passes back in {t:"profile", p:{...}}.

Channel capacity is 25 per channel (client constant `ny`), and the official
service exposes 32 channels per lobby.
"""

import asyncio
import json
import time

CHANNEL_CAPACITY = 25
CHANNEL_COUNT = 32
# The party cap.  `Dk` in client/build/main-B5fPZH1M.js is that cap: it is
# the import alias `h6`, which `soul_linker-JI7_ZzFw.js` exports as `BY`,
# and `BY` sits in the same constant block as the loot-card prices
# (`FY=3, BY=4, jY=5, IY=5`).  The client uses it twice: the party panel
# shows `${members.length}/${Dk}` and `canInvite` is
# `members.length < Dk`, so the UI never offers a fifth member.
#
# The preserved 12-01 build shipped `BY=3`, so a party of three was the
# most the client ever offered.  The cap is four here because the build
# was changed with it: the constant in `soul_linker-JI7_ZzFw.js` was
# raised to four, so the client itself asks for a fourth member and
# offers the slot in the party panel.  A server that still refused a
# fourth member would show a party the client cannot even assemble.
#
# The client's party scale table `x$` has four entries and its lookup is
# `x$[min(players(), x$.length-1)]`, so a party of four reads the last
# entry (count 2.75) and the client clamps the same way.  The server's
# own table (`pets.PARTY_SCALE`) has to agree with it.
PARTY_MAX = 4

# The official client tears the plaza connection down *before* it opens the
# cooperative run connection (the run session replaces the plaza session).
# A party member must therefore not be removed from the party the moment
# the plaza socket dies -- otherwise the party is dissolved before the run
# connection can find it.  Members that do not come back within this grace
# period are dropped for real.
PARTY_OFFLINE_GRACE = 30.0

LOBBY_NAMES = [
    'Asgard', 'Midgard', 'Alfheim', 'Vanaheim', 'Jotunheim',
    'Nidavellir', 'Svartalfheim', 'Niflheim', 'Muspelheim',
]
PROTOCOL_VERSION = 16


class Player:
    __slots__ = ('id', 'name', 'look', 'x', 'y', 'f', 'channel', 'ws', 'guest',
                 'gm', 'last_seen', 'job', 'gender', 'promotion', 'level', 'gs',
                 'job_level', 'profile', 'char_id')

    def __init__(self, pid, name, look, x=0, y=0, f=0, channel=1, ws=None,
                 guest=False, gm=False, job=None, gender=None, promotion=None,
                 level=1, gs=0, job_level=0, char_id=None):
        self.id = pid
        self.name = name
        self.look = look
        self.x = x
        self.y = y
        self.f = f
        self.channel = channel
        self.ws = ws
        self.guest = guest
        self.gm = gm
        self.last_seen = time.time()
        self.job = job
        self.gender = gender
        self.promotion = promotion
        self.level = level
        self.gs = gs
        self.job_level = job_level
        # The id of the character the player is actually playing.  An
        # account may own several characters, and the Gearscore the party
        # panel shows belongs to the one on screen, not to the first one
        # of the save.
        self.char_id = char_id
        # The character sheet the client sends with {t:"profile"}.  It is
        # kept apart from `look`: `look` is the *appearance* the sprite
        # loader needs (job, equip, gender, hair, cloth), while the profile
        # is the character record (level, stats, talents, gear).  Mixing
        # them up makes the sprite loader throw and the player is never
        # drawn -- in the plaza and in a cooperative run alike.
        self.profile = None

    def public(self):
        return {
            'id': self.id,
            'name': self.name,
            'look': self.look,
            'x': self.x,
            'y': self.y,
            'f': self.f,
            'guest': self.guest,
            'gm': self.gm,
        }


class Lobby:
    """One lobby (plaza) holding up to CHANNEL_COUNT channels of players."""

    def __init__(self, lobby_id, name):
        self.id = lobby_id
        self.name = name
        self.channels = {c: {} for c in range(1, CHANNEL_COUNT + 1)}
        self.players = {}
        self.parties = {}          # party leader pid -> Party
        self.member_party = {}     # pid -> Party
        self.invites = {}          # target pid -> inviter pid
        self._mid = 0

    def channel_of(self, pid):
        p = self.players.get(pid)
        return p.channel if p else None

    def count(self, channel):
        return len(self.channels.get(channel, {}))

    def roster(self):
        """Channel roster in the client's expected shape: [[id, count], ...]."""
        return [[cid, len(members)] for cid, members in sorted(self.channels.items())]

    def members(self, channel):
        return list(self.channels.get(channel, {}).values())

    def add(self, player):
        self.players[player.id] = player
        self.channels.setdefault(player.channel, {})[player.id] = player

    def remove(self, pid):
        player = self.players.pop(pid, None)
        if player is None:
            return None
        members = self.channels.get(player.channel)
        if members:
            members.pop(pid, None)
        return player

    def move_channel(self, pid, channel):
        player = self.players.get(pid)
        if player is None:
            return None
        old = player.channel
        members = self.channels.get(old)
        if members:
            members.pop(pid, None)
        player.channel = channel
        self.channels.setdefault(channel, {})[pid] = player
        return player, old

    # ---- party ------------------------------------------------------

    def next_mid(self):
        self._mid += 1
        return self._mid

    def party_of(self, pid):
        return self.member_party.get(pid)

    def find_player(self, pid):
        return self.players.get(pid)

    def party_view(self, party, for_pid=None):
        """Party state in the shape the official client's KG view expects."""
        members = []
        for mp in party.members.values():
            player = self.players.get(mp['pid'])
            # The Gearscore is read from the live player when it is
            # connected, so a member that changes its gear is not stuck
            # with the score it had when it joined.  The member record
            # keeps the last known value for a member that is offline.
            gs = player.gs if player is not None else mp.get('gs', 0)
            members.append({
                'mid': mp['mid'],
                'id': mp['pid'],
                'name': mp['name'],
                'job': mp.get('job'),
                'gender': mp.get('gender'),
                'promotion': mp.get('promotion'),
                'level': mp.get('level', 1),
                'jobLevel': mp.get('jobLevel', 0),
                'gs': gs,
                'online': player is not None or mp['pid'] in party.in_run,
                'channel': player.channel if player else 0,
                'inRun': mp['pid'] in party.in_run,
            })
        return {
            'me': party.members[for_pid]['mid'] if for_pid in party.members else 0,
            'leader': party.leader_mid,
            'members': members,
        }

    def create_party(self, player):
        party = Party(self.next_mid(), player)
        self.parties[party.leader_pid] = party
        self.member_party[player.id] = party
        member = self.add_to_party(party, player)
        party.leader_mid = member['mid']
        return party

    def add_to_party(self, party, player):
        if len(party.members) >= PARTY_MAX:
            return None
        member = {
            'mid': self.next_mid(),
            'pid': player.id,
            'name': player.name,
            'job': player.job,
            'gender': player.gender,
            'promotion': player.promotion,
            'level': player.level,
            'jobLevel': player.job_level,
            'gs': player.gs,
            'inRun': False,
            # The character appearance is kept here so the cooperative run
            # can still draw the member after the plaza connection (which
            # carried the live player object) is gone.
            'look': dict(player.look) if isinstance(player.look, dict) else {},
        }
        party.members[player.id] = member
        self.member_party[player.id] = party
        return member

    def remove_from_party(self, party, pid):
        member = party.members.pop(pid, None)
        self.member_party.pop(pid, None)
        if not party.members:
            # The party is empty: drop every trace of it.  Leaving a
            # half-dead party in `member_party` makes the server answer
            # `partyErr why=inparty` to an invitation for a member that
            # the client already considers out of the group, and a new
            # member who accepts an invitation lands in the old roster.
            self.disband_party(party)
        if party.leader_pid == pid:
            # hand leadership to the next member
            old_leader = party.leader_pid
            if party.members:
                nxt = next(iter(party.members.values()))
                party.leader_pid = nxt['pid']
                party.leader_mid = nxt['mid']
                self.parties.pop(old_leader, None)
                self.parties[party.leader_pid] = party
            else:
                party.leader_pid = None
                party.leader_mid = 0
                self.parties.pop(old_leader, None)
        return member

    def disband_party(self, party):
        """Forget a party completely.

        Called when the last member leaves.  The trip state goes with it:
        a finished trip must not keep its group key around, otherwise the
        next trip would publish a stale key.
        """
        for pid in list(party.members):
            self.member_party.pop(pid, None)
        self.parties.pop(party.leader_pid, None)
        party.trip = None
        party.gk = None
        party.ready = []


class Party:
    """A party of up to PARTY_MAX players inside one lobby."""

    def __init__(self, mid, leader):
        self.mid = mid
        self.leader_pid = leader.id
        self.leader_mid = 0
        self.members = {}
        self.ready = None          # list of member ids that are ready
        self.trip = None
        # The group key identifies the cooperative run of this party.  It
        # is minted with the trip and handed to the client in partyStart,
        # so the client can ask for the shared loot settlement at the end
        # of the run.  It is not the room identity: the run connection
        # only carries the account token, so the server finds the party
        # through the plaza roster.
        self.gk = None
        # Members currently connected through the cooperative run websocket.
        # The client closes the plaza socket before it opens the run socket
        # (starting a run tears the plaza session down), so the party has to
        # survive that gap: membership lives as long as *either* connection
        # keeps the member present.
        self.in_run = set()

    def enter_run(self, pid):
        """Record that the member is present through the run connection."""
        self.in_run.add(pid)

    def leave_run(self, pid):
        """Record that the run connection of the member is gone."""
        self.in_run.discard(pid)

    def present(self, pid):
        """True when the member still has a live connection of any kind."""
        return pid in self.in_run



class LobbyRegistry:
    """All lobbies plus the per-connection task bookkeeping."""

    def __init__(self):
        self.lobbies = {}
        for index, name in enumerate(LOBBY_NAMES, start=1):
            self.lobbies[index] = Lobby(index, name)
        self.players = {}          # player id -> (lobby_id, Player)
        self.lock = asyncio.Lock()

    def lobby(self, lobby_id):
        return self.lobbies.get(lobby_id) or self.lobbies[1]

    def stats(self):
        """Lobby population summary, mirroring the official /api/lobbies shape."""
        out = []
        for lobby in self.lobbies.values():
            total = len(lobby.players)
            out.append({
                'id': lobby.id,
                'name': lobby.name,
                'plaza': total,
                'max': 1500,
                'queue': 0,
                'up': True,
                'state': 'ok' if total else 'ok',
            })
        return out

    def channel_totals(self):
        return {lid: sum(len(m) for m in lobby.channels.values())
                for lid, lobby in self.lobbies.items()}

    def register(self, player):
        self.players[player.id] = (player.channel and None, player)  # placeholder replaced below
        self.players.pop(player.id, None)

    def track(self, lobby_id, player):
        self.players[player.id] = (lobby_id, player)

    def untrack(self, pid):
        return self.players.pop(pid, None)


async def broadcast(lobby, channel, message, exclude=None):
    """Send a JSON message to every player in one channel."""
    payload = json.dumps(message)
    for player in lobby.members(channel):
        if exclude is not None and player.id == exclude:
            continue
        ws = player.ws
        if ws is None or ws.closed:
            continue
        try:
            await ws.send_str(payload)
        except Exception:
            pass


async def broadcast_party(lobby, party):
    """Send the party state to each member with their own `me` member id.

    The official client reads view.me to decide whether it is the leader
    (KG.isLeader -> view.leader === view.me), so a shared payload would
    make every member think it leads the party.
    """
    for pid in list(party.members):
        player = lobby.players.get(pid)
        if player is None or player.ws is None or player.ws.closed:
            continue
        view = lobby.party_view(party, for_pid=pid)
        try:
            await player.ws.send_json({'t': 'party', 'p': view})
        except Exception:
            pass


async def broadcast_all(lobby, message):
    payload = json.dumps(message)
    for player in list(lobby.players.values()):
        ws = player.ws
        if ws is None or ws.closed:
            continue
        try:
            await ws.send_str(payload)
        except Exception:
            pass


async def broadcast_party_start(lobby, party, trip):
    """Tell only the party that the trip starts.

    `partyStart` must not go to the whole lobby.  The official client
    starts the run the moment it reads the frame -- `partyStart` calls
    `partyHooks.start(trip)`, which closes the stage picker and opens the
    run -- and it does NOT check that the reader is a member of the
    party first.  The only check the client makes (`L3`, the
    `blocked` hook) is about the Gearscore, the job level and the MVP
    of the stage, so a player who is not in the party passes it.

    So a `partyStart` broadcast to everybody drags every player in the
    lobby into the run of a party they are not part of: they are put
    into their own solo run ("No se puede conectar con el grupo:
    juegas solo.") while the party plays its own run.

    The trip frames that the lobby may see are the ones that are about
    the lobby: `partyCheck` (who is ready) and `partyCheckEnd` (the
    check expired).  The official capture has no `partyStart` at all,
    so there is nothing to copy here -- but the client code settles
    who may act on it.
    """
    for pid in list(party.members):
        player = lobby.players.get(pid)
        if player is None or player.ws is None or player.ws.closed:
            continue
        try:
            await player.ws.send_json({'t': 'partyStart', 'trip': trip})
        except Exception:
            pass


async def await_ready_check(lobby, party, trip, timeout=30):
    """Wait for every party member to ready up, then start or cancel the trip.

    This runs as a background task, never awaited inside the socket read loop:
    the leader's own connection must stay readable so its `partyReady` frame is
    processed.  Official frames (captured live from ro-survivors.com):

        in {"t":"partyCheck","trip":...,"ready":[<mid>,...]}
        in {"t":"partyStart","trip":...}          when everybody is ready
        in {"t":"partyCheckEnd","why":"timeout"}   when the check expires
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        await asyncio.sleep(0.25)
        ready = party.ready or []
        # A member that disconnects must not keep the check open forever.
        if len(ready) >= len(party.members) and party.members:
            break
        if not party.members:
            break
    ready = party.ready or []
    if party.members and len(ready) >= len(party.members):
        await broadcast_party_start(lobby, party, trip)
    else:
        await broadcast_all(lobby, {'t': 'partyCheckEnd', 'why': 'timeout'})


async def drop_member_if_gone(lobby, party, pid, delay=PARTY_OFFLINE_GRACE):
    """Remove a party member once neither connection is alive anymore.

    Called when the plaza connection dies and when the run connection dies.
    The member stays in the party for a grace period so the client can
    reopen the run connection after the plaza one (the official client does
    exactly that when a party trip starts).
    """
    await asyncio.sleep(delay)
    if party is None or pid not in party.members:
        return
    if pid in party.in_run:
        # The run connection is alive; the member is still present.
        return
    if lobby.find_player(pid) is not None:
        # The member is back in the plaza; the party is fine.
        return
    lobby.remove_from_party(party, pid)
    if party.members:
        await broadcast_party(lobby, party)
    else:
        await broadcast_all(lobby, {'t': 'party', 'p': None})
