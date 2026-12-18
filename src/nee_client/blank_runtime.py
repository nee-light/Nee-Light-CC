"""Signed optional native game entry and shared process host."""
import re,time,threading
from PySide6.QtCore import Qt,QThread,Signal,QObject,QTimer
from PySide6.QtWidgets import QComboBox,QHeaderView,QWidget,QVBoxLayout,QLabel,QPushButton,QTableWidgetItem
from nee_core.protocol import require,CoreError
from . import model
from .game_display import arcade_limits, compact_amount, daily_limits, limits, localized_limits
from .blackjack_link import FEATURE as BLACKJACK_FEATURE, blackjack_ranking, read_blackjack
from .game_packages import PreviewPackages,read_json
from .game_runtime import PackageInstallWorker
from .game_window import GameWindow, purchase_wait_text
from .widgets import label,Art,column,safe_tooltip,game_menu_bar
from .language import tr

from .game_catalogue import preview
from .g08_link import API as G08_API, FEATURE as G08_FEATURE, read_profile as g08_profile, read_ranking as g08_ranking
from .norkanoid_link import API as NORKANOID_API, FEATURE as NORKANOID_FEATURE, CURRENT_RULES, read_profile, read_ranking

def status(session,profile,wallet):
    value=session.api('GET','/api/v1/client/game-status',retry=False)
    require(value.get('account')==wallet.account and value.get('chain_id')==profile['chain_id'],'WRONG_CHAIN')
    require(type(value.get('height')) is int and value['height']>=0 and type(value.get('timestamp')) is int,'GAME_DATA_INVALID')
    require(type(value.get('decimals')) is int and 0<=value['decimals']<=18 and type(value.get('balance')) is str and re.fullmatch('[0-9]{1,78}',value['balance']),'GAME_DATA_INVALID')
    require(value.get('code') in ('RUNNING','NODE_WAITING'),'CORE_NOT_READY')
    return value

class BlankEntryWorker(QThread):
    value=Signal(dict);failed=Signal(str)
    def __init__(self,root,environment,profile,wallet,parent=None,year=0,aid='2',song='sunny-steps'):
        super().__init__(parent);self.root=root;self.environment=environment;self.profile=dict(profile);self.wallet=wallet;self.stop=threading.Event();self.year=year;self.aid=aid;self.song=song
    def run(self):
        session=None
        try:
            require(preview(self.aid,self.environment),'GAME_PREVIEW_SCOPE')
            from .game_runtime import connect
            session=connect(self.environment,self.profile,self.wallet,self.stop)
            network=status(session,self.profile,self.wallet)
            if self.stop.is_set():return
            manager=PreviewPackages(self.root,profile=self.profile,environment=self.environment)
            installed=None
            try:
                installed=manager.installed(self.aid);latest=manager.check(self.aid,self.stop.is_set)
                package={'latest':latest,'installed':installed['version'] if installed else None,'ready':bool(installed and installed['hash']==latest['sha256'])}
                from .game_packages import LOCAL_RUNTIME
                if latest['runtime']==LOCAL_RUNTIME:package.update(error='GAME_UPDATE_REQUIRED',ready=False)
            except Exception as error:
                package={'error':getattr(error,'code','GAME_PACKAGE_FAILED'),'installed':installed['version'] if installed else None}
            from .package_runtime import journal
            recovery_path=journal(self.aid,self.profile['chain_id'],self.wallet.account,self.environment)
            local_recovery=any(recovery_path.with_name(n).exists() for n in ('pending.json','session.json','package.json','lease.json'))
            if local_recovery and recovery_path.with_name('package.json').exists():
                pinned=manager.installed(self.aid,read_json(recovery_path.with_name('package.json'))['hash'])
                saved=read_json(pinned['path']/'installed.json')['manifest']['body']
                package={'latest':saved,'installed':pinned['version'],'ready':True,'recovery':True}
            elif local_recovery and installed:
                saved=read_json(installed['path']/'installed.json')['manifest']['body']
                package={'latest':saved,'installed':installed['version'],'ready':True,'recovery':True}
            payload={'network':network,'package_state':package}
            if self.aid=='3':
                profile=session.api('GET','/api/v1/arcade/3/profile',retry=False)
                ranks=session.api('GET','/api/v1/arcade/3/ranking',retry=False)
                require(profile.get('app_id')==ranks.get('app_id')=='3' and type(ranks.get('items')) is list
                        and len(ranks['items'])<=50,'GAME_DATA_INVALID')
                payload.update(arcade=profile, ranks=ranks['items'])
            if self.aid == '5':
                supported = session.info.get('client_features', {}).get(BLACKJACK_FEATURE) is True
                payload['blackjack'] = read_blackjack(session, self.profile, self.wallet.account) if supported else None
                payload['ranks'] = blackjack_ranking(session, self.profile, self.wallet.account) if supported else []
            if self.aid == '6':
                from .quiz_link import FEATURE, read_quiz
                supported = session.info.get('client_features', {}).get(FEATURE) is True
                payload['quiz'] = None
                if supported:
                    try:
                        payload['quiz'] = read_quiz(session, self.profile, self.wallet.account, include_ranking=True)
                    except CoreError as error:
                        payload['quiz_error'] = error.code
            if self.aid=='9':
                from .g09_link import read_entry
                payload['g09'],payload['g09_aliases']=read_entry(
                    session,self.profile['chain_id'],self.wallet.account,self.stop)
            if self.aid == '8':
                chain = self.profile['chain_id']
                supported = session.info.get('client_features', {}).get(G08_FEATURE) is True
                profile = g08_profile(session, chain, self.wallet.account) if supported else None
                payload['g08'] = profile
                payload['g08_song'] = self.song
                payload['g08_ranks'] = g08_ranking(session, chain, self.song) if profile and self.song in profile['songs'] else []
            if self.aid == '7':
                supported = session.info.get('client_features', {}).get(NORKANOID_FEATURE) is True
                payload['norkanoid'] = read_profile(session, self.profile['chain_id'], self.wallet.account) if supported else None
                payload['norkanoid_ranks'] = read_ranking(session, self.profile['chain_id']) if supported else []
            if (package.get('latest') or {}).get('contract_hash'):
                from .nlsc_client import snapshot,check_compatibility
                check_compatibility(session.info);require(session.info.get('compatibility',{}).get('action_replay')==1,'CLIENT_UPDATE_REQUIRED')
                b=snapshot(session.api('GET','/api/v1/client/nlsc/2'),self.profile,self.wallet.account,'2')
                require(local_recovery or b.get('module_hash')==package['latest']['contract_hash'],'GAME_PACKAGE_MODULE_MISMATCH')
                insights=session.api('GET','/api/v1/client/app-insights?app_id=2&namespace=app&year='+str(self.year),retry=False)
                require(insights.get('chain_id')==self.profile['chain_id'] and insights.get('account')==self.wallet.account and insights.get('app_id')=='2','WRONG_CHAIN')
                payload.update(finance=b,insights=insights)
            if not self.stop.is_set():self.value.emit(payload)
        except Exception as error:
            if not self.stop.is_set():self.failed.emit(getattr(error,'code','NETWORK_ERROR'))
        finally:
            if session:session.close()

