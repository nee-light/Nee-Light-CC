"""Verified Core backup notices and account-wide resource fee quotes.

Timers are projected from signed Core time using a monotonic clock. A network
failure never clears an already announced stop or changes a signed fee.
"""
import math
from datetime import datetime,timedelta
from nee_core.protocol import require,check_envelope,canonical,amount,MAX_INT
from nee_core.resource_fees import TIERS
from nee_core.nlsc_rules import JST
from .language import tr

PHASES={'IDLE','ANNOUNCED','DRAINING','SEALING','RESETTING','PACKING','ENCRYPTING','VERIFYING','COMPLETE','FAILED','CANCELLED'}
BACKUP_NOTICE='{0} ～計画バックアップを行います。処理中は操作ができません。'
ACTIVE={'DRAINING','SEALING','RESETTING','PACKING','ENCRYPTING','VERIFYING','FAILED'}

def verified_notice(proof,profile):
    require(type(proof) is dict and len(canonical(proof))<=32768,'MAINTENANCE_INVALID')
    b=check_envelope(profile['core_public_key'],'maintenance-state',proof)
    require(b.get('chain_id')==profile['chain_id'],'WRONG_CHAIN')
    require(b.get('phase') in PHASES,'MAINTENANCE_INVALID')
    for name in ('visible','game_start_blocked','writes_blocked'):
        require(type(b.get(name)) is bool,'MAINTENANCE_INVALID')
    for name in ('operations_disabled','show_overlay'):
        require(name not in b or type(b[name]) is bool,'MAINTENANCE_INVALID')
    require(type(b.get('notice_ja','')) is str and len(b.get('notice_ja',''))<=2000,'MAINTENANCE_INVALID')
    if 'server_time' in b:require(type(b['server_time']) is int and 0<=b['server_time']<=MAX_INT,'MAINTENANCE_INVALID')
    if b['phase']!='IDLE':
        require(type(b.get('id')) is str and len(b['id'])==32,'MAINTENANCE_INVALID')
        for name in ('starts_at','server_time','estimated_seconds'):
            require(type(b.get(name)) is int and 0<=b[name]<=MAX_INT,'MAINTENANCE_INVALID')
        require(1<=b['estimated_seconds']<=86400,'MAINTENANCE_INVALID')
    for name in ('files_processed','files_total','bytes_processed','pages_processed','pages_total'):
        require(name not in b or b[name] is None or type(b[name]) is int and 0<=b[name]<=MAX_INT,'MAINTENANCE_INVALID')
    return dict(b)

def project_notice(notice,received_at,now):
    if not notice:return {'phase':'UNKNOWN','visible':False,'operations_disabled':False,'game_start_blocked':False,'show_overlay':False,'countdown_seconds':None}
    b=dict(notice);elapsed=max(0,now-received_at)
    relevant=b['phase'] not in ('IDLE','COMPLETE','CANCELLED')
    seconds=max(0,math.ceil(b.get('starts_at',0)-b.get('server_time',0)-elapsed))
    b['visible']=bool(relevant and (seconds<=43200 or b['phase'] in ACTIVE))
    b['show_overlay']=bool(relevant and seconds<=7200)
    b['game_start_blocked']=bool(b.get('game_start_blocked') or relevant and seconds<=3600)
    b['operations_disabled']=bool(b.get('operations_disabled') or b.get('writes_blocked') or b['phase'] in ACTIVE or relevant and seconds==0)
    b['countdown_seconds']=seconds if relevant and seconds<=600 else None
    b['stale']=elapsed>30
    if b['visible'] and not b.get('notice_ja'):
        b['notice_ja']=BACKUP_NOTICE.format(datetime.fromtimestamp(b['starts_at'],JST).strftime('%Y-%m-%d %H:%M'))
    return b

