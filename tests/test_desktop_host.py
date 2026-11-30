import ctypes
import sys
import unittest
from unittest.mock import Mock, patch

from desktop_host import (
    DesktopHostError, GWL_EXSTYLE, GWL_STYLE, NativeDesktopHost,
    WS_CHILD, WS_EX_APPWINDOW, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW,
    WS_EX_TOPMOST, WS_POPUP, _Win32Backend, logical_to_native,
)

HWND = 0x123456789ABC
PARENT = 0xABCDEF012345


class FakeWidget:
    def __init__(self, hwnd=HWND):
        self.hwnd = hwnd

    def winId(self):
        return self.hwnd


class FakeBackend:
    def __init__(self):
        self.live = {HWND, PARENT}
        self.carriers = {PARENT}
        self.target = PARENT
        self.parents = {HWND: 0}
        self.styles = {HWND: {GWL_STYLE: WS_POPUP | 0x10000000,
                              GWL_EXSTYLE: WS_EX_APPWINDOW | WS_EX_TOPMOST}}
        self.rects = {HWND: (-1500, 200, -1180, 380)}
        self.origins = {0: (0, 0), PARENT: (-1920, 0)}
        self.dpi_ok = True
        self.mutations = []
        self.position_failures = 0
        self.parent_failures = 0

    def is_window(self, hwnd):
        return hwnd in self.live

    def get_parent(self, hwnd):
        return self.parents[hwnd]

    def get_style(self, hwnd, index):
        return self.styles[hwnd][index]

    def set_style(self, hwnd, index, value):
        self.mutations.append(("style", hwnd, index, value))
        self.styles[hwnd][index] = value

    def set_parent(self, hwnd, parent):
        self.mutations.append(("parent", hwnd, parent))
        if self.parent_failures:
            self.parent_failures -= 1
            raise OSError("SetParent denied")
        self.parents[hwnd] = parent

    def has_desktop_view(self, parent):
        return parent in self.live and parent in self.carriers

    def find_desktop_host(self):
        return self.target if self.target in self.carriers else None

    def compatible_dpi(self, hwnd, parent):
        return self.dpi_ok

    def get_rect(self, hwnd):
        if not self.is_window(hwnd):
            raise OSError("invalid HWND")
        return self.rects[hwnd]

    def map_point(self, parent, x, y):
        origin = self.origins[parent]
        return x - origin[0], y - origin[1]

    def position(self, hwnd, x, y, width, height, show=False):
        self.mutations.append(("position", hwnd, x, y, width, height, show))
        if self.position_failures:
            self.position_failures -= 1
            raise OSError("SetWindowPos denied")
        origin = self.origins[self.parents[hwnd]]
        self.rects[hwnd] = (x + origin[0], y + origin[1],
                            x + origin[0] + width, y + origin[1] + height)

    def monitor_rect(self, name):
        return (-3840, 0, 0, 2160) if name == "DISPLAY2" else None


