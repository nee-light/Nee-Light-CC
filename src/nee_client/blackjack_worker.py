"""Only this wallet-side broker can request a G05 deposit or submit a move."""

import queue
import threading
import time
import uuid

from PySide6.QtCore import QLockFile, QThread, Signal
from nee_core.protocol import CoreError, decode, digest, envelope, request_id, require, verify, write_json

from . import CORE_RELEASE
from .blackjack_link import ACTION, FEATURE, blackjack_action, blackjack_state, read_blackjack
from .game_runtime import connect
from .package_runtime import journal

REJECTED = frozenset((
    'APP_DISABLED', 'APP_SESSION_FULL', 'APP_SESSION_EXPIRED', 'BANK_FUNDS_INSUFFICIENT',
    'BANK_STOPPED', 'INSUFFICIENT_BALANCE', 'ACCOUNT_DAILY_REWARD_LIMIT',
    'ACCOUNT_DAILY_SPEND_LIMIT', 'GAME_START_RESTRICTED', 'BACKUP_GAME_START_STOPPED',
    'BLACKJACK_NOT_CONFIGURED', 'BLACKJACK_ROUND_ACTIVE', 'BLACKJACK_ROUND_CHANGED',
    'BLACKJACK_COOLDOWN',
))


class BlackjackWorker(QThread):
    state = Signal(dict)

    def __init__(self, environment, profile, wallet, parent=None, *, package_hash, close_only=False):
        super().__init__(parent)
        self.environment, self.profile, self.wallet = environment, dict(profile), wallet
        self.package_hash, self.close_only = package_hash, close_only
        self.stop = threading.Event()
        self.inbox = queue.Queue(maxsize=1)
        self.instance = uuid.uuid4().hex
        self.lease = ''
        self.snapshot = None
        self.result_state = None
        self.pending = journal('5', profile['chain_id'], wallet.account, environment)
        self.pin = self.pending.with_name('package.json')

    def action(self, action, data):
        try:
            self.inbox.put_nowait(blackjack_action(action, data)[0])
        except queue.Full:
            pass

    def emit_state(self, action, code='OK'):
        value = blackjack_state({'action': action, 'code': code, 'profile': self.snapshot})
        self.state.emit({'blackjack': value})

    def refresh(self, session):
        self.snapshot = read_blackjack(session, self.profile, self.wallet.account)
        return self.snapshot

    def nonce(self, session):
        return session.api('GET', '/api/v1/accounts/' + self.wallet.account, retry=False)['nonce']

    def server_time(self, session):
        return session.api('GET', '/api/v1/status', retry=False)['timestamp']

    def presence(self, session, *, release=False):
        if release and not self.lease:
            return
        action = 'release' if release else 'renew' if self.lease else 'acquire'
        try:
            data = session.api('POST', '/api/v1/client/app-session', {
                'app_id': '5', 'instance': self.instance, 'action': action, 'session_id': self.lease,
            }, retry=False)
            self.lease = '' if release else data['session_id']
        except CoreError:
            self.lease = ''
            raise

    def clear_pending(self):
        self.pending.unlink(missing_ok=True)
        self.pin.unlink(missing_ok=True)

    def resolve(self, session):
        require(self.pending.stat().st_size <= 8192, 'BLACKJACK_JOURNAL_INVALID')
        signed = decode(self.pending.read_bytes())
        body = signed['body']
        verify(self.wallet.public_key, 'command', body, signed['signature'])
        require(body['type'] == 'blackjack.open' and body['actor'] == self.wallet.account
                and body['chain_id'] == self.profile['chain_id'] and body['data']['app_id'] == '5',
                'BLACKJACK_JOURNAL_INVALID')
        endpoint = '/api/v1/requests/' + body['request_id']
        try:
            receipt = session.api('GET', endpoint, retry=False)
        except CoreError as error:
            if error.code != 'REQUEST_NOT_FOUND':
                raise
            require(self.nonce(session) < body['nonce'], 'BLACKJACK_RESULT_UNKNOWN')
            if self.server_time(session) >= body['expires_at']:
                self.clear_pending()
                raise CoreError('BLACKJACK_EXPIRED_UNUSED')
            require(body['release'] == CORE_RELEASE, 'BLACKJACK_RESULT_UNKNOWN')
            try:
                session.api('POST', '/api/v1/commands', signed, retry=False)
            except CoreError as rejected:
                if rejected.code in REJECTED:
                    try:
                        session.api('GET', endpoint, retry=False)
                    except CoreError as absent:
                        if absent.code == 'REQUEST_NOT_FOUND' and self.nonce(session) < body['nonce']:
                            self.clear_pending()
                raise
            return False
        require(receipt.get('actor') == self.wallet.account and receipt.get('request_id') == body['request_id']
                and receipt.get('command_hash') == digest(signed), 'COMMAND_RECEIPT_INVALID')
        if receipt.get('status') != 'COMMITTED':
            return False
        hand = self.refresh(session)['round']
        require(hand is not None and hand['id'] == body['request_id'], 'BLACKJACK_RESULT_UNKNOWN')
        self.clear_pending()
        return True

    def open(self, session):
        profile = self.refresh(session)
        hand = profile['round']
        require(profile['enabled'], 'APP_DISABLED')
        require(hand is None or hand['phase'] == 'finished', 'BLACKJACK_ROUND_ACTIVE')
        require(profile['earned'] < 2100, 'ACCOUNT_DAILY_REWARD_LIMIT')
        require(not profile['retry_ms'], 'BLACKJACK_COOLDOWN')
        self.presence(session)
        nonce = self.nonce(session) + 1
        chain, actor = self.profile['chain_id'], self.wallet.account
        body = {'type': 'blackjack.open', 'chain_id': chain, 'release': CORE_RELEASE, 'actor': actor,
                'nonce': nonce, 'request_id': request_id(chain, actor, nonce),
                'expires_at': self.server_time(session) + 120,
                'data': {'app_id': '5', 'previous_round': hand['id'] if hand else '',
                         'session_id': self.lease}}
        write_json(self.pin, {'hash': self.package_hash})
        try:
            write_json(self.pending, envelope(self.wallet.key, 'command', body))
        except Exception:
            if not self.pending.exists():
                self.pin.unlink(missing_ok=True)
            raise

    def move(self, session, action):
        hand = (self.snapshot or {}).get('round')
        require(hand and hand['phase'] == 'player', 'BLACKJACK_ROUND_CHANGED')
        session.api('POST', ACTION, {'action': action, 'round_id': hand['id'],
                                    'sequence': hand['sequence']}, retry=False)
        self.refresh(session)

    def run(self):
        session = None
        locked = False
        action = 'status'
        recovery_deadline = time.monotonic() + 20 if self.close_only else None
        try:
            self.pending.parent.mkdir(parents=True, exist_ok=True)
            lock = QLockFile(str(self.pending.with_name('worker.lock')))
            lock.setStaleLockTime(0)
            locked = lock.tryLock(0)
            require(locked, 'APP_ALREADY_ACTIVE')
            session = connect(self.environment, self.profile, self.wallet, self.stop)
            require(session.info.get('client_features', {}).get(FEATURE) is True, 'BLACKJACK_NOT_CONFIGURED')
            next_network = next_presence = next_poll = 0
            while not self.stop.is_set():
                if recovery_deadline is not None and time.monotonic() >= recovery_deadline:
                    break
                try:
                    action = self.inbox.get(timeout=.2)
                except queue.Empty:
                    action = 'status'
                now = time.monotonic()
                try:
                    if self.pending.exists():
                        if now >= next_poll:
                            confirmed = self.resolve(session)
                            self.emit_state('open', 'COMMITTED' if confirmed else 'BLACKJACK_PENDING')
                            next_poll = now + 2
                            if confirmed:
                                next_network = 0
                    elif self.close_only:
                        break
                    elif action == 'open':
                        self.open(session)
                        self.emit_state('open', 'BLACKJACK_PENDING')
                        next_poll = 0
                    elif action in ('hit', 'stand'):
                        self.move(session, action)
                        self.emit_state(action)
                        next_poll = now + 2
                    elif now >= next_poll:
                        self.refresh(session)
                        self.emit_state('status')
                        phase = (self.snapshot.get('round') or {}).get('phase')
                        next_poll = now + (2 if phase in ('player', 'settling') else 10)
                    if not self.close_only and now >= next_presence:
                        next_presence = now + 15
                        self.presence(session)
                    if now >= next_network:
                        from .blank_runtime import status
                        next_network = now + 25
                        self.state.emit({'state': 'active', 'network': status(session, self.profile, self.wallet)})
                except Exception as error:
                    code = 'BLACKJACK_PENDING' if self.pending.exists() else getattr(error, 'code', 'NETWORK_ERROR')
                    self.emit_state(action, code)
                    next_poll = now + 2
                    if self.close_only and not self.pending.exists():
                        break
        except Exception as error:
            self.emit_state(action, getattr(error, 'code', 'NETWORK_ERROR'))
        finally:
            if session:
                try:
                    self.presence(session, release=True)
                except Exception:
                    pass
                session.close()
            if locked:
                lock.unlock()
            self.result_state = 'return_pending' if self.pending.exists() else 'closed'
            self.state.emit({'state': self.result_state})
