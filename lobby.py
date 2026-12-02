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

  Server -> client
    {t:"welcome", id:<own id>, players:[<player>...], channel:<id>, gm?:bool}
    {t:"channels", c:[[<channel id>, <player count>], ...], me:<channel id>}
    {t:"join", p:<player>}
    {t:"leave", id:<player id>}
    {t:"moves", m:[[<id>, <x>, <y>, <f>], ...]}
    {t:"chat", ch, name, text, id, c, gm, links?}
    {t:"friends", list:[], asks:[]}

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
LOBBY_NAMES = [
    'Asgard', 'Midgard', 'Alfheim', 'Vanaheim', 'Jotunheim',
    'Nidavellir', 'Svartalfheim', 'Niflheim', 'Muspelheim',
]
PROTOCOL_VERSION = 16


class Player:
    __slots__ = ('id', 'name', 'look', 'x', 'y', 'f', 'channel', 'ws', 'guest', 'gm', 'last_seen')

    def __init__(self, pid, name, look, x=0, y=0, f=0, channel=1, ws=None, guest=False, gm=False):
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
