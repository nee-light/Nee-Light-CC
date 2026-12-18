"""UI gate for confirmed format/provider incompatibility, not outages."""
from . import VERSION

def warning(state,chain):
    value=state.get('external_safety',{}).get(chain,{})
    profile=state['settings']['external'][chain]
    if value.get('rpc')!=profile['rpc']:return ''
    code=value.get('code')
    if code=='EXTERNAL_PROTOCOL_CHANGED':return 'ネットワークが更新されている可能性があります。Clientをアップデートしてください。現在のバージョンは Ver '+VERSION+' です。'
    if code=='EXTERNAL_RPC_UNSUPPORTED':return '接続先RPCが必要な機能に対応していません。RPC設定を確認してください。現在のバージョンは Ver '+VERSION+' です。'
    if code=='WRONG_CHAIN':return '接続先のネットワークが異なります。RPC設定を確認してください。'
    return ''
