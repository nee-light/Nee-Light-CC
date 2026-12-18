"""Display-only resource tags and native, paged personal history.

Tags select illustrations; they never create a transaction or establish authority.
"""
import json
import re
import time
import uuid
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QPixmap, QPainter, QColor, QFontMetrics
from PySide6.QtWidgets import (QDialog, QWidget, QFrame, QVBoxLayout, QHBoxLayout,
    QScrollArea, QPlainTextEdit, QSizePolicy, QGridLayout)
from .widgets import safe_tooltip
from .shared_assets import history_art_path, game_history_art
from . import model
from .widgets import label, button, row, badge, Sheet, STYLE, NAVY, MUTED
from .language import tr

KINDS = {
    'alias.register': ('エイリアスを登録', '09_fee_paid', ''),
    'alias.update': ('エイリアスを更新', '09_fee_paid', ''),
    'alias.release': ('エイリアスを解除', '10_record', ''),
    'app.open': ('アプリ利用料を一時的に確保しました', '05_fee_reserved', 'hold'),
    'app.reward': ('報酬を受け取りました', '06_reward', '+'),
    'app.refund': ('利用料が戻りました', '07_refund', '+'),
    'account.register': ('ドロワーを登録', 'register', ''),
    'test.credit': ('NEECOを受け取りました', '01_receive', '+'),
    'purchase.reserve': ('NTT／NEETからの交換を受け付けました', '02_exchange_accepted', ''),
    'purchase.credit': ('交換したNEECOを受け取りました', '03_exchange_received', '+'),
    'purchase.cancel': ('交換の受付を取り消しました', '04_exchange_cancelled', ''),
    'game.charge': ('ゲーム利用料を一時的に確保しました', '05_fee_reserved', 'hold'),
    'game.reward': ('報酬を受け取りました', '06_reward', '+'),
    'game.refund': ('利用料が戻りました', '07_refund', '+'),
    # These types are display mappings for future APIs, not enabled operations.
    'account.transfer': ('送信しました', '08_send', '-'),
    'transfer.send': ('送信しました', '08_send', '-'),
    'transfer.receive': ('NEECOを受け取りました', '01_receive', '+'),
    'fee.pay': ('手数料を支払いました', '09_fee_paid', '-'),
}
TAG_KINDS = {
    'create_alias': ('エイリアスを登録', '09_fee_paid'),
    'update_alias': ('エイリアスを更新', '09_fee_paid'),
    'reward': ('報酬の記録', '06_reward'),
    'send': ('送信の記録', '08_send'),
    'receive': ('受取の記録', '01_receive'),
    'refund': ('払い戻しの記録', '07_refund'),
    'fee': ('手数料の記録', '09_fee_paid'),
}
TOKEN = re.compile(r'\{@([a-z0-9_]+)\}')

def resource_text(item):
    text = item.get('resource_text')
    if text is None and isinstance(item.get('resource'), dict):
        text = item['resource'].get('text')
    return text if isinstance(text, str) and len(text) <= 65536 else None

