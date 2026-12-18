# Client subset, 2026-12-18. Retained routines are unchanged.
import re
from .protocol import require, exact, canonical
from .game_vm import RUNTIME, compile_program, checked

PREFIX='nlvm-1:'
LIMITS=('deposit_neeco','reward_neeco','spent_neeco','bet_neeco','payout_neeco')

def validate(module):
    exact(module,('runtime','version','actions','program','rules','limits','display'))
    require(module['runtime']==RUNTIME,'GAME_RUNTIME_UNSUPPORTED')
    require(type(module['version']) is str and re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:[.-][a-zA-Z0-9]+)*',module['version']) is not None and len(module['version'])<=48,'GAME_MODULE_VERSION')
    require(type(module['actions']) is list and 1<=len(module['actions'])<=16 and all(type(x) is str for x in module['actions']) and len(set(module['actions']))==len(module['actions']),'GAME_MODULE_ACTIONS')
    require(all(type(x) is str and re.fullmatch('[a-z][a-z0-9_.-]{0,31}',x) and x not in ('close','expire','game.data') for x in module['actions']),'GAME_MODULE_ACTIONS')
    exact(module['limits'],LIMITS)
    require(all(type(module['limits'][x]) is int and 0<=module['limits'][x]<=2100 for x in LIMITS),'GAME_MODULE_LIMIT')
    require(module['limits']['bet_neeco']<=module['limits']['spent_neeco'] and module['limits']['payout_neeco']<=module['limits']['reward_neeco'],'GAME_MODULE_LIMIT')
    require(type(module['rules']) is dict and type(module['display']) is dict,'GAME_MODULE_FORMAT')
    checked(module['rules']);checked(module['display']);require(len(canonical(module))<=65536,'GAME_MODULE_SIZE')
    compile_program(module['program'])
    return module

def check_admin_amounts(app,bet,maximum):
    """Amounts are integer smallest units, for one action, not escrow totals."""
    if app.get('nlsc_admin_limits') is True:
        require(bet<=int(app['price']),'GAME_ADMIN_SPEND_LIMIT')
        require(maximum<=int(app['max_reward']),'GAME_ADMIN_REWARD_LIMIT')

def check_admin_module(app,module,scale):
    """Check before reserving funds; the approved game's maximum must fit."""
    if app.get('nlsc_admin_limits') is True:
        check_admin_amounts(app,module['limits']['bet_neeco']*scale,module['limits']['payout_neeco']*scale)
