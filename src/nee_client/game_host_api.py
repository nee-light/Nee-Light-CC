"""Public UI/audio surface used exclusively by the separate optional-game host.

No wallet, signing key, auth session or transaction function is exposed here.
The parent sends only a bounded public status packet and sound preferences.
"""
import re,time
from PySide6.QtCore import QObject,Signal
from PySide6.QtWidgets import QWidget,QVBoxLayout,QLabel

from .language import tr

API='nee-game-host-2'

class SoundState(QObject):
    changed=Signal(bool,int)
    def __init__(self,settings,parent=None):
        super().__init__(parent);self.enabled=bool(settings.get('enabled',False));self.volume=settings.get('volume',50)
    def settings(self,on,volume):self.enabled=bool(on);self.volume=volume;self.changed.emit(self.enabled,self.volume)

class GamePage(QWidget):
    def __init__(self,host,game,package):
        super().__init__(host);self.owner=host;self.game=game;self.package=package;self.at=0;self.last_network=None
        box=QVBoxLayout(self);box.setContentsMargins(0,0,0,0);box.setSpacing(0)
        self.surface=QWidget();self.surface.setStyleSheet('background:'+package['ui']['palette']['surface']+';');box.addWidget(self.surface,1)
        self.footer=QLabel(tr('Nee Light Chain ○ 接続確認中 / — ブロック高 / ウォレット未取得'));self.footer.setContentsMargins(8,6,8,6);self.footer.setObjectName('game-network-footer')
        colors=package['ui']['palette'];self.footer.setStyleSheet('background:'+colors['footer']+';color:'+colors['ink']+';font-size:12px;');box.addWidget(self.footer)
        self.sound=SoundState(host.controller.settings.get('sound',{}),self)
    def request_action(self,kind,value):self.owner.request_action(kind,value)
    def financial_state(self,value):pass
    def set_sound_enabled(self,on):self.owner.set_sound_enabled(on)
    def update_state(self,value):
        if value.get('state')=='active':
            v=value['network'];self.last_network=v;self.at=time.monotonic()
            amount=int(v['balance']);decimals=v['decimals'];unit=10**decimals
            text=f'{amount//unit:,}'+(('.'+str(amount%unit).zfill(decimals)) if decimals else '')
            connection='Nee Light Chain ● Online'+(' ('+v['code']+')' if v['code']!='RUNNING' else '')
            suffix=tr(' / {0} ブロック高 / ウォレット {1} NEECO', v["height"], text)
            self.footer.setText(connection+suffix)
        else:
            self.at=0
            detail=tr('接続を確認できません')
            self.footer.setText('Nee Light Chain ○ Offline / '+detail+' ('+str(value.get('code','NETWORK_ERROR'))+')')
    def age(self):
        if self.at and time.monotonic()-self.at>=35:
            self.footer.setText(tr('Nee Light Chain ○ 再確認中 / 高さ・残高は前回取得値'))
            self.at=0
    def begin_close(self):pass
    def stop_audio(self):pass
