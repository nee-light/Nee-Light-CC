"""Keep every top-level widget on an available screen, including restored windows."""
from PySide6.QtCore import QObject, QEvent, QTimer, QRect
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QWidget, QScrollArea, QDialog, QMainWindow, QVBoxLayout

def fit_rect(rect, available, minimum=(320, 220)):
    width = min(available.width(), max(minimum[0], rect.width()))
    height = min(available.height(), max(minimum[1], rect.height()))
    x = min(max(rect.x(), available.left()), available.right() - width + 1)
    y = min(max(rect.y(), available.top()), available.bottom() - height + 1)
    return QRect(x, y, width, height)

def fit(window):
    screens = QGuiApplication.screens()
    if not screens or not isinstance(window,(QDialog,QMainWindow)) or not window.isWindow() or window.isMaximized() or window.isFullScreen():
        return
    frame = window.frameGeometry()
    screen = max(screens, key=lambda s: frame.intersected(s.availableGeometry()).width() * frame.intersected(s.availableGeometry()).height())
    if not frame.intersects(screen.availableGeometry()):
        screen = window.parentWidget().screen() if window.parentWidget() else QGuiApplication.primaryScreen()
        frame.moveCenter(screen.availableGeometry().center())
    area = screen.availableGeometry().adjusted(6, 6, -6, -6)
    if isinstance(window,QDialog) and window.__class__.__module__.startswith('nee_client') and not getattr(window,'_guard_scrolled',False) and window.layout() and (window.minimumSizeHint().height()>area.height()-40 or window.sizeHint().height()>area.height()-40 or window.minimumSizeHint().width()>area.width()):
        window._guard_scrolled=True
        body=QWidget();body.setLayout(window.layout())
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(body)
        box=QVBoxLayout(window);box.setContentsMargins(0,0,0,0);box.addWidget(scroll)
    # Frame decorations count against the available desktop, not the client area.
    dx = max(0, window.frameGeometry().width() - window.width())
    dy = max(0, window.frameGeometry().height() - window.height())
    window.setMinimumSize(min(max(320, window.minimumWidth()), max(1, area.width()-dx)),
                          min(max(220, window.minimumHeight()), max(1, area.height()-dy)))
    desired = fit_rect(frame, area, (min(window.minimumWidth()+dx, area.width()), min(window.minimumHeight()+dy, area.height())))
    window.resize(max(1, desired.width()-dx), max(1, desired.height()-dy))
    window.move(desired.topLeft())

class WindowGuard(QObject):
    def eventFilter(self, watched, event):
        if isinstance(watched, QWidget) and watched.isWindow() and event.type() in (QEvent.Show, QEvent.ScreenChangeInternal):
            QTimer.singleShot(0, lambda w=watched: self.safe_fit(w))
        return False
    @staticmethod
    def safe_fit(window):
        try:
            # Fixed-height controls in third-party/native pickers are left to Qt;
            # all our top-level windows still receive geometry bounds.
            fit(window)
        except RuntimeError:
            pass  # A transient menu/dialog may already have been destroyed.

def install(app):
    guard = WindowGuard(app); app.installEventFilter(guard)
    def refit(*_):
        for window in app.topLevelWidgets():
            guard.safe_fit(window)
    app.screenRemoved.connect(refit)
    for screen in app.screens():
        screen.availableGeometryChanged.connect(refit)
    def added(screen):
        screen.availableGeometryChanged.connect(refit); refit()
    app.screenAdded.connect(added)
    return guard
