import json
import os
import tempfile
import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PIL import Image
from PySide6.QtCore import QObject, QPoint, Signal
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

import storage
from widget_data import WidgetApp, WidgetSnapshot


class FakeLoader(QObject):
    loaded = Signal(str, object)
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.requests = []
        self.acknowledged = []
        self.stops = 0

    def request(self, app_name, display_name, exe_path, size=24):
        key = f'{app_name}|{exe_path}' + ('' if size == 24 else f'|size={size}')
        self.requests.append((key, size))
        return key

    def acknowledge(self, key):
        self.acknowledged.append(key)

    def shutdown(self):
        self.stops += 1


class FakeWallpaper:
    def refresh(self):
        return False

    def image_for(self, rect, screen, dpr=None):
        image = QImage(rect.size(), QImage.Format_RGBA8888)
        image.fill(QColor('#B5CDDF'))
        return image


class FakeHost:
    def __init__(self, available=True):
        self.available = available
        self.moves = []
        self.detaches = 0
        self.last_error = 'Unavailable test desktop'

    def attach(self, widget):
        return self.available

    def ensure_attached(self):
        return self.available

    def move_to(self, x, y):
        self.moves.append((x, y))
        return self.available

    def detach(self):
        self.detaches += 1
        return True


class DesktopWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from desktop_widget import DesktopUsageWidget, DesktopWidgetController
        self.Widget = DesktopUsageWidget
        self.Controller = DesktopWidgetController
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        previous = storage.DB_PATH
        self.addCleanup(setattr, storage, 'DB_PATH', previous)
        storage.DB_PATH = os.path.join(self.temp.name, 'widget.db')
        storage.init_db()
        self.loader_patch = patch('desktop_widget.IconLoader', FakeLoader)
        self.loader_patch.start()
        self.addCleanup(self.loader_patch.stop)
        self.monitor = Mock(revision=0, is_paused=False, last_error=None)
        self.provider = Mock()
        self.provider.get_snapshot.return_value = self.snapshot()

    @staticmethod
    def snapshot(apps=None, total=900, paused=False, error=None, day=None):
        apps = apps if apps is not None else (
            WidgetApp('editor.exe', '编辑器', 'C:/test/editor.exe', 600),
            WidgetApp('notes.exe', '笔记', 'C:/test/notes.exe', 300),
        )
        return WidgetSnapshot(day or date.today().isoformat(), total, tuple(apps), paused, None, 0, error)

    def widget(self):
        widget = self.Widget(self.monitor, provider=self.provider, wallpaper=FakeWallpaper())
        self.addCleanup(widget.dispose)
        widget.show()
        self.app.processEvents()
        return widget

    def controller(self, host_factory=FakeHost):
        controller = self.Controller(self.monitor, widget_factory=lambda monitor: self.Widget(
            monitor, provider=self.provider, wallpaper=FakeWallpaper()), host_factory=host_factory)
        self.addCleanup(controller.shutdown)
        return controller

    def test_daily_total_and_four_cells_keep_grid_with_empty_slots(self):
        widget = self.widget()
        self.assertEqual(widget.brand_label.text(), '小马盯盯')
        self.assertEqual(widget.total_label.text(), '15分钟')
        self.assertEqual(len(widget.cells), 4)
        self.assertEqual([c.duration.text() for c in widget.cells], ['10分钟', '5分钟', '—', '—'])
        self.assertEqual([c.bar.fraction for c in widget.cells], [1.0, .5, 0, 0])
        self.monitor.start.assert_not_called()
        self.monitor.checkpoint.assert_not_called()

    def test_pause_and_read_error_are_visible_without_inventing_usage(self):
        widget = self.widget()
        self.provider.get_snapshot.return_value = self.snapshot(paused=True)
        widget.refresh_data()
        self.assertEqual(widget.status_label.text(), '今日 · 已暂停')
        self.provider.get_snapshot.return_value = self.snapshot(error='database locked')
        widget.refresh_data()
        self.assertEqual(widget.status_label.text(), '等待更新')
        self.assertEqual(widget.total_label.text(), '15分钟')
        self.assertNotIn('database locked', widget.status_label.toolTip())

    def test_old_day_read_failure_never_labels_yesterday_as_today(self):
        widget = self.widget()
        self.provider.get_snapshot.return_value = self.snapshot(day='2020-01-01', error='locked')
        widget.refresh_data()
        self.assertEqual(widget.total_label.text(), '—')
        self.assertTrue(all(c.app_item is None for c in widget.cells))

    def test_late_icon_after_reorder_targets_current_identity(self):
        widget = self.widget()
        key = widget.cells[0].icon_key
        apps = tuple(reversed(self.snapshot().apps))
        self.provider.get_snapshot.return_value = self.snapshot(apps=apps)
        widget.refresh_data()
        widget._on_icon(key, Image.new('RGBA', (84, 84), '#D03060'))
        self.assertTrue(widget.cells[0].icon.pixmap().isNull())
        self.assertFalse(widget.cells[1].icon.pixmap().isNull())
        self.assertIn(key, widget._loader.acknowledged)

    def test_stale_hidden_icons_are_ignored_and_hidden_timer_is_stopped(self):
        widget = self.widget()
        key = widget.cells[0].icon_key
        widget.hide()
        calls = self.provider.get_snapshot.call_count
        widget.refresh_data(force=True)
        widget._on_icon(key, Image.new('RGBA', (64, 64), 'red'))
        self.assertEqual(self.provider.get_snapshot.call_count, calls)
        self.assertFalse(widget._refresh_timer.isActive())
        self.assertTrue(widget.cells[0].icon.pixmap().isNull())

    def test_render_has_transparent_corners_and_blue_progress(self):
        widget = self.widget()
        image = widget.grab().toImage()
        self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
        self.assertGreater(image.pixelColor(image.width() // 2, image.height() // 2).alpha(), 100)
        bar = widget.cells[0].bar.grab().toImage()
        color = bar.pixelColor(bar.width() // 2, bar.height() // 2)
        self.assertGreater(color.blue(), color.red() + 70)
        self.assertLess(color.red(), 110)

    def test_enable_disable_reenable_uses_single_widget_and_persists_switch(self):
        controller = self.controller()
        self.assertTrue(controller.set_enabled(True))
        original = controller.widget
        self.assertEqual(storage.get_setting('desktop_widget_enabled'), '1')
        self.assertTrue(controller.set_enabled(False))
        self.assertEqual(storage.get_setting('desktop_widget_enabled'), '0')
        self.assertFalse(original.isVisible())
        self.assertTrue(controller.set_enabled(True))
        self.assertIs(controller.widget, original)
        self.assertTrue(controller.widget._refresh_timer.isActive())

    def test_default_off_and_remembered_on_restore(self):
        controller = self.controller()
        controller.restore()
        self.assertIsNone(controller.widget)
        storage.set_setting('desktop_widget_enabled', '1')
        controller.restore()
        self.assertTrue(controller.enabled)

    def test_failed_host_does_not_enable_setting_or_leave_visible_window(self):
        controller = self.controller(lambda: FakeHost(False))
        errors = []
        controller.errorOccurred.connect(errors.append)
        self.assertFalse(controller.set_enabled(True))
        self.assertFalse(controller.enabled)
        self.assertFalse(controller.widget.isVisible())
        self.assertEqual(storage.get_setting('desktop_widget_enabled', '0'), '0')
        self.assertEqual(len(errors), 1)

    def test_failed_persist_on_enable_rolls_back_visibility(self):
        controller = self.controller()
        with patch('desktop_widget.set_setting', side_effect=OSError('read only')):
            self.assertFalse(controller.set_enabled(True))
        self.assertFalse(controller.enabled)
        self.assertFalse(controller.widget.isVisible())

    def test_failed_persist_on_disable_keeps_previous_enabled_state(self):
        controller = self.controller()
        controller.set_enabled(True)
        with patch('desktop_widget.set_setting', side_effect=OSError('read only')):
            self.assertFalse(controller.set_enabled(False))
        self.assertTrue(controller.enabled)
        self.assertTrue(controller.widget.isVisible())

    def test_origin_position_is_preserved_and_far_offscreen_is_clamped(self):
        controller = self.controller()
        storage.set_setting('desktop_widget_position', json.dumps({'x':0,'y':0}))
        controller.set_enabled(True)
        self.assertEqual(controller.widget.desktop_position, QPoint(0, 0))
        controller._save_position(-999999, 999999)
        saved = json.loads(storage.get_setting('desktop_widget_position'))
        self.assertGreater(saved['x'], -999999)
        self.assertLess(saved['y'], 999999)

    def test_shutdown_stops_callbacks_and_preserves_user_enabled_preference(self):
        controller = self.controller()
        controller.set_enabled(True)
        widget = controller.widget
        controller.shutdown()
        controller.shutdown()
        self.assertFalse(widget._refresh_timer.isActive())
        self.assertFalse(controller._host_timer.isActive())
        self.assertEqual(widget._loader.stops, 1)
        self.assertEqual(storage.get_setting('desktop_widget_enabled'), '1')
        self.assertFalse(controller.set_enabled(True))

    def test_host_recovery_recreates_only_owned_widget(self):
        controller = self.controller()
        controller.set_enabled(True)
        old = controller.widget
        controller.host.available = False
        controller._check_host()
        self.assertIsNot(controller.widget, old)
        self.assertTrue(controller.enabled)
        self.assertTrue(old._disposed)

    def test_host_recovery_retries_until_desktop_is_ready_without_duplicates(self):
        first, replacement = FakeHost(), FakeHost(False)
        hosts = iter((first, replacement))
        controller = self.controller(lambda: next(hosts))
        controller.set_enabled(True)
        first.available = False
        controller._check_host()
        hidden = controller.widget
        self.assertTrue(controller.enabled)
        self.assertTrue(controller._host_timer.isActive())
        self.assertTrue(controller._recovering)
        controller._check_host()
        self.assertIs(controller.widget, hidden)
        replacement.available = True
        controller._check_host()
        self.assertIs(controller.widget, hidden)
        self.assertTrue(hidden.isVisible())
        self.assertFalse(controller._recovering)
        self.assertEqual(storage.get_setting('desktop_widget_enabled'), '1')

    def test_saved_on_startup_waits_for_explorer_and_switch_off_cancels_retry(self):
        host = FakeHost(False)
        controller = self.controller(lambda: host)
        storage.set_setting('desktop_widget_enabled','1')
        controller.restore()
        self.assertTrue(controller.enabled)
        self.assertTrue(controller._recovering)
        host.available = True
        controller._check_host()
        self.assertTrue(controller.widget.isVisible())
        controller.set_enabled(False)
        self.assertFalse(controller._host_timer.isActive())
        self.assertFalse(controller.enabled)

    def test_failed_icon_has_bounded_retry_and_later_success(self):
        widget = self.widget()
        cell = widget.cells[0]
        key = cell.icon_key
        before = len(widget._loader.requests)
        widget._loader.failed.emit(key)
        self.assertIsNone(cell.icon_key)
        widget.refresh_data()
        self.assertEqual(len(widget._loader.requests), before)
        widget._icon_failures[key] = (1,0)
        widget.refresh_data()
        self.assertEqual(len(widget._loader.requests), before+1)
        widget._on_icon(key,Image.new('RGBA',(84,84),'blue'))
        self.assertFalse(cell.icon.pixmap().isNull())
        self.assertNotIn(key,widget._icon_failures)

    def test_main_settings_switch_controls_same_controller(self):
        from dashboard import Dashboard
        controller = self.controller()
        with patch('icon_loader.IconLoader._load', return_value=Image.new('RGBA', (24,24), 'blue')):
            window = Dashboard(self.monitor, widget_controller=controller)
            try:
                self.assertEqual(window.desktop_widget_switch.accessibleName(), '显示桌面小组件')
                window.desktop_widget_switch.setChecked(True)
                self.assertTrue(controller.enabled)
                window.desktop_widget_switch.setChecked(False)
                self.assertFalse(controller.enabled)
                controller.set_enabled(True)
                self.assertTrue(window.desktop_widget_switch.isChecked())
            finally:
                window._icon_loader.shutdown()
                window.close()

    def test_failed_exit_keeps_desktop_widget_and_monitor_running(self):
        from tray import TrayApp
        tray = TrayApp(self.monitor)
        controller = tray.widget_controller
        controller._widget_factory = lambda monitor: self.Widget(
            monitor, provider=self.provider, wallpaper=FakeWallpaper())
        controller._host_factory = FakeHost
        self.addCleanup(controller.shutdown)
        controller.set_enabled(True)
        self.monitor.stop.return_value = False
        with patch('tray.QMessageBox.warning'), patch.object(QApplication, 'quit') as quit_app:
            tray._quit()
        self.assertTrue(controller.enabled)
        self.assertFalse(controller.widget._disposed)
        self.assertTrue(controller.widget._refresh_timer.isActive())
        self.monitor.start.assert_called_once()
        quit_app.assert_not_called()
        tray.hide()

    def test_successful_exit_cleans_widget_only_after_monitor_saved(self):
        from tray import TrayApp
        tray = TrayApp(self.monitor)
        controller = tray.widget_controller
        controller._widget_factory = lambda monitor: self.Widget(
            monitor, provider=self.provider, wallpaper=FakeWallpaper())
        controller._host_factory = FakeHost
        self.addCleanup(controller.shutdown)
        controller.set_enabled(True)
        self.monitor.stop.return_value = True
        events = []
        self.monitor.stop.side_effect = lambda: events.append('saved') or True
        original_shutdown = controller.shutdown
        with patch.object(controller,'shutdown',side_effect=lambda: (events.append('widget_closed'),original_shutdown())), \
                patch.object(QApplication,'quit',side_effect=lambda: events.append('quit')):
            tray._quit()
        self.assertEqual(events, ['saved','widget_closed','quit'])
        self.assertTrue(controller.widget._disposed)
        self.assertFalse(controller.widget._refresh_timer.isActive())
        tray.hide()


if __name__ == '__main__':
    unittest.main()
