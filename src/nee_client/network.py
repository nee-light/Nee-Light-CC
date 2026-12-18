from nee_core import HISTORY_RELEASES
import time
import uuid
from .transfers import Transfers
from .commands import Commands
from .service_reads import ServiceReads
from .maintenance import Reads as MaintenanceReads
import math
from datetime import datetime,timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
import httpx
from nee_core.protocol import CoreError,decode,write_json,envelope,require,verify,digest,request_id
from . import VERSION,CORE_RELEASE,CLIENT_API_VERSION
from . import model

class ClientError(CoreError):
    def __init__(self,code,status=409,trace="",required_version="",wait=0,retryable=False):
        super().__init__(code,status);self.trace=trace;self.required_version=required_version
        self.wait,self.retryable=wait,retryable

LIMIT_CODES={'REQUEST_RATE_LIMIT','HTTP_CAPACITY','AUTH_RATE_LIMIT','ACCOUNT_RATE_LIMIT','ACCOUNT_CAPACITY'}

def retry_delay(value,default=5):
    try:
        delay=float(value)
        if not math.isfinite(delay):raise ValueError()
    except (ValueError,TypeError):
        try:delay=(parsedate_to_datetime(value)-datetime.now(timezone.utc)).total_seconds()
        except (ValueError,TypeError,OverflowError):delay=default
    return max(1,min(300,math.ceil(delay)))

