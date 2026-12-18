"""Wallet-process side of the optional-game host. Never import game modules."""
import os,secrets,sys
from pathlib import Path
from time import monotonic
from PySide6.QtCore import QProcess,QProcessEnvironment,QTimer,Qt
from PySide6.QtNetwork import QTcpServer,QHostAddress
from PySide6.QtWidgets import QPushButton,QMessageBox
from nee_core.protocol import require
from .blank_runtime import BlankPage
from .blackjack_link import blackjack_action, blackjack_state
from .quiz_link import API as QUIZ_API, quiz_action, quiz_state
from .language import language_code, tr
from .diagnosis import event, failure_fields
from .norkanoid_link import API as NORKANOID_API, action as norkanoid_action, checked_state as norkanoid_state
from .g09_link import API as G09_API, action as g09_action, checked_state as g09_state
from .g08_link import API as G08_API, action as g08_action, checked_state as g08_state
from .game_ipc import encode,decode,sound,public_state,MAX_FRAME,financial_state,financial_action,arcade_action,arcade_state,story_action,story_state

class ProcessGamePage(BlankPage):
    def __init__(self,owner,game,package):
        super().__init__(owner,game,package)
        self.return_check=QPushButton(tr('精算を再確認'));self.return_check.setObjectName('native-return-check');self.return_check.clicked.connect(lambda:getattr(self.owner,'retry_game_return',lambda:None)());self.layout().addWidget(self.return_check);self.return_check.hide()
        self.setObjectName('optional-game-process-page');self.closing=False;self.ready=False;self.connection=None;self.buffer=bytearray();self.authenticated=False;self.last_finance=None;self.last_arcade=None;self.last_story=None;self.worker=None
        from PySide6.QtWidgets import QLabel, QVBoxLayout
        self.loading = QLabel(tr('ゲームを起動しています。お待ちください。'), self.surface)
        self.loading.setAlignment(Qt.AlignCenter)
        self.loading.setStyleSheet('background:#ffffff;color:#18243c;font-size:18px;')
        QVBoxLayout(self.surface).addWidget(self.loading)
        self.return_timer = QTimer(self)
        self.return_timer.setSingleShot(True)
        self.return_timer.timeout.connect(self.return_to_wallet)
        self.last_blackjack=None
        self.last_quiz=None
        self.last_norkanoid=None
        self.last_g09=None
        self.last_g08=None
        self.g08_session_id = None
        self.g08_timeout = QTimer(self)
        self.g08_timeout.setSingleShot(True)
        self.g08_timeout.setTimerType(Qt.PreciseTimer)
        self.g08_timeout.timeout.connect(self.g08_time_expired)
        self.started_at = monotonic()
        from .game_usage import Lease
        from .game_packages import locked
        with locked(package['path'].parent):self.lease=Lease(package['path'].parent,package['hash'])
        self.token=secrets.token_hex(32);self.server=QTcpServer(self)
        require(self.server.listen(QHostAddress.LocalHost,0),'GAME_HOST_FAILED');self.name=str(self.server.serverPort())
        self.server.newConnection.connect(self.connected)
        self.process=QProcess(self);self.process.setProcessChannelMode(QProcess.MergedChannels)
        self.process.readyReadStandardOutput.connect(lambda:self.process.readAllStandardOutput())
        self.process.started.connect(lambda:self.log_startup('game_process_started'))
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(lambda error:self.failed(code=error.name))
        self.deadline=QTimer(self);self.deadline.setSingleShot(True);self.deadline.timeout.connect(lambda:self.failed(code='START_TIMEOUT'));self.deadline.start(15000)
        self.sound.changed.connect(lambda *_:self.send({'kind':'sound','value':{'enabled':self.sound.enabled,'volume':self.sound.volume}}))
        # Do not forward user API tokens or application auth environment variables.
        allowed={'PATH','SYSTEMROOT','WINDIR','COMSPEC','PATHEXT','TEMP','TMP','TMPDIR','APPDATA','LOCALAPPDATA','USERPROFILE','HOMEDRIVE','HOMEPATH','HOME','LANG','LC_ALL','DISPLAY','WAYLAND_DISPLAY','XAUTHORITY','XDG_RUNTIME_DIR','QT_QPA_PLATFORM','QT_PLUGIN_PATH','LD_LIBRARY_PATH'}
        env=QProcessEnvironment()
        for name,value in os.environ.items():
            if name.upper() in allowed:env.insert(name,value)
        env.insert('PYTHONUTF8','1');self.process.setProcessEnvironment(env)
        args=['--optional-game-host',self.name,self.token]
        if not getattr(sys,'frozen',False):args.insert(0,str(owner.root/'app.py'))
        self.process.setProgram(sys.executable);self.process.setArguments(args)
        self.log_startup('game_process_launch')
        self.process.start()

    def log_startup(self, name, **fields):
        event(name, self.game['app_id'], startup=True, version=self.package.get('version'),
              elapsed_ms=int((monotonic() - self.started_at)*1000), **fields)

    def connected(self):
        candidate=self.server.nextPendingConnection()
        if self.closing or self.connection is not None:candidate.abort();candidate.deleteLater();return
        self.connection=candidate;candidate.readyRead.connect(self.read);candidate.disconnected.connect(self.disconnected)
    def read(self):
        try:
            self.buffer.extend(bytes(self.connection.readAll()));require(len(self.buffer)<=MAX_FRAME*2,'GAME_HOST_MESSAGE')
            while b'\n' in self.buffer:
                raw,_,rest=self.buffer.partition(b'\n');self.buffer=bytearray(rest);v=decode(raw)
                if not self.authenticated:
                    require(set(v)=={'kind','token'} and v['kind']=='hello' and secrets.compare_digest(v['token'],self.token),'GAME_HOST_MESSAGE')
                    self.authenticated=True;self.server.close();self.token=''
                    self.log_startup('game_process_authenticated')
                    geo=self.owner.geometry()
                    language=language_code(self.owner.controller.settings.get('language'))
                    self.send({'kind':'init','base':str(self.package['path'].parent.parent),'app_id':str(self.game['app_id']),'hash':self.package['hash'],'sound':{'enabled':self.sound.enabled,'volume':self.sound.volume},'geometry':[geo.x(),geo.y(),max(640,geo.width()),max(480,geo.height())],'language':language, 'environment':self.owner.controller.environment})
                elif v.get('kind')=='ready' and set(v)=={'kind'}:
                    if self.closing:self.send({'kind':'close'});continue
                    self.ready=True;self.deadline.stop();self.loading.hide();self.owner.hide()
                    self.log_startup('game_process_ready')
                    if self.last_finance:self.send({'kind':'finance','value':self.last_finance})
                    if self.last_arcade:self.send({'kind':'arcade','value':self.last_arcade})
                    if self.last_story:self.send({'kind':'story','value':self.last_story})
                    if self.last_g09:self.send({'kind':'g09','value':self.last_g09})
                    if self.last_g08:self.send({'kind':'g08','value':self.last_g08})
                    if self.last_norkanoid:self.send({'kind':'norkanoid','value':self.last_norkanoid})
                    if self.last_quiz:self.send({'kind':'quiz','value':self.last_quiz})
                    if self.last_blackjack:self.send({'kind':'blackjack','value':self.last_blackjack})
                    if self.last_network:self.send({'kind':'network','value':public_state({'state':'active','network':self.last_network})})
                elif v.get('kind')=='action' and set(v)=={'kind','action','value'}:
                    require(self.package['ui'].get('api')=='nee-game-host-2' and self.worker and self.worker.isRunning(),'GAME_ACTION_NOT_ALLOWED')
                    action,value=financial_action(v['action'],v['value']);self.worker.action(action,value)
                elif v.get('kind')=='arcade-action' and set(v)=={'kind','action','value'}:
                    require(self.game['app_id']=='3' and self.package['ui'].get('api')=='nee-game-host-3'
                            and self.worker and self.worker.isRunning() and not self.closing,'GAME_ACTION_NOT_ALLOWED')
                    self.worker.action(*arcade_action(v['action'],v['value']))
                elif v.get('kind')=='story-action' and set(v)=={'kind','action','value'}:
                    require(self.game['app_id']=='4' and self.package['ui'].get('api')=='nee-game-host-4'
                            and self.worker and self.worker.isRunning() and not self.closing,'GAME_ACTION_NOT_ALLOWED')
                    action,data=story_action(v['action'],v['value'])
                    if action=='open':
                        self.open_story(data)
                    else:
                        self.worker.action(action,data)
                elif v.get('kind')=='friend-action' and set(v)=={'kind','action','value'}:
                    require(self.game['app_id']=='4' and self.package['ui'].get('api')=='nee-game-host-4'
                            and self.worker and self.worker.isRunning() and not self.closing
                            and not self.worker.pending.exists(), 'GAME_ACTION_NOT_ALLOWED')
                    self.worker.friend.enqueue(v['action'], v['value'])
                elif v.get('kind')=='g09-action' and set(v)=={'kind','action','value'}:
                    require(self.owner.controller.environment in ('test','production') and self.game['app_id']=='9'
                            and self.package['ui'].get('api')==G09_API and self.worker
                            and self.worker.isRunning() and not self.closing,'GAME_ACTION_NOT_ALLOWED')
                    self.worker.action(*g09_action(v['action'],v['value']))
                elif v.get('kind')=='g08-action' and set(v)=={'kind','action','value'}:
                    require(self.owner.controller.environment in ('test', 'production') and self.game['app_id']=='8'
                            and self.package['ui'].get('api')==G08_API and self.worker
                            and self.worker.isRunning() and not self.closing,'GAME_ACTION_NOT_ALLOWED')
                    self.worker.action(*g08_action(v['action'],v['value']))
                elif v.get('kind')=='norkanoid-action' and set(v)=={'kind','action','value'}:
                    require(self.game['app_id']=='7' and self.package['ui'].get('api')==NORKANOID_API
                            and self.worker and self.worker.isRunning() and not self.closing,'GAME_ACTION_NOT_ALLOWED')
                    self.worker.action(*norkanoid_action(v['action'],v['value']))
                elif v.get('kind')=='quiz-action' and set(v)=={'kind','action','value'}:
                    require(self.game['app_id']=='6' and self.package['ui'].get('api')==QUIZ_API
                            and self.worker and self.worker.isRunning() and not self.closing,'GAME_ACTION_NOT_ALLOWED')
                    self.worker.action(*quiz_action(v['action'],v['value']))
                elif v.get('kind')=='blackjack-action' and set(v)=={'kind','action','value'}:
                    require(self.game['app_id']=='5' and self.package['ui'].get('api')=='nee-game-host-5'
                            and self.worker and self.worker.isRunning() and not self.closing,'GAME_ACTION_NOT_ALLOWED')
                    self.worker.action(*blackjack_action(v['action'],v['value']))
                elif v.get('kind')=='sound' and set(v)=={'kind','value'}:
                    value=sound(v['value']);settings=dict(self.owner.controller.settings.get('sound',{}));settings.update(value)
                    if value['volume']>0:settings['last_volume']=value['volume']
                    self.owner.controller.settings['sound']=settings
                    from . import model
                    model.save_settings(self.owner.controller.settings)
                    self.sound.settings(value['enabled'],value['volume'])
                elif v.get('kind')=='failed' and set(v)<={'kind','code','diagnostic'}:
                    detail=v.get('diagnostic', {})
                    require(type(detail) is dict,'GAME_HOST_MESSAGE')
                    self.failed(exception=detail.get('exception'), dependency=detail.get('dependency'),
                                code=detail.get('code') or v.get('code'))
                elif v.get('kind')=='closed' and set(v)<={'kind','code'}:
                    if not self.closing:self.queue_return()
                else:raise ValueError('GAME_HOST_MESSAGE')
            require(len(self.buffer)<=MAX_FRAME,'GAME_HOST_MESSAGE')
        except Exception as error:self.failed(**failure_fields(error))
    def open_story(self, data):
        if self.last_story is None:
            self.worker.action('status', {})
            return
        profile = self.last_story.get('profile') or {}
        run = profile.get('run')
        if run and run['status']=='playing':
            if run.get('rules', 1) > data.get('rules', 1):
                self.update_state({'story':dict(self.last_story, action='open', code='STORY_RULES_UNSUPPORTED')})
            else:
                self.worker.action('resume', {})
            return
        if not profile.get('enabled'):
            self.update_state({'story':dict(self.last_story, action='open', code='STORY_NOT_CONFIGURED')})
            return
        self.worker.action('open', data)

    def send(self,value):
        if self.connection and self.authenticated:self.connection.write(encode(value));self.connection.flush()
    def g08_time_expired(self):
        if self.closing or self.owner.game_page is not self or not self.g08_session_id:
            return
        self.g08_session_id = None
        owner = self.owner
        owner.end_game()
        box = QMessageBox(QMessageBox.Information, 'Neco Neko Dance',
                          tr('時間制限です。このセッションは終了しました。'), QMessageBox.Ok, owner)
        box.setAttribute(Qt.WA_DeleteOnClose)
        box.open()

    def update_state(self,value):
        if 'g08_clock' in value:
            if self.closing:
                return
            session_id, phase, remaining = value['g08_clock']
            if phase == 'active':
                new_session = self.g08_session_id != session_id
                self.g08_session_id = session_id
                if remaining is not None:
                    delay = 1000 * remaining
                    if new_session or not self.g08_timeout.isActive() or delay < self.g08_timeout.remainingTime():
                        self.g08_timeout.start(delay)
            elif phase == 'expired' and self.g08_session_id == session_id:
                self.g08_time_expired()
            else:
                self.g08_session_id = None
                self.g08_timeout.stop()
            return
        # The parent footer may retain the full state; only this allowlist crosses IPC.
        if 'quiz' in value:
            self.last_quiz=quiz_state(value['quiz'])
            if self.ready:self.send({'kind':'quiz','value':self.last_quiz})
            return
        if 'blackjack' in value:
            self.last_blackjack=blackjack_state(value['blackjack'])
            if self.ready:self.send({'kind':'blackjack','value':self.last_blackjack})
            return
        if 'friend' in value:
            if self.ready:
                self.send({'kind':'friend','value':value['friend']})
            return
        if 'story' in value:
            self.last_story=story_state(value['story'])
            if self.ready:self.send({'kind':'story','value':self.last_story})
            return
        if 'g09' in value:
            self.last_g09 = g09_state(value['g09'])
            if self.ready:
                self.send({'kind':'g09','value':self.last_g09})
            return
        if 'g08' in value:
            self.last_g08 = g08_state(value['g08'])
            if self.ready:
                self.send({'kind':'g08','value':self.last_g08})
            return
        if 'norkanoid' in value:
            self.last_norkanoid = norkanoid_state(value['norkanoid'])
            if self.ready:
                self.send({'kind':'norkanoid','value':self.last_norkanoid})
            return
        if 'arcade' in value:
            self.last_arcade=arcade_state(value['arcade'])
            if self.ready:self.send({'kind':'arcade','value':self.last_arcade})
            return
        if 'finance' in value:
            self.last_finance=financial_state(value['finance']);self.send({'kind':'finance','value':self.last_finance})
        if value.get('state')=='active':
            safe=public_state(value);super().update_state(safe);self.send({'kind':'network','value':safe})
        elif 'finance' not in value:
            super().update_state(value)
            if self.ready and value.get('state') == 'error':
                self.send({'kind':'network','value':public_state(value)})
        if value.get('state')=='return_pending':
            self.footer.setText(tr('精算を確認中です。接続を確認して「精算を再確認」を押してください。'));self.return_check.show();self.owner.show()
        elif value.get('state')=='closing':
            self.footer.setText(tr('精算を確認しています…'));self.return_check.hide()
    def rules(self):self.send({'kind':'help'})
    def age(self):super().age()
    def queue_return(self):
        # A single child exit can report error, disconnect and finished.
        if not self.closing and not self.return_timer.isActive():
            self.return_timer.start(0)

    def return_to_wallet(self):
        if not self.closing and getattr(self.owner, 'game_page', self) is self:
            self.owner.end_game()

    def disconnected(self):
        if not self.closing:
            self.log_startup('game_process_disconnected')
            self.queue_return()
    def finished(self, exit_code, exit_status):
        self.log_startup('game_process_exit', exit_code=exit_code, code=exit_status.name)
        if not self.closing:self.queue_return()
    def failed(self,**fields):
        if self.closing:return
        self.log_startup('game_process_failed', **fields)
        self.footer.setText(tr('ゲームを起動できませんでした。ゲームデータを確認してください。'))
        self.queue_return()
    def begin_close(self):
        if self.closing:return
        self.closing=True;self.return_timer.stop();self.loading.hide();self.deadline.stop();self.send({'kind':'close'});self.owner.show();self.owner.raise_()
        if not self.authenticated:
            self.server.close();self.process.terminate()
    def stop_audio(self):
        self.begin_close()
        if self.process.state()!=QProcess.NotRunning:
            if not self.process.waitForFinished(1800):
                self.process.terminate()
                if not self.process.waitForFinished(800):self.process.kill();self.process.waitForFinished(800)
        if self.connection:self.connection.abort()
        self.server.close();self.token='';self.lease.close();self.owner.show();self.owner.raise_()
        super().stop_audio()
