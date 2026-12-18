"""External-chain compose/review/result. Password never leaves the local worker."""
import json,uuid
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QDialog,QVBoxLayout,QWidget,QStackedWidget,QLineEdit,QPlainTextEdit,QCheckBox
from .widgets import label,button,row,STYLE,MUTED
from . import model
from .language import tr

class ExternalSendDialog(QDialog):
 def __init__(self,owner,chain,asset):
  super().__init__(owner);self.owner=owner;self.chain=chain;self.asset=asset;self.profile=dict(owner.controller.settings['external'][chain]);self.txid='';self.flow_id=uuid.uuid4().hex;self.review=None;self.active=True;self.fee_ok=False;self.polls=0
  self.setWindowTitle(asset+'を送信');self.setWindowIcon(owner.windowIcon());self.setWindowModality(Qt.WindowModal);self.setAttribute(Qt.WA_DeleteOnClose,True);self.setStyleSheet(STYLE);self.resize(660,740)
  box=QVBoxLayout(self);box.setContentsMargins(26,24,26,24);box.setSpacing(12);box.addWidget(label(asset+'を送信',24));box.addWidget(label(('Polygon' if chain=='polygon' else 'Solana')+' / メインネットワーク',13,MUTED));box.addWidget(label('送信元：'+self.profile['address'],12,MUTED,wrap=True))
  self.pages=QStackedWidget();box.addWidget(self.pages,1);page=QWidget();c=QVBoxLayout(page);c.setContentsMargins(0,0,0,0)
  c.addWidget(label('送信先の公開アドレス',13));self.to=QLineEdit();self.to.setMaxLength(96);self.to.setObjectName('external-send-to');c.addWidget(self.to);c.addWidget(label('数量（'+asset+'）',13));self.amount=QLineEdit();self.amount.setMaxLength(116);self.amount.setObjectName('external-send-amount');self.max_button=button('MAX',self.maximum,name='external-send-max');self.max_button.setFixedWidth(72);c.addWidget(row((self.amount,1),self.max_button));self.max_request=None;self.max_note=label('',12,MUTED,wrap=True);c.addWidget(self.max_note);self.to.textChanged.connect(self.invalidate_max);self.amount.textChanged.connect(self.invalidate_max)
  self.fee_label=label('ネットワーク手数料用の残高を確認しています…',12,MUTED,wrap=True);c.addWidget(self.fee_label);c.addWidget(button('手数料用の残高を再確認',lambda:self.request('external_fee_check'),name='external-fee-check'));c.addStretch();self.quote_button=button('送信先・数量・費用を確認',self.quote,True,'external-send-quote');self.quote_button.setEnabled(False);c.addWidget(self.quote_button);self.pages.addWidget(page)
  page=QWidget();r=QVBoxLayout(page);r.setContentsMargins(0,0,0,0);self.preview=QPlainTextEdit();self.preview.setReadOnly(True);self.preview.setObjectName('external-send-review');r.addWidget(self.preview)
  self.notice_check=QCheckBox('宛先の注意事項を確認しました');self.notice_check.setObjectName('external-recipient-confirm');r.addWidget(self.notice_check);self.notice_check.toggled.connect(lambda:self.changed(json.dumps(owner.controller.snapshot())))
  r.addWidget(label('端末に保管した鍵を今回の署名に使用します。シード・秘密鍵・保管パスワードはネットワークへ送信しません。',12,MUTED,wrap=True));self.password=QLineEdit();self.password.setEchoMode(QLineEdit.Password);self.password.setPlaceholderText('鍵の保管パスワード');self.password.setObjectName('external-sign-password');r.addWidget(self.password);self.password.textChanged.connect(lambda:self.changed(json.dumps(owner.controller.snapshot())))
  self.submit_button=button('この内容で署名して送信',self.submit,True,'external-send-submit');self.submit_button.setEnabled(False);r.addWidget(self.submit_button);r.addWidget(button('入力へ戻る',lambda:self.pages.setCurrentIndex(0)));self.pages.addWidget(page)
  page=QWidget();r=QVBoxLayout(page);r.setContentsMargins(0,0,0,0);self.result=QPlainTextEdit();self.result.setReadOnly(True);self.result.setObjectName('external-send-result');r.addWidget(self.result);self.copy_tx=button('取引IDをコピー',lambda:self.owner.call('copy',text=self.txid),name='external-copy-txid');r.addWidget(self.copy_tx);self.copy_tx.hide()
  self.check_button=button('状態を確認',lambda:self.request('external_status'),name='external-send-status');r.addWidget(self.check_button);self.resume_button=button('同じ署名済みデータを再送',lambda:self.request('external_resume'),name='external-send-resume');self.resume_button.hide();r.addWidget(self.resume_button);r.addWidget(button('新しい送信の入力へ',self.new_input));self.pages.addWidget(page)
  self.error=label('',12,'#ad3b4c',wrap=True,name='external-send-error');box.addWidget(self.error);box.addWidget(row(button('未確定の送信・前回結果',lambda:self.request('external_status')),None,button(tr('閉じる'),self.close)))
  self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self.poll);owner.controller.reply.connect(self.receive);owner.controller.changed.connect(self.changed);self.finished.connect(self.detach);QTimer.singleShot(0,lambda:self.request('external_fee_check'))
 def detach(self,*args):
  self.active=False;self.timer.stop();self.password.clear();self.review=None
  for signal,slot in ((self.owner.controller.reply,self.receive),(self.owner.controller.changed,self.changed)):
   try:signal.disconnect(slot)
   except (RuntimeError,TypeError):pass
 def request(self,action,**params):
  if self.active:self.error.clear();self.owner.call(action,chain=self.chain,flow_id=self.flow_id,**params)
 def changed(self,raw):
  state=json.loads(raw);profile=state['settings']['external'][self.chain]
  if profile['address']!=self.profile['address'] or profile['rpc']!=self.profile['rpc']:self.close();return
  busy=state.get('foreground_busy',state['busy']) or bool(state.get('retry'))
  from .external_safety import warning
  safety=warning(state,self.chain)
  if safety:self.error.setText(safety)
  self.max_button.setEnabled(not busy and not safety and self.fee_ok and bool(self.to.text().strip()));self.quote_button.setEnabled(not busy and not safety and self.fee_ok);self.check_button.setEnabled(not busy);self.resume_button.setEnabled(not busy and not safety)
  accepted=self.review is not None and (not self.review.get('notice') or self.notice_check.isChecked()) and bool(self.password.text())
  self.submit_button.setEnabled(not busy and not safety and accepted)
 def new_input(self):self.polls=0;self.review=None;self.password.clear();self.pages.setCurrentIndex(0);self.request('external_fee_check')
 def invalidate_max(self,*args):
  self.max_request=None;self.max_note.clear();self.review=None;self.changed(json.dumps(self.owner.controller.snapshot()))
 def maximum(self):
  self.max_request=uuid.uuid4().hex;self.request('external_max',asset=self.asset,to=self.to.text(),max_request=self.max_request,original_amount=self.amount.text())
 def quote(self):self.polls=0;self.request('external_quote',asset=self.asset,to=self.to.text(),amount=self.amount.text())
 def submit(self):
  if not self.review:return
  password=self.password.text();self.password.clear();self.pages.setCurrentIndex(2);self.result.setPlainText('署名・送信・結果確認中です。通信が途切れても新しい送信を作らず、この処理の状態を確認してください。');self.request('external_submit',review=self.review,password=password);password=None
 def poll(self):
  if self.active and self.polls<30:
   self.polls+=1
   if self.owner.controller.busy() or self.owner.controller.retry:self.timer.start(2000)
   else:self.request('external_status')
 def receive(self,raw):
  value=json.loads(raw)
  if value.get('context',{}).get('flow_id')!=self.flow_id:return
  context=value.get('context',{})
  if value.get('kind')=='external_max' and (context.get('max_request')!=self.max_request or context.get('to')!=self.to.text() or context.get('original_amount')!=self.amount.text()):return
  kind=value['kind'];data=value.get('value');base='POL' if self.chain=='polygon' else 'SOL'
  if kind=='error':
   code=value['code'];text='ネットワーク手数料用の'+base+'が不足しています。残高をご確認ください。' if code=='EXTERNAL_FEE_INSUFFICIENT' else model.message(code)
   self.error.setText(code+': '+text)
   if value.get('operation')=='external_fee_check':self.fee_ok=False;self.fee_label.setText(text)
   if value.get('operation') in ('external_submit','external_resume','external_status'):
    self.check_button.setEnabled(True)
    if code=='EXTERNAL_RPC_FAILED' and self.polls<30:self.timer.start(2000)
    if value.get('operation')!='external_status':self.result.setPlainText('送信結果は未確認です。状態の確認を続けます。')
   return
  self.error.clear()
  if kind=='external_fee_check':
   if data.get('pending'):self.pages.setCurrentIndex(2);self.request('external_status');return
   self.fee_ok=True;self.fee_label.setText('手数料用残高：'+model.format_amount(data['balance'],18 if self.chain=='polygon' else 9)+' '+base);self.changed(json.dumps(self.owner.controller.snapshot()))
  elif kind=='external_max':
   self.amount.setText(data['amount']);self.max_note.setText(data['notice']);self.review=None
  elif kind=='external_quote':
   self.review=json.loads(json.dumps(data));self.notice_check.setVisible(bool(data['notice']));self.notice_check.setChecked(False);self.password.clear();self.preview.setPlainText('ネットワーク：'+('Polygon' if self.chain=='polygon' else 'Solana')+' メインネットワーク\n送信元：'+data['address']+'\n送信先：'+data['to']+'\n\n数量：'+data['amount']+' '+data['asset']+'\n'+('最大ネットワーク手数料：' if self.chain=='polygon' else 'ネットワーク手数料：')+model.format_amount(data['fee'],18 if self.chain=='polygon' else 9)+' '+base+'\n口座作成の預託額：'+model.format_amount(data['rent'],18 if self.chain=='polygon' else 9)+' '+base+('\n\n'+data['notice'] if data['notice'] else '')+'\n\n確定した送信は取り消せません。');self.pages.setCurrentIndex(1);self.changed(json.dumps(self.owner.controller.snapshot()))
  elif kind in ('external_submit','external_status','external_resume'):
   self.pages.setCurrentIndex(2);state=(data or {}).get('state','NONE');self.txid=(data or {}).get('txid','');self.copy_tx.setVisible(bool(self.txid));messages={'SHOP_PENDING':tr('購買所で入金を確認中です。再送金せず、購買所で「状態を確認」を押してください。'),'SHOP_CLOSED':tr('注文取消'),'COMMITTED':'送信が確定しました。','FAILED':'取引は失敗しました。ネットワーク手数料が消費されている場合があります。','CONFIRMING':'ネットワークで受付済みです。確定を待っています。','UNCONFIRMED':'結果は未確認です。状態を確認してください。新しい署名は作成していません。','EXPIRED_UNCONFIRMED':'署名した処理の有効期間が過ぎていますが、結果を確認できません。エクスプローラーでも確認してください。'}
   self.result.setPlainText(messages.get(state,'未確定の送信はありません。')+('\n\n送信先：'+data['to']+'\n数量：'+data['amount']+' '+data['asset']+'\n取引ID：'+data['txid'] if data else ''));self.resume_button.setVisible(state=='UNCONFIRMED');self.timer.stop()
   if data and data.get('rpc_warning'):
    detail=data.get('diagnostic',{});self.error.setText(('自動確認を終了しました。取引IDは保持しています。「状態を確認」で再確認できます。' if self.polls>=30 else '送信後の状態を取得できません。取引IDを保持し、自動で状態確認を続けます。')+'\n'+str(detail.get('phase','status'))+' / '+str(detail.get('method',''))+' / HTTP '+str(detail.get('http_status','-'))+(' / RPC '+str(detail['rpc_code']) if 'rpc_code' in detail else ''))
   if state in ('CONFIRMING','UNCONFIRMED') and self.polls<30:self.timer.start(2000)
   if state in ('COMMITTED','FAILED'):self.review=None;self.owner.call('external_refresh',chain=self.chain)
