"""One NLSC network thread, durable signed requests, verified snapshots and return."""
import queue,time
from nee_core.protocol import require,decode,write_json,envelope,verify,digest,request_id,CoreError
from .game_runtime import GameSessionWorker,connect
from .slot_journal import pending_path
from .nlsc_client import snapshot as checked_snapshot,check_compatibility
from . import CORE_RELEASE
from .diagnosis import event

SAFE={'ACCOUNT_DAILY_REWARD_LIMIT','APP_DISABLED','INSUFFICIENT_BALANCE','SLOT_DEPOSIT_LIMIT','SLOT_DEPOSIT_REQUIRED','SLOT_REWARD_BUDGET_LOW','SLOT_BANK_FUNDS_LOW','ACCOUNT_DAILY_SPEND_LIMIT','APP_SESSION_EXPIRED','PLAY_EXPIRED','SLOT_CLOSED','SLOT_LINES_INVALID','NLSC_ENGINE_UNSUPPORTED','NLSC_SEQUENCE','NLSC_RATE_LIMIT','NLSC_MAINTENANCE','APP_FULL','BANK_STOPPED','NLSC_QUEUE_FULL','NLSC_MAIN_PENDING','NLSC_PENDING','BACKUP_MAINTENANCE','BACKUP_GAME_START_STOPPED','NLSC_STORAGE_MIGRATING'}
TRANSIENT={'NETWORK_ERROR','HTTP_ERROR','NODE_WAITING','CORE_BUSY','HTTP_CAPACITY','REQUEST_RATE_LIMIT','AUTH_RATE_LIMIT','ACCOUNT_RATE_LIMIT','ACCOUNT_CAPACITY','RETRY_WAIT','NLSC_NODE_UNAVAILABLE','NLSC_MAIN_LOCK_MISMATCH','NODE_NOT_SYNCHRONIZED','NLSC_BODY_NOT_FOUND','NLSC_PENDING','NLSC_QUEUE_FULL','NLSC_MAIN_PENDING'}

