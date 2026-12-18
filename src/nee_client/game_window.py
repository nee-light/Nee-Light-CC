"""Shared, authenticated game dashboard and entry to registered games."""
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QDialog,QVBoxLayout,QProgressBar
from .widgets import label,button,row,Art,MUTED
from .language import tr

def purchase_wait_text(controller):
    from .shop import pending_files
    names=[]
    actor=getattr(controller.wallet,'account',None)
    for chain,_,entry in pending_files():
        if controller.environment!='production' or not actor or entry.get('shop_account',actor)!=actor:
            return tr('別のドロワーに未確認の購入があります。購入時のメインネットのドロワーで注文状況を確認してください。')
        if chain.title() not in names:names.append(chain.title())
    if names:
        return tr('{0} の購入結果を確認中です。確認が終わるまでゲームを開始できません。', ' / '.join(names))
    return ''

class GameWindow(QDialog):
    """Shared on-demand dashboard. Starting requires an enabled registered game."""
    def __init__(self,owner,game):
        super().__init__(owner);self.owner=owner;self.game=game;self.worker=None;self.read_worker=None;self.closing=False;self.selected_year=0;self.pending_year=None;self.entry_worker=None;self.entry_at=0;self.availability=None;self.live_daily=None;self.registry_ok=False
        self.registry_error=None;self.entry_error=None;self.retry_insights=False;self.starting=False
        self.package_state={};self.package_worker=None;self.package_mode=None;self.latest_game_version=None;self.package_busy=False
        self.package_start_timer=QTimer(self);self.package_start_timer.setSingleShot(True);self.package_start_timer.timeout.connect(self.begin_package_install)
        self.game_start_timer = QTimer(self)
        self.game_start_timer.setSingleShot(True)
        self.game_start_timer.timeout.connect(self.continue_start)
        self.launch_phase = None
        self.verify_worker = None
        self.recoverable=False
        self.data_cache={};self.current_year=__import__('datetime').datetime.now(__import__('datetime').timezone(__import__('datetime').timedelta(hours=9))).year
        self.values=dict(game or {'app_id':'1','game_id':'1','name':'NEE Slots','version':'0.7.8'})
        self.app_id=str(self.values.get('app_id') or self.values.get('game_id','1'));self.namespace='app' if self.values.get('app_id') else 'game'
        self.setAttribute(Qt.WA_DeleteOnClose,True);self.setWindowModality(Qt.WindowModal)
        self.setWindowIcon(owner.windowIcon());self.setWindowTitle(tr(self.values.get('name','NEE Slots'))+' — '+owner.game_center_name());self.resize(1000,740)
        from PySide6.QtWidgets import QHBoxLayout,QWidget,QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView,QSizePolicy,QScrollArea,QFrame
        from .game_display import limits,is_slots
        box=QVBoxLayout(self);box.setContentsMargins(20,16,20,16);box.setSpacing(12)
        self.detail_row=QHBoxLayout();self.detail_row.setSpacing(20);box.addLayout(self.detail_row,1)
        self.details=QScrollArea();self.details.setWidgetResizable(True);self.details.setFrameShape(QFrame.NoFrame);self.details.setMinimumWidth(300);self.details.setObjectName('game-dashboard-details')
        left=QWidget();left.setObjectName('game-information-column');description=QVBoxLayout(left);description.setContentsMargins(0,0,6,0);description.setSpacing(12);self.details.setWidget(left)
        if is_slots(game):
            banner=self.banner=Art(owner.root/'assets/art/games/slots-header.png',105);banner.setObjectName('game-header-banner');banner.setMaximumWidth(340);description.addWidget(banner,0,Qt.AlignLeft)
        description.addWidget(label(tr(self.values.get('name','NEE Slots')),23,color='#111111',wrap=True,name='game-title'))
        from .widgets import column
        version_block, version_layout = column(spacing=4)
        self.versions=label(tr('現在のバージョン：{0} / 最新バージョン：{1}',tr('1.0.0（内蔵）' if self.app_id=='1' else '未確認'),tr('未確認')),12,color=MUTED,wrap=True,name='game-versions')
        self.update_date=label('',12,MUTED,name='game-update-date')
        self.release_date=label('',12,MUTED,name='game-release-date')
        for detail in (self.versions, self.update_date, self.release_date):
            version_layout.addWidget(detail)
        self.set_game_dates()
        description.addWidget(version_block)
        description.addWidget(label(tr('NEE Slotsは単純なスロットゲームです。にぃこと一緒に楽しんでください。' if is_slots(game) else self.values.get('description','')),13,color='#111111',wrap=True))
        self.daily=label(limits(game).split('\n\n',1)[0]+'\n\n'+tr('取得しています…'),14,color='#111111',wrap=True,name='game-detail-limits');description.addWidget(self.daily)
        self.players=label(tr('同時プレイヤー数：取得しています…'),14,wrap=True,name='game-players');description.addWidget(self.players)
        self.play_time=label(tr('1プレイ：{0}分まで',self.values.get('max_play_seconds',3600)//60),14,color='#111111',wrap=True,name='game-play-time');description.addWidget(self.play_time)
        description.addWidget(label(tr('※1プレイはゲームの起動から終了までです。\n※閉じて再起動しても1日の獲得・使用累計はリセットされません。\n※ゲーム中は通常のウォレット操作・画面更新を停止します。ゲームに必要なNEECO通信は継続します。'),12,MUTED,wrap=True,name='game-rules'))
        notice=QFrame();notice.setObjectName('game-operation-notices');notice.setStyleSheet('QFrame#game-operation-notices{border:1px solid #d7e1ef;border-radius:7px;background:#fffaf0;}');notices=QVBoxLayout(notice);notices.setContentsMargins(12,12,12,12)
        self.state_label=label('',12,MUTED,wrap=True,name='game-presence-state');notices.addWidget(self.state_label)
        self.maintenance=label(tr('NLサイドチェーンの状態を確認しています。'),12,'#bd6b00',wrap=True,name='game-maintenance');notices.addWidget(self.maintenance)
        self.launch_status=label(tr('ゲーム情報を確認しています。お待ちください。'),13,'#bd6b00',wrap=True,name='game-launch-status');notices.addWidget(self.launch_status);description.addWidget(notice)
        self.package_progress_bar=QProgressBar();self.package_progress_bar.setObjectName('game-download-progress');self.package_progress_bar.setRange(0,100);self.package_progress_bar.hide();description.addWidget(self.package_progress_bar)
        self.launch=button(tr('スタート！'),self.start,True,'game-launch',False);launch_row=row((self.launch,1),(button(tr('閉じる'),self.close,name='game-close'),1));description.addStretch()
        self.launch.setAutoDefault(False)
        from PySide6.QtWidgets import QPushButton
        launch_row.findChild(QPushButton, 'game-close').setAutoDefault(False)
        right=QFrame();right.setObjectName('game-ranking-column');right.setStyleSheet('QFrame#game-ranking-column{border:1px solid #d7e1ef;border-radius:7px;background:white;}');right.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding);ranking=QVBoxLayout(right);ranking.setContentsMargins(12,12,12,12)
        self.panel_heading = label(tr('ランキング TOP21'),17)
        ranking.addWidget(self.panel_heading)
        self.year_button=button(tr('年を確認中'),lambda:self.select_year(self.current_year),name='ranking-year');self.year_button.setEnabled(False)
        ranking.addWidget(row(button(tr('累計'),lambda:self.select_year(0),name='ranking-all'),self.year_button,button('＞',self.previous_year,name='ranking-previous-year')))
        self.period=label(tr('累計'),12,MUTED,name='ranking-period');ranking.addWidget(self.period)
        self.table=QTableWidget(0,3);self.table.setObjectName('game-ranking');self.table.setHorizontalHeaderLabels([tr('順位'),tr('アドレス / エイリアス'),'NEECO']);self.table.verticalHeader().hide();self.table.setEditTriggers(QAbstractItemView.NoEditTriggers);self.table.setSelectionBehavior(QAbstractItemView.SelectRows);header=self.table.horizontalHeader();header.setSectionResizeMode(1,QHeaderView.Stretch);self.table.setColumnWidth(0,max(45,header.sectionSizeHint(0)));self.table.setColumnWidth(2,100);self.table.setMinimumHeight(300);self.table.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding);self.table.cellClicked.connect(self.copy_address);ranking.addWidget(self.table,1)
        self.rank_state=label(tr('取得しています…'),12,MUTED,wrap=True,name='ranking-state');ranking.addWidget(self.rank_state)
        left_shell=QWidget();left_layout=QVBoxLayout(left_shell);left_layout.setContentsMargins(0,0,0,0);left_layout.addWidget(self.details,1);left_layout.addWidget(launch_row);self.detail_row.addWidget(left_shell,1);self.detail_row.addWidget(right,1)
        self.finished.connect(self.detach_notices);self.fetch_timer=QTimer(self);self.fetch_timer.setSingleShot(True);self.fetch_timer.timeout.connect(self.fetch);self.fetch_timer.start(0);self.close_timer=QTimer(self);self.close_timer.setSingleShot(True);self.close_timer.timeout.connect(self.close)
        self.entry_timer=QTimer(self);self.entry_timer.setInterval(1000);self.entry_timer.timeout.connect(self.entry_age);self.entry_timer.start()
        QTimer.singleShot(0,self.start_entry)
    def set_game_dates(self):
        from .game_dates import parse_minute
        catalogue = getattr(self.owner, 'game_dates', None)
        dates = catalogue.values.get(self.app_id, {}) if catalogue else {}
        updated = parse_minute(dates.get('updated_at'))
        released = parse_minute(dates.get('release_1_0_0'))
        self.update_date.setText(tr('UPDATE：{0} JST',f'{updated:%Y-%m-%d %H:%M}') if updated else '')
        self.update_date.setVisible(updated is not None)
        self.release_date.setText(tr('Ver1.0.0配信日：{0}',f'{released:%Y-%m-%d}') if released else '')
        self.release_date.setVisible(released is not None)
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'detail_row'):
            from PySide6.QtWidgets import QBoxLayout
            self.detail_row.setDirection(QBoxLayout.LeftToRight)
    def allowed(self, *, during_start=False):
        c=self.owner.controller
        supported=(self.app_id=='1' and bool({'nee-slots-v1','nee-slots-v2'} & set(self.values.get('required_features',[])))) or (self.app_id!='1' and self.package_state.get('ready'))
        return bool((not c.maintenance_state().get('game_start_blocked') or self.recoverable) and (during_start or not self.starting) and self.registry_ok and self.availability and (self.availability.get('start_allowed') or self.recoverable) and __import__('time').monotonic()-self.entry_at<25 and c.environment in ('test', 'production') and c.wallet and self.values.get('enabled',True) and all(c.settings['networks'][c.environment].get(k) for k in ('chain_id','core_public_key','genesis_hash')) and (supported or self.recoverable) and not c.foreground_busy() and c.pending is None and not c.has_pending_activity())
    def refresh_launch(self):
        if self.closing:return
        if self.package_busy:self.launch.setEnabled(False);return
        c=self.owner.controller;text='';color='#bd6b00'
        if self.starting:
            self.show_starting()
            return
        if c.maintenance_state().get('game_start_blocked'):text=tr('計画バックアップ開始1時間前のため、新規スタートを停止しています。');color='#c33b3b'
        elif c.environment not in ('test','production'):text=tr('このネットワークではゲームを開始できません。');color='#c33b3b'
        elif not c.wallet:text=tr('ウォレットを開いてください。');color='#c33b3b'
        elif not all(c.settings['networks'][c.environment].get(k) for k in ('chain_id','core_public_key','genesis_hash')):text=tr('接続先の確認が必要です。ウォレット画面で接続を確認してください。');color='#c33b3b'
        elif self.registry_error:
            text=tr('このゲームは未登録です。') if self.registry_error=='APP_NOT_FOUND' else entry_failure_text(self.registry_error)
            color='#c33b3b'
        elif not self.registry_ok:
            if self.values.get('enabled') is False:text=tr('このゲームは現在停止されています。');color='#c33b3b'
            else:text=tr('ゲーム情報を確認しています。お待ちください。')
        elif self.app_id=='1' and not {'nee-slots-v1','nee-slots-v2'} & set(self.values.get('required_features',[])):
            text=tr('このゲームには対応するクライアントが必要です。');color='#c33b3b'
        elif self.entry_error:
            text=entry_failure_text(self.entry_error);color='#c33b3b' if self.entry_error not in ('GAME_MODULE_NOT_REGISTERED','STATE_STALE') else '#bd6b00'
        elif not self.availability:text=tr('ゲームの参加状況を確認しています。お待ちください。')
        elif not self.availability.get('start_allowed'):
            av=self.availability;code=av['code']
            if code=='RUNNING' and av['players']>=av['max_players']:text=tr('満員のため開始できません。空き状況を自動で確認します。');color='#c33b3b'
            elif code=='RUNNING' and not av['validator_ready']:text=tr('ゲームサーバーの稼働を確認しています。お待ちください。')
            else:
                from .nlsc_client import entry_text
                text=entry_text(av).split('\n')[-1];color='#c33b3b' if code in ('MAINTENANCE_EXTENDED','RECOVERY_REQUIRED','CLOCK_ROLLBACK','ADMIN_STOPPED') else '#bd6b00'
        elif self.read_worker and self.read_worker.isRunning():text=tr('ゲーム情報を確認しています。お待ちください。')
        elif c.foreground_busy() or c.pending is not None or c.has_pending_activity():
            text=purchase_wait_text(c) or tr('ウォレットの処理完了を待っています。お待ちください。')
        self.launch.setEnabled(self.allowed());self.launch_status.setText('' if text and text in self.maintenance.text() and (self.availability or {}).get('code')=='GAME_START_RESTRICTED' else text);self.launch_status.setStyleSheet('color:'+color);self.launch_status.setVisible(bool(self.launch_status.text()))
        self.refresh_package()
    def refresh_package(self):
        if self.package_busy:self.launch.setEnabled(False);return
        if self.recoverable:
            self.package_mode=None;self.launch.setText(tr('未完了プレイの精算を確認'));self.launch.setEnabled(self.allowed())
        if self.app_id=='1':
            if not self.recoverable:
                self.launch.setText(tr('スタート！'))
            self.versions.setStyleSheet('color:'+('#23753b' if self.latest_game_version=='1.0.0' else '#657b9d')+';font-size:12px;');self.versions.setText(tr('現在のバージョン：{0} / 最新バージョン：{1}',tr('1.0.0（内蔵）'),self.latest_game_version or tr('未確認')));return
        if self.recoverable:return
        p=self.package_state;latest=p.get('latest');self.package_mode=None
        self.versions.setText(tr('現在のバージョン：{0} / 最新バージョン：{1}',(p.get('installed') or tr('未導入')) if 'installed' in p else tr('未確認'),latest['version'] if latest else tr('未確認')))
        chain_ok=bool(self.registry_ok and not self.registry_error and not self.entry_error and self.availability and __import__('time').monotonic()-self.entry_at<25)
        if not chain_ok:
            self.launch.setText(tr('ネットワーク要確認') if self.registry_error in ('NETWORK_ERROR','HTTP_ERROR') or self.entry_error in ('NETWORK_ERROR','HTTP_ERROR','STATE_STALE') else tr('スタート！'));self.launch.setEnabled(False);return
        error=p.get('error')
        if error:
            self.launch.setText(tr('Client更新が必要') if error in ('CLIENT_UPDATE_REQUIRED','GAME_RUNTIME_UNSUPPORTED') else tr('ゲーム配信準備中') if error=='GAME_PUBLISHER_NOT_CONFIGURED' else tr('ゲームサーバーオフライン') if error=='GAME_SERVER_OFFLINE' else tr('ゲームデータ要確認'))
            self.launch.setEnabled(False);self.launch_status.setText(error);self.launch_status.show();return
        if self.package_worker and self.package_worker.isRunning():self.launch.setEnabled(False);self.launch.setText(tr('ダウンロード中'));return
        if latest and not p.get('ready'):
            self.package_mode='update' if p.get('installed') else 'download';self.launch.setText(tr('バージョンアップ') if self.package_mode=='update' else tr('ダウンロード'))
            c=self.owner.controller;self.launch.setEnabled(bool(c.wallet and not c.foreground_busy() and c.pending is None and not c.has_pending_activity() and not self.starting));return
        self.launch.setText(tr('スタート！'));self.launch.setEnabled(self.allowed())
    def select_year(self,year):
        self.selected_year=year;self.period.setText(tr('累計') if not year else tr('{0}年',year));self.table.setRowCount(0)
        if year in self.data_cache and __import__('time').monotonic()-self.data_cache[year].get('_received_at',0)<30:self.show_data(self.data_cache[year]);return
        if self.read_worker and self.read_worker.isRunning():self.pending_year=year;self.read_worker.stop.set();return
        self.fetch()
    def previous_year(self):self.select_year(max(1970,(self.selected_year or self.current_year)-1))
    def fetch(self):
        if self.closing or self.starting or self.read_worker and self.read_worker.isRunning():return
        from .game_runtime import InsightsWorker
        c=self.owner.controller;self.rank_state.setText(tr('取得しています…'))
        self.read_worker=InsightsWorker(c.environment,c.settings['networks'][c.environment],c.wallet,self.app_id,self.namespace,self.selected_year,self)
        self.read_worker.value.connect(self.received);self.read_worker.failed.connect(self.failed);self.read_worker.finished.connect(self.read_finished);self.read_worker.start()
        self.refresh_launch()
    def received(self,value):
        if self.closing:return
        self.registry_error=None;self.retry_insights=False
        value['_received_at']=__import__('time').monotonic();self.data_cache[value['year']]=value
        if value['year']==self.selected_year:self.show_data(value)
    def show_data(self,value):
        from PySide6.QtWidgets import QTableWidgetItem
        from . import model
        from .widgets import safe_tooltip
        from datetime import datetime,timezone,timedelta
        self.current_year=datetime.fromtimestamp(value['timestamp'],timezone(timedelta(hours=9))).year
        self.year_button.setText(tr('{0}年',self.current_year));self.year_button.setEnabled(True)
        self.table.setRowCount(len(value['items']))
        for n,item in enumerate(value['items']):
            address=item['account'];name=item['alias'] or address[:10]+'…'+address[-6:]
            for col,text in enumerate((str(n+1),name,__import__('nee_client.game_display',fromlist=['compact_amount']).compact_amount(item['net'],value['decimals']))):
                cell=QTableWidgetItem(text);font=cell.font();font.setBold(n<5);cell.setFont(font);cell.setData(Qt.UserRole,address);cell.setToolTip(safe_tooltip(address));self.table.setItem(n,col,cell)
        self.registry_ok=bool(value.get('app') and value['app'].get('enabled'));self.values.update(value.get('app') or {});self.values['app_id']=self.app_id
        self.registry_error=None if value.get('app') else 'APP_NOT_FOUND';self.retry_insights=not bool(value.get('app'))
        row=dict(value['daily'])
        if self.live_daily and self.live_daily['date']==value['date']:row.update({k:self.live_daily[k] for k in ('earned','spent')})
        fmt=lambda x:__import__('nee_client.game_display',fromlist=['compact_amount']).compact_amount(x,value['decimals'])
        if row.get('available'):
            lines=[
                tr('1アカウントあたり・1日'),
                tr('獲得できるNEECO：最大{0} （{1} / {0}）',fmt(row['account_daily_reward_cap']),fmt(row['earned'])),
                tr('使用できるNEECO：最大{0} （{1} / {0}）',fmt(row['account_daily_spend_cap']),fmt(row['spent'])),
            ]
            if not row.get('complete'):lines.append(tr('集計開始日以降の記録です'))
            self.daily.setText('\n'.join(lines))
        else:
            self.daily.setText(self.daily.text().split('\n\n',1)[0]+'\n\n'+tr('今日の状況：集計開始前のため未取得'))
        self.values.update(value.get('app') or {});self.values['app_id']=self.app_id
        self.play_time.setText(tr('1プレイ：イージー・ノーマル 120秒 / 熊フェス 140秒（開始カウント別）') if self.app_id=='2' else tr('1プレイ：{0}分まで',self.values.get('max_play_seconds',3600)//60))
        coverage=value.get('coverage');start=value.get('period_started') or {}
        first=datetime.fromtimestamp(start['timestamp'],timezone(timedelta(hours=9))).date().isoformat() if start.get('timestamp') else tr('集計開始')
        rank_note=(tr('この年は未記録です。') if coverage=='unrecorded' else
                   tr('{0}以降の成績です。',first) if coverage=='partial' else
                   tr('成績はありません。') if not value['items'] else
                   tr('獲得−使用＋返金。クリックで公開アドレスをコピー。'))
        self.rank_state.setText(rank_note+' / '+tr('確定高さ {0}',value['height']))
        if self.owner.controller.environment not in ('test','production'):self.state_label.setText(tr('このネットワークではゲームを開始できません。'))
        self.refresh_launch()
        if self.registry_ok:self.start_entry()
    def failed(self,code):
        if self.closing:return
        self.registry_ok=False
        self.registry_error=code;self.retry_insights=True
        self.rank_state.setText(tr('このゲームは未登録です。') if code=='APP_NOT_FOUND' else tr('取得できませんでした。 {0}',code))
        self.daily.setText(self.daily.text().split('\n\n',1)[0]+'\n\n'+tr('今日の状況：未取得'))
        # Unregistered games never obtain a start button.
        self.refresh_launch()
    def read_finished(self):
        if self.closing:self.close_timer.start(0);return
        if self.starting:
            self.queue_start()
            return
        if self.pending_year is not None:self.pending_year=None;self.fetch_timer.start(0)
        elif self.retry_insights:self.fetch_timer.start(1000*getattr(self.read_worker,'retry_after',15))
        self.refresh_launch()
    def copy_address(self,row,col):
        item=self.table.item(row,col)
        if item:self.owner.call('copy',text=item.data(Qt.UserRole))
    def start(self):
        if (self.closing or self.starting or self.package_busy or not self.launch.isEnabled()
                or self.owner.game_page or self.owner.game_window is not self):
            return
        if self.package_mode and self.launch.isEnabled():
            if self.entry_worker:self.entry_worker.stop.set()
            self.package_busy=True;self.package_progress_bar.setFormat(tr('ダウンロード中 %p%'));self.package_progress_bar.setValue(0);self.package_progress_bar.show()
            self.launch.setText(tr('ダウンロード中 0%'));self.launch.setEnabled(False)
            self.launch_status.setText(tr('ダウンロード中 0%（接続・最新バージョンを確認しています…）'));self.launch_status.show()
            self.package_start_timer.start(0);return
        if not self.allowed():
            self.refresh_launch()
            return
        self.starting = True
        self.launch_phase = 'waiting'
        self.show_starting()
        self.fetch_timer.stop()
        for worker in (self.read_worker, self.entry_worker):
            if worker and worker.isRunning():
                worker.stop.set()
        self.queue_start()

    def show_starting(self):
        self.launch.setEnabled(False)
        self.launch.setText(tr('ゲームを起動しています…'))
        self.launch_status.setText(tr('ゲームデータを確認しています。しばらくお待ちください。')
                                   if self.launch_phase == 'checking'
                                   else tr('ゲームを起動しています。お待ちください。'))
        self.launch_status.show()

    def queue_start(self):
        # Both readers can finish in the same event loop turn.
        if (self.closing or self.launch_phase != 'waiting' or self.game_start_timer.isActive()
                or any(w and w.isRunning() for w in (self.read_worker, self.entry_worker, self.package_worker))):
            return
        self.game_start_timer.start(0)

    def make_start_worker(self):
        return None  # Built-in game.

    def launch_allowed(self):
        return (not self.closing and self.owner.game_window is self and not self.owner.game_page
                and self.allowed(during_start=True))

    def continue_start(self):
        if self.closing or self.launch_phase != 'waiting':
            return
        if not self.launch_allowed():
            self.reset_launch()
            return
        self.launch_phase = 'checking'
        self.show_starting()
        try:
            self.verify_worker = self.make_start_worker()
            if self.verify_worker:
                self.verify_worker.finished.connect(self.open_checked_game)
                self.verify_worker.start()
                return
        except Exception:
            self.reset_launch()
            self.owner.information(tr('ゲーム'), tr('ゲームデータを確認してください。'))
            return
        self.open_checked_game()

    def open_checked_game(self):
        if self.closing:
            self.close_timer.start(0)
            return
        if self.launch_phase != 'checking':
            return
        # Keep the gate closed through nested event loops (sound consent etc.).
        self.launch_phase = 'opening'
        from shiboken6 import isValid
        try:
            if not self.launch_allowed():
                return
            worker = self.verify_worker
            if worker and not worker.matches(self):
                return
            if worker and not worker.package:
                self.owner.information(tr('ゲームデータを確認してください'), worker.error_code)
                return
            self.show_starting()
            self.owner.start_game({**self.values, '_recover_only': self.recoverable})
        finally:
            if isValid(self) and not self.closing and self.owner.game_window is self:
                self.reset_launch()

    def reset_launch(self):
        if self.verify_worker:
            self.verify_worker.deleteLater()
            self.verify_worker = None
        self.launch_phase = None
        self.starting = False
        self.resume_entry_checks()
        self.refresh_launch()

    def resume_entry_checks(self):
        self.start_entry()
    def begin_package_install(self):
        if self.closing or not self.package_busy:return
        try:
            self.package_worker=self.make_package_worker()
            self.package_worker.progress.connect(self.package_progress)
            self.package_worker.value.connect(self.package_complete)
            self.package_worker.failed.connect(self.package_failed)
            self.package_worker.finished.connect(self.read_finished);self.package_worker.start()
        except Exception as error:self.package_failed(getattr(error,'code','GAME_PACKAGE_FAILED'))
    def make_package_worker(self):
        from .game_runtime import PackageInstallWorker
        c=self.owner.controller
        return PackageInstallWorker(self.owner.root,self.app_id,self,profile=c.settings['networks'][c.environment],environment=c.environment)
    def package_progress(self,n,total):
        percent=min(99,max(0,n*100//max(1,total)));self.package_progress_bar.setValue(percent)
        text=tr('検証・展開中 99%') if n>=total else tr('ダウンロード中 {0}%',percent)
        self.launch.setText(text);self.launch.setEnabled(False);self.package_progress_bar.setFormat(tr('検証・展開中 %p%' if n>=total else 'ダウンロード中 %p%'))
        self.launch_status.setText(tr('検証・展開しています…（99%）') if n>=total else tr('{0}（{1} / {2} bytes）',text,format(n,','),format(total,',')));self.launch_status.show()
    def package_complete(self,value=None):
        self.package_busy=False;self.package_progress_bar.setValue(100);self.package_progress_bar.setFormat(tr('導入完了 100%'))
        self.package_state={};self.entry_at=0
        if self.entry_worker:self.entry_worker.stop.set()
        self.fetch_timer.start(0)
    def package_failed(self,code):
        self.package_busy=False
        self.package_progress_bar.setFormat(tr('失敗 / %p%'))
        self.package_state={'error':code};self.refresh_package()
    def start_entry(self):
        c=self.owner.controller;profile=c.settings['networks'][c.environment]
        if self.closing or self.starting or not self.registry_ok or self.entry_worker and self.entry_worker.isRunning() or not c.wallet or not all(profile.get(k) for k in ('chain_id','core_public_key','genesis_hash')):return
        from .game_runtime import EntryWorker
        self.entry_worker=EntryWorker(c.environment,profile,c.wallet,self.app_id,self);self.entry_worker.value.connect(self.entry_received);self.entry_worker.failed.connect(self.entry_failed);self.entry_worker.finished.connect(self.read_finished)
        if hasattr(self.entry_worker,'checking'):self.entry_worker.checking.connect(self.refresh_launch)
        self.entry_worker.start();self.refresh_launch()
    def entry_received(self,value):
        if self.closing:return
        self.entry_error=None
        from .nlsc_client import entry_text,live_daily
        if 'availability' in value:
            self.latest_game_version=(value.get('module') or {}).get('version')
            self.package_state=value.get('package_state',{})
            p=value.get('play');self.recoverable=False
            if p:
                from .slot_journal import pending_path
                from .package_runtime import journal
                from .game_packages import read_json
                c=self.owner.controller
                path=(pending_path(c.settings['networks'][c.environment]['chain_id'],c.wallet.account,c.environment) if self.app_id=='1' else journal(self.app_id,c.settings['networks'][c.environment]['chain_id'],c.wallet.account,c.environment)).with_name('session.json')
                try:self.recoverable=read_json(path).get('play_id')==p['play_id']
                except Exception:pass
                if not self.recoverable:
                    try:self.recoverable=read_json(path.with_name('lease.json')).get('session_id')==p['session_id']
                    except Exception:pass
            prior=self.live_daily;self.live_daily=live_daily(value);value=value['availability']
            if self.selected_year in self.data_cache:
                cached=self.data_cache[self.selected_year]
                if self.live_daily:self.show_data(cached)
                elif prior and not (self.read_worker and self.read_worker.isRunning()):self.fetch_timer.start(0)
        self.availability=value;self.entry_at=__import__('time').monotonic();self.maintenance.setText(entry_text(value));self.maintenance.setStyleSheet('color:'+('#c33b3b' if value['code'] in ('MAINTENANCE_EXTENDED','RECOVERY_REQUIRED','CLOCK_ROLLBACK') else '#bd6b00'))
        count,limit=value['players'],value['max_players'];full=count>=limit
        self.players.setText(tr('同時プレイヤー数　{0} / 最大 {1} 人迄',tr('フル') if full else tr('{0} 人',count),limit))
        self.players.setStyleSheet('color:'+('#c33b3b' if full else '#bd6b00' if (limit-count)*5<limit else '#16375e'))
        self.refresh_launch()
    def entry_failed(self,code):
        if self.closing:return
        self.latest_game_version=None
        self.entry_error=code;self.entry_at=0;self.availability=None;self.players.setText(tr('同時プレイヤー数：未確認'))
        self.maintenance.setText(tr('NLサイドチェーンの状態：再確認中'));self.maintenance.setStyleSheet('color:#bd6b00')
        if code=='NLSC_NOT_CONFIGURED':self.maintenance.setText(tr('このゲームのNLサイドチェーンは未登録です。'))
        self.refresh_launch()
    def entry_age(self):
        if self.entry_at and __import__('time').monotonic()-self.entry_at>=25:self.entry_failed('STATE_STALE')
        else:self.refresh_launch()
    def detach_notices(self,*_):
        self.entry_timer.stop()
        if self.entry_worker:self.entry_worker.stop.set()
    def reject(self):
        # Escape normally skips closeEvent and could destroy a running QThread.
        if not self.closing:
            self.close()
        elif not any(w and w.isRunning() for w in self.workers()):
            super().reject()

    def workers(self):
        return self.read_worker, self.entry_worker, self.package_worker, self.verify_worker

    def closeEvent(self,event):
        self.closing=True
        self.launch.setEnabled(False)
        self.package_start_timer.stop();self.fetch_timer.stop()
        if hasattr(self,'game_start_timer'):self.game_start_timer.stop()
        waiting=False
        for worker in self.workers():
            if worker and worker.isRunning():worker.stop.set();waiting=True
        if waiting:
            self.launch.setText(tr('終了処理中…'))
            event.ignore()
            return
        self.entry_timer.stop()
        super().closeEvent(event)


def entry_failure_text(code):
    if code in ('NETWORK_ERROR','HTTP_ERROR','CORE_UNREACHABLE'):return tr('ネットワーク要確認：チェーンとの接続を確認してください。')
    if code=='GAME_MODULE_NOT_REGISTERED':return tr('使用するゲーム版を確認しています。お待ちください。')
    if code=='NLSC_NOT_CONFIGURED':return tr('このゲームのNLサイドチェーンは未登録です。管理者の設定が必要です。')
    if code in ('GAME_PRESENTATION_UNSUPPORTED','CLIENT_UPDATE_REQUIRED','NLSC_CLIENT_REQUIRED','CLIENT_API_REQUIRED','VERSION_MISMATCH'):return tr('クライアントの更新が必要です。最新のClientへ更新してください。')
    if code in ('NETWORK_ERROR','NODE_WAITING','CORE_BUSY','HTTP_ERROR','RETRY_WAIT','HTTP_CAPACITY','REQUEST_RATE_LIMIT','AUTH_RATE_LIMIT','ACCOUNT_RATE_LIMIT','ACCOUNT_CAPACITY'):return tr('サーバーとの接続を再確認しています。お待ちください。')
    if code=='STATE_STALE':return tr('最新の参加状況を確認しています。お待ちください。')
    return tr('ゲーム情報を確認できません。再確認しています。お待ちください。 ({0})',code)
