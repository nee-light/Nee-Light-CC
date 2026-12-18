"""Cabinet-independent exit and shared sound controls."""
from .language import tr
from PySide6.QtCore import Qt,QPointF,QSize
from PySide6.QtGui import QColor,QIcon,QPainter,QPen,QPixmap,QPolygonF
from PySide6.QtWidgets import QPushButton,QWidget


def speaker_icon(audible):
    image=QPixmap(64,64);image.fill(Qt.transparent);image.setDevicePixelRatio(2)
    p=QPainter(image);p.setRenderHint(QPainter.Antialiasing)
    color=QColor('#ffe08a');p.setPen(Qt.NoPen);p.setBrush(color)
    p.drawPolygon(QPolygonF([QPointF(5,12),QPointF(10,12),QPointF(16,7),QPointF(16,25),QPointF(10,20),QPointF(5,20)]))
    p.setBrush(Qt.NoBrush);p.setPen(QPen(color,2.2,Qt.SolidLine,Qt.RoundCap))
    if audible:
        p.drawArc(12,8,13,16,-60*16,120*16);p.drawArc(12,4,19,24,-60*16,120*16)
    else:
        p.setPen(QPen(QColor('#101c3b'),5,Qt.SolidLine,Qt.RoundCap));p.drawLine(5,27,27,5)
        p.setPen(QPen(color,2.4,Qt.SolidLine,Qt.RoundCap));p.drawLine(5,27,27,5)
    p.end();return QIcon(image)


class SoundButton(QPushButton):
    def __init__(self,parent):
        super().__init__(parent);self.setObjectName('slot-sound-toggle');self.setCheckable(True);self.setAutoDefault(False)
        self.setFixedSize(48,46);self.setIconSize(QSize(32,32))
        self.setStyleSheet('QPushButton{background:#101c3b;border:2px solid #d39a22;border-radius:9px}QPushButton:hover{background:#24375b}QPushButton:focus{border-color:#fff4ce}QPushButton:disabled{border-color:#7c8594}')
    def sync(self,enabled,volume):
        audible=bool(enabled and volume>0);blocked=self.blockSignals(True);self.setChecked(audible);self.blockSignals(blocked)
        self.setIcon(speaker_icon(audible));self.setToolTip(tr('サウンド ON：クリックでミュート') if audible else tr('ミュート：クリックでサウンド ON'))
        self.setAccessibleName(tr('サウンド ON') if audible else tr('サウンド ミュート'))


class BottomControls(QWidget):
    """Avoid propagating a previous button width as the window minimum."""
    def __init__(self,exit_button,sound_button,parent):
        super().__init__(parent);self.exit_button=exit_button;self.sound_button=sound_button
        exit_button.setParent(self);sound_button.setParent(self);self.setFixedHeight(46)
    def resizeEvent(self,event):
        super().resizeEvent(event)
        full=tr('ウォレットに払いだし、ゲームを終了する');button=self.exit_button
        room=max(1,self.width()-self.sound_button.width()-12);minimum=button.fontMetrics().horizontalAdvance(full)+28
        narrow=room<minimum;height=62 if narrow else 46
        button.setText(full.replace('、','、\n') if narrow else full);button.setMinimumHeight(height)
        self.setFixedHeight(height);button.setGeometry(0,0,min(room,max(self.width()//2,minimum)),height)
        self.sound_button.move(max(0,self.width()-self.sound_button.width()),(height-self.sound_button.height())//2)
