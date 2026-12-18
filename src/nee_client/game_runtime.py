"""Game window leases and lightweight NEECO reads, independent of wallet polling.

NLSC entry status and shared game sessions use separate authenticated reads.
"""
import threading, time, uuid
from urllib.parse import urlencode
from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QWidget,QVBoxLayout
from nee_core.protocol import require,CoreError
from .network import Session,retry_delay
from . import model
from .widgets import label, MUTED
from .diagnosis import event

def connect(environment, profile, wallet, cancel):
    require(wallet is not None, 'WALLET_MISSING')
    require(all(profile.get(k) for k in ('chain_id','core_public_key','genesis_hash')), 'CORE_NOT_VERIFIED')
    session=Session(environment,dict(profile),wallet)
    try:
        session.prepare(cancel)
        session.info=session.api('GET','/api/v1/client/info',retry=False)
        model.check_info(session.info,environment,profile)
        require(session.info.get('client_features',{}).get('app_periods') is True,'CLIENT_UPDATE_REQUIRED')
        session.login()
        return session
    except Exception:
        session.close();raise

class InsightsWorker(QThread):
    value=Signal(dict);failed=Signal(str)
    def __init__(self, environment, profile, wallet, app_id, namespace='app', year=0, parent=None):
        super().__init__(parent);self.environment=environment;self.profile=dict(profile);self.wallet=wallet
        self.app_id=str(app_id);self.namespace=namespace;self.year=year;self.stop=threading.Event()
    def run(self):
        session=None
        try:
            session=connect(self.environment,self.profile,self.wallet,self.stop)
            value=session.api('GET','/api/v1/client/app-insights?'+urlencode({'app_id':self.app_id,'namespace':self.namespace,'year':self.year}),retry=False)
            require(value.get('chain_id')==self.profile['chain_id'] and value.get('account')==self.wallet.account and value.get('app_id')==self.app_id and value.get('namespace')==self.namespace and value.get('year')==self.year,'WRONG_CHAIN')
            require(type(value.get('items')) is list and len(value['items'])<=21 and type(value.get('decimals')) is int and 0<=value['decimals']<=18,'GAME_DATA_INVALID')
            from nee_core.address import address_payload
            for row in value['items']:
                address_payload(row['account'])
                require(type(row.get('alias')) is str and len(row['alias'])<=32 and type(row.get('net')) is str and len(row['net'])<=78,'GAME_DATA_INVALID')
                int(row['net'])
            if not self.stop.is_set():self.value.emit(value)
        except Exception as error:
            self.retry_after=max(15,retry_delay(getattr(error,'wait',0),15))
            if not self.stop.is_set():self.failed.emit(getattr(error,'code','NETWORK_ERROR'))
        finally:
            if session:session.close()

class EntryWorker(QThread):
    value=Signal(dict);failed=Signal(str);checking=Signal()
    def __init__(self,environment,profile,wallet,app_id,parent=None):
        super().__init__(parent);self.environment=environment;self.profile=dict(profile);self.wallet=wallet;self.app_id=app_id;self.stop=threading.Event()
    def run(self):
        session=None
        try:
            from .nlsc_client import snapshot,check_compatibility
            while not self.stop.is_set():
                delay=15
                self.checking.emit()
                try:
                    if session is None:
                        session=connect(self.environment,self.profile,self.wallet,self.stop)
                        check_compatibility(session.info)
                    proof=session.api('GET','/api/v1/client/nlsc/'+self.app_id)
                    value=snapshot(proof,self.profile,self.wallet.account,self.app_id)
                    from .slot_contract import presentation,check_result
                    if self.app_id=='1':
                        contract=presentation(value.get('module'));check_result(value,contract)
                    require(value.get('module') is not None or value.get('play'),'GAME_MODULE_NOT_REGISTERED')
                    if self.app_id!='1':
                        from .game_packages import Packages,accept_publishers
                        installed=None
                        try:
                            accept_publishers(session.api('GET','/api/v1/client/nlsc/publishers/keys'),self.profile,self.environment)
                            packages=Packages(self.parent().owner.root,profile=self.profile,environment=self.environment);installed=packages.installed(self.app_id);latest=packages.check(self.app_id,self.stop.is_set)
                            require(value.get('module_hash')==latest['module_hash'],'GAME_PACKAGE_MODULE_MISMATCH')
                            value['package_state']={'latest':latest,'installed':installed['version'] if installed else None,'ready':bool(installed and installed['version']==latest['version'] and installed['module_hash']==latest['module_hash'])}
                        except Exception as error:
                            active=packages.state(self.app_id).get('active') if 'packages' in locals() else None
                            value['package_state']={'error':getattr(error,'code','GAME_PACKAGE_FAILED'),'installed':installed['version'] if installed else '未確認' if active else None}
                    if not self.stop.is_set():self.value.emit(value)
                except Exception as error:
                    delay=max(15,retry_delay(getattr(error,'wait',0),15))
                    if not self.stop.is_set():self.failed.emit(getattr(error,'code','NETWORK_ERROR'))
                    if session:session.close();session=None
                self.stop.wait(delay)
        finally:
            if session:session.close()