def display(item):
    """Return presentation only; monetary direction always comes from ledger type."""
    kind = item.get('type', '')
    if kind=='g09.pray':
        name='にーとこじんじゃ 参拝'
        if int(item.get('offering',0)):name+='・賽銭 1'
        if int(item.get('blessing',0)):name+='・お恵み 21'
        return dict(title=name,art=game_history_art('9'),direction={'in':'+','out':'-'}.get(item.get('direction'),''),game='アプリID 9')
    if str(item.get('app_id')) == '8' and kind in ('g08.open', 'g08.finish'):
        title = 'Neco Neko Dance デポジット' if kind == 'g08.open' else 'Neco Neko Dance プレイ結果'
        direction = {'in': '+', 'out': '-'}.get(item.get('direction'), '')
        return {'title': title, 'art': game_history_art('8'), 'direction': direction, 'game': 'アプリID 8'}
    if str(item.get('app_id')) == '7' and kind in ('norkanoid.open', 'norkanoid.finish'):
        title = 'NOrkanoid 出撃料' if kind == 'norkanoid.open' else 'NOrkanoid スコア・結果'
        direction = {'in': '+', 'out': '-'}.get(item.get('direction'), '')
        return {'title': title, 'art': game_history_art('7'), 'direction': direction, 'game': 'アプリID 7'}
    if str(item.get('app_id')) == '6' and kind in ('quiz.open', 'quiz.spin', 'quiz.result'):
        title = {'quiz.open': 'リコのぐるぐるクイズの参加費',
                 'quiz.spin': 'リコのぐるぐるクイズのルーレット',
                 'quiz.result': 'リコのぐるぐるクイズの結果'}[kind]
        direction = {'in': '+', 'out': '-'}.get(item.get('direction'), '')
        return {'title': title, 'art': game_history_art('6'), 'direction': direction, 'game': 'アプリID 6'}
    if kind in ('blackjack.open', 'blackjack.result') and str(item.get('app_id')) == '5':
        if kind == 'blackjack.open':
            title, direction = 'WinDog21のデポジットを支払いました', '-'
        elif item.get('outcome') == 'push':
            title, direction = 'WinDog21のデポジットが戻りました', '+'
        elif item.get('outcome') == 'loss':
            title, direction = 'WinDog21のリザルト', ''
        else:
            title = 'WinDog21のリザルト'
            direction = '+' if item.get('direction') == 'in' else ''
        return {'title': title, 'art': game_history_art('5'), 'direction': direction, 'game': 'アプリID 5'}
    if kind == 'story.open' and str(item.get('app_id')) == '4':
        return {'title': 'CPU戦の参加費を支払いました', 'art': game_history_art('4'),
                'direction': '-', 'game': 'アプリID 4'}
    if kind == 'story.result' and str(item.get('app_id')) == '4':
        return {'title': 'CPU戦のリザルト', 'art': game_history_art('4'),
                'direction': '', 'game': 'アプリID 4'}
    if kind in ('friend.open', 'friend.result') and str(item.get('app_id')) == '4':
        return {'title': '友人戦の貸卓料を支払いました' if kind == 'friend.open' else '友人戦のリザルト',
                'art': game_history_art('4'), 'direction': '-' if kind == 'friend.open' else '',
                'game': 'アプリID 4'}
    if kind in ('arcade.open', 'arcade.retry', 'arcade.finish') and str(item.get('app_id')) == '3':
        title, direction = {
            'arcade.open': ('ゲーム参加費を支払いました', '-'),
            'arcade.retry': ('ゲーム再出撃費を支払いました', '-'),
            'arcade.finish': ('ゲーム報酬を受け取りました', '+'),
        }[kind]
        return {'title': title, 'art': game_history_art('3'), 'direction': direction, 'game': 'アプリID 3'}
    operations={'app.register':'ゲーム・アプリ登録','game.register':'ゲーム登録',
        'nlsc.configure':'ゲーム設定','nlsc.module.register':'ゲームプログラム登録',
        'nlsc.seal':'サイドチェーン世代の確定','nlsc.reset':'サイドチェーン世代更新'}
    if kind in operations:
        app=str(item.get('app_id') or '')
        return {'title':operations[kind],'art':game_history_art(app),'direction':'','game':'アプリID '+app if app else ''}
    if kind.startswith('nlsc.'):
        app=str(item.get('app_id') or '1');title={'nlsc.deposit':'ゲームへデポジットしました','nlsc.topup':'ゲームへ追加でデポジットしました','nlsc.settle':'ゲーム残額が戻りました','nlsc.settle_batch':'ゲーム残額が戻りました'}.get(kind,'ゲームの記録')
        return {'title':title,'art':game_history_art(app),'direction':'+' if item.get('direction')=='in' else '-' if item.get('direction')=='out' else '','game':'アプリID '+app}
    if kind.startswith('slot.'):
        title={'slot.deposit':'ゲームへデポジットしました','slot.topup':'ゲームへ追加しました','slot.spin':'NEE Slotsの結果','slot.close':'ゲーム残額が戻りました'}.get(kind,'NEE Slots')
        return {'title':title,'art':'game-1','direction':'+' if item.get('direction')=='in' else '-' if item.get('direction')=='out' else '','game':'アプリID 1'}
    if kind.startswith(('app.','game.')) and kind not in ('app.register','game.register'):
        app=str(item.get('app_id') or item.get('game_id') or '')
        incoming=kind.endswith(('.reward','.refund'));outgoing=kind.endswith(('.open','.charge'))
        if incoming or outgoing:
            legacy=re.match(r'\{@g([1-9][0-9]{0,9})\}',resource_text(item) or '')
            return {'title':('利用料が戻りました' if kind.endswith('.refund') else '報酬を受け取りました' if incoming else 'ゲーム利用料を一時的に確保しました'),'art':game_history_art(app),'direction':'+' if incoming else 'hold','game':('アプリID '+app if app else 'ゲームID '+legacy.group(1) if legacy else '')}
    if kind=='transfer':
        incoming=item.get('direction')=='in'
        return {'title':'NEECOを受け取りました' if incoming else 'NEECOを送信しました','art':'01_receive' if incoming else '08_send','direction':'+' if incoming else '-','game':''}
    text = resource_text(item) or ''
    tags = []; end = 0
    for _ in range(8):
        match = TOKEN.match(text, end)
        if not match: break
        tags.append(match.group(1)); end = match.end()
    game = 'ゲームID '+tags[0][1:] if tags and re.fullmatch(r'g[1-9][0-9]{0,9}',tags[0]) else ''
    meta=item.get('resource') or {}
    structured=meta.get('resource_tag','') if isinstance(meta,dict) else ''
    if structured=='u':tags=['u']
    elif structured.startswith('proc_'):tags=[structured]
    if isinstance(meta,dict) and meta.get('app_id'):game='アプリID '+str(meta['app_id'])
    if kind in KINDS:
        title, art, direction = KINDS[kind]
        return {'title':title,'art':art,'direction':direction,'game':game}
    title, art = ('テキストを記録' if kind=='resource.write' or resource_text(item) is not None else '処理記録'+('：'+kind if kind else '')), '10_record'
    if tags and (re.fullmatch(r'g[1-9][0-9]{0,9}',tags[0]) or tags[0].startswith('proc_')):
        if re.fullmatch(r'g[1-9][0-9]{0,9}', tags[0]): game = 'ゲームID '+tags[0][1:]
        for tag in tags:
            if tag.startswith('proc_') and tag[5:] in TAG_KINDS:
                title, art = TAG_KINDS[tag[5:]]; break
    return {'title': title, 'art': art, 'direction': '', 'game': game}