class DesktopHostTests(unittest.TestCase):
    def setUp(self):
        self.backend = FakeBackend()
        self.widget = FakeWidget()
        self.host = NativeDesktopHost(self.backend, platform_name="windows")

    def test_attach_is_desktop_child_not_topmost_and_only_mutates_own_hwnd(self):
        self.assertTrue(self.host.attach(self.widget), self.host.last_error)
        self.assertTrue(self.host.is_attached)
        self.assertEqual(self.backend.parents[HWND], PARENT)
        self.assertTrue(self.backend.styles[HWND][GWL_STYLE] & WS_CHILD)
        self.assertFalse(self.backend.styles[HWND][GWL_STYLE] & WS_POPUP)
        exstyle = self.backend.styles[HWND][GWL_EXSTYLE]
        self.assertTrue(exstyle & WS_EX_TOOLWINDOW)
        self.assertTrue(exstyle & WS_EX_NOACTIVATE)
        self.assertFalse(exstyle & (WS_EX_TOPMOST | WS_EX_APPWINDOW))
        self.assertEqual(self.host.native_position, (-1500, 200))
        self.assertTrue(all(operation[1] == HWND for operation in self.backend.mutations))
        self.assertGreater(HWND, 0xFFFFFFFF)
        self.assertGreater(PARENT, 0xFFFFFFFF)

    def test_detach_restores_original_styles_parent_and_physical_position(self):
        original_styles = self.backend.styles[HWND].copy()
        original_rect = self.backend.rects[HWND]
        self.host.attach(self.widget)
        self.host.move_by_native(30, 10)
        self.assertTrue(self.host.detach())
        self.assertFalse(self.host.is_attached)
        self.assertEqual(self.backend.parents[HWND], 0)
        self.assertEqual(self.backend.styles[HWND], original_styles)
        self.assertEqual(self.backend.rects[HWND], original_rect)
        self.assertTrue(self.host.detach())

    def test_no_host_or_dpi_mismatch_makes_no_native_mutations(self):
        self.backend.target = None
        self.assertFalse(self.host.attach(self.widget))
        self.assertIn("Progman/WorkerW", self.host.last_error)
        self.assertEqual(self.backend.mutations, [])
        self.backend.target = PARENT
        self.backend.dpi_ok = False
        self.assertFalse(self.host.attach(self.widget))
        self.assertIn("DPI", self.host.last_error)
        self.assertEqual(self.backend.mutations, [])

    def test_setparent_failure_rolls_back_without_altering_desktop(self):
        self.backend.parent_failures = 1
        original_styles = self.backend.styles[HWND].copy()
        self.assertFalse(self.host.attach(self.widget))
        self.assertIn("SetParent denied", self.host.last_error)
        self.assertEqual(self.backend.parents[HWND], 0)
        self.assertEqual(self.backend.styles[HWND], original_styles)
        self.assertFalse(self.host.is_attached)

    def test_position_failure_rolls_back_successful_setparent(self):
        self.backend.position_failures = 1
        original = self.backend.rects[HWND]
        self.assertFalse(self.host.attach(self.widget))
        self.assertEqual(self.backend.parents[HWND], 0)
        self.assertEqual(self.backend.rects[HWND], original)
        self.assertIn("SetWindowPos", self.host.last_error)

    def test_failed_detach_keeps_recovery_state_for_retry(self):
        self.assertTrue(self.host.attach(self.widget))
        self.backend.parent_failures = 1
        self.assertFalse(self.host.detach())
        self.assertIsNotNone(self.host._state)
        self.assertTrue(self.host.detach())
        self.assertEqual(self.backend.parents[HWND], 0)

    def test_repeated_attach_does_not_replace_original_restore_state(self):
        self.host.attach(self.widget)
        self.backend.mutations.clear()
        self.assertTrue(self.host.attach(self.widget))
        self.assertTrue(self.host.ensure_attached())
        self.assertEqual(self.backend.mutations, [])
        self.host.detach()
        self.assertEqual(self.backend.parents[HWND], 0)
        self.assertFalse(self.backend.styles[HWND][GWL_STYLE] & WS_CHILD)

    def test_explorer_rebuild_reattaches_live_widget_and_preserves_restore_state(self):
        self.host.attach(self.widget)
        replacement = PARENT + 100
        self.backend.live.remove(PARENT)
        self.backend.live.add(replacement)
        self.backend.carriers = {replacement}
        self.backend.target = replacement
        self.backend.origins[replacement] = (-1920, 0)
        self.assertTrue(self.host.ensure_attached(), self.host.last_error)
        self.assertEqual(self.backend.parents[HWND], replacement)
        self.host.detach()
        self.assertEqual(self.backend.parents[HWND], 0)

    def test_explorer_destroying_widget_reports_need_to_recreate(self):
        self.host.attach(self.widget)
        self.backend.live.remove(HWND)
        self.assertFalse(self.host.ensure_attached())
        self.assertIn("重新创建", self.host.last_error)
        self.assertIsNone(self.host.native_position)

    def test_native_style_reset_is_repaired_without_losing_restore_state(self):
        self.host.attach(self.widget)
        self.backend.styles[HWND][GWL_EXSTYLE] &= ~WS_EX_NOACTIVATE
        self.assertFalse(self.host.is_attached)
        self.assertTrue(self.host.ensure_attached())
        self.assertTrue(self.backend.styles[HWND][GWL_EXSTYLE] & WS_EX_NOACTIVATE)
        self.host.detach()
        self.assertEqual(self.backend.parents[HWND], 0)

    def test_offscreen_and_non_windows_never_create_or_touch_hwnd(self):
        widget = Mock()
        for platform in ("offscreen", "minimal", ""):
            host = NativeDesktopHost(self.backend, platform_name=platform)
            self.assertFalse(host.attach(widget))
            self.assertTrue(host.skipped_reason)
        with patch("desktop_host.sys.platform", "linux"):
            self.assertFalse(NativeDesktopHost(self.backend).attach(widget))
        widget.winId.assert_not_called()
        self.assertEqual(self.backend.mutations, [])

    def test_mixed_dpi_negative_screen_mapping_and_native_drag(self):
        self.host.attach(self.widget)
        with patch.object(self.host, "_screen_info",
                          return_value=("DISPLAY2", (-1920, 0, 1920, 1080), 2)):
            self.assertTrue(self.host.move_to(-1800, 100))
        self.assertEqual(self.host.native_position, (-3600, 200))
        self.assertTrue(self.host.move_by_native(40, -10))
        self.assertEqual(self.host.native_position, (-3560, 190))
        self.assertEqual(logical_to_native(100, 75, (0, 0, 1920, 1080),
                                          (0, 0, 2880, 1620), 1.5), (150, 112))

    def test_unmatched_monitor_fails_without_moving_component(self):
        self.host.attach(self.widget)
        self.backend.mutations.clear()
        with patch.object(self.host, "_screen_info",
                          return_value=("unknown", (0, 0, 100, 100), 1)):
            self.assertFalse(self.host.move_to(5, 5))
        self.assertEqual(self.backend.mutations, [])
        self.assertIn("显示器", self.host.last_error)


