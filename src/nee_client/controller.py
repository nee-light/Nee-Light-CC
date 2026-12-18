"""Native application services for PySide6 widgets. Keys and network work stay outside the UI."""
import json
import os
import secrets
import shutil
import threading
import time
from pathlib import Path
from PySide6.QtCore import QObject,QThread,QTimer,Signal,Slot
from PySide6.QtWidgets import QFileDialog
from nee_core.protocol import CoreError,atomic_write,require
from . import VERSION_LABEL,model
from .network import Session,ClientError,verify_header
from .external import Reader,valid_address
from .external_history import HistoryReader,load_cache

class Job(QThread):
    event=Signal(str,object)
    def __init__(self,operation,environment,session=None,profile=None,params=None):
        super().__init__();self.operation=operation;self.environment=environment;self.session=session;self.profile=profile;self.params=params or {}
        self.cancel=threading.Event();self.answer=threading.Event();self.accepted=False
    def trust(self,info):
        self.trust_info=dict(info);self.event.emit('trust',info)
        while not self.cancel.is_set():
            if self.answer.wait(.1):return self.accepted
        return False
    def run(self):
        try:
            self.perform()
        finally:
            self.params.pop('password',None)

    def perform(self):
        try:
            if self.operation=='external_history':
                reader=HistoryReader(self.environment,self.profile,cancel=self.cancel)
                try:
                    if hasattr(reader,'preview'):self.event.emit('cached',{'operation':self.operation,'environment':self.environment,'value':reader.preview(),'context':{k:v for k,v in self.params.items() if k!='password'}})
                    value=reader.refresh()
                finally:reader.close()
            elif self.operation=='external':
                reader=Reader(self.environment,self.profile)
                try:value=reader.refresh()
                finally:reader.close()
            elif self.operation in ('external_quote','external_submit','external_status','external_resume','external_fee_check','external_max'):
                from .external_sender import Sender
                password=self.params.pop('password',None)
                sender=Sender(self.environment,self.profile)
                try:
                    if self.operation=='external_fee_check':value=sender.fee_check()
                    elif self.operation=='external_max':value=sender.maximum(self.params['asset'],self.params['to'])
                    elif self.operation=='external_quote':value=sender.quote(self.params['asset'],self.params['to'],self.params['amount'])
                    elif self.operation=='external_submit':value=sender.submit(self.params['review'],password)
                    elif self.operation=='external_resume':value=sender.resume()
                    else:value=sender.status()
                finally:password=None;sender.close()
            else:
                self.session.trust=self.trust
                self.session.on_resolved=lambda profile,source:self.event.emit('resolved',{'environment':self.environment,'profile':profile,'source':source})
                if self.operation!='refresh' and (not self.session.info or not self.session.token):
                    self.session.refresh(self.cancel)
                if self.operation=='refresh':
                    value=self.session.refresh(self.cancel)
                    if self.environment=='production' and value.get('account') and not self.cancel.is_set():
                        from .shop import reconcile
                        reconcile(self.session,self.cancel)
                elif self.operation in ('shop_status','shop_quote','shop_buy'):
                    from .shop import execute
                    value=execute(self.session,self.operation,self.params,self.cancel)
                elif self.operation=='transfer_quote':value=self.session.transfer_quote(self.params['to'],self.params['amount'],self.cancel)
                elif self.operation=='transfer_submit':value=self.session.submit_transfer(self.params['review'],self.cancel)
                elif self.operation=='transfer_status':value=self.session.transfer_status(self.cancel)
                elif self.operation=='transfer_resume':value=self.session.resume_transfer(self.cancel)
                elif self.operation=='transfer_discard':value=self.session.discard_transfer()
                elif self.operation=='notices':value=self.session.notices()
                elif self.operation=='history':value=self.session.api('GET',f"/api/v1/client/history?before={int(self.params.get('before',0))}&limit=20")
                elif self.operation=='blocks_search':
                    from urllib.parse import urlencode
                    params={k:self.params[k] for k in ('kind','value','from_ts','to_ts','snapshot_height','before','limit') if k in self.params}
                    value=self.session.api('GET','/api/v1/client/blocks/search?'+urlencode(params))
                    value['items']=[verify_header(item,self.session.info) for item in value['items']]
                elif self.operation=='manager_aliases':
                    self.session.manager_context(self.cancel)
                    value=self.session.api('GET','/api/v1/client/aliases');value['decimals']=self.session.info['decimals']
                    if self.params.get('manager_mode')=='resource':
                        value['resource_fee_quote']=self.session.resource_fee_quote();value['resource_fee']=value['resource_fee_quote']['fee']
                    else:value['resource_fee']=self.session.info['fees']['resource']
                elif self.operation=='manager_quote':value=self.session.manager_quote(self.params['kind'],self.params['data'],self.params.get('text',''),self.cancel)
                elif self.operation=='manager_submit':
                    if self.params.get('resource_cli'):
                        def signed(txid):
                            self.event.emit('resource_signed',{'context':{'flow_id':self.params['flow_id']},'txid':txid})
                        value=self.session.manager_submit(self.params['review'],self.cancel,on_signed=signed)
                    else:value=self.session.manager_submit(self.params['review'],self.cancel)
                elif self.operation=='manager_status':value=self.session.manager_status(self.cancel,self.params.get('manager_mode'))
                elif self.operation=='manager_resume':value=self.session.manager_resume(self.cancel,self.params.get('manager_mode'))
                elif self.operation=='manager_discard':value=self.session.manager_discard(self.params.get('manager_mode'))
                elif self.operation=='blocks':
                    value=self.session.api('GET',f"/api/v1/client/blocks?before={int(self.params.get('before',0))}&limit=10")
                    value['items']=[verify_header(item,self.session.info) for item in value['items']]
                elif self.operation=='history_detail':
                    try:value=verify_header(self.session.api('GET','/api/v1/client/blocks/'+str(int(self.params['height']))),self.session.info)
                    except ClientError as error:
                        if error.code not in ('BLOCK_NOT_FOUND','HISTORY_PRUNED'):raise
                        value={'hash':'整理済み','verification':'この高さのブロックは保持範囲外です。'}
                    if self.params.get('request_id'):
                        try:value.update(self.session.resource_detail(self.params['request_id']))
                        except ClientError as error:
                            if error.code not in ('RESOURCE_NOT_FOUND','HISTORY_PRUNED','PERMISSION_DENIED'):raise
                            value['resource_unavailable']=error.code
                elif self.operation=='block':
                    value=self.session.api('GET','/api/v1/client/blocks/'+str(int(self.params['height'])))
                    value=verify_header(value,self.session.info)
                else:raise CoreError('UNAVAILABLE')
            self.event.emit('result',{'operation':self.operation,'environment':self.environment,'value':value,'context':{k:v for k,v in self.params.items() if k!='password'}})
        except Exception as error:
            self.event.emit('error',{'code':getattr(error,'code','CLIENT_ERROR'),'trace_id':getattr(error,'trace',''),
                'required_version':getattr(error,'required_version',''),'environment':self.environment,'operation':self.operation,
                'diagnostic':getattr(error,'diagnostic',None),'context':{k:v for k,v in self.params.items() if k!='password'},'wait':getattr(error,'wait',0),'retryable':getattr(error,'retryable',False) or getattr(error,'code','')=='DISCOVERY_UNAVAILABLE'})

