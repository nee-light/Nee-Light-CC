"""Shared local UI for saving a companion key and detaching an external wallet."""
from pathlib import Path
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QLabel, QPushButton, QFileDialog,
                               QMessageBox, QInputDialog, QLineEdit)
from . import model, recovery, external_reset
from .language import tr


def choose_key(parent, kind):
    ext = recovery.EXT[kind.split(':')[0]]
    return QFileDialog.getOpenFileName(parent, tr('復元用Keyを選択'), '',
                                       'Recovery Key (*' + ext + ')')[0]


class KeyOffer(QWidget):
    def __init__(self):
        super().__init__()
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 4, 0, 4)
        self.note = QLabel()
        self.note.setTextFormat(Qt.PlainText)
        self.note.setWordWrap(True)
        box.addWidget(self.note)
        self.save = QPushButton(tr('復元用Keyを別の場所に保存'))
        self.save.setObjectName('save-recovery-key')
        self.save.setAutoDefault(False)
        self.save.clicked.connect(self.choose)
        box.addWidget(self.save)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.expire)
        self.clear()

    def clear(self):
        self.timer.stop()
        self.secret = None
        self.backup = None
        self.hide()

    def expire(self):
        self.clear()
        self.note.setText(tr('Keyの保存期限が切れました。バックアップからやり直してください。'))
        self.save.hide()
        self.show()

    def start(self, kind, path, secret):
        self.kind, self.backup, self.secret = kind, Path(path), secret
        self.note.setText(tr('バックアップを保存しました。パスワードを忘れたときは、このファイルと復元用Keyの両方が必要です。両方を持つ人は復元できます。別の媒体で保管してください。'))
        self.save.show()
        self.show()
        self.timer.start(300000)

    def show_save_error(self, code):
        message = tr(model.message(code))
        self.note.setText(message)
        warning = QMessageBox(self)
        warning.setOption(QMessageBox.Option.DontUseNativeDialog, True)
        warning.setIcon(QMessageBox.Warning)
        warning.setWindowTitle(tr('復元用Keyの保存'))
        warning.setTextFormat(Qt.PlainText)
        if code == 'RECOVERY_SEPARATE':
            warning.setText(tr('バックアップと同じフォルダーには保存できません。'))
            warning.setInformativeText(tr('両方のファイルを持つ人は、パスワードなしでウォレットを復元できます。') + '\n' + message)
        else:
            warning.setText(message)
        retry = warning.addButton(tr('保存先を選び直す'), QMessageBox.AcceptRole)
        cancel = warning.addButton(QMessageBox.Cancel)
        warning.setDefaultButton(retry)
        warning.setEscapeButton(cancel)
        warning.exec()
        again = warning.clickedButton() is retry
        warning.deleteLater()
        return again

    def choose(self):
        while self.secret:
            ext = recovery.EXT[self.kind.split(':')[0]]
            name, _ = QFileDialog.getSaveFileName(self, tr('復元用Keyを別の場所に保存'),
                                                   self.backup.stem + ext, 'Recovery Key (*' + ext + ')')
            if not name or not self.secret:
                return
            try:
                recovery.save_key(self.kind, self.backup, name if name.lower().endswith(ext) else name+ext,
                                  self.secret)
            except Exception as exc:
                if self.show_save_error(getattr(exc, 'code', 'RECOVERY_STORAGE')):
                    continue
                return
            self.clear()
            self.save.hide()
            self.note.setText(tr('バックアップと復元用Keyを読み直し、復元できることを確認しました。別々に保管してください。'))
            self.show()


def reset_dialog(dialog, chain):
    ctrl = dialog.owner.controller
    currency = 'POL' if chain == 'polygon' else 'SOL'
    ext = '.polwallet' if chain == 'polygon' else '.solwallet'
    dialog.clear()
    dialog.show_page('manage')
    try:
        expected = external_reset.snapshot(ctrl, chain)
        external_reset.guard(ctrl, chain, expected)
        profile = expected[0]
        accounts = profile.get('accounts') or [profile.get('address') or '—']
        title = chain.title() + ' / ' + tr('ウォレットをリセット')
        first = QMessageBox(dialog)
        first.setOption(QMessageBox.Option.DontUseNativeDialog, True)
        first.setIcon(QMessageBox.Warning)
        first.setWindowTitle(title + ' (1/2)')
        first.setTextFormat(Qt.PlainText)
        first.setText(tr('この端末から対象ウォレットの全アカウントを解除します。チェーン上の残高は移動しません。') +
                      '\n\n' + '\n'.join(accounts))
        first.setInformativeText(tr('暗号化した鍵をこの端末に退避します。復元には元のパスワードが必要です。'))
        normal = first.addButton(tr('バックアップ＋Keyで確認'), QMessageBox.ActionRole)
        missing = first.addButton(tr('復元手段がない場合'), QMessageBox.DestructiveRole)
        cancel = first.addButton(QMessageBox.Cancel)
        first.setDefaultButton(cancel)
        first.setEscapeButton(cancel)
        first.exec()
        selected = first.clickedButton()
        pair = None
        if selected is normal:
            backup = QFileDialog.getOpenFileName(dialog, tr('バックアップファイルを選択'),
                                                 '', chain.title() + ' (*' + ext + ')')[0]
            if not backup:
                return
            key = choose_key(dialog, chain)
            if not key:
                return
            pair = (backup, key)
            external_reset.verify(ctrl, chain, expected, recovery.load_pair(chain, *pair))
            warning = tr('バックアップとKeyが全アドレスに一致しました。')
        elif selected is missing:
            warning = tr('復元手段がなければ、元の資産を二度と利用できない可能性があります。新規作成しても残高は引き継がれません。')
        else:
            return
        token = 'RESET ' + currency
        prompt = warning + '\n\n' + chain.title() + ' / ' + (profile['address'] or '—') + '\n' + tr('解除するには「{0}」と入力してください。', token)
        typed, ok = QInputDialog.getText(dialog, title + ' (2/2)', prompt, QLineEdit.Normal)
        if not ok or typed != token:
            dialog.message.setText(tr('リセットをキャンセルしました。'))
            return
        archive = external_reset.reset(ctrl, chain, expected, pair=pair, lost=selected is missing)
        dialog.resetting = False
        dialog.saved = dialog.backup_saved = False
        dialog.show_page('entry')
        dialog.show_choices()
        dialog.message.setText(tr('解除しました。暗号化した鍵の退避先') + '\n' + str(archive))
    except Exception as exc:
        dialog.message.setText(tr(model.message(getattr(exc, 'code', 'RECOVERY_STORAGE'))))
