"""Read-only RPC for existing Polygon/Solana public addresses. No signing."""
import time
import re
import json
import math
import httpx
from nee_core.protocol import CoreError,require
from .model import validate_url,format_amount

NTT='0x4F274A7da3F8A6019C00A32E929D5F2886f1ac1F'
NEET='F5LqvQjj6znWSJ6HXDXvV3HEDqrCzUuu4eNN6tEApump'
B58='123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'

def valid_address(chain,address):
    if chain=='polygon':return bool(re.fullmatch('0x[0-9a-fA-F]{40}',address))
    if chain!='solana' or not 32<=len(address)<=44 or any(c not in B58 for c in address):return False
    n=0
    for c in address:n=n*58+B58.index(c)
    size=(n.bit_length()+7)//8+len(address)-len(address.lstrip('1'))
    return size==32

def rpc_decode(raw):
    """Parse third-party RPC JSON, never NEECO signed/consensus data.

    Solana uses uint64 (e.g. rentEpoch=2**64-1) and display-only finite
    floating-point fields (e.g. uiAmount). Exact monetary values still come
    only from integer lamports / raw token amount strings below.
    """
    require(len(raw)<=1024*1024,'EXTERNAL_RPC_FAILED')
    def pairs(items):
        result={}
        for key,value in items:
            require(key not in result,'EXTERNAL_RPC_INVALID_JSON');result[key]=value
        return result
    def constant(value):raise CoreError('EXTERNAL_RPC_INVALID_JSON')
    try:value=json.loads(raw,object_pairs_hook=pairs,parse_constant=constant)
    except (ValueError,UnicodeError,RecursionError):raise CoreError('EXTERNAL_RPC_INVALID_JSON') from None
    def check(item,depth=0):
        require(depth<=20,'EXTERNAL_RPC_INVALID_JSON')
        if item is None or type(item) is bool:return
        if type(item) is int:require(-(2**63)<=item<=2**64-1,'EXTERNAL_RPC_INVALID_JSON')
        elif type(item) is float:require(math.isfinite(item),'EXTERNAL_RPC_INVALID_JSON')
        elif type(item) is str:
            require(len(item)<=16384,'EXTERNAL_RPC_INVALID_JSON')
            try:item.encode('utf-8',errors='strict')
            except UnicodeError:raise CoreError('EXTERNAL_RPC_INVALID_JSON') from None
        elif type(item) is list:
            for child in item:check(child,depth+1)
        elif type(item) is dict:
            for key,child in item.items():check(key,depth+1);check(child,depth+1)
        else:raise CoreError('EXTERNAL_RPC_INVALID_JSON')
    check(value);require(type(value) is dict,'EXTERNAL_RPC_INVALID_JSON');return value

