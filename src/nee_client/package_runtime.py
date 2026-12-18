"""Bounded declarative UI for optional games; wallet authority stays in host."""
import hashlib,json,time
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QPushButton,QSpinBox,QScrollArea
from nee_core.protocol import require,CoreError,write_json
from . import model
from .slot_worker import SlotWorker
from .widgets import label,Art
from .game_packages import Packages,read_json

def journal(aid,chain,account,environment):
    return model.BASE/environment/'games'/aid/hashlib.sha256((chain+'\0'+account).encode()).hexdigest()/'pending.json'

def pending_games(chain,account,environment):
    scope=hashlib.sha256((chain+'\0'+account).encode()).hexdigest()
    # A session or pinned package remains until certified main-chain settlement.
    return [p for p in (model.BASE/environment/'games').glob('*/'+scope+'/*')
            if p.name in ('pending.json','session.json','package.json','lease.json')]

class PackageWorker(SlotWorker):
    def __init__(self,*args,package=None,root=None,**kwargs):
        super().__init__(*args,**kwargs);self.package=package;self.root=root
    def journal(self):return journal(self.app_id,self.profile['chain_id'],self.wallet.account,self.environment)
    def execute(self,kind,data):
        if kind=='nlsc.deposit':write_json(self.journal().with_name('package.json'),{'hash':self.package['hash'],'play_id':None})
        return super().execute(kind,data)
    def read_contract(self,b):
        try:return self.package_contract(b)
        except (OSError,ValueError,TypeError,KeyError):raise CoreError('GAME_PACKAGE_INVALID') from None
    def package_contract(self,b):
        p=b.get('play');m=b.get('module');require(m is not None,'GAME_MODULE_NOT_REGISTERED')
        pin=self.journal().with_name('package.json')
        if p and pin.exists():
            saved=read_json(pin);self.package=Packages(self.root,profile=self.profile,environment=self.environment).installed(self.app_id,saved['hash'])
        require(self.package and self.package['module_hash']==b.get('module_hash'),'GAME_PACKAGE_MODULE_MISMATCH')
        require(set(a['id'] for a in self.package['ui']['actions'])<=set(m['actions']),'GAME_ACTION_NOT_ALLOWED')
        if p:write_json(pin,{'hash':self.package['hash'],'play_id':p['play_id']})
        return m
    def augment_play(self,p,row):pass
    def action_types(self):
        module=(self.last_snapshot or {}).get('module') or {}
        return set(module['actions']) if module else {a['id'] for a in self.package['ui']['actions']} if self.package else set()
    def dispatch_action(self,kind,value):
        if kind not in self.action_types():raise CoreError('GAME_ACTION_NOT_ALLOWED')
        a=next(a for a in self.package['ui']['actions'] if a['id']==kind)
        self.game_command(kind,a['data'])
    def finish_return(self,*args,**kwargs):
        done=super().finish_return(*args,**kwargs)
        if done:self.journal().with_name('package.json').unlink(missing_ok=True)
        return done

class PackagePage(QWidget):
    def __init__(self,owner,game):
        super().__init__(owner);self.owner=owner;self.game=game;self.worker=None;self.at=0;self.busy=True;self.closing=False
        self.package=None
        if not game.get('_recover_only'):
            self.package=Packages(owner.root,profile=owner.controller.settings['networks'][owner.controller.environment],environment=owner.controller.environment).installed(str(game['app_id']));require(self.package,'GAME_PACKAGE_MISSING')
        self.ui=self.package['ui'] if self.package else {'title':'未完了プレイの精算確認','widgets':[],'actions':[]};box=QVBoxLayout(self);box.addWidget(label(self.ui['title'],24))
        from .native_audio import Mixer
        from .shared_sound import prepare_se_memory
        self.mixer=Mixer();self.mixer.start();sound=owner.controller.settings.get('sound',{})
        self.mixer.configure(sound.get('enabled',False),sound.get('volume',50));self.mixer.load(prepare_se_memory(owner.root))
        scroll=QScrollArea();scroll.setWidgetResizable(True);content=QWidget();body=QVBoxLayout(content);scroll.setWidget(content);box.addWidget(scroll,1);self.state_widgets=[]
        for w in self.ui['widgets']:
            if w['type']=='label':body.addWidget(label(w['text'],14,wrap=True))
            elif w['type']=='state':
                item=label('確認中',14,wrap=True);body.addWidget(item);self.state_widgets.append((w['pointer'],item))
            elif w['type']=='image':body.addWidget(Art(self.package['path']/w['path'],w.get('height',240)))
            elif w['type']=='neeko':
                from .shared_assets import neeko_path
                body.addWidget(Art(neeko_path(owner.root,'neeko_'+w['id']),w.get('height',240)))
        body.addStretch();deposit=QHBoxLayout();self.amount=QSpinBox();self.amount.setRange(0,2100);self.amount.setSuffix(' NEECO');deposit.addWidget(self.amount)
        self.deposit=QPushButton('NEECOを預ける');self.deposit.clicked.connect(lambda:self.send('deposit',str(self.amount.value()*100)));deposit.addWidget(self.deposit);box.addLayout(deposit)
        self.buttons=[];actions=QHBoxLayout()
        for a in self.ui['actions']:
            b=QPushButton(a['text']);b.clicked.connect(lambda checked=False,kind=a['id']:self.send(kind));actions.addWidget(b);self.buttons.append(b)
        box.addLayout(actions);self.check=QPushButton('状態を確認');self.check.clicked.connect(lambda:self.send('check'));box.addWidget(self.check)
        self.footer=label('チェーンの状態を確認しています。',13,wrap=True);box.addWidget(self.footer);self.sync(False)
    def send(self,kind,value=None):
        if self.worker and self.worker.isRunning() and (not self.busy or kind=='check'):
            self.busy=True;self.sync(False);self.worker.action(kind,value)
            action=next((a for a in self.ui['actions'] if a['id']==kind),{})
            if action.get('se'):self.mixer.se(action['se'])
    def sync(self,enabled):
        self.deposit.setEnabled(enabled and not self.closing)
        for b in self.buttons:b.setEnabled(enabled and not self.closing and bool(getattr(self,'has_play',False)))
    def update_state(self,value):
        state=value.get('state');self.busy=state!='active';self.sync(False)
        if state=='active':
            data=value['slots'];p=data.get('play');self.has_play=bool(p and not p.get('closed'));self.at=time.monotonic()
            self.footer.setText('Online / 高さ '+str(data['height'])+' / 保持 NEECO '+model.format_amount(p['held'],data['decimals']) if p else 'Online / NEECOを預けて開始できます。')
            for pointer,item in self.state_widgets:
                v=p or {}
                for part in pointer.split('/'):v=v.get(part,'') if isinstance(v,dict) else ''
                item.setText(json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else str(v))
            self.sync(bool(data.get('renderable')) and (self.has_play or data['availability'].get('start_allowed')))
        elif state in ('closing','return_pending'):
            self.footer.setText('精算を確認しています。完了前に新しいプレイを開始しません。')
        else:self.footer.setText('状態を再確認してください。 '+str(value.get('code') or '通信を確認中'))
    def begin_close(self):self.closing=True;self.sync(False)
    def stop_audio(self):
        if hasattr(self,'mixer'):self.mixer.close()
        from .game_packages import cleanup
        cleanup()
    def age(self):
        if self.at and time.monotonic()-self.at>25:self.busy=True;self.sync(False);self.footer.setText('接続状態を再確認中です。新しい操作を停止しています。')