class Session(Commands,Transfers,ServiceReads,MaintenanceReads):
    def __init__(self,environment,profile,wallet,trust=lambda info:False,transport=None,resolver=None):
        self.environment,self.profile,self.wallet,self.trust=environment,dict(profile),wallet,trust
        self.token="";self.info=None;self.not_before=0;self.transport=transport;self.on_resolved=lambda *a:None
        self.http=None;self.resolver=resolver
        if profile.get("url"):self.open_http(profile["url"])

    def open_http(self,url):
        if self.http:self.http.close()
        self.http=httpx.Client(base_url=model.validate_url(url,self.environment),
            timeout=httpx.Timeout(15,connect=5),follow_redirects=False,trust_env=False,transport=self.transport,
            headers={"X-Nee-Release":CORE_RELEASE})

    def close(self):
        self.token=""
        if self.http:self.http.close()

    def prepare(self,cancel=None):
        if self.transport is not None:return
        from .discovery import resolve
        resolved,source=(self.resolver or resolve)(self.environment,self.profile,cancel)
        if any(resolved.get(k)!=self.profile.get(k) for k in ('url','chain_id','core_public_key','genesis_hash')) or self.http is None:
            self.profile=resolved;self.token="";self.info=None;self.open_http(resolved['url'])
        self.on_resolved(resolved,source)

    def api(self,method,path,json=None,retry=True):
        if time.monotonic()<self.not_before:
            raise ClientError('RETRY_WAIT',429,trace=getattr(self,'limit_trace',''),wait=self.not_before-time.monotonic(),retryable=True)
        require(self.http is not None,"DISCOVERY_NOT_DEPLOYED")
        headers={"Authorization":"Bearer "+self.token} if self.token else {}
        try:
            with self.http.stream(method,path,json=json,headers=headers) as response:
                raw=bytearray()
                for chunk in response.iter_bytes():
                    require(len(raw)+len(chunk)<=1024*1024,"RESPONSE_TOO_LARGE");raw.extend(chunk)
                try:value=decode(raw)
                except CoreError:
                    client_route_missing = response.status_code == 404 and path.startswith('/api/v1/client/')
                    if not client_route_missing and response.status_code not in (429,502,503,504):raise
                    value={}
                if response.status_code>=400:
                    error=value.get("error",{}) if isinstance(value,dict) else {}
                    code=error.get("code","CLIENT_API_REQUIRED" if response.status_code==404 and path.startswith("/api/v1/client/") else "HTTP_ERROR")
                    limited=response.status_code in (429,503) and (code in LIMIT_CODES or code=='HTTP_ERROR')
                    temporary=(limited or (response.status_code in (502,503,504) and code=='HTTP_ERROR')
                               or (code in {'NODE_WAITING','CORE_BUSY'} and error.get('retryable') is True))
                    wait=retry_delay(response.headers.get('Retry-After')) if temporary else 0
                    if temporary:self.not_before=time.monotonic()+wait;self.limit_trace=str(error.get('trace_id',''))
                    if code=="AUTH_REQUIRED" and retry:
                        self.login();return self.api(method,path,json,retry=False)
                    raise ClientError(code,response.status_code,str(error.get("trace_id","")),
                        str(error.get('required_client_version') or error.get('required_core_release') or ''),wait,temporary)
                return value
        except httpx.HTTPError: raise ClientError("NETWORK_ERROR",503,retryable=True) from None

    def login(self):
        value=self.api("POST","/api/v1/client/challenge",{"public_key":self.wallet.public_key,
            "chain_id":self.info["chain_id"],"client_version":CLIENT_API_VERSION},retry=False)
        require(all(value.get(k)==v for k,v in {"chain_id":self.info["chain_id"],"environment":self.environment,
            "genesis_hash":self.info["genesis_hash"],"account_id":self.wallet.account,"public_key":self.wallet.public_key,
            "client_version":CLIENT_API_VERSION}.items()),"WRONG_CHAIN")
        signed=envelope(self.wallet.key,"client-auth",value)
        result=self.api("POST","/api/v1/client/session",signed,retry=False)
        require(result.get("account_id")==self.wallet.account and result.get("chain_id")==self.info["chain_id"],"WRONG_CHAIN")
        self.token=result["token"]

    def register(self,cancel):
        path=model.BASE/self.environment/"registration.json"
        pending=None
        if path.exists():
            pending=decode(path.read_bytes())
            if pending["body"]["actor"]!=self.wallet.account or pending["body"]["chain_id"]!=self.info["chain_id"]:
                raise ClientError("REGISTRATION_CONTEXT_MISMATCH")
            try:
                receipt=self.api("GET","/api/v1/requests/"+pending["body"]["request_id"])
                if receipt["status"]=="COMMITTED": path.unlink();return True
            except ClientError as error:
                if error.code!="REQUEST_NOT_FOUND": raise
                if pending["body"]["expires_at"]<self.api("GET","/api/v1/status")["timestamp"]:pending=None
        if pending is None:
            pending=envelope(self.wallet.key,"command",{"chain_id":self.info["chain_id"],"release":CORE_RELEASE,
                "request_id":request_id(self.info["chain_id"],self.wallet.account,1),"actor":self.wallet.account,"nonce":1,"expires_at":self.api("GET","/api/v1/status")["timestamp"]+3600,
                "type":"account.register","data":{"public_key":self.wallet.public_key}})
            write_json(path,pending)
        result=self.api("POST","/api/v1/commands",pending)
        for _ in range(16):
            if result.get("status")=="COMMITTED": path.unlink(missing_ok=True);return True
            if cancel and cancel.wait(.5): return False
            if not cancel: time.sleep(.5)
            result=self.api("GET","/api/v1/requests/"+pending["body"]["request_id"])
        return False

    def refresh(self,cancel=None,before=0):
        self.prepare(cancel)
        require(self.wallet.backed_up,"BACKUP_REQUIRED")
        info=self.api("GET","/api/v1/client/info",retry=False)
        try:model.check_info(info,self.environment,self.profile)
        except CoreError as error:
            required=info.get("required_client_version","") if error.code=="CLIENT_UPDATE_REQUIRED" else info.get("release","") if error.code=="VERSION_MISMATCH" else ""
            raise ClientError(error.code,error.status,required_version=required) from None
        if not all(self.profile.get(k) for k in ("chain_id","core_public_key","genesis_hash")):
            require(self.trust(info),"CORE_TRUST_CANCELLED")
            for k in ("chain_id","core_public_key","genesis_hash"): self.profile[k]=info[k]
        self.info=info
        if not self.token: self.login()
        try: account=self.api("GET","/api/v1/accounts/"+self.wallet.account)
        except ClientError as error:
            if error.code!="ACCOUNT_NOT_FOUND": raise
            if not self.register(cancel): return {"info":info,"pending":True,"status":self.api("GET","/api/v1/status")}
            account=self.api("GET","/api/v1/accounts/"+self.wallet.account)
        require(account.get("public_key")==self.wallet.public_key,"WRONG_CHAIN")
        # The command may have committed before its HTTP response was lost.
        # Confirm its receipt instead of constructing or replaying a new request.
        path=model.BASE/self.environment/'registration.json'
        if path.exists():
            pending=decode(path.read_bytes())['body']
            require(pending['actor']==self.wallet.account and pending['chain_id']==info['chain_id'],'REGISTRATION_CONTEXT_MISMATCH')
            receipt=self.api('GET','/api/v1/requests/'+pending['request_id'])
            if receipt.get('status')=='COMMITTED':path.unlink(missing_ok=True)
        return {"info":info,"pending":False,"account":account,"status":self.api("GET","/api/v1/status"),
            "history":self.api("GET",f"/api/v1/client/history?before={int(before)}&limit=20"),
            "games":self.api("GET","/api/v1/games"),"transfer":self.transfer_status(cancel)}


