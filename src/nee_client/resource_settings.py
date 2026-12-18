"""External resource access settings for the selected chain and drawer."""
import re
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from PySide6.QtCore import QLocale, Qt, QTimer, Slot
from PySide6.QtWidgets import (QApplication, QComboBox, QLineEdit, QPlainTextEdit, QCheckBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QHeaderView, QMessageBox, QSpinBox, QTableWidget,
                               QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)
from nee_core.nlsc_rules import JST
from nee_core.protocol import CoreError, require
from . import language, resource_access as access
from .resource_service import LinkJob, safe_code
from .widgets import label, button, row, line, STYLE, MUTED


def t(ja, en):
    return ja if language.locale == 'ja' else en


def show_settings(owner):
    try:
        target = access.current(owner.controller)
        dialog = LinkSettings(owner, target)
    except Exception as exc:
        owner.information(t('外部ソフト連携', 'External apps'),
            t('ドロワーのバックアップと接続を確認してください。', 'Check the drawer backup and connection. ')
            + ' (' + safe_code(exc) + ')')
        return
    owner.link_settings = dialog
    dialog.show()


def sample_command(network, key_path, operation, value, save_file, mode=''):
    """Format a one-line PowerShell sample. Never execute or read a key here."""
    require(network in ('production', 'test'), 'WRONG_CHAIN')
    require(mode in ('', '--pretty', '--text') and (mode != '--text' or operation == 'read'),
            'INVALID_ARGUMENTS')
    # PowerShell treats typographic quotes as delimiters. Do not copy control
    # characters, line separators, or ambiguous quoting from a local path.
    require(key_path.lower().endswith('.neelink') and all(
        c.isprintable() and c not in '"‘’‚‛“”„‟' for c in key_path), 'INVALID_KEY_FILE')
    if operation == 'read':
        from .resource_cli import selector
        selector(value)
        args = '--resource-read ' + value
    else:
        args = {'status': '--resource-status', 'write': '--resource-write "Hello World!"',
                'file': r'--resource-file ".\message.txt"', 'help': '--resource-help'}[operation]
    if operation != 'help':
        quoted = '"' + key_path + '"' if save_file else "'" + key_path.replace("'", "''") + "'"
        args += ' --key-file ' + quoted + ' --network ' + network
    if mode:
        args += ' ' + mode
    if save_file:
        extension = '.txt' if mode == '--text' else '.json'
        return (r"$f = '.\output\nee-' + [guid]::NewGuid().ToString('N') + '" + extension + "'; "
                r"$p = Start-Process .\nee_light_cc.exe -ArgumentList ('" +
                args.replace("'", "''") + " --output ' + $f) -PassThru; "
                "$p.WaitForExit(); if (Test-Path -LiteralPath $f) { Get-Content -LiteralPath $f -Raw -Encoding UTF8 }; "
                "if ($p.ExitCode) { Write-Warning ('Exit ' + $p.ExitCode) }")
    return r'.\nee_light_cc.exe ' + args + ' | Out-Host'


