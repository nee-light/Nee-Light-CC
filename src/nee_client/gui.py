"""Native PySide6 Client. HTML is a design reference, never a runtime dependency."""
import json
import os
import sys
import time
import math
from pathlib import Path
from PySide6.QtCore import Qt,QTimer,Signal,QLockFile
from PySide6.QtGui import QIcon,QAction,QFont,QIntValidator
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QVBoxLayout,QHBoxLayout,QGridLayout,
 QFrame,QScrollArea,QTabBar,QStackedWidget,QMenuBar,QComboBox,QCheckBox,QLineEdit,QPlainTextEdit,
 QRadioButton,QButtonGroup,QMessageBox,QFileDialog,QDialog,QPushButton,QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView)
from . import VERSION,BUILD,VERSION_LABEL,model
from .shared_assets import art_path,history_art_path
from .controller import Controller
from .refresh_view import RefreshView
from .widgets import safe_tooltip
from .widgets import (STYLE,NAVY,MUTED,TONES,label,button,row,column,panel,line,badge,Art,DrawerCard,Amount,Sheet,tab_icon,DrawerSection,GameGrid,GameArt,TransactionArt,ExternalCard)
from .seed_input import SeedInput
from .receive_widgets import ReceiveQR,YellowN,Reception
from .game_window import GameWindow
from .game_dates import GameDates
from .game_languages import CardVersions, LanguageStrip
from .history import HistoryDialog, HistoryIcon, display as history_display
from .window_style import NativeCaption
from .transfer_ui import TransferDialog
from .notification_widget import NotificationTicker
from .language import set_language, tr


