"""Bounded recent history from the configured public-chain RPC only.

Polygon: ERC-20 Transfer for NTT and Bor LogTransfer for native POL.
Solana: finalized owner/token-account signatures and parsed instructions.
No explorer API, credentials, signing, or submission. Not an archival index.
"""
import hashlib,json,re,time,threading
from datetime import datetime,timezone
import httpx
from nee_core.protocol import CoreError,require,write_json,decode
from . import model,history_store
from .external import Reader,NTT,NEET,B58,valid_address

SYSTEM='11111111111111111111111111111111'
TOKEN_PROGRAMS={'TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA','TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb'}
POL_NATIVE='0x0000000000000000000000000000000000001010'
TRANSFER='0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef'
POL_TRANSFER='0xe6497e3ee548a3372136af2fcb0696db31fc6cf20260707645068bd3fe97f3c4'
MAX_ROWS=10;MAX_TX=20;MAX_LOG_CALLS=28;MAX_WINDOWS=6;MAX_LOG_ROWS=1500
POLYGON_SPAN=10000
REQUEST_INTERVAL=.15

def numeric(value,bits=256):
    require(type(value) is int or type(value) is str and re.fullmatch('[0-9]{1,78}',value) is not None,'EXTERNAL_HISTORY_INVALID')
    require(type(value) is not bool and 0<=int(value)<2**bits,'EXTERNAL_HISTORY_INVALID');return int(value)

def hex_number(value,bits=256):
    require(type(value) is str and re.fullmatch('0x[0-9a-fA-F]{1,64}',value) is not None,'EXTERNAL_HISTORY_INVALID')
    n=int(value,16);require(n<2**bits,'EXTERNAL_HISTORY_INVALID');return n

def topic_address(value):
    require(type(value) is str and re.fullmatch('0x0{24}[0-9a-fA-F]{40}',value) is not None,'EXTERNAL_HISTORY_INVALID');return '0x'+value[-40:]

def address_topic(value):return '0x'+value[2:].lower().rjust(64,'0')

def timestamp(value):
    if type(value) is int:return value
    require(type(value) is str and len(value)<80,'EXTERNAL_HISTORY_INVALID')
    try:
        d=datetime.fromisoformat(value.replace('Z','+00:00'));require(d.tzinfo is not None,'EXTERNAL_HISTORY_INVALID');return int(d.timestamp())
    except (ValueError,OverflowError):raise CoreError('EXTERNAL_HISTORY_INVALID') from None

def tx_valid(chain,tx):
    return type(tx) is str and (bool(re.fullmatch('0x[0-9a-fA-F]{64}',tx)) if chain=='polygon' else 64<=len(tx)<=88 and all(c in B58 for c in tx))

def movement(chain,owner,asset,raw,decimals,source,destination,at,txid,index):
    require(asset in (('NTT','POL') if chain=='polygon' else ('NEET','SOL')),'EXTERNAL_HISTORY_INVALID')
    require(type(decimals) is int and 0<=decimals<=36 and tx_valid(chain,txid),'EXTERNAL_HISTORY_INVALID')
    require(valid_address(chain,source) and valid_address(chain,destination),'EXTERNAL_HISTORY_INVALID')
    own=lambda a:a.lower()==owner.lower() if chain=='polygon' else a==owner
    if not (own(source) or own(destination)) or not raw:return None
    return {'id':txid+':'+asset+':'+str(index),'asset':asset,'amount':model.format_amount(numeric(raw),decimals),
        'direction':'self' if own(source) and own(destination) else 'out' if own(source) else 'in',
        'from':source,'to':destination,'time':timestamp(at),'txid':txid}

def trim(items,now):
    unique={}
    for row in items:
        if row and type(row.get('time')) is int and 0<=row['time']<=now+300:unique[row['id']]=row
    return sorted(unique.values(),key=lambda x:(x['time'],x.get('block',0),x.get('log_index',0),x['id']),reverse=True)[:MAX_ROWS]

def cache_path(chain,profile):return history_store.directory(chain,profile)/'state.json'

