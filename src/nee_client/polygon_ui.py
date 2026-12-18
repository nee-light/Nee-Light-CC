"""Guided local Polygon creation/recovery. Backup export is an explicit step."""
import json,secrets
from pathlib import Path
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import (QDialog,QWidget,QScrollArea,QVBoxLayout,QFormLayout,QLineEdit,QPlainTextEdit,QLabel,QPushButton,QCheckBox,QFileDialog,QStackedWidget)
from . import polygon_wallet as vault,model
from .language import tr
from . import recovery, external_reset
from .recovery_ui import KeyOffer, choose_key, reset_dialog

CHAIN = 'polygon'

class PolygonWalletDialog(QDialog):
    def __init__(self,owner,action='manage'):
        super().__init__(owner);self.owner=owner;self.resetting=False;self.expected=None;self.pending=None;self.indices=[];self.mode='new';self.saved=False;self.backup_saved=False
        self.setWindowTitle('Polygonウォレット');self.setObjectName('polygon-wallet-dialog');self.setWindowModality(Qt.WindowModal);self.resize(720,690)
        box=QVBoxLayout(self);self.heading=QLabel();self.heading.setStyleSheet('font-size:21px;');box.addWidget(self.heading)
        self.steps=QLabel('');box.addWidget(self.steps);scroll=QScrollArea();scroll.setWidgetResizable(True);box.addWidget(scroll,1)
        self.stack=QStackedWidget();scroll.setWidget(self.stack);self.pages={}
        for key in ('entry','password','input','recovery','backup','done','manage'):
            page=QWidget();layout=QVBoxLayout(page);layout.setSpacing(12);self.pages[key]=layout;self.stack.addWidget(page)
        b=self.pages['entry']
        self.intro=self.label('');b.addWidget(self.intro)
        self.choices={}
        for text,mode in (('新しいウォレットを作成','new'),('シードから復元','seed'),('秘密鍵を読み込む','private'),
                          ('バックアップファイルから復元','backup'),('バックアップ＋復元用Keyから復元','pair'),
                          ('この端末に退避した鍵から復元','archive')):
            choice=self.button(tr(text),lambda _,m=mode:self.start(m),primary=mode=='new')
            choice.setObjectName(CHAIN+'-restore-'+mode)
            self.choices[mode]=choice
            b.addWidget(choice)
        self.show_choices()
        b.addStretch()
        b=self.pages['password'];b.addWidget(self.label('この端末で鍵を保管し、バックアップファイルを暗号化するパスワードを決めます。'))
        self.password_notice=self.label('このパスワードは、送信や署名の際に入力が必要になります。忘れないでください。');self.password_notice.setObjectName('sign-password-notice');self.password_notice.setStyleSheet('color:#ad4b00;font-size:16px;font-weight:600;');b.addWidget(self.password_notice)
        form=QFormLayout();self.password=self.field(True);self.confirm=self.field(True);form.addRow('パスワード（8文字以上）',self.password);form.addRow('もう一度入力',self.confirm);b.addLayout(form)
        b.addWidget(self.button(tr('次へ'),self.password_next,True));b.addStretch()
        b=self.pages['input'];self.input_note=self.label('');b.addWidget(self.input_note);self.input=QPlainTextEdit();self.input.setMaximumHeight(220);b.addWidget(self.input)
        self.old_password=self.field(True);self.old_password_note=self.label('元のバックアップファイルのパスワード');b.addWidget(self.old_password_note);b.addWidget(self.old_password)
        self.choose_file=self.button('バックアップファイルを選択',self.restore_backup);b.addWidget(self.choose_file);self.import_next=self.button('復元内容を確認',self.import_input,True);b.addWidget(self.import_next);b.addStretch()
        b=self.pages['recovery'];b.addWidget(self.label('シードは順番どおり安全な場所に控えてください。\nこの表示の番号付きシードを、そのまま復元欄に貼り付けられます。'))
        self.address=self.label('');self.address.setTextInteractionFlags(Qt.TextSelectableByMouse);b.addWidget(self.address)
        self.output=QPlainTextEdit();self.output.setReadOnly(True);self.output.setMinimumHeight(195);self.output.setObjectName('polygon-recovery-display');b.addWidget(self.output)
        self.answers=[]
        for _ in range(3):f=self.field();self.answers.append(f);b.addWidget(f)
        self.checked=QCheckBox('復元用シード／元の秘密鍵の控えを安全に保管しました');b.addWidget(self.checked)
        self.commit=self.button('控えを確認してバックアップ保存へ',self.save,True);self.commit.setObjectName('polygon-save');b.addWidget(self.commit)
        b=self.pages['backup'];self.backup_note=self.label('バックアップ未保存');b.addWidget(self.backup_note);b.addWidget(self.button('バックアップファイルを保存',self.backup,True));b.addWidget(self.label('保存先をキャンセルした場合、端末内の鍵は保持されます。後から設定で保存できます。'));b.addStretch()
        b=self.pages['done'];self.done_text=self.label('');self.done_text.setTextInteractionFlags(Qt.TextSelectableByMouse);b.addWidget(self.done_text)
        self.offer=KeyOffer();b.addWidget(self.offer);b.addStretch()
        b=self.pages['manage'];self.backup_status=self.label(vault.backup_summary());b.addWidget(self.backup_status);b.addWidget(self.label('保存済みの鍵を管理します。パスワードでロック解除してください。\n導出先: m/44h/60h/0h/0/n（番号1〜5）'))
        self.unlock_password=self.field(True);b.addWidget(self.unlock_password);b.addWidget(self.button('ロック解除・アドレスを確認',self.unlock,True));b.addWidget(self.button('暗号化バックアップを保存',self.backup));b.addWidget(self.button('復元用シードを確認',self.show_seed));self.manage_output=QPlainTextEdit();self.manage_output.setReadOnly(True);b.addWidget(self.manage_output)
        self.forgot=self.button(tr('パスワードを忘れた場合'),self.forgotten)
        self.forgot.setObjectName(CHAIN+'-forgot');b.addWidget(self.forgot)
        self.reset_button=self.button(tr('ウォレットをリセット'),lambda:reset_dialog(self,CHAIN))
        self.reset_button.setAutoDefault(False)
        self.reset_button.setObjectName(CHAIN+'-reset');b.addWidget(self.reset_button)
        self.message=self.label('');box.addWidget(self.message);box.addWidget(self.button(tr('閉じる'),self.close))
        self.lock_timer=QTimer(self);self.lock_timer.setSingleShot(True);self.lock_timer.timeout.connect(self.timeout_lock);self.finished.connect(self.clear)
        self.show_page('manage' if vault.path().exists() else 'entry')
        self.direct_action=action
        if action in ('seed','backup') and vault.path().exists():
            self.heading.setText('復元用シードを確認' if action=='seed' else '暗号化バックアップを保存')
            self.manage_output.hide();self.unlock_password.setPlaceholderText('保管パスワードを入力してください')
            for w in self.pages['manage'].parentWidget().findChildren(QPushButton):w.hide()
            direct=self.button('パスワードを確認してシードを表示' if action=='seed' else 'パスワードを確認して保存先を選択',self.show_seed if action=='seed' else self.backup,True);direct.setObjectName('polygon-direct-confirm');self.pages['manage'].addWidget(direct);self.direct_button=direct
            self.unlock_password.setFocus()
    def field(self,secret=False):
        f=QLineEdit();f.setMaxLength(1024 if secret else 32)
        if secret:f.setEchoMode(QLineEdit.Password)
        return f
    def label(self,text):
        w=QLabel(text);w.setTextFormat(Qt.PlainText);w.setWordWrap(True);return w
    def button(self,text,slot,primary=False):
        b=QPushButton(text);b.clicked.connect(slot)
        if primary:b.setStyleSheet('background:#7450b4;color:white;padding:9px;border-radius:6px;')
        return b
    def show_page(self,key):
        self.stage=key;self.stack.setCurrentWidget(self.pages[key].parentWidget());self.message.clear()
        titles={'entry':'Polygonウォレット','password':'1. パスワードを設定','input':'復元する鍵を入力','recovery':'2. シード・復元内容を確認','backup':'3. バックアップを保存','done':'完了','manage':'Polygonの鍵を管理'}
        self.heading.setText(titles[key]);self.steps.setText('パスワード → シード確認 → バックアップ → 完了' if key not in ('entry','manage') else '')
    def fail(self,error):
        code=getattr(error,'code','RECOVERY_STORAGE' if isinstance(error,OSError) else CHAIN.upper()+'_OPERATION_FAILED')
        self.message.setText(tr(model.message(code))+' / '+code)
    def show_choices(self):
        self.choices['new'].setVisible(not self.resetting)
        self.choices['archive'].setVisible(not self.resetting and any(external_reset.archives(CHAIN).glob('*.dpapi')))
        self.intro.setText(tr('同じウォレットのシード・元の秘密鍵・バックアップで保管パスワードを再設定します。全アドレスが一致する場合のみ変更します。')
                           if self.resetting else tr('新しいウォレットを作るか、既存の鍵を復元します。'))
    def forgotten(self):
        self.clear()
        try:
            self.expected=external_reset.snapshot(self.owner.controller,CHAIN)
            self.resetting=True;self.saved=False;self.backup_saved=False
            self.show_choices()
            self.show_page('entry')
            self.heading.setText(tr('保管パスワードを再設定'))
        except Exception as error:self.fail(error)
    def start(self,mode='new'):
        if vault.path().exists() and (not self.resetting or mode in ('new','archive')):
            self.show_page('manage');return
        self.mode=mode;self.show_page('password')
        if self.resetting:self.heading.setText(tr('新しい保管パスワードを設定'))
    def password_next(self):
        try:
            model.require(self.password.text()==self.confirm.text(),'PASSWORD_MISMATCH');model.require(8<=len(self.password.text())<=1024,'PASSWORD_TOO_SHORT')
            self.lock_timer.start(300000)
            if self.mode=='new':self.prepare(vault.generate)
            else:
                self.show_page('input')
                notes={'seed':'番号付きシード（英語12／24単語）','private':'Polygon秘密鍵（32バイト・64桁の16進数、0x付きも可）',
                       'backup':'元のファイルのパスワードを入力して.polwalletを選択してください。',
                       'pair':'バックアップ、復元用Keyの順に選択してください。',
                       'archive':'退避時の保管パスワードを入力し、退避した鍵を選択してください。'}
                self.input_note.setText(tr(notes[self.mode]))
                by_file=self.mode in ('backup','pair','archive')
                self.input.setVisible(not by_file);self.import_next.setVisible(not by_file)
                self.choose_file.setVisible(by_file)
                self.old_password.setVisible(self.mode in ('backup','archive'))
                self.old_password_note.setVisible(self.mode in ('backup','archive'))
                self.old_password_note.setText(tr('退避時の保管パスワード') if self.mode=='archive' else tr('元のバックアップファイルのパスワード'))
                self.choose_file.setText(tr('退避した鍵を選択') if self.mode=='archive' else tr('バックアップファイルを選択'))
        except Exception as error:self.fail(error)
    def import_input(self):
        if self.mode=='seed':self.prepare(lambda:vault.from_seed(self.input.toPlainText()))
        elif self.mode=='private':self.prepare(lambda:vault.from_private(self.input.toPlainText()))
        elif self.mode=='backup':self.restore_backup()
    def prepare(self,factory):
        try:
            model.require(self.resetting or not vault.path().exists(),'POLYGON_WALLET_EXISTS');model.require(self.password.text()==self.confirm.text() and len(self.password.text())>=8,'PASSWORD_TOO_SHORT')
            self.pending=None
            value=factory()
            if self.resetting:external_reset.verify(self.owner.controller,CHAIN,self.expected,value)
            self.pending=value;self.input.clear();self.old_password.clear();self.checked.setChecked(False);self.lock_timer.start(300000)
            words=(self.pending['mnemonic'] or '').split();self.indices=sorted(secrets.SystemRandom().sample(range(len(words)),3)) if words else []
            self.address.setText('公開アドレス 1: '+self.pending['address']);self.output.setPlainText('\n'.join('    '.join(f'{i+1:02d}. {words[i]}' for i in range(n,min(n+3,len(words)))) for n in range(0,len(words),3)) if words else '秘密鍵から読み込んだためシードはありません。元の秘密鍵の控えを保管してください。')
            for n,f in enumerate(self.answers):f.clear();f.setVisible(bool(words));f.setPlaceholderText(str(self.indices[n]+1)+'番目の単語を控えから再入力' if words else '')
            if self.resetting:
                self.commit.setText(tr('保管パスワードを変更してバックアップ保存へ'))
            else:self.commit.setText(tr('控えを確認してバックアップ保存へ'))
            self.show_page('recovery')
        except Exception as error:self.fail(error)
    def adopt(self,value):
        c=self.owner.controller;updated=json.loads(json.dumps(c.settings));profile=updated['external']['polygon'];accounts=vault.public_accounts(value)
        selected=next((i for i,a in enumerate(accounts) if a.lower()==profile['address'].lower()),0)
        profile.update(accounts=accounts,selected_account=selected,key_id=vault.fingerprint(),address=accounts[selected]);model.save_settings(updated);c.settings=updated
        c.external_cache.pop('polygon',None);c.connections.pop('polygon',None);c.manual_until['polygon']=0;c.invalidate_history('polygon');c.publish()
    def save(self):
        try:
            model.require(self.pending is not None and self.checked.isChecked(),'BACKUP_CONFIRMATION_REQUIRED')
            words=(self.pending['mnemonic'] or '').split();model.require(all(f.text().strip().lower()==words[i] for f,i in zip(self.answers,self.indices)),'RECOVERY_CONFIRMATION_FAILED')
            value=self.pending
            if self.resetting:
                external_reset.rekey(self.owner.controller,CHAIN,self.expected,value,self.password.text())
                self.saved=True;self.resetting=False;self.expected=None
            else:
                vault.save(value,self.password.text());self.saved=True;self.adopt(value)
            self.pending=None;self.output.clear();self.confirm.clear()
            for f in self.answers:f.clear()
            self.show_page('backup');self.backup()
        except Exception as error:
            if self.saved:self.pending=None;self.output.clear();self.show_page('manage')
            self.fail(error)
    def credential(self):return self.password.text() if self.saved and self.password.text() else self.unlock_password.text()
    def backup(self):
        try:
            password=self.credential();value=vault.unlock(password);self.lock_timer.start(300000)
            filename,_=QFileDialog.getSaveFileName(self,'Polygonバックアップを保存','polygon.polwallet','Polygon encrypted backup (*.polwallet)')
            if not filename:
                if self.saved:self.backup_note.setText('バックアップ未保存 — 端末内の鍵は保存済みです。')
                else:self.message.setText('バックアップ未保存（保存をキャンセルしました）')
                return
            if not filename.lower().endswith('.polwallet'):filename+='.polwallet'
            if not self.lock_timer.isActive():return
            companion=recovery.export_external(CHAIN,value,password,filename)
            self.backup_saved=True;self.done_text.setText('バックアップ保存済み\n'+filename+'\n\n公開アドレス 1: '+value['address']);self.clear();self.show_page('done')
            self.offer.start(CHAIN,filename,companion)
        except Exception as error:self.fail(error)
    def unlock(self):
        try:
            value=vault.unlock(self.unlock_password.text());self.adopt(value);self.lock_timer.start(300000);self.manage_output.setPlainText('\n'.join(f'{i+1}: {a}' for i,a in enumerate(vault.public_accounts(value))));self.message.setText('アドレスを確認しました。閉じるとロックします。')
        except Exception as error:self.fail(error)
    def show_seed(self):
        try:
            value=vault.unlock(self.unlock_password.text());self.lock_timer.start(300000);self.manage_output.show()
            self.manage_output.setPlainText('\n'.join(f'{i+1:02d}. {word}' for i,word in enumerate(value['mnemonic'].split())) if value['mnemonic'] else '個別秘密鍵からの読み込みのため、シードはありません。')
        except Exception as error:self.fail(error)
    def restore_backup(self):
        try:
            if self.mode=='archive':
                filename,_=QFileDialog.getOpenFileName(self,tr('退避した鍵を選択'),str(external_reset.archives(CHAIN)),CHAIN+' (*.dpapi)')
                if filename:self.prepare(lambda:external_reset.read_archive(CHAIN,filename,self.old_password.text()))
                return
            filename,_=QFileDialog.getOpenFileName(self,'Polygonバックアップを選択','','Polygon encrypted backup (*.polwallet)')
            if filename:
                if self.mode=='pair':
                    key=choose_key(self,CHAIN)
                    if key:self.prepare(lambda:recovery.load_pair(CHAIN,filename,key))
                else:self.prepare(lambda:vault.read_backup(filename,self.old_password.text()))
        except Exception as error:self.fail(error)
    def closeEvent(self,event):
        self.clear();super().closeEvent(event)
    def clear(self,*_):
        self.lock_timer.stop();self.pending=None;self.offer.clear();self.resetting=False;self.expected=None;self.checked.setChecked(False)
        for w in (self.input,self.output,self.password,self.confirm,self.old_password,self.unlock_password,self.manage_output,*self.answers):w.clear()
    def timeout_lock(self):
        self.clear();self.show_choices();self.show_page('manage' if vault.path().exists() else 'entry');self.message.setText('秘密情報の表示を終了してロックしました。')