def visible(item):
    # Current Core reports game.start/finish as zero-amount progress records.
    # A future monetary settlement must have its own explicit monetary type.
    return item.get('type') not in ('game.start', 'game.finish','app.start','app.finish','slot.spin','nlsc.seal','nlsc.configure','arcade.close','story.result')

def amount_text(item, decimals):
    direction = display(item)['direction']
    if not direction or 'amount' not in item: return ''
    try:
        amount = model.format_amount(item['amount'], item.get('decimals',decimals), 2)
    except Exception: return '金額を確認できません'
    return ('確保 ' if direction == 'hold' else '＋ ' if direction == '+' else '− ')+amount+' '+str(item.get('asset_id','NEECO'))

def status_text(item):
    return {'COMMITTED':'確定', 'PREPARED':'処理中', 'REJECTED':'拒否',
            'CANCELLED':'取消'}.get(item.get('status'), item.get('status') or '未取得')

def when(value):
    try: return time.strftime('%Y/%m/%d %H:%M:%S', time.localtime(value)) if value else '未取得'
    except (ValueError, TypeError, OverflowError): return '未取得'

class HistoryIcon(QWidget):
    def __init__(self, root, art, size=54, parent=None):
        super().__init__(parent); self.setObjectName('history-icon')
        path = history_art_path(root, art)
        self.pixmap = QPixmap(str(path))
        if not self.pixmap.isNull() and art == 'register':
            # Use the original basic mascot, head/bust, without its large margins.
            image = self.pixmap.toImage()
            crop = image.copy(int(image.width()*.145), int(image.height()*.015),
                              int(image.width()*.71), int(image.height()*.68))
            self.pixmap = QPixmap.fromImage(crop)
        self.setFixedSize(size, size)
        self.setAccessibleName({
            'game-1': 'NEE Slots',
            'game-2': 'くまトス！',
            'game-3': 'WildingDog1',
            'game-4': 'いち！にぃ！さんま！',
            'game-5': 'WinDog21',
            'game-6': 'リコのぐるぐるクイズ',
            'game-7': 'NOrkanoid',
            'game-8': 'Neco Neko Dance',
        }.get(art, 'にぃこ '+art))
    def paintEvent(self, event):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen); p.setBrush(QColor('#f1f5fa')); p.drawRoundedRect(self.rect(), 7, 7)
        if not self.pixmap.isNull():
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            fit = self.pixmap.scaled(self.width()-2, self.height()-2, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            p.drawPixmap((self.width()-fit.width())//2, (self.height()-fit.height())//2, fit)

class HistoryRow(QFrame):
    activated = Signal()
    def __init__(self, root, item, decimals, parent=None):
        super().__init__(parent); self.item = dict(item); self.setObjectName('history-row')
        self.setFixedHeight(72); self.setFocusPolicy(Qt.StrongFocus); self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet('QFrame#history-row{background:white;border:1px solid #d7e1ef;border-radius:8px;}QFrame#history-row:hover,QFrame#history-row:focus{border:1px solid #b69a32;background:#fffbed;}')
        info = display(item); layout = QHBoxLayout(self); layout.setContentsMargins(8, 8, 10, 8); layout.setSpacing(10)
        layout.addWidget(HistoryIcon(root, info['art']))
        body = QWidget(); text = QVBoxLayout(body); text.setContentsMargins(0, 0, 0, 0); text.setSpacing(3)
        title=info['title']+(' / '+info['game'] if info['game'] else '')+(' / @'+item['to_alias'] if item.get('to_alias') else '')
        self.title = label(title, 13, bold=True); text.addWidget(self.title)
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.full_title = title; self.title.setToolTip(safe_tooltip(title))
        text.addWidget(label(when(item.get('timestamp'))+' / 高さ '+str(item.get('height', '—')), 11, MUTED))
        layout.addWidget(body, 1)
        amount = amount_text(item, decimals)
        if amount: layout.addWidget(label(amount, 13, '#378461' if info['direction']=='+' else '#9c731e', bold=True))
        layout.addWidget(badge(status_text(item)))
        self.setAccessibleName(info['title']+' '+amount+' '+status_text(item)); self.setToolTip('クリックして詳細を表示')
        for child in self.findChildren(QWidget): child.setAttribute(Qt.WA_TransparentForMouseEvents, True)
    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.title.setText(QFontMetrics(self.title.font()).elidedText(self.full_title, Qt.ElideRight, self.title.width()))
    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()): self.activated.emit()
        else: super().mouseReleaseEvent(event)
    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space): self.activated.emit()
        else: super().keyPressEvent(event)

