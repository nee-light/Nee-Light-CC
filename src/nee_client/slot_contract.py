"""Data-only NEE Slots presentation contract. Money is never calculated here."""
import copy
from nee_core.protocol import require,digest
from nee_core.game_modules import validate
from nee_core.nlsc_rules import REELS

SYMBOLS=('seven','penguin','bell','watermelon','niiko','coin','cherry','pig','chicken','rabbit')
LINES=[[1],[1,0],[1,0,2]]

def legacy():
    rules={'reels':[list(r) for r in REELS],'lines':copy.deepcopy(LINES),'pay':{'seven':60,'penguin':40,'bell':20,'watermelon':10,'niiko':10},'bonus_symbol':'niiko','bonus_two_pay':5,'bonus_two':5,'bonus_three':10,'bonus_cap':10,'bonus_multiplier':2,'maximum_line':60,'wild_symbol':'coin','wild_excluded':['seven','coin','cherry'],'cherry_symbol':'cherry'}
    return {'version':'0.7.3','rules':rules,'limits':{'deposit_neeco':2100,'reward_neeco':2100,'spent_neeco':2100,'bet_neeco':3,'payout_neeco':360},'display':{'name':'NEE Slots','symbols':list(SYMBOLS[:7]),'losing_symbols':[],'paytable':paytable(rules)}}

def paytable(rules):
    rows=[{'symbol':s,'count':3,'payout':rules['pay'][s],'bonus':rules['bonus_three'] if s=='niiko' else 0} for s in ('seven','penguin','bell','watermelon','niiko')]
    return rows+[{'symbol':'niiko','count':2,'adjacent':True,'payout':rules['bonus_two_pay'],'bonus':rules['bonus_two']}]

def presentation(module):
    if module is None:return legacy()
    validate(module);r=module['rules'];d=module['display']
    require('spin' in module['actions'] and type(r.get('reels')) is list and len(r['reels'])==3,'GAME_PRESENTATION_UNSUPPORTED')
    require(all(type(reel) is list and 3<=len(reel)<=256 and all(type(s) is str and s in SYMBOLS for s in reel) for reel in r['reels']),'GAME_PRESENTATION_UNSUPPORTED')
    require(r.get('lines')==LINES and type(r.get('pay')) is dict and set(r['pay'])=={'seven','penguin','bell','watermelon','niiko'},'GAME_PRESENTATION_UNSUPPORTED')
    require(all(type(v) is int and 0<=v<=2100 for v in r['pay'].values()),'GAME_PRESENTATION_UNSUPPORTED')
    for k in ('bonus_two_pay','bonus_two','bonus_three','bonus_cap','bonus_multiplier','maximum_line'):
        require(type(r.get(k)) is int and 0<=r[k]<=2100,'GAME_PRESENTATION_UNSUPPORTED')
    require(r.get('bonus_symbol')=='niiko' and r.get('wild_symbol')=='coin' and r.get('cherry_symbol')=='cherry' and r.get('wild_excluded')==['seven','coin','cherry'],'GAME_PRESENTATION_UNSUPPORTED')
    require(type(d.get('symbols')) is list and all(type(s) is str for s in d['symbols']) and set(d['symbols'])=={s for reel in r['reels'] for s in reel},'GAME_PRESENTATION_UNSUPPORTED')
    require(d.get('paytable')==paytable(r) and type(d.get('losing_symbols')) is list and all(type(s) is str for s in d['losing_symbols']) and set(d['losing_symbols'])==set(d['symbols'])-set(r['pay'])-{'coin','cherry'},'GAME_PRESENTATION_UNSUPPORTED')
    return copy.deepcopy(module)

def check_result(body,contract):
    row=body.get('game');p=body.get('play')
    if not row:return
    state=row.get('game_state',row);cap=contract['rules']['bonus_cap']
    require(type(state) is dict and type(state.get('bonus_remaining')) is int and 0<=state['bonus_remaining']<=cap and type(state.get('cherry')) is bool and type(state.get('misses')) is int and state['misses']>=0,'NLSC_STATE_INVALID')
    if p.get('module_hash'):require(type(state.get('interval')) is int and 0<=state['interval']<=3600,'GAME_PRESENTATION_UNSUPPORTED')
    result=row.get('last_result')
    if not result:return
    symbols=set(contract['display']['symbols'])
    for field in ('grid','raw_grid','initial_grid'):
        require(type(result.get(field)) is list and len(result[field])==3 and all(type(r) is list and len(r)==3 and all(type(s) is str and s in symbols for s in r) for r in result[field]),'NLSC_STATE_INVALID')
    require(type(result.get('respun_reel')) is int and result['respun_reel'] in (0,1,2) or result.get('respun_reel') is None,'NLSC_STATE_INVALID')
    require(type(result.get('wild_rows')) is list and len(result['wild_rows'])<=3 and all(type(x) is int and x in (0,1,2) for x in result['wild_rows']),'NLSC_STATE_INVALID')
    require(type(result.get('wins')) is list and len(result['wins'])<=3 and all(type(x) is dict and x.get('symbol') in set(contract['rules']['pay'])|{'niiko2'} for x in result['wins']),'NLSC_STATE_INVALID')
    require(type(result.get('bonus_remaining')) is int and 0<=result['bonus_remaining']<=cap and type(result.get('cherry')) is bool,'NLSC_STATE_INVALID')
    if p.get('module_hash'):require(result.get('module_hash')==p['module_hash'] and result.get('game_version')==p['game_version'],'GAME_MODULE_HASH')
