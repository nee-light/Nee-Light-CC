"""Read-only records for the signed-in wallet on the selected chain."""
import re
import threading
from urllib.parse import urlencode

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHeaderView, QProgressBar, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)
from nee_core.protocol import CoreError, require

from .game_display import compact_amount
from .game_packages import read_json
from .game_runtime import connect
from .language import tr
from .package_runtime import journal
from .round_records import clear_course, recent_round_ids
from .widgets import MUTED, button, label, row, safe_tooltip


KNOWN_GAMES = frozenset(('1', '2', '3', '4', '5', '6', '8', '9'))
# Counts of earnable rewards in the corresponding Core story rules.
STORY_REWARD_TOTAL = {1: 17, 2: 17, 3: 17, 4: 21}
RECORD_ERRORS = (CoreError, OSError, KeyError, TypeError, ValueError, AttributeError)


def account_totals(session, profile, account, app_id):
    query = urlencode({'namespace': 'app', 'app_id': app_id, 'address': account, 'limit': 1})
    data = session.api('GET', '/api/v1/client/app-totals?' + query, retry=False)
    require(data.get('chain_id') == profile['chain_id'], 'WRONG_CHAIN')
    items, decimals = data.get('items'), data.get('decimals')
    require(type(items) is list and len(items) <= 1
            and type(decimals) is int and 0 <= decimals <= 18, 'GAME_DATA_INVALID')
    if not items:
        return None, decimals
    record = items[0]
    require(record.get('account') == account and record.get('app_id') == app_id
            and record.get('namespace') == 'app', 'WRONG_CHAIN')
    return record, decimals


def kuma_cleared(session, profile, account, environment, stop):
    path = journal('2', profile['chain_id'], account, environment).with_name('clear-festival.json')
    try:
        if path.is_file() and clear_course(read_json(path), profile, account, '2') == 'festival':
            return True
    except RECORD_ERRORS:
        pass
    if stop.is_set():
        return None
    for play_id in recent_round_ids(session, '2'):
        if stop.is_set():
            break
        try:
            proof = session.api('GET', '/api/v1/client/nlsc/rounds/' + play_id, retry=False)
            if clear_course(proof, profile, account, '2') == 'festival':
                return True
        except CoreError as error:
            if error.code not in ('PLAY_NOT_FOUND', 'HISTORY_PRUNED'):
                raise
    # A restored wallet can have older clears outside Core's retained rounds.
    return None


def records_for_game(session, profile, account, app_id):
    if app_id=='9':
        from .g09_link import read_profile
        r=read_profile(session,profile['chain_id'],account)['record']
        return {'shrine':(r.get('days',0),r.get('kinds',0))}
    if app_id == '8':
        from .g08_link import read_profile
        data = read_profile(session, profile['chain_id'], account)
        return {'g08_records': [(data['songs'][slug], record['best'], record['clears'])
                               for slug, record in data['records'].items()],
                'g08_total': len(data['songs'])}
    if app_id == '6':
        from .quiz_link import RECORD_LABELS, clear_record, read_quiz
        clears = read_quiz(session, profile, account)['clears']
        record = clear_record(clears)
        # Future genres may already exist on Core when an older Client connects.
        total = len(RECORD_LABELS) + len(set(clears) - RECORD_LABELS.keys())
        return {'quiz_record': record, 'quiz_progress': (len(clears), total)}
    if app_id in ('1', '2', '5'):
        data, decimals = account_totals(session, profile, account, app_id)
        return {'neeco': compact_amount(data['net'], decimals)} if data is not None else {'empty': True}
    if app_id == '3':
        from .arcade_worker import PROFILE
        data = session.api('GET', PROFILE, retry=False)
        require(data.get('app_id') == app_id and type(data.get('supported')) is bool, 'GAME_DATA_INVALID')
        if not data['supported']:
            return {'empty': True}
        best, run = data.get('best_score'), data.get('run')
        require(type(best) is int and best >= 0, 'GAME_DATA_INVALID')
        cleared = False
        if run is not None:
            require(type(run) is dict and type(run.get('cycle')) is int
                    and 1 <= run['cycle'] <= 3, 'GAME_DATA_INVALID')
            cleared = run.get('status') == 'finished' or run['cycle'] > 1
        if not cleared:
            totals, _ = account_totals(session, profile, account, app_id)
            if totals is not None:
                earned = totals.get('earned')
                require(type(earned) is str and re.fullmatch('[0-9]{1,77}', earned), 'GAME_DATA_INVALID')
                cleared = int(earned) > 0
        return {'score': best, 'cleared': cleared}

    from .story_worker import read_story_profile
    data = read_story_profile(session, profile, account)
    owned, rules = data.get('owned'), data.get('rules', 1)
    require(type(data.get('cleared')) is bool and type(rules) is int
            and type(owned) is list and len(owned) <= 64
            and all(type(item) is str and re.fullmatch(r'[a-z_]{1,16}\.[a-z_]{1,24}', item)
                    for item in owned), 'GAME_DATA_INVALID')
    count = len(set(owned))
    limit = STORY_REWARD_TOTAL.get(rules)
    return {'items': (count, limit if limit is not None and count <= limit else None),
            'cleared': data['cleared']}


