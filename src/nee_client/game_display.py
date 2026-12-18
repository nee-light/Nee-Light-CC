"""Catalogue-only presentation. Nothing here starts a game or reserves funds."""
from . import model
from .language import tr


def localized_limits(text):
    translated = tr(text)
    return translated if translated != text else '\n'.join(tr(line) for line in text.split('\n'))

def daily_limits(earned, spent):
    return '\n'.join((
        tr('1アカウントあたり・1日'),
        tr('獲得できるNEECO：最大{0}', earned),
        tr('使用できるNEECO：最大{0}', spent),
    ))

def compact_amount(value,decimals):
    from nee_core.protocol import require
    import re
    require(type(value) in (str,int) and bool(re.fullmatch(r'-?[0-9]{1,78}',str(value))),'INVALID_AMOUNT')
    negative=int(value)<0
    text=model.format_amount(str(abs(int(value))),decimals)
    whole,_,fraction=text.partition('.')
    fraction=fraction.rstrip('0')
    return ('-' if negative else '')+format(int(whole),',')+('.'+fraction if fraction else '')

def is_slots(game):
    return game is None or str((game or {}).get('app_id') or (game or {}).get('game_id'))=='1' or (game or {}).get('name')=='NEE Slots'
def arcade_limits(supports_bonus, *, separator=' / '):
    reward = '最大報酬＋303NEECO' if supports_bonus else '各Fin ＋31 NEECO'
    return '参加・再出撃 21 NEECO' + separator + reward


def limits(game):
    if game and str(game.get('app_id'))=='9':return '参拝無料　お賽銭は任意で1 NEECO'
    if game and str(game.get('app_id') or game.get('game_id')) == '7':
        lines = [tr('出撃料 1機 0.5 NEECO / 全ステージクリア 21 NEECO')]
        account_cap = game.get('account_daily_reward_cap')
        game_cap = game.get('daily_reward_cap')
        if account_cap is not None and game_cap is not None:
            daily_cap = min(int(account_cap), int(game_cap))
            amount = compact_amount(daily_cap, game.get('decimals', 2))
            lines.append(tr('獲得できるNEECO：1日最大{0}', amount))
        return '\n'.join(lines)
    if game and str(game.get('app_id') or game.get('game_id')) == '6':
        return '\n'.join((
            tr('参加費：通常 21 NEECO / 超難問21 50 NEECO'),
            tr('獲得できるNEECO：1アカウントにつき1日最大2,100'),
        ))
    if game and str(game.get('app_id') or game.get('game_id')) == '5':
        return '\n'.join((tr('1プレイ：デポジット 0.2 NEECO'), tr('獲得できるNEECO：1日最大21')))
    if game and str(game.get('app_id') or game.get('game_id')) == '4':
        return localized_limits('CPU戦（ストーリー）2.1NEECO\n友人戦（オンライン）3NEECO')
    if game and str(game.get('app_id') or game.get('game_id')) == '3':
        return localized_limits(arcade_limits('wildingdog-rules-v2' in game.get('required_features', ()), separator='\n'))
    if game and str(game.get('app_id') or game.get('game_id'))=='2':
        return daily_limits('990', '990') + '\n\n' + tr('1プレイ：120～140秒')
    # Approved NEE Slots design values. Start is disabled in 0.7.0.
    values=game or {};digits=values.get('decimals',2)
    def value(field, fallback):
        raw=values.get(field)
        return model.format_amount(raw,digits) if raw is not None else fallback if is_slots(game) else tr('未取得')
    earned=value('account_daily_reward_cap','2,100');spent=value('account_daily_spend_cap','2,100')
    seconds=values.get('max_play_seconds',3600 if is_slots(game) else None)
    minutes=(str(seconds//60) if seconds%60==0 else str(round(seconds/60,2))) if type(seconds) is int and seconds>0 else tr('未取得')
    if str(values.get('app_id')) == '8':
        return daily_limits(earned, spent) + '\n\n' + tr('1セッション：最大{0}分', minutes)
    return daily_limits(earned, spent) + '\n\n' + tr('1プレイ：{0}分まで', minutes)
