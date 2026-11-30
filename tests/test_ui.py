import os
import tempfile
import unittest
from datetime import date
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PIL import Image
from PySide6.QtWidgets import QApplication, QPushButton, QDialog, QCheckBox

import storage


class UiIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        old = storage.DB_PATH
        self.addCleanup(setattr, storage, "DB_PATH", old)
        storage.DB_PATH = os.path.join(self.temp.name, "usage.db")
        storage.init_db()
        storage.record_fragment(
            "example.exe", "", "C:/example.exe",
            date.today().isoformat() + "T10:00:00",
            date.today().isoformat() + "T10:01:00", 60,
        )
        self.loader = patch(
            "icon_loader.IconLoader._load",
            return_value=Image.new("RGBA", (24, 24), "#007AFF"),
        )
        self.loader.start()
        self.addCleanup(self.loader.stop)

    def make_dashboard(self):
        from dashboard import Dashboard
        dashboard = Dashboard()
        self.addCleanup(dashboard._icon_loader.shutdown)
        self.addCleanup(dashboard.close)
        return dashboard

    def test_dashboard_offers_detail_action_and_privacy_setting(self):
        dashboard = self.make_dashboard()
        self.assertIn("查看时段", [b.text() for b in dashboard.findChildren(QPushButton)])
        self.assertTrue(any("窗口标题" in c.text()
                            for c in dashboard.findChildren(QCheckBox)))
        self.assertEqual(dashboard.btn_weekly.text(), "近7天")

    def test_details_show_day_total_and_interval(self):
        from app_details import AppDetailsDialog
        dialog = AppDetailsDialog("example.exe", date.today().isoformat())
        self.addCleanup(dialog.close)
        self.assertIn("1分0秒", dialog.total_label.text())
        self.assertEqual(dialog.table.rowCount(), 1)
        self.assertEqual(dialog.table.item(0, 0).text(), "10:00:00")
        self.assertEqual(dialog.table.item(0, 1).text(), "10:01:00")

    def test_ignore_button_can_be_toggled_twice(self):
        dashboard = self.make_dashboard()

        def exercise(dialog):
            button = next(b for b in dialog.findChildren(QPushButton)
                          if b.text() == "忽略")
            button.click()
            self.assertIn("example.exe", storage.get_ignored_apps())
            button.click()
            self.assertNotIn("example.exe", storage.get_ignored_apps())
            return QDialog.Accepted

        with patch.object(QDialog, "exec", exercise):
            dashboard._show_ignore_dialog()

    def test_repeated_details_release_closed_dialogs(self):
        from PySide6.QtCore import QCoreApplication, QEvent
        from app_details import AppDetailsDialog
        dashboard = self.make_dashboard()
        with patch.object(AppDetailsDialog, "exec", lambda dialog: QDialog.Rejected):
            dashboard._show_app_details("example.exe")
            dashboard._show_app_details("example.exe")
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertEqual(dashboard.findChildren(AppDetailsDialog), [])

    def test_motion_setting_persists_and_disables_inflight_fade(self):
        dashboard = self.make_dashboard()
        dashboard.show()
        self.app.processEvents()
        dashboard._switch_tab("settings")
        dashboard.chk_animations.setChecked(False)
        self.assertEqual(storage.get_setting("animations_enabled"), "0")
        self.assertFalse(dashboard.motion.enabled)
        self.assertEqual(len(dashboard.motion._fades), 0)
        self.assertEqual(len(dashboard.motion._transitions), 0)
        self.assertIsNone(dashboard.page_host.graphicsEffect())
        self.assertIsNone(dashboard._foreground.graphicsEffect())
        other = self.make_dashboard()
        self.assertFalse(other.chk_animations.isChecked())

    def test_rapid_tabs_then_hide_leave_final_totals_and_no_effects(self):
        dashboard = self.make_dashboard()
        dashboard.show()
        self.app.processEvents()
        dashboard._switch_tab("weekly")
        dashboard._switch_tab("settings")
        dashboard._switch_tab("daily")
        dashboard.hide()
        self.assertEqual(len(dashboard.motion._fades), 0)
        self.assertEqual(len(dashboard.motion._transitions), 0)
        self.assertIsNone(dashboard.page_host.graphicsEffect())
        self.assertIsNone(dashboard._foreground.graphicsEffect())
        self.assertIsNone(dashboard._content.graphicsEffect())
        self.assertIn("1", dashboard.lbl_total.text())

    def test_detail_dates_can_show_empty_day_without_changing_main_date(self):
        from app_details import AppDetailsDialog
        dialog = AppDetailsDialog("example.exe", date.today().isoformat())
        self.addCleanup(dialog.close)
        dialog._move_day(-1)
        self.assertEqual(dialog.table.rowCount(), 0)
        self.assertTrue(dialog.empty_label.isHidden() is False)


class ChartScaleTests(unittest.TestCase):
    def test_fixed_hour_axis_renders_half_hour_at_half_height(self):
        app = QApplication.instance() or QApplication([])
        from dashboard import _HourlyChart
        chart = _HourlyChart(fixed_labels=True)
        chart.resize(500, 130)
        chart.set_data([1800] + [0] * 23)
        chart.grab()
        chart_height = chart.height() - 20 - 6
        self.assertAlmostEqual(chart._bar_rects[0][3], chart_height / 2, delta=1)
        chart.close()
