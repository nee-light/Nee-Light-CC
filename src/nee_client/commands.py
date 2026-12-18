"""Reviewed alias/resource commands with a durable, single-flight public journal."""
import hashlib,time
from nee_core import HISTORY_RELEASES
from nee_core.protocol import require,decode,write_json,envelope,verify,request_id,digest,CoreError
from nee_core.banks import normalize_alias
from . import model,CORE_RELEASE

KINDS={'alias.register','alias.update','alias.release','resource.write'}

def compose(kind,data,text=''):
    require(kind in KINDS and type(data) is dict,'INVALID_FIELDS')
    resource=None
    if kind.startswith('alias.'):
        fields={'alias','new_alias'} if kind=='alias.update' else {'alias'}
        require(set(data)==fields,'INVALID_FIELDS')
        candidate=data.get('new_alias') if kind=='alias.update' else data.get('alias') if kind=='alias.register' else None
        if candidate is not None:require(type(candidate) is str and 5<=len(candidate)<=32,'ALIAS_INVALID')
        for value in data.values():
            name=normalize_alias(value);require('bank' not in name and not name.startswith('2x'),'ALIAS_RESERVED')
    else:
        require(set(data) <= {'expected_fee'} and type(text) is str,'RESOURCE_PAYLOAD_INVALID')
        try:raw=text.encode('utf-8',errors='strict')
        except UnicodeError:raise CoreError('RESOURCE_PAYLOAD_INVALID') from None
        require(0<len(raw)<=4096,'RESOURCE_PAYLOAD_INVALID')
        resource={'resource_tag':'u','app_id':'','visibility':'public','recipients':[],'payload':text}
    return dict(data),resource

