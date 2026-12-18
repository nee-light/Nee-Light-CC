"""Qt launch regressions using a fake, deliberately slow local package."""
from pathlib import Path
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QColor, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMainWindow
from shiboken6 import isValid
from nee_client.appearance import install_light_palette
from nee_client.blank_runtime import BlankWindow
from nee_client.game_packages import MODULE_RUNTIME
from nee_client.gui import Window
from nee_client.widgets import STYLE

ROOT = Path(__file__).resolve().parents[1]


class LaunchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.old_palette = self.app.palette()
        self.scheme = self.app.styleHints().colorScheme()
        dark = QPalette()
        for role in (QPalette.Base, QPalette.Button, QPalette.Window):
            dark.setColor(role, QColor('#202020'))
        self.app.setPalette(dark)
        install_light_palette(self.app)
        self.owner = owner = QMainWindow()
        owner.setStyleSheet(STYLE)
        owner.root = ROOT
        owner.controller = SimpleNamespace(
            environment='test', settings={'networks': {'test': {'chain_id': 'fixture'}}},
            pending=None, foreground_busy=lambda: False, has_pending_activity=lambda: False,
            wallet=SimpleNamespace(account='fixture'))
        owner.game_center_name = lambda: 'test'
        owner.game_page = None
        owner._closing_game = False
        owner.information = Mock()
        owner.start_game = Window.start_game.__get__(owner)
        owner._start_game_once = Window._start_game_once.__get__(owner)
        self.dialog = d = owner.game_window = BlankWindow(owner, {'app_id':'9', 'name':'G09'})
        d.fetch_timer.stop()
        d.g09_enabled = True
        d.package_state = {'latest': {'version': '1.0.1'}, 'ready': True}
        d.entry_at = time.monotonic()
        d.show()
        d.refresh_launch()
        self.app.processEvents()
        self.waiting = threading.Event()
        self.release = threading.Event()
        self.mocks = [
            patch('nee_client.game_packages.cleanup'),
            patch('nee_client.blank_runtime.PreviewPackages'),
            patch('nee_client.slot_menu.ask_sound', return_value=False),
        ]
        _, factory, self.sound = [m.start() for m in self.mocks]
        self.manager = factory.return_value
        self.manager.state.return_value = {'manifest': {'body': {'sha256':'sample'}}}
        def verify(*args):
            self.waiting.set()
            if not self.release.wait(4):
                raise TimeoutError()
            return {'hash':'sample', 'ui': {'runtime': MODULE_RUNTIME}}
        self.manager.installed.side_effect = verify

    def tearDown(self):
        self.release.set()
        if isValid(self.dialog):
            self.dialog.close()
            self.wait(lambda: not isValid(self.dialog) or not self.dialog.isVisible())
        self.owner.close()
        self.owner.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        for m in reversed(self.mocks):
            m.stop()
        self.app.styleHints().setColorScheme(self.scheme)
        self.app.setPalette(self.old_palette)

    def wait(self, predicate):
        end = time.monotonic() + 3
        while not predicate():
            self.app.processEvents()
            time.sleep(.002)
            self.assertLess(time.monotonic(), end)

    def test_white_surfaces_on_dark_palette(self):
        d = self.dialog
        for role in (QPalette.Base, QPalette.Button, QPalette.Window):
            self.assertEqual(self.app.palette().color(role).name(), '#ffffff')
        for widget in (d.details.widget(), d.table.viewport()):
            image = widget.grab().toImage()
            self.assertEqual(image.pixelColor(image.width() - 5, image.height() - 5).name(), '#ffffff')
        self.assertLess(d.table.palette().color(QPalette.Text).lightness(), 120)
        self.assertGreater(d.table.horizontalHeader().palette().color(QPalette.Button).lightness(), 200)

    def test_hundred_clicks_one_verification_nested_sound_cancel_and_retry(self):
        d = self.dialog
        QTest.mouseClick(d.launch, Qt.LeftButton)
        self.assertFalse(d.launch.isEnabled())
        self.wait(self.waiting.is_set)
        ticks = []
        QTimer.singleShot(0, lambda: ticks.append(1))
        for i in range(100):
            QTest.mouseClick(d.launch, Qt.LeftButton)
            d.start()
            d.entry_age()
        self.wait(lambda: ticks)
        self.assertFalse(d.launch.isEnabled())
        def cancel(owner):
            d.continue_start()
            d.open_checked_game()
            d.launch.click()
            owner.start_game({'app_id':'9'})
            self.app.processEvents()
            return False
        self.sound.side_effect = cancel
        self.release.set()
        self.wait(lambda: not d.starting)
        self.assertEqual(self.manager.installed.call_count, 1)
        self.sound.assert_called_once()
        self.assertTrue(d.launch.isEnabled())
        d.launch.click()
        self.wait(lambda: not d.starting)
        self.assertEqual(self.sound.call_count, 2)

    def test_escape_during_check_waits_for_thread_and_never_opens_game(self):
        d = self.dialog
        d.launch.click()
        self.wait(self.waiting.is_set)
        QTest.keyClick(d, Qt.Key_Escape)
        QTest.keyClick(d, Qt.Key_Escape)
        self.assertTrue(d.closing)
        self.assertTrue(d.isVisible())
        self.release.set()
        self.wait(lambda: not isValid(d) or not d.isVisible())
        self.sound.assert_not_called()

    def test_changed_account_cannot_use_result(self):
        d = self.dialog
        d.launch.click()
        self.wait(self.waiting.is_set)
        self.owner.controller.wallet.account = 'other'
        self.release.set()
        self.wait(lambda: not d.starting)
        self.sound.assert_not_called()

    def test_failed_validation_restores_controls(self):
        self.manager.installed.side_effect = ValueError('bad fixture')
        self.dialog.launch.click()
        self.wait(lambda: not self.dialog.starting)
        self.owner.information.assert_called_once()
        self.assertTrue(self.dialog.launch.isEnabled())
        self.sound.assert_not_called()

    def test_repeated_clicks_reach_one_session_after_sound_consent(self):
        from PySide6.QtWidgets import QStackedWidget, QWidget
        from nee_client.blank_runtime import BlankPage
        owner, d = self.owner, self.dialog
        owner.controller.pause_for_game = Mock()
        owner.controller.resume_after_game = Mock()
        owner.explorers = []
        owner.end_game = Mock()
        owner.game_runtime_state = Mock()
        owner.game_worker_finished = Mock()
        owner.central_stack = QStackedWidget(owner)
        owner.central_stack.addWidget(QWidget())
        owner.timer, owner.wait_timer = QTimer(owner), QTimer(owner)
        d.finished.connect(lambda *_: setattr(owner, 'game_window', None))
        self.manager.installed.side_effect = None
        self.manager.installed.return_value = {
            'hash':'sample', 'version':'1.0.1',
            'ui':{'runtime':MODULE_RUNTIME, 'api':'nee-game-host-9', 'title':'fixture',
                  'palette':{'bar':'#ffffff', 'ink':'#18243c', 'surface':'#ffffff', 'footer':'#ffffff'}}}
        self.sound.return_value = True
        with (patch('nee_client.game_process.ProcessGamePage', side_effect=BlankPage) as page,
              patch('nee_client.g09_worker.G09Worker') as session):
            for _ in range(100):
                d.launch.click()
            self.wait(lambda: owner.game_page is not None)
            self.app.processEvents()
            self.sound.assert_called_once()
            page.assert_called_once()
            session.return_value.start.assert_called_once()
            owner.controller.pause_for_game.assert_called_once_with(recovery=False)

    def test_two_readers_finishing_together_dispatch_once(self):
        from PySide6.QtCore import QThread
        class Reader(QThread):
            def __init__(self, parent):
                super().__init__(parent)
                self.stop = threading.Event()
            def run(self):
                self.stop.wait(3)
        d = self.dialog
        d.read_worker, d.entry_worker = Reader(d), Reader(d)
        for reader in (d.read_worker, d.entry_worker):
            reader.finished.connect(d.read_finished)
            reader.start()
        self.release.set()
        d.launch.click()
        self.wait(lambda: not d.starting)
        self.app.processEvents()
        self.manager.installed.assert_called_once()
        self.sound.assert_called_once()

    def test_builtin_game_uses_same_click_guard_without_package_access(self):
        from nee_client.game_window import GameWindow
        self.dialog.close()
        c = self.owner.controller
        c.maintenance_state = lambda: {}
        c.settings['networks']['test'].update(core_public_key='fixture', genesis_hash='fixture')
        with patch.object(GameWindow, 'start_entry', lambda self: None):
            self.owner.start_game = Mock()
            self.dialog = d = self.owner.game_window = GameWindow(
                self.owner, {'app_id':'1', 'required_features':['nee-slots-v1']})
            d.fetch_timer.stop()
            d.registry_ok = True
            d.availability = {'start_allowed':True}
            d.entry_at = time.monotonic()
            d.show()
            d.refresh_launch()
            for _ in range(100):
                d.launch.click()
            self.wait(lambda: not d.starting)
            self.owner.start_game.assert_called_once()
            self.manager.installed.assert_not_called()
            self.assertTrue(d.launch.isEnabled())

    def test_pending_start_closes_before_queued_launch(self):
        d = self.dialog
        d.launch.click()
        self.assertTrue(d.starting)
        d.close()
        self.app.processEvents()
        self.manager.installed.assert_not_called()
        self.sound.assert_not_called()
