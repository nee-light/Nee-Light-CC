"""Wallet-process broker for fixed main-chain arcade operations."""
import queue
import re
import threading
import time
import uuid

from PySide6.QtCore import QLockFile, QThread, Signal
from nee_core.protocol import CoreError, decode, digest, envelope, request_id, require, verify, write_json

from . import CORE_RELEASE
from .blank_runtime import status
from .game_ipc import arcade_action, arcade_state
from .game_runtime import connect
from .package_runtime import journal

PROFILE='/api/v1/arcade/3/profile'
DEFINITIVE={'ARCADE_TRACE_INVALID','ARCADE_TRACE_TOO_EARLY','ARCADE_OUTCOME_INVALID','ARCADE_RUN_CHANGED',
            'ARCADE_NOT_CONFIGURED','ARCADE_RULES_UPDATE_REQUIRED','ARCADE_TEST_ONLY','GAME_REWARD_LIMIT','ACCOUNT_DAILY_SPEND_LIMIT',
            'ACCOUNT_DAILY_REWARD_LIMIT','BANK_FUNDS_INSUFFICIENT','BANK_STOPPED','APP_DISABLED',
            'GAME_START_RESTRICTED','BACKUP_GAME_START_STOPPED','INSUFFICIENT_BALANCE'}


class ArcadeWorker(QThread):
    state=Signal(dict)

    def __init__(self, environment, profile, wallet, parent=None, *, close_only=False, package_hash=None):
        super().__init__(parent)
        require(environment in ('test', 'production'),'ARCADE_TEST_ONLY')
        self.environment, self.profile, self.wallet = environment, dict(profile), wallet
        self.stop=threading.Event()
        self.actions=queue.Queue(maxsize=1)
        self.close_only=close_only
        self.package_hash=package_hash
        self.result_state=None
        self.instance=uuid.uuid4().hex
        self.lease=None
        self.opened=False
        self.cleared=False
        self.clear_checked=False
        self.pending=journal('3', self.profile['chain_id'], wallet.account, environment)
        self.pin=self.pending.with_name('package.json')

    def action(self, kind, value):
        try:self.actions.put_nowait(arcade_action(kind,value))
        except queue.Full:pass

    def read_profile(self, session):
        data=session.api('GET',PROFILE,retry=False)
        require(data.get('app_id')=='3' and type(data.get('enabled')) is bool
                and type(data.get('supported')) is bool, 'GAME_DATA_INVALID')
        run=data.get('run')
        if run is not None:
            require(type(run) is dict and type(run.get('id')) is str
                    and re.fullmatch('[0-9a-f]{32,64}',run['id']), 'GAME_DATA_INVALID')
            if run.get('status')=='finished' or type(run.get('cycle')) is int and run['cycle']>1:
                self.cleared=True
        if not self.cleared and not self.clear_checked:
            self.lookup_clear(session)
        return data

    def lookup_clear(self, session):
        # G03 earns rewards only on a verified arcade.finish. Lifetime totals
        # survive both replacement of the current run and history pruning.
        try:
            account=self.wallet.account
            totals=session.api('GET','/api/v1/client/app-totals?namespace=app&app_id=3&limit=1&address='+account,
                               retry=False)
            items=totals.get('items')
            require(totals.get('chain_id')==self.profile['chain_id']
                    and type(items) is list and len(items)<=1, 'GAME_DATA_INVALID')
            if items:
                row=items[0]
                require(type(row) is dict and row.get('account')==account
                        and row.get('app_id')=='3' and row.get('namespace')=='app'
                        and type(row.get('earned')) is str and re.fullmatch(r'[0-9]{1,77}',row['earned']),
                        'GAME_DATA_INVALID')
                self.cleared=int(row['earned'])>0
        except (CoreError, AttributeError):
            return
        self.clear_checked=True

    def emit_profile(self, action, code, data=None):
        run=(data or {}).get('run')
        public_run = None
        if run:
            public_run = {key: run[key] for key in ('seed','cycle','sequence','saved','retry','status','cleared_score')}
            if 'rules_version' in run:
                public_run['rules_version'] = run['rules_version']
        value=arcade_state({'action':action,'code':code,'enabled':bool(data and data['enabled'] and data['supported']),
                            'best':(data or {}).get('best_score',0), 'run':public_run, 'cleared':self.cleared})
        self.state.emit({'arcade':value})

    def original(self):
        require(self.pending.stat().st_size<=32768,'ARCADE_JOURNAL_INVALID')
        signed=decode(self.pending.read_bytes());body=signed['body']
        require(body['type'] in ('arcade.open','arcade.retry','arcade.finish','arcade.close')
                and body['chain_id']==self.profile['chain_id'] and body['actor']==self.wallet.account
                and body['data']['app_id']=='3','ARCADE_JOURNAL_INVALID')
        verify(self.wallet.public_key,'command',body,signed['signature'])
        return signed

    def resolve(self, session):
        signed=self.original();body=signed['body']
        endpoint='/api/v1/requests/'+body['request_id']
        limit=time.monotonic()+18
        posted=False
        while True:
            try:
                receipt=session.api('GET',endpoint,retry=False)
            except CoreError as error:
                if error.code not in ('REQUEST_NOT_FOUND','HISTORY_NOT_RETAINED'):raise
                account=session.api('GET','/api/v1/accounts/'+self.wallet.account,retry=False)
                require(account['nonce']<body['nonce'],'ARCADE_RESULT_UNKNOWN')
                now=session.api('GET','/api/v1/status',retry=False)['timestamp']
                if now>body['expires_at']:
                    self.pending.unlink()
                    self.pin.unlink(missing_ok=True)
                    raise CoreError('ARCADE_EXPIRED_UNUSED')
                require(body['release']==CORE_RELEASE,'ARCADE_RESULT_UNKNOWN')
                if not posted:
                    posted=True
                    try:session.api('POST','/api/v1/commands',signed,retry=False)
                    except CoreError as rejected:
                        if rejected.code in DEFINITIVE:
                            try:session.api('GET',endpoint,retry=False)
                            except CoreError as absent:
                                if absent.code=='REQUEST_NOT_FOUND':
                                    account=session.api('GET','/api/v1/accounts/'+self.wallet.account,retry=False)
                                    if account['nonce']<body['nonce']:
                                        self.pending.unlink()
                                        self.pin.unlink(missing_ok=True)
                        raise
            else:
                require(receipt.get('actor')==self.wallet.account and receipt.get('request_id')==body['request_id']
                        and receipt.get('command_hash')==digest(signed),'COMMAND_RECEIPT_INVALID')
                if receipt.get('status')=='COMMITTED':
                    profile=self.read_profile(session)
                    run=profile['run']
                    if body['type']=='arcade.open':
                        require(run and run['id']==body['request_id']
                                and run.get('rules_version',1)==body['data'].get('rules_version',1),
                                'ARCADE_RESULT_UNKNOWN')
                    else:
                        require(run and run['id']==body['data']['run_id'] and
                                run['sequence']>=body['data']['sequence']+1,'ARCADE_RESULT_UNKNOWN')
                    self.pending.unlink()
                    self.pin.unlink(missing_ok=True)
                    return body['type'].split('.')[1],profile
            require(time.monotonic()<limit,'ARCADE_PENDING')
            time.sleep(.35)

    def submit(self, session, action, data):
        require(not self.pending.exists(),'ARCADE_PENDING')
        profile=self.read_profile(session);run=profile['run']
        if action=='open':
            require(profile['enabled'] and not self.opened,'GAME_ACTION_NOT_ALLOWED')
            payload={'app_id':'3','previous_run':run['id'] if run else ''}
            if 'rules_version' in data:
                require(profile.get('rules_version')==data['rules_version'],'ARCADE_RULES_UPDATE_REQUIRED')
                payload['rules_version']=data['rules_version']
        else:
            require(self.opened and run and run['id']==self.opened and run['status']=='playing',
                    'ARCADE_RUN_CHANGED')
            payload={'app_id':'3','run_id':run['id'],'sequence':run['sequence'],'trace':data['trace']}
        now=session.api('GET','/api/v1/status',retry=False)['timestamp']
        nonce=session.api('GET','/api/v1/accounts/'+self.wallet.account,retry=False)['nonce']+1
        body={'chain_id':self.profile['chain_id'],'release':CORE_RELEASE,'actor':self.wallet.account,
              'nonce':nonce,'request_id':request_id(self.profile['chain_id'],self.wallet.account,nonce),
              'expires_at':now+3600,'type':'arcade.'+action,'data':payload}
        require(type(self.package_hash) is str and re.fullmatch('[0-9a-f]{64}',self.package_hash),
                'GAME_PACKAGE_INVALID')
        write_json(self.pin,{'hash':self.package_hash})
        try:write_json(self.pending,envelope(self.wallet.key,'command',body))
        except Exception:
            if not self.pending.exists():self.pin.unlink(missing_ok=True)
            raise
        return self.resolve(session)

    def presence(self, session, close=False):
        action='release' if close else 'renew' if self.lease else 'acquire'
        if close and not self.lease:return
        try:
            info=session.api('POST','/api/v1/client/app-session',
                             {'app_id':'3','instance':self.instance,'action':action,
                              'session_id':self.lease or ''},retry=False)
            self.lease=None if close else info['session_id']
        except (CoreError, KeyError):
            if action=='renew':self.lease=None

    def run(self):
        session=None
        current='status'
        lock=None
        locked=False
        try:
            self.pending.parent.mkdir(parents=True,exist_ok=True)
            lock=QLockFile(str(self.pending.with_name('worker.lock')))
            lock.setStaleLockTime(0)
            locked=lock.tryLock(0)
            require(locked,'APP_ALREADY_ACTIVE')
            session=connect(self.environment,self.profile,self.wallet,self.stop)
            if self.pending.exists():
                try:
                    current,profile=self.resolve(session)
                    if current!='close':self.opened=profile['run']['id']
                    self.emit_profile(current,'COMMITTED',profile)
                except CoreError as error:
                    self.emit_profile(current,'ARCADE_PENDING' if self.pending.exists() else error.code)
            else:
                self.pin.unlink(missing_ok=True)
                self.emit_profile('status','OK',self.read_profile(session))
            next_poll=0
            while not self.stop.is_set() and not self.close_only:
                try:action,data=self.actions.get(timeout=.2)
                except queue.Empty:
                    if time.monotonic()>=next_poll:
                        self.presence(session)
                        try:self.state.emit({'state':'active','network':status(session,self.profile,self.wallet)})
                        except CoreError as error:self.state.emit({'state':'error','code':error.code})
                        next_poll=time.monotonic()+30
                    continue
                try:
                    if action=='recover' and not self.pending.exists():
                        self.emit_profile('status','OK',self.read_profile(session))
                        continue
                    current,profile=self.resolve(session) if action=='recover' else self.submit(session,action,data)
                    if current!='close':self.opened=profile['run']['id']
                    self.emit_profile(current,'COMMITTED',profile)
                except Exception as error:
                    code=getattr(error,'code','NETWORK_ERROR')
                    self.emit_profile(action,'ARCADE_PENDING' if self.pending.exists() else code)
                if action=='close' and not self.pending.exists():break
        except Exception as error:
            self.emit_profile(current,'ARCADE_PENDING' if self.pending.exists() else getattr(error,'code','NETWORK_ERROR'))
            if not self.close_only:self.stop.wait()
        finally:
            try:
                if session:
                    try:self.presence(session,close=True)
                    finally:session.close()
            finally:
                if locked:lock.unlock()
                self.result_state='return_pending' if locked and self.pending.exists() else 'closed'
