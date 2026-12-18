"""Wallet-side bridge for the fixed story challenge operations."""

import queue
import threading
import time

from PySide6.QtCore import QLockFile, QThread, Signal
from nee_core.protocol import (
    CoreError, check_envelope, decode, digest, envelope, request_id, require, verify, write_json,
)

from . import CORE_RELEASE
from .blank_runtime import status
from .game_ipc import story_action, story_state
from .game_runtime import connect
from .friend_link import FriendLink
from .package_runtime import journal

PROFILE = '/api/v1/story/4/profile'
REJECTED = {
    'APP_DISABLED', 'ACCOUNT_DAILY_SPEND_LIMIT', 'INSUFFICIENT_BALANCE',
    'GAME_START_RESTRICTED', 'BACKUP_GAME_START_STOPPED', 'BACKUP_MAINTENANCE',
    'BANK_STOPPED', 'STORY_RUN_ACTIVE', 'STORY_RUN_CHANGED', 'STORY_TRACE_INVALID',
    'STORY_NOT_CONFIGURED', 'STORY_NEEDS_DECIMALS', 'PAIR_DAILY_LIMIT_EXCEEDED',
    'STORY_RULES_UNSUPPORTED',
}

def read_story_profile(session, profile, account):
    proof = session.api('GET', PROFILE, retry=False)
    signed = check_envelope(profile['core_public_key'], 'story-profile', proof)
    require(signed['chain_id'] == profile['chain_id'] and signed['account'] == account, 'WRONG_CHAIN')
    data = signed['data']
    require(type(data) is dict and data.get('app_id') == '4', 'GAME_DATA_INVALID')
    return data

