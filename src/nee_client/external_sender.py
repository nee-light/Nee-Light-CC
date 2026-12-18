"""Local SDK signing, reviewed fees, preflight and durable same-signature recovery.

No background re-signing, private-key RPC, token approval, or swap instruction.
"""
import base64,hashlib,re,time
from nee_core.protocol import CoreError,require,decode,write_json
from . import model,polygon_wallet,solana_wallet
from .external import Reader,NTT,NEET,valid_address

SOL_GENESIS='5eykt4UsFv8P8NJdTREpY1vzqKqZKvdpKuc147dw2N9d'
SYSTEM='11111111111111111111111111111111'
TOKENS={'TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA','TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb'}

def integer(value,bits=256):
    require(type(value) is str and re.fullmatch('0x[0-9a-fA-F]{1,64}',value),'EXTERNAL_PROTOCOL_CHANGED')
    n=int(value,16);require(0<=n<2**bits,'EXTERNAL_PROTOCOL_CHANGED');return n

def amount_units(text,decimals,bits=256):
    require(type(text) is str and type(decimals) is int and 0<=decimals<=36,'INVALID_AMOUNT')
    match=re.fullmatch(r'(0|[1-9][0-9]{0,77})(?:\.([0-9]{1,36}))?',text.strip())
    require(match is not None,'INVALID_AMOUNT');fraction=match.group(2) or '';require(len(fraction)<=decimals,'INVALID_AMOUNT')
    value=int(match.group(1))*10**decimals+int(fraction.ljust(decimals,'0') or '0');require(0<value<2**bits,'INVALID_AMOUNT');return value

def polygon_address(value):
    require(type(value) is str and valid_address('polygon',value),'PUBLIC_ADDRESS_INVALID')
    correct=polygon_wallet.checksum_address(bytes.fromhex(value[2:]));letters=''.join(c for c in value[2:] if c.isalpha())
    if letters!=letters.lower() and letters!=letters.upper():require(correct==value,'ADDRESS_CHECKSUM_INVALID')
    require(int(value[2:],16)!=0 and value.lower()!=NTT.lower(),'RECIPIENT_UNSUPPORTED');return correct

