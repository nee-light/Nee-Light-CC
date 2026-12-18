"""Color the real Windows caption; retain native move/resize/snap controls."""
import sys
from PySide6.QtCore import QObject, QEvent, QTimer
from shiboken6 import isValid

def color_caption(hwnd):
    if sys.platform != 'win32':return False
    try:
        import ctypes
        from ctypes import wintypes
        set_attribute=ctypes.WinDLL('dwmapi').DwmSetWindowAttribute
        set_attribute.argtypes=[wintypes.HWND,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD]
        set_attribute.restype=ctypes.c_long
        # COLORREF stores RGB in little-endian BGR integer notation.
        dark=ctypes.c_int(1);caption=ctypes.c_uint(0x3c2418);text=ctypes.c_uint(0xffffff)
        set_attribute(hwnd,20,ctypes.byref(dark),ctypes.sizeof(dark))
        result=set_attribute(hwnd,35,ctypes.byref(caption),ctypes.sizeof(caption))
        set_attribute(hwnd,36,ctypes.byref(text),ctypes.sizeof(text))
        return result==0
    except (OSError,AttributeError,ValueError):return False

class NativeCaption(QObject):
    def __init__(self,window):
        super().__init__(window);self.window=window;self.pending=False;window.installEventFilter(self)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self.apply)
    def eventFilter(self,watched,event):
        if event.type() in (QEvent.Show,QEvent.WinIdChange) and not self.pending:
            self.pending=True;self.timer.start(0)
        return False
    def apply(self):
        if not isValid(self) or not isValid(self.window):return
        self.pending=False
        if sys.platform=='win32' and self.window.isVisible():color_caption(int(self.window.winId()))
