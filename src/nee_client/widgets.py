"""Native Qt visual components drawn from the supplied design reference."""
from pathlib import Path
from PySide6.QtCore import Qt,QRectF,QSize,Signal
from PySide6.QtGui import QColor,QPainter,QFont,QFontMetrics,QPixmap,QLinearGradient,QIcon,QPainterPath
from PySide6.QtWidgets import QWidget,QLabel,QPushButton,QFrame,QVBoxLayout,QHBoxLayout,QSizePolicy,QDialog,QScrollArea,QLineEdit,QMenuBar

NAVY='#18243c';MUTED='#657b9d';LINE='#d7e1ef';YELLOW='#ffdb49';BACKGROUND='#f2f5f8'
TONES={
 'unknown':('未取得','#eef1f5','#e6ebf1','#c7d0dd',NAVY),
 'blue':('薄いブルー','#edf5fd','#d8e9fa','#b4cde8',NAVY),
 'green':('薄いグリーン','#eef9ef','#d5ebdd','#a7cbb4',NAVY),
 'orange':('薄いオレンジ','#fff5e8','#f6ddbd','#e2c392',NAVY),
 'silver':('シルバー','#f8fafb','#dbe2e8','#b3bdc8',NAVY),
 'gold':('ゴールド','#fff7d8','#ecd385','#d4b858',NAVY),
 'rose':('ローズ','#fff1f3','#edc7cf','#d89aa9',NAVY),
 'red':('レッド','#ad3b4c','#792b3c','#ac5f69','#ffffff'),
 'black':('ブラック','#344158','#172237','#54647e','#ffffff')}
STYLE='''
QMainWindow,QDialog {background:#f2f5f8;color:#18243c;}
QWidget {font-family:"Segoe UI","Yu Gothic UI","Noto Sans CJK JP";font-size:13px;color:#18243c;}
QLabel {background:transparent;}
QPushButton {background:white;border:1px solid #d7e1ef;border-radius:6px;padding:9px 15px;min-height:16px;}
QPushButton:hover {background:#f5f8fc;border-color:#a0b4d0;}
QPushButton:focus {border:2px solid #bb9714;padding:8px 14px;}
QPushButton:disabled {color:#a5adbb;background:#f7f8fa;border-color:#e4e9f1;}
QPushButton[primary="true"] {background:#ffdb49;border-color:#ffdb49;}
QPushButton[primary="true"]:hover {background:#ffe578;}
QPushButton[primary="true"]:disabled {background:#f5edbd;color:#b5ac7b;border-color:#f5edbd;}
QPushButton[flatLink="true"] {background:transparent;border:0;text-align:left;padding:4px 0;color:#657b9d;}
QLineEdit,QPlainTextEdit,QComboBox {background:white;border:1px solid #d7e1ef;border-radius:5px;padding:9px;selection-background-color:#ffdb49;selection-color:#18243c;}
QLineEdit:focus,QPlainTextEdit:focus,QComboBox:focus {border-color:#b99a32;}
QMenuBar {background:white;border-bottom:1px solid #d7e1ef;padding:5px 12px;}
QMenuBar::item {padding:6px 10px;background:transparent;}
QMenuBar::item:selected,QMenu::item:selected {background:#fff2b5;}
QMenu {background:white;border:1px solid #d7e1ef;padding:6px;}
QMenu::item {padding:9px 25px;}
QTabBar {background:white;}
QTabBar::tab {padding:21px 22px;background:white;border-bottom:3px solid transparent;}
QTabBar::tab:selected {border-bottom:3px solid #ffdb49;color:#18243c;}
QTabBar::tab:!selected {color:#657b9d;}
QScrollArea {border:0;background:transparent;}
QScrollArea > QWidget > QWidget, QWidget#game-information-column {background:#ffffff;}
QAbstractItemView,QTextEdit,QAbstractSpinBox,QTabWidget::pane {
 background:#ffffff;color:#18243c;alternate-background-color:#f2f5f8;
 selection-background-color:#ffdb49;selection-color:#18243c;
}
QTableView {gridline-color:#d7e1ef;}
QHeaderView,QHeaderView::section,QTableCornerButton::section {
 background:#f2f5f8;color:#18243c;
}
QHeaderView::section {border:1px solid #d7e1ef;padding:3px;}
QToolTip {background:#ffffff;color:#18243c;border:1px solid #d7e1ef;}
QProgressBar {background:#ffffff;color:#18243c;border:1px solid #d7e1ef;text-align:center;}
QProgressBar::chunk {background:#ffdb49;}
QScrollBar:vertical {width:10px;background:#f2f5f8;}
QScrollBar::handle:vertical {background:#bac6d5;min-height:25px;border-radius:4px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QFrame[panel="true"] {background:white;border:1px solid #d7e1ef;border-radius:9px;}
QCheckBox {spacing:9px;padding:4px 0;}
QRadioButton {spacing:9px;padding:6px;}
'''

