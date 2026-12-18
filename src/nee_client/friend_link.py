"""Wallet-side transport for G04 rooms. Only a host's explicit start can sign."""
import queue
import re
import secrets
import threading
import time

from nee_core.protocol import envelope, exact, request_id, require

from . import CORE_RELEASE

ROOM_API = '/api/v1/client/sanma-rooms'
ROOM_ID = re.compile(r'[0-9a-f]{32}')
ITEM_ID = re.compile(r'[a-z_]+\.[a-z_]+')
ROOM_ACTIONS = {
    'watch': (), 'unwatch': (), 'join': ('number', 'items'), 'chat': ('room_id', 'text'),
    'start': ('room_id', 'cpu'), 'leave': ('room_id',), 'next': ('room_id', 'decision'),
    'move': ('room_id', 'decision', 'index', 'riichi'),
}
ITEM_CATEGORIES = ('mat', 'tiles', 'riichi_stick', 'character')


def friend_action(action, value):
    require(type(action) is str and action in ROOM_ACTIONS and type(value) is dict, 'GAME_HOST_MESSAGE')
    if action == 'watch' and value:
        exact(value, ('catalog',))
        require(type(value['catalog']) is int and value['catalog'] == 2, 'GAME_HOST_MESSAGE')
    else:
        exact(value, ROOM_ACTIONS[action])
    if 'room_id' in value:
        require(type(value['room_id']) is str and ROOM_ID.fullmatch(value['room_id']), 'GAME_HOST_MESSAGE')
    if action == 'join':
        require(type(value['number']) is int and 1 <= value['number'] <= 5
                and type(value['items']) is dict, 'GAME_HOST_MESSAGE')
        exact(value['items'], ITEM_CATEGORIES)
        require(all(type(item) is str and len(item) <= 40 and ITEM_ID.fullmatch(item)
                    for item in value['items'].values()), 'GAME_HOST_MESSAGE')
    if 'decision' in value:
        require(type(value['decision']) is int and 1 <= value['decision'] <= 10_000, 'GAME_HOST_MESSAGE')
    if action == 'move':
        require(type(value['index']) is int and 0 <= value['index'] < 126
                and type(value['riichi']) is bool, 'GAME_HOST_MESSAGE')
    if action == 'start':
        require(type(value['cpu']) is bool, 'GAME_HOST_MESSAGE')
    if action == 'chat':
        require(type(value['text']) is str and 0 < len(value['text']) <= 220, 'GAME_HOST_MESSAGE')
    return action, value


class FriendLink:
    def __init__(self, profile, wallet, publish):
        self.profile = profile
        self.wallet = wallet
        self.publish = publish
        self.instance = secrets.token_hex(16)
        self.watching = threading.Event()
        self.jobs = queue.Queue(8)
        self.next_poll = 0
        self.room = None
        self.catalog = 1
        self.server_catalog = 1

    def enqueue(self, kind, value):
        kind, value = friend_action(kind, value)
        if kind == 'watch':
            self.catalog = value.get('catalog', 1)
            self.next_poll = 0
            self.watching.set()
        elif kind == 'unwatch':
            self.watching.clear()
        else:
            try:
                self.jobs.put_nowait((kind, value))
            except queue.Full:
                self.publish({'friend': {'code': 'FRIEND_REQUEST_BUSY'}})

    def call(self, session, action, value):
        request = {'instance': self.instance, 'action': action, 'value': value}
        if min(self.catalog, self.server_catalog) == 2:
            request['catalog'] = 2
        return session.api('POST', ROOM_API, request, retry=True)

    def authorize_start(self, session, value):
        body = self.call(session, 'prepare', value)
        exact(body, ('actor', 'chain_id', 'release', 'nonce', 'request_id', 'expires_at', 'type', 'data'))
        roster = body['data']
        exact(roster, ('app_id', 'room_id', 'table', 'people', 'casts', 'seed_commit'))
        people = roster['people']
        require(body['type'] == 'friend.open' and body['actor'] == self.wallet.account
                and body['chain_id'] == self.profile['chain_id'] and body['release'] == CORE_RELEASE
                and type(body['nonce']) is int and body['nonce'] > 0
                and body['request_id'] == request_id(body['chain_id'], self.wallet.account, body['nonce'])
                and type(body['expires_at']) is int and roster['app_id'] == '4'
                and roster['room_id'] == value['room_id'] and type(people) is list and people
                and people[0] == self.wallet.account and 1 <= len(people) <= 3
                and (len(people) < 3 if value['cpu'] else len(people) == 3), 'GAME_DATA_INVALID')
        return self.call(session, 'start', {**value, 'command': envelope(self.wallet.key, 'command', body)})

    def tick(self, session):
        try:
            action, value = self.jobs.get_nowait()
        except queue.Empty:
            if not self.watching.is_set() or time.monotonic() < self.next_poll:
                return
            action, value = 'status', {}
        try:
            state = self.authorize_start(session, value) if action == 'start' else self.call(session, action, value)
            exact(state, ('tables', 'room', 'match'))
            require(type(state['tables']) is list and len(state['tables']) == 5, 'GAME_DATA_INVALID')
            self.room = state['room']
            self.publish({'friend': {'code': 'OK', **state}})
            self.next_poll = time.monotonic() + (.85 if state['match'] else 1.2)
        except Exception as error:
            code = getattr(error, 'code', 'NETWORK_ERROR')
            if type(code) is not str or not re.fullmatch(r'[A-Z0-9_]{1,64}', code):
                code = 'NETWORK_ERROR'
            self.publish({'friend': {'code': code}})
            self.next_poll = time.monotonic() + 1.0

    def close(self, session):
        if self.room and self.room['status'] != 'opening':
            try:
                self.call(session, 'leave', {'room_id': self.room['id']})
            except Exception:
                pass  # The service's heartbeat timeout handles an unavailable connection.
