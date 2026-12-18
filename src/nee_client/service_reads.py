"""Core 0.5.2 presence, plain-text notifications and on-demand resource reads."""
from urllib.parse import quote
from nee_core import HISTORY_RELEASES
from nee_core.protocol import require,digest,verify,account_id
from . import CORE_RELEASE

class ServiceReads:
    def notices(self):
        self.api('POST','/api/v1/client/presence',{})
        value=self.api('GET','/api/v1/client/notifications?after=0')
        require(type(value.get('timestamp')) is int and type(value.get('items')) is list and len(value['items'])<=1000,'NOTIFICATION_INVALID')
        for item in value['items']:
            require(type(item.get('id')) is int and type(item.get('text')) is str and len(item['text'])<=1000
                    and type(item.get('expires_at')) is int and item.get('plain_text') is True,'NOTIFICATION_INVALID')
            interval=item.get('repeat_seconds',300)
            require(type(interval) is int and 0<=interval<=86400,'NOTIFICATION_INVALID')
        return value
    def resource_detail(self,request):
        require(type(request) is str and len(request)==32 and all(c in '0123456789abcdef' for c in request),'INVALID_IDENTIFIER')
        value=self.api('GET','/api/v1/resources/'+quote(request,safe=''))
        require(value.get('request_id')==request,'RESOURCE_HASH_MISMATCH')
        if value['visibility']=='public':
            require(type(value['payload']) is str and digest(value['payload'])==value['payload_hash'],'RESOURCE_HASH_MISMATCH')
            signed=value['signed_command'];body=signed['body'];resource=body['resource']
            key=self.api('GET','/api/v1/public/keys/'+value['author'])
            require(key['chain_id']==self.info['chain_id'] and account_id(key['public_key'])==value['author'],'WRONG_CHAIN')
            verify(key['public_key'],'command',body,signed['signature'])
            require(body['request_id']==request and body['actor']==value['author'] and body['chain_id']==self.info['chain_id'] and body['release'] in HISTORY_RELEASES,'WRONG_CHAIN')
            require(all(resource[k]==value[k] for k in ('resource_tag','app_id','visibility','recipients','payload')),'RESOURCE_HASH_MISMATCH')
            return {'resource_text':value['payload'],'resource_verification':'本文ハッシュ・作成者署名を検証済み','resource_meta':{k:value[k] for k in ('resource_tag','app_id','visibility')}}
        from nee_core.resource_crypto import decrypt
        require(value['visibility']=='recipients' and self.wallet.account in value['recipients'],'PERMISSION_DENIED')
        return {'resource_text':decrypt(value['payload'],self.wallet.key),'resource_verification':'本人宛の暗号文を端末内で復号（作成者署名はAPI未提供）','resource_meta':{k:value[k] for k in ('resource_tag','app_id','visibility')}}
