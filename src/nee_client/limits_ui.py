"""Read-only NEECO limits for the selected network."""
from datetime import datetime, timedelta, timezone

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget, QTableWidgetItem
from nee_core.protocol import CoreError

from .game_display import compact_amount
from .language import tr
from .widgets import button, label, safe_tooltip


def display_amount(value, decimals):
    try:
        return compact_amount(value, decimals)
    except CoreError:
        return tr('未取得')


def add_table(dialog, name, headers, rows):
    table = QTableWidget(len(rows), len(headers))
    table.setObjectName(name)
    table.setHorizontalHeaderLabels(headers)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
    table.setAlternatingRowColors(True)
    table.setWordWrap(False)
    side = table.verticalHeader()
    side.hide()
    row_height = max(25, table.fontMetrics().height() + 8)
    side.setDefaultSectionSize(row_height)
    header = table.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    for index, values in enumerate(rows):
        for column, value in enumerate(values):
            cell = QTableWidgetItem(value)
            if column:
                cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            else:
                cell.setToolTip(safe_tooltip(value))
            table.setItem(index, column, cell)
    table.setFixedHeight(header.sizeHint().height() + min(len(rows), 8) * row_height
                         + 2 * table.frameWidth() + 6)
    dialog.box.addWidget(table)


def show_limits(owner, network_label):
    data = owner.state.get('data') or {}
    info = data.get('info') or {}
    dialog = owner.new_sheet(tr('NEECOの利用上限'), width=800)
    dialog.setObjectName('neeco-limits')
    dialog.resize(800, 700)
    dialog.box.setSpacing(9)
    if data.get('at'):
        jst = timezone(timedelta(hours=9))
        observed = datetime.fromtimestamp(data['at'], jst).strftime('%Y-%m-%d %H:%M JST')
        network_label += '  ·  ' + tr('取得日時 {0}', observed)
    dialog.add_text(network_label)
    dialog.add_text(tr('日次集計は日本時間の0:00に切り替わります。'))

    dialog.box.addWidget(label(tr('ゲーム別の上限'), 17, bold=True))
    dialog.add_text(tr('1アカウントあたり・1日'))
    registry = (data.get('games') or {}).get('games')
    games = [game for game in (registry or ()) if game.get('enabled') is True]
    games.sort(key=lambda game: str(game.get('app_id') or game.get('game_id', '')).zfill(16))
    if games:
        rows = []
        for game in games:
            decimals = game.get('decimals', info.get('decimals'))
            rows.append((tr(game['name']),
                         display_amount(game.get('account_daily_reward_cap'), decimals),
                         display_amount(game.get('account_daily_spend_cap'), decimals)))
        add_table(dialog, 'neeco-game-limits',
                  [tr('ゲーム'), tr('獲得上限（NEECO）'), tr('使用上限（NEECO）')], rows)
        if any('windog21-main-v1' in game.get('required_features', ()) for game in games):
            dialog.add_text(tr('WinDog21は預け金の返却分を除いて獲得額を集計します。獲得上限に達した後は、その日の新規プレイが止まります。'))
    elif registry is not None:
        dialog.add_text(tr('このチェーンで提供中のゲームはありません。'))
    else:
        dialog.add_text(tr('ゲームの上限は未取得です。ドロワーで「接続・更新」を行ってください。'))

    dialog.box.addWidget(label(tr('アカウント間の通常送付'), 17, bold=True))
    dialog.add_text(tr('同じ送付元から同じ送付先への送付額を、その日の分だけ合計します。送付先が異なる場合や逆方向の送付は、それぞれ別枠です。'))
    decimals = info.get('decimals')
    add_table(dialog, 'neeco-transfer-limits', [tr('項目'), 'NEECO'], [
        (tr('同一方向の1日送付上限'), display_amount(info.get('pair_daily_limit'), decimals)),
    ])

    dialog.box.addWidget(label(tr('全ゲーム共通の上限'), 17, bold=True))
    add_table(dialog, 'neeco-global-reward-limit', [tr('項目'), 'NEECO'], [
        (tr('総報酬額上限／日（全アカウント共通）'),
         display_amount(info.get('global_daily_reward_cap'), decimals)),
    ])
    dialog.box.addWidget(button(tr('閉じる'), dialog.close))
    return dialog.finish_body()


def show_fees(owner):
    info = (owner.state.get('data') or {}).get('info') or {}
    schedule = info.get('fees') or {}
    decimals = info.get('decimals')
    dialog = owner.new_sheet(tr('NEECO手数料一覧'), width=800)
    dialog.setObjectName('neeco-fees')
    dialog.box.setSpacing(9)

    def fee(name, fixed_rate=None):
        if info.get('neeco_fees_active'):
            return display_amount(schedule.get(name), decimals)
        return fixed_rate if fixed_rate is not None else tr('未取得')

    add_table(dialog, 'neeco-fee-schedule', [tr('項目'), tr('手数料（NEECO）')], [
        (tr('公開アドレス宛の手数料'), fee('transfer', '0.02')),
        (tr('エイリアス宛の手数料'), fee('alias_transfer', '0.01')),
        (tr('Bank宛・Bankからの送付'), '0'),
        (tr('エイリアスの登録・名前変更'), fee('alias', '0.21')),
        (tr('エイリアスの登録解除'), '0'),
        (tr('リソーステキスト（基本料金）'), fee('resource')),
        (tr('アセットの登録'), fee('asset')),
        (tr('アセットの送付'), fee('transfer', '0.02')),
    ])
    for note in (
        '送付手数料は送付元が負担し、送付先には指定数量が届きます。Bank宛エイリアスも無料です。Bankの送付先と権限には制限があります。',
        'リソーステキストは1アカウントにつき60秒に1回です。実際の手数料は書込み回数とCoreの設定に従い、署名前に確認できます。',
        'アセットの手数料は署名前の確認画面に表示します。',
        'POL・SOLのネットワーク手数料とSolanaの口座作成預託額は別途かかります。',
        'NEECO手数料の有効化後に適用されます。有効化前は対象操作を停止し、更新案内を表示します。',
    ):
        dialog.add_text(tr(note))
    dialog.box.addWidget(button(tr('閉じる'), dialog.close))
    return dialog.finish_body()