class HistoryDialog(QDialog):
    def __init__(self, owner, initial=None):
        super().__init__(owner); self.owner=owner; self.environment=owner.controller.environment
        self.account=(owner.state.get('wallet') or {}).get('account'); self.view_id=uuid.uuid4().hex
        self.pages=[]; self.index=0; self.loading=False; self.detail=None; self.detail_id=None; self.requested=0
        self.setAttribute(Qt.WA_DeleteOnClose,True); self.setWindowModality(Qt.WindowModal)
        self.setWindowTitle('取引履歴'); self.setWindowIcon(owner.windowIcon()); self.setStyleSheet(STYLE); self.resize(870,740)
        box=QVBoxLayout(self);box.setContentsMargins(20,18,20,18);box.setSpacing(10)
        box.addWidget(label('取引履歴',23)); box.addWidget(label(tr('テストネット') if self.environment=='test' else tr('メインネットワーク'),12,MUTED))
        self.notice=button('新しい履歴・更新があります — 最新へ',self.latest,name='history-new');self.notice.hide();box.addWidget(self.notice)
        self.scroll=QScrollArea();self.scroll.setWidgetResizable(True);box.addWidget(self.scroll,1)
        self.message=label('',12,MUTED,wrap=True,name='history-message');box.addWidget(self.message)
        self.previous=button('前へ',self.go_previous,name='history-previous')
        self.next=button(tr('次へ'),self.go_next,name='history-next');self.page_label=label('',12,MUTED,name='history-page')
        box.addWidget(row(self.previous,self.page_label,self.next,None,button('最新へ',self.latest,name='history-latest'),button(tr('閉じる'),self.close)))
        owner.controller.reply.connect(self.receive);owner.controller.changed.connect(self.changed);self.finished.connect(self.detach)
        self.show()
        if initial is not None: self.accept_page(initial,0)
        else: self.fetch(0)
    def detach(self,*_):
        for signal,slot in ((self.owner.controller.reply,self.receive),(self.owner.controller.changed,self.changed)):
            try:signal.disconnect(slot)
            except RuntimeError:pass
    def context(self,**extra): return {'view_id':self.view_id,**extra}
    def fetch(self,before):
        self.loading=True;self.requested=before;self.message.setText('履歴を取得しています…');self.controls()
        self.owner.call('history',before=before,**self.context())
    def controls(self):
        page=self.pages[self.index] if self.pages else {}
        self.previous.setEnabled(self.index>0 and not self.loading)
        self.next.setEnabled(bool(page.get('data',{}).get('next_before')) and not self.loading)
        self.page_label.setText(str(self.index+1)+'ページ / 1回20件まで取得')
    def remember_scroll(self):
        if self.pages:self.pages[self.index]['scroll']=self.scroll.verticalScrollBar().value()
    def go_previous(self):
        if self.index<=0 or self.loading:return
        self.remember_scroll();self.index-=1;self.render()
    def go_next(self):
        if self.loading or not self.pages:return
        before=self.pages[self.index]['data'].get('next_before',0)
        if not before:return
        self.remember_scroll()
        if self.index+1<len(self.pages):self.index+=1;self.render()
        else:self.fetch(before)
    def latest(self):
        if self.loading:return
        self.remember_scroll();self.fetch(0)
    def accept_page(self,data,before):
        if not isinstance(data,dict) or not isinstance(data.get('items'),list):return
        self.loading=False
        if not before:self.pages=[{'data':data,'before':0,'scroll':0}];self.index=0;self.notice.hide()
        else:
            self.pages=self.pages[:self.index+1];self.pages.append({'data':data,'before':before,'scroll':0});self.index+=1
        self.render()
    def render(self):
        old=self.scroll.takeWidget()
        if old:old.deleteLater()
        content=QWidget();box=QVBoxLayout(content);box.setContentsMargins(0,0,0,0);box.setSpacing(6)
        decimals=(self.owner.state.get('data') or {}).get('account',{}).get('decimals',0)
        items=[i for i in self.pages[self.index]['data']['items'] if visible(i)]
        for item in items:
            entry=HistoryRow(self.owner.root,item,decimals);entry.activated.connect(lambda i=item:self.open_detail(i));box.addWidget(entry)
        if not items:box.addWidget(label('この範囲に表示対象の履歴はありません。',13,MUTED))
        box.addStretch();self.scroll.setWidget(content);position=self.pages[self.index]['scroll']
        QTimer.singleShot(0,lambda:self.scroll.verticalScrollBar().setValue(position))
        self.message.setText('確定した取引だけが残高に反映されます。行をクリックすると詳細を開きます。'+(' / 高さ '+str(self.pages[self.index]['data']['retained_from_height'])+' より前は保持範囲外です。' if self.pages[self.index]['data'].get('retained_from_height',1)>1 else ''));self.controls()
    def changed(self,raw):
        state=json.loads(raw)
        if state['environment']!=self.environment or (state.get('wallet') or {}).get('account')!=self.account:
            self.close();return
        fresh=(state.get('data') or {}).get('history',{}).get('items',[])
        if self.pages and fresh:
            old=self.pages[0]['data'].get('items',[])
            if fresh!=old:self.notice.show()
        # A normal three-minute refresh never changes page or scroll position.
    def receive(self,raw):
        reply=json.loads(raw)
        if reply.get('environment')!=self.environment or reply.get('context',{}).get('view_id')!=self.view_id:return
        if reply['kind']=='history':self.accept_page(reply['value'],int(reply['context'].get('before',0)))
        elif reply['kind']=='history_detail' and reply['context'].get('detail_id')==self.detail_id and self.detail:
            self.add_block_detail(reply['value'])
        elif reply['kind']=='error':
            if reply.get('operation')=='history_detail':
                if self.detail and reply['context'].get('detail_id')==self.detail_id:
                    self.detail.error.setText(reply['code']+': 詳細の追加取得を確認できません。');self.detail.error.show()
            elif reply.get('operation')=='history':
                self.loading=False;self.message.setText(reply.get('message_ja',reply['code']));self.controls()
    def open_detail(self,item):
        if self.detail:self.detail.close()
        info=display(item);self.detail_id=uuid.uuid4().hex;d=Sheet(self,'取引の詳細','TRANSACTION DETAIL',720);self.detail=d
        d.setObjectName('history-detail');d.resize(760,760);self.detail_item=dict(item);self.detail_block=None
        d.box.addWidget(row(HistoryIcon(self.owner.root,info['art'],156),label(info['title'],20,bold=True,wrap=True)))
        decimals=(self.owner.state.get('data') or {}).get('account',{}).get('decimals',0)
        fields=QWidget();grid=QGridLayout(fields);grid.setContentsMargins(0,0,0,0);grid.setHorizontalSpacing(16);grid.setVerticalSpacing(8);grid.setColumnMinimumWidth(0,100);grid.setColumnStretch(1,1)
        for n,(title,value) in enumerate([('ネットワーク','テストネット' if self.environment=='test' else 'メインネットワーク'),('チェーンID',self.owner.controller.settings['networks'][self.environment].get('chain_id') or '未取得'),('状態',status_text(item)),('金額',amount_text(item,decimals) or '金額移動の表示なし'),('日時',when(item.get('timestamp'))),('高さ',str(item.get('height','—'))),('処理ID',item.get('request_id') or '未取得'),('処理種別',item.get('type') or '未取得')]):
            grid.addWidget(label(title,11,MUTED),n,0,Qt.AlignTop);grid.addWidget(label(value,13,wrap=True),n,1)
        d.box.addWidget(fields)
        for key,title in [('to_alias','送信時のエイリアス'),('actor','処理の署名者'),('from','送信元'),('to','送信先'),('purpose','用途'),('game_id','ゲームID')]:
            if key in item:d.box.addWidget(label(title+'：'+str(item[key]),13,wrap=True))
        if info['game']:d.add_text(info['game'])
        self.resource=QPlainTextEdit();self.resource.setReadOnly(True);self.resource.setObjectName('history-resource-full');self.resource.setMinimumHeight(130)
        text=resource_text(item);self.resource.setPlainText(text if text is not None else '接続先Coreがこの履歴の本文を提供していません。');d.box.addWidget(label('リソーステキスト',14,bold=True));d.box.addWidget(self.resource)
        self.block_info=label('',12,MUTED,wrap=True,name='history-block-info');d.box.addWidget(self.block_info)
        d.box.addWidget(row(button('詳細をコピー',self.copy_detail,name='history-copy-detail'),button('閉じて履歴に戻る',d.close,name='history-detail-close')))
        def closed(*_):
            if self.detail is d:self.detail=None;self.detail_id=None
        d.finished.connect(closed);d.finish_body()
        if item.get('status')=='COMMITTED' and type(item.get('height')) is int:
            self.block_info.setText('確定ブロックの情報を取得しています…')
            self.owner.call('history_detail',height=item['height'],request_id=item.get('request_id'),**self.context(detail_id=self.detail_id))
    def add_block_detail(self,block):
        self.detail_block=block;self.block_info.setText('ブロックハッシュ：'+str(block.get('hash','未取得'))+'\n'+str(block.get('verification',''))+'\n本文と処理内容の再計算は行っていません。')
        text=resource_text(self.detail_item)
        if text is None:text=resource_text(block)
        if text is not None:self.resource.setPlainText(text)
        elif block.get('resource_unavailable'):self.resource.setPlainText({'HISTORY_PRUNED':'本文は保持範囲外です。','PERMISSION_DENIED':'このアドレスには本文を読む権限がありません。','RESOURCE_NOT_FOUND':'この処理にはリソース本文がありません。'}.get(block['resource_unavailable'],'本文は未取得です。'))
        if block.get('resource_meta'):self.block_info.setText(self.block_info.text()+'\nタグ：'+block['resource_meta']['resource_tag']+' / アプリID：'+(block['resource_meta']['app_id'] or 'なし')+' / '+block['resource_meta']['visibility'])
        if block.get('resource_verification'):self.block_info.setText(self.block_info.text()+'\n'+block['resource_verification'])
    def copy_detail(self):
        data={'history':self.detail_item,'resource_text':self.resource.toPlainText()}
        if getattr(self,'detail_block',None):data['block']=self.detail_block
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(json.dumps(data,ensure_ascii=False,indent=2))
