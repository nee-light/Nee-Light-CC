"""Public account metadata and explicit balance/connection presentation."""
def wallet_module(chain):
    if chain=='solana':
        from . import solana_wallet
        return solana_wallet
    if chain=='polygon':
        from . import polygon_wallet
        return polygon_wallet
    raise ValueError('Unknown external chain')

def external_accounts(chain,profile):
    vault=wallet_module(chain);values=profile.get('accounts',[])
    if profile.get('key_id') and profile['key_id']==vault.fingerprint() and isinstance(values,list) and len(values) in (1,5):return values
    return []

def solana_metadata(profile):return external_accounts('solana',profile)
def polygon_metadata(profile):return external_accounts('polygon',profile)

def view(state,key):
    env=state['environment'] if key=='nee' else key
    data=(state.get('data') or {}) if key=='nee' else (state.get('external',{}).get(key) or {})
    configured=state.get('key_status',{}).get(key,bool(state.get('wallet')) if key=='nee' else False)
    connection=state.get('connections',{}).get(env,{}).get('state')
    if not connection:
        failure=any(e.get('environment')==env and e.get('operation') in ('refresh','external') for e in state.get('errors',[]))
        connection='offline' if failure else 'online' if data else 'checking'
    if not configured:return {'status':'鍵未設定','color':'#657b9d','balance':'鍵未設定','online':False,'data':data}
    if connection=='offline':return {'status':'OFFLINE','color':'#b63c4b','balance':'OFFLINE','online':False,'data':data}
    if connection!='online':return {'status':'接続確認中','color':'#a57323','balance':'残高確認中','online':False,'data':data}
    return {'status':'ONLINE','color':'#207852','balance':None,'online':True,'data':data}