class Sender:
    def __init__(self,chain,profile,transport=None):
        self.chain=chain;self.profile=dict(profile);self.reader=Reader(chain,profile,transport);self.address=profile['address']
        ident=hashlib.sha256((self.address+'\0'+profile['rpc']).encode()).hexdigest();self.path=model.BASE/'external'/chain/'transfers'/ident/'pending.json'
    def close(self):self.reader.close()
    def rpc(self,method,params):return self.reader.rpc(method,params)
    def network(self):
        if self.chain=='polygon':require(self.rpc('eth_chainId',[])=='0x89','WRONG_CHAIN')
        else:require(self.rpc('getGenesisHash',[])==SOL_GENESIS,'WRONG_CHAIN')
    def journal(self):
        if not self.path.exists():return None
        require(self.path.stat().st_size<=65536,'EXTERNAL_JOURNAL_INVALID');value=decode(self.path.read_bytes())
        require(value.get('chain')==self.chain and value.get('address')==self.address and value.get('rpc')==self.profile['rpc'],'EXTERNAL_CONTEXT_MISMATCH')
        self.verify_signed(value);return value
    def fee_check(self):
        if self.journal():return {'pending':True}
        self.network()
        if self.chain=='polygon':balance=integer(self.rpc('eth_getBalance',[self.address,'pending']))
        else:
            balance=self.rpc('getBalance',[self.address,{'commitment':'finalized'}])['value']
            require(type(balance) is int and 0<=balance<2**64,'EXTERNAL_PROTOCOL_CHANGED')
        require(balance>0,'EXTERNAL_FEE_INSUFFICIENT');return {'balance':str(balance),'pending':False}
    def quote(self,asset,to,text,allow_pending=False):
        require(asset in (('NTT','POL') if self.chain=='polygon' else ('NEET','SOL')),'WRONG_ASSET')
        require(not self.journal() or allow_pending,'EXTERNAL_TRANSFER_PENDING');self.network();to=str(to).strip()
        try:value=self.polygon_quote(asset,to,text) if self.chain=='polygon' else self.solana_quote(asset,to,text)
        except (KeyError,TypeError,ValueError,IndexError):raise CoreError('EXTERNAL_PROTOCOL_CHANGED') from None
        return {**value,'chain':self.chain,'address':self.address,'rpc':self.profile['rpc'],'asset':asset,'to':value.get('to',to),'input_amount':text,'created_at':int(time.time())}
    def polygon_quote(self,asset,to,text):
        sender=polygon_address(self.address);to=polygon_address(to);require(to!=sender,'SELF_TRANSFER')
        native=integer(self.rpc('eth_getBalance',[sender,'pending']));require(native>0,'EXTERNAL_FEE_INSUFFICIENT')
        decimals=18 if asset=='POL' else integer(self.rpc('eth_call',[{'to':NTT,'data':'0x313ce567'},'latest']),8)
        require(decimals<=36,'EXTERNAL_PROTOCOL_CHANGED');units=amount_units(text,decimals)
        if asset=='NTT':
            balance=integer(self.rpc('eth_call',[{'to':NTT,'data':'0x70a08231'+sender[2:].lower().rjust(64,'0')},'latest']));require(balance>=units,'INSUFFICIENT_BALANCE')
        else:require(native>=units,'INSUFFICIENT_BALANCE')
        code=self.rpc('eth_getCode',[to,'latest']);require(type(code) is str and re.fullmatch('0x(?:[a-fA-F0-9]{2})*',code),'EXTERNAL_PROTOCOL_CHANGED')
        # Mint contracts themselves are not ordinary receiving wallets.
        recipient_nonce=integer(self.rpc('eth_getTransactionCount',[to,'latest']));recipient_balance=integer(self.rpc('eth_getBalance',[to,'latest']))
        notice='宛先はコントラクトです。受取対応を確認してください。' if code!='0x' else '未使用または履歴を確認できない宛先です。アドレスを確認してください。' if recipient_nonce==0 and recipient_balance==0 else ''
        nonce=integer(self.rpc('eth_getTransactionCount',[sender,'pending']),64)
        target=to if asset=='POL' else NTT
        data='0x' if asset=='POL' else '0xa9059cbb'+to[2:].lower().rjust(64,'0')+hex(units)[2:].rjust(64,'0')
        call={'from':sender,'to':target,'value':hex(units if asset=='POL' else 0),'data':data}
        checked=self.rpc('eth_call',[call,'pending']);require(type(checked) is str and re.fullmatch('0x(?:[a-fA-F0-9]{2})*',checked),'EXTERNAL_PROTOCOL_CHANGED')
        if asset=='NTT':require(type(checked) is str and integer(checked)==1,'EXTERNAL_PREFLIGHT_FAILED')
        gas_estimate=integer(self.rpc('eth_estimateGas',[call]),64);require(21000<=gas_estimate<=2000000,'EXTERNAL_PREFLIGHT_FAILED');gas=(gas_estimate*12+9)//10
        block=self.rpc('eth_getBlockByNumber',['latest',False]);base=integer(block['baseFeePerGas']);priority=integer(self.rpc('eth_maxPriorityFeePerGas',[]));maximum=base*2+priority;require(maximum>0 and maximum<2**128,'EXTERNAL_PROTOCOL_CHANGED')
        fee=gas*maximum;require(native>=fee+(units if asset=='POL' else 0),'EXTERNAL_FEE_INSUFFICIENT')
        tx={'type':'0x2','chainId':'0x89','nonce':hex(nonce),'gas':hex(gas),'to':target,'value':call['value'],'data':data,'maxFeePerGas':hex(maximum),'maxPriorityFeePerGas':hex(priority)}
        return {'to':to,'units':str(units),'amount':model.format_amount(units,decimals),'decimals':decimals,'fee':str(fee),'rent':'0','native_balance':str(native),'fee_asset':'POL','notice':notice,'tx':tx,'gas_estimate':gas_estimate}
    def maximum(self,asset,to):
        require(asset in (('NTT','POL') if self.chain=='polygon' else ('NEET','SOL')),'WRONG_ASSET')
        require(not self.journal(),'EXTERNAL_TRANSFER_PENDING');self.network();to=str(to).strip()
        try:
            if self.chain=='solana':
                value=self.solana_quote(asset,to,'',maximum=True)
            elif asset=='NTT':
                decimals=integer(self.rpc('eth_call',[{'to':NTT,'data':'0x313ce567'},'latest']),8);require(decimals<=36,'EXTERNAL_PROTOCOL_CHANGED')
                balance=integer(self.rpc('eth_call',[{'to':NTT,'data':'0x70a08231'+self.address[2:].lower().rjust(64,'0')},'latest']))
                require(balance>0,'INSUFFICIENT_BALANCE');value=self.polygon_quote(asset,to,model.format_amount(balance,decimals))
            else:
                native=integer(self.rpc('eth_getBalance',[self.address,'pending']))
                probe=self.polygon_quote(asset,to,'0.000000000000000001');candidate=native-int(probe['fee']);require(candidate>0,'EXTERNAL_FEE_INSUFFICIENT')
                # Re-estimate with the real value. Never assume contract gas is constant.
                for _ in range(4):
                    try:value=self.polygon_quote(asset,to,model.format_amount(candidate,18))
                    except CoreError as error:
                        if error.code!='EXTERNAL_FEE_INSUFFICIENT':raise
                        candidate-=int(probe['fee']);require(candidate>0,'EXTERNAL_FEE_INSUFFICIENT');continue
                    maximum=int(value['native_balance'])-int(value['fee'])
                    if maximum>=candidate:break
                    candidate=min(candidate,maximum);require(candidate>0,'EXTERNAL_FEE_INSUFFICIENT')
                else:raise CoreError('EXTERNAL_MAX_UNAVAILABLE')
            return {'amount':value['amount'],'asset':asset,'to':value.get('to',to),'chain':self.chain,'address':self.address,'rpc':self.profile['rpc'],
                    'fee':value['fee'],'rent':value['rent'],'notice':'手数料を見込んだ数量です。実際の費用との差額が残る場合があります。' if asset in ('POL','SOL') else '送信可能なトークン全量です。ネットワーク手数料は別途必要です。'}
        except (KeyError,TypeError,ValueError,IndexError):raise CoreError('EXTERNAL_PROTOCOL_CHANGED') from None
    def sol_account(self,address):
        value=self.rpc('getAccountInfo',[str(address),{'encoding':'jsonParsed','commitment':'finalized'}]);require(type(value) is dict and 'value' in value,'EXTERNAL_PROTOCOL_CHANGED');return value['value']
    def solana_quote(self,asset,to,text,maximum=False):
        from solders.pubkey import Pubkey
        from solders.hash import Hash
        from solders.message import Message
        from solders.transaction import Transaction
        from solders.system_program import transfer,TransferParams
        from spl.token.instructions import transfer_checked,get_associated_token_address,create_idempotent_associated_token_account
        from spl.token.models import TransferCheckedParams
        require(valid_address('solana',to),'PUBLIC_ADDRESS_INVALID');recipient=Pubkey.from_string(to);payer=Pubkey.from_string(self.address)
        require(str(recipient)==to and to not in (SYSTEM,NEET) and recipient!=payer,'RECIPIENT_UNSUPPORTED')
        native=self.rpc('getBalance',[self.address,{'commitment':'finalized'}])['value'];require(type(native) is int and 0<=native<2**64,'EXTERNAL_PROTOCOL_CHANGED');require(native>0,'EXTERNAL_FEE_INSUFFICIENT')
        target=self.sol_account(recipient);notice='';instructions=[];rent=0
        if target is None:
            require(recipient.is_on_curve(),'RECIPIENT_UNSUPPORTED');notice='未使用の宛先です。アドレスを確認してください。'
        else:require(not target['executable'],'RECIPIENT_UNSUPPORTED')
        if asset=='SOL':
            require(target is None or target['owner']==SYSTEM,'RECIPIENT_UNSUPPORTED');require(recipient.is_on_curve(),'RECIPIENT_UNSUPPORTED')
            units=1 if maximum else amount_units(text,9,64);require(native>=units,'INSUFFICIENT_BALANCE');decimals=9;instructions=[transfer(TransferParams(from_pubkey=payer,to_pubkey=recipient,lamports=units))]
        else:
            mint=self.sol_account(NEET);require(mint and mint['owner'] in TOKENS,'EXTERNAL_PROTOCOL_CHANGED');info=mint['data']['parsed']['info'];require(mint['data']['parsed']['type']=='mint' and info['isInitialized'] is True,'EXTERNAL_PROTOCOL_CHANGED')
            require(all(v.get('extension') in ('metadataPointer','tokenMetadata') for v in info.get('extensions',[])),'EXTERNAL_PROTOCOL_CHANGED');decimals=info['decimals'];require(type(decimals) is int and 0<=decimals<=36,'EXTERNAL_PROTOCOL_CHANGED');units=1 if maximum else amount_units(text,decimals,64);program=Pubkey.from_string(mint['owner']);mint_key=Pubkey.from_string(NEET)
            if target and target['owner'] in TOKENS:
                parsed=target['data']['parsed'];token=parsed['info'];require(target['owner']==str(program) and parsed['type']=='account' and token['mint']==NEET and token.get('state')!='frozen','RECIPIENT_UNSUPPORTED');dest=recipient;notice='宛先はNEETのトークン口座です。所有者：'+token['owner']
            else:
                require(target is None or target['owner']==SYSTEM,'RECIPIENT_UNSUPPORTED');require(recipient.is_on_curve(),'RECIPIENT_UNSUPPORTED');dest=get_associated_token_address(recipient,mint_key,program);ata=self.sol_account(dest)
                if ata is None:
                    instructions.append(create_idempotent_associated_token_account(payer,recipient,mint_key,program));rent=self.rpc('getMinimumBalanceForRentExemption',[170 if str(program).startswith('Tokenz') else 165]);require(type(rent) is int and 0<rent<2**64,'EXTERNAL_PROTOCOL_CHANGED');notice+='\n受取用NEET口座を作成します。SOLの口座作成預託額も必要です。'
                else:
                    parsed=ata['data']['parsed'];token=parsed['info'];require(ata['owner']==str(program) and parsed['type']=='account' and token['mint']==NEET and token['owner']==to and token.get('state')!='frozen','RECIPIENT_UNSUPPORTED')
            entries=self.rpc('getTokenAccountsByOwner',[self.address,{'mint':NEET},{'encoding':'jsonParsed','commitment':'finalized'}])['value'];sources=[]
            require(type(entries) is list and len(entries)<=64,'EXTERNAL_PROTOCOL_CHANGED')
            for entry in entries:
                token=entry['account']['data']['parsed']['info'];require(token['owner']==self.address and token['mint']==NEET and token['tokenAmount']['decimals']==decimals and entry['account']['owner']==str(program),'EXTERNAL_PROTOCOL_CHANGED')
                raw=token['tokenAmount']['amount'];require(type(raw) is str and re.fullmatch('[0-9]{1,20}',raw) and int(raw)<2**64,'EXTERNAL_PROTOCOL_CHANGED')
                if token.get('state')!='frozen':sources.append((int(raw),entry['pubkey']))
            if maximum:
                units=sum(b for b,_ in sources);require(units>0,'INSUFFICIENT_BALANCE');require(units==sum(b for b,_ in sorted(sources,reverse=True)[:4]),'EXTERNAL_MAX_LIMIT')
            remaining=units
            for balance,source in sorted(sources,reverse=True)[:4]:
                used=min(remaining,balance)
                if used:instructions.append(transfer_checked(TransferCheckedParams(program_id=program,source=Pubkey.from_string(source),mint=mint_key,dest=dest,owner=payer,amount=used,decimals=decimals)));remaining-=used
                if not remaining:break
            require(remaining==0,'INSUFFICIENT_BALANCE')
        latest=self.rpc('getLatestBlockhash',[{'commitment':'finalized'}])['value'];message=Message.new_with_blockhash(instructions,payer,Hash.from_string(latest['blockhash']));encoded=base64.b64encode(bytes(message)).decode()
        fee=self.rpc('getFeeForMessage',[encoded,{'commitment':'finalized'}])['value'];require(type(fee) is int and fee>0,'EXTERNAL_PREFLIGHT_FAILED')
        if maximum and asset=='SOL':
            units=native-fee;require(units>0,'EXTERNAL_FEE_INSUFFICIENT')
            instructions=[transfer(TransferParams(from_pubkey=payer,to_pubkey=recipient,lamports=units))]
            message=Message.new_with_blockhash(instructions,payer,Hash.from_string(latest['blockhash']));encoded=base64.b64encode(bytes(message)).decode()
            checked_fee=self.rpc('getFeeForMessage',[encoded,{'commitment':'finalized'}])['value'];require(type(checked_fee) is int and checked_fee==fee,'EXTERNAL_MAX_UNAVAILABLE')
        require(native>=fee+rent+(units if asset=='SOL' else 0),'EXTERNAL_FEE_INSUFFICIENT')
        tx=Transaction.new_unsigned(message);require(len(bytes(tx))<=1232,'EXTERNAL_MAX_LIMIT');self.simulate(bytes(tx),signed=False)
        return {'units':str(units),'amount':model.format_amount(units,decimals),'decimals':decimals,'fee':str(fee),'rent':str(rent),'native_balance':str(native),'fee_asset':'SOL','notice':notice.strip(),'message':encoded,'last_valid_height':latest['lastValidBlockHeight']}
    def simulate(self,raw,signed=True):
        value=self.rpc('simulateTransaction',[base64.b64encode(raw).decode(),{'encoding':'base64','sigVerify':signed,'commitment':'confirmed'}])
        require(type(value) is dict and type(value.get('value')) is dict and 'err' in value['value'] and value['value']['err'] is None,'EXTERNAL_PREFLIGHT_FAILED')
    def unlock(self,password):
        vault=polygon_wallet if self.chain=='polygon' else solana_wallet;value=vault.unlock(password)
        if value['mnemonic'] is not None:value=vault.from_seed(value['mnemonic'],self.profile.get('selected_account',0))
        require(value['address'].lower()==self.address.lower() if self.chain=='polygon' else value['address']==self.address,'EXTERNAL_CONTEXT_MISMATCH');return value
    def submit(self,review,password):
        if self.journal():return self.status()
        value=self.prepare_signed(review,password)
        write_json(self.path,value)
        try:self.broadcast(value)
        except CoreError as error:
            if error.code=='EXTERNAL_RPC_FAILED':return self.pending_result(value,error,'broadcast')
            raise
        return self.status()
    def prepare_signed(self,review,password,shop=None):
        require(review.get('chain')==self.chain and review.get('address')==self.address and review.get('rpc')==self.profile['rpc'] and 0<=int(time.time())-review['created_at']<=120,'TRANSFER_REVIEW_CHANGED')
        require(review['amount']==model.format_amount(int(review['units']),review['decimals']),'TRANSFER_REVIEW_CHANGED')
        fresh=self.quote(review['asset'],review['to'],review['input_amount'])
        require(all(fresh[k]==review[k] for k in ('units','asset','decimals','to')) and int(fresh['fee'])<=int(review['fee']) and int(fresh['rent'])<=int(review['rent']),'TRANSFER_REVIEW_CHANGED')
        require(int(fresh['native_balance'])>=int(review['fee'])+int(review['rent'])+(int(review['units']) if review['asset'] in ('POL','SOL') else 0),'EXTERNAL_FEE_INSUFFICIENT')
        secret=None
        try:
            secret=self.unlock(password)
            if self.chain=='polygon':
                from eth_account import Account
                for field in ('to','value','data','nonce','chainId'):require(fresh['tx'][field]==review['tx'][field],'TRANSFER_REVIEW_CHANGED')
                require(fresh['gas_estimate']<=integer(review['tx']['gas']),'TRANSFER_REVIEW_CHANGED')
                signed=Account.sign_transaction(review['tx'],bytes.fromhex(secret['private']));raw='0x'+bytes(signed.raw_transaction).hex();txid='0x'+bytes(signed.hash).hex()
            else:
                from solders.keypair import Keypair
                from solders.message import Message
                from solders.transaction import Transaction
                original=Message.from_bytes(base64.b64decode(review['message'],validate=True));current=Message.from_bytes(base64.b64decode(fresh['message'],validate=True))
                require(original.account_keys==current.account_keys and original.instructions==current.instructions and original.header==current.header,'TRANSFER_REVIEW_CHANGED')
                require(self.rpc('isBlockhashValid',[str(original.recent_blockhash),{'commitment':'confirmed'}])['value'] is True,'EXTERNAL_BLOCKHASH_EXPIRED')
                tx=Transaction.new_unsigned(original);tx.sign([Keypair.from_seed(bytes.fromhex(secret['private']))],original.recent_blockhash);tx.verify();self.simulate(bytes(tx));raw=base64.b64encode(bytes(tx)).decode();txid=str(tx.signatures[0])
            if shop:
                from .shop import sign_source
                actor,order=shop
                order['txid']=txid
                sign_source(secret,actor,order)
        finally:secret=None;password=None
        value={'chain':self.chain,'address':self.address,'rpc':self.profile['rpc'],'review':review,'raw':raw,'txid':txid,'state':'UNCONFIRMED'}
        self.verify_signed(value)
        return value
    def verify_signed(self,value):
        try:
            review=value['review'];require(review['chain']==self.chain and review['address']==self.address and review['rpc']==self.profile['rpc'] and review['amount']==model.format_amount(int(review['units']),review['decimals']),'EXTERNAL_JOURNAL_INVALID')
            if self.chain=='polygon':
                from eth_account import Account
                from Crypto.Hash import keccak
                raw=bytes.fromhex(value['raw'].removeprefix('0x'));require(len(raw)<=8192 and Account.recover_transaction(raw).lower()==self.address.lower(),'EXTERNAL_JOURNAL_INVALID');require('0x'+keccak.new(digest_bits=256,data=raw).hexdigest()==value['txid'],'EXTERNAL_JOURNAL_INVALID')
                require(review['asset'] in ('POL','NTT'),'EXTERNAL_JOURNAL_INVALID')
                destination=polygon_address(review['to']);units=int(review['units'])
                if review['asset']=='POL':require(value['review']['tx']['to']==destination and integer(value['review']['tx']['value'])==units and value['review']['tx']['data']=='0x','EXTERNAL_JOURNAL_INVALID')
                else:require(value['review']['tx']['to'].lower()==NTT.lower() and integer(value['review']['tx']['value'])==0 and value['review']['tx']['data']=='0xa9059cbb'+destination[2:].lower().rjust(64,'0')+hex(units)[2:].rjust(64,'0'),'EXTERNAL_JOURNAL_INVALID')
                from eth_account.typed_transactions import TypedTransaction
                from hexbytes import HexBytes
                actual=TypedTransaction.from_bytes(HexBytes(raw)).as_dict();expected=value['review']['tx']
                require(actual['chainId']==137 and all(actual[k]==integer(expected[k]) for k in ('nonce','gas','value','maxFeePerGas','maxPriorityFeePerGas')) and bytes(actual['to']).hex()==expected['to'][2:].lower() and bytes(actual['data']).hex()==expected['data'][2:],'EXTERNAL_JOURNAL_INVALID')
            else:
                from solders.transaction import Transaction
                tx=Transaction.from_bytes(base64.b64decode(value['raw'],validate=True));tx.verify();require(len(bytes(tx))<=1232 and str(tx.signatures[0])==value['txid'] and str(tx.message.account_keys[0])==self.address and base64.b64encode(bytes(tx.message)).decode()==value['review']['message'],'EXTERNAL_JOURNAL_INVALID')
        except (ValueError,KeyError,TypeError):raise CoreError('EXTERNAL_JOURNAL_INVALID') from None
    def broadcast(self,value):
        if self.chain=='polygon':result=self.rpc('eth_sendRawTransaction',[value['raw']])
        else:result=self.rpc('sendTransaction',[value['raw'],{'encoding':'base64','skipPreflight':False,'preflightCommitment':'confirmed','maxRetries':3}])
        require(result==value['txid'],'EXTERNAL_RECEIPT_INVALID')
    def resume(self):
        value=self.journal()
        if not value:return self.status()
        if value.get('shop_order'):return self.status()
        result=self.status()
        if result['state']=='UNCONFIRMED':self.network();self.broadcast(value)
        return self.status()
    def pending_result(self,value,error=None,phase='status'):
        review=value['review'];result={'state':'UNCONFIRMED','txid':value['txid'],'asset':review['asset'],'amount':review['amount'],'to':review['to'],'height':None,'chain':self.chain}
        if error:result.update(rpc_warning=error.code,diagnostic={**getattr(error,'diagnostic',{}),'phase':phase})
        return result
    def status(self):
        value=self.journal()
        try:return self._status()
        except CoreError as error:
            if value and error.code=='EXTERNAL_RPC_FAILED':return self.pending_result(value,error)
            raise
        except (KeyError,TypeError,ValueError,IndexError):raise CoreError('EXTERNAL_PROTOCOL_CHANGED') from None
    def _status(self):
        value=self.journal()
        if not value:
            last=self.path.with_name('last.json');return decode(last.read_bytes()).get('summary') if last.exists() else None
        if value.get('shop_order'):
            # A finalized transfer by itself does not prove NEECO was credited.
            return dict(self.pending_result(value),state='SHOP_PENDING')
        self.network();txid=value['txid'];state='UNCONFIRMED';height=None
        if self.chain=='polygon':
            receipt=self.rpc('eth_getTransactionReceipt',[txid])
            if receipt:
                require(receipt['transactionHash'].lower()==txid.lower(),'EXTERNAL_RECEIPT_INVALID');height=integer(receipt['blockNumber']);outcome=integer(receipt['status'],8);require(outcome in (0,1),'EXTERNAL_RECEIPT_INVALID')
                finalized=self.rpc('eth_getBlockByNumber',['finalized',False]);state=('COMMITTED' if outcome else 'FAILED') if integer(finalized['number'])>=height else 'CONFIRMING'
        else:
            entries=self.rpc('getSignatureStatuses',[[txid],{'searchTransactionHistory':True}])['value'];require(type(entries) is list and len(entries)==1,'EXTERNAL_RECEIPT_INVALID');receipt=entries[0]
            if receipt:
                state=('FAILED' if receipt.get('err') else 'COMMITTED') if receipt.get('confirmationStatus')=='finalized' else 'CONFIRMING';height=receipt['slot']
            elif self.rpc('getBlockHeight',[{'commitment':'finalized'}])>value['review']['last_valid_height']:state='EXPIRED_UNCONFIRMED'
        review=value['review'];summary={'state':state,'txid':txid,'asset':review['asset'],'amount':review['amount'],'to':review['to'],'height':height,'chain':self.chain}
        if state in ('COMMITTED','FAILED'):write_json(self.path.with_name('last.json'),{'summary':summary});self.path.unlink()
        return summary
