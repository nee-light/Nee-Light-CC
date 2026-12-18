"""Shared reel/help artwork. Sprite atlas stays byte-identical to approved art."""
from PySide6.QtCore import Qt,QRectF,QPointF
from PySide6.QtGui import QPainter,QColor,QPen,QLinearGradient,QRadialGradient,QPainterPath,QPixmap

class SlotArt:
 def __init__(self,root):
  self.coin=QPixmap(str(root/'assets/history/external/ntt.png'));self.sheet=QPixmap(str(root/'assets/art/games/symbols-074.png'))
  # Front-facing, separate atlas regions, without logo tiles or perspective.
  bounds={'seven':(104,231,254,312),'niiko':(405,168,418,378),'pig':(867,207,395,354),'chicken':(1301,164,388,403),'rabbit':(1755,164,339,404)}
  self.sprites={name:self.sheet.copy(*r) for name,r in bounds.items()}
 def draw(self,p,name,r):
  p.save();p.translate(r.x(),r.y());scale=min(r.width()/120,r.height()/100);p.translate((r.width()-120*scale)/2,(r.height()-100*scale)/2);p.scale(scale,scale);p.setPen(QPen(QColor('#21314c'),2))
  if name=='coin':p.drawPixmap(QRectF(14,3,92,92).toRect(),self.coin)
  elif name in self.sprites:
   pixmap=self.sprites[name];area=QRectF(5,3,110,94);ratio=min(area.width()/pixmap.width(),area.height()/pixmap.height());w=pixmap.width()*ratio;h=pixmap.height()*ratio
   p.drawPixmap(QRectF(area.center().x()-w/2,area.center().y()-h/2,w,h),pixmap,QRectF(pixmap.rect()))
  elif name=='bell':
   grad=QLinearGradient(30,0,90,85);grad.setColorAt(0,QColor('#fff6b2'));grad.setColorAt(.4,QColor('#ffcf22'));grad.setColorAt(1,QColor('#a96312'));p.setBrush(grad);p.setPen(QPen(QColor('#8d5011'),3));p.drawEllipse(QRectF(50,6,20,16));path=QPainterPath();path.moveTo(19,73);path.cubicTo(37,56,24,22,59,19);path.cubicTo(94,21,84,59,101,73);path.closeSubpath();p.drawPath(path);p.drawEllipse(QRectF(17,66,86,17));p.drawEllipse(QRectF(53,80,18,14));p.setBrush(QColor('#fff8d9'));p.setPen(Qt.NoPen);p.drawEllipse(QRectF(43,29,9,21))
  elif name=='penguin':
   p.setBrush(QColor('#18314e'));p.drawEllipse(QRectF(23,8,75,80));p.drawEllipse(QRectF(11,44,24,37));p.drawEllipse(QRectF(89,44,22,37));p.setBrush(QColor('#f5fbff'));p.drawEllipse(QRectF(31,25,59,59));p.setBrush(QColor('#eea21f'));p.drawEllipse(QRectF(28,83,27,12));p.drawEllipse(QRectF(70,83,27,12));p.drawEllipse(QRectF(54,45,16,10));p.setBrush(QColor('#15263d'));p.drawEllipse(QRectF(43,32,8,11));p.drawEllipse(QRectF(73,32,8,11))
  elif name=='watermelon':
   p.setBrush(QColor('#2eaf60'));p.setPen(QPen(QColor('#133b31'),3));path=QPainterPath();path.moveTo(10,25);path.lineTo(109,25);path.cubicTo(99,99,30,99,10,25);p.drawPath(path);p.setBrush(QColor('#fff4b7'));p.drawChord(QRectF(17,-15,85,95),180*16,180*16);p.setBrush(QColor('#f94d50'));p.setPen(Qt.NoPen);path=QPainterPath();path.moveTo(19,28);path.lineTo(101,28);path.cubicTo(90,81,35,81,19,28);p.drawPath(path);p.setBrush(QColor('#292635'))
   for x,y in [(36,39),(59,44),(82,39),(48,58),(74,57)]:p.drawEllipse(QRectF(x,y,4,8))
  elif name=='cherry':
   p.setPen(QPen(QColor('#31723c'),5));p.drawLine(QPointF(40,56),QPointF(76,13));p.drawLine(QPointF(84,57),QPointF(76,13));p.setBrush(QColor('#4fb355'));p.drawEllipse(QRectF(73,8,31,16))
   for x,y in [(19,46),(63,49)]:
    g=QRadialGradient(QPointF(x+12,y+10),37);g.setColorAt(0,QColor('#ffb0a1'));g.setColorAt(.3,QColor('#f44350'));g.setColorAt(1,QColor('#9c102b'));p.setBrush(g);p.setPen(QPen(QColor('#6e1c32'),2));p.drawEllipse(QRectF(x,y,39,39))
  p.restore()
