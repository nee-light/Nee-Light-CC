"""Validate Core-signed NLSC snapshots before using money or start permission."""
from nee_core.protocol import require,verify,amount,MAX_INT,digest,canonical
from . import VERSION
import re
from datetime import date

STATES={'RUNNING','START_RESTRICTED','MAINTENANCE','MAINTENANCE_EXTENDED','ADMIN_STOPPED','RECOVERY_REQUIRED','CLOCK_ROLLBACK','RECOVERY_SETTLING','GAME_START_RESTRICTED'}
def available(value,app_id):
    require(type(value) is dict and value.get('app_id')==app_id and value.get('code') in STATES,'NLSC_STATE_INVALID')
    for name in ('players','max_players','height','timestamp','maintenance_start','cleanup_start','resume_at','start_cutoff'):
        require(type(value.get(name)) is int and 0<=value[name]<=MAX_INT,'NLSC_STATE_INVALID')
    require(value['max_players']>0 and all(type(value.get(k)) is bool for k in ('start_allowed','validator_ready','full')),'NLSC_STATE_INVALID')
    epoch=value.get('epoch')
    require(type(epoch) is str and re.fullmatch(r'\d{4}-\d{2}-\d{2}(?:~\d{8})?',epoch) is not None and value.get('timezone')=='Asia/Tokyo','NLSC_STATE_INVALID')
    try:date.fromisoformat(epoch[:10])
    except ValueError:require(False,'NLSC_STATE_INVALID')
    require(not value['start_allowed'] or value['code']=='RUNNING' and value['validator_ready'] and value['players']<value['max_players'],'NLSC_STATE_INVALID')
    return value

def snapshot(proof,profile,account,app_id='1'):
    require(type(proof) is dict and type(proof.get('body')) is dict,'NLSC_STATE_INVALID')
    b=proof['body'];verify(profile['core_public_key'],'nlsc-state',b,proof.get('signature'))
    require(b.get('chain_id')==profile['chain_id'],'WRONG_CHAIN');available(b.get('availability'),app_id)
    amount(b.get('wallet_balance'),True);require(type(b.get('main_height')) is int and b['main_height']>=0,'NLSC_STATE_INVALID')
    p=b.get('play');row=b.get('game')
    require((p is None)==(row is None),'NLSC_STATE_INVALID')
    if p is not None:
        require(type(p) is dict and p.get('account')==account and p.get('app_id')==app_id and p.get('nlsc') is True and p.get('status')=='NLSC_LOCKED','WRONG_CHAIN')
        require(type(row) is dict and type(row.get('sequence')) is int and 0<=row['sequence']<=MAX_INT and type(row.get('closed')) is bool,'NLSC_STATE_INVALID')
        require(row.get('basis_hash')==__import__('nee_core.protocol',fromlist=['digest']).digest(p),'NLSC_STATE_INVALID')
        for key in ('held','spent','earned'):amount(row.get(key),True)
        for key in ('deposited','reward_reserve'):amount(p.get(key),True)
        require(int(row['earned'])<=int(p['reward_reserve']) and int(row['held'])<=int(p['deposited'])+int(p['reward_reserve']),'NLSC_ESCROW_MISMATCH')
        require(int(row['held'])==int(p['deposited'])-int(row['spent'])+int(row['earned']),'NLSC_ESCROW_MISMATCH')
        result=row.get('last_result')
        if result:
            require(type(result) is dict and len(canonical(result))<=16384,'NLSC_STATE_INVALID')
            draw=result.get('proof');require(type(draw) is dict and type(draw.get('body')) is dict,'NLSC_STATE_INVALID');verify(profile['core_public_key'],'nlsc-draw',draw['body'],draw.get('signature'))
            require(type(draw['body'].get('command_hash')) is str and len(draw['body']['command_hash'])==64 and all(c in '0123456789abcdef' for c in draw['body']['command_hash']),'NLSC_STATE_INVALID')
            require(type(draw['body'].get('timestamp')) is int and p['created_at']<=draw['body']['timestamp']<=b['availability']['timestamp'],'NLSC_STATE_INVALID')
            amount(result.get('bet'),True);amount(result.get('payout'),True)
    module=b.get('module');ident=b.get('module_hash')
    require((module is None)==(ident is None),'GAME_MODULE_HASH')
    if module is not None:
        require(type(ident) is str and len(ident)==64 and digest(module)==ident,'GAME_MODULE_HASH')
        from nee_core.game_modules import validate,PREFIX
        validate(module)
        if p:require(p.get('module_hash')==ident and p.get('game_version')==module['version'] and p.get('module_limits')==module['limits'] and p['nlsc_rules']['engine']==PREFIX+ident,'GAME_MODULE_HASH')
    elif p:require(not p.get('module_hash') and p['nlsc_rules']['engine']=='nee-slots-v2','GAME_MODULE_HASH')
    limits=b.get('admin_limits')
    if limits is not None:
        require(type(limits) is dict and set(limits)=={'price','max_reward','nlsc_admin_limits'} and limits['nlsc_admin_limits'] is True,'NLSC_STATE_INVALID')
        for key in ('price','max_reward'):amount(limits[key],True)
        if p:
            require(all(p['rules'].get(k)==v for k,v in limits.items()),'NLSC_STATE_INVALID')
            result=row.get('last_result')
            if result:
                from nee_core.game_modules import check_admin_amounts
                check_admin_amounts(limits,int(result['bet']),int(result['payout']))
    return b