class RecordsWorker(QThread):
    value = Signal(str, dict)
    incomplete = Signal()

    def __init__(self, environment, profile, wallet, app_ids, parent):
        super().__init__(parent)
        self.environment, self.profile, self.wallet = environment, dict(profile), wallet
        self.app_ids = [app_id for app_id in app_ids if app_id in KNOWN_GAMES]
        self.stop = threading.Event()

    def run(self):
        if not self.app_ids or self.stop.is_set():
            return
        session = None
        try:
            session = connect(self.environment, self.profile, self.wallet, self.stop)
            account = self.wallet.account
            for app_id in self.app_ids:
                if self.stop.is_set():
                    return
                try:
                    records = records_for_game(session, self.profile, account, app_id)
                    if not self.stop.is_set():
                        self.value.emit(app_id, records)
                except RECORD_ERRORS as error:
                    if not self.stop.is_set():
                        self.incomplete.emit()
                    if getattr(error, 'retryable', False):
                        return
            if '2' in self.app_ids and not self.stop.is_set():
                cleared = kuma_cleared(session, self.profile, account, self.environment, self.stop)
                if not self.stop.is_set():
                    self.value.emit('2', {'cleared': cleared})
        except RECORD_ERRORS:
            if not self.stop.is_set():
                self.incomplete.emit()
        finally:
            if session:
                session.close()