def verify_header(value,info):
    value={k:v for k,v in value.items() if k not in ('resource_text','resource','movements','decimals','movements_verified','to_alias','to','type','app_id','request_id','resource_visibility')}
    if value["height"]==0:
        require(value["hash"]==info["genesis_hash"],"INVALID_SIGNATURE")
        return {**value,"verification":"Genesis照合済み"}
    proof=value["proof"];body=proof["body"]
    verify(info["core_public_key"],"decision",body,proof["signature"])
    require(body["kind"]=="COMMIT" and body["height"]==value["height"] and body["chain_id"]==info["chain_id"] and body["genesis_hash"]==info["genesis_hash"] and body["release"] in HISTORY_RELEASES,"WRONG_CHAIN")
    require(digest(proof)==value["hash"],"INVALID_SIGNATURE")
    if value.get('transaction_proof'):
        signed=value['transaction_proof'];meta=signed['body']
        verify(info['core_public_key'],'public-transaction',meta,signed['signature'])
        require(meta['chain_id']==info['chain_id'] and meta['height']==value['height'] and meta['commit_hash']==value['hash'],'INVALID_SIGNATURE')
        require(type(meta['type']) is str and len(meta['type'])<=96 and type(meta['app_id']) is str and len(meta['app_id'])<=96 and (meta['to_alias'] is None or type(meta['to_alias']) is str and len(meta['to_alias'])<=32) and (meta['to'] is None or type(meta['to']) is str and len(meta['to'])<=96),'INVALID_SIGNATURE')
        value={**value,**{k:meta[k] for k in ('type','to','to_alias','app_id')}}
        if 'resource_visibility' in meta:
            require(meta['resource_visibility'] in ('none','public','recipients') and type(meta.get('request_id')) is str and len(meta['request_id'])==32 and all(c in '0123456789abcdef' for c in meta['request_id']),'INVALID_SIGNATURE')
            value.update(resource_visibility=meta['resource_visibility'],request_id=meta['request_id'])
    if value.get('movement_proof'):
        signed=value['movement_proof'];details=signed['body']
        verify(info['core_public_key'],'public-movements',details,signed['signature'])
        require(details['chain_id']==info['chain_id'] and details['height']==value['height'] and details['commit_hash']==value['hash'],'INVALID_SIGNATURE')
        require(type(details['decimals']) is int and 0<=details['decimals']<=12 and type(details['movements']) is list and len(details['movements'])<=10000,'INVALID_MOVEMENTS')
        for movement in details['movements']:
            require(movement.get('height')==value['height'] and type(movement.get('from')) is str and type(movement.get('to')) is str,'INVALID_MOVEMENTS')
            model.format_amount(movement['amount'],details['decimals'])
        value={**value,'movements':details['movements'],'decimals':details['decimals'],'movements_verified':True}
    if value.get('resource_proof'):
        signed=value['resource_proof'];resource=signed['body']
        verify(info['core_public_key'],'public-resource',resource,signed['signature'])
        require(resource['chain_id']==info['chain_id'] and resource['height']==value['height'] and resource['commit_hash']==value['hash'] and type(resource['text']) is str and len(resource['text'].encode('utf-8'))<=4096 and digest(resource['text'])==resource['payload_hash'],'RESOURCE_HASH_MISMATCH')
        if 'resource_visibility' in value:
            require(value['resource_visibility']=='public' and value['request_id']==resource.get('request_id'),'RESOURCE_HASH_MISMATCH')
        value={**value,'resource_text':resource['text'],'resource':{'resource_tag':resource['resource_tag'],'app_id':resource['app_id']},'resource_verification':'Coreの公開本文署名・本文ハッシュを検証済み'}
    return {**value,'verification':'Coreの確定署名と、提供されている公開詳細の署名を検証済み。状態の再計算は未実施'}
