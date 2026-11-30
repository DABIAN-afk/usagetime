"""Memory-only wallpaper sampling for a translucent desktop widget.

Only wallpaper files and read-only Windows wallpaper/display APIs are used.
There is no screen capture, wallpaper mutation, file export, or background timer.
Do not persist WallpaperState paths or its images in logs/public source artifacts.
"""

from collections import OrderedDict
from dataclasses import dataclass
import ctypes
import math
import os
import sys
import uuid

from PIL import Image, ImageFilter, ImageOps
from PySide6.QtCore import QRect
from PySide6.QtGui import QGuiApplication, QImage


MODES = ("center", "tile", "stretch", "fit", "fill", "span")


@dataclass(frozen=True)
class WallpaperMonitor:
    device: str
    rect: tuple  # Native physical (x, y, width, height), including negative origins.
    path: str = ""


@dataclass(frozen=True)
class WallpaperState:
    path: str = ""
    mode: str = "fill"
    monitors: tuple = ()
    background: tuple = (244, 246, 249)
    backend: str = "unavailable"


class _Rect(ctypes.Structure):
    _fields_ = [(name, ctypes.c_long) for name in ("left", "top", "right", "bottom")]


def _rect_tuple(rect):
    return (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)


def _native_monitors(user32):
    from ctypes import wintypes

    class MonitorInfo(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("monitor", _Rect),
                    ("work", _Rect), ("flags", wintypes.DWORD),
                    ("device", wintypes.WCHAR * 32)]

    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HANDLE,
                                      wintypes.HDC, ctypes.POINTER(_Rect), wintypes.LPARAM)
    get_info = user32.GetMonitorInfoW
    get_info.argtypes = [wintypes.HANDLE, ctypes.POINTER(MonitorInfo)]
    get_info.restype = wintypes.BOOL
    monitors = []

    def receive(handle, _dc, _rect, _data):
        info = MonitorInfo()
        info.cbSize = ctypes.sizeof(info)
        if get_info(handle, ctypes.byref(info)):
            monitors.append(WallpaperMonitor(str(info.device), _rect_tuple(info.monitor)))
        return True

    callback = callback_type(receive)
    enum = user32.EnumDisplayMonitors
    enum.argtypes = [wintypes.HDC, ctypes.POINTER(_Rect), callback_type, wintypes.LPARAM]
    enum.restype = wintypes.BOOL
    enum(None, None, callback, 0)
    return tuple(monitors)


def _read_windows_spi():
    """SPI supplies one path; registry values describe the legacy global style."""
    import winreg
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    spi = user32.SystemParametersInfoW
    spi.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT]
    spi.restype = wintypes.BOOL
    path = ctypes.create_unicode_buffer(32768)
    found = bool(spi(0x0073, len(path), path, 0))  # SPI_GETDESKWALLPAPER only.
    registry = {}
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop",
                            0, winreg.KEY_READ) as key:
            for name in ("WallpaperStyle", "TileWallpaper", "WallPaper"):
                try:
                    registry[name] = str(winreg.QueryValueEx(key, name)[0])
                except OSError:
                    pass
    except OSError:
        pass
    mode = {"0": "center", "2": "stretch", "6": "fit", "10": "fill",
            "22": "span"}.get(registry.get("WallpaperStyle"), "fill")
    if registry.get("TileWallpaper") == "1":
        mode = "tile"
    get_color = user32.GetSysColor
    get_color.argtypes = [ctypes.c_int]
    get_color.restype = wintypes.DWORD
    color = int(get_color(1))
    rgb = (color & 255, (color >> 8) & 255, (color >> 16) & 255)
    filename = path.value if found else registry.get("WallPaper", "")
    monitors = tuple(WallpaperMonitor(m.device, m.rect, filename)
                     for m in _native_monitors(user32))
    return WallpaperState(filename, mode, monitors, rgb, "spi")