class PackageInstallWorker(QThread):
    value=Signal(dict);failed=Signal(str);progress=Signal(int,int)
    repair=False
    def __init__(self,root,aid,parent=None,profile=None,environment=None):
        super().__init__(parent);self.root=root;self.aid=aid;self.profile=profile;self.environment=environment;self.stop=threading.Event()
    def package_manager(self):
        from .game_packages import Packages
        return Packages(self.root,profile=self.profile,environment=self.environment)
    def run(self):
        try:
            p=self.package_manager();p.check(self.aid,self.stop.is_set);signed=p.state(self.aid)['manifest']
            self.value.emit(p.install(self.aid,signed,self.stop.is_set,self.progress.emit,repair=self.repair))
        except Exception as error:
            if not self.stop.is_set():self.failed.emit(getattr(error,'code','GAME_PACKAGE_FAILED'))

class GameSessionWorker(QThread):
    state=Signal(dict)
    def __init__(self, environment, profile, wallet, app_id, parent=None):
        super().__init__(parent);self.environment=environment;self.profile=dict(profile);self.wallet=wallet
        self.app_id=str(app_id);self.instance=uuid.uuid4().hex;self.stop=threading.Event();self.sid=''
    def run(self):
        session=None;joined=False
        request={'app_id':self.app_id,'instance':self.instance,'action':'acquire','session_id':''}
        try:
            session=connect(self.environment,self.profile,self.wallet,self.stop)
            while not self.stop.is_set():
                lease=session.api('POST','/api/v1/client/app-preview-session',request,retry=False)
                require(lease.get('account')==self.wallet.account and lease.get('app_id')==self.app_id and type(lease.get('session_id')) is str,'GAME_DATA_INVALID')
                self.sid=lease['session_id'];joined=True
                require(all(type(lease.get(k)) is int for k in ('timestamp','expires_at','deadline')) and lease['timestamp']<lease['expires_at']<=lease['deadline'],'GAME_DATA_INVALID')
                status=session.api('GET','/api/v1/client/game-status',retry=False)
                require(status.get('account')==self.wallet.account and status.get('chain_id')==self.profile['chain_id'],'WRONG_CHAIN')
                event('game_connected',game_id=self.app_id,height=status.get('height'))
                if not self.stop.is_set():self.state.emit({'state':'active','lease':lease,'network':status})
                request.update(action='renew',session_id=self.sid)
                if self.stop.wait(max(0,min(30,lease['expires_at']-lease['timestamp'],lease['deadline']-lease['timestamp']))):break
        except Exception as error:
            # A lost acquire response may still have reserved this instance. The
            # finalizer repeats acquire with the SAME instance to release it.
            event('game_connection_failed',game_id=self.app_id)
            if not self.stop.is_set():self.state.emit({'state':'error','code':getattr(error,'code','NETWORK_ERROR')})
        finally:
            if session:
                try:
                    if not joined:
                        retry=session.api('POST','/api/v1/client/app-preview-session',{'app_id':self.app_id,'instance':self.instance,'action':'acquire','session_id':''},retry=False)
                        self.sid=retry['session_id'];joined=True
                    if joined:session.api('POST','/api/v1/client/app-preview-session',{'app_id':self.app_id,'instance':self.instance,'action':'release','session_id':self.sid},retry=False)
                except Exception:
                    event('game_release_unconfirmed',game_id=self.app_id)
                session.close()
            event('game_closed',game_id=self.app_id)

class GamePage(QWidget):
    def __init__(self,game,parent=None):
        super().__init__(parent);self.game=game;self.setObjectName('game-runtime-page')
        box=QVBoxLayout(self);box.setContentsMargins(24,24,24,12)
        box.addWidget(label(game.get('name','NEE Slots'),24))
        self.body=QWidget();self.body.setObjectName('game-empty-surface');box.addWidget(self.body,1)
        self.footer=label('Nee Light Chain ○ 確認中 / — ブロック高',12,MUTED,wrap=True,name='game-network-footer');box.addWidget(self.footer)
        self.at=0
    def update_state(self,value):
        if value.get('state')=='active':
            status=value['network'];self.at=time.monotonic()
            balance=model.format_amount(status['balance'],status['decimals'])
            detail='' if status.get('code','RUNNING')=='RUNNING' else ' ('+status['code']+')'
            self.footer.setText('Nee Light Chain ● Online'+detail+' / '+str(status['height'])+' ブロック高 / '+balance+' NEECO')
        else:
            self.at=0;self.footer.setText('Nee Light Chain ○ 接続を確認できません / '+str(value.get('code','NETWORK_ERROR')))
    def age(self):
        if self.at and time.monotonic()-self.at>40:
            self.footer.setText('Nee Light Chain ○ 再確認中 / 前回の情報です')
