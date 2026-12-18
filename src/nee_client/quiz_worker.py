"""Wallet-side G06 authorization, durable signed commands and recovery."""
import queue
import threading
import time
import uuid

from PySide6.QtCore import QLockFile, QThread, Signal
from nee_core.protocol import CoreError, decode, digest, envelope, request_id, require, verify, write_json

from . import CORE_RELEASE
from .game_runtime import connect
from .package_runtime import journal
from .quiz_link import FEATURE, PATH, public_profile, quiz_action, quiz_state, read_quiz

REJECTED = frozenset((
    'APP_DISABLED', 'APP_ALREADY_ACTIVE', 'APP_SESSION_EXPIRED', 'BANK_FUNDS_INSUFFICIENT',
    'BANK_STOPPED', 'INSUFFICIENT_BALANCE', 'ACCOUNT_DAILY_REWARD_LIMIT', 'GAME_REWARD_LIMIT',
    'ACCOUNT_DAILY_SPEND_LIMIT', 'GAME_START_RESTRICTED', 'BACKUP_GAME_START_STOPPED',
    'QUIZ_NOT_CONFIGURED', 'QUIZ_NODE_UPDATE_REQUIRED', 'QUIZ_ROUND_CHANGED',
    'QUIZ_SUPER_LOCKED', 'QUIZ_GENRE_INVALID',
))