@unittest.skipUnless(sys.platform == "win32", "Win32 ctypes binding test")
class NativeBindingTests(unittest.TestCase):
    def test_handle_bindings_are_pointer_sized_and_zero_results_can_succeed(self):
        user = Mock()
        with patch("desktop_host.ctypes.WinDLL", return_value=user):
            backend = _Win32Backend()
        self.assertIs(user.SetParent.restype, ctypes.wintypes.HWND)
        self.assertEqual(user.SetParent.argtypes[0], ctypes.wintypes.HWND)
        self.assertIs(user.GetWindowLongPtrW.restype, ctypes.c_ssize_t)
        with patch("desktop_host.ctypes.get_last_error", return_value=0):
            self.assertEqual(backend._zero_checked(lambda: 0), 0)

    def test_enumeration_rejects_workerw_without_icon_view_and_preserves_64bit_hwnd(self):
        user = Mock()
        with patch("desktop_host.ctypes.WinDLL", return_value=user):
            backend = _Win32Backend()
        handles = [0x100000001, 0x100000002, 0x100000003]
        user.IsWindow.return_value = True
        user.IsWindowVisible.return_value = True

        def class_name(hwnd, buffer, _size):
            buffer.value = "WorkerW" if hwnd != handles[2] else "OtherWindow"
            return len(buffer.value)

        user.GetClassNameW.side_effect = class_name
        user.FindWindowExW.side_effect = lambda hwnd, *_args: (123 if hwnd == handles[1] else 0)

        def enumerate_windows(callback, parameter):
            for hwnd in handles:
                callback(hwnd, parameter)
            return True

        user.EnumWindows.side_effect = enumerate_windows
        self.assertEqual(backend.find_desktop_host(), handles[1])


if __name__ == "__main__":
    unittest.main()