def example_reply(action, mode):
    """Static examples only. Never access the live wallet or history."""
    from .resource_cli import HELP, format_result, receipt
    sample = dict(state='STATUS', day='2026-01-01', successful_writes=1,
                  next_fee='0', reserved_writes=1, reserved_neeco='0.00',
                  daily_limit=99, daily_neeco='0.00', read=True, write=True)
    if action == 'help':
        sample = HELP
        details = t('usage は書式、formats は出力形式、exit_codes は終了コードです。',
                    'usage gives the syntax, formats describes output, and exit_codes lists process results.')
    elif action == 'status':
        details = t('successful_writes は本日の確定回数、next_fee は次回の手数料です。daily_limit と daily_neeco は回数と自動消費の上限、read と write は連携の権限です。',
                    'successful_writes counts confirmed writes today. next_fee is the next fee. daily_limit and daily_neeco are the daily caps. read and write show permissions.')
    else:
        sample = receipt('example-network', 'a'*32, 'COMMITTED', 33, 'b'*64)
        details = t('txid は処理ID、block_number は確定したブロック番号、block_hash はそのハッシュです。',
                    'txid identifies the request, block_number is its height and block_hash identifies the block.')
        if action in ('write', 'file'):
            sample['fee'] = '0'
            details += t(' fee は手数料（NEECO）です。', ' fee is the cost in NEECO.')
        else:
            sample.update(text='Hello World!', author='example-account')
            details += t(' author は投稿者、text は公開本文です。', ' author is the publisher and text is the public body.')
    if mode == '--text':
        details = t('確定した本文だけを UTF-8 で返します。末尾に改行を追加しません。エラーや未確定時は本文を出力せず、診断 JSON を標準エラーに返します。',
                    'Only confirmed UTF-8 text is returned, without an added newline. Errors and pending reads send JSON to stderr and no body to stdout.')
    else:
        details += t(' success は成否、state は処理状態です。', ' success indicates success and state is the result status.')
    return format_result(dict(sample, success=True), mode).decode('utf-8'), details


