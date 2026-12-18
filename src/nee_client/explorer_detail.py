"""Native, copyable public monetary effects in Explorer details."""
from PySide6.QtWidgets import QPlainTextEdit
from . import model
from .widgets import label

def movement_text(block,account=None):
    if not block.get('movements_verified'):return '金額移動の詳細は未提供です。移動なしを意味しません。'
    items=block.get('movements',[])
    if not items:return 'このブロックに金額移動はありません。'
    output=[]
    for item in items:
        direction='送信' if account and item['from']==account else '受取' if account and item['to']==account else '送信 → 受取'
        decimals=block['decimals'] if item['asset_id']=='NEECO' else None
        quantity=model.format_amount(item['amount'],decimals) if decimals is not None else item['amount']+'（最小単位）'
        output.append(direction+' / '+quantity+' '+item['asset_id']+'\n送信元: '+item['from']+'\n受取先: '+item['to']+'\n処理: '+item.get('operation','')+' / 用途: '+item.get('purpose','')+'\n処理ID: '+item.get('request_id',''))
    return '\n\n'.join(output)

def add_movements(dialog,block,account=None):
    if block.get('to_alias'):
        dialog.box.addWidget(label('送信時のエイリアス：'+block['to_alias'],13,wrap=True))
        dialog.box.addWidget(label('送信先の公開アドレス：'+str(block.get('to') or '未取得'),13,wrap=True))
    if block.get('movements_verified') and not block.get('movements'):
        field=label('このブロックに金額移動はありません。',13,wrap=True,name='block-no-movements');dialog.box.addWidget(field);return field
    dialog.box.addWidget(label('送信・受取の詳細',16,bold=True))
    field=QPlainTextEdit(movement_text(block,account));field.setObjectName('block-movements');field.setReadOnly(True);field.setMinimumHeight(155);field.setMaximumHeight(270);dialog.box.addWidget(field)
    return field