class Controller(QObject):
    changed=Signal(str)
    reply=Signal(str)
    ready=Signal()
    close_requested=Signal()
    explorer_requested=Signal(str)
    update_requested=Signal()
    def __init__(self,parent=None):
        super().__init__(parent);self.settings=model.load_settings();self.environment=self.settings['selected']
        self.maintenance_cache={};self.maintenance_at={};self.maintenance_failed={};self.maintenance_job=None
        self.connections={};self.notice_failed={};self.notice_cache={};self.notice_at={};self.wallet=None;self.sessions={};self.cache={};self.external_cache={};self.routes={};self.job=None;self.last_error=None;self.errors={}
        self.pending=None;self.backup_proof=None;self.selected_backup=None;self.closing=False;self.loaded=False;self.game_mode=False
        self.retry=None;self.retry_attempt=0;self.retry_timer=QTimer(self);self.retry_timer.setSingleShot(True)
        self.retry_timer.timeout.connect(self.resume_retry)
        self.manual_until={};self.last_refresh={};self.queued=[]
        self.external_safety={};self.external_history={};self.history_jobs={};self.history_pending=set();self.history_last={}
        for chain,profile in self.settings['external'].items():
            if profile['address']:self.external_history[chain]={'address':profile['address'],'rpc':profile['rpc'],'status':'checking','items':[]}
        self.auto_timer=QTimer(self);self.auto_timer.timeout.connect(self.poll_core);self.auto_timer.start(180000)
        self.balance_timer=QTimer(self);self.balance_timer.timeout.connect(self.poll_balance);self.balance_timer.start(15000)
        self.notice_timer=QTimer(self);self.notice_timer.timeout.connect(self.poll_notices);self.notice_timer.start(10000)
        self.external_timer=QTimer(self);self.external_timer.timeout.connect(self.poll_external);self.external_timer.start(90000)
        self.history_timer=QTimer(self);self.history_timer.timeout.connect(self.poll_history);self.history_timer.start(90000)
        QTimer.singleShot(0,self.poll_history)
        self.load_wallet()
        self.maintenance_timer=QTimer(self);self.maintenance_timer.timeout.connect(self.poll_maintenance);self.maintenance_timer.start(5000)
    def load_wallet(self):
        self.notice_cache.pop(self.environment,None);self.notice_at.pop(self.environment,None)
        self.wallet=None
        try:self.wallet=model.Wallet.load(self.environment)
        except FileNotFoundError:pass
        except Exception as error:
            code=getattr(error,'code','WALLET_LOCKED')
            self.error(code,environment=self.environment,operation='wallet')
    def busy(self):return bool(self.job and self.job.isRunning())
    def foreground_busy(self):
        if not self.busy():return False
        if self.job is None:return True
        if self.job.operation=='notices':return False
        cached=self.external_cache.get(self.job.environment) if self.job.operation=='external' else self.cache.get(self.job.environment)
        return not (self.job.params.get('_background') and cached and not cached.get('pending'))
    def snapshot(self):
        cached=self.cache.get(self.environment)
        return {'version':VERSION_LABEL,'environment':self.environment,'settings':self.settings,
            'wallet':{'account':self.wallet.account,'public_key':self.wallet.public_key,'backed_up':self.wallet.backed_up} if self.wallet else None,
            'connections':dict(self.connections),'key_status':self.key_status(),
            'external_history':{k:v for k,v in self.external_history.items() if v.get('address')==self.settings['external'][k]['address'] and v.get('rpc')==self.settings['external'][k]['rpc']},
            'external_safety':dict(self.external_safety),
            'history_busy':[k for k,j in self.history_jobs.items() if j.isRunning()],
            'data':cached,'external':self.external_cache,'games':list(self.routes.values()),'error':self.last_error,'busy':self.busy(),
            'foreground_busy':self.foreground_busy(),
            'retry':dict(self.retry) if self.retry else None,
            'transfer_pending_local':self.has_pending_transfer(),
            'notifications':self.visible_notices(), 'notifications_stale':self.notice_failed.get(self.environment,False) or time.monotonic()-self.notice_at.get(self.environment,0)>30,
            'manual_until':dict(self.manual_until),'maintenance':self.maintenance_state(),
            'errors':[v for (env,_),v in self.errors.items() if env==self.environment or env in ('polygon','solana')]}
    def key_status(self):
        from .account_state import external_accounts,wallet_module
        result={'nee':self.wallet is not None}
        for chain in ('solana','polygon'):
            profile=self.settings['external'][chain];vault=wallet_module(chain);meta=external_accounts(chain,profile)
            owned=any(a.lower()==profile['address'].lower() if chain=='polygon' else a==profile['address'] for a in meta)
            legacy=chain=='solana' and not profile.get('key_id')
            result[chain]=vault.path().exists() and valid_address(chain,profile['address']) and (owned or legacy)
        return result
    def select_external_account(self,chain,index):
        from .account_state import external_accounts
        if chain not in ('solana','polygon'):raise CoreError('UNAVAILABLE')
        current=self.settings['external'][chain];accounts=external_accounts(chain,current)
        if not accounts and index==0 and self.key_status()[chain]:return
        if type(index) is not int or not 0<=index<len(accounts):raise CoreError(chain.upper()+'_ACCOUNT_INVALID')
        if current['address']==accounts[index]:return
        updated=json.loads(json.dumps(self.settings));updated['external'][chain].update(address=accounts[index],selected_account=index)
        model.save_settings(updated);self.settings=updated;self.connections.pop(chain,None);self.external_cache.pop(chain,None)
        self.errors.pop((chain,'external'),None);self.select_error();self.manual_until[chain]=0
        self.queued=[item for item in self.queued if not(item[0]=='external' and item[1]==chain)]
        self.invalidate_history(chain);self.request_history(chain,True);self.publish();self.send('external_selected',chain=chain);self.request('external',chain)
    def has_pending_transfer(self):
        session=self.sessions.get(self.environment)
        return bool(session and session.info and (session.transfer_path.exists() or session.command_path.exists()))
    def has_pending_activity(self,include_games=True):
        if include_games and self.wallet:
            from .package_runtime import pending_games
            profile=self.settings["networks"][self.environment]
            if profile.get("chain_id") and pending_games(profile["chain_id"],self.wallet.account,self.environment):return True
        if self.has_pending_transfer():return True
        if any((model.BASE/'external').glob('*/transfers/*/pending.json')):return True
        if self.wallet and any((model.BASE/self.environment/'transfers').glob('*/'+self.wallet.account+'/pending.json')):return True
        return bool(any((model.BASE/self.environment/'commands').glob('*/pending.json')))
    def maintenance_state(self):
        from .maintenance import project_notice
        value=project_notice(self.maintenance_cache.get(self.environment),self.maintenance_at.get(self.environment,time.monotonic()),time.monotonic())
        value['stale']=value.get('stale',False) or self.maintenance_failed.get(self.environment,False)
        return value
    def poll_maintenance(self):
        if self.closing:return
        profile=self.settings['networks'][self.environment]
        context=(self.environment,self.wallet.account if self.wallet else None,profile.get('url'),profile.get('chain_id'),profile.get('core_public_key'),profile.get('genesis_hash'))
        if self.maintenance_job:
            if self.maintenance_job.context!=context:self.maintenance_job.stop.set()
            return
        if not all(profile.get(k) for k in ('url','chain_id','core_public_key','genesis_hash')):
            from .discovery import config
            roots=config();sources=roots.get('sources',{})
            sources=sources.get(self.environment,[]) if isinstance(sources,dict) else sources
            if not (roots.get('bootstrap',{}).get(self.environment) or sources):return
        from .maintenance_worker import MaintenanceWorker
        job=MaintenanceWorker(self.environment,profile,self.wallet,self);self.maintenance_job=job
        job.value.connect(self.maintenance_received);job.failed.connect(self.maintenance_error);job.finished.connect(self.maintenance_finished);job.start()
    def maintenance_received(self,value):
        job=self.maintenance_job
        profile=self.settings['networks'][self.environment]
        context=(self.environment,self.wallet.account if self.wallet else None,profile.get('url'),profile.get('chain_id'),profile.get('core_public_key'),profile.get('genesis_hash'))
        if not job or job.stop.is_set() or job.context!=context:return
        self.maintenance_cache[self.environment]=value;self.maintenance_at[self.environment]=time.monotonic();self.maintenance_failed[self.environment]=False;self.publish()
    def maintenance_error(self,code):
        job=self.maintenance_job
        if job and job.environment==self.environment:self.maintenance_failed[self.environment]=True;self.publish()
    def maintenance_finished(self):
        job=self.maintenance_job;self.maintenance_job=None
        if job:job.deleteLater()
        if self.closing:self.close_requested.emit()
        else:QTimer.singleShot(0,self.poll_maintenance)
    def visible_notices(self):
        value=self.notice_cache.get(self.environment,{})
        now=value.get('timestamp',0)+max(0,time.monotonic()-self.notice_at.get(self.environment,time.monotonic()))
        return [x for x in value.get('items',[]) if x['expires_at']>now]
    def poll_notices(self):
        if self.game_mode or self.closing or self.busy() or self.retry or not self.wallet:return
        session=self.sessions.get(self.environment)
        if session and session.info and session.token:self.request('notices')
    def publish(self):self.changed.emit(json.dumps(self.snapshot(),ensure_ascii=False))
    def send(self,kind,**value):
        if kind in ('saved','backup_saved','wallet_saved'):
            operations={'saved':('settings','external_settings'),'backup_saved':('backup',),
                        'wallet_saved':('create_begin','create_commit','confirm_seed','restore_seed','restore_file','restore_commit','reset_wallet','wallet')}
            for operation in operations[kind]:self.errors.pop((self.environment,operation),None)
            self.select_error();self.publish()
        self.reply.emit(json.dumps({'kind':kind,**value},ensure_ascii=False))
    def error(self,code,**extra):
        from .diagnosis import event
        event('operation_failed')
        self.last_error={'code':code,'message_ja':model.message(code),**extra}
        self.errors[(extra.get('environment',self.environment),extra.get('operation','local'))]=self.last_error
        self.publish();self.send('error',**self.last_error)
    def select_error(self):
        values=[v for (env,_),v in self.errors.items() if env==self.environment or env in ('polygon','solana')]
        self.last_error=values[-1] if values else None
    def dispose_session(self,env):
        value=self.sessions.pop(env,None)
        if value:value.close()
    def session(self,env):
        if env not in self.sessions:
            # Endpoints are resolved in the job, never synchronously in the GUI.
            if env!=self.environment or self.wallet is None:raise CoreError('WALLET_MISSING')
            self.sessions[env]=Session(env,self.settings['networks'][env],self.wallet)
        return self.sessions[env]
    def cancel_retry(self):
        self.retry_timer.stop();self.retry=None;self.retry_attempt=0
    def resume_retry(self):
        if not self.retry or self.closing:return
        current=self.retry
        if current['environment']!=self.environment:self.cancel_retry();self.publish();return
        remaining=current['at']-time.monotonic()
        if self.busy() or remaining>0:
            self.retry_timer.start(max(100,int(remaining*1000)+1));return
        self.retry=None
        try:self.begin_job(current['operation'],current['environment'],current.get('params'),automatic=True)
        except Exception as error:self.error(getattr(error,'code','CLIENT_ERROR'),environment=self.environment)
    def begin_job(self,operation,environment=None,params=None,automatic=False):
        if self.busy():raise CoreError('CLIENT_BUSY')
        if operation in ('shop_buy','shop_quote'):
            require(self.environment=='production' and not self.game_mode and not self.closing,'WRONG_CHAIN')
            require(not self.maintenance_state().get('operations_disabled'),'BACKUP_MAINTENANCE')
            require(self.settings['external'][params['chain']]==params['profile'],'EXTERNAL_CONTEXT_MISMATCH')
        if self.retry:raise ClientError('RETRY_WAIT',wait=max(0,self.retry['at']-time.monotonic()))
        if not automatic:self.retry_attempt=0
        env=environment or self.environment
        if operation in ('external','refresh') and self.connections.get(env,{}).get('state')!='online':self.connections[env]={'state':'checking'}
        if operation in ('external','external_quote','external_submit','external_status','external_resume','external_fee_check','external_max'):
            params={**(params or {}),'_external_address':self.settings['external'][env]['address'],'_external_rpc':self.settings['external'][env]['rpc']}
            self.job=Job(operation,env,profile=dict(self.settings['external'][env]),params=params)
        else:self.job=Job(operation,env,session=self.session(env),params=params)
        self.job.event.connect(self.job_event);self.job.finished.connect(self.job_finished);self.job.start();self.publish()
    @Slot(str,object)
    def job_event(self,kind,value):
        if value.get('operation') in ('external','external_quote','external_submit','external_status','external_resume','external_fee_check','external_max'):
            profile=self.settings['external'].get(value.get('environment'),{});context=value.get('context',{})
            if any(context.get(k,profile.get(field))!=profile.get(field) for k,field in (('_external_address','address'),('_external_rpc','rpc'))):return
        if kind=='resource_signed':self.send(kind,**value);return
        if kind=='trust':self.send('trust',info=value);return
        if kind=='resolved':
            env=value['environment'];profile=value['profile']
            for key in ('url','chain_id','core_public_key','genesis_hash'):self.settings['networks'][env][key]=profile.get(key,'')
            try:model.save_settings(self.settings)
            except OSError:self.error('LOCAL_STORAGE_FAILED',environment=env,operation='discovery')
            self.publish();return
        if kind=='error':
            env=value['environment']
            if value['operation'] in ('external','external_quote','external_submit','external_status','external_resume','external_fee_check','external_max') and value['code'] in ('EXTERNAL_PROTOCOL_CHANGED','EXTERNAL_RPC_UNSUPPORTED','WRONG_CHAIN'):
                self.external_safety[env]={'code':value['code'],'address':self.settings['external'][env]['address'],'rpc':self.settings['external'][env]['rpc']}
            if value['operation'] in ('external','refresh'):self.connections[env]={'state':'online' if value['code'] in ('NODE_WAITING','CORE_BUSY','ACCOUNT_NOT_REGISTERED','REQUEST_RATE_LIMIT','HTTP_CAPACITY','AUTH_RATE_LIMIT','ACCOUNT_RATE_LIMIT','ACCOUNT_CAPACITY','RETRY_WAIT') else 'offline'}
            if value['operation']=='notices':
                self.notice_failed[env]=True;self.publish();return
            if value['operation'] not in ('shop_buy','shop_status','shop_quote','transfer_submit','transfer_resume','manager_submit','manager_resume','external_submit','external_resume') and value.get('retryable') and env==self.environment and not self.closing and self.retry_attempt<4:
                self.retry_attempt+=1
                delay=max(float(value.get('wait',0)),min(30,5*2**(self.retry_attempt-1)))+secrets.randbelow(1001)/1000
                self.retry={'operation':value['operation'],'environment':env,'at':time.monotonic()+delay,
                            'attempt':self.retry_attempt,'params':dict(self.job.params) if self.job else {}}
                self.retry_timer.start(int(delay*1000)+1)
            value['retry_exhausted']=bool(value.get('retryable') and not self.retry)
            self.error(**value);return
        env=value['environment'];op=value['operation'];data=value['value']
        if op=='external':
            if data.get('address')!=self.settings['external'][env]['address']:return
            self.external_safety.pop(env,None)
            self.external_cache[env]=data;self.last_refresh[env]=time.monotonic();self.connections[env]={'state':'online'}
            self.request_history(env)
        elif op=='notices':self.notice_cache[env]=data;self.notice_at[env]=time.monotonic();self.notice_failed[env]=False
        elif op=='refresh':
            self.connections[env]={'state':'online'}
            self.cache[env]={**data,'at':int(time.time())};self.last_refresh[env]=time.monotonic()
            prefix=env+':'+data['info']['chain_id']+':'
            self.routes={k:v for k,v in self.routes.items() if not k.startswith(prefix)}
            for game in data.get('games',{}).get('games',[]):
                route={**game,'environment':env,'chain_id':data['info']['chain_id'],'url':self.settings['networks'][env]['url']}
                self.routes[env+':'+route['chain_id']+':'+game['game_id']]=route
        # A successful history/RPC request must not clear a failed registration,
        # signature or local storage operation. Clear only its own operation.
        self.errors.pop((env,op),None);self.select_error()
        self.retry_attempt=0
        self.publish();self.send(op,environment=env,value=data,context=value.get('context',{}))
        if op=='refresh':
            QTimer.singleShot(0,self.poll_notices);QTimer.singleShot(0,self.poll_maintenance)
    @Slot()
    def job_finished(self):
        self.publish()
        if self.closing:self.close_requested.emit()
        elif not self.retry:QTimer.singleShot(0,self.run_queued)
    def request(self,operation='refresh',environment=None,params=None,manual=False):
        if self.game_mode:return
        env=environment or self.environment
        if manual:
            if self.manual_until.get(env,0)>time.monotonic():return
            self.manual_until[env]=time.monotonic()+60;self.publish()
        item=(operation,env,params or {})
        if self.busy() or self.retry:
            if item not in self.queued and len(self.queued)<12:self.queued.append(item)
            self.publish();return
        self.begin_job(operation,env,params)
    def run_queued(self):
        if self.game_mode or self.closing or self.busy() or self.retry:return
        while self.queued:
            operation,env,params=self.queued.pop(0)
            if env not in ('polygon','solana') and env!=self.environment:continue
            try:self.begin_job(operation,env,params)
            except Exception as error:self.error(getattr(error,'code','CLIENT_ERROR'),environment=env,operation=operation)
            return
    def poll_balance(self):
        if self.closing or self.busy() or self.retry or self.queued or self.pending is not None:return
        if self.wallet and self.wallet.backed_up and self.cache.get(self.environment):self.request(params={'_background':True})
    def poll_core(self):
        if not self.closing and self.wallet and self.pending is None:self.request(params={'_background':True})
    def poll_external(self):
        if self.closing:return
        for env,profile in self.settings['external'].items():
            if profile['address']:self.request('external',env,params={'_background':True})
    def auto_refresh(self):
        self.poll_core();self.poll_external()
    def after_settings(self):
        if not self.closing:self.auto_refresh()
    def invalidate_history(self,chain):
        self.external_history[chain]={'address':self.settings['external'][chain]['address'],'rpc':self.settings['external'][chain]['rpc'],'status':'checking','items':[]};self.history_last.pop(chain,None)
        old=self.history_jobs.get(chain)
        if old and old.isRunning():old.cancel.set();self.history_pending.add(chain)
    def poll_history(self):
        if self.closing:return
        for chain,profile in self.settings['external'].items():
            if valid_address(chain,profile['address']):self.request_history(chain)
    def request_history(self,chain,force=False):
        if self.game_mode or self.closing or chain not in ('polygon','solana'):return
        profile=self.settings['external'][chain]
        if not valid_address(chain,profile['address']):return
        if chain in self.history_jobs:
            if force:self.history_pending.add(chain)
            return
        if not force and time.monotonic()-self.history_last.get(chain,-1000)<85:return
        self.history_last[chain]=time.monotonic()
        context={'_external_address':profile['address'],'_external_rpc':profile['rpc']}
        job=Job('external_history',chain,profile=dict(profile),params=context);self.history_jobs[chain]=job
        job.event.connect(self.history_event);job.finished.connect(lambda c=chain,j=job:self.history_finished(c,j));job.start();self.publish()
    def history_event(self,kind,value):
        if self.closing:return
        chain=value['environment'];profile=self.settings['external'][chain];context=value.get('context',{})
        if context.get('_external_address')!=profile['address'] or context.get('_external_rpc')!=profile['rpc']:return
        if kind in ('cached','result'):self.external_history[chain]=value['value']
        elif kind=='error':
            previous=self.external_history.get(chain) or load_cache(chain,profile)
            self.external_history[chain]={**previous,'address':profile['address'],'rpc':profile['rpc'],'status':'error','code':value['code']}
        self.publish()
    def history_finished(self,chain,job):
        if self.history_jobs.get(chain) is job:self.history_jobs.pop(chain,None)
        job.deleteLater();self.publish()
        if self.closing:
            if not self.busy() and not self.history_jobs:self.close_requested.emit()
        elif chain in self.history_pending:
            self.history_pending.discard(chain);QTimer.singleShot(0,lambda:self.request_history(chain,True))
    def proof_valid(self):return bool(self.wallet and self.backup_proof==[self.environment,self.wallet.public_key])
    def guard_replace(self):
        if self.wallet and any((model.BASE/self.environment/"transfers").glob("*/"+self.wallet.account+"/pending.json")):raise CoreError("TRANSFER_PENDING")
        if self.wallet and not self.proof_valid():raise CoreError('BACKUP_REQUIRED_FOR_REPLACE')
    def restore_name(self,wallet,entered):
        if str(entered).strip() and entered!='読み込んだドロワー':return str(entered).strip()[:60]
        known=self.settings.get('drawer_names',{}).get(self.environment+':'+wallet.account,'')
        if not known and self.wallet and self.wallet.account==wallet.account:known=self.settings['networks'][self.environment]['name']
        known=known or wallet.name
        return known if known not in ('読み込んだドロワー','マイドロワー','テスト用ドロワー') else ''
    def commit_wallet(self,wallet,name):
        self.guard_replace()
        from .resource_access import forget_wallet
        forget_wallet(self.environment,self.wallet)
        path=model.wallet_path(self.environment);old=path.read_bytes() if path.exists() else None
        name=model.drawer_name(name)
        wallet.name=name
        old_settings=json.loads(json.dumps(self.settings))
        archive=path.with_name('wallet.previous-'+secrets.token_hex(4)+'.dpapi') if old is not None else None
        if archive:atomic_write(archive,old,overwrite=False)
        try:
            wallet.save();self.settings['networks'][self.environment]['name']=name
            self.settings['networks'][self.environment]['card_style']='auto'
            self.settings.setdefault('drawer_names',{})[self.environment+':'+wallet.account]=name;model.save_settings(self.settings)
        except Exception:
            if archive is not None:os.replace(archive,path)
            else:path.unlink(missing_ok=True)
            self.settings=old_settings;raise
        (model.BASE/self.environment/'registration.json').unlink(missing_ok=True)
        self.cancel_retry();self.dispose_session(self.environment);self.cache.pop(self.environment,None)
        self.notice_cache.pop(self.environment,None);self.notice_at.pop(self.environment,None)
        self.wallet=wallet;self.pending=None;self.backup_proof=None;self.last_error=None;self.publish();self.send('wallet_saved');QTimer.singleShot(0,self.after_settings)
    @Slot(str,str)
    def invoke(self,action,raw):
        data=None
        try:
            if self.game_mode and action not in ('copy','close'):raise CoreError('GAME_ACTIVE')
            if len(raw)>32768:raise CoreError('REQUEST_TOO_LARGE')
            data=json.loads(raw);assert isinstance(data,dict)
            if action=='ready':self.loaded=True;self.publish();QTimer.singleShot(0,self.after_settings);return
            if action=='ui_ready':
                if self.loaded:self.ready.emit()
                return
            if action=='external_account':self.select_external_account(data['chain'],data['index']);return
            if action=='cancel_secret':self.pending=None;self.selected_backup=None;return
            if action=='trust':
                if not self.job:return
                if data.get('accept'):
                    info=self.job.trust_info;session=self.job.session
                    if session is None:raise CoreError('WRONG_CHAIN')
                    model.check_info(info,self.job.environment,self.settings['networks'][self.job.environment])
                    for key in ('chain_id','core_public_key','genesis_hash'):self.settings['networks'][self.job.environment][key]=info[key]
                    model.save_settings(self.settings)
                    self.job.accepted=True
                self.job.answer.set();return
            if action=='copy':
                from PySide6.QtWidgets import QApplication
                text=str(data.get('text',''));require_length=len(text)<=16384
                if not require_length:raise CoreError('CLIPBOARD_FAILED')
                QApplication.clipboard().setText(text)
                if QApplication.clipboard().text()!=text:raise CoreError('CLIPBOARD_FAILED')
                self.send('copied');return
            if action=='close':self.close_requested.emit();return
            if action=='retry_cancel':self.cancel_retry();self.queued.clear();self.publish();return
            if action=='explorer':self.explorer_requested.emit(self.environment);return
            if action=='update':self.update_requested.emit();return
            if self.maintenance_state().get('operations_disabled') and action in {'transfer_submit','transfer_resume','manager_submit','manager_resume','external_submit','external_resume','create_commit','restore_commit','reset_wallet'}:raise CoreError('BACKUP_MAINTENANCE')
            if action=='external_open':
                from PySide6.QtCore import QUrl
                from PySide6.QtGui import QDesktopServices
                from urllib.parse import urlparse
                url=str(data.get('url',''));p=urlparse(url)
                if p.scheme!='https' or p.hostname not in ('neetcoin.jp','polygonscan.com','solscan.io','explorer.solana.com','pump.fun') or p.username or p.password:raise CoreError('URL_INVALID')
                QDesktopServices.openUrl(QUrl(url));return
            if action=='view_state':
                if data.get('active_tab') in ('polygon','solana','nee'):self.settings['active_tab']=data['active_tab']
                if data.get('language') in ('ja','en','es','ko','zh','ru'):
                    self.settings['language']=data['language'];self.settings['language_selected']=True
                model.save_settings(self.settings);self.publish();return
            if action in ('external_quote','external_submit','external_status','external_resume','external_fee_check','external_max'):
                chain=data['chain']
                if chain not in ('polygon','solana'):raise CoreError('WRONG_CHAIN')
                from .external_safety import warning
                if warning(self.snapshot(),chain):raise CoreError('EXTERNAL_PROTOCOL_CHANGED')
                if action in ('external_submit','external_resume') and (self.busy() or self.retry):raise CoreError('CLIENT_BUSY')
                self.request(action,chain,params=data);return
            if action in ('refresh','auto_refresh','external_refresh','external_history_refresh','history','blocks','block','history_detail','transfer_quote','transfer_submit','transfer_status','transfer_resume','transfer_discard','blocks_search','manager_aliases','manager_quote','manager_submit','manager_status','manager_resume','manager_discard'):
                if action=='refresh':self.request(manual=True)
                elif action=='auto_refresh':
                    if self.wallet:self.request()
                elif action=='external_refresh':self.request('external',data['chain'],manual=True)
                elif action=='external_history_refresh':self.request_history(data['chain'],True)
                else:self.request(action,params=data)
                return
            if self.busy():raise CoreError('CLIENT_BUSY')
            if action=='rename_drawer':
                if not self.wallet:raise CoreError('WALLET_MISSING')
                if data.get('environment')!=self.environment or data.get('account')!=self.wallet.account:raise CoreError('WRONG_CHAIN')
                name=model.drawer_name(data.get('name'))
                path=model.wallet_path(self.environment);old=path.read_bytes();old_name=self.wallet.name
                updated=json.loads(json.dumps(self.settings));updated['networks'][self.environment]['name']=name
                updated.setdefault('drawer_names',{})[self.environment+':'+self.wallet.account]=name
                try:
                    self.wallet.name=name;self.wallet.save();model.save_settings(updated)
                except Exception:
                    self.wallet.name=old_name;atomic_write(path,old);raise
                self.settings=updated;self.errors.pop((self.environment,'rename_drawer'),None);self.select_error();self.publish();self.send('drawer_renamed');return
            if action=='settings':
                wanted=data.get('environment',self.environment)
                if wanted not in ('production','test'):raise CoreError('WRONG_CHAIN')
                if model.TEST_PROFILE and wanted!='test':raise CoreError('TEST_PROFILE_ONLY')
                updated=json.loads(json.dumps(self.settings))
                for env in ('production','test'):
                    if 'networks' in data:
                        url=str(data['networks'][env]['url']).strip()
                        if url:model.validate_url(url,env)
                        updated['networks'][env]['url']=url
                for key in ('language','active_tab'):
                    if key in data:updated[key]=data[key]
                updated['selected']=wanted
                model.save_settings(updated)
                for env in ('production','test'):
                    if updated['networks'][env]['url']!=self.settings['networks'][env]['url']:
                        self.dispose_session(env);self.cache.pop(env,None)
                self.cancel_retry()
                self.queued.clear();self.settings=updated;self.environment=wanted;self.pending=None;self.backup_proof=None;self.last_error=None
                self.load_wallet();self.select_error();self.publish();self.send('saved');QTimer.singleShot(0,self.after_settings);return
            if action=='reset_pin':
                env=data.get('environment')
                if env not in ('production','test'):raise CoreError('WRONG_CHAIN')
                for key in ('chain_id','core_public_key','genesis_hash'):self.settings['networks'][env][key]=''
                model.save_settings(self.settings);self.cancel_retry();self.dispose_session(env);self.cache.pop(env,None);self.errors.pop((env,'refresh'),None);self.select_error();self.manual_until[env]=0;self.publish()
                if env==self.environment:QTimer.singleShot(0,self.after_settings)
                return
            if action=='external_settings':
                chain=data['chain'];address=data['address'].strip();rpc=data['rpc'].strip()
                if not valid_address(chain,address):raise CoreError('PUBLIC_ADDRESS_INVALID')
                model.validate_url(rpc,'production')
                updated=json.loads(json.dumps(self.settings));updated['external'][chain].update(address=address,rpc=rpc)
                model.save_settings(updated);self.settings=updated;self.connections.pop(chain,None);self.external_cache.pop(chain,None);self.invalidate_history(chain);self.request_history(chain,True);self.publish();self.send('saved');QTimer.singleShot(0,lambda:self.request('external',chain));return
            if action=='card_style':
                tone=data['value'];entry=self.cache.get(self.environment,{}).get('account')
                if not entry:raise CoreError('UNAVAILABLE')
                eligible=[key for key,minimum in model.TONES if int(entry['balance'])>=minimum*10**entry['decimals']]
                if tone!='auto' and tone not in eligible:raise CoreError('UNAVAILABLE')
                self.settings['networks'][self.environment]['card_style']=tone;model.save_settings(self.settings);self.publish();self.send('saved');return
            if action=='backup':
                if not self.wallet:raise CoreError('WALLET_MISSING')
                path,_=QFileDialog.getSaveFileName(self.parent(),'暗号化バックアップを保存',str(Path.home()/('nee-drawer-'+self.environment+'.nlck')),'Nee Light Chain backup (*.nlck)')
                if not path:return
                path=str(Path(path).with_suffix('.nlck'))
                from . import recovery
                companion=recovery.export_drawer(self.wallet,data['password'],self.settings['networks'][self.environment]['name'],path)
                self.backup_proof=[self.environment,self.wallet.public_key];self.wallet.backed_up=True;self.wallet.save()
                # Hand off synchronously to the local sheet only, never serialize a key in replies.
                self.key_offer=('nee:'+self.environment,path,companion)
                try:self.send('backup_saved')
                finally:self.key_offer=None
                return
            if action=='show_seed':
                if not self.wallet:raise CoreError('WALLET_MISSING')
                indices=sorted(secrets.SystemRandom().sample(range(24),3))
                self.pending={'wallet':self.wallet,'indices':indices,'existing':True}
                self.send('existing_seed',seed=self.wallet.seed(),account=self.wallet.account,indices=indices);return
            if action=='confirm_seed':
                if not self.pending or not self.pending.get('existing') or not data.get('confirmed'):raise CoreError('BACKUP_REQUIRED')
                groups=self.wallet.seed().split()
                if [groups[i] for i in self.pending['indices']]!=[str(x).strip().lower() for x in data.get('answers',[])]:raise CoreError('BACKUP_REQUIRED')
                self.wallet.backed_up=True;self.wallet.save();self.pending=None;self.publish();self.send('wallet_saved');return
            if action=='create_begin':
                self.guard_replace();wallet=model.Wallet(self.environment,secrets.token_bytes(32),True)
                indices=sorted(secrets.SystemRandom().sample(range(24),3))
                self.pending={'kind':'new','wallet':wallet,'indices':indices,'name':str(data.get('name','マイドロワー'))[:60]}
                self.send('new_seed',seed=wallet.seed(),account=wallet.account,indices=indices);return
            if action=='create_commit':
                if not self.pending or self.pending.get('kind')!='new' or not data.get('confirmed'):raise CoreError('BACKUP_REQUIRED')
                pending=self.pending;groups=pending['wallet'].seed().split()
                if [groups[i] for i in pending['indices']]!=[str(x).strip().lower() for x in data.get('answers',[])]:raise CoreError('BACKUP_REQUIRED')
                self.commit_wallet(pending['wallet'],pending['name']);return
            if action=='restore_seed':
                self.guard_replace();wallet=model.wallet_from_seed(self.environment,data['seed'])
                self.pending={'kind':'restore','wallet':wallet,'name':self.restore_name(wallet,data.get('name',''))}
                self.send('restore_review',account=wallet.account,public_key=wallet.public_key,name=self.pending['name']);return
            if action=='select_backup':
                path,_=QFileDialog.getOpenFileName(self.parent(),'バックアップを選択',str(Path.home()),'Nee Light Chain backup (*.nlck);;旧バックアップ (*.json)')
                if path:self.selected_backup=Path(path);self.send('backup_selected',filename=self.selected_backup.name)
                return
            if action=='restore_file':
                self.guard_replace()
                if not self.selected_backup:raise CoreError('BACKUP_INVALID')
                if self.selected_backup.stat().st_size>16384:raise CoreError('BACKUP_INVALID')
                if data.get('use_key') is True:
                    from . import recovery
                    from .recovery_ui import choose_key
                    key=choose_key(self.parent(),'nee')
                    if not key:return
                    wallet=recovery.load_pair('nee:'+self.environment,self.selected_backup,key)
                else:wallet=model.backup_decrypt(self.selected_backup.read_bytes(),data['password'],self.environment)
                self.pending={'kind':'restore','via_key':data.get('use_key') is True,'wallet':wallet,'name':self.restore_name(wallet,data.get('name',''))}
                self.send('restore_review',account=wallet.account,public_key=wallet.public_key,name=self.pending['name']);return
            if action=='restore_commit':
                if not self.pending or self.pending.get('kind')!='restore' or not data.get('confirmed'):raise CoreError('BACKUP_REQUIRED')
                via_key=self.pending.get('via_key',False)
                self.commit_wallet(self.pending['wallet'],data.get('name',self.pending['name']))
                if via_key:self.send('renew_backup')
                return
            if action=='reset_wallet':
                self.guard_replace()
                if not self.wallet or not data.get('confirmed'):raise CoreError('BACKUP_REQUIRED')
                from .resource_access import forget_wallet
                forget_wallet(self.environment,self.wallet)
                path=model.wallet_path(self.environment);shutil.copy2(path,path.with_name('wallet.previous-'+secrets.token_hex(4)+'.dpapi'))
                path.unlink();(model.BASE/self.environment/'registration.json').unlink(missing_ok=True)
                self.cancel_retry();self.dispose_session(self.environment);self.cache.pop(self.environment,None);self.wallet=None;self.backup_proof=None;self.publish();self.send('wallet_saved');return
            raise CoreError('UNAVAILABLE')
        except Exception as error:
            context={'flow_id':data.get('flow_id')} if action.startswith('manager_') and isinstance(data,dict) else {}
            self.error(getattr(error,'code','LOCAL_STORAGE_FAILED' if isinstance(error,OSError) else 'CLIENT_ERROR'),environment=self.environment,operation=action,context=context)
    def pause_for_game(self,recovery=False):
        if self.maintenance_state().get('game_start_blocked') and not recovery:raise CoreError('BACKUP_GAME_START_STOPPED')
        if self.foreground_busy() or self.pending is not None or self.has_pending_activity(include_games=not recovery):
            raise CoreError('CLIENT_BUSY')
        self.game_mode=True;self.cancel_retry();self.queued.clear();self.history_pending.clear()
        for timer in (self.auto_timer,self.balance_timer,self.notice_timer,self.external_timer,self.history_timer):timer.stop()
        for job in self.history_jobs.values():job.cancel.set()
        if self.busy():self.job.cancel.set();self.job.answer.set()
        from .diagnosis import event
        event('wallet_updates_paused')
    def resume_after_game(self):
        if not self.game_mode or self.closing:return
        self.game_mode=False
        for timer in (self.auto_timer,self.balance_timer,self.notice_timer,self.external_timer,self.history_timer):timer.start()
        from .diagnosis import event
        event('wallet_updates_resumed')
        self.publish();QTimer.singleShot(0,self.auto_refresh);QTimer.singleShot(0,self.poll_history)
    def shutdown(self):
        self.closing=True;self.maintenance_timer.stop()
        if self.maintenance_job:self.maintenance_job.stop.set()
        self.pending=None;self.selected_backup=None;self.cancel_retry();self.auto_timer.stop();self.balance_timer.stop();self.notice_timer.stop();self.external_timer.stop();self.history_timer.stop();self.queued.clear()
        for job in self.history_jobs.values():job.cancel.set()
        if self.busy():self.job.cancel.set();self.job.answer.set();return False
        if self.history_jobs or self.maintenance_job:return False
        for s in self.sessions.values():s.close()
        self.sessions.clear();return True
