"""Client-owned catalogue of downloadable and built-in games by chain."""
from copy import deepcopy

GAME_IDS = tuple(str(i) for i in range(1, 10))
VISIBLE_IDS = {'test': GAME_IDS, 'production': GAME_IDS}
KUMA={'app_id':'2','game_id':'2','name':'くまトス！','version':'0.6.0',
      'enabled':True,'max_play_seconds':140,'account_daily_reward_cap':'99000','account_daily_spend_cap':'99000',
      'description':'熊が転がすりんごを、にぃこが網で回収するゲームです。'}
WILDINGDOG = {
    'app_id': '3', 'game_id': '3', 'name': 'WildingDog1 ～Q公国の逆襲～',
    'enabled': False,
}
SANMA = {
    'app_id': '4', 'game_id': '4', 'name': 'いち！にぃ！さんま！',
    'description': '雀荘 秋刀魚を舞台にした三人麻雀。CPU戦では、にぃこが5戦を勝ち抜きます。',
    'enabled': False,
}
WINDOG21 = {
    'app_id': '5', 'game_id': '5', 'name': 'WinDog21',
    'description': '惑星カジイノでディーラー タッコとブラックジャック。',
    'enabled': False,
}
GURUGURU_QUIZ = {
    'app_id': '6', 'game_id': '6', 'name': 'リコのぐるぐるクイズ',
    'description': 'リコとにぃこのクイズ研究会。11ジャンルの４択クイズと超難問21。',
    'enabled': False,
}

NORKANOID = {'app_id': '7', 'game_id': '7', 'name': 'NOrkanoid', 'version': '0.4.0',
             'description': 'BOO No.21がブロックを撃ち込み、CPUのブロック崩しに挑む全10ステージ。',
             'enabled': False}

def preview(aid,environment):
    return environment in VISIBLE_IDS and str(aid) in VISIBLE_IDS[environment][1:]

SYNC_NOTICE = 'ブロックチェーン同期中…　同期が完了するとゲーム一覧が更新されます。'


def catalogue_notice(state):
    """The first six local cards can be displayed before the registry response."""
    env = state['environment']
    data = state.get('data') or {}
    chain = state['settings']['networks'][env].get('chain_id')
    registry = data.get('games') or {}
    waiting = (data.get('status') or {}).get('code') in ('NODE_WAITING', 'SYNCHRONIZING')
    if (isinstance(registry.get('games'), list) and not data.get('pending') and not waiting
            and (not chain or (data.get('info') or {}).get('chain_id') == chain)):
        return ''
    if (state.get('wallet') or {}).get('backed_up') is False:
        return 'ドロワーのバックアップ後にゲーム一覧を取得できます。'
    retry = state.get('retry') or {}
    if retry.get('environment') == env and retry.get('operation') == 'refresh':
        return 'ゲーム一覧の取得を再試行します。再接続を待っています。'
    connection = state.get('connections', {}).get(env, {}).get('state')
    failed = any(e.get('environment') == env and e.get('operation') == 'refresh'
                 for e in state.get('errors', ()))
    if connection == 'offline' or (failed and connection != 'checking'):
        return 'ゲーム一覧を取得できません。「接続・更新」で再確認してください。'
    return SYNC_NOTICE


def visible_games(state):
    env=state['environment'];ids=VISIBLE_IDS.get(env,());found={}
    pin=state['settings']['networks'][env].get('chain_id')
    for g in state.get('games') or []:
        if not g:continue
        aid=str(g.get('app_id') or g.get('game_id'))
        if aid in ids and g.get('environment',env)==env:
            if g.get('chain_id') and pin and g['chain_id']!=pin:continue
            found[aid]={**g, 'app_id':aid}
    if '9' in found:
        from .g09_link import CHAINS, FEATURE
        if not pin or CHAINS.get(env)!=pin or FEATURE not in found['9'].get('required_features', ()):
            del found['9']
    if env == 'production':
        # Only confirmed, enabled entries from this chain may be opened.
        return [found[aid] for aid in ids if aid in found and found[aid].get('enabled') is True
                and pin and found[aid].get('chain_id') == pin and found[aid].get('environment') == env
                and found[aid].get('namespace') == 'app']
    if '1' in ids and '1' not in found:
        found['1']={'app_id':'1','game_id':'1','name':'NEE Slots','version':'1.0.0','enabled':False,'required_features':[],'max_play_seconds':3600}
    if '2' in ids:found['2']={**deepcopy(KUMA),**found.get('2',{})}
    if '3' in ids:
        registered = found.get('3', {})
        found['3'] = ({**WILDINGDOG, **registered}
                      if 'wildingdog-main-v1' in registered.get('required_features', ())
                      else dict(WILDINGDOG))
    if '4' in ids:found['4']=dict(SANMA)
    if '5' in ids:
        registered = found.get('5', {})
        found['5'] = {**registered, **WINDOG21}
    if '6' in ids:
        found['6'] = {**found.get('6', {}), **GURUGURU_QUIZ}
    if '9' in found:
        found['9']['description']='にーとこじんじゃに参拝しよう。'
    if '8' in found:
        if 'neco-neko-dance-main-v1' in found['8'].get('required_features', ()):
            found['8'].setdefault('description', '猫たちと全31曲のリズムに挑戦。')
        else:
            del found['8']
    if '7' in ids:
        registered = found.pop('7', {})
        if 'norkanoid-main-v1' in registered.get('required_features', ()):
            found['7'] = {**NORKANOID, **registered}
            if 'norkanoid-main-v2' in registered['required_features']:
                found['7']['description'] = 'BOO No.21がブロックを撃ち込み、CPUのブロック崩しに挑む全21ステージ。'
    for g in found.values():
        g.setdefault('app_id',str(g.get('game_id')))
        g.setdefault('environment',env);g.setdefault('chain_id',state['settings']['networks'][env].get('chain_id') or '未確認')
    return [found[aid] for aid in ids if aid in found]

def ordered_ids(game_ids, dates, latest=False):
    if latest:
        return sorted(game_ids, key=lambda app_id: (
            -int(dates.get(app_id, {}).get('updated_at', '0')), int(app_id)))
    return sorted(game_ids, key=int)

def banner(root,aid,kind):
    if str(aid)=='1':return root/'assets/art/games'/('slots-card.png' if kind=='card' else 'slots-header.png')
    if str(aid)=='2':return root/'assets/art/games'/('kuma-card.png' if kind=='card' else 'kuma-header.png')
    if str(aid) == '3':
        return root / 'assets/art/games' / ('wildingdog-card.png' if kind == 'card' else 'wildingdog-header.png')
    if str(aid) == '4':
        return root / 'assets/art/games' / ('sanma-card.png' if kind == 'card' else 'sanma-header.png')
    if str(aid) == '5':
        return root / 'assets/art/games' / ('windog21-card.png' if kind == 'card' else 'windog21-header.png')
    if str(aid) == '6':
        return root / 'assets/art/games' / ('guruguru-quiz-card.png' if kind == 'card' else 'guruguru-quiz-header.png')
    if str(aid) == '7':
        return root / 'assets/art/games' / ('norkanoid-card.png' if kind == 'card' else 'norkanoid-header.png')
    if str(aid)=='9':
        return root/'assets/art/games'/('neetoko-jinja.png' if kind=='card' else 'neetoko-jinja-header.png')
    if str(aid) == '8':
        return root / 'assets/art/games' / ('neco-neko-dance.png' if kind == 'card' else 'neco-neko-dance-header.png')
    return None