class CommandSamples(QWidget):
    def __init__(self, network):
        super().__init__()
        self.network = network
        self.default_path = f'.\\resource-{network}.neelink'
        self.key_path = self.default_path
        self.client = None
        body = QVBoxLayout(self)
        body.setContentsMargins(16, 12, 16, 12)
        body.setSpacing(9)
        body.addWidget(label(t('Client を起動したまま、この設定画面を閉じてから EXE のフォルダーで実行します。',
                               'Leave Client running. Close this dialog and use PowerShell in the EXE folder.'), 12, MUTED, wrap=True))
        self.action = QComboBox()
        self.action.setObjectName('sample-action')
        for code, ja, en in (
                ('status', '利用状況・手数料', 'Status and fees'),
                ('txid', 'TXID で読み込み', 'Read by TXID'),
                ('height', 'ブロック番号で読み込み', 'Read by height'),
                ('hash', 'ブロックハッシュで読み込み', 'Read by block hash'),
                ('write', 'テキストを書き込み', 'Write text'),
                ('file', 'ファイルを書き込み', 'Write file'),
                ('help', 'ヘルプ', 'Help')):
            self.action.addItem(t(ja, en), code)
        self.format_box = QComboBox()
        self.format_box.setObjectName('sample-format')
        self.format_box.addItem(t('1行 JSON（標準）', 'Compact JSON (default)'), '')
        self.format_box.addItem(t('整形 JSON  --pretty', 'Indented JSON  --pretty'), '--pretty')
        self.format_box.addItem(t('本文のみ  --text', 'Text only  --text'), '--text')
        self.output = QComboBox()
        self.output.addItems([t('画面に表示', 'Show in console'), t('output に保存して表示', 'Save to output and display')])
        body.addWidget(row(label(t('操作', 'Action')), (self.action, 1), label(t('結果', 'Result')), (self.output, 1)))
        self.example = button(t('戻り値の例と項目説明', 'Response and fields'), self.show_example, name='sample-example')
        body.addWidget(row(label(t('形式', 'Format')), (self.format_box, 1), self.example))
        self.path = QLineEdit()
        self.path.setReadOnly(True)
        self.browse = button(t('参照…', 'Browse…'), self.select_key)
        body.addWidget(row(label(t('連携キー', 'Key file')), (self.path, 1), self.browse))
        self.hint = label('', 12, wrap=True)
        body.addWidget(self.hint)
        body.addWidget(row(label('PowerShell', 13, bold=True), None,
                           label(t('--pretty は改行と字下げを追加。--text は読み込み専用です。',
                                   '--pretty indents JSON. --text is for reads only.'), 12, MUTED)))
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setObjectName('sample-preview')
        self.preview.setStyleSheet('font-family: Consolas, monospace; font-size: 13px;')
        self.preview.setMinimumHeight(80)
        body.setSpacing(7)
        body.addWidget(self.preview, 1)
        self.feedback = label('', 12, MUTED, wrap=True)
        self.copy_button = button(t('1行でコピー', 'Copy one line'), self.copy_command, True, 'sample-copy')
        body.addWidget(row((self.feedback, 1), self.copy_button))
        self.action.currentIndexChanged.connect(self.render)
        self.output.currentIndexChanged.connect(self.render)
        self.format_box.currentIndexChanged.connect(self.render)

    def update_state(self, state, path=None):
        if self.client != state['client']:
            self.key_path = self.default_path
        self.client = state['client']
        if path:
            self.key_path = path
        self.options = state['options']
        self.recent = next((item for item in state['history']
                            if item.get('state') == 'COMMITTED'
                            and re.fullmatch('[a-f0-9]{32}', str(item.get('txid', '')))
                            and type(item.get('block_number')) is int
                            and 0 < item['block_number'] < 2**63), None)
        self.render()

    def select_key(self):
        path, _ = QFileDialog.getOpenFileName(self, t('連携キーを選択', 'Select key file'), '', 'Nee Link (*.neelink)')
        if path:
            self.key_path = str(Path(path))
            self.render()

    def render(self, *_):
        action = self.action.currentData()
        writing = action in ('write', 'file')
        self.path.setText(self.key_path)
        self.path.setCursorPosition(0)
        self.path.setEnabled(action != 'help')
        self.browse.setEnabled(action != 'help')
        value = ''
        if action in ('txid', 'height', 'hash'):
            if action == 'hash':
                value = '0123456789abcdef' * 4
            elif self.recent:
                value = str(self.recent['txid' if action == 'txid' else 'block_number'])
            else:
                value = '0123456789abcdef' * 2 if action == 'txid' else '1'
            hint = (t('連携履歴の直近の確定結果を照会します。', 'Uses the latest confirmed event in the history.')
                    if self.recent and action != 'hash' else
                    t('照会する値は例です。実際の値に置き換えてください。', 'Replace the example identifier with the actual value.'))
            action = 'read'
        elif writing:
            subject = 'Hello World!' if action == 'write' else t('message.txt の本文（UTF-8）', 'the contents of message.txt (UTF-8)')
            hint = t(f'実行すると「{subject}」を確認なしで公開します。手数料がかかる場合があります。',
                     f'Running this publishes {subject} without confirmation. Fees may apply.')
        elif action == 'help':
            hint = t('ヘルプの表示には連携キーは不要です。', 'Help does not require a key file.')
        else:
            hint = t('本日の確定回数・次回の手数料・連携の権限を確認します。', 'Check the daily count, next fee and permissions.')
        self.format_box.model().item(2).setEnabled(action == 'read')
        if action != 'read' and self.format_box.currentData() == '--text':
            self.format_box.setCurrentIndex(0)
            return
        self.hint.setText(hint)
        self.hint.setStyleSheet('color: #9b4216;' if writing else 'color: #18243c;')
        note = ''
        if action != 'help':
            if not self.client or not self.options['enabled']:
                note = t('「許可と上限」でキーを発行し、連携を有効にしてください。', 'Issue a key and enable access first.')
            elif action != 'status' and not self.options['write' if writing else 'read']:
                note = t('この操作は現在許可されていません。', 'This operation is currently disabled.')
            elif self.key_path == self.default_path:
                note = t('キーの保存先が異なる場合は「参照」で指定してください。', 'Use Browse if your key is stored elsewhere.')
        try:
            command = sample_command(self.network, self.key_path if action != 'help' else self.default_path,
                                     action, value, self.output.currentIndex() == 1, self.format_box.currentData())
        except CoreError:
            command = ''
            note = t('キーのファイル名または保存先を確認してください。', 'Check the key filename and path.')
        self.preview.setPlainText(command)
        self.copy_button.setEnabled(bool(command))
        self.feedback.setText(note)

    def show_example(self):
        mode = self.format_box.currentData()
        reply, details = example_reply(self.action.currentData(), mode)
        dialog = QDialog(self)
        dialog.setAttribute(Qt.WA_DeleteOnClose, True)
        dialog.setWindowTitle(t('戻り値の例と項目説明', 'Example response and fields'))
        dialog.resize(600, 490)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        layout.addWidget(label(self.action.currentText() + '   /   ' + self.format_box.currentText(), 16, bold=True))
        layout.addWidget(label(t('サンプル値です。JSON は主要項目を抜粋しています。', 'Illustrative values. JSON examples show selected fields.'), 12, MUTED))
        view = QPlainTextEdit()
        view.setObjectName('sample-result')
        view.setReadOnly(True)
        view.setStyleSheet(self.preview.styleSheet())
        view.setPlainText(reply)
        layout.addWidget(view, 1)
        layout.addWidget(label(details, wrap=True))
        layout.addWidget(line())
        layout.addWidget(label(t('終了コード　0 成功 ／ 1 エラー ／ 2 未確定 ／ 3 出力失敗',
                                 'Exit codes   0 success / 1 error / 2 pending / 3 output failed'), 13, bold=True, wrap=True))
        layout.addWidget(label(t('未確定・出力失敗時は再投稿せず、連携履歴の TXID で照会してください。',
                                 'If pending or output failed, check the TXID in history. Do not repost.'), 12, '#9b4216', wrap=True))
        layout.addWidget(row(None, button(t('閉じる', 'Close'), dialog.close)))
        dialog.open()

    def copy_command(self):
        command = self.preview.toPlainText()
        if command:
            QApplication.clipboard().setText(command)
            self.feedback.setText(t('コピーしました。設定画面を閉じてから実行してください。', 'Copied. Close this dialog before running.'))