def check_compatibility(info):
    require(info.get('client_features',{}).get('nlsc') is True,'NLSC_CLIENT_REQUIRED')
    compat=info.get('compatibility',{});require(compat.get('nlsc_api')==3 and compat.get('consensus')==4,'CLIENT_UPDATE_REQUIRED')
    require('nlvm-1' in compat.get('game_runtimes',[]),'CLIENT_UPDATE_REQUIRED')
    from .updater import version_tuple
    require(version_tuple(compat.get('nlsc_client_required','0.0.0'))<=version_tuple(VERSION),'CLIENT_UPDATE_REQUIRED')

def entry_text(av):
    from .language import tr
    from datetime import datetime,timezone,timedelta
    clock=lambda t:datetime.fromtimestamp(t,timezone(timedelta(hours=9))).strftime('%H:%M')
    schedule=tr('NLサイドチェーンメンテナンス時間（日本時間）\n毎日 {0}～{1}\n（{2}～新規スタート制限）',clock(av['maintenance_start']),clock(av['resume_at']),clock(av['start_cutoff']))
    if av['code']=='MAINTENANCE_EXTENDED':status=tr('NLサイドチェーン メンテナンス延長中。再開までお待ちください。')
    elif av['code']=='MAINTENANCE':status=tr('NLサイドチェーン メンテナンス中（再開予定 {0}）',clock(av['resume_at']))
    elif av['code']=='START_RESTRICTED':status=tr('メンテナンス前のため、新規スタートを制限しています。')
    elif av['code']=='GAME_START_RESTRICTED':status=tr('管理者により新規スタート規制中です。（全ゲーム）' if av.get('admission',{}).get('global') else '管理者により新規スタート規制中です。（このゲーム）')
    elif av['code']=='ADMIN_STOPPED':status=tr('このゲームは現在停止されています。')
    elif av['code']=='RECOVERY_SETTLING':status=tr('前世代の精算を確認しています。完了までお待ちください。')
    elif av['code']=='RECOVERY_REQUIRED':status=tr('NLサイドチェーンは復旧確認中です。')
    elif av['code']=='CLOCK_ROLLBACK':status=tr('サーバー時刻を確認しています。')
    elif not av['validator_ready']:status=tr('検証Nodeの稼働を確認しています。')
    else:status=''
    return schedule+('\n'+status if status else '')


def live_daily(body):
    """Exact current JST totals, including the unfinished certified play."""
    from datetime import datetime,timezone,timedelta
    p=body.get('play');g=body.get('game')
    if not p or not g:return None
    day=datetime.fromtimestamp(body['availability']['timestamp'],timezone(timedelta(hours=9))).date().isoformat()
    base=p['daily_initial'].get(day)
    if base is None:return None
    delta=g.get('daily',{}).get(day,{'earned':'0','spent':'0'})
    return {'date':day,**{k:str(int(base[k])+int(delta[k])) for k in ('earned','spent')}}
