"""Retain page widgets during polling; change values without resetting the view."""
import json
from PySide6.QtWidgets import QWidget,QLabel,QPushButton
from . import model
from .widgets import Amount,DrawerCard,TONES
from .account_state import view,external_accounts,wallet_module
from .language import tr

class RefreshView:
 def foreground_busy(self):return self.state.get('foreground_busy',self.state['busy'])
 def _text(self,widget,text):
  if widget is not None and widget.text()!=text:widget.setText(text)
 def _enabled(self,widget,value):
  if widget is not None and widget.isEnabled()!=bool(value):widget.setEnabled(bool(value))
 def _visible(self,widget,value):
  if widget is not None and widget.isHidden()==bool(value):widget.setVisible(bool(value))
 def render_nee(self):
  state=self.state;wallet=state['wallet']
  key=(state['environment'],wallet['account'] if wallet else None,state['settings']['language'],json.dumps(state.get('games') or [],sort_keys=True,ensure_ascii=False))
  if getattr(self,'_nee_structure',None)!=key or self.scrollers['nee'].widget() is None:
   self.build_nee();self._nee_structure=key
  self.update_nee_values()
 def connection_heading(self,key,presentation):
  from .gui import timestamp
  widget=self.scrollers[key].widget().findChild(QLabel,key+'-connection')
  if widget is None:return
  at=presentation['data'].get('at');text=presentation['status']
  text=tr(text)+(tr(' · 最終取得 {0}',timestamp(at)) if at and text!='鍵未設定' else '')
  self._text(widget,text);style='background:transparent;font-size:13px;color:'+presentation['color']+';'
  if widget.styleSheet()!=style:widget.setStyleSheet(style)
 def drawer_caption(self,tier,profile,account,pending):
  if not account:return tr('アカウント登録の確定待ち' if pending else '所持数は未取得')
  return tr(TONES[tier][0])+' · '+tr('自動' if profile['card_style']=='auto' else '選択中')
 def update_nee_values(self):
  from .gui import information_age,timestamp
  state=self.state;env=state['environment'];wallet=state['wallet'];profile=state['settings']['networks'][env]
  data=state.get('data') or {};account=data.get('account');status=data.get('status',{});error=state.get('error') or {};page=self.scrollers['nee'].widget()
  info=(status.get('code','')+tr(' / 確定位置 {0} / ',status.get('height','—'))+information_age(data.get('at'))+(tr(' / 通信を確認できません。前回取得値を表示中') if error.get('environment')==env else '')) if data else tr(' / 未取得').lstrip()
  if not profile['url']:info+=tr(' / 接続先は自動取得します。')
  presentation=view(state,'nee');self.connection_heading('nee',presentation)
  self._text(page.findChild(QLabel,'nee-network-state'),info)
  refresh=page.findChild(QPushButton,'nee-refresh')
  self._text(refresh,tr('接続・確認中…') if self.foreground_busy() else tr('再接続待機中') if state.get('retry') else tr('接続・更新'))
  self._visible(page.findChild(QWidget,'nee-retry-row'),state.get('retry'))
  if not wallet:return
  from .game_catalogue import SYNC_NOTICE,catalogue_notice
  notice=catalogue_notice(state)
  indicator=page.findChild(QLabel,'game-catalogue-status')
  if indicator is not None and notice:
   style = ('color:#b00020;font-size:39px;font-weight:600;' if notice == SYNC_NOTICE
            else 'color:#705409;font-size:13px;font-weight:400;') + 'background:transparent;'
   if indicator.styleSheet() != style:
    indicator.setStyleSheet(style)
  self._text(indicator,tr(notice) if notice else '')
  self._visible(indicator,bool(notice))
  self._visible(page.findChild(QLabel,'game-catalogue-empty'),not notice)
  tier=self.eligible_tone();card=page.findChild(DrawerCard,'drawer-card');quantity=page.findChild(Amount,'nee-quantity');ink=TONES[tier][4]
  if card.tier!=tier:
   old_ink=TONES[card.tier][4];card.tier=tier;card.setProperty('tier',tier)
   for child in card.findChildren(QWidget):
    style=child.styleSheet()
    if old_ink in style:child.setStyleSheet(style.replace(old_ink,ink))
   quantity.ink=ink;quantity.fit_value();card.update()
  quantity.set_value(presentation['balance'] or (model.format_amount(account['balance'],account['decimals'],2) if account else tr('残高確認中')))
  previous=tr('前回取得値: {0} {1} / {2}',model.format_amount(account['balance'],account['decimals']),'NEECO',timestamp(data.get('at'))) if presentation['balance']=='OFFLINE' and account else ''
  self._text(page.findChild(QLabel,'nee-previous'),previous)
  self._text(page.findChild(QLabel,'drawer-name'),profile['name'])
  caption=self.drawer_caption(tier,profile,account,data.get('pending'))
  self._text(page.findChild(QLabel,'nee-card-caption'),caption)
  self._enabled(page.findChild(QPushButton,'nee-send'),bool(account) and presentation['online'] and not self.foreground_busy() and not state.get('retry'))
  self._enabled(page.findChild(QPushButton,'nee-colors'),bool(account))
  self._visible(page.findChild(QPushButton,'nee-transfer-pending'),state.get('transfer_pending_local') or (data.get('transfer') and data['transfer'].get('state')!='COMMITTED'))
 def render_external(self,key):
  profile=self.state['settings']['external'][key]
  structure=(profile['address'],profile['rpc'],self.state['settings']['language'],tuple(external_accounts(key,profile)),self.state.get('key_status',{}).get(key,False),wallet_module(key).path().exists())
  previous=getattr(self,'_external_structure',{})
  if previous.get(key)!=structure or self.scrollers[key].widget() is None:
   self.build_external(key);previous[key]=structure;self._external_structure=previous
  from .gui import information_age,timestamp
  page=self.scrollers[key].widget();data=self.state['external'].get(key)
  presentation=view(self.state,key);self.connection_heading(key,presentation)
  from .external_safety import warning
  safety=warning(self.state,key)
  for name in (key+'-compat-warning',key+'-native-compat-warning'):
   w=page.findChild(QLabel,name);self._text(w,safety);self._visible(w,bool(safety))
  self._enabled(page.findChild(QPushButton,key+'-shop'),bool(self.state['environment']=='production' and self.state.get('wallet') and profile['address'] and not self.foreground_busy()))
  for name in (key+'-send',key+'-native-send'):self._enabled(page.findChild(QPushButton,name),presentation['online'] and not safety and not self.foreground_busy())
  for name in (key+'-receive',key+'-native-receive'):self._enabled(page.findChild(QPushButton,name),bool(profile['address']) and not safety)
  if safety and self.sheet is not None and self.sheet.property('receive-chain')==key:self.close_sheet()
  page.findChild(Amount,key+'-quantity').set_value(presentation['balance'] or (data['quantity'] if data else tr('残高確認中')))
  page.findChild(Amount,key+'-native').set_value(presentation['balance'] or (data['native'] if data else tr('残高確認中')))
  for kind,symbol,field in (('quantity','NTT' if key=='polygon' else 'NEET',key+'-previous'),('native','POL' if key=='polygon' else 'SOL',key+'-native-previous')):
   text=tr('前回取得値: {0} {1} / {2}',data[kind],symbol,timestamp(data['at'])) if presentation['balance']=='OFFLINE' and data else ''
   self._text(page.findChild(QLabel,field),text)
  self._text(page.findChild(QLabel,key+'-fetched'),tr('最終取得 {0} / ブロック・スロット {1}',timestamp(data['at']),data['height']) if data else tr('所持数は未取得です。'))
  self._text(page.findChild(QLabel,key+'-age'),information_age(data['at']) if data else '')
  from .external_ui import ExternalHistory
  history=page.findChild(ExternalHistory,key+'-history')
  if history:history.present(self.state.get('external_history',{}).get(key),key in self.state.get('history_busy',[]))