def _read_windows_com(native_monitors):
    """Read Windows 8+ IDesktopWallpaper; every invoked interface method is a getter."""
    from ctypes import wintypes

    class Guid(ctypes.Structure):
        _fields_ = [("data1", ctypes.c_uint32), ("data2", ctypes.c_uint16),
                    ("data3", ctypes.c_uint16), ("data4", ctypes.c_ubyte * 8)]

    ole = ctypes.WinDLL("ole32")
    ole.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    ole.CoInitializeEx.restype = ctypes.c_long
    ole.CoCreateInstance.argtypes = [ctypes.POINTER(Guid), ctypes.c_void_p,
                                    wintypes.DWORD, ctypes.POINTER(Guid),
                                    ctypes.POINTER(ctypes.c_void_p)]
    ole.CoCreateInstance.restype = ctypes.c_long
    ole.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    ole.CoTaskMemFree.restype = None
    ole.CoUninitialize.argtypes = []
    ole.CoUninitialize.restype = None
    initialized = int(ole.CoInitializeEx(None, 2))
    # RPC_E_CHANGED_MODE means COM was already initialized in another mode.
    if initialized < 0 and initialized != -2147417850:
        return None
    pointer = ctypes.c_void_p()

    def call(slot, argtypes, *args):
        vtable = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        function = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)(vtable[slot])
        return int(function(pointer, *args))

    def string_getter(slot, argtypes, *args):
        result = ctypes.c_void_p()
        status = call(slot, (*argtypes, ctypes.POINTER(ctypes.c_void_p)),
                      *args, ctypes.byref(result))
        try:
            return ctypes.wstring_at(result.value) if status >= 0 and result.value else ""
        finally:
            if result.value:
                ole.CoTaskMemFree(result)

    try:
        clsid = Guid.from_buffer_copy(uuid.UUID("C2CF3110-460E-4FC1-B9D0-8A1C0C9CC4BD").bytes_le)
        iid = Guid.from_buffer_copy(uuid.UUID("B92B56A9-8B55-4E14-9A89-0199BBB6F93B").bytes_le)
        status = int(ole.CoCreateInstance(ctypes.byref(clsid), None, 0x17,
                                         ctypes.byref(iid), ctypes.byref(pointer)))
        if status < 0 or not pointer.value:
            return None
        position = ctypes.c_int(4)
        call(11, (ctypes.POINTER(ctypes.c_int),), ctypes.byref(position))  # GetPosition.
        color = wintypes.DWORD(0xF9F6F4)
        call(9, (ctypes.POINTER(wintypes.DWORD),), ctypes.byref(color))  # GetBackgroundColor.
        count = wintypes.UINT()
        if call(6, (ctypes.POINTER(wintypes.UINT),), ctypes.byref(count)) < 0:
            return None
        monitors = []
        for index in range(min(count.value, 64)):
            identifier = string_getter(5, (wintypes.UINT,), index)  # GetMonitorDevicePathAt.
            rect = _Rect()
            if not identifier or call(7, (wintypes.LPCWSTR, ctypes.POINTER(_Rect)),
                                      identifier, ctypes.byref(rect)) < 0:
                continue
            rectangle = _rect_tuple(rect)
            if rectangle[2] <= 0 or rectangle[3] <= 0:
                continue
            filename = string_getter(4, (wintypes.LPCWSTR,), identifier)  # GetWallpaper.
            device = next((m.device for m in native_monitors if m.rect == rectangle), identifier)
            monitors.append(WallpaperMonitor(device, rectangle, filename))
        filename = string_getter(4, (wintypes.LPCWSTR,), None)
        rgb = (color.value & 255, (color.value >> 8) & 255, (color.value >> 16) & 255)
        mode = MODES[position.value] if 0 <= position.value < len(MODES) else "fill"
        return WallpaperState(filename, mode, tuple(monitors), rgb, "idesktopwallpaper")
    finally:
        if pointer.value:
            call(2, ())  # IUnknown::Release; never a wallpaper setter.
        if initialized >= 0:
            ole.CoUninitialize()


