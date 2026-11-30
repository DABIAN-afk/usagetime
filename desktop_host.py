"""Attach this app's widget to an existing Windows desktop, never topmost.

No WorkerW creation message, shell restart, registry change, hook, or mutation
of another window's style/z-order is performed. The owner calls ensure_attached
periodically. If Explorer destroys the HWND, recreate the widget in Qt.
"""
from dataclasses import dataclass
import ctypes
from ctypes import wintypes
import sys
import weakref

GWL_STYLE = -16
GWL_EXSTYLE = -20
WS_CHILD = 0x40000000
WS_POPUP = 0x80000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
WS_EX_NOACTIVATE = 0x08000000
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_NOOWNERZORDER = 0x0200
SWP_SHOWWINDOW = 0x0040


class DesktopHostError(RuntimeError):
    pass


@dataclass
class _WindowState:
    hwnd: int
    parent: int
    style: int
    exstyle: int
    rect: tuple


def logical_to_native(x, y, screen_rect, monitor_rect, scale):
    """Map Qt logical coordinates using the matching physical monitor."""
    if scale <= 0:
        raise ValueError("Invalid screen scale")
    return (monitor_rect[0] + round((x - screen_rect[0]) * scale),
            monitor_rect[1] + round((y - screen_rect[1]) * scale))