class GameRecordsDialog(QDialog):
    def __init__(self, owner, games):
        super().__init__(owner)
        self.controller = owner.controller
        self.worker = None
        self.closing = False
        self.close_result = QDialog.Rejected
        self.failed = False
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowModality(Qt.WindowModal)
        self.setWindowIcon(owner.windowIcon())
        self.setWindowTitle(tr('マイレコード'))
        self.resize(780, 410)
        body = QVBoxLayout(self)
        body.setContentsMargins(20, 18, 20, 18)
        body.addWidget(label(tr('マイレコード'), 22))
        table = self.table = QTableWidget(len(games), 4)
        table.setObjectName('my-records-table')
        table.setHorizontalHeaderLabels(['ID', tr('ゲーム'), tr('記録'), tr('進捗')])
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setAlternatingRowColors(True)
        table.verticalHeader().hide()
        table.verticalHeader().setDefaultSectionSize(35)
        for col in (0, 3):
            table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        for col in (1, 2):
            table.horizontalHeader().setSectionResizeMode(col, QHeaderView.Stretch)
        self.rows = {}
        self.g08_records = []
        table.cellDoubleClicked.connect(self.show_song_records)
        for index, game in enumerate(sorted(games, key=lambda game: int(game['app_id']))):
            app_id = game['app_id']
            self.rows[app_id] = index
            self.cell(index, 0, f'G{int(app_id):02}')
            self.cell(index, 1, tr(game['name']))
        if '6' in self.rows:
            table.verticalHeader().setMinimumSectionSize(35)
            table.verticalHeader().setSectionResizeMode(self.rows['6'], QHeaderView.ResizeToContents)
        body.addWidget(table, 1)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(5)
        body.addWidget(self.progress)
        self.status = label('', 12, MUTED, wrap=True)
        self.refresh = button(tr('更新'), self.load, name='my-records-refresh')
        body.addWidget(row((self.status, 1), self.refresh, button(tr('閉じる'), self.close)))
        self.load()

    def cell(self, index, col, value):
        item = QTableWidgetItem(value)
        item.setToolTip(safe_tooltip(value))
        self.table.setItem(index, col, item)

    def load(self):
        if self.worker or self.closing:
            return
        c = self.controller
        profile = c.settings['networks'][c.environment]
        self.scope = (c.environment, profile.get('chain_id'), getattr(c.wallet, 'account', None))
        self.failed = False
        for app_id, index in self.rows.items():
            self.cell(index, 2, tr('未取得') if app_id in KNOWN_GAMES else '—')
            self.cell(index, 3, tr('未確認') if app_id in ('2', '3', '4', '6', '8') else '—')
        self.status.setText(tr('取得しています…'))
        self.progress.show()
        self.refresh.setEnabled(False)
        self.worker = RecordsWorker(c.environment, profile, c.wallet, self.rows, self)
        self.worker.value.connect(self.receive)
        self.worker.incomplete.connect(self.mark_incomplete)
        self.worker.finished.connect(self.finished_loading)
        self.worker.start()

    def receive(self, app_id, data):
        c = self.controller
        scope = (c.environment, c.settings['networks'][c.environment].get('chain_id'),
                 getattr(c.wallet, 'account', None))
        if self.closing:
            return
        if scope != self.scope:
            self.close()
            return
        index = self.rows[app_id]
        if 'neeco' in data:
            self.cell(index, 2, tr('ランキング累計 {0} NEECO', data['neeco']))
        elif 'score' in data:
            self.cell(index, 2, tr('ランキングスコア {0}', format(data['score'], ',')) if data['score'] else tr('記録なし'))
        elif 'items' in data:
            count, total = data['items']
            self.cell(index, 2, tr('アイテム収集 {0} / {1}', count, total if total is not None else '—'))
        elif 'shrine' in data:
            days,kinds=data['shrine']
            self.cell(index,2,f'参拝 {days} 日')
            self.cell(index,3,f'おみくじ {kinds} / 100')
        elif 'g08_records' in data:
            records = data['g08_records']
            self.cell(index, 2, tr('ダブルクリックで曲別記録') if records else tr('記録なし'))
            self.cell(index, 3, tr('クリア曲数 {0} / {1}', len(records), data['g08_total']))
            self.g08_records = records
        elif 'quiz_record' in data:
            self.cell(index, 2, data['quiz_record'] or tr('記録なし'))
            count, total = data['quiz_progress']
            self.cell(index, 3, f'{count} / {total}')
        elif data.get('empty'):
            self.cell(index, 2, tr('記録なし'))
        if 'cleared' in data:
            key = 'クリア' if data['cleared'] is True else '未クリア' if data['cleared'] is False else '未確認'
            self.cell(index, 3, tr(key))

    def show_song_records(self, row_index, _column):
        if row_index != self.rows.get('8') or not self.g08_records:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(tr('Neco Neko Dance 曲別記録'))
        dialog.resize(590, 460)
        layout = QVBoxLayout(dialog)
        table = QTableWidget(len(self.g08_records), 3)
        table.setHorizontalHeaderLabels([tr('曲'), tr('自己ベスト'), tr('クリア回数')])
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        for index, (title, score, clears) in enumerate(self.g08_records):
            for column, value in enumerate((title, f"{score:,}", f"{clears:,}")):
                table.setItem(index, column, QTableWidgetItem(value))
        layout.addWidget(table)
        layout.addWidget(button(tr('閉じる'), dialog.accept))
        dialog.exec()

    def mark_incomplete(self):
        self.failed = True

    def finished_loading(self):
        worker, self.worker = self.worker, None
        worker.deleteLater()
        if self.closing:
            self.done(self.close_result)
            return
        self.progress.hide()
        self.refresh.setEnabled(True)
        self.status.setText(tr('一部またはすべての記録を取得できませんでした。') if self.failed else '')

    def done(self, result):
        if self.worker:
            self.closing = True
            self.close_result = result
            self.worker.stop.set()
            self.hide()
            return
        super().done(result)

    def closeEvent(self, event):
        if self.worker:
            self.done(QDialog.Rejected)
            event.ignore()
            return
        super().closeEvent(event)
