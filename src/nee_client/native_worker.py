"""Common paid native-game boundary: approved courses, durable requests, certified return.

Downloaded code supplies a course identifier and a bounded input trace only.
It cannot request an amount, sign a command, or declare its own payout.
"""
import queue,time,re
from nee_core.protocol import require,CoreError,write_json,decode,check_envelope,digest
from .slot_worker import SlotWorker,TRANSIENT
from .game_runtime import connect
from .nlsc_client import check_compatibility
from .package_runtime import journal
from .game_packages import PreviewPackages,read_json,version_tuple
from .round_records import clear_course,recent_round_ids

class NativeWorker(SlotWorker):
 def __init__(self,*args,package=None,root=None,**kwargs):
  super().__init__(*args,**kwargs);self.package=package;self.root=root;self.round=None;self.maintenance=False;self.cleared_courses=set()
 def journal(self):return journal(self.app_id,self.profile['chain_id'],self.wallet.account,self.environment)
 def read_contract(self,b):
  try:return self.package_contract(b)
  except (OSError,ValueError,TypeError,KeyError):raise CoreError('GAME_PACKAGE_INVALID') from None
 def package_contract(self,b):
  m=b.get('module');require(m and m['rules'].get('host',{}).get('schema')==1,'GAME_MODULE_NOT_REGISTERED')
  pin=self.journal().with_name('package.json')
  if b.get('play') and pin.exists():self.package=PreviewPackages(self.root,environment=self.environment).installed(self.app_id,read_json(pin)['hash'])
  require(self.package and self.package['ui'].get('contract_hash')==b['module_hash'],'GAME_PACKAGE_MODULE_MISMATCH')
  inventory=read_json(self.package['path']/'installed.json')['files']
  require(inventory.get(self.package['ui'].get('simulation'))==m['rules']['simulation_sha256'],'GAME_PACKAGE_MODULE_MISMATCH')
  courses=m['rules']['courses'];require(type(courses) is dict and 1<=len(courses)<=16 and all(type(k) is str and type(v) is int and 0<v<=m['limits']['deposit_neeco'] for k,v in courses.items()),'GAME_MODULE_FORMAT')
  return m
 def augment_play(self,p,row):pass
 def action_types(self):return set((self.contract or {}).get('actions',('begin','finish')))
 def execute(self,kind,data):
  require(kind=='nlsc.deposit' and not self.play,'GAME_ACTION_NOT_ALLOWED')
  write_json(self.journal().with_name('package.json'),{'hash':self.package['hash']})
  return super().execute(kind,data)
 def save(self,kind,signed):
  super().save(kind,signed)
  if self.round:
   b=signed['body']
   if kind=='main':self.round['play_id']=b['data']['play_id']
   elif b['type']=='begin':self.round['begin_request']=digest(signed)
   elif b['type']=='finish':self.round['result_request']=digest(signed)
   self.save_round()
 def save_round(self):write_json(self.journal().with_name('round.json'),self.round)
 def signed_receipt(self,ident):
  b=check_envelope(self.profile['core_public_key'],'nlsc-receipt',self.session.api('GET','/api/v1/client/nlsc/receipts/'+ident))
  require(b['chain_id']==self.profile['chain_id'] and b['request_id']==ident and b['app_id']==self.app_id and b['play_id']==self.round['play_id'],'COMMAND_RECEIPT_INVALID')
  return b
 def supports_course_clears(self):
  return bool(self.package and version_tuple(self.package['ui']['version']) >= (1, 0, 0))
 def clear_course(self,proof):
  if not self.package['ui'].get('contract_hash'):return None
  return clear_course(proof,self.profile,self.wallet.account,self.app_id,contract_hash=self.package['ui']['contract_hash'])
 def remember_clear(self,proof):
  course=self.clear_course(proof)
  if course is None or course in self.cleared_courses:return
  self.cleared_courses.add(course)
  try:write_json(self.journal().with_name('clear-'+course+'.json'),proof)
  except OSError:pass
 def restore_clears(self):
  if not self.package or not self.contract:return
  for course in self.contract['rules']['courses']:
   if not re.fullmatch('[a-z][a-z0-9_]{0,31}',course):continue
   path=self.journal().with_name('clear-'+course+'.json')
   try:
    if path.is_file():self.remember_clear(read_json(path))
   except (CoreError,OSError,KeyError,TypeError,ValueError):continue
  if self.stop.is_set():return
  # A recent settled round can unlock replay after the wallet is restored.
  # Older, pruned sidechain rounds may be available from the on-device proof.
  try:
   for play_id in recent_round_ids(self.session,self.app_id):
    if self.stop.is_set():return
    try:self.remember_clear(self.session.api('GET','/api/v1/client/nlsc/rounds/'+play_id))
    except CoreError as error:
     if error.code not in ('PLAY_NOT_FOUND','HISTORY_PRUNED'):raise
  except (CoreError,OSError,KeyError,TypeError,ValueError):pass
 def emit_view(self,state='active',code=None):
  b=self.last_snapshot or {};av=b.get('availability') or {}
  round_public=None
  if self.round:
   round_public={k:self.round[k] for k in ('token','course','status','seed','result') if k in self.round}
  finance={'status':'maintenance' if self.maintenance else 'ready','code':code or '',
   'availability':{k:av[k] for k in ('code','start_allowed','timestamp','players','max_players') if k in av},'round':round_public}
  if self.cleared_courses:finance['cleared_courses']=sorted(self.cleared_courses)
  network={'balance':b.get('wallet_balance','0'),'height':b.get('main_height',0),'decimals':self.session.info['decimals'] if self.session else 2,'code':'RUNNING'}
  self.state.emit({'state':state,'code':code or '', 'network':network,'finance':finance})
 def snapshot(self,emit=True):
  data=super().snapshot(False)
  if emit:self.emit_view()
  return data
 def check_paid(self):
  if not self.round or not self.round.get('result_request') or self.round.get('status')=='paid':return
  receipt=self.signed_receipt(self.round['result_request'])
  if receipt['status']!='COMMITTED':return
  row=receipt['result'];result=row.get('last_result') or {}
  require(row['closed'] and row['game_state'].get('complete') and result.get('proof',{}).get('body',{}).get('command_hash')==self.round['result_request'],'NLSC_STATE_INVALID')
  proof=self.session.api('GET','/api/v1/client/nlsc/rounds/'+self.round['play_id'])
  final=check_envelope(self.profile['core_public_key'],'nlsc-round',proof)
  p=final['play'];require(final['chain_id']==self.profile['chain_id'] and p['account']==self.wallet.account and p['app_id']==self.app_id,'WRONG_CHAIN')
  if p['status']!='NLSC_CLOSED':return
  require(p['summary']['earned']==row['earned'] and p['summary']['spent']==row['spent'] and p['summary']['held']==row['held'],'NLSC_ESCROW_MISMATCH')
  safe={k:result[k] for k in ('apples','gold','poo_hits','pink','points','perfect','festival','total','survived')}
  safe.update(payout=p['earned'],spent=p['spent'],decimals=self.session.info['decimals'])
  self.round.update(status='paid',result=safe);self.save_round()
  if self.supports_course_clears():self.remember_clear(proof)
  self.snapshot(False)
 def begin_round(self,value):
  require(type(value) is dict and set(value)=={'course','token'} and type(value['token']) is str and re.fullmatch('[0-9a-f]{32}',value['token']),'GAME_ACTION_INVALID')
  self.snapshot(False);require(not self.presentation_error,self.presentation_error or 'GAME_MODULE_FORMAT')
  courses=self.contract['rules']['courses'];require(value['course'] in courses,'GAME_COURSE_INVALID')
  if self.round and self.round['token']==value['token']:
   require(self.round['course']==value['course'],'GAME_ACTION_INVALID');self.resume_begin();return
  require(not self.play and (not self.round or self.round.get('status')=='paid'),'GAME_PREVIOUS_SETTLING')
  require(self.availability['start_allowed'],'NLSC_MAINTENANCE')
  if self.lease['deadline']-self.availability['timestamp']<600:
   self.session.api('POST','/api/v1/client/app-session',{'app_id':self.app_id,'instance':self.instance,'action':'release','session_id':self.sid})
   self.acquire()
  self.round={**value,'status':'depositing'};self.save_round()
  self.execute('nlsc.deposit',{'app_id':self.app_id,'amount':str(courses[value['course']]*10**self.session.info['decimals']),'session_id':self.sid,'deadline':self.lease['deadline'],'epoch':self.availability['epoch']})
  self.resume_begin()
 def resume_begin(self):
  if self.round.get('status') in ('playing','result_pending','paid'):return
  require(self.play and self.play['play_id']==self.round.get('play_id'),'SLOT_DEPOSIT_REQUIRED')
  if not self.round.get('begin_request'):self.game_command('begin')
  else:require(self.resolve(post=True),'SLOT_PENDING')
  b=self.signed_receipt(self.round['begin_request']);require(b['status']=='COMMITTED','SLOT_PENDING')
  result=b['result']['last_result'];require(result['operation']=='begin' and result['mode']==self.round['course'] and type(result['seed']) is int,'NLSC_STATE_INVALID')
  self.round.update(status='playing',seed=result['seed']);self.save_round();self.emit_view()
 def result_round(self,value):
  require(type(value) is dict and set(value)=={'token','trace'} and self.round and value['token']==self.round['token'],'GAME_ACTION_INVALID')
  trace=value['trace'];require(type(trace) is dict and set(trace)=={'ticks','inputs'} and type(trace['ticks']) is int and 1<=trace['ticks']<=9600 and type(trace['inputs']) is str and len(trace['inputs'])<=6400,'GAME_REPLAY_SIZE')
  trace_hash=digest(trace)
  require(not self.round.get('trace_hash') or self.round['trace_hash']==trace_hash,'GAME_ACTION_INVALID')
  if self.round.get('status')=='paid':self.emit_view();return
  require(self.round.get('status') in ('playing','result_pending'),'GAME_ACTION_INVALID')
  self.round.update(status='result_pending',trace_hash=trace_hash,trace=trace);self.save_round()
  if not self.round.get('result_request'):self.game_command('finish',trace)
  else:require(self.resolve(post=True),'SLOT_PENDING')
  self.check_paid();self.emit_view()
 def resolve(self,*args,**kwargs):
  try:return super().resolve(*args,**kwargs)
  except CoreError as error:
   if error.code=='GAME_RESULT_TOO_EARLY' and self.round and not self.journal().exists():
    self.round.pop('result_request',None);self.save_round()
   raise
 def acquire(self):
  lease=self.session.api('POST','/api/v1/client/app-session',{'app_id':self.app_id,'instance':self.instance,'action':'acquire','session_id':''})
  require(lease['account']==self.wallet.account and lease['app_id']==self.app_id,'WRONG_CHAIN')
  self.lease=lease;self.sid=lease['session_id'];self.joined=True;self.owned=True
  write_json(self.journal().with_name('lease.json'),{'instance':self.instance,'session_id':self.sid})
 def finish_return(self,*args,**kwargs):
  done=super().finish_return(*args,**kwargs)
  if done:self.journal().with_name('package.json').unlink(missing_ok=True)
  return done
 def run(self):
  self.state.emit({'state':'connecting'})
  try:
   require(self.environment in ('test', 'production'),'SLOT_TEST_ONLY');self.session=connect(self.environment,self.profile,self.wallet,self.stop);check_compatibility(self.session.info)
   require(self.session.info.get('compatibility',{}).get('action_replay')==1,'CLIENT_UPDATE_REQUIRED')
   self.load_cache();self.snapshot(False)
   path=self.journal().with_name('round.json')
   if path.exists():self.round=read_json(path)
   if self.journal().exists():require(self.resolve(post=True),'SLOT_PENDING');self.snapshot(False)
   if self.close_only or self.play:
    require(not self.play or self.owned,'APP_ALREADY_ACTIVE');self.finish_return();return
   require(not self.presentation_error,self.presentation_error or 'GAME_MODULE_FORMAT')
   self.round=None
   # Older packages neither need nor consume replay state.
   self.maintenance=self.availability['code'] in ('MAINTENANCE','MAINTENANCE_EXTENDED','START_RESTRICTED')
   if self.maintenance:
    self.emit_view()
    if self.supports_course_clears():self.restore_clears();self.emit_view()
    self.stop.wait(185);self.finish_return();return
   require(self.availability['start_allowed'],'NLSC_MAINTENANCE');self.acquire();self.snapshot()
   renew=time.monotonic()+20;refresh=time.monotonic()+3
   if self.supports_course_clears():self.restore_clears();self.emit_view()
   while not self.stop.is_set():
    try:
     if time.monotonic()>=renew:
      self.lease=self.session.api('POST','/api/v1/client/app-session',{'app_id':self.app_id,'instance':self.instance,'action':'renew','session_id':self.sid});renew=time.monotonic()+20
     if time.monotonic()>=refresh:
      if self.journal().exists():self.resolve(post=True,seconds=3)
      self.snapshot(False)
      if self.round and self.round.get('status')=='depositing' and self.play:self.resume_begin()
      if self.round and self.round.get('status')=='result_pending' and not self.round.get('result_request'):
       self.result_round({'token':self.round['token'],'trace':self.round['trace']})
      self.check_paid();self.emit_view();refresh=time.monotonic()+5
     try:kind,value=self.actions.get(timeout=.2)
     except queue.Empty:continue
     if kind=='choose':self.begin_round(value)
     elif kind=='result':self.result_round(value)
     elif kind=='check':self.resolve(post=True);self.snapshot()
     else:raise CoreError('GAME_ACTION_NOT_ALLOWED')
    except (CoreError,OSError) as error:
     code=getattr(error,'code','LOCAL_STORAGE_FAILED');self.emit_view('action_error',code)
     if code in TRANSIENT or code in ('SLOT_PENDING','GAME_RESULT_TOO_EARLY'):
      time.sleep(.5);continue
     if code in ('ACCOUNT_DAILY_SPEND_LIMIT','ACCOUNT_DAILY_REWARD_LIMIT','INSUFFICIENT_BALANCE') and not self.play:
      self.round=None;continue
     self.stop.set()
   self.finish_return()
  except Exception as error:
   self.result_state='error';self.emit_view('error',getattr(error,'code','NETWORK_ERROR'))
   if self.session and self.owned:self.finish_return(seconds=12)
  finally:
   if self.session:
    try:
     if self.joined:self.session.api('POST','/api/v1/client/app-session',{'app_id':self.app_id,'instance':self.instance,'action':'release','session_id':self.sid})
    except Exception:pass
    self.session.close()
