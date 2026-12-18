"""Bounded, public-only optional-game host messages. No transaction bridge."""
import json,re
from nee_core.protocol import require
MAX_FRAME=65536

def encode(value):
    raw=json.dumps(value,ensure_ascii=False,separators=(',',':')).encode('utf-8')
    require(len(raw)<=MAX_FRAME and b'\n' not in raw,'GAME_HOST_MESSAGE');return raw+b'\n'

def decode(raw):
    require(len(raw)<=MAX_FRAME,'GAME_HOST_MESSAGE')
    value=json.loads(raw.decode('utf-8'));require(type(value) is dict and type(value.get('kind')) is str,'GAME_HOST_MESSAGE');return value

def sound(value):
    require(type(value) is dict and set(value)=={'enabled','volume'} and type(value['enabled']) is bool and type(value['volume']) is int and 0<=value['volume']<=100,'GAME_HOST_MESSAGE')
    return dict(value)

def public_state(value):
    if value.get('state')!='active':
        code=value.get('code','NETWORK_ERROR')
        require(type(code) is str and re.fullmatch('[A-Z0-9_]{1,64}',code),'GAME_HOST_MESSAGE')
        return {'state':'error','code':code}
    v=value['network']
    require(type(v['height']) is int and 0<=v['height']<=2**53 and type(v['decimals']) is int and 0<=v['decimals']<=18 and type(v['balance']) is str and re.fullmatch('[0-9]{1,78}',v['balance']) and v['code'] in ('RUNNING','NODE_WAITING'),'GAME_HOST_MESSAGE')
    return {'state':'active','network':{k:v[k] for k in ('height','balance','decimals','code')}}

def financial_action(kind,value):
    require(kind in ('choose','result') and type(value) is dict,'GAME_HOST_MESSAGE')
    require(type(value.get('token')) is str and re.fullmatch('[0-9a-f]{32}',value['token']),'GAME_HOST_MESSAGE')
    if kind=='choose':
        require(set(value)=={'token','course'} and type(value['course']) is str and re.fullmatch('[a-z][a-z0-9_]{0,31}',value['course']),'GAME_HOST_MESSAGE')
    else:
        require(set(value)=={'token','trace'} and type(value['trace']) is dict and set(value['trace'])=={'ticks','inputs'},'GAME_HOST_MESSAGE')
        t=value['trace'];require(type(t['ticks']) is int and 1<=t['ticks']<=9600 and type(t['inputs']) is str and len(t['inputs'])<=6400 and re.fullmatch('[A-Za-z0-9+/]*={0,2}',t['inputs']),'GAME_HOST_MESSAGE')
    return kind,value


def arcade_action(kind, value):
    require(kind in ('open','retry','finish','close','recover') and type(value) is dict,
            'GAME_HOST_MESSAGE')
    if kind == 'open':
        require(not value or set(value)=={'rules_version'} and type(value['rules_version']) is int
                and value['rules_version']==2, 'GAME_HOST_MESSAGE')
    elif kind == 'recover':
        require(not value, 'GAME_HOST_MESSAGE')
    else:
        require(set(value)=={'trace'} and type(value['trace']) is str and 1<=len(value['trace'])<=27000
                and re.fullmatch('[A-Za-z0-9+/]*={0,2}', value['trace']), 'GAME_HOST_MESSAGE')
    return kind, value


def arcade_state(value):
    require(type(value) is dict and set(value)-{'cleared'}=={'action','code','enabled','best','run'}
            and ('cleared' not in value or type(value['cleared']) is bool),
            'GAME_HOST_MESSAGE')
    require(value['action'] in ('status','open','retry','finish','close','recover')
            and type(value['code']) is str and re.fullmatch('[A-Z0-9_]{1,64}', value['code'])
            and type(value['enabled']) is bool and type(value['best']) is int and 0<=value['best']<2**53,
            'GAME_HOST_MESSAGE')
    run = value['run']
    if run is not None:
        require(type(run) is dict and set(run)-{'rules_version'}=={'seed','cycle','sequence','saved','retry','status','cleared_score'}
                and ('rules_version' not in run or type(run['rules_version']) is int and run['rules_version']==2)
                and type(run['seed']) is str and re.fullmatch('[0-9a-f]{64}',run['seed'])
                and type(run['cycle']) is int and 1<=run['cycle']<=3
                and type(run['sequence']) is int and 1<=run['sequence']<2**53
                and type(run['retry']) is bool and run['status'] in ('playing','closed','finished')
                and type(run['cleared_score']) is int and 0<=run['cleared_score']<2**53,
                'GAME_HOST_MESSAGE')
        saved=run['saved']
        if saved is not None:
            require(type(saved) is dict and set(saved)=={'mission','ships','score','bombs','slot','levels'}
                    and all(type(saved[k]) is int and 0<=saved[k]<2**53 for k in ('ships','score','bombs'))
                    and type(saved['mission']) is int and 1<=saved['mission']<=8
                    and type(saved['slot']) is int and 0<=saved['slot']<=3
                    and type(saved['levels']) is list and len(saved['levels'])==3
                    and all(type(x) is int and 0<=x<=5 for x in saved['levels']),
                    'GAME_HOST_MESSAGE')
    return value