class QuizWorker(QThread):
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
        self.pending = journal('6', profile['chain_id'], wallet.account, environment)
        self.pin = self.pending.with_name('package.json')

    def action(self, kind, data):
        message = quiz_action(kind, data)
        try:
            self.inbox.put_nowait(message)
        except queue.Full:
            return

    def refresh(self, session):
        self.snapshot = read_quiz(session, self.profile, self.wallet.account)

    def emit_state(self, action, code='OK', reply=None):
        value = {'action': action, 'code': code, 'profile': public_profile(self.snapshot), 'reply': reply}
        self.state.emit({'quiz': quiz_state(value)})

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
                'app_id': '6', 'instance': self.instance, 'action': action, 'session_id': self.lease,
            }, retry=False)
            self.lease = '' if release else data['session_id']
        except Exception:
            self.lease = ''
            raise

    def clear_pending(self):
        self.pending.unlink(missing_ok=True)
        self.pin.unlink(missing_ok=True)

    def save_command(self, session, action, data):
        self.refresh(session)
        run = self.snapshot['round']
        if action == 'open':
            require(self.snapshot['enabled'], 'QUIZ_NOT_CONFIGURED')
            require(not run or run['phase'] == 'finished', 'QUIZ_ROUND_CHANGED')
            if not self.lease:
                self.presence(session)
            fields = {**data, 'previous_round': run['id'] if run else '', 'session_id': self.lease}
        else:
            require(run and run['phase'] == 'wheel', 'QUIZ_ROUND_CHANGED')
            fields = {'round_id': run['id'], 'sequence': run['spins'], 'proof': run['wheel_proof']}
        nonce = self.nonce(session) + 1
        chain, actor = self.profile['chain_id'], self.wallet.account
        body = {'type': 'quiz.' + action, 'chain_id': chain, 'release': CORE_RELEASE,
                'actor': actor, 'nonce': nonce, 'request_id': request_id(chain, actor, nonce),
                'expires_at': self.server_time(session) + 120, 'data': {'app_id': '6', **fields}}
        write_json(self.pin, {'hash': self.package_hash})
        try:
            write_json(self.pending, envelope(self.wallet.key, 'command', body))
        except Exception:
            if not self.pending.exists():
                self.pin.unlink(missing_ok=True)
            raise

    def resolve(self, session):
        require(self.pending.stat().st_size <= 8192, 'QUIZ_JOURNAL_INVALID')
        signed = decode(self.pending.read_bytes())
        body = signed['body']
        verify(self.wallet.public_key, 'command', body, signed['signature'])
        require(body['type'] in ('quiz.open', 'quiz.spin') and body['actor'] == self.wallet.account
                and body['chain_id'] == self.profile['chain_id'] and body['data']['app_id'] == '6',
                'QUIZ_JOURNAL_INVALID')
        action = body['type'].split('.')[1]
        endpoint = '/api/v1/requests/' + body['request_id']
        try:
            receipt = session.api('GET', endpoint, retry=False)
        except CoreError as error:
            if error.code != 'REQUEST_NOT_FOUND':
                raise
            require(self.nonce(session) < body['nonce'], 'QUIZ_RESULT_UNKNOWN')
            if self.server_time(session) >= body['expires_at']:
                self.clear_pending()
                raise CoreError('QUIZ_EXPIRED_UNUSED')
            require(body['release'] == CORE_RELEASE, 'QUIZ_RESULT_UNKNOWN')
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
            return action, False
        require(receipt.get('actor') == self.wallet.account and receipt.get('request_id') == body['request_id']
                and receipt.get('command_hash') == digest(signed), 'COMMAND_RECEIPT_INVALID')
        if receipt.get('status') != 'COMMITTED':
            return action, False
        self.refresh(session)
        run = self.snapshot['round']
        expected = body['request_id'] if action == 'open' else body['data']['round_id']
        require(run is not None and run['id'] == expected, 'QUIZ_RESULT_UNKNOWN')
        self.clear_pending()
        return action, True

    def request(self, session, kind, data):
        run = (self.snapshot or {}).get('round')
        require(run and run['phase'] in ('playing', 'wheel', 'finished'), 'QUIZ_ROUND_CHANGED')
        value = {'round_id': run['id'], 'kind': kind, 'position': data.get('position', 0),
                 'choice': data.get('choice')}
        return session.api('POST', PATH, value, retry=False)

    def run(self):
        session = None
        locked = False
        action = 'status'
        deadline = time.monotonic() + 20 if self.close_only else None
        try:
            self.pending.parent.mkdir(parents=True, exist_ok=True)
            lock = QLockFile(str(self.pending.with_name('worker.lock')))
            lock.setStaleLockTime(0)
            locked = lock.tryLock(0)
            require(locked, 'APP_ALREADY_ACTIVE')
            next_poll = next_lease = next_network = 0
            while not self.stop.is_set() and (deadline is None or time.monotonic() < deadline):
                if session is None:
                    try:
                        session = connect(self.environment, self.profile, self.wallet, self.stop)
                    except CoreError as error:
                        if self.close_only or not getattr(error, 'retryable', False):
                            raise
                        self.emit_state('status', error.code)
                        self.state.emit({'state': 'error', 'code': error.code})
                        self.stop.wait(max(3, getattr(error, 'wait', 0)))
                        continue
                    require(session.info.get('client_features', {}).get(FEATURE) is True, 'QUIZ_NOT_CONFIGURED')
                try:
                    action, data = self.inbox.get(timeout=.2)
                except queue.Empty:
                    action, data = 'status', {}
                now = time.monotonic()
                try:
                    if self.pending.exists():
                        require(self.pending.stat().st_size <= 8192, 'QUIZ_JOURNAL_INVALID')
                        action = decode(self.pending.read_bytes())['body']['type'].split('.')[1]
                        if now >= next_poll:
                            action, finished = self.resolve(session)
                            self.emit_state(action, 'COMMITTED' if finished else 'QUIZ_PENDING')
                            next_poll = now + .6
                    elif self.close_only:
                        break
                    elif action in ('open', 'spin'):
                        self.save_command(session, action, data)
                        self.emit_state(action, 'QUIZ_PENDING')
                        next_poll = 0
                    elif action != 'status':
                        reply = self.request(session, action, data)
                        if action == 'leave':
                            self.refresh(session)
                            reply = None
                        self.emit_state(action, reply=reply)
                        next_poll = now + 1
                    elif now >= next_poll:
                        self.refresh(session)
                        self.emit_state('status')
                        next_poll = now + 1
                    if not self.close_only and self.lease and now >= next_lease:
                        self.presence(session)
                        next_lease = now + 15
                    if now >= next_network:
                        from .blank_runtime import status
                        next_network = now + 25
                        self.state.emit({'state': 'active', 'network': status(session, self.profile, self.wallet)})
                except Exception as error:
                    self.emit_state(action, 'QUIZ_PENDING' if self.pending.exists() else getattr(error, 'code', 'NETWORK_ERROR'))
                    next_poll = now + 1
        except Exception as error:
            code = getattr(error, 'code', 'NETWORK_ERROR')
            self.emit_state(action, code)
            self.state.emit({'state': 'error', 'code': code})
        finally:
            if session:
                if not self.pending.exists() and self.snapshot and self.snapshot.get('round'):
                    run = self.snapshot['round']
                    if run['phase'] != 'finished' and self.stop.is_set():
                        try:
                            self.request(session, 'leave', {})
                        except Exception:
                            pass
                if self.lease:
                    try:
                        self.presence(session, release=True)
                    except Exception:
                        pass
                session.close()
            if locked:
                lock.unlock()
            self.result_state = 'return_pending' if self.pending.exists() else 'closed'
            self.state.emit({'state': self.result_state})