def notice_text(view):
    text=view.get('notice_ja','')
    if text and type(view.get('starts_at')) is int:
        starts=datetime.fromtimestamp(view['starts_at'],JST).strftime('%Y-%m-%d %H:%M')
        if text==BACKUP_NOTICE.format(starts):text=tr(BACKUP_NOTICE,starts)
    if not text and view.get('operations_disabled'):text=tr('計画バックアップ処理中です。操作せずにお待ちください。')
    count=view.get('countdown_seconds')
    if count is not None and count>0:text+='  '+tr('開始まで {0}',f'{count//60:02d}:{count%60:02d}')
    if view.get('operations_disabled'):
        minutes=math.ceil(view.get('estimated_seconds',600)/60)
        text+='\n'+tr('停止時間の目安：約{0}分（完了を確認して再開します）',minutes)
        names={'ANNOUNCED':'停止・精算を確認中','DRAINING':'受付済み処理の精算中','SEALING':'NLSCの締めを確認中','RESETTING':'NLSCを整理中','PACKING':'データをバックアップ中','ENCRYPTING':'暗号化中','VERIFYING':'バックアップを検証中','FAILED':'バックアップの確認待ち'}
        text+='\n'+tr(names.get(view.get('phase'),'状態を確認中'))
        metrics=[]
        for key,title in (('files_processed','ファイル'),('pages_processed','ページ'),('bytes_processed','bytes')):
            if key in view:metrics.append(tr(title)+' '+str(view[key]))
        if metrics:text+=' / '+' / '.join(metrics)
        if type(view.get('server_time')) is int:text+='\n'+tr('状態確認 {0}（日本時間）',datetime.fromtimestamp(view['server_time'],JST).strftime('%H:%M:%S'))
    if view.get('stale') and text:text+='\n'+tr('最新状態を再確認しています。')
    return text

def verified_fee(proof,info,account):
    require(type(proof) is dict and len(canonical(proof))<=16384,'RESOURCE_FEE_INVALID')
    b=check_envelope(info['core_public_key'],'resource-fee',proof)
    require(b.get('chain_id')==info['chain_id'] and b.get('account')==account,'WRONG_CHAIN')
    for name in ('height','timestamp','successful_writes','next_ordinal','resets_at'):
        require(type(b.get(name)) is int and 0<=b[name]<=MAX_INT,'RESOURCE_FEE_INVALID')
    require(b['next_ordinal']==b['successful_writes']+1 and b.get('timezone')=='Asia/Tokyo','RESOURCE_FEE_INVALID')
    require(type(b.get('day')) is str and b['day']==datetime.fromtimestamp(b['timestamp'],JST).date().isoformat(),'RESOURCE_FEE_INVALID')
    expected_reset=int((datetime.fromtimestamp(b['timestamp'],JST).replace(hour=0,minute=0,second=0,microsecond=0)+timedelta(days=1)).timestamp())
    require(b['resets_at']==expected_reset,'RESOURCE_FEE_INVALID')
    require(b.get('tiers')==[{'first':n,'hundredths_neeco':fee} for n,fee in TIERS],'RESOURCE_FEE_INVALID')
    amount(b.get('fee'),True);amount(b.get('basic_fee'),True)
    expected=b['basic_fee']
    for first,hundredths in TIERS:
        if b['next_ordinal']>=first:
            require(info['decimals']>=2,'RESOURCE_FEE_INVALID')
            expected=str(hundredths*10**(info['decimals']-2))
    require(b['fee']==expected,'RESOURCE_FEE_INVALID')
    return dict(b)

# The Session mixin uses the same authenticated transport as wallet commands.
class Reads:
    def maintenance(self):
        try:proof=self.api('GET','/api/v1/public/maintenance')
        except Exception as error:
            if getattr(error,'status',None)!=404 or self.wallet is None:raise
            if not self.token:self.login()
            proof=self.api('GET','/api/v1/maintenance')
        return verified_notice(proof,self.info)
    def resource_fee_quote(self):
        return verified_fee(self.api('GET','/api/v1/client/resource-fee'),self.info,self.wallet.account)
