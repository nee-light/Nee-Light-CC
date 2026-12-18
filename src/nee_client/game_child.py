"""Separate optional-game process: verify first, then load code; no wallet session."""
import re,sys
from types import SimpleNamespace
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtNetwork import QTcpSocket,QHostAddress
from PySide6.QtWidgets import QApplication,QMainWindow,QVBoxLayout,QWidget,QDialog,QFormLayout,QCheckBox,QSlider,QDialogButtonBox
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from nee_core.protocol import require
from .game_ipc import encode,decode,sound,public_state,MAX_FRAME
from .diagnosis import failure_fields
from .blackjack_link import blackjack_action, blackjack_state
from .quiz_link import API as QUIZ_API, quiz_action, quiz_state
from .norkanoid_link import API as NORKANOID_API, action as norkanoid_action, checked_state as norkanoid_state
from .g09_link import API as G09_API, action as g09_action, checked_state as g09_state
from .g08_link import API as G08_API, action as g08_action, checked_state as g08_state
from .widgets import game_menu_bar
from .language import LANGUAGES, set_language, tr

class Host(QMainWindow):
    def __init__(self,root,socket,send):
        super().__init__();self.root=Path(root);self.page=None;self.module=None;self.loaded=None;self.socket=socket;self.send=send
        self.setWindowIcon(QIcon(str(self.root/'assets/client.ico')))
        self.controller=SimpleNamespace(settings={'sound':{'enabled':False,'volume':50}})
    def initialize(self,value):
        require(set(value)-{'language','environment'}=={'kind','base','app_id','hash','sound','geometry'}
                and value.get('language','ja') in LANGUAGES,'GAME_HOST_MESSAGE')
        require(value['app_id'] in ('2','3','4','5','6','7','8','9') and type(value['hash']) is str and re.fullmatch('[0-9a-f]{64}',value['hash']),'GAME_HOST_MESSAGE')
        if value['app_id'] in ('5', '6', '7', '9'):
            from .shared_assets import game_history_art, history_art_path
            self.setWindowIcon(QIcon(str(history_art_path(self.root, game_history_art(value['app_id'])))))
        geometry=value['geometry'];require(type(geometry) is list and len(geometry)==4 and all(type(n) is int and -32768<=n<=32768 for n in geometry) and 640<=geometry[2]<=8192 and 480<=geometry[3]<=8192,'GAME_HOST_MESSAGE')
        value_sound=sound(value['sound']);self.controller.settings['sound']=value_sound
        from .game_packages import PreviewPackages,MODULE_RUNTIME
        from .game_module_loader import load
        environment = value.get('environment', 'test')
        require(environment in ('test', 'production'), 'GAME_PREVIEW_SCOPE')
        manager=PreviewPackages(self.root,base=Path(value['base']),environment=environment)
        package,module,factory,loaded=load(manager,value['app_id'],value['hash']);self.loaded=loaded;self.module=module
        from .game_languages import supported_languages
        requested = value.get('language', 'ja')
        supported = supported_languages(value['app_id'], package['version'])
        game_language = requested if requested in supported else 'ja'
        set_language(requested, self.root)
        game={'app_id':value['app_id'],'name':package['ui']['title'],'version':package['version'],
              'language':game_language}
        self.page=factory(self,game,package)
        from .game_host_api import GamePage
        require(isinstance(self.page,GamePage),'GAME_ENTRY_INVALID')
        from . import VERSION_LABEL
        name=getattr(self.page,'localized_title',game['name'])
        self.setWindowTitle(VERSION_LABEL+' — '+name+' '+game['version']);self.setGeometry(*geometry)
        body=QWidget();box=QVBoxLayout(body);box.setContentsMargins(0,0,0,0);box.setSpacing(0)
        bar = game_menu_bar(package['ui']['palette'])
        box.addWidget(bar)
        bar.addMenu(tr('ゲーム')).addAction(tr('ゲームを閉じて戻る'),self.close)
        bar.addMenu('Version').addAction(name+' '+game['version']).setEnabled(False)
        menu=bar.addMenu(tr('サウンド'));self.toggle=menu.addAction('ON');self.toggle.setCheckable(True);self.toggle.toggled.connect(self.set_sound_enabled)
        menu.addAction(tr('音量を調整…'),self.volume_dialog)
        bar.addMenu(tr('ヘルプ')).addAction(tr('ゲームルール'),self.rules)
        self.page.sound.changed.connect(self.sync_sound);self.sync_sound(value_sound['enabled'],value_sound['volume'])
        box.addWidget(self.page,1);self.setCentralWidget(body)
        self.watch=QTimer(self);self.watch.timeout.connect(self.page.age);self.watch.start(1000)
        self.show();self.activateWindow();self.send({'kind':'ready'})
    def request_action(self,kind,value):
        if self.page and self.page.package['ui'].get('api')==G09_API:
            action,data=g09_action(kind,value)
            self.send({'kind':'g09-action','action':action,'value':data})
            return
        if self.page and self.page.package['ui'].get('api')==G08_API:
            action,data=g08_action(kind,value)
            self.send({'kind':'g08-action','action':action,'value':data})
            return
        if self.page and self.page.package['ui'].get('api')==NORKANOID_API:
            action,data=norkanoid_action(kind,value)
            self.send({'kind':'norkanoid-action','action':action,'value':data})
            return
        if self.page and self.page.package['ui'].get('api')==QUIZ_API:
            action,data=quiz_action(kind,value)
            self.send({'kind':'quiz-action','action':action,'value':data})
            return
        if self.page and self.page.package['ui'].get('api')=='nee-game-host-5':
            action,data=blackjack_action(kind,value)
            self.send({'kind':'blackjack-action','action':action,'value':data})
            return
        if self.page and self.page.package['ui'].get('api')=='nee-game-host-4':
            from .game_ipc import story_action
            action,data=story_action(kind,value)
            self.send({'kind':'story-action','action':action,'value':data})
            return
        if self.page and self.page.package['ui'].get('api')=='nee-game-host-3':
            from .game_ipc import arcade_action
            action,data=arcade_action(kind,value)
            self.send({'kind':'arcade-action','action':action,'value':data})
            return
        require(self.page and self.page.package['ui'].get('api')=='nee-game-host-2' and kind in ('choose','result'),'GAME_ACTION_NOT_ALLOWED')
        self.send({'kind':'action','action':kind,'value':value})
    def request_friend(self, kind, value):
        require(self.page and self.page.package['ui'].get('api') == 'nee-game-host-4', 'GAME_ACTION_NOT_ALLOWED')
        from .friend_link import friend_action
        action, data = friend_action(kind, value)
        self.send({'kind':'friend-action', 'action':action, 'value':data})
    def sync_sound(self,on,volume):
        before=self.toggle.blockSignals(True);self.toggle.setChecked(bool(on and volume));self.toggle.blockSignals(before)
    def apply_sound(self,value,notify=False):
        value=sound(value);self.controller.settings['sound']=value
        if self.page:self.page.sound.settings(value['enabled'],value['volume'])
        if notify:self.send({'kind':'sound','value':value})
    def set_sound_enabled(self,on):
        value=dict(self.controller.settings['sound']);value['enabled']=bool(on)
        if on and not value['volume']:value['volume']=50
        self.apply_sound(value,True)
    def volume_dialog(self):
        d=QDialog(self);d.setWindowTitle(tr('サウンド'));layout=QFormLayout(d);on=QCheckBox(tr('サウンド ON'));on.setChecked(self.page.sound.enabled);slider=QSlider(Qt.Horizontal);slider.setRange(0,100);slider.setValue(self.page.sound.volume);layout.addRow(on);layout.addRow(tr('音量'),slider)
        buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel);buttons.accepted.connect(d.accept);buttons.rejected.connect(d.reject);layout.addRow(buttons)
        if d.exec()==QDialog.Accepted:self.apply_sound({'enabled':on.isChecked(),'volume':slider.value()},True)
    def rules(self):
        if self.module and callable(getattr(self.module,'rules',None)):self.module.rules(self)
    def end_game(self):self.close()
    def closeEvent(self,event):
        if self.page:self.page.begin_close();self.page.stop_audio();self.page=None
        if self.loaded:self.loaded.close();self.loaded=None
        try:self.send({'kind':'closed'})
        except Exception:pass
        event.accept()

