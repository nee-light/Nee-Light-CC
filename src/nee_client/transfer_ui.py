"""Native review and receipt UI. No private keys or mutable destination in review."""
import json,time,uuid
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QDialog,QVBoxLayout,QLineEdit,QPlainTextEdit,QStackedWidget,QWidget
from .widgets import label,button,row,STYLE,MUTED
from . import model
from .language import tr

STATES={'COMMITTED':'送信が確定しました','PREPARED':'検証・保存の確認待ちです','DECIDED':'確定処理を進めています',
        'NOT_FOUND':'受付を確認できません。同じ処理を再送できます。','UNCONFIRMED':'結果は未確認です。まず状態を確認してください。',
        'EXPIRED_UNUSED':'期限切れで、このnonceは未使用です。未確定記録を解除できます。',
        'NONCE_CONSUMED_UNCONFIRMED':'nonceは使用済みですが、確定結果を取得できません。新しい送信をせず確認してください。'}

class TransferDialog(QDialog):
    def __init__(self,owner,status=False):
        super().__init__(owner);self.owner=owner;self.flow_id=uuid.uuid4().hex;self.review=None;self.active=True;self.loading=False
        self.environment=owner.controller.environment;self.account=owner.controller.wallet.account
        self.setWindowTitle('NEECO送信');self.setWindowIcon(owner.windowIcon());self.setWindowModality(Qt.WindowModal);self.setAttribute(Qt.WA_DeleteOnClose,True);self.setStyleSheet(STYLE);self.resize(630,650)
        box=QVBoxLayout(self);box.setContentsMargins(26,24,26,24);box.setSpacing(14)
        box.addWidget(label('NEECO送信',24));box.addWidget(label(tr('テストネット') if self.environment=='test' else tr('メインネットワーク'),13,MUTED));box.addWidget(label(owner.controller.settings['networks'][self.environment]['chain_id'],11,MUTED,wrap=True))
        self.pages=QStackedWidget();box.addWidget(self.pages,1)
        compose=QWidget();c=QVBoxLayout(compose);c.setContentsMargins(0,0,0,0)
        c.addWidget(label('送信先：2xアドレス または @エイリアス',13));self.destination=QLineEdit();self.destination.setMaxLength(96);self.destination.setObjectName('transfer-destination');c.addWidget(self.destination)
        c.addWidget(label('金額（NEECO）',13));self.amount=QLineEdit();self.amount.setMaxLength(40);self.amount.setPlaceholderText('例：10');self.amount.setObjectName('transfer-amount');c.addWidget(self.amount)
        c.addWidget(label('個人間はアドレス宛0.02 NEECO、エイリアス宛0.01 NEECO。Bankへの送信は無料です。送信先は、このネットワークで登録済みの必要があります。手数料は送信者負担で、受取数量からは差し引きません。',12,MUTED,wrap=True));c.addStretch()
        self.quote_button=button('内容を確認',self.quote,True,'transfer-quote');c.addWidget(self.quote_button);self.pages.addWidget(compose)
        review=QWidget();r=QVBoxLayout(review);r.setContentsMargins(0,0,0,0);r.addWidget(label('送信内容の最終確認',20));self.review_text=QPlainTextEdit();self.review_text.setReadOnly(True);self.review_text.setObjectName('transfer-review');r.addWidget(self.review_text)
        r.addWidget(label('確定した送信は取り消せません。宛先・ネットワーク・金額を確認してください。送信直前にも再取得します。手数料はCoreの受付時の設定が適用されます。',12,MUTED,wrap=True))
        self.submit_button=button('この内容で署名して送信',self.submit,True,'transfer-submit');r.addWidget(self.submit_button);r.addWidget(button('入力へ戻る',lambda:self.pages.setCurrentIndex(0)));self.pages.addWidget(review)
        result=QWidget();t=QVBoxLayout(result);t.setContentsMargins(0,0,0,0);self.result=QPlainTextEdit();self.result.setReadOnly(True);self.result.setObjectName('transfer-result');t.addWidget(self.result)
        self.check_button=button('状態を確認',lambda:self.request('transfer_status'),name='transfer-check');self.resume_button=button('同じ処理を再送',lambda:self.request('transfer_resume'),name='transfer-resume');self.discard_button=button('期限切れの未確定記録を解除',lambda:self.request('transfer_discard'),name='transfer-discard')
        t.addWidget(self.check_button);t.addWidget(self.resume_button);t.addWidget(self.discard_button);self.resume_button.hide();self.discard_button.hide();self.pages.addWidget(result)
        self.error=label('',12,'#b7283b',wrap=True,name='transfer-error');box.addWidget(self.error);box.addWidget(button(tr('閉じる'),self.close))
        owner.controller.reply.connect(self.receive);owner.controller.changed.connect(self.changed);self.finished.connect(self.detach)
        self.polls=0;self.poll_timer=QTimer(self);self.poll_timer.setSingleShot(True);self.poll_timer.timeout.connect(self.poll_status)
        if status:self.pages.setCurrentIndex(2);self.request('transfer_status')
    def detach(self,*args):
        self.active=False;self.poll_timer.stop()
        for signal,slot in ((self.owner.controller.reply,self.receive),(self.owner.controller.changed,self.changed)):
            try:signal.disconnect(slot)
            except (RuntimeError,TypeError):pass
    def changed(self,raw):
        value=json.loads(raw)
        if value['environment']!=self.environment or (value.get('wallet') or {}).get('account')!=self.account:self.close();return
        busy=value.get('foreground_busy',value['busy']) or bool(value.get('retry'));self.quote_button.setEnabled(not busy);self.submit_button.setEnabled(not busy and self.review is not None);self.check_button.setEnabled(not busy);self.resume_button.setEnabled(not busy);self.discard_button.setEnabled(not busy)
    def request(self,action,**data):
        if not self.active:return
        self.error.clear();self.owner.call(action,flow_id=self.flow_id,**data)
    def poll_status(self):
        if not self.active or self.owner.controller.busy() or self.owner.controller.retry:
            if self.active:self.poll_timer.start(2000)
            return
        self.polls+=1;self.request('transfer_status')
    def quote(self):self.request('transfer_quote',to=self.destination.text(),amount=self.amount.text())
    def submit(self):
        if self.review:
            self.pages.setCurrentIndex(2);self.result.setPlainText('送信・確認中です。応答が途切れても、新しい送信を作らず状態を確認してください。');self.request('transfer_submit',review=dict(self.review))
    def receive(self,raw):
        value=json.loads(raw);kind=value['kind']
        if value.get('context',{}).get('flow_id')!=self.flow_id:return
        if kind=='error':
            self.error.setText(value['code']+': '+value.get('message_ja','')+('\n送信の結果は未確認です。状態を確認してください。' if value.get('operation') in ('transfer_submit','transfer_resume') else ''))
            if value.get('operation') in ('transfer_submit','transfer_resume','transfer_status') and self.polls<15:self.poll_timer.start(2000)
            return
        data=value.get('value')
        if kind=='transfer_quote':
            self.review=dict(data);self.polls=0
            self.review_text.setPlainText(('エイリアス：@'+data['alias']+'\n' if data['alias'] else '')+'送信先：'+data['to']+'\n\n金額：'+model.format_amount(data['amount'],data['decimals'])+' NEECO\n手数料（確認時点）：'+model.format_amount(data['fee'],data['decimals'])+' NEECO\n合計（確認時点）：'+model.format_amount(data['total'],data['decimals'])+' NEECO\n\n上限：同じ相手へ1日100,000 NEECO（使用済み分はCoreが判定）')
            self.pages.setCurrentIndex(1);return
        if kind not in ('transfer_submit','transfer_status','transfer_resume','transfer_discard'):return
        self.pages.setCurrentIndex(2);state=(data or {}).get('state','NONE')
        self.result.setPlainText(STATES.get(state,'未確定の送信はありません。')+('\n\n処理ID：'+data['request_id']+('\n送信時のエイリアス：'+data['to_alias'] if data.get('to_alias') else '')+'\n送信先：'+data['to']+'\n金額：'+model.format_amount(data['amount'],data.get('decimals',0))+' NEECO'+('\n手数料（送信時確認額）：'+model.format_amount(data['fee'],data.get('decimals',0))+' NEECO' if data.get('fee') is not None else '') if data and data.get('request_id') else '')+('\n確定高さ：'+str(data['height']) if data and data.get('height') else ''))
        self.resume_button.setVisible(state=='NOT_FOUND');self.discard_button.setVisible(state=='EXPIRED_UNUSED' and not data.get('discarded'))
        self.poll_timer.stop()
        if state in ('PREPARED','DECIDED','UNCONFIRMED') and self.polls<15:
            self.poll_timer.start(2000)
        if state=='COMMITTED' or (data or {}).get('discarded'):self.owner.call('auto_refresh')
