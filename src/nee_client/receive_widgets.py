"""Native receive code and unified reception artwork. No remote QR service."""
import segno
from PySide6.QtCore import Qt,QRectF,QSize
from PySide6.QtGui import QPainter,QColor,QFont,QPixmap
from PySide6.QtWidgets import QWidget,QVBoxLayout
from .widgets import label,button,NAVY
from .language import tr

class ReceiveQR(QWidget):
 def __init__(self,address,parent=None):
  super().__init__(parent);self.address=address;self.setObjectName('receive-qr');self.setFixedSize(248,248)
  self.matrix=tuple(tuple(row) for row in segno.make_qr(address,error='m',encoding='utf-8').matrix)
  self.setAccessibleName(tr('受取公開アドレスのQRコード'));self.setToolTip(tr('公開アドレスのみを含みます。チェーンは画面の表示を確認してください。'))
 def paintEvent(self,event):
  p=QPainter(self);p.fillRect(self.rect(),Qt.white);n=len(self.matrix);scale=max(1,min(self.width(),self.height())//(n+8));offset=(self.width()-scale*(n+8))//2+4*scale
  p.setPen(Qt.NoPen);p.setBrush(Qt.black)
  for y,row in enumerate(self.matrix):
   for x,v in enumerate(row):
    if v:p.drawRect(offset+x*scale,offset+y*scale,scale,scale)

class YellowN(QWidget):
 def __init__(self):super().__init__();self.setFixedSize(42,42);self.setObjectName('drawer-n-logo');self.setAccessibleName(tr('黄色いnロゴ'))
 def paintEvent(self,event):
  p=QPainter(self);p.setRenderHint(QPainter.Antialiasing);p.setPen(Qt.NoPen);p.setBrush(QColor('#ffdb49'));p.drawRoundedRect(self.rect(),9,9)
  p.setPen(QColor(NAVY));p.setFont(QFont('Segoe UI',28,QFont.Bold));p.drawText(self.rect().adjusted(0,-4,0,0),Qt.AlignCenter,'n')

class Reception(QWidget):
 """One paint surface puts the mascot behind the counter with no layout gap."""
 def __init__(self,path,callback):
  super().__init__();self.setObjectName('reception-unified');self.pixmap=QPixmap(str(path));self.setMinimumHeight(312)
  self.text=label(tr('にぃこが、NEECOの機能をご案内。'),11,'#ffffff',wrap=True)
  self.action=button(tr('NEECOマネージャー'),callback,True,'nee-manager')
 def resizeEvent(self,event):
  super().resizeEvent(event);height=82;top=self.height()-height
  self.text.setParent(self);self.action.setParent(self);self.text.setGeometry(12,top+9,self.width()-24,22);self.action.setGeometry(12,top+36,self.width()-24,36);self.text.show();self.action.show()
 def paintEvent(self,event):
  p=QPainter(self);p.setRenderHint(QPainter.SmoothPixmapTransform);top=self.height()-82
  if not self.pixmap.isNull():
   # Original transparent art has horizontal margins; select the complete head and upper torso.
   source=QRectF(self.pixmap.width()*.145,self.pixmap.height()*.015,self.pixmap.width()*.71,self.pixmap.height()*.68)
   scale=min((self.width()-8)/source.width(),(top+32)/source.height());w=source.width()*scale;h=source.height()*scale
   p.drawPixmap(QRectF((self.width()-w)/2,top-h+30,w,h),self.pixmap,source)
  p.fillRect(0,top,self.width(),82,QColor(NAVY));p.fillRect(0,top,self.width(),6,QColor('#d4b365'))
