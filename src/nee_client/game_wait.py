"""Shared mascot waiting surface for launch, return and unresolved settlement."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QBoxLayout,QSizePolicy
from .shared_assets import neeko_path
from .widgets import Art,label,button
from .language import tr

class GameWait(QWidget):
 def __init__(self,root,close,check,parent=None):
    super().__init__(parent);box=QVBoxLayout(self);box.setContentsMargins(24,20,24,20);box.addStretch()
    art=Art(neeko_path(root,'neeko_004'),240);art.setMinimumHeight(90);box.addWidget(art)
    self.title=label('Now Loading…',30,wrap=True,name='game-wait-title');self.title.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred);self.title.setAlignment(Qt.AlignCenter);box.addWidget(self.title)
    self.detail=label(tr('ゲームの登録・接続・残高を確認しています。'),15,wrap=True,name='game-wait-detail');self.detail.setAlignment(Qt.AlignCenter);box.addWidget(self.detail)
    box.addStretch();self.actions=QBoxLayout(QBoxLayout.LeftToRight);self.check=button(tr('同じ結果を確認'),check,name='game-wait-check');self.back=button(tr('メイン画面へ戻る'),close,name='game-wait-back');self.actions.addWidget(self.check);self.actions.addWidget(self.back);box.addLayout(self.actions);self.check.hide();self.back.hide()
 def resizeEvent(self,event):
    super().resizeEvent(event)
    self.actions.setDirection(QBoxLayout.TopToBottom if self.width()<520 else QBoxLayout.LeftToRight)
 def show_state(self,state,detail=''):
    self.title.setText('Now Loading…' if state=='loading' else 'Thank you.' if state in ('closing','pending','closed') else tr('接続を確認してください'))
    self.detail.setText(detail or tr({'loading':'ゲームの登録・接続・残高を確認しています。','closing':'ゲーム残高を精算しています。しばらくお待ちください。','pending':'精算結果を確認できていません。記録を保持しています。Core・Nodeの復旧後に同じ結果を確認できます。','closed':'ゲーム残高の返却を確認しました。'}.get(state,'')))
    self.check.setVisible(state=='pending');self.back.setVisible(state in ('pending','error'));self.back.setText(tr('メイン画面へ戻る（精算待ち）' if state=='pending' else 'メイン画面へ戻る'))