class SlotWorker(GameSessionWorker):
 def __init__(self,*args,**kwargs):
    super().__init__(*args,**kwargs);self.actions=queue.Queue(maxsize=1);self.session=None;self.play=None;self.game_state=None;self.lease=None;self.availability=None
    self.close_only=False;self.joined=False;self.owned=False;self.closed_seen=False;self.last_play_id=None;self.result_state=None;self.last_snapshot=None;self.contract=None;self.presentation_error=None
 def journal(self):return pending_path(self.profile['chain_id'],self.wallet.account,self.environment)
 def read_contract(self,b):
    from .slot_contract import presentation,check_result
    contract=presentation(b.get('module'));check_result(b,contract);return contract
 def augment_play(self,p,row):
    if p.get('module_hash') and self.contract:self.play.update({k:row['game_state'][k] for k in ('bonus_remaining','cherry','misses')})
 def action_types(self):return {'spin'}
 def dispatch_action(self,kind,value):
    if kind=='spin':self.game_command('spin',{'lines':value})
 def cache_path(self):return self.journal().with_name('session.json')
 def action(self,kind,value=None):
    if kind in ('close','return'):self.stop.set();return
    try:self.actions.put_nowait((kind,value))
    except queue.Full:pass
 def load_cache(self):
    path=self.cache_path()
    lease_path=self.journal().with_name('lease.json')
    if lease_path.exists():
        require(lease_path.stat().st_size<=4096,'SLOT_JOURNAL_INVALID');lease=decode(lease_path.read_bytes())
        require(type(lease.get('instance')) is str and len(lease['instance'])==32 and type(lease.get('session_id')) is str and len(lease['session_id'])==32,'SLOT_JOURNAL_INVALID')
        self.instance=lease['instance'];self.sid=lease['session_id'];self.owned=True
    if not path.exists():return
    require(path.stat().st_size<=262144,'SLOT_JOURNAL_INVALID');cached=decode(path.read_bytes())
    b=checked_snapshot(cached['snapshot'],self.profile,self.wallet.account,self.app_id);p=b.get('play')
    require(p and p['play_id']==cached['play_id'] and type(cached['instance']) is str and len(cached['instance'])==32,'SLOT_JOURNAL_INVALID')
    self.instance=cached['instance'];self.last_play_id=p['play_id'];self.owned=True;self.closed_seen=b['game']['closed']
 def snapshot(self,emit=True):
    proof=self.session.api('GET','/api/v1/client/nlsc/'+self.app_id);b=checked_snapshot(proof,self.profile,self.wallet.account,self.app_id)
    from .slot_contract import presentation,check_result
    self.presentation_error=None
    try:
        self.contract=self.read_contract(b)
        if not b.get('play') and b.get('admin_limits'):
            from nee_core.game_modules import check_admin_module,check_admin_amounts
            scale=10**self.session.info['decimals']
            if b.get('module'):check_admin_module(b['admin_limits'],b['module'],scale)
            else:check_admin_amounts(b['admin_limits'],3*scale,360*scale)
    except CoreError as error:self.presentation_error=error.code;self.contract=None
    self.last_snapshot=b;self.availability=b['availability'];p=b.get('play');row=b.get('game');self.game_state=row
    if p:
        if self.owned and self.sid and p['session_id']!=self.sid:self.owned=False
        self.play={**p,**row};self.play['status']='NLSC_LOCKED'
        self.augment_play(p,row)
        if row.get('last_result'):
            self.play['last_result']={**row['last_result'],'request_id':row['last_result']['proof']['body']['command_hash'],'spin_index':row['sequence']}
        if self.owned and (self.last_play_id in (None,p['play_id'])):
            self.last_play_id=p['play_id'];self.closed_seen=row['closed']
            try:write_json(self.cache_path(),{'instance':self.instance,'play_id':p['play_id'],'snapshot':proof})
            except OSError:event('game_recovery_save_failed',game_id=self.app_id)
    else:self.play=None
    data={'registered':True,'enabled':self.availability['code']!='ADMIN_STOPPED','configured':True,'decimals':self.session.info['decimals'],
          'wallet_balance':b['wallet_balance'],'timestamp':self.availability['timestamp'],'height':b['main_height'],'play':self.play,'availability':self.availability,'module':b.get('module'),'module_hash':b.get('module_hash'),'game_version':(b.get('module') or {}).get('version','0.7.3'),'contract':self.contract,'renderable':not self.presentation_error,'presentation_error':self.presentation_error}
    shown={}
    shown_path=self.journal().with_name('shown.json')
    if shown_path.exists():
        require(shown_path.stat().st_size<=1024,'SLOT_JOURNAL_INVALID');shown=decode(shown_path.read_bytes())
    animate=bool(self.play and self.play.get('last_result') and self.play['last_result']['request_id']!=shown.get('result'))
    if emit:self.state.emit({'animate_result':animate,'state':'active','lease':self.lease,'slots':data,'network':{'balance':b['wallet_balance'],**data}})
    return data
 def pending(self):
    path=self.journal();require(path.stat().st_size<=65536,'SLOT_JOURNAL_INVALID');record=decode(path.read_bytes())
    if 'body' in record:kind='main';signed=record
    else:
        require(record.get('schema')==2 and record.get('kind') in ('main','nlsc'),'SLOT_JOURNAL_INVALID');kind=record['kind'];signed=record['signed']
    c=signed['body'];require(c['chain_id']==self.profile['chain_id'],'WRONG_CHAIN')
    if kind=='main':
        require(c['actor']==self.wallet.account and c['type'] in ('nlsc.deposit','nlsc.topup','slot.deposit','slot.topup','slot.spin','slot.close'),'SLOT_JOURNAL_INVALID')
        verify(self.wallet.public_key,'command',c,signed['signature'])
    else:
        require(c['app_id']==self.app_id and c['type'] in self.action_types()|{'close'},'SLOT_JOURNAL_INVALID');verify(self.wallet.public_key,'nlsc-command',c,signed['signature'])
    return kind,signed
 def save(self,kind,signed):
    require(not self.journal().exists(),'SLOT_PENDING');write_json(self.journal(),{'schema':2,'kind':kind,'signed':signed})
 def drop(self):self.journal().unlink(missing_ok=True)
 def resolve(self,post=False,seconds=18):
    if not self.journal().exists():return True
    kind,signed=self.pending();c=signed['body'];ident=c['request_id'] if kind=='main' else digest(signed)
    end=time.monotonic()+seconds;posted=False;path='/api/v1/requests/'+ident if kind=='main' else '/api/v1/client/nlsc/requests/'+ident
    while True:
        missing=False
        try:
            receipt=self.session.api('GET',path)
            require(receipt.get('request_id')==ident,'COMMAND_RECEIPT_INVALID')
            if kind=='main':require(receipt.get('actor')==self.wallet.account and receipt.get('command_hash')==digest(signed),'COMMAND_RECEIPT_INVALID')
            if receipt.get('status')=='COMMITTED':
                if kind=='nlsc':
                    data=self.snapshot(False);p=data.get('play')
                    require(not p or p['play_id']==c['play_id'] and p['sequence']>=c['sequence'],'NLSC_STATE_INVALID')
                    if p and c['type'] in self.action_types():require(p['last_result']['proof']['body']['command_hash']==ident,'COMMAND_RECEIPT_INVALID')
                self.drop();return True
            if kind=='nlsc' and receipt.get('status')=='PENDING' and post and not posted:
                # Core may persist the command hash before a lagging Node has
                # durably staged its body. Recover that exact signed request;
                # never construct another spin or increment its sequence here.
                posted=True
                self.session.api('POST','/api/v1/client/nlsc/commands',signed)
        except CoreError as error:
            if error.code not in ('REQUEST_NOT_FOUND','HISTORY_NOT_RETAINED','NLSC_RECEIPT_NOT_RETAINED'):raise
            missing=True
        if missing:
            now=self.session.api('GET','/api/v1/status')['timestamp']
            if kind=='main':
                account=self.session.api('GET','/api/v1/accounts/'+self.wallet.account)
                if account['nonce']>=c['nonce']:
                    data=self.snapshot(False);p=data.get('play')
                    if p and p['play_id']==c['data']['play_id'] and p.get('open_request')==ident:self.drop();return True
                    raise CoreError('SLOT_RESULT_UNKNOWN')
                if now>c['expires_at']:self.drop();raise CoreError('SLOT_REQUEST_EXPIRED_UNUSED')
                require(c['release']==CORE_RELEASE and c['type'].startswith('nlsc.'),'OLD_SLOT_PENDING')
                endpoint='/api/v1/commands'
            else:
                data=self.snapshot(False);p=data.get('play')
                if not p:
                    # The signed snapshot attests that there is no remaining lock.
                    # Never resubmit a deposit or spin after the play has settled.
                    self.drop();return True
                require(p['play_id']==c['play_id'],'SLOT_RESULT_UNKNOWN')
                if p['sequence']>=c['sequence']:
                    matched=c['type']=='close' and p['closed'] or c['type'] in self.action_types() and (p.get('last_result') or {}).get('proof',{}).get('body',{}).get('command_hash')==ident
                    require(matched,'SLOT_RESULT_UNKNOWN');self.drop();return True
                if now>c['expires_at']:self.drop();raise CoreError('SLOT_REQUEST_EXPIRED_UNUSED')
                endpoint='/api/v1/client/nlsc/commands'
            if post and not posted:
                posted=True
                try:self.session.api('POST',endpoint,signed)
                except CoreError as error:
                    if error.code in SAFE or error.code.startswith('GAME_'):
                        # Clear only after proving this exact request was not accepted.
                        try:self.session.api('GET',path)
                        except CoreError as absent:
                            if absent.code in ('REQUEST_NOT_FOUND','NLSC_RECEIPT_NOT_RETAINED'):
                                if kind=='main':unused=self.session.api('GET','/api/v1/accounts/'+self.wallet.account)['nonce']<c['nonce']
                                else:
                                    data=self.snapshot(False);p=data.get('play');unused=bool(p and p['play_id']==c['play_id'] and p['sequence']<c['sequence'])
                                if unused:self.drop()
                        raise
                    raise
        if time.monotonic()>=end:return False
        time.sleep(.35)
 def execute(self,kind,data):
    require(self.resolve(post=True),'SLOT_PENDING');account=self.session.api('GET','/api/v1/accounts/'+self.wallet.account)
    now=self.session.api('GET','/api/v1/status')['timestamp'];nonce=account['nonce']+1;ident=request_id(self.profile['chain_id'],self.wallet.account,nonce)
    require(kind in ('nlsc.deposit','nlsc.topup'),'COMMAND_NOT_ALLOWED')
    self.snapshot(False);require(not self.presentation_error,self.presentation_error or 'GAME_PRESENTATION_UNSUPPORTED')
    if kind=='nlsc.deposit':require(self.last_snapshot.get('module') is not None,'GAME_MODULE_NOT_REGISTERED')
    data=dict(data)
    if kind=='nlsc.deposit':data['play_id']=ident;self.last_play_id=ident
    body={'chain_id':self.profile['chain_id'],'release':CORE_RELEASE,'actor':self.wallet.account,'nonce':nonce,'request_id':ident,'expires_at':now+300,'type':kind,'data':data}
    write_json(self.journal().with_name('lease.json'),{'instance':self.instance,'session_id':self.sid})
    self.save('main',envelope(self.wallet.key,'command',body));require(self.resolve(post=True),'SLOT_PENDING');event('game_main_committed',game_id=self.app_id)
    return self.snapshot()
 def game_command(self,kind,data=None):
    require(self.resolve(post=True),'SLOT_PENDING');self.snapshot(False);p=self.play;require(p and p['status']=='NLSC_LOCKED','SLOT_DEPOSIT_REQUIRED')
    if p['closed']:return
    if kind!='close':require(not self.presentation_error,self.presentation_error or 'GAME_PRESENTATION_UNSUPPORTED')
    now=self.availability['timestamp'];body={'chain_id':self.profile['chain_id'],'app_id':self.app_id,'epoch':p['epoch'],'play_id':p['play_id'],'session_id':p['session_id'],'sequence':p['sequence']+1,'expires_at':now+300,'type':kind,'data':data or {}}
    self.save('nlsc',envelope(self.wallet.key,'nlsc-command',body));require(self.resolve(post=True),'SLOT_PENDING');return self.snapshot()
 def finish_return(self,seconds=35):
    self.state.emit({'state':'closing'});end=time.monotonic()+seconds
    while time.monotonic()<end:
        try:
            if self.journal().exists() and not self.resolve(post=True,seconds=3):continue
            data=self.snapshot(False);p=data.get('play')
            if not p:
                self.cache_path().unlink(missing_ok=True);self.journal().with_name('lease.json').unlink(missing_ok=True);self.result_state='closed';self.state.emit({'state':'closed','settlement_confirmed':True});return True
            require(self.owned and self.last_play_id==p['play_id'],'APP_ALREADY_ACTIVE')
            if not p['closed']:self.game_command('close')
        except (CoreError,OSError) as error:
            if getattr(error,'code','LOCAL_STORAGE_FAILED') not in TRANSIENT and getattr(error,'code','') not in ('SLOT_PENDING','APP_SESSION_EXPIRED','SLOT_CLOSED','SLOT_REQUEST_EXPIRED_UNUSED'):break
        time.sleep(.6)
    self.result_state='return_pending';self.state.emit({'state':'return_pending','pending':self.journal().exists()});event('game_return_unconfirmed',game_id=self.app_id);return False
 def run(self):
    self.state.emit({'state':'connecting'});joined=False
    try:
        require(self.environment in ('test', 'production'),'SLOT_TEST_ONLY');self.session=connect(self.environment,self.profile,self.wallet,self.stop)
        check_compatibility(self.session.info);self.load_cache();data=self.snapshot(False)
        if self.journal().exists():require(self.resolve(post=True),'SLOT_PENDING');data=self.snapshot(False)
        if self.close_only:
            require(not self.play or self.owned,'APP_ALREADY_ACTIVE');self.finish_return();return
        if self.presentation_error and self.play and self.owned:
            self.sid=self.play['session_id'];joined=True;self.finish_return();return
        require(not self.presentation_error,self.presentation_error or 'GAME_PRESENTATION_UNSUPPORTED')
        require(data.get('module') is not None or self.play,'GAME_MODULE_NOT_REGISTERED')
        require(self.availability['code']=='RUNNING' or self.owned,'NLSC_MAINTENANCE')
        self.lease=self.session.api('POST','/api/v1/client/app-session',{'app_id':self.app_id,'instance':self.instance,'action':'acquire','session_id':''})
        require(self.lease['account']==self.wallet.account and self.lease['app_id']==self.app_id,'WRONG_CHAIN');self.sid=self.lease['session_id'];self.joined=joined=True
        self.snapshot(False)
        require(not self.play or self.play['session_id']==self.sid,'GAME_PREVIOUS_SETTLING')
        self.owned=True;self.snapshot();renew=time.monotonic()+20;refresh=time.monotonic()+12
        while not self.stop.is_set():
            try:
                if time.monotonic()>=renew:
                    self.lease=self.session.api('POST','/api/v1/client/app-session',{'app_id':self.app_id,'instance':self.instance,'action':'renew','session_id':self.sid});renew=time.monotonic()+20
                if time.monotonic()>=refresh:
                    had_play=bool(self.play)
                    if self.journal().exists():self.resolve(post=True,seconds=3)
                    self.snapshot();refresh=time.monotonic()+12
                    if had_play and not self.play:self.stop.set();continue
                try:kind,value=self.actions.get(timeout=.2)
                except queue.Empty:continue
                self.state.emit({'state':'working','operation':kind})
                if kind=='deposit':
                    if self.play:self.execute('nlsc.topup',{'play_id':self.play['play_id'],'amount':value})
                    else:self.execute('nlsc.deposit',{'app_id':self.app_id,'amount':value,'session_id':self.sid,'deadline':self.lease['deadline'],'epoch':self.availability['epoch']})
                elif kind=='check':require(self.resolve(post=True),'SLOT_PENDING');self.snapshot()
                else:self.dispatch_action(kind,value)
                if self.presentation_error:self.stop.set()
            except CoreError as error:
                self.state.emit({'state':'action_error','code':error.code,'pending':self.journal().exists()})
                if error.code in ('APP_SESSION_EXPIRED','PLAY_EXPIRED','BACKUP_MAINTENANCE','BACKUP_GAME_START_STOPPED','NLSC_STORAGE_MIGRATING') or error.code.startswith('GAME_'):self.stop.set()
                elif error.code in TRANSIENT:time.sleep(min(5,max(1,getattr(error,'wait',1))))
                elif error.code in ('INVALID_SIGNATURE','WRONG_CHAIN','NLSC_STATE_INVALID'):raise
                else:
                    try:self.snapshot()
                    except CoreError:pass
        self.finish_return()
    except Exception as error:
        code=getattr(error,'code','NETWORK_ERROR');self.result_state='error';self.state.emit({'state':'error','code':code,'pending':self.journal().exists(),'required_version':getattr(error,'required_version','')});event('game_connection_failed',game_id=self.app_id)
        if joined and self.owned:self.finish_return(seconds=12)
    finally:
        if self.session:
            try:
                if joined:self.session.api('POST','/api/v1/client/app-session',{'app_id':self.app_id,'instance':self.instance,'action':'release','session_id':self.sid})
            except Exception:event('game_release_unconfirmed',game_id=self.app_id)
            self.session.close()
        event('game_closed',game_id=self.app_id)
