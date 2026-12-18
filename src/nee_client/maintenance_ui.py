"""Persistent red notice, five-second centre announcement and backup input lock."""
import time
from PySide6.QtCore import QObject,QTimer,QEvent,Qt
from PySide6.QtWidgets import QApplication,QWidget,QLabel,QFrame,QVBoxLayout,QDialog,QMainWindow
from .maintenance import notice_text

INPUT={QEvent.MouseButtonPress,QEvent.MouseButtonRelease,QEvent.MouseButtonDblClick,QEvent.KeyPress,QEvent.KeyRelease,QEvent.Wheel,QEvent.TouchBegin,QEvent.TouchUpdate,QEvent.TouchEnd,QEvent.Shortcut,QEvent.ShortcutOverride}

class BackupPresenter(QObject):
    def __init__(self,owner):
        super().__init__(owner);self.owner=owner;self.targets={};self.seen=set();self.overlay_until=0;self.locked=False;self.close_plan=None;self.reconciled_plan=None
        app=QApplication.instance()
        if app:app.installEventFilter(self)
        self.timer=QTimer(self);self.timer.setInterval(1000);self.timer.timeout.connect(self.tick);self.timer.start()
        self.tick()
    def owned(self,obj):
        try:
            while obj is not None:
                if obj is self.owner:return True
                obj=obj.parent()
        except RuntimeError:return False
        return False
    def eventFilter(self,obj,event):
        if self.locked and event.type() in INPUT and self.owned(obj):return True
        return False
    def announce_game(self):
        view=self.owner.controller.maintenance_state()
        if view.get('show_overlay'):self.overlay_until=time.monotonic()+5
        self.tick()
    def attach(self,window):
        footer=QLabel(window);footer.setObjectName('backup-maintenance-footer');footer.setTextFormat(Qt.PlainText);footer.setWordWrap(True)
        footer.setAlignment(Qt.AlignCenter);footer.setAttribute(Qt.WA_TransparentForMouseEvents,True)
        footer.setStyleSheet('QLabel{color:#bd172b;background:#fff0ef;border-top:1px solid #e4a0a8;padding:7px;font-size:13px;font-weight:bold;}')
        overlay=QFrame(window);overlay.setObjectName('backup-maintenance-overlay')
        layout=QVBoxLayout(overlay);layout.setContentsMargins(22,20,22,20)
        text=QLabel();text.setTextFormat(Qt.PlainText);text.setWordWrap(True);text.setAlignment(Qt.AlignCenter);text.setObjectName('backup-maintenance-message');layout.addWidget(text)
        overlay.setStyleSheet('QFrame#backup-maintenance-overlay{background:rgba(255,246,244,245);border:3px solid #cc3346;border-radius:12px;}QLabel{color:#bd172b;font-size:24px;font-weight:bold;background:transparent;}')
        footer.hide();overlay.hide();self.targets[window]=(footer,overlay,text)
    def tick(self):
        if getattr(self.owner.controller,'closing',False):return
        view=self.owner.controller.maintenance_state();self.locked=bool(view.get('operations_disabled'))
        key=(self.owner.controller.environment,view.get('id'),view.get('starts_at'))
        if view.get('show_overlay') and key not in self.seen:self.seen.add(key);self.overlay_until=time.monotonic()+5
        text=notice_text(view);show_overlay=self.locked or time.monotonic()<self.overlay_until
        for window in QApplication.topLevelWidgets():
            if isinstance(window,(QDialog,QMainWindow)) and self.owned(window) and window not in self.targets:self.attach(window)
        for window,parts in list(self.targets.items()):
            try:
                footer,overlay,message=parts
                if not window.isVisible():continue
                # Child dialogs may expose form fields named height/width/rect.
                # Call QWidget's geometry method directly rather than a Python
                # instance attribute (Explorer.height is its search QLineEdit).
                bounds=QWidget.rect(window);window_width=bounds.width();window_height=bounds.height()
                footer.setText(text);footer_height=max(42,min(110,footer.heightForWidth(max(1,window_width))))
                footer.setGeometry(0,max(0,window_height-footer_height),window_width,footer_height);footer.setVisible(bool(view.get('visible') or self.locked))
                message.setText(text)
                if self.locked:overlay.setGeometry(bounds)
                else:
                    width=max(1,min(920,window_width-24));height=min(260,max(150,window_height-32))
                    overlay.setGeometry((window_width-width)//2,(window_height-height)//2,width,height)
                overlay.setAttribute(Qt.WA_TransparentForMouseEvents,not self.locked);overlay.setVisible(bool(show_overlay and text))
                if overlay.isVisible():overlay.raise_()
                if footer.isVisible():footer.raise_()
            except RuntimeError:self.targets.pop(window,None)
        # A normal game close/settlement flow runs behind the lock. Core remains
        # authoritative; no local refund or balance change is fabricated.
        if self.locked and self.owner.game_page and self.close_plan!=key:
            self.close_plan=key;QTimer.singleShot(0,self.owner.end_game)
        # A forced Core settlement may finish after the original return reader
        # stopped. Confirm it once after the signed backup completion, using
        # the existing close-only recovery path and its durable journal.
        worker=self.owner.game_worker
        if view.get('phase')=='COMPLETE' and not self.locked and self.owner.game_page and self.close_plan==key and self.reconciled_plan!=key and worker and not worker.isRunning() and getattr(worker,'result_state',None)=='return_pending':
            self.reconciled_plan=key;QTimer.singleShot(0,self.owner.retry_game_return)
        if self.owner.game_window:
            self.owner.game_window.refresh_launch()
