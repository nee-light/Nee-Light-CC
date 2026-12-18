"""External history rows and a responsive rendering of the original Sepia art."""
from PySide6.QtCore import Qt,QSize
from PySide6.QtGui import QPixmap,QPainter,QRegion,QBitmap,QFontMetrics
from PySide6.QtWidgets import QWidget,QVBoxLayout,QSizePolicy,QLabel,QHBoxLayout
from .widgets import label,button,row,column,line,MUTED

class SepiaArt(QWidget):
 def __init__(self,path,parent=None):
  super().__init__(parent);self.setObjectName('sepia-art');source=QPixmap(str(path))
  bounds=QRegion(QBitmap.fromImage(source.toImage().createAlphaMask())).boundingRect() if not source.isNull() else source.rect()
  self.pixmap=source.copy(bounds);self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed);self.setMinimumWidth(20);self.setFixedHeight(170)
 def sizeHint(self):return QSize(300,170)
 def resizeEvent(self,event):
  if not self.pixmap.isNull():
   height=max(70,round(self.width()*.8*self.pixmap.height()/self.pixmap.width()))
   if self.height()!=height:self.setFixedHeight(height)
  super().resizeEvent(event)
 def paintEvent(self,event):
  if self.pixmap.isNull():return
  painter=QPainter(self);painter.setRenderHint(QPainter.SmoothPixmapTransform);size=self.pixmap.size().scaled(QSize(round(self.width()*.8),self.height()),Qt.KeepAspectRatio)
  painter.drawPixmap((self.width()-size.width())//2,(self.height()-size.height())//2,self.pixmap.scaled(size,Qt.KeepAspectRatio,Qt.SmoothTransformation))

class ExternalHistory(QWidget):
 def __init__(self,owner,chain):
  super().__init__();self.owner=owner;self.chain=chain;self.item_signature=None;self.setObjectName(chain+'-history');self.box=QVBoxLayout(self);self.box.setContentsMargins(0,0,0,0);self.box.setSpacing(9)
  self.message=label('',12,MUTED,wrap=True);self.message.setMinimumHeight(40);self.box.addWidget(self.message)
  self.rows=QWidget();self.rows_box=QVBoxLayout(self.rows);self.rows_box.setContentsMargins(0,0,0,0);self.rows_box.setSpacing(9);self.box.addWidget(self.rows)
 def present(self,record,busy=False):
  import json
  from .gui import timestamp
  record=record or {};status=record.get('status','unfetched');items=record.get('items',[]);messages=[]
  if record.get('address'):messages.append('対象アドレス '+record['address'])
  if record.get('at'):messages.append('履歴の最終取得 '+timestamp(record['at']))
  if busy or status=='checking':messages.append('履歴を確認しています…')
  if status=='error':messages.append('履歴を取得できませんでした。'+('保存済みの履歴を表示しています。' if items else 'しばらく待つか、エクスプローラーで確認してください。'))
  elif status=='unfetched' and not busy:messages.append('履歴は未取得です。')
  scope=record.get('scope',{})
  oldest=scope.get('from_time')
  if type(oldest) is int:
   import time
   date=time.strftime('%Y-%m-%d %H:%M',time.localtime(oldest))
   messages.append('直近の '+date+' までの範囲を表示しています。続きはエクスプローラーで確認できます。')
   if not scope.get('contiguous',False):messages.append('一部に未確認の区間があります。')
  elif items:messages.append('保存済みの履歴を表示しています。検索範囲を確認中です。')
  if record.get('note'):messages.append(record['note'])
  elif not items and not busy and status not in ('checking','error','unfetched'):messages.append('確認済みの範囲に対象の履歴はありません。')
  storage=record.get('storage',{});metrics=record.get('metrics',{})
  if storage:messages.append('履歴保存: '+str(storage['records'])+'件 / '+format(storage['bytes']/1024,'.1f')+' KB / 日別 '+str(storage['day_files'])+'ファイル')
  if metrics:messages.append('今回の履歴確認: RPC '+str(metrics['rpc_calls'])+'回 / 受信 '+format(metrics['response_bytes']/1024,'.1f')+' KB / '+format(metrics['elapsed_ms']/1000,'.1f')+'秒')
  if record.get('code'):messages.append('履歴: '+str(record['code']))
  text='\n'.join(messages)
  if self.message.text()!=text:self.message.setText(text)
  signature=json.dumps(items[:10],sort_keys=True,ensure_ascii=False)
  if signature==self.item_signature:return
  self.item_signature=signature
  while self.rows_box.count():
   item=self.rows_box.takeAt(0)
   if item.widget():item.widget().deleteLater()
  for item in items[:10]:
   self.rows_box.addWidget(line());icon=QLabel();icon.setFixedSize(44,44);icon.setObjectName('history-icon-'+item['asset'].lower());pixmap=QPixmap(str(self.owner.root/'assets/history/external'/(item['asset'].lower()+'.png')));icon.setPixmap(pixmap.scaled(42,42,Qt.KeepAspectRatio,Qt.SmoothTransformation));icon.setAccessibleName(item['asset'])
   direction={'in':'相手 ⇒ 自分  受取','out':'自分 ⇒ 相手  送信','self':'自分 ⇒ 自分'}[item['direction']]
   # Format only the displayed string. Keep the stored amount and integer zeros intact.
   amount=item['amount']
   shown=amount.rstrip('0').rstrip('.') if '.' in amount else amount
   summary=label(direction+'   '+shown+' '+item['asset'],13,bold=True,name='history-amount')
   if shown!=amount:summary.setToolTip(amount+' '+item['asset'])
   content,b=column(spacing=3);b.addWidget(summary);b.addWidget(label(timestamp(item['time']),11,MUTED))
   other=item['from'] if item['direction']=='in' else item['to'];short=other if len(other)<29 else other[:15]+'…'+other[-10:];address=label('相手: '+short,11,MUTED);address.setToolTip(other);b.addWidget(address)
   actions=HistoryActions(button('自分のアドレスをコピー' if item['direction']=='self' else '相手のアドレスをコピー',lambda _,a=other:self.owner.call('copy',text=a),name='history-copy-address'),button('取引詳細 ↗',lambda _,v=item:self.owner.call('external_open',url=('https://polygonscan.com/tx/' if self.chain=='polygon' else 'https://solscan.io/tx/')+v['txid']),name='history-open-tx'))
   b.addWidget(actions);self.rows_box.addWidget(row(icon,(content,1)))

class HistoryActions(QWidget):
 def __init__(self,copy_button,detail_button):
  super().__init__();self.buttons=(copy_button,detail_button);self.minimums=tuple(b.sizeHint().width() for b in self.buttons);box=QHBoxLayout(self);box.setContentsMargins(0,0,0,0);box.setSpacing(10)
  for b in self.buttons:box.addWidget(b)
  box.addStretch()
  for b,minimum in zip(self.buttons,self.minimums):b.setFixedWidth(max(minimum,200))
 def resizeEvent(self,event):
  for b,minimum in zip(self.buttons,self.minimums):b.setFixedWidth(max(minimum,QFontMetrics(b.font()).horizontalAdvance(b.text())+36,round(self.width()*.25)))
  super().resizeEvent(event)