class BlankInstallWorker(PackageInstallWorker):
    def package_manager(self):return PreviewPackages(self.root,profile=self.profile,environment=self.environment)

class BlankWindow(GameWindow):
    def __init__(self,owner,game):
        self.last_package_error=None
        super().__init__(owner,game)
        self.setObjectName('kuma-blank-entry')
        layout=self.details.widget().layout()
        from .game_catalogue import banner
        self.banner=Art(banner(owner.root,self.app_id,'header'),105);self.banner.setMaximumWidth(340);self.banner.setObjectName('game-header-banner');layout.insertWidget(0,self.banner,0,Qt.AlignLeft)
        self.daily.setText(daily_limits('990', '990'))
        self.players.hide()
        self.play_time.setText(tr('1プレイ：イージー・ノーマル 120秒 / 熊フェス 140秒（開始カウント別）'))
        rules=self.findChild(QLabel,'game-rules');rules.setText(tr('途中終了・画面を閉じる・異常終了では、参加NEECOが没収されます。'));rules.setStyleSheet('color:#b63131;font-size:12px;')
        self.year_button.setEnabled(False);self.year_button.setText(tr('未実装'))
        for name in ('ranking-all','ranking-previous-year'):
            for b in self.findChildren(__import__('PySide6.QtWidgets',fromlist=['QPushButton']).QPushButton,name):b.setEnabled(False)
        self.rank_state.setText(tr('ランキングを確認しています。'))
        self.maintenance.setText(tr('接続と配信バージョンを確認しています。'));self.registry_ok=True
        if self.app_id in ('3', '4', '5', '6', '7', '8', '9'):
            self.year_button.hide()
            for control in self.findChildren(QPushButton):
                if control.objectName() in ('ranking-all', 'ranking-previous-year'):
                    control.hide()
        if self.app_id=='9':
            self.daily.setText('参拝無料　お賽銭は任意で1 NEECO')
            self.play_time.setText('おみくじ 全100種類')
            rules.setText('賽銭の有無で結果は変わりません。')
            self.period.setText('参拝日数')
            self.table.setHorizontalHeaderLabels([tr('順位'),tr('エイリアス / アドレス'),tr('日数')])
            self.g09_enabled=False
        if self.app_id=='3':
            self.setObjectName('wildingdog-entry')
            self.daily.setText(localized_limits(arcade_limits(False, separator='\n')) if tr('ゲーム') != 'ゲーム' else arcade_limits(False))
            self.play_time.setText(tr('STAGE 1〜7、Ex STAGE / 最大3周'))
            rules.setText(tr('周回は追加費用なし。スコアランキングは自己ベスト1件です。'))
            self.period.setText(tr('最高スコア'))
            self.table.setHorizontalHeaderLabels([tr('順位'),tr('アドレス / エイリアス'),tr('最高スコア')])
        elif self.app_id == '4':
            self.setObjectName('sanma-entry')
            self.daily.hide()
            self.play_time.hide()
            rules.hide()
            self.panel_heading.setText(tr('友人戦（オンライン） 卓状況'))
            self.period.hide()
            self.table.setObjectName('friend-table-status')
            self.table.cellClicked.disconnect(self.copy_address)
            self.table.setHorizontalHeaderLabels([tr('卓'), tr('状況'), tr('着席')])
            self.table.setRowCount(5)
            for index in range(5):
                for column, text in enumerate((str(index + 1), tr('未確認'), '—')):
                    self.table.setItem(index, column, QTableWidgetItem(text))
            self.rank_state.setText(tr('ゲーム内で友人戦の卓を選べます。'))
        elif self.app_id == '5':
            from .shared_assets import history_art_path
            from PySide6.QtGui import QIcon
            self.setWindowIcon(QIcon(str(history_art_path(owner.root, 'game-5'))))
            self.setObjectName('windog21-entry')
            self.blackjack_enabled = False
            self.blackjack_start_status = tr('Coreに未登録')
            self.daily.setText(limits(self.values))
            self.players.setText(tr('{0}/50人（同時プレイ制限）', '—'))
            self.players.show()
            self.play_time.setText(tr('操作時間：40秒。時間切れでスタンドします。'))
            rules.setText(tr('受取額（デポジット込み）\nブラックジャック 1.4 / 17以下で勝利 1.0 / 通常勝利 0.8 / 引き分け 0.2 NEECO'))
            rules.setStyleSheet('font-size:12px;')
            self.period.setText(tr('通算収支'))
            self.table.setHorizontalHeaderLabels([tr('順位'), tr('アドレス / エイリアス'), tr('通算収支 (NEECO)')])
            self.table.setColumnWidth(2, max(100, self.table.horizontalHeader().sectionSizeHint(2)))
        elif self.app_id == '6':
            from .shared_assets import history_art_path
            from PySide6.QtGui import QIcon
            self.setWindowIcon(QIcon(str(history_art_path(owner.root, 'game-6'))))
            self.setObjectName('guruguru-quiz-entry')
            self.quiz_enabled = False
            self.quiz_error = None
            self.quiz_entry = None
            self.daily.setText(limits(self.values))
            self.play_time.hide()
            rules.hide()
            self.period.hide()
            self.table.setHorizontalHeaderLabels([tr('順位'), tr('アドレス / エイリアス'), tr('クリアレコード')])
            header = self.table.horizontalHeader()
            header.setSectionResizeMode(1, QHeaderView.Interactive)
            self.table.setColumnWidth(1, 158)
            header.setSectionResizeMode(2, QHeaderView.Stretch)
            self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
            self.detail_row.setStretch(1, 2)
            self.resize(1050, 560)
        elif self.app_id == '7':
            from .shared_assets import history_art_path
            from PySide6.QtGui import QIcon
            self.setWindowIcon(QIcon(str(history_art_path(owner.root, 'game-7'))))
            self.setObjectName('norkanoid-entry')
            self.maintenance.setText(tr('メインチェーンの接続を確認しています。'))
            self.norkanoid_enabled = False
            self.daily.setText(tr('出撃料 1機 0.5 NEECO（1〜5機） / 全ステージクリア 21 NEECO'))
            self.play_time.setText(tr('メインチェーン'))
            rules.setText(tr('途中終了した出撃の出撃料は返却されません。'))
            self.period.setText(tr('最高スコア'))
            self.table.setHorizontalHeaderLabels([tr('順位'),tr('アドレス / エイリアス'),tr('最高スコア')])
        elif self.app_id == '8':
            self.setObjectName('neco-neko-dance-entry')
            self.g08_enabled = False
            self.g08_song = 'sunny-steps'
            self.g08_songs = QComboBox()
            self.g08_songs.setAccessibleName(tr('ランキングの曲'))
            self.g08_songs.currentIndexChanged.connect(self.g08_pick)
            ranking = self.table.parentWidget().layout()
            ranking.insertWidget(ranking.indexOf(self.table), self.g08_songs)
            self.period.setText(tr('曲別の最高スコア'))
            self.daily.setText(tr('デポジット 2.1 NEECO / 3プレイから開始'))
            self.play_time.setText(tr('デポジット成立から最大{0}分。時間制限に達するとセッションが終了します。',
                                      self.values.get('max_play_seconds', 3600) // 60))
            rules.hide()
            self.table.setHorizontalHeaderLabels([tr('順位'), tr('アドレス / エイリアス'), tr('最高スコア')])

    def g08_pick(self, _index):
        song = self.g08_songs.currentData()
        if song and self.g08_song != song:
            self.g08_song = song
            self.table.setRowCount(0)
            self.rank_state.setText(tr('取得しています…'))
            self.fetch_timer.start(0)

    def show_g08_ranking(self, value):
        profile = value['g08']
        self.g08_enabled = bool(profile and profile['enabled'])
        self.recoverable = bool(self.package_state.get('recovery'))
        if not profile:
            self.rank_state.setText(tr('Coreに未登録'))
            return
        if self.g08_songs.count() == 0:
            previous = self.g08_songs.blockSignals(True)
            for slug, title in profile['songs'].items():
                self.g08_songs.addItem(title, slug)
            self.g08_songs.setCurrentIndex(self.g08_songs.findData(self.g08_song))
            self.g08_songs.blockSignals(previous)
        if value['g08_song'] != self.g08_song:
            return
        rows = value['g08_ranks']
        self.table.setRowCount(len(rows))
        for index, entry in enumerate(rows):
            address = entry['account']
            for column, title in enumerate((str(entry['rank']), entry['alias'] or address, f"{entry['score']:,}")):
                cell = QTableWidgetItem(title)
                cell.setData(Qt.UserRole, address)
                if column == 1:
                    cell.setToolTip(safe_tooltip(address))
                self.table.setItem(index, column, cell)
        record = profile['records'].get(self.g08_song)
        self.rank_state.setText(tr('自己ベスト：{0}', f"{record['best']:,}") if record else tr('記録なし'))

    def start_entry(self):pass
    def fetch(self):
        if self.closing or self.starting or self.package_busy or self.package_worker and self.package_worker.isRunning() or self.read_worker and self.read_worker.isRunning():return
        c=self.owner.controller
        if not preview(self.app_id,c.environment) or not c.wallet:
            self.entry_error='WALLET_MISSING';self.refresh_launch();return
        if self.read_worker:self.read_worker.deleteLater()
        self.read_worker=BlankEntryWorker(self.owner.root,c.environment,c.settings['networks'][c.environment],c.wallet,self,year=self.selected_year,aid=self.app_id,song=getattr(self,'g08_song','sunny-steps'))
        self.read_worker.value.connect(self.received);self.read_worker.failed.connect(self.failed);self.read_worker.finished.connect(self.read_finished);self.read_worker.start();self.refresh_launch()
    def received(self,value):
        if self.closing:return
        self.entry_error=None;self.entry_at=time.monotonic();self.package_state=value['package_state']
        self.maintenance.setText(tr('チェーン接続を確認済み / 確定高さ {0}',value['network']['height']))
        if self.app_id=='3':
            profile=value['arcade'];self.arcade_enabled=profile['enabled'] and profile['supported']
            latest=self.package_state.get('latest') or {}
            from .game_packages import version_tuple
            supports_bonus = (profile.get('rules_version')==2 and bool(latest.get('version'))
                              and version_tuple(latest['version']) >= (0, 6, 1))
            self.daily.setText(localized_limits(arcade_limits(supports_bonus, separator='\n')) if tr('ゲーム') != 'ゲーム' else arcade_limits(supports_bonus))
            self.arcade_start_status = tr('ゲーム停止中' if profile['supported'] else 'Coreに未登録')
            self.recoverable=bool(self.package_state.get('recovery'))
            self.players.setText(tr('接続中の人数：{0}',profile.get('players',0)));self.players.show()
            rankings=value['ranks'][:21];self.table.setRowCount(len(rankings))
            for index,rank in enumerate(rankings):
                address=rank['account']
                name=rank.get('alias') or address
                for column,text in enumerate((str(rank['rank']),name,str(rank['score']))):
                    cell=QTableWidgetItem(text)
                    cell.setData(Qt.UserRole,address)
                    if column==1:cell.setToolTip(safe_tooltip(address))
                    self.table.setItem(index,column,cell)
            self.rank_state.setText(tr('自己ベスト：{0}',profile.get('best_score',0)))
        if self.app_id=='4':
            self.recoverable=bool(self.package_state.get('recovery'))
        if self.app_id == '5':
            self.show_blackjack(value['blackjack'], value['ranks'])
        if self.app_id == '6':
            quiz = value.get('quiz') or {}
            self.quiz_enabled = bool(quiz.get('enabled'))
            self.quiz_error = value.get('quiz_error')
            self.quiz_entry = (value['network'], quiz) if self.quiz_enabled else None
            self.state_label.setText(tr('G06の接続を確認してください。 ({0})', self.quiz_error)
                                     if self.quiz_error else '')
            run = quiz.get('round') or {}
            self.recoverable = bool(self.package_state.get('recovery') or run.get('phase') in ('wheel', 'playing'))
            self.show_quiz_ranking(quiz.get('ranking'))
        if self.app_id=='9':
            self.recoverable=bool(self.package_state.get('recovery'))
            self.g09_enabled=value['g09']['enabled']
            rows=value['g09']['ranks'][0]
            self.table.setRowCount(len(rows))
            aliases=value.get('g09_aliases',{})
            for i,(address,days) in enumerate(rows):
                for j,v in enumerate((str(i+1),aliases.get(address) or address,str(days))):
                    cell=QTableWidgetItem(v)
                    cell.setData(Qt.UserRole,address)
                    if j==1:
                        cell.setToolTip(safe_tooltip(address))
                    self.table.setItem(i,j,cell)
            self.rank_state.setText('参拝日数 上位10件')
        if self.app_id == '8':
            self.show_g08_ranking(value)
        if self.app_id == '7':
            profile = value['norkanoid'] or {}
            self.norkanoid_enabled = bool(profile.get('enabled') and profile.get('decimals', 0) > 0)
            if profile:
                stages = 21 if profile.get('rules') == CURRENT_RULES else 10
                self.play_time.setText(tr('全{0}ステージ / メインチェーン', stages))
                fee = tr('出撃料 1機 0.5 NEECO（1〜5機） / 全ステージクリア 21 NEECO')
                if stages == 21:
                    fee += '\n' + tr('ゲーム全体の1日報酬上限 63 NEECO（3回分）')
                self.daily.setText(fee)
            self.recoverable = bool(self.package_state.get('recovery'))
            rows = value['norkanoid_ranks']
            self.table.setRowCount(len(rows))
            for index, row in enumerate(rows):
                address = row['account']
                for column, text in enumerate((str(row['rank']), row['alias'] or address, f"{row['score']:,}")):
                    cell = QTableWidgetItem(text)
                    cell.setData(Qt.UserRole,address)
                    if column == 1:
                        cell.setToolTip(safe_tooltip(address))
                    self.table.setItem(index,column,cell)
            self.rank_state.setText(tr('自己ベスト：{0}', profile['best']) if profile else tr('Coreに未登録'))
        if 'finance' in value:
            for name in ('ranking-all','ranking-previous-year'):
                for button in self.findChildren(__import__('PySide6.QtWidgets',fromlist=['QPushButton']).QPushButton,name):button.setEnabled(True)
            self.show_data(value['insights']);self.entry_received({**value['finance'],'package_state':self.package_state});self.recoverable=self.recoverable or bool(self.package_state.get('recovery'));self.players.show()
            self.play_time.setText(tr('1プレイ：イージー・ノーマル 120秒 / 熊フェス 140秒（開始カウント別）'))
        self.refresh_launch()
    def show_blackjack(self, profile, ranks):
        hand = (profile or {}).get('round')
        self.recoverable = bool(self.package_state.get('recovery') or hand and hand['phase'] != 'finished')
        self.blackjack_enabled = bool(profile and profile['enabled'])
        self.blackjack_start_status = tr('ゲーム停止中' if profile is not None else 'Coreに未登録')
        self.players.setText(tr('{0}/50人（同時プレイ制限）', profile['players'] if profile is not None else '—'))
        self.table.setRowCount(len(ranks))
        for index, rank in enumerate(ranks):
            address = rank['account']
            for column, text in enumerate((str(rank['rank']), rank['alias'] or address, compact_amount(rank['net'], 2))):
                cell = QTableWidgetItem(text)
                cell.setData(Qt.UserRole, address)
                if column == 1:
                    cell.setToolTip(safe_tooltip(address))
                self.table.setItem(index, column, cell)
        self.rank_state.setText(tr('Coreに未登録' if profile is None else
                                   '登録済みのランキングはありません。' if not ranks else '通算収支'))
    def show_quiz_ranking(self, ranks):
        self.table.setRowCount(len(ranks or ()))
        for index, row in enumerate(ranks or ()):
            address = row['account']
            for column, value in enumerate((str(row['rank']), row['alias'] or address, row['record'])):
                cell = QTableWidgetItem(value)
                cell.setData(Qt.UserRole, address)
                if column == 1:
                    cell.setToolTip(safe_tooltip(address))
                self.table.setItem(index, column, cell)
        self.rank_state.setText('' if ranks else tr(
            'ランキングを取得できません。' if ranks is None else 'クリアレコードはまだありません。'))
    def failed(self,code):
        if self.closing:return
        self.entry_error=code;self.entry_at=0;self.refresh_launch()
    def read_finished(self):
        if self.closing:self.close_timer.start(0);return
        if self.starting:
            self.queue_start()
            return
        immediate = self.sender() is self.package_worker or (
            self.app_id == '8' and isinstance(self.sender(), BlankEntryWorker)
            and self.sender().song != self.g08_song)
        self.fetch_timer.start(0 if immediate else 15000);self.refresh_launch()
    def allowed(self, *, during_start=False):
        c=self.owner.controller
        finance_ok=not (self.package_state.get('latest') or {}).get('contract_hash') or bool(self.availability and (self.availability.get('start_allowed') or self.availability['code'] in ('MAINTENANCE','MAINTENANCE_EXTENDED','START_RESTRICTED') or self.recoverable))
        arcade_ok=self.app_id!='3' or self.recoverable or getattr(self,'arcade_enabled',False) or not self.package_state.get('ready')
        blackjack_ok=self.app_id!='5' or self.recoverable or self.blackjack_enabled or not self.package_state.get('ready')
        quiz_ok = (self.app_id != '6' or not self.package_state.get('ready')
                   or not self.quiz_error and (self.recoverable or self.quiz_enabled))
        norkanoid_ok = (self.app_id != '7' or not self.package_state.get('ready')
                        or self.recoverable or self.norkanoid_enabled)
        g08_ok = self.app_id != '8' or self.recoverable or self.g08_enabled or not self.package_state.get('ready')
        return bool((self.app_id!="9" or self.g09_enabled or self.recoverable or not self.package_state.get("ready")) and g08_ok and norkanoid_ok and quiz_ok and blackjack_ok and arcade_ok and finance_ok and not self.closing and (during_start or not self.starting) and not self.package_busy and preview(self.app_id,c.environment) and c.wallet and not self.entry_error and self.entry_at and time.monotonic()-self.entry_at<35 and not c.foreground_busy() and c.pending is None and (not c.has_pending_activity() or self.recoverable) and not (self.package_worker and self.package_worker.isRunning()))
    def refresh_package(self):self.refresh_launch()
    def refresh_launch(self):
        if self.closing:return
        if self.starting:
            self.show_starting()
            return
        if self.package_busy:self.launch.setEnabled(False);return
        p=self.package_state;latest=p.get('latest');self.package_mode=None
        self.versions.setText(tr('現在のバージョン：{0} / 最新バージョン：{1}',p.get('installed') or tr('未導入'),latest['version'] if latest else tr('未確認')))
        if self.package_worker and self.package_worker.isRunning():
            self.launch.setText(tr('ダウンロード中'));self.launch.setEnabled(False);return
        self.launch.setEnabled(False)
        if self.entry_error or not self.entry_at or time.monotonic()-self.entry_at>=35:
            self.launch.setText(tr('ネットワーク要確認'));self.launch_status.setText(tr('チェーン接続を確認しています。')+(' ('+str(self.entry_error)+')' if self.entry_error else ''));return
        error=p.get('error')
        if error:
            self.launch.setText(tr('ゲーム更新待ち') if error=='GAME_UPDATE_REQUIRED' else tr('ゲームサーバーオフライン') if error=='GAME_SERVER_OFFLINE' else tr('Client更新が必要') if error in ('CLIENT_UPDATE_REQUIRED','GAME_RUNTIME_UNSUPPORTED') else tr('ゲームデータ要確認'))
            if error=='GAME_MANIFEST_ROLLBACK':
                self.launch_status.setText(tr('配信情報が以前に確認した版より古いため、サーバーの更新を待っています。'))
            else:
                self.launch_status.setText(error)
            return
        if not latest:self.launch.setText(tr('バージョンを確認中'));return
        if not p.get('ready'):
            self.package_mode='update' if p.get('installed') else 'download';self.launch.setText(tr('バージョンアップ') if self.package_mode=='update' else tr('ダウンロード'))
        else:self.launch.setText(tr('G06接続要確認') if self.app_id=='6' and self.quiz_error else
                                 tr('未完了の精算を確認') if self.recoverable else
                                 tr('Coreに未登録') if self.app_id=='6' and not self.quiz_enabled else
                                 tr('ゲーム停止中') if self.app_id=='9' and not self.g09_enabled else
                                 tr('ゲーム停止中') if self.app_id=='8' and not self.g08_enabled else
                                 tr('ゲーム停止中') if self.app_id=='7' and not self.norkanoid_enabled else
                                 self.blackjack_start_status if self.app_id=='5' and not self.blackjack_enabled else
                                 getattr(self,'arcade_start_status',tr('ゲーム停止中')) if self.app_id=='3' and not getattr(self,'arcade_enabled',False)
                                 else tr('スタート！'))
        self.launch.setEnabled(self.allowed())
        if self.last_package_error:
            status = tr('前回の導入に失敗しました：{0}', self.last_package_error)
        elif not p.get('ready'):
            status = tr('ゲームデータをダウンロードします。')
        elif self.app_id == '6' and self.quiz_error:
            status = ''
        else:
            status = tr('導入したゲームを開きます。')
        if not self.launch.isEnabled() and not self.recoverable:
            status=purchase_wait_text(self.owner.controller) or status
        self.launch_status.setText(status)
    def make_package_worker(self):
        c=self.owner.controller
        return BlankInstallWorker(self.owner.root,self.app_id,self,profile=c.settings['networks'][c.environment],environment=c.environment)
    def start(self):
        if self.package_mode:
            self.last_package_error = None
        elif not self.package_state.get('ready'):
            return
        super().start()

    def make_start_worker(self):
        return GameVerification(self)

    def resume_entry_checks(self):
        self.fetch_timer.start(0 if time.monotonic() - self.entry_at >= 35 else 15000)
    def package_complete(self,value=None):
        self.package_busy=False;self.last_package_error=None;self.package_progress_bar.setValue(100);self.package_progress_bar.setFormat(tr('導入完了 100%'))
        if value:self.package_state={'latest':value,'installed':value['version'],'ready':True}
        else:self.package_state={};self.entry_at=0
        self.fetch_timer.start(0)
    def package_failed(self,code):
        self.package_busy=False;self.last_package_error=code;self.package_progress_bar.setFormat(tr('失敗 / %p%'));self.package_state={**self.package_state,'error':code};self.refresh_launch()
    def entry_age(self):self.refresh_launch()

class BlankReadWorker(QThread):
    state=Signal(dict)
    def __init__(self,environment,profile,wallet,parent=None):
        super().__init__(parent);self.environment=environment;self.profile=dict(profile);self.wallet=wallet;self.stop=threading.Event();self.result_state=None
    def run(self):
        session=None
        try:
            require(self.environment in ('test', 'production'),'GAME_PREVIEW_SCOPE')
            while not self.stop.is_set():
                try:
                    if session is None:
                        from .game_runtime import connect
                        session=connect(self.environment,self.profile,self.wallet,self.stop)
                    value=status(session,self.profile,self.wallet)
                    if not self.stop.is_set():self.state.emit({'state':'active','network':value})
                except Exception as error:
                    if session:session.close();session=None
                    if not self.stop.is_set():self.state.emit({'state':'error','code':getattr(error,'code','NETWORK_ERROR')})
                self.stop.wait(15)
        finally:
            if session:session.close()
            self.result_state='closed'

class BlankSound(QObject):
    changed=Signal(bool,int)
    def __init__(self,settings,parent=None):
        super().__init__(parent);self.enabled=settings.get('enabled',False);self.volume=settings.get('volume',50)
    def settings(self,enabled,volume):self.enabled=bool(enabled);self.volume=volume;self.changed.emit(self.enabled,self.volume)

class BlankPage(QWidget):
    def __init__(self,owner,game,package):
        super().__init__(owner);self.owner=owner;self.game=game;self.package=package;self.at=0;self.last_network=None
        self.setObjectName('game-blank-page');box=QVBoxLayout(self);box.setContentsMargins(0,0,0,0);box.setSpacing(0)
        self.surface=QWidget();self.surface.setObjectName('game-empty-surface');self.surface.setStyleSheet('background:'+package['ui']['palette']['surface']+';');box.addWidget(self.surface,1)
        self.footer=label(tr('Nee Light Chain ○ 接続確認中 / — ブロック高 / ウォレット未取得'),12,name='game-network-footer');self.footer.setContentsMargins(8,6,8,6)
        colors=package['ui']['palette'];self.footer.setStyleSheet('background:'+colors['footer']+';color:'+colors['ink']+';font-size:12px;');box.addWidget(self.footer)
        self.sound=BlankSound(owner.controller.settings.get('sound',{}),self)
    def set_sound_enabled(self,on):
        from .slot_menu import set_enabled
        set_enabled(self.owner,self,on)
    def update_state(self,value):
        if value.get('state')=='active':
            self.at=time.monotonic();self.last_network=value['network'];v=self.last_network
            self.footer.setText('Nee Light Chain ● Online'+(' ('+v['code']+')' if v['code']!='RUNNING' else '')+tr(' / {0} ブロック高 / ウォレット {1} NEECO',v['height'],model.format_amount(v['balance'],v['decimals'])))
        else:self.at=0;self.footer.setText('Nee Light Chain ○ Offline / '+tr('接続を確認できません')+' ('+str(value.get('code','NETWORK_ERROR'))+')')
    def age(self):
        if self.at and time.monotonic()-self.at>=35:self.footer.setText(tr('Nee Light Chain ○ 再確認中 / 高さ・残高は前回取得値'));self.at=0
    def begin_close(self):pass
    def stop_audio(self):
        from .game_packages import cleanup
        cleanup()

def rules(owner):
    page=getattr(owner,'game_page',None)
    if page and callable(getattr(page,'rules',None)):return page.rules()

class GameVerification(QThread):
    """Verify local files without blocking UI delivery or receiving wallet keys."""
    def __init__(self, window):
        super().__init__(window)
        c = window.owner.controller
        self.root = window.owner.root
        self.environment = c.environment
        self.profile = dict(c.settings['networks'][c.environment])
        self.account = c.wallet.account
        self.aid = window.app_id
        self.recover = window.recoverable
        self.stop = threading.Event()
        self.package = None
        self.error_code = 'GAME_PACKAGE_INVALID'

    def matches(self, window):
        c = window.owner.controller
        return (not self.stop.is_set() and window.app_id == self.aid
                and c.environment == self.environment and c.wallet
                and c.wallet.account == self.account and self.recover == window.recoverable
                and self.profile == c.settings['networks'][self.environment])

    def run(self):
        from .diagnosis import event, failure_fields
        started = time.monotonic()
        event('game_verification_started', self.aid, startup=True)
        try:
            from .game_packages import cleanup
            require(preview(self.aid, self.environment), 'GAME_PREVIEW_SCOPE')
            cleanup()
            if self.stop.is_set():
                return
            pinned = None
            if self.recover:
                from .package_runtime import journal
                pin = journal(self.aid, self.profile['chain_id'], self.account,
                              self.environment).with_name('package.json')
                if pin.exists():
                    pinned = read_json(pin)['hash']
            manager = PreviewPackages(self.root, profile=self.profile, environment=self.environment)
            package = manager.installed(self.aid, pinned)
            require(package, 'GAME_PACKAGE_MISSING')
            latest = manager.state(self.aid)['manifest']
            require(self.recover or latest and latest['body']['sha256'] == package['hash'],
                    'GAME_UPDATE_REQUIRED')
            if not self.stop.is_set():
                self.package = package
                event('game_verification_ok', self.aid, startup=True,
                      elapsed_ms=int((time.monotonic() - started) * 1000))
        except Exception as error:
            self.error_code = getattr(error, 'code', 'GAME_PACKAGE_INVALID')
            event('game_verification_failed', self.aid, startup=True, **failure_fields(error))


def start_blank(owner,game):
    c = owner.controller
    aid = str(game['app_id'])
    window = owner.game_window
    if owner.game_page or not window or window.launch_phase != 'opening':
        return
    worker = window.verify_worker
    if (not worker or worker.aid != aid or worker.isRunning() or not worker.package
            or not worker.matches(window)):
        return
    package, recover = worker.package, worker.recover
    from .slot_menu import ask_sound,sound_dialog,set_enabled
    from .game_packages import MODULE_RUNTIME,BLANK_RUNTIME
    if package['ui']['runtime'] not in (MODULE_RUNTIME,BLANK_RUNTIME):return owner.information(tr('ゲームデータを更新してください'),'GAME_UPDATE_REQUIRED')
    quiz_entry = (getattr(owner.game_window, 'quiz_entry', None)
                  if package['ui'].get('api') == 'nee-game-host-6' else None)
    if not ask_sound(owner):
        return
    if owner.game_window is not window or window.closing or owner.game_page or not worker.matches(window):
        return
    try:c.pause_for_game(recovery=recover)
    except Exception:return owner.information(tr('ゲーム'),tr('処理と未確定結果を確認してから開始してください。'))
    if owner.game_window:owner.game_window.accept()
    for dialog in list(owner.explorers):dialog.close()
    for attr in ('history_window','transfer_window','manager_window','external_transfer_window'):
        dialog=getattr(owner,attr,None)
        if dialog:dialog.close()
    owner.game_host,body=column(spacing=0)
    bar = game_menu_bar(package['ui']['palette'])
    body.addWidget(bar)
    menu=bar.addMenu(tr('ゲーム'));leave=menu.addAction(tr('ゲームを閉じて戻る'));leave.setObjectName('game-return');leave.triggered.connect(owner.end_game)
    local=package['ui'].get('runtime')==MODULE_RUNTIME
    version=bar.addMenu('Version');info=version.addAction(package['ui']['title']+' '+package['version']);info.setEnabled(False);owner.game_version_action=info
    if local:
        from .game_process import ProcessGamePage
        try:page=owner.game_page=ProcessGamePage(owner,dict(game),package)
        except Exception as error:
            owner.game_host.deleteLater();owner.game_host=None;c.resume_after_game()
            return owner.information(tr('ゲーム素材を確認してください'),getattr(error,'code',str(error)))
    else:page=owner.game_page=BlankPage(owner,dict(game),package)
    if quiz_entry:
        from .quiz_link import public_profile
        network, profile = quiz_entry
        page.update_state({'quiz': {'action': 'status', 'code': 'OK', 'profile': public_profile(profile), 'reply': None}})
        page.update_state({'state': 'active', 'network': network})
    body.addWidget(page,1)
    sound=bar.addMenu(tr('サウンド'));toggle=sound.addAction('ON');toggle.setCheckable(True);toggle.setChecked(bool(page.sound.enabled and page.sound.volume>0));toggle.toggled.connect(page.set_sound_enabled)
    def sync(on,volume):
        old=toggle.blockSignals(True);toggle.setChecked(bool(on and volume>0));toggle.blockSignals(old)
    page.sound.changed.connect(sync);sound.addAction(tr('音量を調整…'),lambda:sound_dialog(owner,page=page))
    bar.addMenu(tr('ヘルプ')).addAction(tr('ゲームルール'),lambda:rules(owner))
    owner.central_stack.addWidget(owner.game_host);owner.central_stack.setCurrentWidget(owner.game_host)
    owner.timer.stop();owner.wait_timer.stop();owner.game_watch=QTimer(owner);owner.game_watch.timeout.connect(page.age);owner.game_watch.start(1000)
    if package['ui'].get('api')=='nee-game-host-3':
        from .arcade_worker import ArcadeWorker
        worker=owner.game_worker=ArcadeWorker(c.environment,c.settings['networks'][c.environment],c.wallet,owner,package_hash=package['hash'])
    elif package['ui'].get('api')=='nee-game-host-4':
        from .story_worker import StoryWorker
        worker=owner.game_worker=StoryWorker(c.environment,c.settings['networks'][c.environment],c.wallet,owner,package_hash=package['hash'])
    elif package['ui'].get('api')=='nee-game-host-6':
        from .quiz_worker import QuizWorker
        worker=owner.game_worker=QuizWorker(c.environment,c.settings['networks'][c.environment],c.wallet,owner,package_hash=package['hash'])
    elif package['ui'].get('api')=='nee-game-host-5':
        from .blackjack_worker import BlackjackWorker
        worker=owner.game_worker=BlackjackWorker(c.environment,c.settings['networks'][c.environment],c.wallet,owner,package_hash=package['hash'])
    elif package['ui'].get('api')=='nee-game-host-9':
        from .g09_worker import G09Worker
        worker=owner.game_worker=G09Worker(c.environment,c.settings['networks'][c.environment],c.wallet,owner,package_hash=package['hash'])
    elif package['ui'].get('api')==G08_API:
        from .g08_worker import G08Worker
        worker=owner.game_worker=G08Worker(c.environment,c.settings['networks'][c.environment],c.wallet,owner,package_hash=package['hash'])
    elif package['ui'].get('api')==NORKANOID_API:
        from .norkanoid_worker import NorkanoidWorker
        worker=owner.game_worker=NorkanoidWorker(c.environment,c.settings['networks'][c.environment],c.wallet,owner,package_hash=package['hash'])
    elif package['ui'].get('api')=='nee-game-host-2':
        from .native_worker import NativeWorker
        worker=owner.game_worker=NativeWorker(c.environment,c.settings['networks'][c.environment],c.wallet,'2',owner,package=package,root=owner.root)
        worker.close_only=recover
    else:worker=owner.game_worker=BlankReadWorker(c.environment,c.settings['networks'][c.environment],c.wallet,owner)
    page.worker=worker;worker.state.connect(owner.game_runtime_state);worker.finished.connect(owner.game_worker_finished);worker.start()
