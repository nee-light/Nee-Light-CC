"""Alias/resource forms: plain text, explicit review, durable result recovery."""
import json,uuid
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QDialog,QVBoxLayout,QWidget,QStackedWidget,QLineEdit,QComboBox,QPlainTextEdit
from .widgets import label,button,row,STYLE,MUTED,Art
from . import model
from .shared_assets import history_art_path
from .transfer_ui import STATES
from .language import tr

class ManagerDialog(QDialog):
 def __init__(self,owner,mode='alias'):
  super().__init__(owner);self.owner=owner;self.mode=mode;self.flow_id=uuid.uuid4().hex;self.environment=owner.controller.environment;self.account=owner.controller.wallet.account;self.review=None;self.active=True;self.polls=0
  self.setWindowTitle('エイリアスの管理' if mode=='alias' else 'リソーステキストを書き込み');self.setWindowIcon(owner.windowIcon());self.setWindowModality(Qt.WindowModal);self.setAttribute(Qt.WA_DeleteOnClose,True);self.setStyleSheet(STYLE);self.resize(660,740)
  box=QVBoxLayout(self);box.setContentsMargins(26,24,26,24);box.setSpacing(12);box.addWidget(label(self.windowTitle(),24));box.addWidget(label(tr('テストネット') if self.environment=='test' else tr('メインネットワーク'),12,MUTED));self.pages=QStackedWidget();box.addWidget(self.pages,1)
  compose=QWidget();c=QVBoxLayout(compose);c.setContentsMargins(0,0,0,0)
  explanation=('エイリアスを設定すると送信先としてパブリックアドレスの代わりに使用することができます。\nまた、パブリックアドレスが表示される際にエイリアスが表示されるので分かり易くなります。\n一度設定すると、10分間は変更できません。' if mode=='alias' else 'ブロックにテキストを書きこみます。\nこの情報は公開されます。\n60秒につき１回できます。')
  art=Art(history_art_path(owner.root,'09_fee_paid' if mode=='alias' else '10_record'),155);art.setFixedWidth(150);art.setObjectName('manager-intro-art')
  c.addWidget(row((label(explanation,13,wrap=True,name='manager-intro'),1),art))
  self.live_fee=label('現在の手数料を確認しています…',12,MUTED,wrap=True,name='manager-live-fee');c.addWidget(self.live_fee)
  if mode=='resource':
   self.daily_fee=label('当日の書き込み回数を確認しています…',12,MUTED,wrap=True,name='resource-daily-count');c.addWidget(self.daily_fee)
   self.tier_fee=label('1日・同じアカウント単位（日本時間0時にリセット）\n1〜99回目：管理者設定の基本料金\n100〜120回目：1 NEECO / 121〜141回目：2.1 NEECO\n142〜162回目：12.1 NEECO / 163〜209回目：21 NEECO\n210回目以降：50.21 NEECO',12,MUTED,wrap=True,name='resource-fee-tiers');c.addWidget(self.tier_fee)
  self.wait_label=label('',12,MUTED,wrap=True,name='manager-wait');c.addWidget(self.wait_label);self.limit_deadline=0;self.alias_count=0;self.loaded_limits=False
  if mode=='alias':
   self.operation=QComboBox();self.operation.setObjectName('alias-operation')
   for title,value in [('新しく登録','alias.register'),('名前を変更','alias.update'),('登録を解除','alias.release')]:self.operation.addItem(title,value)
   c.addWidget(self.operation);c.addWidget(label('現在のエイリアス',12));self.current=QComboBox();self.current.setObjectName('alias-current');c.addWidget(self.current)
   c.addWidget(label('登録する名前',12));self.name=QLineEdit();self.name.setMaxLength(32);self.name.setPlaceholderText('例：Alice_01');self.name.setObjectName('alias-name');c.addWidget(self.name)
   c.addWidget(label('5〜32文字。先頭は半角英字、続きは半角英数字・_・-。大文字と小文字は同名扱いです。2xで始まる名前、bankを含む名前は使えません。',12,MUTED,wrap=True))
   self.notice=label('',12,'#ad3b4c',wrap=True);c.addWidget(self.notice);self.operation.currentIndexChanged.connect(self.alias_mode)
  else:
   c.addWidget(label('本文（公開テキスト）',13));self.text=QPlainTextEdit();self.text.setObjectName('resource-compose');c.addWidget(self.text,1);self.bytes_label=label('0 / 4096 bytes',12,MUTED);self.bytes_label.setObjectName('resource-byte-count');c.addWidget(self.bytes_label)
   c.addWidget(label('日本語・改行・絵文字を使用できます。UTF-8で4096バイトまで。公開で記録され、他の利用者にも読めます。書き込んだ文章を命令として実行することはありません。',12,MUTED,wrap=True));self.text.textChanged.connect(self.byte_count)
  c.addStretch();self.quote_button=button('内容と手数料を確認',self.quote,True,'manager-quote');c.addWidget(self.quote_button);self.pages.addWidget(compose)
  page=QWidget();r=QVBoxLayout(page);r.setContentsMargins(0,0,0,0);r.addWidget(label('署名前の最終確認',20));self.preview=QPlainTextEdit();self.preview.setReadOnly(True);self.preview.setObjectName('manager-review');r.addWidget(self.preview)
  self.submit_button=button('この内容で署名して送信',self.submit,True,'manager-submit');r.addWidget(self.submit_button);r.addWidget(button('入力へ戻る',lambda:self.pages.setCurrentIndex(0)));self.pages.addWidget(page)
  page=QWidget();r=QVBoxLayout(page);r.setContentsMargins(0,0,0,0);self.result=QPlainTextEdit();self.result.setReadOnly(True);self.result.setObjectName('manager-result');r.addWidget(self.result)
  self.check_button=button('未確定の処理・結果を確認',lambda:self.request('manager_status'),name='manager-check');r.addWidget(self.check_button)
  self.resume_button=button('同じ署名済みの処理を再送',lambda:self.request('manager_resume'),name='manager-resume');r.addWidget(self.resume_button);self.resume_button.hide()
  self.discard_button=button('期限切れの未確定記録を解除',lambda:self.request('manager_discard'),name='manager-discard');r.addWidget(self.discard_button);self.discard_button.hide();self.pages.addWidget(page)
  self.other_button=button('先に未確定の処理を確認',self.open_other,name='manager-open-other');r.addWidget(self.other_button);self.other_button.hide()
  self.error=label('',12,'#ad3b4c',wrap=True,name='manager-error');box.addWidget(self.error);self.previous=button('未確定の処理・前回結果',lambda:self.request('manager_status'));box.addWidget(row(self.previous,None,button(tr('閉じる'),self.close)))
  self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self.poll);owner.controller.reply.connect(self.receive);owner.controller.changed.connect(self.changed);self.finished.connect(self.detach)
  if mode=='alias':self.alias_mode()
  else:self.byte_count()
  QTimer.singleShot(0,lambda:self.request('manager_aliases'))
  self.limit_timer=QTimer(self);self.limit_timer.timeout.connect(self.tick_limits);self.limit_timer.start(1000)
  self.fee_timer=QTimer(self);self.fee_timer.setInterval(30000);self.fee_timer.timeout.connect(self.refresh_fee);self.fee_timer.start()
  QTimer.singleShot(0,self.check_pending)
 def resource_text(self):
  return self.text.toPlainText()
 def check_pending(self):
  if not self.active:return
  session=self.owner.controller.session(self.environment)
  if session.info and session.command_path.exists():
   self.pages.setCurrentIndex(2);self.request('manager_status')
 def open_other(self):
  mode='resource' if self.mode=='alias' else 'alias';self.close();self.owner.open_manager_action(mode)
 def detach(self,*args):
  self.active=False;self.timer.stop();self.limit_timer.stop();self.fee_timer.stop()
  for signal,slot in ((self.owner.controller.reply,self.receive),(self.owner.controller.changed,self.changed)):
   try:signal.disconnect(slot)
   except (RuntimeError,TypeError):pass
 def request(self,action,**params):
  if self.active:self.error.clear();self.owner.call(action,flow_id=self.flow_id,manager_mode=self.mode,**params)
 def refresh_fee(self):
  if self.active and self.mode=='resource' and not self.owner.controller.foreground_busy() and not self.owner.controller.retry:self.request('manager_aliases')
 def alias_mode(self):
  kind=self.operation.currentData();self.current.setEnabled(kind!='alias.register');self.name.setEnabled(kind!='alias.release')
  self.notice.setText('変更・解除が確定すると、元の名前はほかの人が取得できるようになります。公開アドレス・残高・成績は変わりません。' if kind!='alias.register' else '1アカウントにつき1件です。登録済みの場合は「名前を変更」または「登録を解除」を選んでください。')
  self.tick_limits()
 def tick_limits(self):
  import time
  remaining=max(0,int(self.limit_deadline-time.monotonic()+.999))
  waiting=remaining and not (self.mode=='alias' and self.operation.currentData()=='alias.release')
  self.wait_label.setText(('次の設定まで '+str(remaining)+'秒' if waiting else '')+(' / 登録数: '+str(self.alias_count)+' / 1'+('（残す名前を確認し、不要な登録を解除してください）' if self.alias_count>1 else '') if self.mode=='alias' and self.loaded_limits else ''))
  if hasattr(self,'quote_button'):
   valid=self.loaded_limits and not waiting and not self.owner.controller.foreground_busy()
   if self.mode=='resource' and hasattr(self,'fee_quote'):
    quote=self.fee_quote
    if quote['timestamp']+max(0,time.monotonic()-self.fee_received)>=quote['resets_at']:
     valid=False;self.live_fee.setText('日付が変わりました。現在の手数料を確認しています…')
     if not getattr(self,'fee_reset_pending',False):self.fee_reset_pending=True;QTimer.singleShot(0,self.refresh_fee)
   if self.mode=='alias':valid=valid and not (self.operation.currentData()=='alias.register' and self.alias_count>0)
   else:
    try:valid=valid and 0<len(self.resource_text().encode('utf-8'))<=4096
    except UnicodeError:valid=False
   self.quote_button.setEnabled(bool(valid))
 def byte_count(self):
  try:count=len(self.resource_text().encode('utf-8'));valid=0<count<=4096
  except UnicodeError:count=4097;valid=False
  self.bytes_label.setText(str(count)+' / 4096 bytes');self.bytes_label.setStyleSheet('color:'+('#657b9d' if valid else '#ad3b4c')+';');self.tick_limits()
 def changed(self,raw):
  state=json.loads(raw)
  if state['environment']!=self.environment or (state.get('wallet') or {}).get('account')!=self.account:self.close();return
  busy=state.get('foreground_busy',state['busy']) or bool(state.get('retry'))
  for b in (self.quote_button,self.check_button,self.resume_button,self.discard_button):b.setEnabled(not busy)
  self.submit_button.setEnabled(not busy and self.review is not None)
  if self.mode=='resource':self.byte_count()
  self.tick_limits()
 def quote(self):
  if self.mode=='resource':self.request('manager_quote',kind='resource.write',data={},text=self.resource_text())
  else:
   kind=self.operation.currentData();data={'alias':self.name.text() if kind=='alias.register' else self.current.currentData() or ''}
   if kind=='alias.update':data['new_alias']=self.name.text()
   self.request('manager_quote',kind=kind,data=data)
 def submit(self):
  if self.review:self.pages.setCurrentIndex(2);self.result.setPlainText('送信・確認中です。応答が途切れた場合は、同じ処理IDの状態を確認してください。');self.request('manager_submit',review=self.review)
 def poll(self):
  if self.active and self.polls<20:
   self.polls+=1
   if self.owner.controller.busy() or self.owner.controller.retry:self.timer.start(2000)
   else:self.request('manager_status')
 def receive(self,raw):
  value=json.loads(raw)
  if value.get('context',{}).get('flow_id')!=self.flow_id:return
  kind=value['kind'];data=value.get('value')
  if kind=='error':self.error.setText(value['code']+': '+value.get('message_ja',''));return
  if kind=='manager_aliases':
   import time
   self.fee_reset_pending=False;self.loaded_limits=True;self.alias_count=len(data['aliases']);self.limit_deadline=time.monotonic()+data.get('write_limits',{}).get(self.mode,{}).get('remaining_seconds',0)
   if self.mode=='alias':
    self.current.clear()
    for alias in data['aliases']:self.current.addItem(alias['display'],alias['key'])
    if self.alias_count and self.operation.currentData()=='alias.register':self.operation.setCurrentIndex(1)
    self.live_fee.setText('登録・名前変更は0.21 NEECO、登録解除は無料です。')
   else:
    self.live_fee.setText('現在の手数料は '+model.format_fee(data['resource_fee'],data['decimals'])+' NEECOです。')
    quote=data['resource_fee_quote'];self.fee_quote=quote;self.fee_received=time.monotonic()
    self.daily_fee.setText('本日の確定済み書き込み：'+str(quote['successful_writes'])+'回 / 次は'+str(quote['next_ordinal'])+'回目（'+quote['day']+'・日本時間）')
    self.tier_fee.setText(self.tier_fee.text().split('\n基本料金（1〜99回目）')[0]+'\n基本料金（1〜99回目）：'+model.format_fee(quote['basic_fee'],data['decimals'])+' NEECO')
   self.tick_limits()
  elif kind=='manager_quote':
   self.review=json.loads(json.dumps(data));text='処理：'+data['kind']+'\nアドレス：'+data['actor']+'\nチェーン：'+data['chain_id']+'\n手数料：'+model.format_amount(data['fee'],data['decimals'])+' NEECO\n合計：'+model.format_amount(data['fee'],data['decimals'])+' NEECO\n' 
   if data['resource']:text+='\n公開テキスト\n'+data['resource']['payload']
   else:
    text+='\n'+('\n'.join(k+'：'+v for k,v in data['data'].items()))
    if data['kind']!='alias.register':text+='\n\n変更・解除後の旧名は、ほかの人が取得できます。'
   self.preview.setPlainText(text);self.pages.setCurrentIndex(1)
  elif kind in ('manager_submit','manager_status','manager_resume','manager_discard'):
   self.pages.setCurrentIndex(2);state=(data or {}).get('state','NONE');self.other_button.setVisible(state=='OTHER_PENDING');self.result.setPlainText(('別の画面の処理が未確定です。先にその処理を確認してください。' if state=='OTHER_PENDING' else STATES.get(state,'未確定の処理はありません。'))+('\n処理：'+data['operation']+'\n処理ID：'+data['request_id'] if data else '')+('\n確定高さ：'+str(data['height']) if data and data.get('height') else ''))
   self.resume_button.setVisible(state=='NOT_FOUND');self.discard_button.setVisible(state=='EXPIRED_UNUSED' and not data.get('discarded'));self.timer.stop()
   if state in ('PREPARED','DECIDED','UNCONFIRMED'):self.timer.start(2000)
   if state=='COMMITTED':
    self.review=None;self.owner.call('auto_refresh')
    if self.mode=='resource':QTimer.singleShot(0,self.refresh_fee)