class _Win32Backend:
    def __init__(self):
        self.user = ctypes.WinDLL("user32", use_last_error=True)
        self._enum_proc = ctypes.WINFUNCTYPE(
            wintypes.BOOL, wintypes.HWND, ctypes.c_ssize_t)
        self._monitor_proc = ctypes.WINFUNCTYPE(
            wintypes.BOOL, wintypes.HANDLE, wintypes.HDC,
            ctypes.POINTER(wintypes.RECT), ctypes.c_ssize_t)
        bindings = {
            "IsWindow": ([wintypes.HWND], wintypes.BOOL),
            "IsWindowVisible": ([wintypes.HWND], wintypes.BOOL),
            "GetParent": ([wintypes.HWND], wintypes.HWND),
            "GetClassNameW": ([wintypes.HWND, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int),
            "EnumWindows": ([self._enum_proc, ctypes.c_ssize_t], wintypes.BOOL),
            "FindWindowExW": ([wintypes.HWND, wintypes.HWND,
                               wintypes.LPCWSTR, wintypes.LPCWSTR], wintypes.HWND),
            "SetParent": ([wintypes.HWND, wintypes.HWND], wintypes.HWND),
            "GetWindowRect": ([wintypes.HWND, ctypes.POINTER(wintypes.RECT)], wintypes.BOOL),
            "MapWindowPoints": ([wintypes.HWND, wintypes.HWND,
                                 ctypes.POINTER(wintypes.POINT), wintypes.UINT], ctypes.c_int),
            "SetWindowPos": ([wintypes.HWND, wintypes.HWND, ctypes.c_int,
                              ctypes.c_int, ctypes.c_int, ctypes.c_int,
                              wintypes.UINT], wintypes.BOOL),
            "EnumDisplayMonitors": ([wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                                     self._monitor_proc, ctypes.c_ssize_t], wintypes.BOOL),
        }
        for name, (arguments, result) in bindings.items():
            function = getattr(self.user, name)
            function.argtypes, function.restype = arguments, result
        suffix = "PtrW" if ctypes.sizeof(ctypes.c_void_p) == 8 else "W"
        self._get_long = getattr(self.user, "GetWindowLong" + suffix)
        self._set_long = getattr(self.user, "SetWindowLong" + suffix)
        self._get_long.argtypes = [wintypes.HWND, ctypes.c_int]
        self._get_long.restype = ctypes.c_ssize_t
        self._set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        self._set_long.restype = ctypes.c_ssize_t
        self._dpi_context = getattr(self.user, "GetWindowDpiAwarenessContext", None)
        self._dpi_equal = getattr(self.user, "AreDpiAwarenessContextsEqual", None)
        if self._dpi_context and self._dpi_equal:
            self._dpi_context.argtypes = [wintypes.HWND]
            self._dpi_context.restype = wintypes.HANDLE
            self._dpi_equal.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
            self._dpi_equal.restype = wintypes.BOOL

    @staticmethod
    def _zero_checked(function, *arguments):
        ctypes.set_last_error(0)
        result = function(*arguments)
        error = ctypes.get_last_error()
        if not result and error:
            raise ctypes.WinError(error)
        return result

    def is_window(self, hwnd):
        return bool(hwnd and self.user.IsWindow(hwnd))

    def get_parent(self, hwnd):
        return int(self.user.GetParent(hwnd) or 0)

    def get_style(self, hwnd, index):
        return int(self._zero_checked(self._get_long, hwnd, index)) & 0xFFFFFFFF

    def set_style(self, hwnd, index, value):
        if ctypes.sizeof(ctypes.c_void_p) == 4:
            value = ctypes.c_int32(value).value
        self._zero_checked(self._set_long, hwnd, index, value)

    def set_parent(self, hwnd, parent):
        self._zero_checked(self.user.SetParent, hwnd, parent)
        if self.get_parent(hwnd) != parent:
            raise DesktopHostError("SetParent 未能建立预期父窗口关系")

    def has_desktop_view(self, parent):
        if not self.is_window(parent):
            return False
        name = ctypes.create_unicode_buffer(256)
        self.user.GetClassNameW(parent, name, len(name))
        if name.value not in ("Progman", "WorkerW"):
            return False
        view = self.user.FindWindowExW(parent, 0, "SHELLDLL_DefView", None)
        return bool(view and self.user.IsWindowVisible(parent)
                    and self.user.IsWindowVisible(view))

    def find_desktop_host(self):
        candidates = []

        @self._enum_proc
        def visit(hwnd, _parameter):
            if self.has_desktop_view(hwnd):
                candidates.append(int(hwnd))
            return True

        if not self.user.EnumWindows(visit, 0):
            raise ctypes.WinError(ctypes.get_last_error())
        return candidates[0] if candidates else None

    def compatible_dpi(self, hwnd, parent):
        if not self._dpi_context or not self._dpi_equal:
            return False
        child = self._dpi_context(hwnd)
        desktop = self._dpi_context(parent)
        return bool(child and desktop and self._dpi_equal(child, desktop))

    def get_rect(self, hwnd):
        rect = wintypes.RECT()
        if not self.user.GetWindowRect(hwnd, ctypes.byref(rect)):
            raise ctypes.WinError(ctypes.get_last_error())
        return rect.left, rect.top, rect.right, rect.bottom

    def map_point(self, parent, x, y):
        point = wintypes.POINT(x, y)
        self._zero_checked(self.user.MapWindowPoints, 0, parent,
                           ctypes.byref(point), 1)
        return point.x, point.y

    def position(self, hwnd, x, y, width, height, show=False):
        # HWND_TOP=0 affects this component's desktop-host sibling order only.
        flags = SWP_NOACTIVATE | SWP_NOOWNERZORDER | SWP_FRAMECHANGED
        if show:
            flags |= SWP_SHOWWINDOW
        if not self.user.SetWindowPos(hwnd, 0, x, y, width, height, flags):
            raise ctypes.WinError(ctypes.get_last_error())

    def monitor_rect(self, device_name):
        class MonitorInfo(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD),
                        ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                        ("dwFlags", wintypes.DWORD),
                        ("szDevice", wintypes.WCHAR * 32)]

        function = self.user.GetMonitorInfoW
        function.argtypes = [wintypes.HANDLE, ctypes.POINTER(MonitorInfo)]
        function.restype = wintypes.BOOL
        found = []

        @self._monitor_proc
        def visit(monitor, _dc, _rect, _parameter):
            info = MonitorInfo()
            info.cbSize = ctypes.sizeof(info)
            if function(monitor, ctypes.byref(info)):
                if info.szDevice.casefold() == device_name.casefold():
                    rect = info.rcMonitor
                    found.append((rect.left, rect.top, rect.right, rect.bottom))
            return True

        if not self.user.EnumDisplayMonitors(None, None, visit, 0):
            raise ctypes.WinError(ctypes.get_last_error())
        return found[0] if found else None


