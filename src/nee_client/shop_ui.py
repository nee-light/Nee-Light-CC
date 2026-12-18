"""One shop for the two external wallet pages."""
import json
import uuid
from time import monotonic
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QDialog,QVBoxLayout,QGridLayout,QWidget,QLineEdit,QPlainTextEdit
from .widgets import label,button,row,STYLE,MUTED
from . import model
from .shop import CHAINS
from .external_safety import warning
from .language import tr

LIMIT='ネットワークの利用制限により、本日の新規受付を停止しています。明日あらためてご利用ください。'
DELAY='入金確認に時間がかかっています。復旧後に確認を再開します。再送金しないでください。'
STOCK='現在、NEECOは在庫切れです。在庫が補充されるまで、しばらくお待ちください。'
NOTICE='必ず本クライアントの購買機能をご利用ください。外部ウォレットや取引所から直接送金した場合、NEECOの付与・返金の対象外となります。'
MESSAGES={'SHOP_LIMIT':LIMIT,'SHOP_DISABLED':'現在、新規受付を停止しています。',
          'ORDER_PENDING':'前の注文の処理が完了するまで、新しい購入はできません。',
          'EXCHANGE_STOCK_INSUFFICIENT':STOCK,'DAILY_LIMIT_EXCEEDED':'本日の購入上限に達しました。',
          'SHOP_INTERRUPTED':'注文状況を再確認してください。再送金しないでください。',
          'QUOTE_MISMATCH':'交換条件が変わりました。再度ご確認ください。',
          'TRANSFER_REVIEW_CHANGED':'費用または交換条件が変わりました。再度ご確認ください。'}


PHASE_TEXT={'WAITING':'入金確認待ち','CONFIRMING':'送金確定待ち','PAID':'交付待ち',
            'FAILED':'送金失敗','EXPIRED':'受付期限切れ','EXCEPTION':'要確認',
            'CREDITED':'交付完了','CANCELLED':'注文取消','RESERVED':'受付済み'}