class LinkSettings(QDialog):
    def __init__(self, owner, target):
        super().__init__(owner)
        self.c, self.target = owner.controller, target
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setWindowModality(Qt.WindowModal)
        self.setWindowTitle(t('外部ソフト連携', 'External apps'))
        self.setStyleSheet(STYLE)
        self.resize(720, 670)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(10)
        layout.addWidget(label(t('公開リソースの連携', 'Public resource access'), 20, bold=True))
        net = t('メインネット', 'Mainnet') if target['network'] == 'production' else t('テストネット', 'Testnet')
        layout.addWidget(label(net + '   /   ' + target['account'], 12, MUTED, wrap=True))
        self.summary = label('', 13, wrap=True)
        layout.addWidget(row((self.summary, 1), button(t('再取得', 'Refresh'), self.refresh)))
        tabs = QTabWidget()
        layout.addWidget(tabs, 1)
        page = QWidget()
        tabs.addTab(page, t('許可と上限', 'Access and limits'))
        body = QVBoxLayout(page)
        body.setContentsMargins(16, 14, 16, 14)
        self.key = label('', 13, bold=True)
        self.issue_button = button('', self.issue, name='link-issue')
        self.revoke_button = button(t('失効', 'Revoke'), self.revoke)
        body.addWidget(row(self.key, None, self.issue_button, self.revoke_button))
        body.addWidget(label(t('キーは同じ Windows ユーザー用です。利用を許可するソフトだけに渡してください。',
                               'For this Windows user only. Share the key file only with trusted apps.'), 12, MUTED, wrap=True))
        body.addWidget(line())
        self.enabled = QCheckBox(t('外部ソフト連携を有効にする', 'Enable external access'))
        self.read = QCheckBox(t('公開リソースの読み込みを許可', 'Allow public resource reads'))
        self.write = QCheckBox(t('確認画面なしで公開テキストを書き込む', 'Allow automatic public writes without a prompt'))
        for name, box in [('enabled', self.enabled), ('read', self.read), ('write', self.write)]:
            box.setObjectName('link-' + name)
            body.addWidget(box)
            box.toggled.connect(self.changed)
        form = QFormLayout()
        self.limit = QSpinBox()
        self.limit.setRange(1, 1440)
        self.budget = QDoubleSpinBox()
        self.budget.setLocale(QLocale.c())
        self.budget.setRange(0, 999999.99)
        self.budget.setDecimals(2)
        self.budget.setSuffix(' NEECO')
        for field in (self.limit, self.budget):
            field.setMinimumHeight(32)
            field.valueChanged.connect(self.changed)
        form.addRow(t('1日の書き込み上限（手動分を含む）', 'Daily write limit including manual writes'), self.limit)
        form.addRow(t('1日の自動消費上限（この端末）', 'Daily automatic fee cap on this device'), self.budget)
        body.addLayout(form)
        body.addWidget(label(t('60秒に1回。日本時間0時に集計を更新します。未確定分も当日の枠に含めます。',
                               'One write per minute. Limits reset at midnight JST. Reservations count toward both caps.'),
                             12, MUTED, wrap=True))
        body.addWidget(label(t('1～99回は基本料金。100～120回は1、121～141回は2.1、142～162回は12.1、163～209回は21、210回以降は50.21 NEECO／回。',
                               'Fees per write in NEECO — 1–99 base, 100–120 1, 121–141 2.1, 142–162 12.1, 163–209 21, 210+ 50.21.'),
                             12, MUTED, wrap=True))
        body.addStretch()
        self.table = QTableWidget(0, 5)
        tabs.addTab(self.table, t('連携履歴（直近100件）', 'Last 100 events'))
        self.table.setHorizontalHeaderLabels([t('日時', 'Time')+' (JST)', t('操作','Action'),
                                              t('結果','Result'), 'NEECO', 'TXID'])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.samples = CommandSamples(target['network'])
        tabs.addTab(self.samples, t('コマンドサンプル', 'Command examples'))
        self.notice = label('', 12, '#9b4216', wrap=True)
        layout.addWidget(self.notice)
        self.apply_button = button(t('設定を保存', 'Save settings'), self.apply, True, 'link-save')
        layout.addWidget(row(self.apply_button, None, button(t('閉じる', 'Close'), self.close)))
        tabs.currentChanged.connect(lambda index: self.apply_button.setVisible(tabs.widget(index) is page))
        for b in self.findChildren(type(self.apply_button)):
            b.setAutoDefault(False)
        self.reload()
        QTimer.singleShot(0, self, self.refresh)

    def reload(self, path=None):
        state = access.get(self.target)
        self.samples.update_state(state, path)
        self.client = state['client']
        self.key.setText(('Key ID   ' + self.client[:12]) if self.client else t('キー未発行', 'No key'))
        self.issue_button.setText(t('再発行', 'Rotate key') if self.client else t('キーを発行', 'Issue key'))
        self.revoke_button.setEnabled(bool(self.client))
        self.enabled.setEnabled(bool(self.client))
        self.apply_button.setEnabled(bool(self.client))
        opts = state['options']
        self.enabled.setChecked(opts['enabled'])
        self.read.setChecked(opts['read'])
        self.write.setChecked(opts['write'])
        self.limit.setValue(opts['limit'])
        self.budget.setValue(opts['cents'] / 100)
        self.changed()
        self.table.setRowCount(len(state['history']))
        for i, item in enumerate(state['history']):
            when = datetime.fromtimestamp(item['at'], JST).strftime('%m/%d %H:%M:%S')
            for j, text in enumerate((when, item['operation'], item.get('error') or item['state'],
                                      item.get('fee', ''), item.get('txid', ''))):
                self.table.setItem(i, j, QTableWidgetItem(text))

    def changed(self, *_):
        active = self.enabled.isChecked()
        self.read.setEnabled(active)
        self.write.setEnabled(active)
        self.limit.setEnabled(active and self.write.isChecked())
        self.budget.setEnabled(active and self.write.isChecked())

    def guard(self):
        require(access.current(self.c) == self.target, 'WRONG_CHAIN')
        require(not (self.c.closing or self.c.game_mode or
                     (self.c.busy() and self.c.job.operation == 'resource_link'
                      and not self.c.job.local)), 'CLIENT_BUSY')
        state = access.get(self.target)
        require(self.client == state['client'], 'LINK_KEY_INVALID')
        return state

    def refresh(self):
        try:
            self.summary.setText(t('手数料を取得中…', 'Loading fees…'))
            job = LinkJob(self.c, self.target, '', 'status', '', '', local=True)
            job.completed.connect(self.prices)
            job.start_for(self.c)
        except Exception as exc:
            self.summary.setText(t('再取得してください。', 'Refresh to retry. ') + safe_code(exc))

    @Slot(object)
    def prices(self, data):
        if data.get('state') != 'STATUS':
            self.summary.setText(data.get('error', 'CLIENT_ERROR'))
            return
        self.summary.setText(t('本日 {successful_writes} 回確定　自動消費 {confirmed_neeco} ／ 枠使用 {reserved_neeco} NEECO\n次回 {next_fee} NEECO　基本料金 {basic_fee} NEECO',
                               'Today {successful_writes} writes · Paid {confirmed_neeco} · Reserved {reserved_neeco} NEECO\nNext {next_fee} NEECO · Base {basic_fee} NEECO').format(**data))

    def confirm(self, message):
        return QMessageBox.question(self, self.windowTitle(), message,
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes

    def issue(self):
        try:
            if self.client and not self.confirm(t('旧キーを失効し、連携をOFFにして再発行しますか？',
                                                  'Revoke the old key, turn access off and issue a new key?')):
                return
            name, _ = QFileDialog.getSaveFileName(self, t('新規ファイルに保存', 'Save to a new file'),
                    'resource-' + self.target['network'] + '.neelink', 'Nee Link (*.neelink)',
                    options=QFileDialog.DontConfirmOverwrite)
            if not name:
                return
            if not name.lower().endswith('.neelink'):
                name += '.neelink'
            self.guard()
            require(not Path(name).exists(), 'FILE_EXISTS')
            access.issue(self.target, Path(name))
            self.reload(name)
            self.notice.setText(t('発行しました。権限を選択して設定を保存してください。',
                                  'Key issued. Choose permissions and save settings.'))
        except Exception as exc:
            self.notice.setText(safe_code(exc) + t('　未使用のファイル名を指定してください。', ' Choose a new file name.'))

    def revoke(self):
        if self.confirm(t('現在のキーとそのコピーを失効しますか？', 'Revoke this key and all its copies?')):
            try:
                self.guard()
                access.revoke(self.target)
                self.reload()
                self.notice.setText(t('失効しました。', 'Key revoked.'))
            except Exception as exc:
                self.notice.setText(safe_code(exc))

    def apply(self):
        try:
            options = dict(enabled=self.enabled.isChecked(), read=self.read.isChecked(),
                           write=self.write.isChecked(), limit=self.limit.value(),
                           cents=int(Decimal(str(self.budget.value())) * 100))
            access.check_options(options)
            if options['enabled'] and options['write']:
                text = t('キーファイルを持つソフトが、このドロワーから毎回の確認なしで本文を全員に公開します。\n1日上限 {0} 回、自動消費上限 {1} NEECO。手数料の自動支払いを許可しますか？',
                         'Apps with this key can publish from this drawer without further prompts.\nDaily limit {0} writes and {1} NEECO in automatic fees. Allow?')
                if not self.confirm(text.format(options['limit'], access.neeco(options['cents']))):
                    return
            state = self.guard()
            require(self.client, 'LINK_KEY_REQUIRED')
            state['options'] = options
            access.save(state)
            self.reload()
            self.notice.setText(t('設定を保存しました。閉じると連携できます。', 'Saved. Close this window to use the link.'))
        except Exception as exc:
            self.notice.setText(safe_code(exc))