class StoryWorker(QThread):
    state = Signal(dict)

    def __init__(self, environment, profile, wallet, parent=None, *, package_hash=None, close_only=False):
        super().__init__(parent)
        require(environment in ('test', 'production'), 'STORY_TEST_ONLY')
        self.environment, self.profile, self.wallet = environment, dict(profile), wallet
        self.stop = threading.Event()
        self.actions = queue.Queue(maxsize=1)
        self.pending = journal('4', profile['chain_id'], wallet.account, environment)
        self.pin = self.pending.with_name('package.json')
        self.package_hash = package_hash
        self.close_only = close_only
        self.result_state = None
        self.scope = self.pending.parent.name
        self.friend = FriendLink(self.profile, wallet, self.state.emit)

    def action(self, kind, value):
        try:
            self.actions.put_nowait(story_action(kind, value))
        except queue.Full:
            pass

    def read_profile(self, session):
        data = read_story_profile(session, self.profile, self.wallet.account)
        rules = data.get('rules', 1)
        self.friend.server_catalog = 2 if type(rules) is int and rules >= 4 else 1
        return data

    def publish(self, action, code, profile=None):
        value = {'action': action, 'code': code, 'scope': self.scope, 'profile': None}
        if profile is not None:
            view = {key: profile[key] for key in ('owned', 'version', 'cleared', 'enabled')}
            original = profile['run']
            view['run'] = None if original is None else {
                key: original[key] for key in ('seed', 'chapter', 'retry', 'sequence', 'status', 'last')
            }
            if original is not None and 'rules' in original:
                view['run']['rules'] = original['rules']
            value['profile'] = view
        self.state.emit({'story': story_state(value)})

    def original(self):
        require(self.pending.stat().st_size <= 16384, 'STORY_JOURNAL_INVALID')
        signed = decode(self.pending.read_bytes())
        body = signed['body']
        require(body['type'] in ('story.open', 'story.result') and body['data']['app_id'] == '4'
                and body['chain_id'] == self.profile['chain_id'] and body['actor'] == self.wallet.account,
                'STORY_JOURNAL_INVALID')
        verify(self.wallet.public_key, 'command', body, signed['signature'])
        return signed

    def drop(self):
        self.pending.unlink(missing_ok=True)
        self.pin.unlink(missing_ok=True)

    def resolve(self, session):
        signed = self.original()
        body = signed['body']
        action = body['type'].split('.')[1]
        endpoint = '/api/v1/requests/' + body['request_id']
        account_path = '/api/v1/accounts/' + self.wallet.account
        limit, posted = time.monotonic() + 18, False
        while True:
            try:
                receipt = session.api('GET', endpoint, retry=False)
            except CoreError as error:
                if error.code not in ('REQUEST_NOT_FOUND', 'HISTORY_NOT_RETAINED'):
                    raise
                account = session.api('GET', account_path, retry=False)
                if account['nonce'] >= body['nonce']:
                    # A pruned receipt can be recovered only from the exact last
                    # committed request ID attested by the server (if still current).
                    profile = self.read_profile(session)
                    run = profile['run']
                    if run and body['request_id'] in (run['id'], run.get('last_request')):
                        self.drop()
                        return action, profile
                    raise CoreError('STORY_RESULT_UNKNOWN')
                if session.api('GET', '/api/v1/status', retry=False)['timestamp'] > body['expires_at']:
                    self.drop()
                    raise CoreError('STORY_EXPIRED_UNUSED')
                require(body['release'] == CORE_RELEASE, 'STORY_RESULT_UNKNOWN')
                if not posted:
                    posted = True
                    try:
                        session.api('POST', '/api/v1/commands', signed, retry=False)
                    except CoreError as rejected:
                        if rejected.code in REJECTED:
                            try:
                                session.api('GET', endpoint, retry=False)
                            except CoreError as absent:
                                if absent.code == 'REQUEST_NOT_FOUND' and session.api(
                                        'GET', account_path, retry=False)['nonce'] < body['nonce']:
                                    self.drop()
                        raise
            else:
                require(receipt.get('actor') == self.wallet.account and receipt.get('request_id') == body['request_id']
                        and receipt.get('command_hash') == digest(signed), 'COMMAND_RECEIPT_INVALID')
                if receipt.get('status') == 'COMMITTED':
                    profile = self.read_profile(session)
                    run = profile['run']
                    if action == 'open':
                        require(run and run['id'] == body['request_id'], 'STORY_RUN_CHANGED')
                    else:
                        require(run and run['id'] == body['data']['run_id']
                                and run['sequence'] >= body['data']['sequence'] + 1, 'STORY_RUN_CHANGED')
                    self.drop()
                    return action, profile
            require(time.monotonic() < limit, 'STORY_PENDING')
            time.sleep(.35)

    def submit(self, session, action, value):
        require(not self.pending.exists(), 'STORY_PENDING')
        profile = self.read_profile(session)
        run = profile['run']
        if action == 'open':
            if run and run['status'] == 'playing':
                require(run.get('rules', 1) <= value.get('rules', 1), 'STORY_RULES_UNSUPPORTED')
                return action, profile
            require(profile['enabled'], 'STORY_NOT_CONFIGURED')
            require(value.get('rules', 1) <= profile.get('rules', 1), 'STORY_RULES_UNSUPPORTED')
            data = {'app_id': '4', 'previous_run': run['id'] if run else '', **value}
        else:
            require(run and run['status'] == 'playing' and run['sequence'] == value['sequence'],
                    'STORY_RUN_CHANGED')
            data = {'app_id': '4', 'run_id': run['id'], **value}
        now = session.api('GET', '/api/v1/status', retry=False)['timestamp']
        nonce = session.api('GET', '/api/v1/accounts/' + self.wallet.account, retry=False)['nonce'] + 1
        body = {'chain_id': self.profile['chain_id'], 'release': CORE_RELEASE, 'actor': self.wallet.account,
                'nonce': nonce, 'request_id': request_id(self.profile['chain_id'], self.wallet.account, nonce),
                'expires_at': now + 3600, 'type': 'story.' + action, 'data': data}
        require(self.package_hash, 'GAME_PACKAGE_INVALID')
        write_json(self.pin, {'hash': self.package_hash})
        try:
            write_json(self.pending, envelope(self.wallet.key, 'command', body))
        except Exception:
            if not self.pending.exists():
                self.pin.unlink(missing_ok=True)
            raise
        return self.resolve(session)

    def run(self):
        session = None
        lock = None
        locked = False
        try:
            self.pending.parent.mkdir(parents=True, exist_ok=True)
            lock = QLockFile(str(self.pending.with_name('worker.lock')))
            lock.setStaleLockTime(0)
            locked = lock.tryLock(0)
            require(locked, 'APP_ALREADY_ACTIVE')
            while not self.stop.is_set():
                if session is None:
                    try:
                        session = connect(self.environment, self.profile, self.wallet, self.stop)
                    except Exception as error:
                        self.publish('status', 'STORY_PENDING' if self.pending.exists()
                                     else getattr(error, 'code', 'NETWORK_ERROR'))
                        if self.close_only or self.stop.wait(3):
                            break
                        continue
                if not self.pending.exists():
                    self.pin.unlink(missing_ok=True)
                try:
                    action, profile = (self.resolve(session) if self.pending.exists()
                                       else ('status', self.read_profile(session)))
                    self.publish(action, 'OK', profile)
                except Exception as error:
                    self.publish('status', 'STORY_PENDING' if self.pending.exists()
                                 else getattr(error, 'code', 'NETWORK_ERROR'))
                break
            next_poll = 0
            while session is not None and not self.close_only and not self.stop.is_set():
                try:
                    action, value = self.actions.get(timeout=.2)
                except queue.Empty:
                    self.friend.tick(session)
                    if time.monotonic() >= next_poll:
                        try:
                            self.state.emit({'state': 'active', 'network': status(session, self.profile, self.wallet)})
                        except CoreError as error:
                            self.state.emit({'state': 'error', 'code': error.code})
                        next_poll = time.monotonic() + 30
                    continue
                try:
                    if action == 'resume' and not self.pending.exists():
                        actual, profile = 'open', self.read_profile(session)
                        require(profile['run'] and profile['run']['status'] == 'playing', 'STORY_RUN_CHANGED')
                    elif self.pending.exists():
                        actual, profile = self.resolve(session)
                    elif action in ('status', 'recover'):
                        actual, profile = 'status', self.read_profile(session)
                    else:
                        actual, profile = self.submit(session, action, value)
                    self.publish(actual, 'OK', profile)
                except Exception as error:
                    self.publish('open' if action == 'resume' else action,
                                 'STORY_PENDING' if self.pending.exists()
                                 else getattr(error, 'code', 'NETWORK_ERROR'))
        except Exception as error:
            self.publish('status', 'STORY_PENDING' if self.pending.exists()
                         else getattr(error, 'code', 'NETWORK_ERROR'))
            if not self.close_only:
                self.stop.wait()
        finally:
            if session:
                if not self.close_only:
                    self.friend.close(session)
                session.close()
            if locked:
                lock.unlock()
            if self.stop.is_set() or self.close_only:
                self.result_state = 'return_pending' if locked and self.pending.exists() else 'closed'
