"""Small, game-scoped messages for the wallet broker and G06 child host."""
import re

from nee_core.address import address_payload
from nee_core.protocol import CoreError, exact, require

API = 'nee-game-host-6'
FEATURE = 'guruguru-quiz-main-v1'
PATH = '/api/v1/client/quiz-6'
HEX32 = re.compile('[a-f0-9]{32}')
CODE = re.compile('[A-Z0-9_]{1,64}')
RECORD_LABELS = {
    '一般知識': '一般', '宇宙・科学': '宇宙', 'コンピューター': 'コン', '無線・通信': '無通',
    '日本史': '日史', '世界史': '世界', '地理・旅行': '地旅', 'アニメ・ゲーム': 'アゲ',
    '鉄道・電車': '鉄電', '自動車・二輪': '車輪', '経済': '経済', '超難問': '超難',
}


def quiz_action(kind, value):
    require(type(value) is dict and kind in ('status', 'open', 'spin', 'question', 'start', 'answer', 'leave'),
            'GAME_HOST_MESSAGE')
    if kind == 'open':
        exact(value, ('genre', 'mode'))
        require(type(value['genre']) is str and 1 <= len(value['genre']) <= 24
                and value['mode'] in ('normal', 'super'), 'GAME_HOST_MESSAGE')
    elif kind in ('question', 'start', 'answer'):
        exact(value, ('position', 'choice') if kind == 'answer' else ('position',))
        require(type(value['position']) is int and 0 <= value['position'] < 30, 'GAME_HOST_MESSAGE')
        if kind == 'answer':
            choice = value['choice']
            require(choice is None or type(choice) is int and 0 <= choice < 4, 'GAME_HOST_MESSAGE')
    else:
        exact(value, ())
    return kind, value


def quiz_state(value):
    exact(value, ('action', 'code', 'profile', 'reply'))
    require(value['action'] in ('status', 'open', 'spin', 'question', 'start', 'answer', 'leave')
            and type(value['code']) is str and CODE.fullmatch(value['code']), 'GAME_HOST_MESSAGE')
    profile, reply = value['profile'], value['reply']
    if profile is not None:
        exact(profile, ('balance', 'clears', 'total', 'enabled', 'round'))
        require(type(profile['balance']) is str and re.fullmatch('[0-9]{1,19}', profile['balance'])
                and type(profile['total']) is int and 0 <= profile['total'] <= 50000
                and type(profile['enabled']) is bool and type(profile['clears']) is list
                and len(profile['clears']) <= 12
                and all(type(name) is str and 1 <= len(name) <= 24 for name in profile['clears']),
                'GAME_HOST_MESSAGE')
        run = profile['round']
        if run is not None:
            phase = run.get('phase')
            fields = ('id', 'mode', 'genre', 'group', 'allowed', 'spin', 'spins', 'bonus', 'phase')
            require(phase in ('wheel', 'playing', 'finished'), 'GAME_HOST_MESSAGE')
            exact(run, (*fields, 'result' if phase == 'finished' else 'position'))
            require(type(run['id']) is str and HEX32.fullmatch(run['id']) and run['mode'] in ('normal', 'super')
                    and type(run['genre']) is str and 1 <= len(run['genre']) <= 24
                    and run['group'] in ('', 'A', 'B', 'C', 'D', 'super')
                    and run['spin'] in ('', 'R', 'N', 'A', 'B', 'C', 'D')
                    and type(run['spins']) is int and 0 <= run['spins'] < 2**53
                    and type(run['allowed']) is int and 0 <= run['allowed'] <= 10
                    and type(run['bonus']) is bool, 'GAME_HOST_MESSAGE')
            if phase == 'finished':
                result = run['result']
                exact(result, ('correct', 'mistakes', 'cleared', 'first', 'credit', 'abandoned'))
                require(all(type(result[k]) is bool for k in ('cleared', 'first', 'abandoned'))
                        and all(type(result[k]) is int and 0 <= result[k] <= 30 for k in ('correct', 'mistakes'))
                        and type(result['credit']) is int and 0 <= result['credit'] <= 41000,
                        'GAME_HOST_MESSAGE')
            else:
                require(type(run['position']) is int and 0 <= run['position'] <= 30, 'GAME_HOST_MESSAGE')
    if reply is not None:
        keys = ('position', 'terminal', 'correct', 'mistakes')
        extra = {'question': ('question', 'options', 'hard'), 'start': ('seconds',),
                 'answer': ('correct_index', 'choice')}[value['action']]
        exact(reply, (*keys, *extra))
        require(all(type(reply[k]) is int and 0 <= reply[k] <= 30 for k in ('position', 'correct', 'mistakes'))
                and type(reply['terminal']) is bool, 'GAME_HOST_MESSAGE')
        if value['action'] == 'question':
            require(type(reply['question']) is str and 0 < len(reply['question']) <= 400
                    and type(reply['hard']) is bool and type(reply['options']) is list and len(reply['options']) == 4
                    and all(type(s) is str and 0 < len(s) <= 200 for s in reply['options']), 'GAME_HOST_MESSAGE')
        elif value['action'] == 'start':
            require(type(reply['seconds']) is int and 0 <= reply['seconds'] <= 15, 'GAME_HOST_MESSAGE')
        else:
            require(type(reply['correct_index']) is int and 0 <= reply['correct_index'] < 4
                    and (reply['choice'] is None or type(reply['choice']) is int and 0 <= reply['choice'] < 4),
                    'GAME_HOST_MESSAGE')
    return value


def read_quiz(session, profile, account, *, include_ranking=False):
    path = PATH + '?ranking=true' if include_ranking else PATH
    value = session.api('GET', path, retry=False)
    require(type(value) is dict, 'GAME_DATA_INVALID')
    ranks = value.pop('ranking', None) if include_ranking else None
    exact(value, ('chain_id', 'account', 'app_id', 'balance', 'clears', 'total', 'enabled', 'round'))
    require(value['chain_id'] == profile['chain_id'] and value['account'] == account
            and value['app_id'] == '6', 'WRONG_CHAIN')
    if include_ranking:
        try:
            value['ranking'] = ranking_rows(ranks)
        except CoreError:
            value['ranking'] = None
    return value


def clear_record(names):
    require(type(names) is list and len(names) <= 64
            and all(type(name) is str and 1 <= len(name) <= 24 for name in names)
            and len(set(names)) == len(names), 'GAME_DATA_INVALID')
    if not names:
        return ''
    ordered = [name for name in RECORD_LABELS if name in names] + sorted(set(names) - RECORD_LABELS.keys())
    return '　'.join(RECORD_LABELS.get(name, name) for name in ordered) + f'（{len(names)}）'


def ranking_rows(rows):
    if rows is None:
        return None
    require(type(rows) is list and len(rows) <= 21, 'GAME_DATA_INVALID')
    items = []
    for position, row in enumerate(rows, 1):
        exact(row, ('rank', 'account', 'alias', 'clears'))
        names = row['clears']
        require(type(row['rank']) is int and 1 <= row['rank'] <= position
                and type(row['alias']) is str and len(row['alias']) <= 32
                and bool(names), 'GAME_DATA_INVALID')
        address_payload(row['account'])
        items.append({**row, 'record': clear_record(names)})
    return items


def public_profile(value):
    if value is None:
        return None
    info = {key: value[key] for key in ('balance', 'clears', 'total', 'enabled', 'round')}
    if info['round'] is not None:
        info['round'] = {key: val for key, val in info['round'].items() if key != 'wheel_proof'}
    return info