def main(root,args):
    require(len(args)==2 and re.fullmatch('[0-9]{1,5}',args[0]) and 0<int(args[0])<65536 and re.fullmatch('[0-9a-f]{64}',args[1]),'GAME_HOST_ARGUMENTS')
    app=QApplication.instance() or QApplication([]);app.setWindowIcon(QIcon(str(Path(root)/'assets/client.ico')));socket=QTcpSocket();buffer=bytearray()
    from nee_client.appearance import install_light_palette
    install_light_palette(app)
    def send(value):socket.write(encode(value));socket.flush()
    host=Host(root,socket,send)
    def fail(error=None):
        try:send({'kind':'failed','code':'GAME_HOST_FAILED','diagnostic':failure_fields(error)})
        except Exception:pass
        host.close();app.quit()
    def read():
        try:
            buffer.extend(bytes(socket.readAll()));require(len(buffer)<=MAX_FRAME*2,'GAME_HOST_MESSAGE')
            while b'\n' in buffer:
                raw,_,rest=buffer.partition(b'\n');buffer[:]=rest;value=decode(raw)
                if value['kind']=='init' and not host.page:host.initialize(value)
                elif value['kind']=='close' and set(value)=={'kind'}:host.close();app.quit()
                elif value['kind']=='network' and set(value)=={'kind','value'} and host.page:host.page.update_state(public_state(value['value']))
                elif value['kind']=='sound' and set(value)=={'kind','value'} and host.page:host.apply_sound(value['value'])
                elif value['kind']=='finance' and set(value)=={'kind','value'} and host.page:
                    from .game_ipc import financial_state
                    host.page.financial_state(financial_state(value['value']))
                elif value['kind']=='arcade' and set(value)=={'kind','value'} and host.page and host.page.package['ui'].get('api')=='nee-game-host-3':
                    from .game_ipc import arcade_state
                    host.page.arcade_state(arcade_state(value['value']))
                elif value['kind']=='g09' and set(value)=={'kind','value'} and host.page and host.page.package['ui'].get('api')==G09_API:
                    host.page.g09_state(g09_state(value['value']))
                elif value['kind']=='g08' and set(value)=={'kind','value'} and host.page and host.page.package['ui'].get('api')==G08_API:
                    host.page.g08_state(g08_state(value['value']))
                elif value['kind']=='norkanoid' and set(value)=={'kind','value'} and host.page and host.page.package['ui'].get('api')==NORKANOID_API:
                    host.page.norkanoid_state(norkanoid_state(value['value']))
                elif value['kind']=='quiz' and set(value)=={'kind','value'} and host.page and host.page.package['ui'].get('api')==QUIZ_API:
                    host.page.quiz_state(quiz_state(value['value']))
                elif value['kind']=='blackjack' and set(value)=={'kind','value'} and host.page and host.page.package['ui'].get('api')=='nee-game-host-5':
                    host.page.blackjack_state(blackjack_state(value['value']))
                elif value['kind']=='story' and set(value)=={'kind','value'} and host.page and host.page.package['ui'].get('api')=='nee-game-host-4':
                    from .game_ipc import story_state
                    host.page.story_state(story_state(value['value']))
                elif value['kind']=='friend' and set(value)=={'kind','value'} and host.page and host.page.package['ui'].get('api')=='nee-game-host-4':
                    host.page.friend_state(value['value'])
                elif value['kind']=='help' and set(value)=={'kind'} and host.page:host.rules()
                else:raise ValueError('GAME_HOST_MESSAGE')
            require(len(buffer)<=MAX_FRAME,'GAME_HOST_MESSAGE')
        except Exception as error:fail(error)
    socket.connected.connect(lambda:send({'kind':'hello','token':args[1]}));socket.readyRead.connect(read)
    socket.disconnected.connect(lambda:(host.close(),app.quit()));socket.errorOccurred.connect(lambda *_:fail())
    socket.connectToHost(QHostAddress.LocalHost,int(args[0]));deadline=QTimer();deadline.setSingleShot(True);deadline.timeout.connect(lambda:None if host.page else fail());deadline.start(15000)
    result=app.exec()
    if host.page:host.close()
    socket.abort();return result
