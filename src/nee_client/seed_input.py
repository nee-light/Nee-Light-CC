"""Native BIP39 word cards; no seed leaves this widget until explicit review."""
import re
import unicodedata
from mnemonic import Mnemonic
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLineEdit, QCompleter, QApplication, QPushButton
from .widgets import label, button, row, MUTED

WORDS = tuple(Mnemonic('english').wordlist)
WORD_SET = frozenset(WORDS)


class WordEdit(QLineEdit):
    separated = Signal()
    pasted = Signal(str)

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.Paste):
            self.paste_text(QApplication.clipboard().text());event.accept();return
        if event.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter, Qt.Key_Tab):
            self.separated.emit();event.accept();return
        super().keyPressEvent(event)

    def paste_text(self,text):
        start=self.selectionStart()
        if start<0:start=self.cursorPosition();end=start
        else:end=start+len(self.selectedText())
        combined=self.text()[:start]+text+self.text()[end:]
        self.clear();self.pasted.emit(combined)

    def insert(self, text):
        if re.search(r'\s', text):
            self.pasted.emit(text)
        else:
            super().insert(text)

    def dropEvent(self, event):
        if event.mimeData().hasText():
            self.paste_text(event.mimeData().text());event.acceptProposedAction()
        else:
            super().dropEvent(event)


class SeedInput(QWidget):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent);self.setObjectName('restore-seed')
        self.words=[];self.edit_index=None;self.tiles=[];self.columns=0
        box=QVBoxLayout(self);box.setContentsMargins(0,0,0,0);box.setSpacing(9)
        box.addWidget(label('英語24単語を順番どおり入力。スペース・Enterで1語ずつ確定します。\nまとめて貼り付ける場合も、単語の間はスペースまたは改行で区切ってください。',12,MUTED,wrap=True))
        self.cards=QWidget();self.grid=QGridLayout(self.cards);self.grid.setContentsMargins(0,0,0,0);self.grid.setSpacing(6);box.addWidget(self.cards)
        self.entry=WordEdit();self.entry.setObjectName('seed-word-entry');self.entry.setPlaceholderText('1番目の単語 / 候補から選択できます');self.entry.setMaxLength(4096)
        self.completer=QCompleter(list(WORDS),self.entry);self.completer.setCaseSensitivity(Qt.CaseInsensitive);self.completer.setFilterMode(Qt.MatchStartsWith);self.completer.setMaxVisibleItems(7);self.entry.setCompleter(self.completer)
        self.completer.activated.connect(self.complete);self.entry.separated.connect(self.commit);self.entry.pasted.connect(self.paste)
        self.entry.textChanged.connect(self.text_changed)
        box.addWidget(row((self.entry,1),button('確定',self.commit,name='seed-word-add')))
        self.count=label('',12,MUTED,name='seed-word-count');box.addWidget(row((self.count,1),button('すべて消す',self.clear,name='seed-clear')))
        self.note=label('',12,'#ad3b4c',wrap=True,name='seed-input-note');box.addWidget(self.note);self.rebuild()

    def text_changed(self, text):
        # Includes context-menu paste / middle-button paste / IME commit.
        if re.search(r'\s', text):
            self.entry.blockSignals(True);self.entry.clear();self.entry.blockSignals(False);self.paste(text)

    def complete(self, word):
        self.entry.setText(word);self.commit()

    def commit(self):
        word=unicodedata.normalize('NFKD',self.entry.text()).strip().lower()
        if not word:return
        if self.edit_index is None and len(self.words)>=24:
            self.note.setText('24単語までです。番号のカードを押すと修正できます。');return
        if self.edit_index is None:self.words.append(word)
        else:self.words[self.edit_index]=word
        self.edit_index=None;self.entry.clear();self.completer.popup().hide();self.rebuild();self.changed.emit()

    def paste(self,text):
        if len(text)>8192:
            self.note.setText('入力が長すぎます。24単語のシードを確認してください。');return
        parts=unicodedata.normalize('NFKD',text).lower().split()
        # Accept a copied numbered seed display, without treating its numbers as words.
        parts=[re.sub(r'^\d{1,2}[.)](?=[a-z])','',p) for p in parts if not re.fullmatch(r'\d{1,2}[.)]',p)]
        if self.entry.text().strip():parts[0:0]=[self.entry.text().strip().lower()]
        available=24-len(self.words)+(1 if self.edit_index is not None else 0)
        if len(parts)>available:
            self.note.setText('24単語を超えます。入力は追加していません。先に「すべて消す」で入れ直せます。');return
        if self.edit_index is not None and parts:
            self.words[self.edit_index:self.edit_index+1]=parts;self.edit_index=None
        else:self.words.extend(parts)
        self.entry.clear();self.rebuild();self.changed.emit()

    def edit(self,index):
        self.edit_index=index;self.entry.setText(self.words[index]);self.entry.selectAll();self.entry.setFocus();self.entry.setPlaceholderText(str(index+1)+'番目を修正')

    def remove(self,index):
        self.words.pop(index);self.edit_index=None;self.entry.clear();self.rebuild();self.changed.emit()

    def rebuild(self):
        for tile in self.tiles:tile.deleteLater()
        self.tiles=[]
        while self.grid.count():self.grid.takeAt(0)
        for i,word in enumerate(self.words):
            tile=row((button(f'{i+1:02d}  {word}',lambda _,n=i:self.edit(n),name='seed-card-'+str(i+1)),1),button('×',lambda _,n=i:self.remove(n)),spacing=0)
            tile.layout().itemAt(1).widget().setFixedWidth(28)
            for child in tile.findChildren(QPushButton):
                child.setStyleSheet('padding:5px 3px;min-height:16px;border-color:'+('#d7e1ef' if word in WORD_SET else '#ad3b4c')+';')
            self.tiles.append(tile)
        self.reflow();self.count.setText(f'{len(self.words)} / 24単語  ·  カードを押すと修正、×で削除')
        bad=[str(i+1) for i,w in enumerate(self.words) if w not in WORD_SET]
        self.note.setText(('辞書にない単語：'+', '.join(bad)+'番。候補を選んで修正してください。') if bad else '')
        self.entry.setPlaceholderText(str(min(24,len(self.words)+1))+'番目の単語 / 候補から選択')

    def reflow(self):
        self.columns=max(1,min(4,self.width()//155))
        for i,tile in enumerate(self.tiles):self.grid.addWidget(tile,i//self.columns,i%self.columns)
        for i in range(4):self.grid.setColumnStretch(i,1 if i<self.columns else 0)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if max(1,min(4,self.width()//155))!=self.columns:
            while self.grid.count():self.grid.takeAt(0)
            self.reflow()

    def toPlainText(self):
        self.commit();return ' '.join(self.words)

    def setPlainText(self,text):
        self.clear();self.paste(text)

    def clear(self):
        self.words.clear();self.edit_index=None;self.entry.clear();self.rebuild();self.changed.emit()
