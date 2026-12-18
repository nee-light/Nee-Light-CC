"""Bounded G05 messages for the signed game host and the authenticated Core API."""

import re

from nee_core.address import address_payload
from nee_core.protocol import require

PROFILE = '/api/v1/blackjack/5/profile'
RANKING = '/api/v1/client/app-insights?app_id=5&namespace=app&year=0'
ACTION = '/api/v1/client/blackjack-5-action'
FEATURE = 'windog21-main-v1'
VALID_CARDS = frozenset(rank + suit for rank in 'A23456789TJQK' for suit in 'SHDC')
PHASES = ('player', 'settling', 'finished')
OUTCOMES = ('win', 'loss', 'push')


def blackjack_action(action, data):
    require(action in ('open', 'hit', 'stand', 'status') and type(data) is dict and not data,
            'GAME_ACTION_NOT_ALLOWED')
    return action, {}


def blackjack_state(data):
    require(type(data) is dict and set(data) == {'action', 'code', 'profile'}, 'GAME_DATA_INVALID')
    action, code, profile = data['action'], data['code'], data['profile']
    blackjack_action(action, {})
    require(type(code) is str and re.fullmatch('[A-Z0-9_]{1,64}', code), 'GAME_DATA_INVALID')
    if profile is None:
        return data
    require(type(profile) is dict and set(profile) - {'shoe'} == {
        'enabled', 'players', 'earned', 'net', 'retry_ms', 'round',
    }, 'GAME_DATA_INVALID')
    require(type(profile['enabled']) is bool
            and type(profile['players']) is int and 0 <= profile['players'] <= 50
            and type(profile['retry_ms']) is int and 0 <= profile['retry_ms'] <= 10000
            and type(profile['earned']) is int and 0 <= profile['earned'] <= 2220
            and type(profile['net']) is int and abs(profile['net']) < 10**15, 'GAME_DATA_INVALID')
    hand = profile['round']
    used = ()
    shoe = profile.get('shoe')
    if shoe is not None:
        require(type(shoe) is dict and set(shoe) == {'round', 'used', 'reset_next'}, 'GAME_DATA_INVALID')
        used = shoe['used']
        require(type(shoe['round']) is int and 1 <= shoe['round'] <= 5
                and type(used) is list and 4 * (shoe['round'] - 1) <= len(used) <= 40
                and all(type(card) is str and card in VALID_CARDS for card in used)
                and len(set(used)) == len(used)
                and (shoe['round'] != 1 or not used)
                and type(shoe['reset_next']) is bool and type(hand) is dict
                and (not shoe['reset_next'] or hand.get('phase') == 'finished'), 'GAME_DATA_INVALID')
    if hand is None:
        return data
    require(type(hand) is dict and set(hand) == {
        'id', 'sequence', 'phase', 'player', 'dealer', 'turn_ms', 'outcome', 'reason', 'credit',
    }, 'GAME_DATA_INVALID')
    phase, dealer, player = hand['phase'], hand['dealer'], hand['player']
    require(type(hand['id']) is str and re.fullmatch('[0-9a-f]{32,64}', hand['id'])
            and type(hand['sequence']) is int and 0 <= hand['sequence'] <= 52
            and phase in PHASES and type(hand['turn_ms']) is int and 0 <= hand['turn_ms'] <= 40000
            and type(player) is list and 2 <= len(player) <= 21
            and type(dealer) is list and 1 <= len(dealer) <= 17, 'GAME_DATA_INVALID')
    cards = player + dealer
    require(all(type(card) is str and card in VALID_CARDS for card in cards)
            and len(set(cards)) == len(cards) and not set(cards).intersection(used), 'GAME_DATA_INVALID')
    outcome, reason, credit = hand['outcome'], hand['reason'], hand['credit']
    require(type(reason) is str and re.fullmatch('[a-z_]{0,32}', reason)
            and type(credit) is int, 'GAME_DATA_INVALID')
    if phase == 'player':
        require(len(dealer) == 1 and outcome == reason == '' and credit == 0, 'GAME_DATA_INVALID')
    else:
        require(len(dealer) >= 2 and outcome in OUTCOMES and bool(reason)
                and hand['turn_ms'] == 0
                and (credit == 0 if phase == 'settling' else
                     credit in {'win': (80, 100, 140), 'loss': (0,), 'push': (20,)}[outcome]),
                'GAME_DATA_INVALID')
    return data


def read_blackjack(session, profile, account):
    data = session.api('GET', PROFILE, retry=False)
    require(type(data) is dict and data.get('chain_id') == profile['chain_id']
            and data.get('account') == account and data.get('app_id') == '5', 'WRONG_CHAIN')
    fields = {name: data[name] for name in ('enabled', 'players', 'earned', 'net', 'retry_ms', 'round')}
    if 'shoe' in data:
        fields['shoe'] = data['shoe']
    return blackjack_state({'action': 'status', 'code': 'OK', 'profile': fields})['profile']


def blackjack_ranking(session, profile, account):
    data = session.api('GET', RANKING, retry=False)
    require(data.get('chain_id') == profile['chain_id'] and data.get('app_id') == '5'
            and data.get('account') == account and data.get('namespace') == 'app'
            and data.get('year') == 0 and data.get('decimals') == 2, 'WRONG_CHAIN')
    rows = data.get('items')
    require(type(rows) is list and len(rows) <= 21, 'GAME_DATA_INVALID')
    ranks = []
    for rank, row in enumerate(rows, 1):
        require(type(row) is dict and row.get('app_id') == '5' and row.get('namespace') == 'app'
                and type(row.get('alias')) is str and len(row['alias']) <= 32
                and type(row.get('net')) is str and re.fullmatch(r'-?[0-9]{1,78}', row['net']),
                'GAME_DATA_INVALID')
        address_payload(row['account'])
        ranks.append({**row, 'rank': rank})
    return ranks
