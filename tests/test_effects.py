import os
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QAbstractAnimation, QEvent, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication, QGraphicsDropShadowEffect, QLabel, QScrollArea, QVBoxLayout, QWidget,
)
from shiboken6 import isValid

from ui_effects import MotionController, apply_backdrop


def number(value):
    return f"{value:.1f}"


class MotionControllerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = QWidget()
        self.panel = QWidget(self.window)
        self.label = QLabel(self.panel)
        layout = QVBoxLayout(self.panel)
        layout.addWidget(self.label)
        layout = QVBoxLayout(self.window)
        layout.addWidget(self.panel)
        self.motion = MotionController(self.window)
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.motion.finish()
        self.window.close()
        self.window.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()

    def running(self):
        return [animation for animation in
                self.motion.findChildren(QAbstractAnimation)
                if animation.state() == QAbstractAnimation.Running]

    def test_initial_and_hidden_values_snap_without_animation(self):
        self.assertFalse(self.motion.count(self.label, 10, number))
        self.assertEqual(self.label.text(), "10.0")
        self.window.hide()
        self.assertFalse(self.motion.count(self.label, 30, number))
        self.assertFalse(self.motion.fade(self.panel))
        self.assertEqual(self.label.text(), "30.0")
        self.assertEqual(self.running(), [])
        self.assertIsNone(self.panel.graphicsEffect())

    def test_counter_completes_once_and_repeated_target_does_not_restart(self):
        self.motion.count(self.label, 0, number)
        self.assertTrue(self.motion.count(self.label, 100, number))
        animation = self.running()[0]
        self.assertEqual(animation.duration(), 180)
        QTest.qWait(60)
        elapsed = animation.currentTime()
        self.assertGreater(float(self.label.text()), 0)
        self.assertLess(float(self.label.text()), 100)
        self.assertFalse(self.motion.count(self.label, 100, number))
        self.assertEqual(self.running(), [animation])
        self.assertGreaterEqual(animation.currentTime(), elapsed)
        QTest.qWait(210)
        self.assertEqual(self.label.text(), "100.0")
        self.assertEqual(self.running(), [])
        self.assertFalse(self.motion.count(self.label, 100, number))
        self.assertEqual(self.running(), [])

    def test_new_target_replaces_motion_from_current_value(self):
        self.motion.count(self.label, 0, number)
        self.motion.count(self.label, 100, number)
        previous = self.running()[0]
        QTest.qWait(60)
        intermediate = float(self.label.text())
        self.assertTrue(self.motion.count(self.label, 200, number))
        self.assertNotIn(previous, self.running())
        self.assertAlmostEqual(float(self.label.text()), intermediate, places=1)
        QTest.qWait(240)
        self.assertEqual(self.label.text(), "200.0")
        self.assertEqual(self.running(), [])

    def test_context_change_snaps_an_inflight_counter(self):
        self.motion.count(self.label, 0, number)
        self.motion.count(self.label, 100, number)
        QTest.qWait(40)
        self.assertFalse(self.motion.count(self.label, 20, number, animate=False))
        self.assertEqual(self.label.text(), "20.0")
        self.assertEqual(self.running(), [])
        QTest.qWait(210)
        self.assertEqual(self.label.text(), "20.0")

    def test_disable_finishes_counter_and_removes_fade_at_full_opacity(self):
        self.motion.count(self.label, 0, number)
        self.motion.count(self.label, 100, number)
        self.assertTrue(self.motion.fade(self.panel))
        opacity = []
        self.panel.graphicsEffect().opacityChanged.connect(opacity.append)
        self.motion.set_enabled(False)
        self.assertFalse(self.motion.enabled)
        self.assertEqual(self.label.text(), "100.0")
        self.assertEqual(opacity[-1], 1.0)
        self.assertIsNone(self.panel.graphicsEffect())
        self.assertEqual(self.running(), [])
        self.assertFalse(self.motion.count(self.label, 200, number))
        self.assertEqual(self.label.text(), "200.0")
        self.assertFalse(self.motion.fade(self.panel))
        self.motion.set_enabled(True)
        self.assertTrue(self.motion.count(self.label, 300, number))

    def test_fade_finishes_and_cleans_its_effect(self):
        self.assertTrue(self.motion.fade(self.panel))
        effect = self.panel.graphicsEffect()
        opacity = []
        effect.opacityChanged.connect(opacity.append)
        self.assertEqual(effect.opacity(), 0.0)
        QTest.qWait(260)
        self.assertEqual(opacity[-1], 1.0)
        self.assertIsNone(self.panel.graphicsEffect())
        self.assertEqual(self.running(), [])

    def test_repeated_fade_resolves_previous_effect_and_starts_one(self):
        self.motion.fade(self.panel)
        previous = self.running()[0]
        QTest.qWait(40)
        self.assertTrue(self.motion.fade(self.panel))
        self.assertEqual(len(self.running()), 1)
        self.assertNotIn(previous, self.running())
        self.motion.stop()
        self.assertIsNone(self.panel.graphicsEffect())
        self.assertEqual(self.running(), [])

    def test_hidden_target_and_owner_resolve_all_active_effects(self):
        self.motion.count(self.label, 0, number)
        self.motion.count(self.label, 100, number)
        self.label.hide()
        self.assertEqual(self.label.text(), "100.0")
        self.assertEqual(self.running(), [])
        self.label.show()
        self.motion.count(self.label, 200, number)
        self.motion.fade(self.panel)
        self.window.hide()
        self.assertEqual(self.label.text(), "200.0")
        self.assertIsNone(self.panel.graphicsEffect())
        self.assertEqual(self.running(), [])

    def test_existing_graphics_effect_is_preserved(self):
        effect = QGraphicsDropShadowEffect(self.panel)
        self.panel.setGraphicsEffect(effect)
        self.assertFalse(self.motion.fade(self.panel))
        self.assertIs(self.panel.graphicsEffect(), effect)
        self.assertFalse(self.motion.fade(self.label))
        self.assertIs(self.panel.graphicsEffect(), effect)
        self.assertEqual(self.running(), [])

    def test_deleted_active_target_does_not_leave_running_animation(self):
        self.motion.count(self.label, 0, number)
        self.motion.count(self.label, 100, number)
        self.label.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertFalse(isValid(self.label))
        self.assertEqual(self.running(), [])
        QTest.qWait(210)
        self.assertEqual(self.running(), [])