def game_menu_bar(palette):
    background, foreground = palette['bar'], palette['ink']
    bar = QMenuBar()
    bar.setNativeMenuBar(False)
    bar.setStyleSheet(f"""
        QMenuBar {{ background-color: {background}; color: {foreground}; }}
        QMenuBar::item {{ background-color: transparent; color: {foreground}; }}
        QMenuBar::item:selected, QMenuBar::item:pressed {{
            background-color: {foreground};
            color: {background};
        }}
    """)
    return bar

def safe_tooltip(value):
 import html
 return '<qt><pre>'+html.escape(str(value),quote=True)+'</pre></qt>'

def label(text='',size=13,color=NAVY,bold=False,wrap=False,name=''):
 w=QLabel(str(text));w.setTextFormat(Qt.PlainText);w.setWordWrap(wrap)
 w.setTextInteractionFlags(Qt.TextSelectableByMouse|Qt.TextSelectableByKeyboard)
 w.setStyleSheet(f'color:{color};font-size:{size}px;font-weight:{600 if bold else 400};background:transparent;')
 if name:w.setObjectName(name)
 return w

def button(text,slot=None,primary=False,name='',enabled=True):
 w=QPushButton(text);w.setProperty('primary',primary);w.setCursor(Qt.PointingHandCursor);w.setEnabled(enabled)
 if name:w.setObjectName(name)
 if slot:w.clicked.connect(slot)
 return w

def row(*items,spacing=10):
 w=QWidget();w.setAttribute(Qt.WA_StyledBackground,False);l=QHBoxLayout(w);l.setContentsMargins(0,0,0,0);l.setSpacing(spacing)
 for item in items:
  if item is None:l.addStretch()
  elif isinstance(item,tuple):l.addWidget(item[0],item[1])
  else:l.addWidget(item)
 return w

def column(parent=None,margins=0,spacing=14):
 w=QWidget(parent);l=QVBoxLayout(w);l.setContentsMargins(margins,margins,margins,margins);l.setSpacing(spacing);return w,l

def panel(margins=24):
 w=QFrame();w.setProperty('panel',True);l=QVBoxLayout(w);l.setContentsMargins(margins,margins,margins,margins);l.setSpacing(14);return w,l

def line():
 w=QFrame();w.setFixedHeight(1);w.setStyleSheet('background:#d7e1ef;border:0;');return w

def badge(text,tint='#f5f7fb',ink=MUTED,*,on_click=None):
 w=label(text,11,ink) if on_click is None else button(text,on_click)
 w.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
 w.setFixedHeight(28)
 style=f'background:{tint};color:{ink};border:1px solid #d7e1ef;border-radius:11px;padding:4px 10px;font-size:11px;'
 if on_click is not None:
  style=('QPushButton {'+style+'} QPushButton:hover {border-color:#859bb8;} '
         'QPushButton:focus {border:2px solid #bb9714;padding:3px 9px;}')
 w.setStyleSheet(style)
 return w

