"""Native NEECO transfers: exact units, explicit review, durable single-flight journal."""
import re
from nee_core import HISTORY_RELEASES
import time
from urllib.parse import quote as urlquote
from nee_core.protocol import CoreError,require,envelope,verify,decode,write_json,request_id,account_id,MAX_INT
from . import model,CORE_RELEASE


def units(text,decimals):
    require(type(text) is str and type(decimals) is int and 0<=decimals<=12,'INVALID_AMOUNT')
    pattern=r'(0|[1-9][0-9]{0,18})'+(r'(?:\.([0-9]{1,'+str(decimals)+r'}))?' if decimals else '')
    match=re.fullmatch(pattern,text.strip())
    require(match is not None,'INVALID_AMOUNT')
    whole,fraction=(match.group(1),match.group(2) or '') if decimals else (match.group(1),'')
    value=int(whole)*10**decimals+int((fraction+'0'*decimals)[:decimals] or '0')
    require(0<value<=MAX_INT,'INVALID_AMOUNT')
    return str(value)

class Transfers:
    @property
    def transfer_path(self):return model.BASE/self.environment/'transfers'/self.info['chain_id']/self.wallet.account/'pending.json'
    def journal(self):
        if not self.transfer_path.exists():return None
        require(self.transfer_path.stat().st_size<=16384,'TRANSFER_JOURNAL_INVALID')
        value=decode(self.transfer_path.read_bytes());signed=value['signed'];body=signed['body']
        require(body['actor']==self.wallet.account and body['chain_id']==self.info['chain_id'] and body['release'] in HISTORY_RELEASES and body['type']=='transfer','TRANSFER_CONTEXT_MISMATCH')
        require(body['request_id']==request_id(body['chain_id'],body['actor'],body['nonce']),'TRANSFER_JOURNAL_INVALID')
        verify(self.wallet.public_key,'command',body,signed['signature'])
        return value
    def pending_summary(self):
        value=self.journal()
        if not value:return None
        body=value['signed']['body']
        return {'request_id':body['request_id'],'to':body['data']['to'],'to_alias':body['data'].get('to_alias'),'amount':body['data']['amount'],
                'nonce':body['nonce'],'expires_at':body['expires_at'],'state':value.get('state','UNCONFIRMED'),
                'decimals':value.get('decimals',self.info['decimals']),'fee':value.get('fee')}
    def transfer_status(self,cancel=None):
        value=self.journal()
        if not value:
            last=self.transfer_path.with_name('last-transfer.json')
            if not last.exists():return None
            record=decode(last.read_bytes())
            require(record.get('chain_id')==self.info['chain_id'] and record.get('actor')==self.wallet.account,'TRANSFER_CONTEXT_MISMATCH')
            return record['summary']
        body=value['signed']['body']
        from .network import ClientError
        try:receipt=self.api('GET','/api/v1/requests/'+body['request_id'])
        except ClientError as error:
            if error.code!='REQUEST_NOT_FOUND':raise
            account=self.api('GET','/api/v1/accounts/'+self.wallet.account)
            now=self.api('GET','/api/v1/status')['timestamp']
            state='NONCE_CONSUMED_UNCONFIRMED' if account['nonce']>=body['nonce'] else 'EXPIRED_UNUSED' if now>body['expires_at'] else 'NOT_FOUND'
            value['state']=state;write_json(self.transfer_path,value);return self.pending_summary()
        require(receipt.get('request_id')==body['request_id'] and receipt.get('actor')==self.wallet.account,'TRANSFER_RECEIPT_INVALID')
        if receipt.get('command_hash'):
            from nee_core.protocol import digest
            require(receipt['command_hash']==digest(value['signed']),'TRANSFER_RECEIPT_INVALID')
        if receipt.get('status')=='COMMITTED':
            result={**self.pending_summary(),'state':'COMMITTED','height':receipt['height']}
            write_json(self.transfer_path.with_name('last-transfer.json'),{'summary':result,'receipt':receipt,'chain_id':self.info['chain_id'],'actor':self.wallet.account})
            self.transfer_path.unlink();return result
        value['state']=receipt.get('status','UNCONFIRMED');write_json(self.transfer_path,value)
        return self.pending_summary()
    def transfer_quote(self,destination,text,cancel=None):
        from .slot_journal import pending_path
        refreshed=self.refresh(cancel)
        require(not pending_path(self.info['chain_id'],self.wallet.account,self.environment).exists(),'SLOT_PENDING')
        from .package_runtime import pending_games
        require(not pending_games(self.info['chain_id'],self.wallet.account,self.environment),'SLOT_PENDING')
        require(not refreshed.get('pending'),'ACCOUNT_NOT_REGISTERED')
        require(self.journal() is None and (not hasattr(self,'command_journal') or self.command_journal() is None),'TRANSFER_PENDING')
        require(self.info.get('client_features',{}).get('transfer') is True,'UNAVAILABLE')
        require(self.info.get('neeco_fees_active') is True,'ECONOMY_UPGRADE_REQUIRED')
        destination=str(destination).strip();alias='';is_bank=False
        if not destination.startswith('2x1'):
            alias=destination.removeprefix('@').lower()
            require(re.fullmatch('[a-z][a-z0-9_-]{2,31}',alias) is not None,'PUBLIC_ADDRESS_INVALID')
            found=self.api('GET','/api/v1/aliases/'+urlquote(alias,safe=''))
            require(found.get('chain_id')==self.info['chain_id'] and found.get('alias')==alias,'WRONG_CHAIN')
            destination=found['account_id']
        require(re.fullmatch('2x1[0-9a-z]{59}',destination) is not None,'PUBLIC_ADDRESS_INVALID')
        found=self.api('GET','/api/v1/public/keys/'+destination)
        require(found.get('chain_id')==self.info['chain_id'] and found.get('account_id')==destination and account_id(found.get('public_key'))==destination,'PUBLIC_ADDRESS_INVALID')
        require(destination!=self.wallet.account,'SELF_TRANSFER')
        from .network import ClientError
        try:
            bank=self.api('GET','/api/v1/public/accounts/'+destination)
        except ClientError as error:
            if error.code!='BANK_NOT_FOUND':raise
        else:
            require(bank.get('chain_id')==self.info['chain_id'],'WRONG_CHAIN')
            require(bank.get('bank_id')=='MainBank' and self.info.get('client_features',{}).get('mainbank_transfer') is True,'BANK_DIRECT_PAYMENT_DISABLED')
            require(bank.get('status')=='ACTIVE','BANK_STOPPED');is_bank=True
        account=refreshed['account'];amount=units(text,account['decimals']);fee='0' if is_bank else str(int(self.info['fees']['alias_transfer' if alias else 'transfer']))
        require(int(account['balance'])>=int(amount)+int(fee),'INSUFFICIENT_BALANCE')
        require(int(amount)<=int(self.info['pair_daily_limit']),'PAIR_DAILY_LIMIT')
        return {'to':destination,'alias':alias,'amount':amount,'fee':fee,'total':str(int(amount)+int(fee)),
                'decimals':account['decimals'],'nonce':account['nonce']+1,'chain_id':self.info['chain_id'],
                'actor':self.wallet.account,'created_at':refreshed['status']['timestamp']}
    def submit_transfer(self,review,cancel=None):
        # A repeated UI action can only inspect the already journalled command.
        if self.journal() is not None:return self.transfer_status(cancel)
        current=self.transfer_quote('@'+review['alias'] if review.get('alias') else review['to'],model.format_amount(review['amount'],review['decimals']),cancel)
        for key in ('to','alias','amount','fee','total','decimals','nonce','chain_id','actor'):
            require(current[key]==review.get(key),'TRANSFER_REVIEW_CHANGED')
        require(0<=current['created_at']-review['created_at']<=120,'TRANSFER_REVIEW_CHANGED')
        body={'chain_id':self.info['chain_id'],'release':CORE_RELEASE,'actor':self.wallet.account,'nonce':review['nonce'],
              'request_id':request_id(self.info['chain_id'],self.wallet.account,review['nonce']),
              'expires_at':current['created_at']+3600,'type':'transfer','data':{'to':review['to'],'amount':review['amount']}}
        if review.get('alias'):body['data']['to_alias']=review['alias']
        signed=envelope(self.wallet.key,'command',body)
        write_json(self.transfer_path,{'signed':signed,'state':'UNCONFIRMED','decimals':review['decimals'],'fee':review['fee']}) # durable before any POST
        self.api('POST','/api/v1/commands',signed,retry=False)
        for _ in range(8):
            value=self.transfer_status(cancel)
            if value and value['state']=='COMMITTED':return value
            if cancel and cancel.wait(.5):return value
            if cancel is None:time.sleep(.5)
        return value
    def resume_transfer(self,cancel=None):
        value=self.transfer_status(cancel)
        if not value or value['state']!='NOT_FOUND':return value
        journal=self.journal()
        require(journal['signed']['body']['release']==CORE_RELEASE,'TRANSFER_VERSION_CHANGED')
        # Explicit retry only: the identical signed payload, nonce and request ID.
        self.api('POST','/api/v1/commands',journal['signed'],retry=False)
        return self.transfer_status(cancel)
    def discard_transfer(self):
        value=self.transfer_status()
        require(value and value['state']=='EXPIRED_UNUSED','TRANSFER_PENDING')
        self.transfer_path.unlink();return {'state':'EXPIRED_UNUSED','discarded':True}
