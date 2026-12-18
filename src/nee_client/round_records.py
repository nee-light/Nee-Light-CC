"""Clear evidence from Core-signed settlements, shared with game replay."""
import re

from nee_core.protocol import check_envelope, require


def clear_course(proof, profile, account, app_id, *, contract_hash=None):
    receipt = check_envelope(profile['core_public_key'], 'nlsc-round', proof)
    play = receipt['play']
    require(receipt['chain_id'] == profile['chain_id'] and play['account'] == account
            and play['app_id'] == app_id, 'WRONG_CHAIN')
    mode = play.get('initial_game_state', {}).get('mode')
    if (play['status'] == 'NLSC_CLOSED'
            and (contract_hash is None or play.get('module_hash') == contract_hash)
            and type(mode) is str and re.fullmatch('[a-z][a-z0-9_]{0,31}', mode)
            and int(play['earned']) > int(play['spent']) > 0):
        return mode
    return None


def recent_round_ids(session, app_id):
    history = session.api('GET', '/api/v1/client/history?before=0&limit=40')
    items = history['items']
    require(type(items) is list and len(items) <= 40, 'GAME_DATA_INVALID')
    ids = [item['request_id'] for item in items
           if item.get('app_id') == app_id and item.get('type') == 'nlsc.deposit']
    return [play_id for play_id in ids[:3]
            if type(play_id) is str and re.fullmatch('[0-9a-f]{32}', play_id)]