class Art(QWidget):
 def __init__(self,path,height=180,parent=None,crop=1.0):
  super().__init__(parent);self.pixmap=QPixmap(str(path));self.crop=crop;self.setMinimumHeight(height);self.setMinimumWidth(20);self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed);self.setFixedHeight(height)
 def sizeHint(self):return QSize(max(80,round(self.height()*self.pixmap.width()/max(1,self.pixmap.height()*self.crop))),self.height())
 def paintEvent(self,event):
  if self.pixmap.isNull():return
  painter=QPainter(self);painter.setRenderHint(QPainter.SmoothPixmapTransform)
  source=self.pixmap.copy(0,0,self.pixmap.width(),round(self.pixmap.height()*self.crop))
  size=source.size().scaled(self.size(),Qt.KeepAspectRatio)
  painter.drawPixmap((self.width()-size.width())//2,self.height()-size.height(),source.scaled(size,Qt.KeepAspectRatio,Qt.SmoothTransformation))

class DrawerCard(QFrame):
 heightChanged=Signal(int)
 def __init__(self,tier='unknown'):
  super().__init__();self.setObjectName('drawer-card');self.setProperty('tier',tier);self.tier=tier
  self.setMinimumWidth(460);self.setMinimumHeight(0);self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
  self.box=QVBoxLayout(self);self.box.setContentsMargins(20,18,20,16);self.box.setSpacing(6)
 def resizeEvent(self,event):
  height=round(self.width()/1.586)
  if self.height()!=height:self.setFixedHeight(height)
  self.heightChanged.emit(height);super().resizeEvent(event)
 def paintEvent(self,event):
  _,a,b,border,ink=TONES[self.tier];p=QPainter(self);p.setRenderHint(QPainter.Antialiasing)
  gradient=QLinearGradient(0,0,self.width(),self.height());gradient.setColorAt(0,QColor(a));gradient.setColorAt(1,QColor(b))
  p.setBrush(gradient);p.setPen(QColor(border));p.drawRoundedRect(QRectF(.5,.5,self.width()-1,self.height()-1),9,9)
  p.save();p.setOpacity(.12);p.setPen(QColor(ink));p.translate(self.width()-240,min(190,self.height()*.5));p.rotate(-9)
  p.setFont(QFont('Georgia',100,QFont.Bold));p.drawText(0,0,'N');p.drawText(55,14,'E');p.drawText(110,28,'E');p.restore()

class Amount(QFrame):
 clicked=Signal()
 def click(self):self.clicked.emit()
 def mousePressEvent(self,event):
  if event.button()==Qt.LeftButton:self.click()
  else:super().mousePressEvent(event)
 def __init__(self,value,symbol,callback=None,name='amount',color=NAVY,large=True):
  super().__init__();self.setObjectName(name);self.raw=value;self.symbol=symbol
  self.base_sizes=(42,18) if large else (29,14);self.ink=color
  self.setCursor(Qt.PointingHandCursor);self.setFixedHeight(74 if large else 52);self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
  self.setStyleSheet('QFrame{background:transparent;border:0;}')
  self.box=QHBoxLayout(self);self.box.setContentsMargins(0,0,0,0);self.box.setSpacing(5);self.box.setAlignment(Qt.AlignLeft|Qt.AlignVCenter)
  text=value if value is not None else '—';whole,_,fraction=text.partition('.')
  self.full_whole=f'{int(whole):,}' if whole.isdigit() else whole
  self.whole=label(self.full_whole,42 if large else 29,color);self.whole.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Preferred)
  self.fraction=label(('.'+fraction[:6]+('…' if len(fraction)>6 else '')) if fraction else '',18 if large else 14,color)
  self.whole.setAttribute(Qt.WA_TransparentForMouseEvents,True);self.fraction.setAttribute(Qt.WA_TransparentForMouseEvents,True)
  self.unit=label(symbol,11,color);self.unit.setAttribute(Qt.WA_TransparentForMouseEvents,True);self.box.addWidget(self.whole);self.box.addWidget(self.fraction);self.box.addWidget(self.unit);self.box.addStretch()
  self.setAccessibleName((value or '未取得')+' '+symbol)
  if callback:self.clicked.connect(lambda:callback(self.raw,self.symbol) if self.raw is not None and str(self.raw).replace('.','',1).isdigit() else None)
 def minimumSizeHint(self):return QSize(0,self.height())
 def sizeHint(self):return QSize(240,self.height())
 def set_value(self,value):
  if self.raw==value:return
  self.raw=value;text=value if value is not None else '—';whole,_,fraction=text.partition('.')
  self.full_whole=f'{int(whole):,}' if whole.isdigit() else whole
  self.fraction.setText(('.'+fraction[:6]+('…' if len(fraction)>6 else '')) if fraction else '')
  self.setAccessibleName((value or '未取得')+' '+self.symbol);self.fit_value()
 def resizeEvent(self,event):
  super().resizeEvent(event);self.fit_value()
 def fit_value(self):
  # Keep all digits in raw; elide oversized display text and show the full value on click.
  available=max(30,self.width()-self.fraction.sizeHint().width()-self.unit.sizeHint().width()-20)
  font=self.whole.font();font.setPixelSize(self.base_sizes[0]);metrics=QFontMetrics(font)
  size=max(18,min(self.base_sizes[0],int(self.base_sizes[0]*available/max(1,metrics.horizontalAdvance(self.full_whole)))))
  font.setPixelSize(size);text=QFontMetrics(font).elidedText(self.full_whole,Qt.ElideMiddle,available)
  self.whole.setStyleSheet('background:transparent;color:'+self.ink+';font-size:'+str(size)+'px;');self.whole.setText(text);self.setToolTip((self.raw or '未取得')+' '+self.symbol)