class ShopDialog(QDialog):
    def __init__(self,owner,chain):
        super().__init__(owner)
        self.ctrl=owner.controller
        self.chain,self.asset=chain,CHAINS[chain]
        self.profile=dict(self.ctrl.settings['external'][chain])
        self.actor=self.ctrl.wallet.account
        self.flow=uuid.uuid4().hex
        self.review=None
        self.waiting=''
        self.active=True
        self.setMinimumWidth(590)
        self.setWindowTitle(tr('NEECO購買所'))
        self.setWindowModality(Qt.WindowModal)
        self.setAttribute(Qt.WA_DeleteOnClose,True)
        self.setStyleSheet(STYLE)
        self.resize(640,590)
        box=QVBoxLayout(self)
        box.setContentsMargins(26,22,26,22)
        box.setSpacing(12)
        box.addWidget(row(label(tr('NEECO購買所'),23,bold=True),None,label(chain.title()+'  /  MAINNET',12,MUTED)))
        self.rate=label(self.asset+'  →  NEECO',17,'#176c60',True,True)
        box.addWidget(self.rate)
        box.addWidget(label(tr('受取先')+'   '+self.actor,12,MUTED,wrap=True))
        self.message=label(tr('確認中…'),14,'#235070',wrap=True,name='shop-state')
        box.addWidget(self.message)
        self.grid=QWidget()
        grid=QGridLayout(self.grid)
        grid.setContentsMargins(0,0,0,0)
        self.buttons=[]
        for i in range(6):
            b=button('',lambda _,i=i:self.quote(i),True,'shop-amount-'+str(i),False)
            b.setMinimumHeight(58)
            grid.addWidget(b,i//3,i%3)
            self.buttons.append(b)
        self.grid.hide()
        box.addWidget(self.grid)
        self.detail=QPlainTextEdit()
        self.detail.setMaximumHeight(168)
        self.detail.setReadOnly(True)
        self.detail.setMinimumHeight(115)
        self.detail.hide()
        box.addWidget(self.detail,1)
        self.close_hint=label(tr('この画面を閉じても注文の処理は続きます。購入結果は自動で確認します。'),
                              14,'#176c60',wrap=True,name='shop-close-hint')
        self.close_hint.setStyleSheet('background:#e3f4ef;color:#12564b;padding:10px;border-radius:6px;')
        self.close_hint.hide()
        box.addWidget(self.close_hint)
        self.password=QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        self.password.setPlaceholderText(chain.title()+'  /  '+tr('鍵の保管パスワード'))
        self.password.hide()
        box.addWidget(self.password)
        self.pay=button(tr('この内容で署名して購入する'),self.buy,True,'shop-pay',False)
        self.pay.hide()
        self.password.textChanged.connect(lambda text:self.pay.setEnabled(bool(text and self.review and not self.waiting)))
        box.addWidget(self.pay)
        box.addStretch()
        box.addWidget(label(tr('通常5分程度で反映されます。ネットワーク障害時は復旧後に反映されます。'),12,MUTED,wrap=True))
        box.addWidget(label(tr(NOTICE),12,'#9c4130',wrap=True))
        self.refresh=button(tr('状態を確認'),self.reload,name='shop-check')
        self.copy=button(tr('取引IDをコピー'),lambda:owner.call('copy',text=self.txid))
        self.copy.hide()
        self.exit=button(tr('閉じる'),self.close)
        box.addWidget(row(self.refresh,self.copy,None,self.exit))
        for b in self.findChildren(type(self.pay)):
            b.setAutoDefault(False)
        self.timer=QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.reload)
        self.pending_read=None
        self.idle_timer=QTimer(self)
        self.idle_timer.setSingleShot(True)
        self.idle_timer.timeout.connect(self.resume_read)
        self.ctrl.reply.connect(self.receive)
        self.finished.connect(self.detach)
        self.timer.start(0)

    def detach(self,*args):
        self.active=False
        self.idle_timer.stop()
        self.pending_read=None
        self.timer.stop()
        self.password.clear()
        self.review=None
        self.ctrl.reply.disconnect(self.receive)

    def reject(self):
        if self.waiting!='shop_buy':
            super().reject()

    def reload(self):
        if not self.waiting and self.active:
            self.ask('shop_status')

    def quote(self,i):
        if self.active and not self.waiting and self.buttons[i].isEnabled():
            self.ask('shop_quote',n=self.choices[i])

    def buy(self):
        if self.waiting or not self.review or not self.password.text():
            return
        self.ask('shop_buy',review=self.review,n=self.review['n'],password=self.password.text())

    def resume_read(self):
        # This timer never owns a password, a signed transaction or a purchase request.
        if not self.active or not self.pending_read:
            return
        op,quantity,deadline=self.pending_read
        if monotonic()>=deadline:
            self.done_waiting()
            self.message.setText(tr('別の通信が続いています。「状態を確認」を押してください。'))
            return
        if self.ctrl.busy() or self.ctrl.retry:
            self.idle_timer.start(250)
            return
        self.done_waiting()
        self.ask(op,**({'n':quantity} if op=='shop_quote' else {}))

    def ask(self,op,**params):
        if not self.active or self.waiting:
            return
        self.timer.stop()
        busy=self.ctrl.busy() or self.ctrl.retry
        if busy and op=='shop_buy':
            self.password.clear()
            self.message.setText(tr('別の通信中のため購入は開始していません。通信終了後に内容を確認し、パスワードを再入力してください。'))
            return
        self.password.clear()
        self.review=None
        self.grid.hide()
        self.close_hint.hide()
        self.detail.hide()
        self.copy.hide()
        self.password.hide()
        self.pay.hide()
        self.message.setText(tr('注文・送金処理中です。再送金しないでください。') if op=='shop_buy' else tr('確認中…'))
        if (self.ctrl.environment!='production' or not self.ctrl.wallet or self.ctrl.wallet.account!=self.actor or
            self.profile!=self.ctrl.settings['external'][self.chain]):
            self.close()
            return
        problem=warning(self.ctrl.snapshot(),self.chain)
        if problem and op!='shop_status':
            self.message.setText(problem)
            return
        self.waiting=op
        self.refresh.setEnabled(False)
        self.exit.setEnabled(op!='shop_buy')
        if busy and op in ('shop_status','shop_quote'):
            self.pending_read=(op,params.get('n'),monotonic()+20)
            self.message.setText(tr('別の通信が終わり次第、{0} {1} の手数料を確認します。',params['n'],self.asset)
                                 if op=='shop_quote' else tr('別の通信が終わり次第、注文状況を確認します。'))
            self.idle_timer.start(250)
            return
        try:
            self.ctrl.begin_job(op,params=dict(params,chain=self.chain,profile=self.profile,actor=self.actor,flow_id=self.flow))
        except Exception as exc:
            self.done_waiting()
            self.message.setText(model.message(getattr(exc,'code','CLIENT_ERROR')))

    def done_waiting(self):
        self.idle_timer.stop()
        self.pending_read=None
        self.waiting=''
        self.refresh.setEnabled(True)
        self.exit.setEnabled(True)

    def receive(self,raw):
        v=json.loads(raw)
        if not self.active or v.get('context',{}).get('flow_id')!=self.flow:
            return
        op=self.waiting
        if not op or self.pending_read or (v.get('operation') if v['kind']=='error' else v['kind'])!=op:
            return
        self.done_waiting()
        if v['kind']=='error':
            code=v['code']
            self.message.setText(tr(MESSAGES.get(code,v.get('message_ja',code)))+'  ('+code+')')
            if op=='shop_status' and code in ('NETWORK_ERROR','HTTP_ERROR','CORE_BUSY','NODE_WAITING','RETRY_WAIT','REQUEST_RATE_LIMIT'):
                self.timer.start(30000)
            if op=='shop_buy':
                self.message.setText(self.message.text()+'\n'+tr('再送金せず、注文状況をご確認ください。'))
                self.timer.start(10000)
            return
        data=v['value']
        if op=='shop_quote':
            self.review=data
            r=data['external']
            fee=model.format_amount(int(r['fee'])+int(r['rent']),18 if self.asset=='NTT' else 9)
            self.message.setText(tr('送金数量とネットワーク手数料をご確認ください。'))
            self.detail.setPlainText('\n'.join([f"{data['n']:,} {self.asset}   →   {data['n']*data['rate']:,} NEECO",
                tr('ネットワーク手数料上限')+'  '+fee+' '+r['fee_asset'],
                tr('送信元')+'  '+r['address'],tr('送金先')+'  '+r['to'],r.get('notice','')]))
            self.detail.show()
            self.password.show()
            self.pay.show()
            self.password.setFocus()
            return
        self.display(data)

    def display(self,data):
        self.close_hint.hide()
        self.grid.hide()
        self.copy.hide()
        self.detail.hide()
        self.timer.stop()
        a=self.asset
        cfg=data['assets'][a]
        self.rate.setText(f"1 {a}   =   {cfg['rate']:,} NEECO")
        self.txid=''
        self.detail.clear()
        active=data.get('order')
        if active and active['asset']!=a:
            name=next(chain.title() for chain,asset in CHAINS.items() if asset==active['asset'])
            self.message.setText(tr('{0}（{1}）の注文を処理中です。完了するまで新しく購入できません。',name,active['asset']))
            self.close_hint.show()
            self.timer.start(30000)
            return
        if data.get('other_actor') and not active:
            self.message.setText(tr('別のドロワーに未確認の購入があります。購入時のメインネットのドロワーで注文状況を確認してください。'))
            return
        if data.get('unresolved'):
            self.message.setText(tr(DELAY))
            self.timer.start(30000)
            return
        o=active or data.get('last')
        if o and o['asset']!=a:
            o=None
        if o:
            phase=o.get('phase') or o.get('status','WAITING')
            self.txid=o['txid']
            self.copy.show()
            self.detail.setPlainText(tr('注文番号')+'  '+o['order_id']+'\n'+
                o['source_amount']+' '+o['asset']+'  →  '+model.format_amount(o['amount'],data['decimals'])+
                ' NEECO   /   '+tr(PHASE_TEXT.get(phase,'要確認'))+'\nTx  '+self.txid)
            self.detail.show()
        if data['order']:
            chain=data['assets'][o['asset']]
            msg={'EXCEPTION':'入金内容を確認中です。注文番号を控え、再送金しないでください。',
                'CONFIRMING':'送金の確定を待っています。再送金しないでください。',
                'PAID':'入金確認済みです。NEECOの反映を待っています。',
                'EXPIRED':'未入金の注文を終了しています。','FAILED':'送金の失敗を確認しました。注文を終了しています。'
                }.get(phase,'入金を確認しています。再送金しないでください。')
            if (chain['rpc']!='OK' or data.get('broadcast_uncertain')) and phase not in ('EXCEPTION','PAID','FAILED','EXPIRED'):
                msg=DELAY
            self.message.setText(tr(msg))
            self.close_hint.setVisible(phase in ('WAITING','CONFIRMING','PAID'))
            self.timer.start(30000)
            return
        if not cfg['accepting']:
            msg=LIMIT if cfg['rpc']=='LIMIT' else MESSAGES['SHOP_DISABLED'] if not cfg['enabled'] else 'ネットワークの状態を確認できないため、受付を一時停止しています。'
            self.message.setText(tr(msg))
            return
        self.choices=cfg['choices']
        scale=10**data['decimals']
        for b,n in zip(self.buttons,self.choices):
            cost=n*cfg['rate']
            b.setText(f"{n:,} {a}\n{cost:,} NEECO")
            b.setEnabled(cost*scale<=min(int(data['stock']),int(data['remaining'])))
        self.grid.show()
        msg='購入数量を選択してください。'
        if not any(b.isEnabled() for b in self.buttons):
            msg=STOCK if min(self.choices)*cfg['rate']*scale>int(data['stock']) else MESSAGES['DAILY_LIMIT_EXCEEDED']
        prior='' if not o else tr('前回の購入が完了しました。' if o['status']=='CREDITED' else '前回の注文は取り消されました。')+'\n'
        self.message.setText(prior+tr(msg))
        if o and o['status']=='CREDITED' and getattr(self,'refreshed',None)!=o['order_id']:
            self.refreshed=o['order_id']
            self.ctrl.request('refresh')
            self.ctrl.request('external',self.chain)