class NativeDesktopHost:
    """Manage one native desktop widget, with no timers or global hooks.

    Backend/platform_name injection is for explicit mock tests only.
    Offscreen/minimal and non-Windows skip native operations and return False.
    """

    def __init__(self, backend=None, platform_name=None):
        self._backend = backend
        self._platform_name = platform_name
        self._widget = None
        self._state = None
        self._parent = None
        self.last_error = None
        self.skipped_reason = None

    def _available(self):
        if self._platform_name is None:
            if sys.platform != "win32":
                self.skipped_reason = "当前平台不是 Windows，未执行桌面挂载"
                return False
            from PySide6.QtGui import QGuiApplication
            app = QGuiApplication.instance()
            platform = app.platformName().lower() if app is not None else ""
        else:
            platform = self._platform_name.lower()
        if platform != "windows":
            self.skipped_reason = f"Qt 平台 {platform or '未初始化'} 不支持原生桌面挂载"
            return False
        self.skipped_reason = None
        if self._backend is None:
            self._backend = _Win32Backend()
        return True

    @property
    def is_attached(self):
        if self._state is None or self._parent is None or self._backend is None:
            return False
        try:
            hwnd = self._state.hwnd
            return bool(self._backend.is_window(hwnd)
                        and self._backend.has_desktop_view(self._parent)
                        and self._backend.get_parent(hwnd) == self._parent
                        and self._backend.get_style(hwnd, GWL_STYLE) & WS_CHILD
                        and self._backend.get_style(hwnd, GWL_EXSTYLE) & (WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE) == (WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
                        and not self._backend.get_style(hwnd, GWL_EXSTYLE) & (WS_EX_TOPMOST | WS_EX_APPWINDOW))
        except (OSError, RuntimeError):
            return False

    def attach(self, widget):
        self.last_error = None
        try:
            if not self._available():
                self.last_error = self.skipped_reason
                return False
            hwnd = int(widget.winId())
            if not self._backend.is_window(hwnd):
                raise DesktopHostError(
                    "组件窗口句柄已失效；Explorer 重建后请由 Qt 重新创建组件窗口")
            if self._state and self._state.hwnd == hwnd and self.is_attached:
                return True
            if self._state and self._state.hwnd != hwnd:
                previous_hwnd = self._state.hwnd
                if not self.detach() and self._backend.is_window(previous_hwnd):
                    raise DesktopHostError("无法清理已有组件：" + str(self.last_error))
            rect = self._backend.get_rect(hwnd)
            parent = self._backend.find_desktop_host()
            if not parent:
                raise DesktopHostError("未找到含桌面图标视图的 Progman/WorkerW；未更改桌面")
            if not self._backend.compatible_dpi(hwnd, parent):
                raise DesktopHostError("组件与 Explorer 的 DPI 模式不兼容，未执行跨进程挂载")
            if self._state is None:
                self._state = _WindowState(
                    hwnd, self._backend.get_parent(hwnd),
                    self._backend.get_style(hwnd, GWL_STYLE),
                    self._backend.get_style(hwnd, GWL_EXSTYLE), rect)
            self._widget = weakref.ref(widget)
            try:
                style = self._backend.get_style(hwnd, GWL_STYLE)
                exstyle = self._backend.get_style(hwnd, GWL_EXSTYLE)
                self._backend.set_style(hwnd, GWL_STYLE, (style & ~WS_POPUP) | WS_CHILD)
                self._backend.set_style(
                    hwnd, GWL_EXSTYLE,
                    (exstyle & ~(WS_EX_APPWINDOW | WS_EX_TOPMOST))
                    | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
                self._backend.set_parent(hwnd, parent)
                x, y = self._backend.map_point(parent, rect[0], rect[1])
                self._backend.position(
                    hwnd, x, y, rect[2] - rect[0], rect[3] - rect[1], show=True)
                self._parent = parent
                if not self.is_attached:
                    raise DesktopHostError("桌面挂载后验证失败")
            except (OSError, RuntimeError) as error:
                message = str(error)
                if not self.detach():
                    message += f"；回滚失败：{self.last_error}"
                raise DesktopHostError(message) from error
            return True
        except (OSError, RuntimeError, ValueError, TypeError) as error:
            self.last_error = str(error)
            return False

    def detach(self):
        state = self._state
        self._parent = None
        if state is None:
            return True
        try:
            if not self._backend.is_window(state.hwnd):
                self._state = None
                self._widget = None
                raise DesktopHostError("组件原生窗口已销毁，无需操作 Explorer")
            if state.parent and not self._backend.is_window(state.parent):
                raise DesktopHostError("原父窗口已失效，无法安全恢复组件")
            self._backend.set_parent(state.hwnd, state.parent)
            self._backend.set_style(state.hwnd, GWL_STYLE, state.style)
            self._backend.set_style(state.hwnd, GWL_EXSTYLE, state.exstyle)
            x, y = self._backend.map_point(state.parent, state.rect[0], state.rect[1])
            self._backend.position(
                state.hwnd, x, y, state.rect[2] - state.rect[0],
                state.rect[3] - state.rect[1])
            self._state = None
            self._widget = None
            self.last_error = None
            return True
        except (OSError, RuntimeError) as error:
            self.last_error = str(error)
            return False

    def ensure_attached(self):
        if self.is_attached:
            return True
        widget = self._widget() if self._widget else None
        if widget is None:
            self.last_error = "组件对象已销毁或尚未挂载"
            return False
        return self.attach(widget)

    @staticmethod
    def _screen_info(widget, x, y):
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QGuiApplication
        screen = QGuiApplication.screenAt(QPoint(round(x), round(y))) or widget.screen()
        if screen is None:
            raise DesktopHostError("无法确定组件所在屏幕")
        geometry = screen.geometry()
        return (screen.name(),
                (geometry.x(), geometry.y(), geometry.width(), geometry.height()),
                screen.devicePixelRatio())

    @property
    def native_position(self):
        try:
            if self._state is None or not self._backend.is_window(self._state.hwnd):
                return None
            rect = self._backend.get_rect(self._state.hwnd)
            return rect[0], rect[1]
        except (OSError, RuntimeError) as error:
            self.last_error = str(error)
            return None

    def _move_native(self, x, y):
        if not self.ensure_attached():
            return False
        try:
            rect = self._backend.get_rect(self._state.hwnd)
            child_x, child_y = self._backend.map_point(self._parent, round(x), round(y))
            self._backend.position(
                self._state.hwnd, child_x, child_y,
                rect[2] - rect[0], rect[3] - rect[1])
            return True
        except (OSError, RuntimeError) as error:
            self.last_error = str(error)
            return False

    def move_to(self, x, y):
        """Move using Qt logical global coordinates on matching DPI monitors."""
        widget = self._widget() if self._widget else None
        if widget is None:
            self.last_error = "组件尚未挂载"
            return False
        try:
            name, geometry, scale = self._screen_info(widget, x, y)
            monitor = self._backend.monitor_rect(name)
            if monitor is None:
                raise DesktopHostError("无法匹配 Qt 屏幕与 Windows 显示器")
            return self._move_native(*logical_to_native(x, y, geometry, monitor, scale))
        except (OSError, RuntimeError, ValueError) as error:
            self.last_error = str(error)
            return False

    def move_by_native(self, dx, dy):
        """Move by physical-pixel deltas, useful with native GetCursorPos drag."""
        point = self.native_position
        if point is None:
            self.last_error = "组件窗口已失效"
            return False
        return self._move_native(point[0] + dx, point[1] + dy)

    close = detach