class Sheet(QDialog):
 def __init__(self,parent,title,eyebrow='',width=560):
  super().__init__(parent);self.setWindowTitle(title);self.setWindowIcon(parent.windowIcon());self.setWindowModality(Qt.WindowModal)
  self.setAttribute(Qt.WA_DeleteOnClose,True);self.setStyleSheet(STYLE);self.resize(width,620);self.setMinimumWidth(min(width,480));self.transition=False;self.sensitive=[]
  outer=QVBoxLayout(self);outer.setContentsMargins(12,12,12,12)
  sc=QScrollArea();sc.setWidgetResizable(True);self.content,self.box=panel(24);sc.setWidget(self.content);outer.addWidget(sc)
  if eyebrow:self.box.addWidget(label(eyebrow,10,MUTED))
  self.box.addWidget(label(title,21));self.error=label('',12,'#ad3b4c',wrap=True,name='dialog-error');self.error.hide();self.box.addWidget(self.error)
  self.finished.connect(self.clear_secrets)
 def clear_secrets(self,*_):
  for w in self.sensitive:
   try:w.clear()
   except RuntimeError:pass
 def field(self,text='',name='',secret=False):
  w=QLineEdit(text);w.setObjectName(name)
  if secret:w.setEchoMode(QLineEdit.Password);self.sensitive.append(w)
  self.box.addWidget(w);return w
 def add_text(self,text,color=MUTED):self.box.addWidget(label(text,13,color,wrap=True))
 def finish_body(self):self.box.addStretch();self.show();return self

def tab_icon(letter,bg,ink):
 p=QPixmap(26,26);p.fill(Qt.transparent);q=QPainter(p);q.setRenderHint(QPainter.Antialiasing);q.setPen(Qt.NoPen);q.setBrush(QColor(bg));q.drawRoundedRect(0,0,26,26,6,6);q.setPen(QColor(ink));q.setFont(QFont('Segoe UI',11));q.drawText(p.rect(),Qt.AlignCenter,letter);q.end();return QIcon(p)


class DrawerSection(QWidget):
 resized=Signal(int)
 def resizeEvent(self,event):
  super().resizeEvent(event);self.resized.emit(self.height())