def read_wallpaper_state():
    """Read current image/style; no screenshot, settings write, or wallpaper export.

    COM supplies per-monitor paths and physical rectangles. SPI only has one
    global path, so it cannot reconstruct distinct monitor images on its own.
    Video/live/lock-screen wallpapers, HDR color management, and exact shell
    crop policies are outside this file-based approximation. Span uses a cover
    projection over the physical virtual-screen union; tile uses that union's
    origin. Call refresh after slideshow/theme/display changes.
    """
    if sys.platform != "win32":
        return WallpaperState()
    try:
        fallback = _read_windows_spi()
    except (AttributeError, OSError, ValueError):
        fallback = WallpaperState()
    try:
        state = _read_windows_com(fallback.monitors)
    except (AttributeError, OSError, ValueError, TypeError):
        state = None
    if state is None:
        return fallback
    return WallpaperState(state.path or fallback.path, state.mode,
                          state.monitors or fallback.monitors,
                          state.background, state.backend)


def _union(monitors):
    left = min(m.rect[0] for m in monitors)
    top = min(m.rect[1] for m in monitors)
    right = max(m.rect[0] + m.rect[2] for m in monitors)
    bottom = max(m.rect[1] + m.rect[3] for m in monitors)
    return left, top, right - left, bottom - top


def _tile(image, original_size, size, scale, phase):
    width, height = size
    tw, th = (max(1, round(dimension * scale)) for dimension in original_size)
    px, py = round(phase[0] * scale) % tw, round(phase[1] * scale) % th
    if tw <= width * 2 and th <= height * 2 and tw * th <= 4_000_000:
        tile = image.resize((tw, th), Image.Resampling.LANCZOS)
        pattern = Image.new("RGB", (width + tw, height + th))
        pattern.paste(tile, (0, 0))
        filled = tw
        while filled < pattern.width:
            amount = min(filled, pattern.width - filled)
            pattern.paste(pattern.crop((0, 0, amount, th)), (filled, 0))
            filled += amount
        filled = th
        while filled < pattern.height:
            amount = min(filled, pattern.height - filled)
            pattern.paste(pattern.crop((0, 0, pattern.width, amount)), (0, filled))
            filled += amount
        return pattern.crop((px, py, px + width, py + height))
    # Oversized tiles are sampled in visible fragments rather than allocating
    # the wallpaper's full original dimensions at monitor resolution.
    canvas = Image.new("RGB", size)
    for y in range(-py, height, th):
        for x in range(-px, width, tw):
            left, top, right, bottom = max(0, x), max(0, y), min(width, x + tw), min(height, y + th)
            box = ((left - x) / tw * image.width, (top - y) / th * image.height,
                   (right - x) / tw * image.width, (bottom - y) / th * image.height)
            piece = image.transform((right - left, bottom - top), Image.Transform.EXTENT,
                                    box, Image.Resampling.BICUBIC)
            canvas.paste(piece, (left, top))
    return canvas


