"""Repair one downloadable game using the normal signed-package installer."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QDialog, QProgressBar, QVBoxLayout

from .blank_runtime import BlankInstallWorker
from .language import tr
from .widgets import button, label, row


class GameRepairWorker(BlankInstallWorker):
    repair = True


class GameRepairDialog(QDialog):
    def __init__(self, owner, games):
        super().__init__(owner)
        self.owner = owner
        self.worker = None
        self.setObjectName('game-repair')
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowModality(Qt.WindowModal)
        self.setWindowIcon(owner.windowIcon())
        self.setWindowTitle(tr('ゲームデータの修復'))
        self.setMinimumWidth(490)

        box = QVBoxLayout(self)
        box.setContentsMargins(20, 20, 20, 20)
        box.setSpacing(12)
        box.addWidget(label(tr('選んだゲームの最新版を再ダウンロードして修復します。'), 13, wrap=True))
        self.games = QComboBox()
        self.games.setObjectName('game-repair-choice')
        self.games.setPlaceholderText(tr('ゲームを選択'))
        self.games.setAccessibleName(tr('ゲームを選択'))
        for game in games:
            app_id = game['app_id']
            self.games.addItem(f'G{int(app_id):02d}  {tr(game["name"])}', app_id)
        self.games.setCurrentIndex(-1)
        box.addWidget(self.games)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.hide()
        box.addWidget(self.progress_bar)
        self.status = label('', 13, wrap=True, name='game-repair-status')
        self.status.setTextFormat(Qt.PlainText)
        self.status.hide()
        box.addWidget(self.status)
        self.repair_button = button(tr('修復する'), self.start, True, 'game-repair-start', False)
        self.close_button = button(tr('閉じる'), self.reject, name='game-repair-close')
        box.addWidget(row(None, self.repair_button, self.close_button))
        self.games.currentIndexChanged.connect(lambda index: self.repair_button.setEnabled(index >= 0))

    def show_status(self, text):
        self.status.setText(text)
        self.status.show()

    def start(self):
        app_id = self.games.currentData()
        if self.worker or app_id is None:
            return
        controller = self.owner.controller
        self.worker = GameRepairWorker(self.owner.root, app_id, self, environment=controller.environment)
        self.worker.progress.connect(self.update_progress)
        self.worker.value.connect(self.completed)
        self.worker.failed.connect(self.failed)
        self.worker.finished.connect(self.finish)
        self.games.setEnabled(False)
        self.repair_button.setEnabled(False)
        self.close_button.setText(tr('キャンセル'))
        self.progress_bar.setValue(0)
        self.progress_bar.show()
        self.show_status(tr('配信情報を確認しています…'))
        self.worker.start()

    def update_progress(self, received, total):
        self.progress_bar.setValue(received * 100 // total)
        if not self.worker.stop.is_set():
            self.show_status(tr('ゲームデータを検証しています…' if received == total else 'ダウンロード中'))

    def completed(self, manifest):
        self.progress_bar.setValue(100)
        self.show_status(tr('修復しました。バージョン {0}', manifest['version']))

    def failed(self, code):
        self.progress_bar.hide()
        self.show_status(tr('修復できませんでした。 ({0})', code))

    def finish(self):
        worker = self.worker
        self.worker = None
        worker.deleteLater()
        if worker.stop.is_set():
            self.reject()
            return
        self.games.setEnabled(True)
        self.repair_button.setEnabled(True)
        self.close_button.setText(tr('閉じる'))

    def reject(self):
        if self.worker:
            self.worker.stop.set()
            self.close_button.setEnabled(False)
            self.show_status(tr('キャンセルしています…'))
            return
        super().reject()