def timestamp(value):return time.strftime('%Y/%m/%d %H:%M:%S',time.localtime(value)) if value else tr('未取得')
def network_name(env):return tr('テストネット' if env=='test' else 'メインネットワーク')
def information_age(at):
 if not at:return tr('未取得')
 seconds=max(0,int(time.time()-at))
 return tr('たった今の情報です') if seconds<10 else tr('{0}秒前の情報です',seconds) if seconds<60 else tr('{0}分前の情報です',seconds//60)

def short_address(value):return value[:10]+'…'+value[-6:] if len(value)>24 else value

from .explorer_search_ui import SearchMixin

class Explorer(SearchMixin,QDialog):
 def __init__(self,owner):
  super().__init__(owner);self.owner=owner;self.environment=owner.controller.environment;self.data=None;self.before=0;self.previous=[]
  self.setAttribute(Qt.WA_DeleteOnClose,True);self.setWindowModality(Qt.WindowModal);self.setWindowIcon(owner.windowIcon());self.setWindowTitle('Nee Light Chain Explorer — '+network_name(self.environment));self.resize(1040,710)
  box=QVBoxLayout(self);box.setContentsMargins(24,20,24,20);box.setSpacing(12)
  box.addWidget(row(label(tr('エクスプローラー'),24),None,badge(network_name(self.environment))))
  self.info=label(owner.controller.settings['networks'][self.environment]['chain_id'] or '接続先を自動取得します',12,MUTED,wrap=True);box.addWidget(self.info)
  self.height=QLineEdit();self.height.setPlaceholderText('高さ（0以上）');self.height.setObjectName('block-search-height');self.height.setValidator(QIntValidator(0,2147483647));self.search=button('検索',self.search_height,name='block-search');self.install_search(box)
  self.table=QTableWidget(0,4);self.table.setObjectName('explorer-blocks');self.table.setHorizontalHeaderLabels(['高さ','記録時刻','ハッシュ / リソーステキスト','検証']);self.table.setEditTriggers(QAbstractItemView.NoEditTriggers);self.table.setSelectionBehavior(QAbstractItemView.SelectRows);self.table.setSelectionMode(QAbstractItemView.SingleSelection);self.table.verticalHeader().hide();self.table.setAlternatingRowColors(True);self.table.setWordWrap(False);self.table.setShowGrid(False)
  self.table.setStyleSheet('QTableWidget{background:white;alternate-background-color:#f6f8fb;border:1px solid #d7e1ef;border-radius:7px;}QTableWidget::item{padding:6px;border-bottom:1px solid #e7edf4;}QTableWidget::item:selected{background:#fff0ae;color:#18243c;}QHeaderView::section{background:#eaf0f7;padding:10px;border:0;color:#657b9d;}')
  self.table.horizontalHeader().setSectionResizeMode(2,QHeaderView.Stretch);self.table.setColumnWidth(0,76);self.table.setColumnWidth(1,164);self.table.setColumnWidth(3,140);self.table.cellDoubleClicked.connect(lambda r,c:self.open_row(r));box.addWidget(self.table,1)
  self.prev=button('前の10件',self.go_previous,name='blocks-previous');self.next=button('次の10件',self.go_next,name='blocks-next');self.refresh=button(tr('更新'),self.reload,name='blocks-refresh');self.open=button('選択して開く',lambda:self.open_row(self.table.currentRow()),True,'block-open-selected')
  box.addWidget(row(self.prev,self.next,None,self.open,self.refresh));self.error=label('',12,'#ad3b4c',wrap=True);box.addWidget(self.error);box.addWidget(label('ダブルクリックでも詳細を開けます。リソースがある行だけ2段表示します。',11,MUTED))
  owner.controller.reply.connect(self.receive);owner.controller.changed.connect(self.state_changed);self.finished.connect(self.detach);self.show();QTimer.singleShot(0,self.fetch)
 def detach(self,*_):
  for signal,slot in ((self.owner.controller.reply,self.receive),(self.owner.controller.changed,self.state_changed)):
   try:signal.disconnect(slot)
   except RuntimeError:pass
 def command(self,action,**data):
  if self.owner.controller.environment==self.environment:self.owner.call(action,**data)
 def fetch(self):self.command('blocks',before=self.before)
 def reload(self):self.reset_search();self.before=0;self.previous=[];self.fetch()
 def go_next(self):
  if self.searching:self.next_search_page();return
  if self.data and self.data.get('next_before'):self.previous.append(self.before);self.before=self.data['next_before'];self.fetch()
 def go_previous(self):
  if self.searching:self.previous_search_page();return
  self.before=self.previous.pop() if self.previous else 0;self.fetch()
 def search_height(self):self.start_search()
 def open_row(self,index):
  if self.data and 0<=index<len(self.data['items']):self.command('block',height=self.data['items'][index]['height'])
 def state_changed(self,raw):
  state=json.loads(raw);busy=state.get('foreground_busy',state['busy']) or bool(state.get('retry'));self.search.setEnabled(not busy);self.refresh.setEnabled(not busy);self.prev.setEnabled(bool(self.previous) and not busy);self.next.setEnabled(bool(self.data and self.data.get('next_before')) and not busy);self.open.setEnabled(bool(self.data and self.data['items']) and not busy);self.search_state(busy)
 @staticmethod
 def resource(block):
  value=block.get('resource_text');resource=block.get('resource')
  if value is None and isinstance(resource,dict):value=resource.get('text')
  return value if isinstance(value,str) and len(value)<=65536 else None
 def receive(self,raw):
  value=json.loads(raw);kind=value['kind']
  if value.get('environment')!=self.environment:return
  if kind=='blocks_search' or (kind=='error' and value.get('operation')=='blocks_search'):self.receive_search(value);return
  if kind=='error':self.error.setText(value['code']+': '+tr(value['message_ja']));return
  if kind=='blocks':
   self.data=value['value'];self.table.setRowCount(len(self.data['items']))
   for n,block in enumerate(self.data['items']):
    resource=self.resource(block);summary=block['hash'][:24]+'…'+(' / @'+block['to_alias'] if block.get('to_alias') else '')
    if resource is not None:summary=((history_display(block)['game']+' / ') if history_display(block)['game'] else '')+history_display(block)['title']+' / '+summary+'\n'+resource.replace('\n',' ').replace('\r',' ')[:72]+('…' if len(resource)>72 else '')
    values=('',timestamp(block.get('timestamp')),summary,'Genesis照合' if block['height']==0 else 'Core署名検証済み')
    for col,text in enumerate(values):
     item=QTableWidgetItem(text);self.table.setItem(n,col,item);
     if col==2 and (resource is not None or block.get('app_id')):item.setIcon(QIcon(str(history_art_path(self.owner.root,history_display(block)['art']))))
     item.setToolTip(safe_tooltip(block['verification'] if col==3 else str(text)))
    self.table.setRowHeight(n,58 if resource is not None else 38)
    # Preserve the historical object name for native accessibility / keyboard automation.
    open_height=button(str(block['height']),lambda _,b=block:self.command('block',height=b['height']),name='block-'+str(block['height']));open_height.setStyleSheet('padding:2px;border:0;background:transparent;');self.table.setCellWidget(n,0,open_height)
   if self.table.rowCount():self.table.selectRow(0)
   self.error.clear();self.info.setText(value['value'].get('chain_id',self.owner.controller.settings['networks'][self.environment]['chain_id']));self.state_changed(json.dumps(self.owner.controller.snapshot()))
  elif kind=='block':
   block=value['value'];dialog=Sheet(self,'ブロック '+str(block['height']),'BLOCK DETAIL',780)
   dialog.add_text('記録時刻：'+timestamp(block.get('timestamp')))
   for title,key in (('ブロックハッシュ','hash'),('前のハッシュ','previous_hash'),('状態ハッシュ','state_hash'),('取得元','source'),('検証','verification')):
    dialog.box.addWidget(label(title,11,MUTED));dialog.box.addWidget(label(block.get(key) or 'なし',13,wrap=True,name='block-'+key))
   from .explorer_detail import add_movements
   add_movements(dialog,block,(self.owner.state.get('wallet') or {}).get('account'))
   dialog.box.addWidget(label('処理内容',16,bold=True));resource=self.resource(block)
   if resource is not None or block.get('app_id'):
    display=history_display(block);dialog.box.addWidget(row(HistoryIcon(self.owner.root,display['art'],128),label(display['title'],17,wrap=True)))
    if display['game']:dialog.add_text(display['game'])
   if resource is not None:
    text=QPlainTextEdit(resource);text.setReadOnly(True);text.setObjectName('block-resource-full');text.setMinimumHeight(190);dialog.box.addWidget(text);dialog.add_text('取得できたリソースの全文です。文字を選択してコピーできます。')
   else:
    visibility=block.get('resource_visibility')
    dialog.add_text('この処理にはリソーステキスト本文がありません。' if visibility=='none' else '宛先限定の非公開テキストです。公開Explorerには表示しません。' if visibility=='recipients' else '公開リソース本文は未取得です。更新して再確認してください。' if visibility=='public' else '公開本文の有無はこの応答では確認できません。接続先の更新状況を確認してください。')
   if block.get('request_id'):dialog.add_text('処理ID：'+block['request_id'])
   dialog.add_text('公開リソース本文は誰でも参照する仕様です。本人の取引履歴・管理情報とは公開範囲が異なります。');dialog.box.addWidget(button(tr('閉じる'),dialog.close));dialog.finish_body();self.details=dialog

class Window(RefreshView,QMainWindow):
 ready=Signal()
 def __init__(self,root):
  super().__init__();self.root=Path(root);self.sheet=None;self.explorers=[];self.guard=None;self.backup_ready=False;self.pending_trust=False;self.seed_mode=None;self._update_wait=0;self.game_window=None;self._closing_game=False;self._history_loading=False;self.history_window=None;self.transfer_window=None;self.game_page=None;self.game_worker=None;self.restart_requested=False;self._exit_after_game=False
  self.my_records_window=None;self._closing_records=False
  self.game_repair_window=None;self._closing_repair=False
  self.setAttribute(Qt.WA_DeleteOnClose,True);self.setWindowTitle('Nee Light Chain — '+VERSION_LABEL+(' [テスト: '+model.TEST_PROFILE+']' if model.TEST_PROFILE else ''));self.setWindowIcon(QIcon(str(self.root/'assets/client.ico')));self.setStyleSheet(STYLE);self.resize(1180,930);self.setMinimumSize(900,680)
  self.controller=Controller(self);self.controller.changed.connect(self.state_changed);self.controller.reply.connect(self.receive);self.controller.close_requested.connect(self.close);self.controller.explorer_requested.connect(self.open_explorer);self.controller.update_requested.connect(self.update_from_zip)
  set_language(self.controller.settings['language'], self.root)
  self.state=self.controller.snapshot();self.initialized=False
  self.card_versions=CardVersions(self)
  self.game_sort_latest=False;self.game_dates=GameDates(self.root,self);self.game_dates.changed.connect(self.game_dates_changed)
  central,outer=column(spacing=0);self.central_stack=QStackedWidget();self.central_stack.addWidget(central);self.setCentralWidget(self.central_stack)
  self.native_caption=NativeCaption(self)
  self.menu=QMenuBar();self.menu.setNativeMenuBar(False);outer.addWidget(self.menu);self.build_menus()
  self.tabs=QTabBar();self.tabs.setObjectName('chain-tabs');self.tabs.setExpanding(False);self.tabs.setIconSize(tab_icon('P','#e9e2ff','#7450b4').actualSize(self.size()))
  for key,title,letter,bg,ink in (('polygon','Polygon','P','#e9e2ff','#7450b4'),('solana','Solana','S','#c9ebe4','#287a70'),('nee','Nee Light Chain','n','#ffdb49',NAVY)):
   index=self.tabs.addTab(tab_icon(letter,bg,ink),title);self.tabs.setTabData(index,key)
  outer.addWidget(self.tabs);self.pages=QStackedWidget();outer.addWidget(self.pages,1);self.scrollers={}
  for key in ('polygon','solana','nee'):
   sc=QScrollArea();sc.setWidgetResizable(True);sc.setObjectName(key+'-page');self.scrollers[key]=sc;self.pages.addWidget(sc)
  self.notification_ticker=NotificationTicker();outer.addWidget(self.notification_ticker)
  foot=row((label('',11,MUTED,name='client-status'),1),button(tr('状態をコピー'),self.copy_status,name='copy-status'));foot.layout().setContentsMargins(16,6,16,6);self.footer=foot.findChild(type(label()),'client-status');outer.addWidget(foot)
  selected=('polygon','solana','nee').index(self.state['settings']['active_tab']);self.tabs.setCurrentIndex(selected);self.pages.setCurrentIndex(selected);self.tabs.currentChanged.connect(self.change_tab)
  self.render();self.timer=QTimer(self);self.timer.timeout.connect(self.periodic);self.timer.start(30000);QTimer.singleShot(0,self.mark_ready)
  self.wait_timer=QTimer(self);self.wait_timer.timeout.connect(self.update_retry_display);self.wait_timer.start(1000)
  from .maintenance_ui import BackupPresenter
  self.backup_presenter=BackupPresenter(self)
 def mark_ready(self):
  self.initialized=True;self.ready.emit()
  if not self.controller.closing:
   self.startup_timer=QTimer(self);self.startup_timer.setSingleShot(True);self.startup_timer.timeout.connect(self.controller.after_settings);self.startup_timer.start(5000)
 def call(self,action,**data):self.controller.invoke(action,json.dumps(data,ensure_ascii=False))
 def periodic(self):
  if self.game_page:return
  if self.scrollers['nee'].widget().findChild(GameGrid):
   self.game_dates.refresh()
  if not self.controller.busy():self.controller.publish()
 def status(self,text):
  if self.footer.text()!=text:self.footer.setText(text)
 def copy_status(self):self.call('copy',text=json.dumps(self.controller.snapshot(),ensure_ascii=False,indent=2))
 def state_changed(self,raw):
  old_language=self.state['settings']['language']
  self.state=json.loads(raw)
  if self.state['settings']['language'] != old_language:
   set_language(self.state['settings']['language'], self.root);self.build_menus()
  if hasattr(self,'backup_presenter'):self.backup_presenter.tick()
  if not self.game_page:self.render()
 def change_tab(self,index):self.pages.setCurrentIndex(index);self.call('view_state',active_tab=self.tabs.tabData(index))
 def build_menus(self):
  self.menu.clear();lang=self.controller.settings['language'];names={'ja':('ファイル','設定','エクスプローラー','Language','ヘルプ'),'en':('File','Settings','Explorer','Language','Help'),'es':('Archivo','Configuración','Explorador','Language','Ayuda'),'ko':('파일','설정','탐색기','Language','도움말'),'zh':('文件','设置','浏览器','Language','帮助'),'ru':('Файл','Настройки','Обозреватель','Language','Справка')}[lang]
  menus=[self.menu.addMenu(n) for n in names]
  def add(menu,title,slot,name=''):
   a=QAction(title,self);a.setObjectName(name);a.triggered.connect(slot);menu.addAction(a);return a
  self.backup_action=add(menus[0],tr('Nee Light Chainのバックアップ'),self.backup_form,'menu-backup');menus[0].addSeparator();add(menus[0],tr('終了'),self.close)
  add(menus[1],'Polygon',lambda:self.external_settings('polygon'));add(menus[1],'Solana',lambda:self.external_settings('solana'));add(menus[1],'Nee Light Chain',self.settings_dialog,'menu-nee-settings')
  from .resource_settings import show_settings,t
  add(menus[1],t('外部ソフト連携','External apps'),lambda:show_settings(self),'menu-resource-link')
  add(menus[2],'Nee Light Chain',self.open_explorer,'menu-explorer')
  from .startup import RESET
  add(menus[3],RESET[lang],self.reconfigure_language,'menu-language-reset')
  add(menus[4],tr('Nee Light Chainのこと'),self.help_dialog,'menu-help')
  add(menus[4],tr('NEECOの利用上限'),self.limits_dialog,'menu-neeco-limits')
  add(menus[4],tr('NEECO手数料一覧'),self.fees_dialog,'menu-neeco-fees')
  add(menus[4],tr('ZIPファイルからバージョンアップ'),self.update_from_zip,'menu-update')
  add(menus[4],tr('ゲームデータの修復'),self.game_repair_dialog,'menu-game-repair')
  add(menus[4],tr('起動デバッグログ'),self.startup_log_dialog,'menu-startup-log')
  add(menus[4],tr('Clientについて'),self.about_dialog,'menu-about')
 def set_language(self,code):self.call('view_state',language=code)
 def reconfigure_language(self):
  from .startup import Startup
  if self.controller.foreground_busy():return self.information('再設定','処理が終了してから再設定してください。')
  dialog=Startup(self.root,self.controller.settings['language'],True,True,self)
  if dialog.exec()!=QDialog.DialogCode.Accepted:return
  try:
   settings=json.loads(json.dumps(self.controller.settings));settings['language']=dialog.language;settings['language_selected']=True
   model.save_settings(settings);self.controller.settings=settings;self.restart_requested=True;self.close()
  except Exception:self.restart_requested=False;self.information('再設定','言語設定を保存できませんでした。')
 def start_game(self,game):
  if self.game_page or getattr(self, '_opening_game', False) or self._closing_game:
   return
  self._opening_game=True
  try:
   return self._start_game_once(game)
  finally:
   self._opening_game=False
 def _start_game_once(self,game):
  from .game_catalogue import preview
  if preview((game or {}).get('app_id') or (game or {}).get('game_id'),self.controller.environment):
   from .blank_runtime import start_blank
   return start_blank(self,game)
  if self.controller.maintenance_state().get('game_start_blocked') and not (game or {}).get('_recover_only'):return self.information('計画バックアップ','開始1時間前のため、新規ゲームを開始できません。')
  if hasattr(self,'backup_presenter'):self.backup_presenter.announce_game()
  from .slot_ui import SlotPage as GamePage
  from .slot_worker import SlotWorker as GameSessionWorker
  if str((game or {}).get('app_id'))!='1':
   from .package_runtime import PackagePage as GamePage,PackageWorker as GameSessionWorker
  if self.game_page:return
  if self.game_window and getattr(self.game_window,'entry_worker',None) and self.game_window.entry_worker.isRunning():self.game_window.start();return
  game=dict(game or {})
  if not game.get('enabled',False):return self.information(tr('ゲーム'),'登録済みで有効なゲームを選択してください。')
  optional=str(game.get('app_id') or game.get('game_id'))!='1'
  from .game_packages import cleanup as cleanup_packages
  try:cleanup_packages()
  except (OSError,ValueError):pass
  package=None
  if optional:
   from .game_packages import Packages
   try:package=Packages(self.root,profile=self.controller.settings['networks'][self.controller.environment],environment=self.controller.environment).installed(str(game['app_id']))
   except Exception:
    if not game.get('_recover_only'):return self.information(tr('ゲーム'),tr('ゲームデータを確認してください。'))
   if not package and not game.get('_recover_only'):return self.information(tr('ゲーム'),tr('ゲームデータをダウンロードしてください。'))
  from .slot_menu import ask_sound
  window=self.game_window
  if not optional and not ask_sound(self):return
  if self._closing_game or self.game_window is not window or (window and window.closing):return
  try:self.controller.pause_for_game(recovery=bool(game.get('_recover_only')))
  except Exception:return self.information(tr('ゲーム'),tr('処理と未確定結果を確認してから開始してください。'))
  game=dict(game or {});game.setdefault('name','NEE Slots');game.setdefault('version','');game.setdefault('game_id','1')
  if self.game_window:self.game_window.accept()
  for dialog in list(self.explorers):dialog.close()
  for attr in ('history_window','transfer_window','manager_window','external_transfer_window','shop_window'):
   dialog=getattr(self,attr,None)
   if dialog:dialog.close()
  self.game_host,body=column(spacing=0);bar=QMenuBar();bar.setNativeMenuBar(False);body.addWidget(bar)
  menu=bar.addMenu(tr('ゲーム'));leave=QAction(tr('ゲームを閉じて戻る'),bar);leave.setObjectName('game-return');leave.triggered.connect(self.end_game);menu.addAction(leave)
  version=bar.addMenu('Version');info=version.addAction(tr(game['name'])+' — '+tr('ゲーム版を確認中'));info.setEnabled(False);self.game_version_action=info
  self.game_page=GamePage(self,game);body.addWidget(self.game_page,1);self.central_stack.addWidget(self.game_host);self.central_stack.setCurrentWidget(self.game_host)
  self.timer.stop();self.wait_timer.stop();self.game_watch=QTimer(self);self.game_watch.timeout.connect(self.game_page.age);self.game_watch.start(1000)
  env=self.controller.environment;profile=self.controller.settings['networks'][env]
  kwargs={'package':package,'root':self.root} if optional else {}
  self.game_worker=GameSessionWorker(env,profile,self.controller.wallet,str(game.get('app_id') or game['game_id']),self,**kwargs)
  self.game_worker.close_only=bool(game.get('_recover_only'))
  self.game_page.worker=self.game_worker
  from .slot_menu import install as install_slot_menu
  if not optional:install_slot_menu(self,bar,self.game_page)
  self.game_worker.state.connect(self.game_runtime_state);self.game_worker.finished.connect(self.game_worker_finished)
  from .diagnosis import event
  event('game_opened',game_id=str(game.get('app_id') or game['game_id']))
  self.game_worker.start()
 def game_runtime_state(self,value):
  if not self.game_page:return
  if value.get('state')=='active' and value.get('slots',{}).get('game_version'):
   self.game_page.game['version']=value['slots']['game_version'];self.game_version_action.setText(self.game_page.game.get('name','NEE Slots')+' '+value['slots']['game_version'])
  self.game_page.update_state(value)
  if value.get('state') in ('closing','closed','return_pending'):self._game_return_pending=True
 def end_game(self):
  if not self.game_page:return
  self._game_return_pending=True;self.game_page.begin_close()
  if self.game_worker and self.game_worker.isRunning():self.game_worker.stop.set();return
  if getattr(self.game_worker,'result_state',None)=='return_pending':
   if hasattr(self.game_page,'wait'):self.game_page.wait.show_state('pending')
   else:self.game_page.update_state({'state':'return_pending'});self.retry_game_return()
   return
  self.restore_wallet()
 def game_worker_finished(self):
  if not self.game_page:return
  state=getattr(self.game_worker,'result_state',None)
  if state=='closed':self.restore_wallet()
  elif state=='return_pending':self.game_page.update_state({'state':'return_pending'})
 def retry_game_return(self):
  if not self.game_page or self.game_worker and self.game_worker.isRunning():return
  from .slot_worker import SlotWorker
  aid=str(self.game_page.game.get('app_id') or '1');kwargs={}
  if aid=='9' and self.controller.environment in ('test','production') and self.game_page.package['ui'].get('api')=='nee-game-host-9':
   from .g09_worker import G09Worker
   if self.game_worker:self.game_worker.deleteLater()
   env=self.controller.environment
   self.game_worker=G09Worker(env,self.controller.settings['networks'][env],self.controller.wallet,self,
                             package_hash=self.game_page.package['hash'],close_only=True)
   self.game_page.worker=self.game_worker
   self.game_worker.state.connect(self.game_runtime_state);self.game_worker.finished.connect(self.game_worker_finished);self.game_worker.start()
   return
  if aid=='8' and self.controller.environment in ('test','production') and self.game_page.package['ui'].get('api')=='nee-game-host-8':
   from .g08_worker import G08Worker
   if self.game_worker:self.game_worker.deleteLater()
   env=self.controller.environment
   self.game_worker=G08Worker(env,self.controller.settings['networks'][env],self.controller.wallet,self,
                             package_hash=self.game_page.package['hash'],close_only=True)
   self.game_page.worker=self.game_worker
   self.game_worker.state.connect(self.game_runtime_state);self.game_worker.finished.connect(self.game_worker_finished);self.game_worker.start()
   return
  if aid=='7' and self.game_page.package['ui'].get('api')=='nee-game-host-7':
   from .norkanoid_worker import NorkanoidWorker
   if self.game_worker:self.game_worker.deleteLater()
   env=self.controller.environment
   self.game_worker=NorkanoidWorker(env,self.controller.settings['networks'][env],self.controller.wallet,self,
                                   package_hash=self.game_page.package['hash'],close_only=True)
   self.game_page.worker=self.game_worker
   self.game_worker.state.connect(self.game_runtime_state);self.game_worker.finished.connect(self.game_worker_finished);self.game_worker.start()
   return
  if aid=='6' and self.game_page.package['ui'].get('api')=='nee-game-host-6':
   from .quiz_worker import QuizWorker
   if self.game_worker:self.game_worker.deleteLater()
   env=self.controller.environment
   self.game_worker=QuizWorker(env,self.controller.settings['networks'][env],self.controller.wallet,self,
                               package_hash=self.game_page.package['hash'],close_only=True)
   self.game_page.worker=self.game_worker
   self.game_worker.state.connect(self.game_runtime_state);self.game_worker.finished.connect(self.game_worker_finished);self.game_worker.start()
   return
  if aid=='5' and self.game_page.package['ui'].get('api')=='nee-game-host-5':
   from .blackjack_worker import BlackjackWorker
   if self.game_worker:self.game_worker.deleteLater()
   env=self.controller.environment
   self.game_worker=BlackjackWorker(env,self.controller.settings['networks'][env],self.controller.wallet,self,
                                    package_hash=self.game_page.package['hash'],close_only=True)
   self.game_page.worker=self.game_worker
   self.game_worker.state.connect(self.game_runtime_state);self.game_worker.finished.connect(self.game_worker_finished);self.game_worker.start()
   return
  if aid=='4' and self.game_page.package['ui'].get('api')=='nee-game-host-4':
   from .story_worker import StoryWorker
   if self.game_worker:self.game_worker.deleteLater()
   env=self.controller.environment
   self.game_worker=StoryWorker(env,self.controller.settings['networks'][env],self.controller.wallet,self,close_only=True)
   self.game_page.worker=self.game_worker
   self.game_worker.state.connect(self.game_runtime_state);self.game_worker.finished.connect(self.game_worker_finished);self.game_worker.start()
   return
  if aid=='3':
   from .arcade_worker import ArcadeWorker
   if self.game_worker:self.game_worker.deleteLater()
   env=self.controller.environment
   self.game_worker=ArcadeWorker(env,self.controller.settings['networks'][env],self.controller.wallet,self,close_only=True)
   self.game_page.worker=self.game_worker
   self.game_worker.state.connect(self.game_runtime_state);self.game_worker.finished.connect(self.game_worker_finished);self.game_worker.start()
   return
  if aid!='1':
   if self.game_page.package and self.game_page.package['ui'].get('api')=='nee-game-host-2':
    from .native_worker import NativeWorker as SlotWorker
   else:
    from .package_runtime import PackageWorker as SlotWorker
   kwargs={'package':self.game_page.package,'root':self.root}
  if self.game_worker:self.game_worker.deleteLater()
  env=self.controller.environment;self.game_worker=SlotWorker(env,self.controller.settings['networks'][env],self.controller.wallet,aid,self,**kwargs);self.game_worker.close_only=True;self.game_page.worker=self.game_worker;self.game_page.begin_close()
  self.game_worker.state.connect(self.game_runtime_state);self.game_worker.finished.connect(self.game_worker_finished);self.game_worker.start()
 def restore_wallet(self):
  if not self.game_page or getattr(self,'_restoring_game',False):return
  self._restoring_game=True
  try:self._restore_wallet_once()
  finally:self._restoring_game=False
 def _restore_wallet_once(self):
  if hasattr(self.game_page,'stop_audio'):self.game_page.stop_audio()
  self._game_return_pending=False;self.game_watch.stop();self.game_watch.deleteLater()
  self.central_stack.setCurrentIndex(0);self.central_stack.removeWidget(self.game_host);self.game_host.deleteLater();self.game_page=None
  if self.game_worker:self.game_worker.deleteLater();self.game_worker=None
  self.timer.start();self.wait_timer.start();self.controller.resume_after_game();self.render()
  if self._exit_after_game:QTimer.singleShot(0,self.close)
 def replace_page(self,key,content):
  sc=self.scrollers[key];position=sc.verticalScrollBar().value();old=sc.takeWidget()
  if old:old.deleteLater()
  sc.setWidget(content);sc.verticalScrollBar().setValue(position)
 def render(self):
  self.render_nee();self.render_external('polygon');self.render_external('solana');self.backup_action.setEnabled(bool(self.state['wallet']))
  error=self.state.get('error')
  self.status((error['code']+': '+tr(error['message_ja'])+(' / '+tr('追跡ID {0}',error['trace_id']) if error.get('trace_id') else '')+(' / '+tr('要求版 {0}',error['required_version']) if error.get('required_version') else '')+(' / '+tr('自動再試行終了。接続・更新してください。') if error.get('retry_exhausted') else '')) if error else tr('状態を確認しています…') if self.foreground_busy() else VERSION_LABEL+' / NEECO: '+network_name(self.state['environment']))
  self.update_retry_display()
 def update_retry_display(self):
  if self.game_page:
   self.game_page.age();return
  self.update_cooldowns()
  self.notification_ticker.set_messages(self.controller.visible_notices(),self.controller.notice_failed.get(self.controller.environment,False) or time.monotonic()-self.controller.notice_at.get(self.controller.environment,0)>30,scope=self.controller.environment+':'+self.controller.settings['networks'][self.controller.environment].get('chain_id','')+':'+(self.state.get('wallet') or {}).get('account',''))
  value=self.state.get('retry')
  if value and hasattr(self,'retry_label'):
   seconds=max(0,math.ceil(value['at']-time.monotonic()))
   self.retry_label.setText(tr('再接続待機: {0}秒 / 自動再試行 {1}/4。最後に取得した情報を表示しています。',seconds,value['attempt']))
 def update_cooldowns(self):
  for key,env in (('nee',self.state['environment']),('polygon','polygon'),('solana','solana')):
   countdown=self.scrollers[key].findChild(type(label()),key+'-refresh-countdown');refresh=self.scrollers[key].findChild(QPushButton,key+'-refresh');remaining=self.manual_remaining(env)
   if countdown:countdown.setText(str(remaining)+'s' if remaining else '')
   if refresh:
    available=bool(self.state['wallet']) if key=='nee' else bool(self.state['settings']['external'][key]['address'])
    refresh.setEnabled(available and not self.foreground_busy() and not self.state.get('retry') and remaining==0)
 def page_heading(self,box,eyebrow,title,subtitle,actions):
  head,left=column(spacing=7);left.addWidget(label(eyebrow,10,MUTED));left.addWidget(label(title,26));left.addWidget(label(subtitle,13,MUTED,wrap=True,name=getattr(self,'_heading_key','page')+'-connection'));box.addWidget(row((head,1),actions));box.addSpacing(8)
 def asset(self,name):return art_path(self.root,name)
 def eligible_tone(self):
  account=(self.state.get('data') or {}).get('account')
  if not account:return 'unknown'
  eligible=[name for name,minimum in model.TONES if int(account['balance'])>=minimum*10**account['decimals']]
  selected=self.state['settings']['networks'][self.state['environment']]['card_style'];return selected if selected in eligible else eligible[-1]
 def address_row(self,key,address):
  w,box=column(spacing=9);box.addWidget(line());box.addWidget(label(tr('あなたのアドレス（パブリック）'),12,MUTED));field=QLineEdit(address);field.setReadOnly(True);field.setObjectName(key+'-address');box.addWidget(row(field,button(tr('コピー'),lambda:self.call('copy',text=address),name=key+'-copy',enabled=bool(address))));return w
 def build_nee(self):
  state=self.state;env=state['environment'];wallet=state['wallet'];profile=state['settings']['networks'][env];data=state.get('data') or {};account=data.get('account');page,box=column(margins=32,spacing=16);page.setObjectName('page');page.setStyleSheet('QWidget#page{background:#f2f5f8;}')
  self._heading_key='nee'
  self.page_heading(box,tr('NEECO / ACCOUNT / ドロワー'),'Nee Light Chain',tr('鍵未設定') if not wallet else tr('接続確認中'),button(tr('ドロワーの基本設定'),self.settings_dialog,name='nee-settings'))
  status=data.get('status',{});at=data.get('at');error=state.get('error') or {}
  stale=bool(error.get('environment')==env)
  info=(status.get('code','')+tr(' / 確定位置 {0} / ',status.get('height','—'))+information_age(at)+(tr(' / 通信を確認できません。前回取得値を表示中') if stale else '')) if data else tr(' / 未取得').lstrip()
  if not profile['url']:info+=tr(' / 接続先は自動取得します。')
  network_chip=badge(network_name(env),'#fff2c8' if env=='test' else '#f5f7fb',on_click=self.settings_dialog)
  network_chip.setObjectName('nee-network-settings')
  network_chip.setToolTip(tr('NEECOの表示ネットワーク'))
  box.addWidget(row(network_chip,(label(info,12,MUTED,wrap=True,name='nee-network-state'),1),button(tr('接続・確認中…') if self.foreground_busy() else tr('再接続待機中') if state.get('retry') else tr('接続・更新'),lambda:self.call('refresh'),True,'nee-refresh',bool(wallet) and not self.foreground_busy() and not state.get('retry') and self.manual_remaining(env)==0),label('',12,MUTED,name='nee-refresh-countdown')))
  self.retry_label=label('',12,'#a57323',wrap=True,name='nee-retry-state')
  retry_row=row((self.retry_label,1),button(tr('待機を中止'),lambda:self.call('retry_cancel'),name='retry-cancel'));retry_row.setObjectName('nee-retry-row');retry_row.setVisible(bool(state.get('retry')));box.addWidget(retry_row)
  if not wallet:
   empty,body=panel(36);body.addSpacing(30);body.addWidget(label(tr('鍵未設定'),23));body.addWidget(label(tr('新しく作成するか、既存のシードから読み込めます。端末の設定をリセットしても、チェーン上の所持数や履歴は消えません。'),13,MUTED,wrap=True));body.addWidget(row(button(tr('新規ドロワー作成'),lambda:self.start_drawer('new'),True,'nee-create'),button(tr('既存のシードから読み込み'),lambda:self.start_drawer('import'),name='nee-import'),None));body.addSpacing(30);box.addWidget(empty);box.addStretch();self.replace_page('nee',page);return
  left=DrawerSection();left.setObjectName("drawer-left-section");leftbox=QVBoxLayout(left);leftbox.setContentsMargins(0,0,0,0);leftbox.setSpacing(14);tier=self.eligible_tone();card=DrawerCard(tier);ink=TONES[tier][4]
  identity,ib=column(spacing=5);ib.addWidget(label(profile['name'],19,ink,name='drawer-name'));ib.addWidget(label(short_address(wallet['account']),12,ink));emblem=YellowN();card.box.addWidget(row(emblem,(identity,1)));card.box.addStretch()
  card.box.addWidget(label(tr('NEECO所持数'),12,ink));quantity=model.format_amount(account['balance'],account['decimals'],2) if account else None
  quantity_widget=Amount(quantity,'NEECO',self.quantity_dialog,'nee-quantity',ink);quantity_widget.setFixedHeight(64);card.box.addWidget(quantity_widget);card.box.addWidget(label('',12,MUTED,wrap=True,name='nee-previous'));card.box.addStretch()
  send=button(tr('送信'),self.transfer_dialog,True,'nee-send',bool(account) and not self.foreground_busy() and not state.get('retry'));card.box.addWidget(row(send,button(tr('受取'),lambda:self.receive_dialog('nee')),None))
  colors=button(tr('配色を選ぶ'),self.colors_dialog,name='nee-colors',enabled=bool(account));colors.setProperty('flatLink',True)
  caption=self.drawer_caption(tier,profile,account,data.get('pending'))
  card.box.addWidget(row(label(caption,11,ink,name='nee-card-caption'),None,colors));leftbox.addWidget(card);leftbox.addWidget(self.address_row('nee',wallet['account']))
  nav1=button(tr('◷  取引履歴\nあなたの利用の記録'),self.history_dialog,name='nee-history');nav2=button(tr('▤  エクスプローラーを開く\nブロックと確定署名を見る'),self.open_explorer,name='nee-explorer');leftbox.addWidget(row((nav1,1),(nav2,1)))
  pending_button=button(tr('未確定の処理を確認'),self.open_pending,name='nee-transfer-pending');pending_button.setVisible(bool(state.get('transfer_pending_local') or (data.get('transfer') and data['transfer'].get('state')!='COMMITTED')));leftbox.addWidget(pending_button)
  left.setMaximumWidth(590)
  tools,tb=panel(18);tools.setObjectName('drawer-manager-section');tools.setMinimumWidth(270);tb.setSpacing(9);tb.addWidget(label('YOUR DRAWER',10,MUTED));tb.addWidget(row(label(tr('復元の備え'),17),None,button(tr('バックアップ'),self.backup_form,name='nee-backup')));tb.addWidget(Reception(self.asset('reception-original'),self.manager_dialog),1);left.resized.connect(tools.setFixedHeight);tools.setFixedHeight(left.sizeHint().height())
  cards=row((left,17),(tools,10),spacing=18);cards.layout().setAlignment(tools,Qt.AlignTop);box.addWidget(cards);box.addSpacing(4);box.addWidget(line())
  from .game_catalogue import visible_games,banner
  games=visible_games(state);tiles=[]
  for game in games:
   g,gb=panel(14);g.setObjectName('game-tile');g.setProperty('appId',game['app_id']);g.setMinimumWidth(220);gb.setSpacing(10);gb.addWidget(GameArt(game['name'],path=banner(self.root,game['app_id'],'card')))
   from .game_display import limits
   gb.addWidget(label(tr(game['name']) if game else 'NEE Slots',18,wrap=True));gb.addWidget(label(limits(game),12,MUTED,wrap=True,name='game-limits'))
   if game:gb.addWidget(label(network_name(game['environment'])+' / '+game['chain_id'],11,MUTED,wrap=True))
   gb.addStretch();gb.addWidget(button(tr('OPEN！'),lambda _,v=game:self.game_dialog(v),primary=bool(game),name='game-details'))
   gb.addWidget(LanguageStrip(self.root,state['settings']['language'],game['app_id'],env,self.card_versions));tiles.append(g)
  title=label(self.game_center_name(),19,name='game-center-title')
  if tiles:
   self.card_versions.refresh(env)
   grid=GameGrid(tiles)
   self.sort_game_tiles(grid)
   box.addWidget(self.game_sort_heading(title,grid))
  else:
   box.addWidget(title)
  box.addWidget(label('',wrap=True,name='game-catalogue-status'))
  if tiles:
   box.addWidget(grid)
   self.game_dates.refresh()
  else:
   box.addWidget(label(tr('このチェーンで提供中のゲームはありません。'),13,MUTED,wrap=True,name='game-catalogue-empty'))
  box.addStretch();self.replace_page('nee',page)
 def game_sort_heading(self,title,grid):
  caption=label(tr('ソート：'),13)
  release=button(tr('リリース順'),name='game-sort-release')
  latest=button(tr('最新順'),name='game-sort-latest')
  controls=row(caption,release,latest,spacing=6)
  from .startup import language_label
  language=label(language_label(self.state['settings']['language']),13,'#51565e',name='game-current-language')
  records=button(tr('マイレコード'),self.my_records_dialog,name='game-my-records')
  heading=row(title,language,controls,None,records,spacing=0)
  title.ensurePolished()
  heading.layout().insertSpacing(1,title.fontMetrics().horizontalAdvance('　　'))
  heading.layout().insertSpacing(3,16)
  group=QButtonGroup(heading)
  for control in (release,latest):
   control.setCheckable(True)
   control.setStyleSheet('QPushButton:checked{background:#ffdb49;border-color:#dbba3d;}')
   group.addButton(control)
  def apply_sort(by_latest):
   self.game_sort_latest=by_latest
   self.sort_game_tiles(grid)
  release.clicked.connect(lambda:apply_sort(False))
  latest.clicked.connect(lambda:apply_sort(True))
  (latest if self.game_sort_latest else release).setChecked(True)
  return heading
 def sort_game_tiles(self,grid):
  from .game_catalogue import ordered_ids
  tiles={tile.property('appId'):tile for tile in grid.tiles}
  order=ordered_ids(tiles,self.game_dates.values,latest=self.game_sort_latest)
  grid.set_tiles([tiles[app_id] for app_id in order])
 def game_dates_changed(self):
  if self.game_window:
   self.game_window.set_game_dates()
  if self.game_sort_latest:
   grid=self.scrollers['nee'].widget().findChild(GameGrid)
   if grid:self.sort_game_tiles(grid)
 def game_center_name(self):return tr('ゲーセン（Blockchain-Game-Center）')
 def my_records_dialog(self):
  if self.my_records_window:
   if not self.my_records_window.closing:
    self.my_records_window.raise_();self.my_records_window.activateWindow()
   return self.my_records_window
  from .game_catalogue import visible_games
  from .game_records import GameRecordsDialog
  dialog=GameRecordsDialog(self,visible_games(self.state));self.my_records_window=dialog
  def finished(*_):
   self.my_records_window=None
   if self._closing_records:QTimer.singleShot(0,self.close)
  dialog.finished.connect(finished);dialog.show();return dialog
 def manual_remaining(self,env):return max(0,math.ceil(self.controller.manual_until.get(env,0)-time.monotonic()))
 def build_external(self,key):
  p=key=='polygon';title='Polygon' if p else 'Solana';token='NEETOKEN' if p else 'NEETCOIN';symbol='NTT' if p else 'NEET';base='POL' if p else 'SOL';profile=self.state['settings']['external'][key];data=self.state['external'].get(key);address=profile['address'];page,box=column(margins=32,spacing=20);page.setObjectName('page');page.setStyleSheet('QWidget#page{background:#f2f5f8;}')
  actions=row(badge(tr('鍵管理・残高参照')),button(tr('設定'),lambda:self.external_settings(key),name=key+'-settings'),button(tr('更新'),lambda:self.call('external_refresh',chain=key),True,key+'-refresh',bool(address) and not self.foreground_busy() and self.manual_remaining(key)==0),label('',12,MUTED,name=key+'-refresh-countdown'))
  self._heading_key=key
  self.page_heading(box,tr('{0} / ACCOUNT / ウォレット',symbol),title,tr('鍵未設定'),actions)
  from .account_state import wallet_module,external_accounts
  vault=wallet_module(key)
  if not vault.path().exists():box.addWidget(button(title+'の鍵を作成・管理',lambda:self.external_keys(key),True,key+'-wallet-open'))
  card=ExternalCard(key);cb=card.box;card.setObjectName(key+'-token-card')
  identity,ib=column(spacing=6);ib.addWidget(label(token,20));ib.addWidget(label(symbol+' / '+title,12,MUTED))
  selector=row(None)
  accounts=external_accounts(key,profile)
  if not accounts and vault.path().exists() and address:accounts=[address]
  controls=[];accent='#7450b4' if p else '#287a70'
  for i,a in enumerate(accounts):
   active=a.lower()==address.lower() if p else a==address;control=button(str(i+1),lambda _,n=i:self.call('external_account',chain=key,index=n),name=key+'-account-'+str(i+1));control.setCheckable(True);control.setChecked(active);control.setAccessibleName(title+' アドレス '+str(i+1)+(' 選択中' if active else ''));control.setStyleSheet('background:'+(accent if active else '#ffffff')+';color:'+('#ffffff' if active else accent)+';padding:7px 11px;');control.setToolTip('公開アドレス '+str(i+1)+': '+a);controls.append(control)
  if vault.path().exists() and not external_accounts(key,profile):controls.append(button(tr('番号を確認'),lambda:self.external_keys(key),name=key+'-prepare-accounts'))
  if controls:selector=row(*controls)
  coin=Art(self.asset(key),76);coin.setFixedWidth(76);coin.setObjectName(key+'-token-coin');cb.addWidget(row(coin,(identity,1),selector));cb.addWidget(label(tr('所持数 · 数値をクリックすると全桁表示'),12,MUTED));cb.addWidget(Amount(None,symbol,self.quantity_dialog,key+'-quantity'));cb.addWidget(label('',12,MUTED,wrap=True,name=key+'-previous'));cb.addSpacing(9)
  exchange=button(symbol+' → NEECO',lambda:self.shop_dialog(key),True,key+'-shop',self.state['environment']=='production' and bool(self.state.get('wallet') and address));send=button(tr('送信'),lambda:self.external_send(key,symbol),name=key+'-send',enabled=False);cb.addWidget(row(exchange,send,button(tr('受取'),lambda:self.receive_dialog(key),name=key+'-receive',enabled=bool(address)),None));cb.addWidget(label('',12,'#ad3b4c',wrap=True,name=key+'-compat-warning'));cb.addStretch();cb.addWidget(self.address_row(key,address))
  gas,gb=panel(22);gas.setMinimumWidth(270);gb.addWidget(label(base,10,MUTED));gb.addWidget(label(tr('ネットワーク手数料用'),18));native_amount=Amount(None,base,self.quantity_dialog,key+'-native',large=False);native_icon=Art(self.root/'assets/history/external'/(base.lower()+'.png'),44);native_icon.setFixedSize(44,44);native_icon.setObjectName(key+'-fee-icon');gb.addWidget(row(native_icon,(native_amount,1)));gb.addWidget(label('',12,MUTED,wrap=True,name=key+'-native-previous'));gb.addWidget(label(tr('数値をクリックすると全桁表示'),11,MUTED));gb.addWidget(label(title+'で送信する際に使用します。',12,MUTED));gb.addWidget(row(button(tr('送信'),lambda:self.external_send(key,base),name=key+'-native-send',enabled=False),button(tr('受取'),lambda:self.receive_dialog(key),name=key+'-native-receive',enabled=bool(address)),None));from .external_ui import SepiaArt
  gb.addWidget(label('',12,'#ad3b4c',wrap=True,name=key+'-native-compat-warning'));gb.addWidget(SepiaArt(self.asset('sepia-source')));gb.addWidget(row(label('新富 せぴあ  Niito Sepia',10,MUTED),None,label('©nodera',10,MUTED)))
  card.setMinimumHeight(410);box.addWidget(row((card,17),(gas,10),spacing=18));box.addWidget(label(tr('最近の履歴（最大10件）'),18));recent,rb=panel(18);rb.addWidget(label('最終取得 '+timestamp(data['at'])+' / ブロック・スロット '+str(data['height']) if data else tr('所持数は未取得です。'),12,MUTED,wrap=True,name=key+'-fetched'))
  rb.addWidget(label(information_age(data['at']) if data else '',12,MUTED,name=key+'-age'))
  from .external_ui import ExternalHistory
  rb.addWidget(ExternalHistory(self,key))
  if address:rb.addWidget(row(button(tr('エクスプローラーで履歴を見る ↗'),lambda:self.call('external_open',url=('https://polygonscan.com/address/' if p else 'https://solscan.io/account/')+address)),None))
  box.addWidget(recent);box.addStretch();self.replace_page(key,page)
 def close_sheet(self,cancel=True):
  if self.sheet:
   old=self.sheet;self.sheet=None;old.transition=not cancel;old.close()
 def new_sheet(self,title,eyebrow='',width=560):
  self.close_sheet(False);dialog=Sheet(self,title,eyebrow,width);self.sheet=dialog
  def finished(*_):
   if not dialog.transition:
    if self.pending_trust:self.pending_trust=False;self.call('trust',accept=False)
    self.call('cancel_secret')
   if self.sheet is dialog:self.sheet=None
  dialog.finished.connect(finished);return dialog
 def information(self,title,text):
  d=self.new_sheet(title,'INFORMATION');d.add_text(text);d.box.addWidget(button(tr('閉じる'),d.close));return d.finish_body()
 def quantity_dialog(self,value,symbol):
  d=self.new_sheet('所持数を全桁表示','QUANTITY');d.add_text('表示単位：'+symbol);f=d.field(value if value is not None else '未取得','full-quantity');f.setReadOnly(True);d.box.addWidget(row(button(tr('コピー'),lambda:self.call('copy',text=value or ''),enabled=value is not None),button(tr('閉じる'),d.close)));return d.finish_body()
 def shop_dialog(self,chain):
  from .shop_ui import ShopDialog
  self.close_sheet();dialog=ShopDialog(self,chain);self.shop_window=dialog
  dialog.finished.connect(lambda:setattr(self,'shop_window',None));dialog.show();return dialog
 def external_send(self,chain,asset):
  from .external_send_ui import ExternalSendDialog
  from .account_state import view
  from .external_safety import warning
  if not view(self.controller.snapshot(),chain)['online'] or warning(self.controller.snapshot(),chain):self.information('接続を確認','鍵とネットワークの接続状態を確認してください。');return
  self.close_sheet();dialog=ExternalSendDialog(self,chain,asset);self.external_transfer_window=dialog;dialog.finished.connect(lambda:setattr(self,'external_transfer_window',None));dialog.show();return dialog
 def open_pending(self):
  session=self.controller.session(self.controller.environment)
  if session.info and session.command_path.exists():return self.open_manager_action('resource' if session.command_journal()['signed']['body']['type']=='resource.write' else 'alias')
  return self.transfer_dialog(True)
 def transfer_dialog(self,status=False):
  if not self.controller.wallet:return
  if self.transfer_window:self.transfer_window.raise_();self.transfer_window.activateWindow();return
  if self.controller.has_pending_transfer() or ((self.state.get('data') or {}).get('transfer') and self.state['data']['transfer'].get('state')!='COMMITTED'):status=True
  self.transfer_window=TransferDialog(self,status);self.transfer_window.finished.connect(lambda *_:setattr(self,'transfer_window',None));self.transfer_window.show()
 def receive_dialog(self,key):
  if key in ('polygon','solana'):
   from .external_safety import warning
   text=warning(self.state,key)
   if text:return self.information('ネットワークの確認',text)
  value=self.state['wallet']['account'] if key=='nee' and self.state['wallet'] else self.state['settings']['external'].get(key,{}).get('address','')
  d=self.new_sheet('受取情報','RECEIVE');d.setProperty('receive-chain',key);d.add_text('チェーン：'+('Nee Light Chain / '+network_name(self.state['environment']) if key=='nee' else key.title()));f=d.field(value,'receive-address');f.setReadOnly(True);
  if value:d.box.addWidget(row(None,ReceiveQR(value),None));d.add_text('QRコードには表示中の公開アドレスだけが入っています。チェーン名も確認してください。')
  if key=='nee':
   d.add_text('Chain ID：'+(self.controller.settings['networks'][self.state['environment']]['chain_id'] or '接続後に照合'));d.add_text('接続してドロワーの登録確定を確認してから、このアドレスを送信者へ渡してください。接続中は約15秒ごとに残高と履歴を更新します。')
  d.add_text('表示されたチェーンとアドレスを確認してください。');d.box.addWidget(row(button(tr('コピー'),lambda:self.call('copy',text=value)),button(tr('閉じる'),d.close)));return d.finish_body()
 def settings_dialog(self):
  d=self.new_sheet(tr('ドロワーの基本設定'),'SETTINGS / NEE LIGHT CHAIN',610);d.add_text(tr('NEECOの表示ネットワーク'));self.network_choice=QComboBox();self.network_choice.setObjectName('network-choice')
  for env in (('test',) if model.TEST_PROFILE else ('production','test')):self.network_choice.addItem(network_name(env),env)
  self.network_choice.setCurrentIndex(self.network_choice.findData(self.state['environment']));d.box.addWidget(self.network_choice);d.add_text(tr('この切替でゲームごとのチェーン指定は変更しません。'))
  d.add_text(tr('接続先は自動で取得し、選択したネットワークと照合します。接続先の入力は不要です。'))
  for env in ('production','test'):
   d.box.addWidget(label(network_name(env)+' / Chain: '+(self.controller.settings['networks'][env]['chain_id'] or '接続後に照合'),11,MUTED,wrap=True))
  d.box.addWidget(button(tr('接続先の照合情報をリセット'),lambda:self.reset_pin(self.network_choice.currentData()),name='settings-reset-connection',enabled=not self.foreground_busy()))
  env=self.state['environment']
  if self.state['wallet']:
   d.add_text('現在のドロワーの表示名（'+network_name(env)+'）')
   drawer_name=d.field(self.controller.settings['networks'][env]['name'],'settings-drawer-name');drawer_name.setMaxLength(60)
   rename=button(tr('ドロワー名を変更'),lambda:self.call('rename_drawer',name=drawer_name.text(),environment=env,account=self.state['wallet']['account']),True,'drawer-rename')
   d.box.addWidget(rename)
   self.network_choice.currentIndexChanged.connect(lambda _:rename.setEnabled(self.network_choice.currentData()==env))
  def save():self.call('settings',environment=self.network_choice.currentData())
  d.box.addWidget(row(button(tr('接続設定を保存'),save,True,'settings-save'),None));d.box.addWidget(line());env=self.state['environment'];d.add_text('現在のドロワー：'+(self.controller.settings['networks'][env]['name'] if self.state['wallet'] else '未設定'));d.box.addWidget(row(button(tr('新規ドロワー作成'),lambda:self.start_drawer('new'),True),button(tr('既存のシードから読み込み'),lambda:self.start_drawer('import'))));d.box.addWidget(row(button(tr('カードの配色'),self.colors_dialog,enabled=bool((self.state.get('data') or {}).get('account'))),button(tr('ドロワーをリセット'),lambda:self.start_drawer('reset'),enabled=bool(self.state['wallet']))));return d.finish_body()
 def reset_pin(self,env):
  d=self.new_sheet(tr('接続先の照合情報をリセット'),'CORE / VERIFY');d.add_text(network_name(env)+'のCore公開鍵とチェーンIDの記録を解除します。次の接続時に再確認します。');d.box.addWidget(row(button(tr('照合情報を解除'),lambda:(self.call('reset_pin',environment=env),self.close_sheet()),True),button(tr('キャンセル'),d.close)));return d.finish_body()
 def solana_keys(self):return self.external_keys('solana')
 def polygon_keys(self):return self.external_keys('polygon')
 def external_keys(self,key,action="manage"):
  if key=='solana':
   from .solana_ui import SolanaWalletDialog as WalletDialog
  else:
   from .polygon_ui import PolygonWalletDialog as WalletDialog
  d=WalletDialog(self,action=action);d.exec();d.deleteLater()
  if self.controller.key_status()[key] and not self.controller.closing:self.controller.request('external',key)
 def external_settings(self,key):
  title='Solana' if key=='solana' else 'Polygon'
  d=self.new_sheet(title+'の設定','SETTINGS / '+key.upper());d.add_text('ウォレットの鍵と接続先を設定します。');d.box.addWidget(button('鍵の管理',lambda:(d.close(),self.external_keys(key)),True,key+'-wallet-manage'));from .account_state import wallet_module;configured=wallet_module(key).path().exists();d.box.addWidget(row(button(tr('シードを確認'),lambda:(d.close(),self.external_keys(key,'seed')),name=key+'-seed-open',enabled=configured),button(tr('バックアップを保存'),lambda:(d.close(),self.external_keys(key,'backup')),name=key+'-backup-open',enabled=configured)));
  d.add_text('最近の履歴は下記RPCから直接取得します。APIキーの追加設定は不要です。詳細・過去分はエクスプローラーで確認できます。')
  d.add_text('表示する公開アドレス');address=d.field(self.controller.settings['external'][key]['address'],'external-address');d.add_text('RPCの接続先（HTTPS）');rpc=d.field(self.controller.settings['external'][key]['rpc'],'external-rpc');d.box.addWidget(row(button('表示設定を保存',lambda:self.call('external_settings',chain=key,address=address.text(),rpc=rpc.text()),True,'external-save'),button(tr('閉じる'),d.close)));return d.finish_body()
 def start_drawer(self,operation):
  if self.state['wallet']:return self.backup_form(operation)
  return self.drawer_form(operation)
 def backup_form(self,operation=None):
  if not self.state['wallet']:return self.information(tr('バックアップ'),tr('ドロワーを作成・復元してください。'))
  self.guard=operation;self.backup_ready=False;d=self.new_sheet(tr('現在のドロワーをバックアップ') if operation else tr('Nee Light Chainのバックアップ'),'FILE / BACKUP',610);d.add_text('対象：'+network_name(self.state['environment'])+' / Nee Light Chainのみ。Polygon・Solanaのシードは含めません。');d.add_text(tr('バックアップのパスワード（4文字以上・推奨8文字以上）'));password=d.field(name='backup-password',secret=True);d.add_text(tr('パスワードを再入力'));confirm=d.field(name='backup-password-confirm',secret=True)
  def save():
   if password.text()!=confirm.text():d.error.setText(tr('パスワードが一致しません。'));d.error.show();return
   self.call('backup',password=password.text())
  d.box.addWidget(row(button(tr('バックアップを保存'),save,True,'backup-save'),button(tr('復元用シードを表示'),lambda:self.call('show_seed'),name='show-seed')))
  from .recovery_ui import KeyOffer
  d.key_offer=KeyOffer();d.sensitive.append(d.key_offer);d.box.addWidget(d.key_offer)
  if operation:
   self.backup_check=QCheckBox(tr('バックアップとパスワードを安全な場所に保管しました。'));self.backup_check.setObjectName('backup-confirm');self.backup_check.setEnabled(False);d.box.addWidget(self.backup_check);self.backup_next=button(tr('次へ'),lambda:self.drawer_form(operation),True,'backup-next',False);self.backup_check.toggled.connect(lambda checked:self.backup_next.setEnabled(checked and self.backup_ready));d.box.addWidget(row(self.backup_next,button(tr('キャンセル'),d.close)))
  else:
   d.add_text(tr('ファイルとパスワードは別々に保管してください。復元用シードも紙に控えましたか？'))
   d.box.addWidget(button(tr('閉じる'),d.close))
  return d.finish_body()
 def drawer_form(self,operation):
  self.guard=None
  if operation=='reset':
   d=self.new_sheet(tr('ドロワーをリセットする'),'RESET / CONFIRM');d.add_text(tr('この端末の設定を解除します。チェーン上の所持数・履歴は削除しません。'));check=QCheckBox(tr('対象とバックアップを確認しました。'));d.box.addWidget(check);go=button(tr('リセットする'),lambda:self.call('reset_wallet',confirmed=check.isChecked()),True,'reset-confirm',False);check.toggled.connect(go.setEnabled);d.box.addWidget(row(go,button(tr('キャンセル'),d.close)));return d.finish_body()
  restore=operation=='import';d=self.new_sheet(tr('既存のシードから読み込み') if restore else tr('新規ドロワー作成'),'DRAWER SETUP',620);d.add_text(tr('ドロワー名'));name=d.field('' if restore else tr('新しいドロワー'),'drawer-input-name');name.setMaxLength(60)
  if not restore:
   d.add_text(tr('この端末で新しい鍵を作成します。次の画面でシードを紙に控え、保管確認を行います。'));d.box.addWidget(button(tr('シードを作成'),lambda:self.call('create_begin',name=name.text()),True,'create-begin'))
  else:
   d.add_text(tr('Nee Light Chainの復元用シード（英語24単語・順番どおり）'));seed=SeedInput();d.sensitive.append(seed);d.box.addWidget(seed);d.box.addWidget(button(tr('シードを確認'),lambda:self.call('restore_seed',seed=seed.toPlainText(),name=name.text()),True,'restore-seed-check'));d.box.addWidget(line());d.box.addWidget(button(tr('暗号化バックアップを選択'),lambda:self.call('select_backup'),name='backup-select'));self.backup_filename=label('',12,MUTED,name='backup-filename');d.box.addWidget(self.backup_filename);d.add_text(tr('バックアップのパスワード'));password=d.field(name='restore-password',secret=True);d.box.addWidget(button(tr('バックアップを読み込む'),lambda:self.call('restore_file',password=password.text(),name=name.text()),name='restore-file'))
   d.box.addWidget(button(tr('選択したバックアップを復元用Keyで開く'),lambda:self.call('restore_file',use_key=True,name=name.text()),name='restore-with-key'))
  return d.finish_body()
 def seed_dialog(self,value,existing=False):
  self.seed_mode='existing' if existing else 'new';d=self.new_sheet(tr('24単語のシードを保管する'),'RECOVERY / PRIVATE',700);d.add_text(tr('24単語を順番どおり紙に書きましたか？このシードだけでドロワーを復元できます。第三者に知らせず、安全に保管してください。'))
  words=value['seed'].split();seed=QPlainTextEdit('\n'.join('    '.join(f'{i+1:02d}. {words[i]}' for i in range(start,start+3)) for start in range(0,24,3)));seed.setReadOnly(True);seed.setObjectName('seed-display');seed.setMinimumHeight(200);seed.setMaximumHeight(230);d.sensitive.append(seed);d.box.addWidget(seed);d.add_text(tr('あなたのアドレス（パブリック）'));d.box.addWidget(label(value['account'],12,wrap=True));d.add_text(tr('指定した番号の単語を、紙の控えから再入力してください。'));answers=[]
  for n,i in enumerate(value['indices']):
   f=d.field(name='seed-answer-'+str(n));f.setPlaceholderText(tr('{0}番目の単語',i+1));f.setMaxLength(16);d.sensitive.append(f);answers.append(f)
  check=QCheckBox(tr('シードを紙に書き、安全な場所に保管しました。'));check.setObjectName('seed-confirm');d.box.addWidget(check);save=button(tr('保管を確認して完了'),lambda:self.call('confirm_seed' if existing else 'create_commit',confirmed=check.isChecked(),answers=[a.text() for a in answers]),True,'seed-save',False);check.toggled.connect(save.setEnabled);d.box.addWidget(row(save,button(tr('キャンセル'),d.close)));return d.finish_body()
 def restore_review(self,value):
  d=self.new_sheet(tr('読込先のアドレスを確認'),'RESTORE / CONFIRM',640);d.add_text(network_name(self.state['environment']));d.box.addWidget(label(value['account'],13,wrap=True));d.box.addWidget(label(value['public_key'],12,MUTED,wrap=True));d.add_text(tr('ドロワー名（復元情報にない場合は入力してください）'));restore_name=d.field(value.get('name',''),'restore-drawer-name');restore_name.setMaxLength(60);check=QCheckBox(tr('使用するドロワーのアドレスと一致します。'));check.setObjectName('restore-confirm');d.box.addWidget(check);go=button(tr('確認して設定'),lambda:self.call('restore_commit',confirmed=check.isChecked(),name=restore_name.text()),True,'restore-save',False);check.toggled.connect(lambda _:go.setEnabled(check.isChecked() and bool(restore_name.text().strip())));restore_name.textChanged.connect(lambda _:go.setEnabled(check.isChecked() and bool(restore_name.text().strip())));d.box.addWidget(row(go,button(tr('キャンセル'),d.close)));return d.finish_body()
 def colors_dialog(self):
  account=(self.state.get('data') or {}).get('account')
  if not account:return self.information(tr('カードの配色'),tr('確定した所持数の取得後に選択できます。'))
  d=self.new_sheet(tr('カードの配色'),'DRAWER / COLORS',620);group=QButtonGroup(d);current=self.controller.settings['networks'][self.state['environment']]['card_style'];auto=QRadioButton(tr('所持数に応じて自動'));auto.setChecked(current=='auto');group.addButton(auto);auto.setProperty('tone','auto');d.box.addWidget(auto)
  grid=QGridLayout()
  for n,(tone,minimum) in enumerate(model.TONES):
   radio=QRadioButton(tr(TONES[tone][0])+' / '+tr('{0} NEECO以上',format(minimum,',')));radio.setProperty('tone',tone);radio.setChecked(current==tone);radio.setEnabled(int(account['balance'])>=minimum*10**account['decimals']);radio.setStyleSheet('background:'+TONES[tone][1]+';color:'+TONES[tone][4]+';border:1px solid '+TONES[tone][3]+';border-radius:7px;padding:14px;');group.addButton(radio);grid.addWidget(radio,n//2,n%2)
  d.box.addLayout(grid);d.box.addWidget(button(tr('配色を保存'),lambda:self.call('card_style',value=group.checkedButton().property('tone')),True,'colors-save'));return d.finish_body()
 def history_dialog(self,value=None):
  if self.history_window:
   self.history_window.raise_();self.history_window.activateWindow();return self.history_window
  self.close_sheet();dialog=HistoryDialog(self,value if isinstance(value,dict) else None);self.history_window=dialog
  def closed(*_):
   if self.history_window is dialog:self.history_window=None
  dialog.finished.connect(closed);return dialog
 def manager_dialog(self):
  self.call('auto_refresh')
  d=self.new_sheet(tr('NEECOマネージャー'),'NEECO MANAGER / MENU',650);hero,text=column(spacing=8);text.addWidget(label(tr('使いたい機能を選んでください'),18));text.addWidget(label(tr('にぃこがご案内します。'),13,MUTED));text.addStretch();manager_art=Art(self.asset('reception'),230,crop=.64);manager_art.setFixedWidth(220);manager_art.setObjectName('manager-mascot');d.box.addWidget(row(manager_art,(hero,1)))
  d.box.addWidget(button(tr('エイリアス申請・変更\nドロワーの呼び名を登録'),lambda:self.open_manager_action('alias'),name='manager-alias'))
  d.box.addWidget(button(tr('ブロックへテキスト書き込み\n公開テキストを記録'),lambda:self.open_manager_action('resource'),name='manager-resource'))
  return d.finish_body()
 def open_manager_action(self,mode='alias'):
  if not self.controller.wallet:self.information(tr('鍵未設定'),tr('NEECOのドロワーを設定してください。'));return
  from .manager_ui import ManagerDialog
  self.close_sheet();d=ManagerDialog(self,mode);self.manager_window=d;d.finished.connect(lambda:setattr(self,'manager_window',None));d.show();return d
 def game_dialog(self,game=None):
  if self.game_page or getattr(self, '_opening_game', False) or self._closing_game:return
  if self.game_window:
   self.game_window.raise_();self.game_window.activateWindow();return self.game_window
  from .game_catalogue import preview
  dialog_type=GameWindow
  if preview((game or {}).get('app_id') or (game or {}).get('game_id'),self.controller.environment):
   from .blank_runtime import BlankWindow
   dialog_type=BlankWindow
  self.close_sheet();window=dialog_type(self,game);self.game_window=window
  def finished(*_):
   self.game_window=None
   if self._closing_game:QTimer.singleShot(0,self.close)
  window.finished.connect(finished);window.show();return window
 def help_dialog(self):
  d=self.new_sheet(tr('Nee Light Chainのこと'),'HELP / NEE LIGHT CHAIN',780);d.box.addWidget(label('はじめに（コンセプト）',18,bold=True))
  for text in json.loads((self.root/'assets/art/concept.json').read_text('utf-8')):d.add_text(text)
  for title,text in (('NEECOについて','NEECOはゲームで使うコインで、ゲームセンターのメダルのようなコインです。'),('SavePOINTで軽く保つ','SavePOINTは所持数や権限などの確定した状態を保存する区切りです。後続のブロックを検証し、続きから扱います。'),('ゲームごとの接続先','ゲームには個別のネットワーク・チェーンID・接続先があります。NEECOの表示切替から独立させています。'),('現在の版で使える範囲','NEECOの送信・受取、所持数・履歴の確認、バックアップ・復元、公開ブロックヘッダーの照会に対応します。エイリアス・公開テキストの書込み、Polygon／Solanaの送信にも対応します。テストネットの登録済みNEE Slotsを実行できます。外部トークンからNEECOへの交換はメインネット移行後に対応します。')):
   d.box.addWidget(label(title,17,bold=True));d.add_text(text)
  d.box.addWidget(button(tr('閉じる'),d.close));return d.finish_body()
 def game_repair_dialog(self):
  if self.game_repair_window:return self.game_repair_window
  from .game_catalogue import preview,visible_games
  games=[game for game in visible_games(self.state) if preview(game['app_id'],self.controller.environment)]
  if not games:return self.information(tr('ゲームデータの修復'),tr('このチェーンで提供中のゲームはありません。'))
  from .game_repair import GameRepairDialog
  self.close_sheet()
  dialog=GameRepairDialog(self,games);self.game_repair_window=dialog
  def finished(*_):
   self.game_repair_window=None
   if self._closing_repair:QTimer.singleShot(0,self.close)
  dialog.finished.connect(finished);dialog.show();return dialog
 def startup_log_dialog(self):
  from .diagnosis import startup_log
  d=self.new_sheet(tr('起動デバッグログ'),'STARTUP LOG',780)
  text=QPlainTextEdit(startup_log() or tr('記録された起動ログはありません。'));text.setReadOnly(True);text.setMinimumHeight(340)
  d.box.addWidget(text);d.box.addWidget(button(tr('閉じる'),d.close));return d.finish_body()
 def limits_dialog(self):
  from .limits_ui import show_limits
  return show_limits(self, network_name(self.state['environment']))
 def fees_dialog(self):
  from .limits_ui import show_fees
  return show_fees(self)
 def about_dialog(self):
  d=self.new_sheet('Nee Light Chain Clientについて','ABOUT',740);text,tb=column(spacing=6);tb.addWidget(label('Nee Light Chain Client',22));tb.addWidget(label(VERSION_LABEL,12,MUTED));tb.addWidget(label('nee_light_cc.exe',12,MUTED));tb.addWidget(label('NEETCOIN Project',12,MUTED));art=Art(self.root/'assets/client.png',112);art.setFixedWidth(112);d.box.addWidget(row(art,(text,1)))
  for title,text in (('秘密鍵・復元用シードの管理','秘密鍵・復元用シードは利用者自身が管理します。運営側で保管・管理せず、復元を代行しません。紙への書き取りと暗号化バックアップを保管してください。'),('にぃこの利用条件','にぃこはNEETCOIN Projectのマスコットキャラクターです。プロジェクトの紹介や応援を含め、非営利目的で、同プロジェクトの権利・信用・活動を損なわない範囲で自由に使用できます。'),('新富 せぴあについて — Niito Sepia','2018年の「ニートコイン擬人化美少女キャラコンテスト」で選ばれたキャラクターです。ウォレットソフトウェアやキャラグッズにも登場します。©nodera')):
   d.box.addWidget(line());d.box.addWidget(label(title,16,bold=True));d.add_text(text)
  d.box.addWidget(row(button('公式サイト ↗',lambda:self.call('external_open',url='https://neetcoin.jp/'),True),button(tr('閉じる'),d.close)));d.box.addWidget(button('ライセンスノート',self.license_notes,name='license-notes'));return d.finish_body()
 def license_notes(self):
  d=Sheet(self,'ライセンスノート','LICENSE NOTES',760)
  from PySide6.QtWidgets import QTabWidget
  tabs=QTabWidget();d.box.addWidget(tabs)
  for name,title in [('LICENSING.md','ライセンスノート'),('LICENSE.md','GNU GPL v3 原文')]:
   text=QPlainTextEdit((self.root/'assets/licensing'/name).read_text('utf-8'));text.setReadOnly(True);text.setMinimumHeight(430);tabs.addTab(text,title)
  d.box.addWidget(button(tr('閉じる'),d.close));return d.finish_body()
 def trust_dialog(self,value):
  self.pending_trust=True;d=self.new_sheet('初回Core照合','CORE / VERIFY',700)
  for title,key in (('ネットワーク','environment'),('チェーンID','chain_id'),('Core公開鍵','core_public_key'),('Genesis','genesis_hash')):d.box.addWidget(label(title,11,MUTED));d.box.addWidget(label(value[key],13,wrap=True))
  d.add_text('接続先の情報を照合して記録します。')
  def accept():self.pending_trust=False;self.call('trust',accept=True);self.close_sheet(False)
  d.box.addWidget(row(button('照合して接続',accept,True,'trust-accept'),button(tr('キャンセル'),d.close)));return d.finish_body()
 def receive(self,raw):
  value=json.loads(raw);kind=value['kind']
  if kind=='error':
   if value.get('code') in ('VERSION_MISMATCH','CLIENT_UPDATE_REQUIRED') and not self.game_page:
    key=(value.get('code'),value.get('required_version'))
    if key!=getattr(self,'_compatibility_notice',None):
     self._compatibility_notice=key
     from .startup import update_notice
     update_notice(self,value)
   if self.sheet:self.sheet.error.setText(value['code']+': '+tr(value['message_ja'])+(' / '+tr('追跡ID {0}',value['trace_id']) if value.get('trace_id') else ''));self.sheet.error.show()
  elif kind in ('saved','wallet_saved'):
   self.close_sheet();self.status('設定を保存しました。自動で接続を確認します。' if kind=='saved' else 'ドロワーを設定しました。自動で接続を確認します。')
  elif kind=='external_selected':
   if self.sheet and self.sheet.findChild(QLineEdit,'receive-address'):self.close_sheet()
  elif kind=='copied':self.status('コピーしました。')
  elif kind=='new_seed':self.seed_dialog(value)
  elif kind=='existing_seed':self.seed_dialog(value,True)
  elif kind=='restore_review':self.restore_review(value)
  elif kind=='backup_selected':self.backup_filename.setText(value['filename'])
  elif kind=='renew_backup':self.backup_form()
  elif kind=='backup_saved':
   if self.sheet and hasattr(self.sheet,'key_offer') and getattr(self.controller,'key_offer',None):
    self.sheet.clear_secrets()
    self.sheet.error.hide()
    self.sheet.key_offer.start(*self.controller.key_offer)
   if self.guard:self.backup_ready=True;self.backup_check.setEnabled(True);self.status('バックアップを保存し、読込を確認しました。')
   else:self.status('バックアップを保存し、読込を確認しました。')
  elif kind=='trust':self.trust_dialog(value['info'])
  elif kind=='drawer_renamed':
   self.close_sheet();self.status('ドロワー名を変更しました。')
  elif kind=='update_result':self.information('更新結果',value['message'])
 def open_explorer(self,*_):
  env=self.controller.environment
  if not self.controller.wallet:return self.information(tr('エクスプローラー'),tr('先にドロワーを作成または復元してください。'))
  if self.explorers:
   self.explorers[-1].raise_();self.explorers[-1].activateWindow();return self.explorers[-1]
  self.close_sheet();d=Explorer(self);self.explorers.append(d);d.finished.connect(lambda _:self.explorers.remove(d) if d in self.explorers else None);return d
 def update_from_zip(self):
  d=self.new_sheet(tr('ZIPファイルからバージョンアップ'),'CLIENT UPDATE',740)
  d.add_text(tr('公式から提供されている更新用ZIPを選ぶと、クライアントを更新できます。ソース配布用ZIPは使用できません。'))
  d.add_text(tr('現在と同じバージョン・ビルド以降が対象です。鍵と設定を保持し、更新後は自動的に再起動します。'))
  d.add_text('patchフォルダーがある場合は追加ファイルも更新します。対応Core版が変わる更新も可能ですが、接続先Coreの更新はVPS側で別途行ってください。')
  d.box.addWidget(row(button(tr('更新用ZIPを選択'),lambda:(d.close(),self.select_update_zip()),True,'update-select-zip'),button(tr('閉じる'),d.close)));return d.finish_body()
 def select_update_zip(self):
  from . import updater
  if self.controller.busy():self.controller.error('CLIENT_BUSY');return
  if not getattr(sys,'frozen',False):return self.information('exe版で使用してください','Windowsでビルドしたexeから更新してください。')
  path,_=QFileDialog.getOpenFileName(self,'Client更新ZIPを選択',str(Path.home()),'Update ZIP (*.zip)')
  if not path:return
  try:
   value,_=updater.inspect_zip(path)
   if QMessageBox.question(self,'Clientを更新',f"現在: {VERSION_LABEL}\n更新後: Client {value['version']} build {value['build']} / API {value['core_release']}\n追加ファイル: {len(value['files'])-1}件\n\n鍵・設定を保持し、更新後にアプリを再起動します。",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
   script=updater.prepare_update(path,expected=value);updater.launch_update(script);self.close()
  except Exception as error:self.information('更新できません',getattr(error,'code','UPDATE_FAILED')+('\n更新ログ: '+str(script.parent/'helper-output.log') if 'script' in locals() else ''))
 def update_result(self):
  path=model.BASE/'update-result.json'
  try:value=json.loads(path.read_text('utf-8-sig'))
  except (OSError,ValueError):return
  if value.get('status') in ('running','installed'):
   if not self._update_wait:self._update_wait=time.monotonic()
   if time.monotonic()-self._update_wait<180:QTimer.singleShot(250,self.update_result)
   else:self.information('更新結果','起動しましたが、更新結果の最終応答を確認できません。')
   return
  os.replace(path,model.BASE/'last-update-result.json');self.information('更新結果','更新して再起動しました。' if value.get('status')=='succeeded' else '更新失敗: '+str(value.get('code','UPDATE_FAILED')))
 def closeEvent(self,event):
  if self.game_repair_window:
   self._closing_repair=True;self.game_repair_window.reject();event.ignore();return
  if self.game_page:
   self._exit_after_game=True;self.end_game();event.ignore();return
  if self.game_window:
   self._closing_game=True;self.game_window.close();event.ignore();return
  if self.my_records_window:
   if self.my_records_window.worker:
    self._closing_records=True;self.my_records_window.close();event.ignore();return
   self.my_records_window.close()
  if not self.controller.shutdown():event.ignore();return
  self.close_sheet()
  if self.history_window:self.history_window.close()
  if self.transfer_window:self.transfer_window.close()
  if getattr(self,'manager_window',None):self.manager_window.close()
  if getattr(self,'external_transfer_window',None):self.external_transfer_window.close()
  for dialog in list(self.explorers):dialog.close()
  event.accept()

def main(root):
 from . import updater,diagnosis
 from .startup import Startup
 from .window_guard import install as install_guard
 app=QApplication.instance() or QApplication([]);app.setApplicationName('NeeLightChainClient');app.setFont(QFont('Segoe UI',10));model.BASE.mkdir(parents=True,exist_ok=True)
 from nee_client.appearance import install_light_palette
 install_light_palette(app)
 app.setQuitOnLastWindowClosed(False);guard=install_guard(app)
 if updater.recover_update():return 0
 lock=QLockFile(str(model.BASE/'client-app.lock'));lock.setStaleLockTime(0)
 if not lock.tryLock(100):QMessageBox.information(None,'起動済み','Clientは既に起動しています。');return 1
 from .game_packages import cleanup as cleanup_packages
 from .cache_cleanup import cleanup_audio
 try:cleanup_packages();cleanup_audio()
 except (OSError,ValueError):pass
 report=os.environ.pop('NEE_CLIENT_RESTART_PROBE',None)
 log_root=Path(report).resolve().parent if report else Path(sys.executable).resolve().parent if getattr(sys,'frozen',False) else Path(root)
 diagnosis.install(log_root/'log');diagnosis.event('client_started',version=VERSION)
 diagnosis.event('client_started',startup=True,version=VERSION,build=BUILD)
 settings=model.load_settings()
 if not report:
  startup=Startup(Path(root),settings['language'],not settings.get('language_selected',False))
  if not settings.get('language_selected',False):QTimer.singleShot(0,updater.acknowledge_startup)
  if startup.exec()!=QDialog.DialogCode.Accepted:lock.unlock();return 0
  settings['language']=startup.language;settings['language_selected']=True
  try:model.save_settings(settings)
  except OSError:QMessageBox.warning(None,'Language','言語設定を保存できません。');lock.unlock();return 1
 w=Window(root)
 def ready():
  if not report and not model.TEST_PROFILE:
   from .resource_ipc import ResourceServer
   w.resource_server=ResourceServer(w)
  if report:Path(report).write_text(json.dumps({'root':str(root),'frozen':bool(getattr(sys,'frozen',False)),'title':w.windowTitle(),'tabs':w.tabs.count(),'icon':not w.windowIcon().isNull(),'renderer':'PySide6.QtWidgets'}),encoding='utf-8')
  updater.acknowledge_startup()
  if report:QTimer.singleShot(100,w.close)
  else:w.update_result()
 w.ready.connect(ready);w.show();app.setQuitOnLastWindowClosed(True)
 result=app.exec();restart=w.restart_requested;lock.unlock();diagnosis.event('client_closed')
 diagnosis.event('client_closed',startup=True)
 if restart:updater.restart_client(Path(root))
 return result