class Reader:
    def __init__(self,chain,profile,transport=None):
        require(chain in ('polygon','solana'),'WRONG_CHAIN')
        require(valid_address(chain,profile['address']),'PUBLIC_ADDRESS_INVALID')
        self.chain=chain;self.address=profile['address'];self.rpc_count=0;self.request_bytes=0;self.response_bytes=0
        self.http=httpx.Client(base_url=validate_url(profile['rpc'],'production'),transport=transport,
            timeout=httpx.Timeout(15,connect=5),follow_redirects=False,trust_env=False)
    def close(self):self.http.close()
    def rpc(self,method,params):
        # Diagnostics contain only the method and numeric protocol codes.
        diagnostic={'method':method,'phase':'rpc'}
        payload={'jsonrpc':'2.0','id':1,'method':method,'params':params};self.rpc_count+=1;self.request_bytes+=len(json.dumps(payload,separators=(',',':')).encode())
        try:
            with self.http.stream('POST','/',json=payload) as response:
                diagnostic['http_status']=response.status_code
                require(response.status_code==200,'EXTERNAL_RPC_FAILED')
                raw=bytearray()
                for chunk in response.iter_bytes():
                    require(len(raw)+len(chunk)<=1024*1024,'EXTERNAL_RPC_FAILED');raw.extend(chunk)
                self.response_bytes+=len(raw);value=rpc_decode(raw)
                err=value.get('error')
                if type(err) is dict:
                    if type(err.get('code')) is int:diagnostic['rpc_code']=err['code']
                    if err.get('code')==-32601:raise CoreError('EXTERNAL_RPC_UNSUPPORTED')
                    if err.get('code')==-32015:raise CoreError('HISTORY_VERSION_UNSUPPORTED')
                require(value.get('id')==1 and 'result' in value and not err,'EXTERNAL_RPC_FAILED')
                return value['result']
        except httpx.HTTPError:
            error=CoreError('EXTERNAL_RPC_FAILED');error.diagnostic=diagnostic;raise error from None
        except CoreError as error:
            error.diagnostic=diagnostic;raise
    def refresh(self):
        try:return self._refresh()
        except (KeyError,TypeError,IndexError,AttributeError,ValueError):raise CoreError('EXTERNAL_PROTOCOL_CHANGED') from None
    def _refresh(self):
        if self.chain=='polygon':
            require(self.rpc('eth_chainId',[])=='0x89','WRONG_CHAIN')
            block=self.rpc('eth_blockNumber',[])
            def number(value):
                require(isinstance(value,str) and bool(re.fullmatch('0x[0-9a-fA-F]{1,64}',value)),'EXTERNAL_RPC_FAILED')
                return int(value,16)
            height=number(block)
            native=number(self.rpc('eth_getBalance',[self.address,block]))
            decimals=number(self.rpc('eth_call',[{'to':NTT,'data':'0x313ce567'},block]))
            require(decimals<=36,'EXTERNAL_PROTOCOL_CHANGED')
            units=number(self.rpc('eth_call',[{'to':NTT,'data':'0x70a08231'+self.address[2:].lower().rjust(64,'0')},block]))
            native_decimals=18
        else:
            commitment={'commitment':'finalized'}
            balance=self.rpc('getBalance',[self.address,commitment]);native=balance['value'];native_decimals=9
            require(type(native) is int and 0<=native<=2**64-1,'EXTERNAL_RPC_FAILED')
            mint=self.rpc('getAccountInfo',[NEET,{'encoding':'jsonParsed',**commitment}])
            data=mint['value']['data']
            if data.get('program') is not None:require(data['program'] in ('spl-token','spl-token-2022'),'EXTERNAL_PROTOCOL_CHANGED')
            decimals=data['parsed']['info']['decimals']
            require(type(decimals) is int and 0<=decimals<=36,'EXTERNAL_PROTOCOL_CHANGED')
            accounts=self.rpc('getTokenAccountsByOwner',[self.address,{'mint':NEET},{'encoding':'jsonParsed',**commitment}])
            units=0
            for entry in accounts['value']:
                info=entry['account']['data']['parsed']['info']
                require(info['mint']==NEET and info['owner']==self.address and info['tokenAmount']['decimals']==decimals,'EXTERNAL_RPC_FAILED')
                raw_amount=info['tokenAmount']['amount']
                require(type(raw_amount) is str and re.fullmatch('[0-9]{1,20}',raw_amount) is not None and int(raw_amount)<=2**64-1,'EXTERNAL_RPC_FAILED')
                require(type(info['tokenAmount']['decimals']) is int,'EXTERNAL_RPC_FAILED')
                units+=int(raw_amount)
            height=accounts['context']['slot']
        quantity=format_amount(units,decimals);native_quantity=format_amount(native,native_decimals)
        return {'address':self.address,'quantity':'0' if int(units)==0 else quantity,'native':'0' if int(native)==0 else native_quantity,
            'height':height,'at':int(time.time()),'symbol':'NTT' if self.chain=='polygon' else 'NEET'}