class GameGrid(QWidget):
 def __init__(self,tiles,parent=None):
  super().__init__(parent);self.tiles=tiles;self.cols=0
  from PySide6.QtWidgets import QGridLayout
  self.grid=QGridLayout(self);self.grid.setContentsMargins(0,0,0,0);self.grid.setSpacing(14);self.reflow()
 def set_tiles(self,tiles):
  if self.tiles!=tiles:
   self.tiles=tiles
   self.reflow(force=True)
 def reflow(self,force=False):
  columns=max(1,min(8,(self.width()+14)//244))
  if columns==self.cols and not force:return
  self.cols=columns
  while self.grid.count():self.grid.takeAt(0)
  for i,tile in enumerate(self.tiles):self.grid.addWidget(tile,i//columns,i%columns)
  for i in range(8):self.grid.setColumnStretch(i,1 if i<columns else 0)
  self.updateGeometry()
 def resizeEvent(self,event):super().resizeEvent(event);self.reflow()

class GameArt(QWidget):
 def __init__(self,name='NEE Slots',parent=None,path=None):
  super().__init__(parent);self.title=name;self.pixmap=QPixmap(str(path)) if path else QPixmap();self.setFixedHeight(112);self.setMinimumWidth(200)
 def paintEvent(self,event):
  p=QPainter(self);p.setRenderHint(QPainter.Antialiasing);p.fillRect(self.rect(),QColor('#ffdb49'))
  if not self.pixmap.isNull():
   p.setRenderHint(QPainter.SmoothPixmapTransform);fit=self.pixmap.scaled(self.size(),Qt.KeepAspectRatio,Qt.SmoothTransformation);p.drawPixmap((self.width()-fit.width())//2,(self.height()-fit.height())//2,fit);return
  p.setBrush(Qt.NoBrush);p.setPen(QColor('#e4be35'));p.drawEllipse(self.width()-112,-24,150,150)
  p.setPen(QColor(NAVY));p.setFont(QFont('Segoe UI',9,QFont.Bold));p.drawText(14,21,'')
  p.translate(self.width()/2-62,42);p.rotate(-5)
  for i,ch in enumerate(('7','★','7')):
   p.setPen(Qt.NoPen);p.setBrush(QColor('#ac871a'));p.drawRoundedRect(i*44,3,37,48,5,5);p.setBrush(QColor('#fff9e5'));p.drawRoundedRect(i*44,0,37,47,5,5)
   p.setPen(QColor(NAVY));p.setFont(QFont('Segoe UI',23,QFont.Bold));p.drawText(QRectF(i*44,0,37,47),Qt.AlignCenter,ch)

class TransactionArt(QWidget):
 def __init__(self,path,direction,parent=None):
  super().__init__(parent);self.pixmap=QPixmap(str(path));self.direction=direction;self.setFixedSize(86,76)
  self.setAccessibleName('受け取るにぃこ' if direction=='receive' else '支払うにぃこ' if direction=='pay' else '記録を案内するにぃこ')
 def paintEvent(self,event):
  p=QPainter(self);p.setRenderHint(QPainter.Antialiasing);p.setRenderHint(QPainter.SmoothPixmapTransform)
  p.setPen(Qt.NoPen);p.setBrush(QColor('#edf8ef' if self.direction=='receive' else '#fff4dc' if self.direction=='pay' else '#edf2f8'));p.drawRoundedRect(self.rect(),8,8)
  if not self.pixmap.isNull():
   src=self.pixmap.copy(0,0,self.pixmap.width(),round(self.pixmap.height()*.6));p.drawPixmap(4,4,src.scaled(63,66,Qt.KeepAspectRatio,Qt.SmoothTransformation))
  if self.direction in ('receive','pay'):
   p.setBrush(QColor('#ffd848'));p.setPen(QColor('#b38e29'));p.drawEllipse(59,10,20,20);p.setPen(QColor(NAVY));p.setFont(QFont('Segoe UI',10,QFont.Bold));p.drawText(59,10,20,20,Qt.AlignCenter,'n')
   path=QPainterPath()
   if self.direction=='receive':
    path.moveTo(71,37);path.lineTo(71,56);path.lineTo(62,56);path.lineTo(76,70);path.lineTo(86,56);path.lineTo(80,56);path.lineTo(80,37)
   else:
    path.moveTo(62,68);path.lineTo(62,49);path.lineTo(55,49);path.lineTo(69,35);path.lineTo(82,49);path.lineTo(74,49);path.lineTo(74,68)
   path.closeSubpath();p.setPen(Qt.NoPen);p.setBrush(QColor('#378461' if self.direction=='receive' else '#b78224'));p.drawPath(path)

class ExternalCard(QFrame):
 """Original token art is a child; the network monogram is background art."""
 def __init__(self,chain,parent=None):
  super().__init__(parent);self.chain=chain;self.setProperty('panel',True)
  self.box=QVBoxLayout(self);self.box.setContentsMargins(23,23,23,23);self.box.setSpacing(14)
 def paintEvent(self,event):
  p=QPainter(self);p.setRenderHint(QPainter.Antialiasing);mint=self.chain=='solana'
  a,b,ink=('#edf8f4','#c9ebe4','#287a70') if mint else ('#f4effb','#e9e2ff','#7450b4')
  gradient=QLinearGradient(0,0,self.width(),self.height());gradient.setColorAt(0,QColor(a));gradient.setColorAt(1,QColor(b))
  p.setBrush(gradient);p.setPen(QColor('#d7e1ef'));p.drawRoundedRect(QRectF(.5,.5,self.width()-1,self.height()-1),12,12)
  p.save();p.setOpacity(.12);p.setPen(QColor(ink));p.translate(self.width()-195,min(self.height()*.58,270));p.rotate(-9);p.setFont(QFont('Georgia',100,QFont.Bold))
  for i,letter in enumerate('SOL' if mint else 'POL'):p.drawText(i*45,i*18,letter)
  p.restore()
