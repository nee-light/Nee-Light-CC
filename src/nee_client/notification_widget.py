"""One complete scroll per notice, followed by its configured quiet interval."""
import hashlib,time,math
from PySide6.QtCore import QTimer
from PySide6.QtGui import QPainter,QColor
from PySide6.QtWidgets import QWidget
from nee_core.protocol import decode,write_json
from . import model

class NotificationTicker(QWidget):
    def __init__(self,parent=None):
        super().__init__(parent);self.text='';self.offset=0;self.items={};self.current=None;self.completed={};self.scope=None;self.file=None;self.stale=False;self.clock=time.time
        self.setObjectName('admin-notification-ticker');self.setFixedHeight(32);self.timer=QTimer(self);self.timer.timeout.connect(self.advance);self.hide()
    def set_messages(self,items,stale=False,scope='default'):
        if scope!=self.scope:
            self.scope=scope;self.current=None;self.text='';self.completed={};self.file=model.BASE/'notice-playback'/(hashlib.sha256(scope.encode()).hexdigest()+'.json')
            try:
                if self.file.stat().st_size<=131072:
                    value=decode(self.file.read_bytes())
                    if type(value) is dict and len(value)<=1000:self.completed=value
            except Exception:pass
        self.stale=stale;now=self.clock();self.items={str(x['id']):dict(x) for x in items if x.get('expires_at',now+1)>now}
        self.completed={k:v for k,v in self.completed.items() if k in self.items and type(v) in (float,int) and math.isfinite(v) and v>=0}
        if self.current not in self.items:self.current=None;self.text=''
        self.setToolTip('\n\n'.join(x['text'] for x in self.items.values()));self.choose();self.setVisible(bool(self.items))
        if self.items and not self.timer.isActive():self.timer.start(35)
        elif not self.items:self.timer.stop()
        self.update()
    def choose(self):
        if self.current:return
        now=self.clock()
        ready=[(self.completed.get(k,0),k) for k,x in self.items.items() if x.get('expires_at',now+1)>now and (k not in self.completed or (x.get('repeat_seconds',300)>0 and now>=self.completed[k]+x.get('repeat_seconds',300)))]
        if not ready:return
        _,key=min(ready);self.current=key;self.text=self.items[key]['text'].replace('\n',' ').replace('\r',' ').replace('\t',' ')
        if self.stale:self.text='【通知の再確認待ち】 '+self.text
        self.offset=-max(0,self.width()-12)
    def advance(self):
        now=self.clock()
        if self.current and self.items[self.current].get('expires_at',now+1)<=now:self.current=None;self.text=''
        self.choose()
        if self.current:
            self.offset+=1
            if self.offset>self.fontMetrics().horizontalAdvance(self.text)+12:
                self.completed[self.current]=now;self.current=None;self.text=''
                # Failure to save playback timing must never stop the Client.
                try:write_json(self.file,self.completed)
                except Exception:pass
        self.update()
    def paintEvent(self,event):
        p=QPainter(self);p.fillRect(self.rect(),QColor('#fff0ef'));p.setPen(QColor('#bf2436'))
        y=(self.height()+self.fontMetrics().ascent()-self.fontMetrics().descent())//2
        if self.text:p.drawText(12-self.offset,y,self.text)
