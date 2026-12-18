"""Validated shrine messages only. No arbitrary signing or URLs."""
import re
from nee_core.protocol import require

CHAIN='nee-test-262e31588fa9f6c0'
CHAINS={'test':CHAIN,'production':'nee-production-312b77802a6d4c06'}
FEATURE='neetoko-jinja-v1'
APP_ID='9'
API='nee-game-host-9'
ACTIONS=('pray','draw')

def action(kind,data):
    require(kind in ACTIONS and type(data) is dict and
            set(data)==({'visit','offer'} if kind=='pray' else {'visit'}) and
            type(data['visit']) is str and (re.fullmatch('[0-9a-f]{32}',data['visit']) or
            (kind=='pray' and not data['visit'])) and type(data.get('offer',False)) is bool,'GAME_HOST_MESSAGE')
    return kind,dict(data)

def checked_state(packet):
    require(set(packet)=={'action','code','profile'} and packet['action'] in (*ACTIONS,'status')
            and re.fullmatch('[A-Z0-9_]{1,64}',packet['code']),'GAME_HOST_MESSAGE')
    v=packet['profile']
    if v is None:
        require(packet['code'] not in ('OK','COMMITTED'),'GAME_HOST_MESSAGE')
        return packet
    require(set(v)=={'chain_id','account','app_id','enabled','decimals','balance','record','visits','offerings','ranks'}
            and v['chain_id'] in CHAINS.values() and v['app_id']=='9' and type(v['enabled']) is bool
            and type(v['decimals']) is int and 2<=v['decimals']<=7 and re.fullmatch('[0-9]{1,19}',v['balance'])
            and re.fullmatch('[A-Za-z0-9_.:-]{1,96}',v['account']),'GAME_DATA_INVALID')
    def count(n):return type(n) is int and 0<=n<2**63
    require(count(v['visits']) and count(v['offerings']) and type(v['ranks']) is list and len(v['ranks'])==3,'GAME_DATA_INVALID')
    for rows in v['ranks']:
        require(type(rows) is list and len(rows)<=10 and all(re.fullmatch('[A-Za-z0-9_.:-]{1,96}',a) and count(n) for a,n in rows),'GAME_DATA_INVALID')
    r=v['record']
    require(type(r) is dict,'GAME_DATA_INVALID')
    if r:
        keys={'days','visits','gifts','offerings','streak','best','kinds','lucky','number'}
        require(set(r)==keys|{'last_hash','visit','draw','day','reward_day','paid','award','book'}
                and re.fullmatch('[a-f0-9]{64}',r['last_hash']) and all(count(r[k]) for k in keys) and 0<=r['number']<=100
                and re.fullmatch('[a-f0-9]{32}',r['visit']) and (not r['draw'] or re.fullmatch('[a-f0-9]{32}',r['draw']))
                and bool(r['draw'])==bool(r['number']) and r['paid'] in ('0',str(10**v['decimals']))
                and r['award'] in ('0',str(21*10**v['decimals'])) and type(r['book']) is dict
                and len(r['book'])==r['kinds']<=100 and all(str(i) in {str(j) for j in range(1,101)} and count(n)
                for i,n in r['book'].items()),'GAME_DATA_INVALID')
    return packet

def read_profile(session,chain,account):
    require(chain in CHAINS.values(),'WRONG_CHAIN')
    v=session.api('GET','/api/v1/arcade/9/profile',retry=False)
    require(v.get('chain_id')==chain and v.get('account')==account,'WRONG_CHAIN')
    return checked_state(dict(action='status',code='OK',profile=v))['profile']


def read_entry(session,chain,account,stop):
    """Keep optional display names separate from the game's validated profile."""
    from nee_core.protocol import CoreError
    require(chain in CHAINS.values(),'WRONG_CHAIN')
    data=session.api('GET','/api/v1/arcade/9/profile?include_aliases=1',retry=False)
    require(type(data) is dict and data.get('chain_id')==chain and data.get('account')==account,'WRONG_CHAIN')
    profile=dict(data)
    aliases=profile.pop('rank_aliases',None)
    checked_state(dict(action='status',code='OK',profile=profile))
    ranked={address for address,_ in profile['ranks'][0]}
    if not ranked or stop.is_set():
        return profile,{}
    if 'rank_aliases' not in data:
        # Older Core versions ignore the parameter. Use one optional read, never one per row.
        try:
            info=session.api('GET','/api/v1/client/app-insights?app_id=9&namespace=app&year=0',retry=False)
            require(info['chain_id']==chain and info['account']==account and info['app_id']==APP_ID
                    and info['namespace']=='app' and info['year']==0 and type(info['items']) is list
                    and len(info['items'])<=21,'GAME_DATA_INVALID')
            aliases={row['account']:row['alias'] for row in info['items']
                     if row['namespace']=='app' and row['app_id']==APP_ID}
        except (CoreError,OSError,KeyError,ValueError,TypeError):
            return profile,{}
    if type(aliases) is not dict:
        return profile,{}
    return profile,{address:name for address,name in aliases.items() if address in ranked
                    and type(name) is str and re.fullmatch('[A-Za-z][A-Za-z0-9_-]{2,31}',name)}