def financial_state(value):
    # This function is deliberately an allowlist, not a copy of a wallet snapshot.
    require(type(value) is dict and set(value)-{'cleared_courses'}=={'status','code','availability','round'} and value['status'] in ('ready','maintenance'),'GAME_HOST_MESSAGE')
    require(type(value['code']) is str and (not value['code'] or re.fullmatch('[A-Z0-9_]{1,64}',value['code'])),'GAME_HOST_MESSAGE')
    clears=value.get('cleared_courses',[])
    require(type(clears) is list and len(clears)<=16
            and all(type(name) is str and re.fullmatch('[a-z][a-z0-9_]{0,31}',name) for name in clears)
            and len(set(clears))==len(clears),'GAME_HOST_MESSAGE')
    av=value['availability'];require(type(av) is dict and set(av)<={'code','start_allowed','timestamp','players','max_players'},'GAME_HOST_MESSAGE')
    for k,v in av.items():
        require((k=='code' and type(v) is str and re.fullmatch('[A-Z0-9_]{1,64}',v)) or (k=='start_allowed' and type(v) is bool) or (k in ('timestamp','players','max_players') and type(v) is int and 0<=v<=2**53),'GAME_HOST_MESSAGE')
    r=value['round']
    if r is not None:
        require(type(r) is dict and set(r)<={'token','course','status','seed','result'} and type(r.get('token')) is str and re.fullmatch('[0-9a-f]{32}',r['token']),'GAME_HOST_MESSAGE')
        require(type(r.get('course')) is str and re.fullmatch('[a-z][a-z0-9_]{0,31}',r['course']) and r.get('status') in ('depositing','playing','result_pending','paid'),'GAME_HOST_MESSAGE')
        if 'seed' in r:require(type(r['seed']) is int and 0<=r['seed']<2**32,'GAME_HOST_MESSAGE')
        if 'result' in r:
            result=r['result'];require(type(result) is dict and set(result)=={'apples','gold','poo_hits','pink','points','perfect','festival','total','survived','payout','spent','decimals'},'GAME_HOST_MESSAGE')
            for k,v in result.items():
                require((k in ('pink','survived') and type(v) is bool) or (k in ('payout','spent') and type(v) is str and re.fullmatch('[0-9]{1,78}',v)) or (k not in ('pink','survived','payout','spent') and type(v) is int and -100000<=v<=100000),'GAME_HOST_MESSAGE')
    return value


def story_action(kind, value):
    require(kind in ('status', 'open', 'resume', 'result', 'recover') and type(value) is dict, 'GAME_HOST_MESSAGE')
    if kind == 'result':
        require(set(value) == {'sequence', 'trace'} and type(value['sequence']) is int
                and 1 <= value['sequence'] < 2**53 and type(value['trace']) is str
                and re.fullmatch(r'(?:[0-9a-f]{2}){1,4096}', value['trace']), 'GAME_HOST_MESSAGE')
    elif kind == 'open' and value:
        require(set(value) == {'rules'} and type(value['rules']) is int and value['rules'] in (2, 3, 4),
                'GAME_HOST_MESSAGE')
    else:
        require(not value, 'GAME_HOST_MESSAGE')
    return kind, value


def story_state(value):
    require(type(value) is dict and set(value) == {'action', 'code', 'scope', 'profile'}
            and value['action'] in ('status', 'open', 'result', 'recover')
            and type(value['code']) is str and re.fullmatch('[A-Z0-9_]{1,64}', value['code'])
            and type(value['scope']) is str and re.fullmatch('[0-9a-f]{64}', value['scope']), 'GAME_HOST_MESSAGE')
    data = value['profile']
    if data is None:
        return value
    require(type(data) is dict and set(data) == {'owned', 'version', 'cleared', 'enabled', 'run'}
            and all(type(data[k]) is bool for k in ('cleared', 'enabled'))
            and type(data['version']) is int and 0 <= data['version'] < 2**53
            and type(data['owned']) is list and len(data['owned']) <= 64, 'GAME_HOST_MESSAGE')

    def item_id(item):
        return type(item) is str and re.fullmatch(r'[a-z_]{1,16}\.[a-z_]{1,24}', item)

    require(all(item_id(item) for item in data['owned'])
            and data['owned'] == sorted(set(data['owned'])), 'GAME_HOST_MESSAGE')
    run = data['run']
    if run is not None:
        require(type(run) is dict and set(run) - {'rules'} == {'seed', 'chapter', 'retry', 'sequence', 'status', 'last'}
                and ('rules' not in run or type(run['rules']) is int and run['rules'] in (2, 3, 4))
                and type(run['seed']) is str and re.fullmatch('[0-9a-f]{64}', run['seed'])
                and type(run['chapter']) is int and 0 <= run['chapter'] <= 4
                and type(run['retry']) is int and 0 <= run['retry'] < 2**53
                and type(run['sequence']) is int and 1 <= run['sequence'] < 2**53
                and run['status'] in ('playing', 'cleared'), 'GAME_HOST_MESSAGE')
        last = run['last']
        if last is not None:
            require(type(last) is dict and set(last) == {'chapter', 'won', 'item'}
                    and type(last['chapter']) is int and 0 <= last['chapter'] <= 4
                    and type(last['won']) is bool and (last['item'] is None or item_id(last['item'])),
                    'GAME_HOST_MESSAGE')
    return value