class Commands:
    @property
    def command_path(self):
        scope=hashlib.sha256((self.info['chain_id']+'\0'+self.wallet.account).encode()).hexdigest()
        return model.BASE/self.environment/'commands'/scope/'pending.json'
    def command_journal(self):
        if not self.command_path.exists():return None
        require(self.command_path.stat().st_size<=32768,'COMMAND_JOURNAL_INVALID')
        value=decode(self.command_path.read_bytes());signed=value['signed'];body=signed['body']
        require(body['actor']==self.wallet.account and body['chain_id']==self.info['chain_id'] and body['release'] in HISTORY_RELEASES and body['type'] in KINDS,'COMMAND_CONTEXT_MISMATCH')
        require(body['request_id']==request_id(body['chain_id'],body['actor'],body['nonce']),'COMMAND_JOURNAL_INVALID')
        verify(self.wallet.public_key,'command',body,signed['signature']);return value
    def manager_context(self,cancel=None):
        self.prepare(cancel)
        if not self.info or not self.token:return self.refresh(cancel)
        info=self.api('GET','/api/v1/client/info');model.check_info(info,self.environment,self.profile);self.info=info
        account=self.api('GET','/api/v1/accounts/'+self.wallet.account)
        require(account.get('public_key')==self.wallet.public_key,'WRONG_CHAIN')
        return {'info':info,'account':account,'status':self.api('GET','/api/v1/status'),'pending':False}
    def manager_quote(self,kind,data,text='',cancel=None):
        from .slot_journal import pending_path
        data,resource=compose(kind,data,text)
        refreshed=self.manager_context(cancel);require(not refreshed.get('pending'),'ACCOUNT_NOT_REGISTERED')
        require(not pending_path(self.info['chain_id'],self.wallet.account,self.environment).exists(),'SLOT_PENDING')
        from .package_runtime import pending_games
        require(not pending_games(self.info['chain_id'],self.wallet.account,self.environment),'SLOT_PENDING')
        require(self.journal() is None and self.command_journal() is None,'TRANSFER_PENDING')
        if kind.startswith('alias.'):
            alias_info=self.api('GET','/api/v1/client/aliases');aliases=alias_info['aliases']
            if kind=='alias.register':require(not aliases,'ALIAS_LIMIT')
            if kind!='alias.register':require(normalize_alias(data['alias']) in {a['key'] for a in aliases},'PERMISSION_DENIED')
            candidate=data['new_alias'] if kind=='alias.update' else data['alias'] if kind=='alias.register' else None
            if candidate:
                from .network import ClientError
                try:self.api('GET','/api/v1/aliases/'+normalize_alias(candidate))
                except ClientError as error:
                    if error.code!='ALIAS_NOT_FOUND':raise
                else:raise CoreError('ALIAS_EXISTS')
        if kind in ('alias.register','alias.update'):require(self.info.get('neeco_fees_active') is True,'ECONOMY_UPGRADE_REQUIRED')
        account=refreshed['account']
        limit=account.get('write_limits',{}).get('alias' if kind.startswith('alias.') else 'resource',{})
        if kind!='alias.release':require(not limit.get('remaining_seconds',0),'ALIAS_COOLDOWN' if kind.startswith('alias.') else 'RESOURCE_COOLDOWN')
        fee_quote=self.resource_fee_quote() if kind=='resource.write' else None
        fee=fee_quote['fee'] if fee_quote else '0' if kind=='alias.release' else self.info['fees']['alias']
        require(int(account['balance'])>=int(fee),'INSUFFICIENT_BALANCE')
        if kind=='resource.write':data['expected_fee']=fee
        return {'kind':kind,'data':data,'resource':resource,'fee':fee,'decimals':account['decimals'],
            'nonce':account['nonce']+1,'chain_id':self.info['chain_id'],'actor':self.wallet.account,
            'created_at':refreshed['status']['timestamp'],
            **({'fee_day':fee_quote['day'],'successful_writes':fee_quote['successful_writes'],'next_ordinal':fee_quote['next_ordinal'],'resource_fee_quote':fee_quote} if fee_quote else {})}
    def manager_status(self,cancel=None,mode=None):
        value=self.command_journal()
        if not value:
            last=self.command_path.with_name('last-'+mode+'.json' if mode else 'last.json')
            if not last.exists():last=self.command_path.with_name('last.json')
            if not last.exists():return None
            record=decode(last.read_bytes());summary=record.get('summary')
            if record.get('actor',self.wallet.account)!=self.wallet.account or record.get('chain_id',self.info['chain_id'])!=self.info['chain_id']:raise CoreError('COMMAND_CONTEXT_MISMATCH')
            if mode and (not summary or not summary.get('operation','').startswith(mode+'.')):return None
            return summary
        signed=value['signed'];body=signed['body']
        summary={'request_id':body['request_id'],'operation':body['type'],'state':value.get('state','UNCONFIRMED'),'nonce':body['nonce']}
        if mode and not body['type'].startswith(mode+'.'):return {**summary,'state':'OTHER_PENDING'}
        from .network import ClientError
        try:receipt=self.api('GET','/api/v1/requests/'+body['request_id'])
        except ClientError as error:
            if error.code!='REQUEST_NOT_FOUND':raise
            account=self.api('GET','/api/v1/accounts/'+self.wallet.account);now=self.api('GET','/api/v1/status')['timestamp']
            summary['state']='NONCE_CONSUMED_UNCONFIRMED' if account['nonce']>=body['nonce'] else 'EXPIRED_UNUSED' if now>body['expires_at'] else 'NOT_FOUND'
            value['state']=summary['state'];write_json(self.command_path,value);return summary
        require(receipt.get('request_id')==body['request_id'] and receipt.get('actor')==self.wallet.account and receipt.get('command_hash')==digest(signed),'COMMAND_RECEIPT_INVALID')
        summary['state']=receipt['status']
        if receipt['status']=='COMMITTED':
            summary['height']=receipt['height']
            if receipt.get('commit_hash'):summary['block_hash']=receipt['commit_hash']
            record={'summary':summary,'chain_id':self.info['chain_id'],'actor':self.wallet.account}
            for name in ('last.json','last-'+body['type'].split('.')[0]+'.json'):write_json(self.command_path.with_name(name),record)
            self.command_path.unlink()
        return summary
    def _manager_post(self,signed):
        from .network import ClientError
        try:self.api('POST','/api/v1/commands',signed,retry=False)
        except ClientError as error:
            terminal={'ALIAS_EXISTS','ALIAS_INVALID','ALIAS_RESERVED','PERMISSION_DENIED','INSUFFICIENT_BALANCE','RESOURCE_PAYLOAD_INVALID','INVALID_FIELDS','REQUEST_EXPIRED','ALIAS_LIMIT','ALIAS_COOLDOWN','RESOURCE_COOLDOWN','RESOURCE_FEE_CHANGED'}
            if error.code in terminal:
                try:
                    state=self.manager_status()
                    if state and state['state'] in ('NOT_FOUND','EXPIRED_UNUSED'):self.command_path.unlink()
                except (CoreError,OSError):pass
            raise
    def manager_submit(self,review,cancel=None,on_signed=None,before_sign=None):
        if self.command_journal():
            require(on_signed is None,'TRANSFER_PENDING')
            return self.manager_status(cancel)
        fresh=self.manager_quote(review['kind'],review['data'],(review.get('resource') or {}).get('payload',''),cancel)
        require(all(review.get(k)==fresh[k] for k in ('kind','data','resource','fee','decimals','nonce','chain_id','actor')) and 0<=fresh['created_at']-review['created_at']<=120,'TRANSFER_REVIEW_CHANGED')
        if fresh['kind']=='resource.write':require(all(review.get(k)==fresh[k] for k in ('fee_day','successful_writes','next_ordinal')),'TRANSFER_REVIEW_CHANGED')
        body={'chain_id':fresh['chain_id'],'release':CORE_RELEASE,'actor':fresh['actor'],'nonce':fresh['nonce'],
            'request_id':request_id(fresh['chain_id'],fresh['actor'],fresh['nonce']),'expires_at':fresh['created_at']+3600,'type':fresh['kind'],'data':fresh['data']}
        if fresh['resource']:body['resource']=fresh['resource']
        if before_sign is not None:
            require(fresh['kind']=='resource.write' and on_signed is not None,'INVALID_FIELDS')
            before_sign(fresh,body)
        signed=envelope(self.wallet.key,'command',body)
        write_json(self.command_path,{'signed':signed,'state':'UNCONFIRMED'})
        if on_signed:on_signed(body['request_id'])
        self._manager_post(signed)
        for _ in range(8):
            result=self.manager_status(cancel)
            if result['state']=='COMMITTED':return result
            if cancel and cancel.wait(.5):return result
            if cancel is None:time.sleep(.5)
        return result
    def manager_resume(self,cancel=None,mode=None):
        status=self.manager_status(cancel,mode)
        if not status or status['state']!='NOT_FOUND':return status
        signed=self.command_journal()['signed'];require(signed['body']['release']==CORE_RELEASE,'TRANSFER_VERSION_CHANGED')
        self._manager_post(signed);return self.manager_status(cancel)
    def manager_discard(self,mode=None):
        status=self.manager_status(mode=mode);require(status and status['state']=='EXPIRED_UNUSED','TRANSFER_PENDING')
        self.command_path.unlink();return {**status,'discarded':True}