class _StaticBackdrop(QWidget):
    def mousePressEvent(self, event):
        self.mouse_presses = getattr(self, 'mouse_presses', 0) + 1
        super().mousePressEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#DCE8F4"))


class _AlphaPatch(QWidget):
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(255, 255, 255, 120))


class SnapshotTransitionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = _StaticBackdrop()
        self.window.resize(460, 340)
        self.host = QWidget(self.window)
        self.host.setGeometry(20, 20, 420, 300)
        self.host.setStyleSheet("background:transparent;")
        self.patch = _AlphaPatch(self.host)
        self.patch.setGeometry(80, 50, 120, 90)
        self.label = QLabel("old page", self.host)
        self.label.setGeometry(40, 180, 200, 40)
        self.motion = MotionController(self.window)
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.motion.finish()
        self.window.close()
        self.window.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()

    def running(self):
        return [animation for animation in
                self.motion.findChildren(QAbstractAnimation)
                if animation.state() == QAbstractAnimation.Running]

    def overlays(self):
        return [widget for widget in self.window.findChildren(QWidget)
                if widget.objectName() == "motionSnapshotOverlay"
                and widget.isVisible()]

    def start_slide(self, **kwargs):
        previous = self.motion.capture(self.host)
        self.label.setText("new page")
        self.assertTrue(self.motion.slide(self.host, previous, **kwargs))
        return previous

    def test_capture_preserves_transparent_background_and_device_ratio(self):
        snapshot = self.motion.capture(self.host)
        self.assertIsNotNone(snapshot)
        self.assertEqual(snapshot.devicePixelRatio(), self.host.devicePixelRatioF())
        ratio = snapshot.devicePixelRatio()
        image = snapshot.toImage()
        self.assertEqual(image.pixelColor(round(5 * ratio), round(5 * ratio)).alpha(), 0)
        self.assertEqual(image.pixelColor(round(100 * ratio), round(80 * ratio)).alpha(), 120)
        self.assertEqual(self.running(), [])

    def test_page_slide_completes_at_live_page_without_moving_geometry(self):
        geometry = self.host.geometry()
        self.start_slide()
        self.assertEqual(self.host.geometry(), geometry)
        self.assertEqual(self.running()[0].duration(), 300)
        overlay = self.overlays()[0]
        self.assertIs(overlay.parentWidget(), self.window)
        self.assertEqual(self.host.graphicsEffect().opacity(), 0.0)
        QTest.qWait(70)
        self.assertGreater(overlay._progress, 0)
        self.assertLess(overlay._progress, 1)
        self.assertEqual(self.host.geometry(), geometry)
        QTest.qWait(310)
        self.assertEqual(self.label.text(), "new page")
        self.assertEqual(self.host.geometry(), geometry)
        self.assertIsNone(self.host.graphicsEffect())
        self.assertEqual(self.overlays(), [])
        self.assertEqual(self.running(), [])

    def test_capture_settles_nested_scroll_layout_before_freezing_frame(self):
        self.patch.hide()
        self.label.hide()
        root = QVBoxLayout(self.host)
        root.setContentsMargins(0, 0, 0, 0)
        container = QWidget()
        root.addWidget(container)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        heading = QLabel("large header")
        heading.setFixedHeight(150)
        layout.addWidget(heading)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        layout.addWidget(scroll)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        row = QLabel("visible row")
        content_layout.addWidget(row)
        content_layout.addStretch()
        scroll.setWidget(content)
        container.show()
        self.app.processEvents()
        old_height = scroll.viewport().height()
        heading.setFixedHeight(30)
        before = self.motion.capture(self.host).toImage()
        settled_geometry = (scroll.geometry(), scroll.viewport().geometry(),
                            content.geometry(), row.geometry())
        self.assertGreater(scroll.viewport().height(), old_height)
        self.app.processEvents()
        after = self.motion.capture(self.host).toImage()
        self.assertEqual(settled_geometry,
                         (scroll.geometry(), scroll.viewport().geometry(),
                          content.geometry(), row.geometry()))
        self.assertEqual(bytes(before.constBits()), bytes(after.constBits()))
    def test_entry_fade_scale_keeps_static_backdrop_and_native_geometry(self):
        geometry = self.window.geometry()
        host_geometry = self.host.geometry()
        color = self.window.grab().toImage().pixelColor(25, 25)
        self.assertTrue(self.motion.enter(self.host))
        overlay = self.overlays()[0]
        self.assertEqual(overlay._scale_from, .975)
        self.assertEqual(self.running()[0].duration(), 300)
        QTest.qWait(70)
        self.assertEqual(self.window.geometry(), geometry)
        self.assertEqual(self.host.geometry(), host_geometry)
        self.assertEqual(self.window.grab().toImage().pixelColor(25, 25), color)
        self.motion.finish()
        self.assertEqual(self.label.text(), "old page")
        self.assertIsNone(self.host.graphicsEffect())
        self.assertEqual(self.overlays(), [])
        self.assertEqual(self.running(), [])

    def test_page_transition_never_increases_glass_tint(self):
        previous = self.motion.capture(self.host)
        self.assertTrue(self.motion.slide(self.host, previous, distance=0))
        overlay = self.overlays()[0]
        animation = self.running()[0]
        for elapsed in (0, 30, 100, 150, 200, 270, 299):
            animation.setCurrentTime(elapsed)
            overlay.repaint()
            ratio = overlay._buffer.devicePixelRatio()
            alpha = overlay._buffer.pixelColor(round(100 * ratio), round(80 * ratio)).alpha()
            self.assertLessEqual(alpha, 120)
            self.assertEqual(overlay._buffer.pixelColor(round(5 * ratio), round(5 * ratio)).alpha(), 0)

    def test_page_transition_never_renders_old_and_new_text_together(self):
        for direction in (1, -1):
            self.label.setText("OLD PAGE 123")
            self.label.setStyleSheet("color:#D01020;font-size:26px;background:transparent;")
            previous = self.motion.capture(self.host)
            self.label.setText("NEW PAGE 456")
            self.label.setStyleSheet("color:#1020D0;font-size:26px;background:transparent;")
            self.assertTrue(self.motion.slide(self.host, previous, direction=direction))
            overlay = self.overlays()[0]
            animation = self.running()[0]
            observed_old = observed_new = False
            for elapsed in (0, 30, 60, 90, 120, 149, 150, 151, 180, 210, 240, 270, 299):
                animation.setCurrentTime(elapsed)
                overlay.repaint()
                rgba = overlay._buffer.convertToFormat(QImage.Format_RGBA8888)
                pixels = bytes(rgba.constBits())
                channels = zip(pixels[0::4], pixels[1::4], pixels[2::4], pixels[3::4])
                has_old = has_new = False
                for red, green, blue, alpha in channels:
                    if alpha > 8:
                        has_old |= red > green + 40 and red > blue + 40
                        has_new |= blue > green + 40 and blue > red + 40
                observed_old |= has_old
                observed_new |= has_new
                self.assertFalse(has_old and has_new,
                                 f"Both pages are visible at {elapsed} ms, direction {direction}")
            self.assertTrue(observed_old, "The outgoing page must visibly exit")
            self.assertTrue(observed_new, "The incoming page must visibly enter")
            animation.setCurrentTime(300)
            self.assertEqual(self.label.text(), "NEW PAGE 456")
            self.assertIsNone(self.host.graphicsEffect())
            self.assertEqual(self.overlays(), [])
            self.assertEqual(self.running(), [])
    def test_rapid_navigation_replaces_overlay_with_latest_live_page(self):
        self.start_slide()
        first_overlay = self.overlays()[0]
        QTest.qWait(30)
        previous = self.motion.capture(self.host)
        self.assertEqual(self.overlays(), [])
        self.assertIsNone(self.host.graphicsEffect())
        self.label.setText("latest page")
        self.assertTrue(self.motion.slide(self.host, previous, direction=-1))
        self.assertEqual(len(self.running()), 1)
        self.assertEqual(len(self.overlays()), 1)
        self.assertIsNot(self.overlays()[0], first_overlay)
        self.assertEqual(self.overlays()[0]._direction, -1)
        self.motion.finish()
        self.assertEqual(self.label.text(), "latest page")
        self.assertEqual(self.overlays(), [])

    def test_snapshot_intercepts_page_clicks_before_window_drag_handler(self):
        self.start_slide()
        QTest.mouseClick(self.overlays()[0], Qt.LeftButton)
        self.assertEqual(getattr(self.window, "mouse_presses", 0), 0)
        self.assertEqual(len(self.running()), 1)
    def test_disable_restores_live_page_and_creates_no_hidden_overlay(self):
        previous = self.start_slide()
        self.motion.set_enabled(False)
        self.assertEqual(self.label.text(), "new page")
        self.assertIsNone(self.host.graphicsEffect())
        self.assertEqual(self.overlays(), [])
        self.assertEqual(self.running(), [])
        self.assertIsNone(self.motion.capture(self.host))
        self.assertFalse(self.motion.slide(self.host, previous))
        self.assertFalse(self.motion.enter(self.host))
        self.assertEqual(self.overlays(), [])

    def test_host_hide_restores_painting_and_stops_transition(self):
        self.start_slide()
        self.host.hide()
        self.assertIsNone(self.host.graphicsEffect())
        self.assertEqual(self.overlays(), [])
        self.assertEqual(self.running(), [])
        self.assertIsNone(self.motion.capture(self.host))
        self.assertFalse(self.motion.enter(self.host))

    def test_minimize_resolves_entry_and_does_not_restart_automatically(self):
        self.assertTrue(self.motion.enter(self.host))
        self.window.showMinimized()
        self.app.processEvents()
        self.assertIsNone(self.host.graphicsEffect())
        self.assertEqual(self.running(), [])
        self.assertEqual(self.overlays(), [])
        self.window.showNormal()
        self.app.processEvents()
        self.assertEqual(self.running(), [])

    def test_host_and_window_resize_remove_stale_snapshot(self):
        self.start_slide()
        self.host.resize(400, 280)
        self.assertIsNone(self.host.graphicsEffect())
        self.assertEqual(self.overlays(), [])
        self.assertEqual(self.running(), [])
        self.start_slide()
        self.window.resize(500, 380)
        self.assertIsNone(self.host.graphicsEffect())
        self.assertEqual(self.overlays(), [])
        self.assertEqual(self.running(), [])

    def test_deleting_transition_host_removes_overlay_and_animation(self):
        self.start_slide()
        self.host.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertFalse(isValid(self.host))
        self.assertEqual(self.overlays(), [])
        self.assertEqual(self.running(), [])
        self.assertIsNone(self.motion.capture(self.host))
        QTest.qWait(20)
        self.assertEqual(self.running(), [])

    def test_snapshot_size_change_snaps_and_preserves_existing_effects(self):
        previous = self.motion.capture(self.host)
        self.host.resize(400, 280)
        self.assertFalse(self.motion.slide(self.host, previous))
        self.assertIsNone(self.host.graphicsEffect())
        effect = QGraphicsDropShadowEffect(self.host)
        self.host.setGraphicsEffect(effect)
        self.assertIsNone(self.motion.capture(self.host))
        self.assertFalse(self.motion.enter(self.host))
        self.assertIs(self.host.graphicsEffect(), effect)
        self.assertEqual(self.running(), [])
        self.assertEqual(self.overlays(), [])

class BackdropTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_headless_platform_skips_native_calls_and_native_handle(self):
        window = Mock()
        apply_backdrop.last_hresult = 123
        with patch("ui_effects.sys.platform", "win32"), \
                patch("ui_effects.ctypes.WinDLL", create=True) as native:
            self.assertFalse(apply_backdrop(window))
        self.assertIsNone(apply_backdrop.last_hresult)
        native.assert_not_called()
        window.winId.assert_not_called()

    def test_non_windows_platform_skips_native_calls(self):
        window = Mock()
        with patch("ui_effects.sys.platform", "linux"), \
                patch("ui_effects.ctypes.WinDLL", create=True) as native:
            self.assertFalse(apply_backdrop(window))
        self.assertIsNone(apply_backdrop.last_hresult)
        native.assert_not_called()
        window.winId.assert_not_called()


    def test_native_success_records_public_attributes_and_hresult(self):
        window = Mock()
        window.winId.return_value = 42
        native = Mock()
        attributes = []

        def record_attribute(handle, attribute, data, size):
            attributes.append((handle, attribute, data._obj.value, size))
            return 0

        native.DwmSetWindowAttribute.side_effect = record_attribute
        native.DwmExtendFrameIntoClientArea.return_value = 0
        app = Mock()
        app.platformName.return_value = "windows"
        with patch("ui_effects.QApplication.instance", return_value=app), \
                patch("ui_effects.sys.platform", "win32"), \
                patch("ui_effects.sys.getwindowsversion", create=True,
                      return_value=SimpleNamespace(build=22631)), \
                patch("ui_effects.ctypes.WinDLL", create=True,
                      return_value=native):
            self.assertTrue(apply_backdrop(window))
        self.assertEqual([(a[1], a[2]) for a in attributes],
                         [(38, 3), (33, 2), (20, 0)])
        self.assertTrue(all(a[0] == 42 and a[3] == 4 for a in attributes))
        margins = native.DwmExtendFrameIntoClientArea.call_args.args[1]._obj
        self.assertEqual((margins.left, margins.right, margins.top, margins.bottom),
                         (-1, -1, -1, -1))
        self.assertEqual(apply_backdrop.last_hresult, 0)

    def test_native_failure_returns_false_and_preserves_failing_hresult(self):
        window = Mock()
        window.winId.return_value = 42
        native = Mock()
        failure = -2147024809
        native.DwmSetWindowAttribute.return_value = failure
        app = Mock()
        app.platformName.return_value = "windows"
        with patch("ui_effects.QApplication.instance", return_value=app), \
                patch("ui_effects.sys.platform", "win32"), \
                patch("ui_effects.sys.getwindowsversion", create=True,
                      return_value=SimpleNamespace(build=22631)), \
                patch("ui_effects.ctypes.WinDLL", create=True,
                      return_value=native):
            self.assertFalse(apply_backdrop(window))
        self.assertEqual(apply_backdrop.last_hresult, failure)
        native.DwmExtendFrameIntoClientArea.assert_not_called()

    def test_unavailable_native_library_returns_false(self):
        window = Mock()
        app = Mock()
        app.platformName.return_value = "windows"
        with patch("ui_effects.QApplication.instance", return_value=app), \
                patch("ui_effects.sys.platform", "win32"), \
                patch("ui_effects.sys.getwindowsversion", create=True,
                      return_value=SimpleNamespace(build=22631)), \
                patch("ui_effects.ctypes.WinDLL", create=True,
                      side_effect=OSError("Unavailable")):
            self.assertFalse(apply_backdrop(window))
        self.assertIsNone(apply_backdrop.last_hresult)
        window.winId.assert_not_called()

if __name__ == "__main__":
    unittest.main()






