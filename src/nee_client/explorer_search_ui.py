"""Ten-row pages backed by thirty-row immutable search batches."""
import json,time,uuid,math
from PySide6.QtCore import QDate,QDateTime,QTime,QTimer
from PySide6.QtWidgets import QComboBox,QDateEdit
from .widgets import label,row,MUTED
from .search_cache import SearchCache
from nee_core.protocol import CoreError

class SearchMixin:
 def install_search(self,box):
  self.searching=False;self.search_cache=None;self.search_page=0;self.search_loading=False;self.search_flow='';self.search_wanted=None
  self.lookup_type=QComboBox();self.lookup_type.setObjectName('search-kind')
  for text,value in [('高さ','height'),('ブロックハッシュ','hash'),('処理ID','request'),('公開アドレスの送受信','address')]:self.lookup_type.addItem(text,value)
  self.height.setValidator(None);self.height.setMaxLength(96);self.lookup_type.currentIndexChanged.connect(self.search_kind_changed)
  box.addWidget(row(self.lookup_type,self.height,self.search))
  self.base_date=QDateEdit(QDate.currentDate());self.base_date.setCalendarPopup(True);self.base_date.setDisplayFormat('yyyy-MM-dd');self.base_date.setObjectName('search-base-date')
  self.search_days=QComboBox();self.search_days.setObjectName('search-days')
  for days in (10,30,60,90):self.search_days.addItem(str(days)+'日前まで',days)
  self.date_controls=row(label('基準日',12),self.base_date,self.search_days,None);box.addWidget(self.date_controls);self.search_info=label('',12,MUTED,wrap=True,name='search-range-status');box.addWidget(self.search_info)
  self.search_kind_changed();self.search_clock=QTimer(self);self.search_clock.timeout.connect(self.search_countdown);self.search_clock.start(250);self.search_countdown()
 def search_kind_changed(self):
  is_address=self.lookup_type.currentData()=='address';self.date_controls.setVisible(is_address);self.height.setPlaceholderText('省略しない公開アドレス' if is_address else {'height':'高さ（0以上）','hash':'ブロックハッシュ（64桁）','request':'処理ID'}[self.lookup_type.currentData()])
 def countdown_key(self):return self.environment+':'+self.owner.controller.settings['networks'][self.environment].get('chain_id','')
 def search_countdown(self):
  until=getattr(self.owner.controller,'explorer_search_until',{}).get(self.countdown_key(),0);left=max(0,math.ceil(until-time.monotonic()));self.search.setText('検索（'+str(left)+'s）' if left else '検索')
  state=self.owner.controller.snapshot();self.search.setEnabled(not left and not state.get('foreground_busy',state['busy']) and not state.get('retry') and not self.search_loading)
 def start_search(self):
  self.search_countdown()
  if not self.search.isEnabled():return
  spec={'kind':self.lookup_type.currentData(),'value':self.height.text().strip(),'from_ts':0,'to_ts':2**63-1}
  if not spec['value']:self.error.setText('検索する値を入力してください。');return
  if spec['kind']=='height' and not spec['value'].isdigit():self.error.setText('高さは0以上の整数で指定してください。');return
  if spec['kind']=='address':
   date=self.base_date.date();start=date.addDays(-self.search_days.currentData());end=date.addDays(1)
   spec['from_ts']=QDateTime(start,QTime(0,0)).toSecsSinceEpoch();spec['to_ts']=QDateTime(end,QTime(0,0)).toSecsSinceEpoch()-1
   if spec['from_ts']<0:self.error.setText('1970年以降の日付を指定してください。');return
  c=self.owner.controller
  if not hasattr(c,'explorer_search_until'):c.explorer_search_until={}
  c.explorer_search_until[self.countdown_key()]=time.monotonic()+60
  profile=c.settings['networks'][self.environment];scope=self.countdown_key()+':'+profile.get('core_public_key','')+':'+profile.get('url','')
  self.search_cache=SearchCache(scope,spec);self.searching=True;self.search_flow=uuid.uuid4().hex;self.search_page=0;self.search_wanted=None;self.search_info.setText('検索しています…');self.error.clear();self.fetch_batch(first=True);self.search_countdown()
 def fetch_batch(self,first=False):
  if self.search_loading:return
  info=self.search_cache.info
  if not first and not info.get('next_before'):return
  self.search_loading=True;self.command('blocks_search',**self.search_cache.spec,snapshot_height=info.get('snapshot_height',-1),before=0 if first else info['next_before'],limit=30,search_flow=self.search_flow)
 def receive_search(self,value):
  if value.get('context',{}).get('search_flow')!=self.search_flow:return
  if value['kind']=='error':
   self.search_loading=False;self.search_wanted=None;self.error.setText(value['code']+': '+value.get('message_ja',''));self.search_countdown();return
  data=value['value'];self.search_loading=False
  try:
   spec=self.search_cache.spec
   if data.get('query')!=spec or data.get('chain_id')!=self.owner.controller.settings['networks'][self.environment]['chain_id']:raise CoreError('WRONG_CHAIN')
   previous=self.search_cache.info
   if previous and data['snapshot_height']!=previous['snapshot_height']:raise CoreError('INVALID_CURSOR')
   self.search_cache.add(data)
  except (CoreError,KeyError,TypeError) as e:
   if getattr(e,'code','')=='SEARCH_CACHE_LIMIT':self.search_cache.info['next_before']=0
   self.error.setText(getattr(e,'code','SEARCH_INVALID'));self.search_state(False);return
  page=self.search_wanted if self.search_wanted is not None else self.search_page;self.search_wanted=None;self.show_search_page(min(page,len(self.search_cache.pages)-1))
 def show_search_page(self,index):
  self.search_page=index;info=self.search_cache.info;page=self.search_cache.page(index)
  self.receive(json.dumps({'kind':'blocks','environment':self.environment,'value':{**info,'items':page}},ensure_ascii=False))
  text='検索結果 '+str(index+1)+'ページ目 / 取得済み '+str(len(self.search_cache.pages))+'ページ / 検索開始時の確定高さ '+str(info['snapshot_height'])
  if self.search_cache.spec['kind']=='address':
   import datetime
   stamp=lambda n:datetime.datetime.fromtimestamp(n).strftime('%Y-%m-%d')
   text+='\n対象期間 '+stamp(self.search_cache.spec['from_ts'])+' ～ '+stamp(self.search_cache.spec['to_ts'])
  if info.get('retained_from_time'):
   import datetime
   text+='\n保持開始 '+datetime.datetime.fromtimestamp(info['retained_from_time']).strftime('%Y-%m-%d %H:%M')+' / 高さ '+str(info['retained_from_height'])
  if info.get('note'):text+='\n'+info['note']
  elif not page:text+='\n確認できた範囲に該当するブロックはありません。'
  if self.search_cache.error:text+='\n'+self.search_cache.error
  self.search_info.setText(text);self.search_state(False)
  if index==len(self.search_cache.pages)-1 and (index+1)%3==0:self.fetch_batch()
 def search_state(self,busy):
  if not self.searching:return
  count=len(self.search_cache.pages);self.prev.setEnabled(self.search_page>0)
  self.next.setEnabled(self.search_page+1<count or bool(self.search_cache.info.get('next_before')))
  self.search_countdown()
 def next_search_page(self):
  target=self.search_page+1
  if target<len(self.search_cache.pages):self.show_search_page(target)
  elif self.search_cache.info.get('next_before'):
   self.search_wanted=target;self.search_info.setText('続きのページを確認しています…');self.fetch_batch()
 def previous_search_page(self):
  if self.search_page>0:self.show_search_page(self.search_page-1)
 def reset_search(self):
  self.searching=False;self.search_flow='';self.search_loading=False;self.search_cache=None;self.search_info.clear();self.search_countdown()