def load_cache(chain,profile):
    store=history_store.Store(chain,profile).load()
    if not store.manifest:return {}
    state=store.state
    return {'chain':chain,'address':profile['address'],'rpc':profile['rpc'],'at':store.last_success,'status':state.get('status','partial'),'scope':state.get('scope',{}),'polygon_progress':state.get('polygon_progress',{}),'items':trim(store.items,int(time.time())),'accounts':state.get('accounts',[]),'note':state.get('note','')}

class HistoryReader:
    def __init__(self,chain,profile,transport=None,rpc_transport=None,cancel=None):
        require(chain in ('polygon','solana') and valid_address(chain,profile.get('address','')),'PUBLIC_ADDRESS_INVALID')
        self.chain=chain;self.profile={k:profile[k] for k in ('address','rpc')};self.address=profile['address'];self.cancel=cancel or threading.Event();self.now=int(time.time());self.cut=self.now-history_store.HISTORY_DAYS*86400
        self.started=time.perf_counter();self.cpu_started=time.thread_time();self.deadline=time.monotonic()+30
        self.reader=Reader(chain,profile,transport=rpc_transport or transport);self.store=history_store.Store(chain,self.profile,self.now).load();self.cache=self.store.state;self.all_rows=list(self.store.items)
        self.progress={};self.sol_progress={};self.scope=dict(self.cache.get('scope',{})) if type(self.cache.get('scope')) is dict else {};self.partial=False;self.notes=[];self.accounts=[];self.calls=0;self.last_request=0.0;self.confirmed=False;self.headers={}
        seen=self.cache.get('solana_seen',{});self.seen={k:v for k,v in seen.items() if tx_valid('solana',k) and type(v) is int and v>=self.cut} if type(seen) is dict else {}
    def preview(self):return self.value('checking')
    def close(self):self.reader.close()
    def check(self):
        require(not self.cancel.is_set(),'HISTORY_CANCELLED');require(time.monotonic()<self.deadline,'HISTORY_BUDGET')
    def rpc(self,method,params):
        self.check();require(self.calls<48,'HISTORY_BUDGET');delay=REQUEST_INTERVAL-(time.monotonic()-self.last_request)
        if delay>0:require(not self.cancel.wait(delay),'HISTORY_CANCELLED')
        self.check();self.calls+=1;self.last_request=time.monotonic();self.reader.http.timeout=httpx.Timeout(max(.2,min(5,self.deadline-time.monotonic())))
        return self.reader.rpc(method,params)
    def header(self,n):
        if n not in self.headers:self.headers[n]=self.rpc('eth_getBlockByNumber',[hex(n),False])
        v=self.headers[n];require(type(v) is dict and hex_number(v.get('number'),64)==n and tx_valid('polygon',v.get('hash')),'EXTERNAL_HISTORY_INVALID');hex_number(v.get('timestamp'),64);return v
    def polygon(self):
        require(self.rpc('eth_chainId',[])=='0x89','WRONG_CHAIN');head=self.rpc('eth_getBlockByNumber',['finalized',False]);require(type(head) is dict,'EXTERNAL_HISTORY_INVALID');tip=hex_number(head.get('number'),64);self.headers[tip]=head;self.header(tip)
        saved=self.cache.get('polygon_progress',{});valid=type(saved) is dict and all(type(saved.get(k)) is int for k in ('head','next','span')) and 0<=saved['head']<=tip and -1<=saved['next']<=saved['head'] and 1<=saved['span']<=POLYGON_SPAN
        state={k:saved[k] for k in ('head','next','span')} if valid else {'head':tip,'next':tip,'span':POLYGON_SPAN};state['version']=2;state['prefer_head']=bool(saved.get('prefer_head')) if valid else False
        decimals=hex_number(self.rpc('eth_call',[{'to':NTT,'data':'0x313ce567'},hex(tip)]),8);require(decimals<=36,'EXTERNAL_HISTORY_INVALID')
        owner=address_topic(self.address);pol=address_topic(POL_NATIVE);filters=[(NTT,[TRANSFER,owner],'NTT'),(NTT,[TRANSFER,None,owner],'NTT'),(POL_NATIVE,[POL_TRANSFER,pol,owner],'POL'),(POL_NATIVE,[POL_TRANSFER,pol,None,owner],'POL')]
        calls=0;windows=0;limited=False;any_success=False
        while windows<MAX_WINDOWS and calls+4<=MAX_LOG_CALLS and time.monotonic()<self.deadline-6 and self.calls<40:
            if state['head']<tip and (state['next']<0 or state['prefer_head']):lane='head';start=state['head']+1;end=min(tip,start+state['span']-1)
            elif state['next']>=0:lane='backfill';end=state['next'];start=max(0,end-state['span']+1)
            elif state['head']<tip:lane='head';start=state['head']+1;end=min(tip,start+state['span']-1)
            else:break
            pending={};complete=True;retry=False
            for contract,topics,asset in filters:
                try:
                    calls+=1;logs=self.rpc('eth_getLogs',[{'address':contract,'fromBlock':hex(start),'toBlock':hex(end),'topics':topics}]);require(type(logs) is list and len(logs)<=MAX_LOG_ROWS,'EXTERNAL_HISTORY_INVALID');any_success=True
                    for log in logs:
                        value=parse_polygon_log(log,self.address,asset,start,end,decimals)
                        if value:pending[value['id']]=value
                except (CoreError,KeyError,ValueError,TypeError) as error:
                    if getattr(error,'code','')=='HISTORY_CANCELLED':raise
                    complete=False;retry=True
            if not complete:
                if pending and len({v['block'] for v in pending.values()})<=12:
                    for value in pending.values():
                        try:
                            info=self.header(value['block']);require(info['hash'].lower()==value['block_hash'],'EXTERNAL_HISTORY_INVALID');value['time']=hex_number(info['timestamp'],64)
                            if self.cut<=value['time']<=self.now+300:self.all_rows.append(value);self.confirmed=True
                        except (CoreError,KeyError,TypeError,ValueError) as e:
                            if getattr(e,'code','')=='HISTORY_CANCELLED':raise
                    self.partial=True;self.notes.append('一部の履歴を取得できませんでした。未確認の範囲は次回再確認します。');limited=True;break
                if state['span']>1:state['span']=1 if state['span']<=16 else state['span']//4;continue
                limited=True;break
            # A dense range must be made smaller before its checkpoint can move.
            if len({v['block'] for v in pending.values()})>12:
                if state['span']>1:state['span']=max(1,state['span']//4);continue
                self.partial=True;self.notes.append('取引件数が取得上限を超えています。詳細はエクスプローラーで確認してください。');break
            rows=[]
            try:
                for value in pending.values():
                    info=self.header(value['block']);require(info['hash'].lower()==value['block_hash'],'EXTERNAL_HISTORY_INVALID');value['time']=hex_number(info['timestamp'],64)
                    if self.cut<=value['time']<=self.now+300:rows.append(value)
                begin=self.header(start);finish=self.header(end);from_time=hex_number(begin['timestamp'],64);to_time=hex_number(finish['timestamp'],64)
            except (CoreError,KeyError,TypeError,ValueError) as error:
                if getattr(error,'code','')=='HISTORY_CANCELLED':raise
                limited=True;break
            self.all_rows.extend(rows);windows+=1;self.confirmed=True
            earliest=self.scope.get('from_time');self.scope.update(from_time=max(self.cut,min(earliest if type(earliest) is int else from_time,from_time)),to_time=max(self.scope.get('to_time',0),to_time),from_height=min(self.scope.get('from_height',start),start),to_height=max(self.scope.get('to_height',end),end),log_calls=calls)
            if lane=='head':state['head']=end;state['prefer_head']=False
            else:state['next']=-1 if from_time<=self.cut or start==0 else start-1;state['prefer_head']=True
        self.progress=state;self.scope['contiguous']=state['head']==tip
        continuing=state['next']>=0 or state['head']<tip;self.partial=continuing or limited or self.partial
        if continuing:self.notes.append('1週間分を確認中です。次回更新で続きから取得します。続きはエクスプローラーでも確認できます。')
        if limited:self.notes.append('今回の取得上限に達したため、確認済みの履歴を表示しています。')
        require(self.confirmed or self.store.manifest,'EXTERNAL_HISTORY_UNAVAILABLE')
    def solana(self):
        # Each source has durable historical and new-head cursors. A page is
        # committed only after every relevant detail in that page was parsed.
        head=self.rpc('getSlot',[{'commitment':'finalized'}]);require(type(head) is int and head>=0,'EXTERNAL_HISTORY_INVALID');head_time=self.rpc('getBlockTime',[head]);require(type(head_time) is int,'EXTERNAL_HISTORY_INVALID')
        available_time=[]
        def boundary_time(fallback):
            if not available_time:
                try:
                    first=self.rpc('getFirstAvailableBlock',[]);require(type(first) is int,'EXTERNAL_HISTORY_INVALID');at=self.rpc('getBlockTime',[first]);require(type(at) is int,'EXTERNAL_HISTORY_INVALID');available_time.append(max(self.cut,at))
                    if at>self.cut:self.partial=True;self.notes.append('RPCが保持している期間だけを確認できました。')
                except CoreError as e:
                    if e.code=='HISTORY_CANCELLED':raise
                    available_time.append(None);self.partial=True;self.notes.append('RPCの履歴開始日時を確認できないため、確認できた範囲を表示しています。')
            return available_time[0] if available_time[0] is not None else fallback
        owned={};sources=[self.address];value=self.rpc('getTokenAccountsByOwner',[self.address,{'mint':NEET},{'encoding':'jsonParsed','commitment':'finalized'}]);require(type(value.get('value')) is list,'EXTERNAL_HISTORY_INVALID')
        for entry in value['value'][:4]:
            a=entry['pubkey'];info=entry['account']['data']['parsed']['info'];require(valid_address('solana',a) and info['owner']==self.address and info['mint']==NEET,'EXTERNAL_HISTORY_INVALID');sources.append(a);owned[a]={'owner':self.address,'mint':NEET,'decimals':info['tokenAmount']['decimals']}
        if len(value['value'])>4:self.partial=True;self.notes.append('一部のトークン口座は取得範囲外です。')
        for a in self.cache.get('accounts',[]):
            if valid_address('solana',a) and a not in sources and len(sources)<5:sources.append(a);owned[a]={'owner':self.address,'mint':NEET,'decimals':6}
        self.accounts=sources[1:];saved=self.cache.get('solana_progress',{});states={};turn=int(saved.get('turn',0)) if type(saved) is dict and type(saved.get('turn',0)) is int else 0
        for source in sources:
            candidate=saved.get('sources',{}).get(source,{}) if type(saved) is dict and type(saved.get('sources')) is dict else {}
            states[source]=clean_solana_state(candidate)
        work=0;details=0
        while work<10 and self.calls<42 and time.monotonic()<self.deadline-4:
            source=sources[turn%len(sources)];turn+=1;work+=1;state=states[source]
            try:
                if not state.get('page'):
                    lane='gap' if state.get('gap_target') or state.get('head') and (state['done'] or state['prefer_head']) else 'backfill'
                    config={'limit':50,'commitment':'finalized'}
                    if lane=='gap':
                        config['until']=state.get('gap_target') or state['head']
                        if state.get('gap_before'):config['before']=state['gap_before']
                    elif state.get('before'):config['before']=state['before']
                    entries=self.rpc('getSignaturesForAddress',[source,config]);require(type(entries) is list and len(entries)<=50,'EXTERNAL_HISTORY_INVALID')
                    page=[];oldest=head_time;oldest_slot=head
                    for e in entries:
                        require(type(e) is dict and tx_valid('solana',e.get('signature')) and type(e.get('slot')) is int and 0<=e['slot']<=head,'EXTERNAL_HISTORY_INVALID')
                        at=e.get('blockTime')
                        if at is None:at=self.rpc('getBlockTime',[e['slot']])
                        require(type(at) is int and 0<=at<=self.now+300,'EXTERNAL_HISTORY_INVALID');oldest=min(oldest,at);oldest_slot=min(oldest_slot,e['slot'])
                        if e.get('err') is None and at>=self.cut:page.append({'signature':e['signature'],'time':at,'slot':e['slot']})
                    # The boundary is a block time, not the oldest transfer.
                    if entries:
                        boundary=self.rpc('getBlockTime',[oldest_slot]);require(type(boundary) is int,'EXTERNAL_HISTORY_INVALID');oldest=boundary
                        if lane=='backfill' and len(entries)<50:oldest=boundary_time(oldest)
                    elif not state['done'] or 'from_time' not in state:
                        oldest=boundary_time(head_time)
                    else:oldest=max(self.cut,state['from_time'])
                    state['page']={'lane':lane,'pending':page,'last':entries[-1]['signature'] if entries else '', 'first':entries[0]['signature'] if entries else '', 'oldest':oldest,'full':len(entries)==50,'head_time':head_time}
                    self.confirmed=True
                page=state['page']
                while page['pending'] and details<MAX_TX and time.monotonic()<self.deadline-3:
                    entry=page['pending'][0];signature=entry['signature']
                    if signature in self.seen:page['pending'].pop(0);continue
                    tx=self.rpc('getTransaction',[signature,{'encoding':'jsonParsed','commitment':'finalized','maxSupportedTransactionVersion':0}]);details+=1
                    require(type(tx) is dict and tx.get('transaction',{}).get('signatures',[None])[0]==signature,'EXTERNAL_HISTORY_INVALID')
                    require(type(tx.get('slot')) is int and tx['slot']==entry['slot'],'EXTERNAL_HISTORY_INVALID');rows=parse_solana(self.address,signature,tx,owned)
                    for row in rows:row['slot']=entry['slot']
                    self.all_rows.extend(rows);self.seen[signature]=entry['time'];page['pending'].pop(0)
                if page['pending']:
                    if details>=MAX_TX:break
                    continue
                self.confirmed=True;lane=page['lane'];first=page['first'];last=page['last']
                if lane=='backfill':
                    if not state.get('head') and first:state['head']=first
                    state['before']=last;state['done']=not page['full'] or page['oldest']<=self.cut;state['prefer_head']=True;state['from_time']=max(self.cut,min(state.get('from_time',page['oldest']),page['oldest']))
                else:
                    if not state.get('gap_head') and first:state['gap_head']=first
                    if page['full']:
                        state['gap_target']=state.get('gap_target') or state.get('head');state['gap_before']=last
                    else:
                        state['head']=state.get('gap_head') or state.get('head');state['gap_target']='';state['gap_before']='';state['gap_head']='';state['prefer_head']=False
                state['to_time']=page['head_time'];state['page']={}
                if details>=MAX_TX:break
                # One source/page per refresh when caught up; do not repeatedly
                # request an empty gap page from the same source in this run.
                if work>=len(sources):break
            except (CoreError,KeyError,TypeError,ValueError) as e:
                if getattr(e,'code','')=='HISTORY_CANCELLED':raise
                self.partial=True;self.notes.append('一部の履歴を取得できませんでした。次回更新で再確認します。')
                if work>=len(sources):break
        self.sol_progress={'turn':turn%len(sources),'sources':states};times=[v.get('from_time') for v in states.values()]
        if all(type(v) is int for v in times):self.scope={'from_time':max(times),'to_time':min(v.get('to_time',head_time) for v in states.values()),'contiguous':not any(v.get('gap_target') or v.get('page') for v in states.values())}
        incomplete=any(not v['done'] or v.get('page') or v.get('gap_target') for v in states.values());self.partial=self.partial or incomplete
        if incomplete:self.notes.append('1週間分を確認中です。次回更新で続きから取得します。')
        require(self.confirmed or self.store.manifest or any(v.get('page') for v in states.values()),'EXTERNAL_HISTORY_UNAVAILABLE')
    def value(self,status):
        return {'chain':self.chain,**self.profile,'at':self.store.last_success,'status':status,'note':''.join(dict.fromkeys(self.notes)),'scope':self.scope,'items':trim([r for r in self.all_rows if r['time']>=self.cut],self.now),'accounts':self.accounts,'polygon_progress':self.progress}
    def refresh(self):
        if self.chain=='polygon':self.polygon()
        else:self.solana()
        require(not self.cancel.is_set(),'HISTORY_CANCELLED');self.all_rows=list({r['id']:r for r in self.all_rows if self.cut<=r['time']<=self.now+300}.values())
        value=self.value('partial' if self.partial else 'ok');state={'scope':self.scope,'polygon_progress':self.progress,'solana_progress':self.sol_progress,'solana_seen':dict(sorted(self.seen.items(),key=lambda p:p[1],reverse=True)[:10000]),'accounts':self.accounts,'status':value['status'],'note':value['note']}
        checked=self.now if self.confirmed else self.store.last_success
        value['at']=checked
        try:
            stats=self.store.save(self.all_rows,state,checked);value['storage']=stats;value['at']=checked
        except (OSError,CoreError):value['note']+='履歴を保存できませんでした。保存先の空き容量・書込権限を確認してください。';value['storage_error']=True
        value['metrics']={'rpc_calls':self.calls,'request_bytes':self.reader.request_bytes,'response_bytes':self.reader.response_bytes,'elapsed_ms':round((time.perf_counter()-self.started)*1000),'cpu_ms':round((time.thread_time()-self.cpu_started)*1000)}
        return value

def clean_solana_state(v):
    result={'head':'','before':'','done':False,'prefer_head':False,'gap_target':'','gap_before':'','gap_head':'','page':{}}
    if type(v) is not dict:return result
    for k in ('head','before','gap_target','gap_before','gap_head'):
        if v.get(k) and not tx_valid('solana',v[k]):return result
        result[k]=v.get(k,'')
    for k in ('done','prefer_head'):
        if type(v.get(k,False)) is not bool:return clean_solana_state({})
        result[k]=v.get(k,False)
    for k in ('from_time','to_time'):
        if type(v.get(k)) is int and v[k]>=0:result[k]=v[k]
    page=v.get('page',{})
    if page:
        try:
            require(type(page) is dict and page['lane'] in ('backfill','gap') and type(page['pending']) is list and len(page['pending'])<=50 and type(page['oldest']) is int and type(page['head_time']) is int and type(page['full']) is bool,'HISTORY_STORE_INVALID')
            require(all(not page[k] or tx_valid('solana',page[k]) for k in ('first','last')),'HISTORY_STORE_INVALID')
            for e in page['pending']:require(type(e) is dict and tx_valid('solana',e['signature']) and type(e['time']) is int and type(e['slot']) is int,'HISTORY_STORE_INVALID')
            result['page']={k:page[k] for k in ('lane','pending','last','first','oldest','full','head_time')}
        except (CoreError,KeyError,TypeError):return clean_solana_state({})
    return result

def parse_polygon_log(log,owner,asset,start,end,decimals):
    require(type(log) is dict,'EXTERNAL_HISTORY_INVALID')
    if log.get('removed') is True:return None
    require(log.get('removed') is False,'EXTERNAL_HISTORY_INVALID')
    contract=NTT if asset=='NTT' else POL_NATIVE
    require(type(log.get('address')) is str and log['address'].lower()==contract.lower(),'EXTERNAL_HISTORY_INVALID')
    topics=log.get('topics');require(type(topics) is list,'EXTERNAL_HISTORY_INVALID')
    require(len(topics)==(3 if asset=='NTT' else 4) and type(topics[0]) is str and topics[0].lower()==(TRANSFER if asset=='NTT' else POL_TRANSFER),'EXTERNAL_HISTORY_INVALID')
    if asset=='POL':require(topic_address(topics[1]).lower()==POL_NATIVE,'EXTERNAL_HISTORY_INVALID')
    source=topic_address(topics[-2]);dest=topic_address(topics[-1]);data=log.get('data')
    require(type(data) is str and re.fullmatch('0x[0-9a-fA-F]{'+('64' if asset=='NTT' else '320')+'}',data) is not None,'EXTERNAL_HISTORY_INVALID')
    block=hex_number(log.get('blockNumber'),64);require(start<=block<=end,'EXTERNAL_HISTORY_INVALID')
    tx=log.get('transactionHash');block_hash=log.get('blockHash');require(tx_valid('polygon',tx) and tx_valid('polygon',block_hash),'EXTERNAL_HISTORY_INVALID')
    index=hex_number(log.get('logIndex'),64);raw=int(data[2:66],16)
    row=movement('polygon',owner,asset,raw,decimals if asset=='NTT' else 18,source,dest,0,tx.lower(),'log-'+str(index))
    if row:row.update(block=block,log_index=index,block_hash=block_hash.lower())
    return row

def parse_solana(owner,signature,tx,known=None):
    meta=tx.get('meta');require(type(meta) is dict,'EXTERNAL_HISTORY_INVALID')
    if meta.get('err') is not None:return []
    at=tx.get('blockTime');require(type(at) is int,'EXTERNAL_HISTORY_INVALID');message=tx['transaction']['message'];keys=[k.get('pubkey') if type(k) is dict else k for k in message['accountKeys']];accounts=dict(known or {})
    for entry in meta.get('preTokenBalances',[])+meta.get('postTokenBalances',[]):
        index=entry.get('accountIndex');amount=entry.get('uiTokenAmount',{})
        if type(index) is int and 0<=index<len(keys) and valid_address('solana',entry.get('owner','')):
            accounts[keys[index]]={'owner':entry['owner'],'mint':entry.get('mint'),'decimals':amount.get('decimals')}
    own_accounts={a for a,m in accounts.items() if m.get('owner')==owner and m.get('mint')==NEET}
    outer=message.get('instructions',[]);require(type(outer) is list and len(outer)<=256,'EXTERNAL_HISTORY_INVALID');instructions=[('o-'+str(i),v) for i,v in enumerate(outer)]
    for group in meta.get('innerInstructions') or []:
        values=group.get('instructions',[]);require(type(values) is list and len(values)<=256,'EXTERNAL_HISTORY_INVALID');instructions.extend(('i-'+str(group['index'])+'-'+str(i),v) for i,v in enumerate(values))
    rows=[]
    for index,instruction in instructions:
        parsed=instruction.get('parsed');program=instruction.get('programId')
        if type(parsed) is not dict:continue
        kind=parsed.get('type');info=parsed.get('info',{});source=info.get('source','');dest=info.get('destination','')
        if program==SYSTEM and kind in ('transfer','transferWithSeed'):
            if source in own_accounts or dest in own_accounts:continue
            raw=numeric(info['lamports'],64);row=movement('solana',owner,'SOL',raw,9,source,dest,at,signature,index)
        elif program in TOKEN_PROGRAMS and kind in ('transfer','transferChecked'):
            if source not in own_accounts and dest not in own_accounts:continue
            mint=info.get('mint') or (accounts.get(source) or accounts.get(dest) or {}).get('mint')
            if mint!=NEET:continue
            token=info.get('tokenAmount',{});raw=numeric(token.get('amount',info.get('amount')),64);decimals=token.get('decimals',(accounts.get(source) or accounts.get(dest) or {}).get('decimals'))
            require(type(decimals) is int and 0<=decimals<=36,'EXTERNAL_HISTORY_INVALID')
            left=accounts.get(source,{}).get('owner',source);right=accounts.get(dest,{}).get('owner',dest)
            row=movement('solana',owner,'NEET',raw,decimals,left,right,at,signature,index)
        else:continue
        if row:rows.append(row)
    return rows