class WallpaperCache:
    """Bounded, in-memory wallpaper projections. Owns no timer or Qt effects.

    API: refresh()->bool; image_for(global QRect, QScreen, dpr=None)->QImage|None.
    image_for uses Qt global logical coordinates and returns physical pixels
    tagged with dpr. blur_radius is expressed in native wallpaper pixels.
    The caller paints white tint/highlights/rounded clipping.
    Test injection points never require a QApplication or a real wallpaper read.
    """

    def __init__(self, blur_radius=24, max_dimension=2048, *, state_reader=None,
                 screens_provider=None):
        self.blur_radius = max(0.0, float(blur_radius))
        self.max_dimension = max(32, int(max_dimension))
        self._reader = state_reader or read_wallpaper_state
        self._screens_provider = screens_provider
        self._state = WallpaperState()
        self._signature = None
        self._sources = {}
        self._projections = OrderedDict()
        self.available = False
        self.backend = "unavailable"
        self.last_error = None

    def refresh(self):
        """Return whether image/style metadata changed; decode only on change."""
        try:
            state = self._reader()
            if not isinstance(state, WallpaperState):
                raise TypeError("Unexpected wallpaper metadata")
            paths = {p for p in (state.path, *(m.path for m in state.monitors)) if p}
            files = []
            for path in sorted(paths):
                try:
                    stat = os.stat(path)
                    files.append((path, stat.st_mtime_ns, stat.st_size))
                except OSError:
                    files.append((path, None, None))
            signature = (state, tuple(files))
            changed = signature != self._signature
            if not changed and self.available:
                return False
            self._state, self._signature = state, signature
            self._sources.clear()
            self._projections.clear()
            self.backend = state.backend
            for path in paths:
                try:
                    with Image.open(path) as opened:
                        original_size = opened.size
                        try:
                            orientation = opened.getexif().get(274, 1)
                        except (AttributeError, OSError, ValueError):
                            orientation = 1
                        if orientation in (5, 6, 7, 8):
                            original_size = original_size[::-1]
                        opened.draft("RGB", (self.max_dimension * 2, self.max_dimension * 2))
                        transposed = ImageOps.exif_transpose(opened)
                        if "A" in transposed.getbands() or "transparency" in transposed.info:
                            rgba = transposed.convert("RGBA")
                            backing = Image.new("RGBA", rgba.size, (*state.background[:3], 255))
                            backing.alpha_composite(rgba)
                            image = backing.convert("RGB")
                        else:
                            image = transposed.convert("RGB")
                        image.thumbnail((self.max_dimension * 2, self.max_dimension * 2),
                                        Image.Resampling.LANCZOS)
                        self._sources[path] = (image, original_size)
                except (OSError, ValueError, Image.DecompressionBombError):
                    pass
            self.available = bool(self._sources)
            self.last_error = None if self.available else "Wallpaper image unavailable"
            return changed
        except (OSError, ValueError, TypeError, RuntimeError):
            self._sources.clear()
            self._projections.clear()
            self.available = False
            self.backend = "unavailable"
            self._signature = None
            self.last_error = "Wallpaper metadata unavailable"
            return False

    def _screens(self, supplied):
        if self._screens_provider is not None:
            screens = list(self._screens_provider())
        elif QGuiApplication.instance() is not None:
            screens = list(QGuiApplication.screens())
        else:
            screens = []
        if supplied not in screens:
            screens.append(supplied)
        return screens

    def _monitor(self, screen):
        monitors = [m for m in self._state.monitors if m.rect[2] > 0 and m.rect[3] > 0]
        name = screen.name().casefold()
        for monitor in monitors:
            if monitor.device.casefold() == name:
                return monitor
        geometry = screen.geometry()
        if monitors:
            return min(monitors, key=lambda m: abs(m.rect[0] - geometry.x())
                       + abs(m.rect[1] - geometry.y()))
        ratio = float(screen.devicePixelRatio())
        return WallpaperMonitor(screen.name(),
                                (round(geometry.x() * ratio), round(geometry.y() * ratio),
                                 round(geometry.width() * ratio), round(geometry.height() * ratio)),
                                self._state.path)

    def _projection(self, monitor):
        monitors = tuple(m for m in self._state.monitors if m.rect[2] > 0 and m.rect[3] > 0)
        virtual = _union(monitors) if monitors else monitor.rect
        mode = self._state.mode if self._state.mode in MODES else "fill"
        rectangle = virtual if mode == "span" else monitor.rect
        path = (self._state.path or monitor.path) if mode == "span" else (monitor.path or self._state.path)
        source = self._sources.get(path)
        if source is None:
            return None
        key = (path, mode, rectangle, virtual, self.blur_radius, self.max_dimension)
        if key in self._projections:
            self._projections.move_to_end(key)
            return self._projections[key], rectangle
        left, top, width, height = rectangle
        scale = min(1.0, self.max_dimension / max(width, height),
                    math.sqrt(4_000_000 / (width * height)))
        size = (max(1, round(width * scale)), max(1, round(height * scale)))
        image, original_size = source
        background = tuple(self._state.background[:3])
        if mode in ("fill", "span"):
            projection = ImageOps.fit(image, size, method=Image.Resampling.LANCZOS)
        elif mode == "stretch":
            projection = image.resize(size, Image.Resampling.LANCZOS)
        elif mode == "fit":
            projection = Image.new("RGB", size, background)
            fitted = ImageOps.contain(image, size, method=Image.Resampling.LANCZOS)
            projection.paste(fitted, ((size[0] - fitted.width) // 2,
                                      (size[1] - fitted.height) // 2))
        elif mode == "center":
            x, y = (width - original_size[0]) / 2, (height - original_size[1]) / 2
            sx, sy = image.width / original_size[0], image.height / original_size[1]
            projection = image.transform(size, Image.Transform.EXTENT,
                                         (-x * sx, -y * sy, (width - x) * sx, (height - y) * sy),
                                         Image.Resampling.BICUBIC, fillcolor=background)
        else:
            phase = ((left - virtual[0]) % original_size[0],
                     (top - virtual[1]) % original_size[1])
            projection = _tile(image, original_size, size, scale, phase)
        radius = self.blur_radius * scale
        if radius:
            projection = projection.filter(ImageFilter.GaussianBlur(radius))
        self._projections[key] = projection
        # No perpetual cache growth after hot-plugging/moving between monitors.
        while len(self._projections) > 16:
            self._projections.popitem(last=False)
        return projection, rectangle

    def image_for(self, global_rect, screen, dpr=None):
        """Sample wallpaper only; None asks the caller for its light fallback."""
        rectangle = QRect(global_rect)
        ratio = float(screen.devicePixelRatio() if dpr is None else dpr)
        if (not self.available or rectangle.isEmpty() or not math.isfinite(ratio)
                or ratio <= 0):
            return None
        width, height = round(rectangle.width() * ratio), round(rectangle.height() * ratio)
        if width <= 0 or height <= 0 or width * height > 16_000_000:
            self.last_error = "Wallpaper sample exceeds memory limit"
            return None
        output = Image.new("RGBA", (width, height), (*self._state.background[:3], 255))
        painted = False
        for target in self._screens(screen):
            geometry = target.geometry()
            overlap = rectangle.intersected(geometry)
            if overlap.isEmpty():
                continue
            monitor = self._monitor(target)
            projected = self._projection(monitor)
            if projected is None:
                continue
            image, native_canvas = projected
            mx, my, mw, mh = monitor.rect
            nx, ny, nw, nh = native_canvas
            native_left = mx + (overlap.x() - geometry.x()) / geometry.width() * mw
            native_top = my + (overlap.y() - geometry.y()) / geometry.height() * mh
            native_right = native_left + overlap.width() / geometry.width() * mw
            native_bottom = native_top + overlap.height() / geometry.height() * mh
            box = ((native_left - nx) / nw * image.width,
                   (native_top - ny) / nh * image.height,
                   (native_right - nx) / nw * image.width,
                   (native_bottom - ny) / nh * image.height)
            x = round((overlap.x() - rectangle.x()) * ratio)
            y = round((overlap.y() - rectangle.y()) * ratio)
            right = round((overlap.x() - rectangle.x() + overlap.width()) * ratio)
            bottom = round((overlap.y() - rectangle.y() + overlap.height()) * ratio)
            if right <= x or bottom <= y:
                continue
            piece = image.transform((right - x, bottom - y), Image.Transform.EXTENT,
                                    box, Image.Resampling.BICUBIC)
            output.paste(piece, (x, y))
            painted = True
        if not painted:
            return None
        raw = output.tobytes("raw", "RGBA")
        result = QImage(raw, width, height, width * 4, QImage.Format_RGBA8888).copy()
        result.setDevicePixelRatio(ratio)
        return result
