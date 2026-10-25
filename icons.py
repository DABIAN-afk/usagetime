import ctypes
import ctypes.wintypes as wintypes
import struct
import win32gui
from PIL import Image, ImageDraw, ImageFont
import os
import glob as globmod
import threading
import uuid

# ── Windows API ───────────────────────────────────────────────
SHGFI_ICON = 0x00000100
SHGFI_SYSICONINDEX = 0x00004000
SHIL_EXTRALARGE = 0x2
SHIL_LARGE = 0x0

shell32 = ctypes.windll.shell32
comctl32 = ctypes.windll.comctl32

_IID_IImageList = uuid.UUID('46EB5926-582E-4017-9FDF-E8998DAA0950').bytes_le


class SHFILEINFO(ctypes.Structure):
    _fields_ = [
        ("hIcon", wintypes.HICON),
        ("iIcon", ctypes.c_int),
        ("dwAttributes", ctypes.c_uint),
        ("szDisplayName", ctypes.c_wchar * 260),
        ("szTypeName", ctypes.c_wchar * 80),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", ctypes.c_uint32),
        ("biWidth", ctypes.c_int32),
        ("biHeight", ctypes.c_int32),
        ("biPlanes", ctypes.c_uint16),
        ("biBitCount", ctypes.c_uint16),
        ("biCompression", ctypes.c_uint32),
        ("biSizeImage", ctypes.c_uint32),
        ("biXPelsPerMeter", ctypes.c_int32),
        ("biYPelsPerMeter", ctypes.c_int32),
        ("biClrUsed", ctypes.c_uint32),
        ("biClrImportant", ctypes.c_uint32),
    ]

# ── Cache ─────────────────────────────────────────────────────
_cache = {}
_exe_path_cache = {}
_shortcut_lock = threading.Lock()
_shortcut_cache = None  # {exe_name_lower: {display_name, icon_path, icon_index}}

_GENERIC_SHORTCUT_TARGETS = {
    "cmd.exe", "explorer.exe", "java.exe", "javaw.exe",
    "powershell.exe", "pwsh.exe", "python.exe", "pythonw.exe",
    "rundll32.exe", "wscript.exe",
}


def _scan_shortcuts_impl():
    """扫描桌面和开始菜单的快捷方式，建立 exe → 名称/图标映射。"""
    global _shortcut_cache
    if _shortcut_cache is not None:
        return _shortcut_cache

    _shortcut_cache = {}
    try:
        import win32com.client
        shell = win32com.client.Dispatch("WScript.Shell")
    except Exception:
        return _shortcut_cache

    # 扫描目录
    dirs_to_scan = []
    for env_var in ("USERPROFILE", "PUBLIC", "APPDATA", "PROGRAMDATA"):
        base = os.environ.get(env_var)
        if not base:
            continue
        if env_var == "USERPROFILE":
            dirs_to_scan.append(os.path.join(base, "Desktop"))
        elif env_var == "PUBLIC":
            dirs_to_scan.append(os.path.join(base, "Desktop"))
        elif env_var == "APPDATA":
            dirs_to_scan.append(os.path.join(base, r"Microsoft\Windows\Start Menu\Programs"))
        elif env_var == "PROGRAMDATA":
            dirs_to_scan.append(os.path.join(base, r"Microsoft\Windows\Start Menu\Programs"))

    lnk_files = []
    for d in dirs_to_scan:
        if os.path.isdir(d):
            for root, _dirs, files in os.walk(d):
                for f in files:
                    if f.lower().endswith(".lnk"):
                        lnk_files.append(os.path.join(root, f))

    for lnk_path in lnk_files:
        try:
            sc = shell.CreateShortCut(lnk_path)
            target = sc.TargetPath
            if not target:
                continue
            exe_name = os.path.basename(target).lower()
            if exe_name in _GENERIC_SHORTCUT_TARGETS:
                continue
            # 显示名 = 快捷方式文件名（去掉 .lnk）
            display_name = os.path.splitext(os.path.basename(lnk_path))[0]
            icon_path = sc.IconLocation
            icon_idx = 0
            if icon_path:
                parts = icon_path.rsplit(",", 1)
                if len(parts) == 2:
                    icon_path = parts[0].strip()
                    try:
                        icon_idx = int(parts[1].strip())
                    except ValueError:
                        icon_idx = 0

            entry = {
                "display_name": display_name,
                "icon_path": icon_path if icon_path and os.path.exists(icon_path) else target,
                "icon_index": icon_idx,
            }
            # 不覆盖已有的（优先桌面 > 开始菜单）
            if exe_name not in _shortcut_cache:
                _shortcut_cache[exe_name] = entry
        except Exception:
            continue

    return _shortcut_cache


def _scan_shortcuts():
    with _shortcut_lock:
        return _scan_shortcuts_impl()


def get_shortcut_info(exe_name):
    """根据 exe 名称获取快捷方式中的显示名和图标路径。"""
    shortcuts = _scan_shortcuts()
    return shortcuts.get(exe_name.lower())

_FALLBACK_COLORS = {
    "Chrome": "#4285F4", "Edge": "#0078D7", "Firefox": "#FF7139",
    "微信": "#07C160", "QQ": "#12B7F5", "钉钉": "#0089FF",
    "Slack": "#4A154B", "Telegram": "#0088CC", "飞书": "#3370FF",
    "VS Code": "#007ACC", "Python": "#3776AB", "终端": "#0C0C0C",
    "Spotify": "#1DB954", "Steam": "#1B2838", "UU远程": "#FF6600",
    "文件资源管理器": "#FFB900", "记事本": "#6B5B95",
}


def _bind_native():
    user, gdi = ctypes.windll.user32, ctypes.windll.gdi32
    shell32.SHGetFileInfoW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(SHFILEINFO),
        wintypes.UINT, wintypes.UINT,
    ]
    shell32.SHGetFileInfoW.restype = ctypes.c_size_t
    shell32.SHGetImageList.argtypes = [
        ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
    ]
    shell32.SHGetImageList.restype = ctypes.c_long
    user.GetDC.argtypes = [wintypes.HWND]
    user.GetDC.restype = wintypes.HDC
    user.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user.DestroyIcon.argtypes = [wintypes.HICON]
    user.DrawIconEx.argtypes = [
        wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.HICON,
        ctypes.c_int, ctypes.c_int, wintypes.UINT, wintypes.HBRUSH, wintypes.UINT,
    ]
    gdi.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi.CreateCompatibleDC.restype = wintypes.HDC
    gdi.CreateDIBSection.argtypes = [
        wintypes.HDC, ctypes.POINTER(BITMAPINFOHEADER), wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
    ]
    gdi.CreateDIBSection.restype = wintypes.HBITMAP
    gdi.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi.SelectObject.restype = wintypes.HGDIOBJ
    gdi.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi.DeleteDC.argtypes = [wintypes.HDC]
    return user, gdi


def _image_from_hicon(hicon, size):
    user, gdi = _bind_native()
    screen = user.GetDC(None)
    dc = bitmap = old = None
    try:
        if not screen:
            return None
        dc = gdi.CreateCompatibleDC(screen)
        header = BITMAPINFOHEADER()
        header.biSize = ctypes.sizeof(header)
        header.biWidth, header.biHeight = size, -size
        header.biPlanes, header.biBitCount = 1, 32
        bits = ctypes.c_void_p()
        bitmap = gdi.CreateDIBSection(
            screen, ctypes.byref(header), 0, ctypes.byref(bits), None, 0
        )
        if not dc or not bitmap or not bits:
            return None
        old = gdi.SelectObject(dc, bitmap)
        ctypes.memset(bits, 0, size * size * 4)
        if not user.DrawIconEx(dc, 0, 0, hicon, size, size, 0, None, 3):
            return None
        raw = ctypes.string_at(bits, size * size * 4)
        image = Image.frombytes("RGBA", (size, size), raw, "raw", "BGRA")
        if not any(raw[3::4]):
            # Legacy icons carry alpha in their AND mask, including black pixels.
            ctypes.memset(bits, 255, size * size * 4)
            user.DrawIconEx(dc, 0, 0, hicon, size, size, 0, None, 1)
            mask = ctypes.string_at(bits, size * size * 4)
            alpha = bytes(0 if mask[i] else 255 for i in range(0, len(mask), 4))
            image.putalpha(Image.frombytes("L", (size, size), alpha))
        return image
    finally:
        if old and dc:
            gdi.SelectObject(dc, old)
        if bitmap:
            gdi.DeleteObject(bitmap)
        if dc:
            gdi.DeleteDC(dc)
        if screen:
            user.ReleaseDC(None, screen)


def _extract_icon_iimagelist(exe_path, size=32):
    exe_path = os.path.normpath(exe_path)
    user, _ = _bind_native()
    sfi = SHFILEINFO()
    image_list = ctypes.c_void_p()
    hicon = wintypes.HICON()
    release = None
    try:
        # SYSICONINDEX alone does not allocate an extra icon handle.
        if not shell32.SHGetFileInfoW(
            exe_path, 0, ctypes.byref(sfi), ctypes.sizeof(sfi), SHGFI_SYSICONINDEX
        ):
            return None
        iid = ctypes.create_string_buffer(_IID_IImageList)
        if shell32.SHGetImageList(
            SHIL_EXTRALARGE, iid, ctypes.byref(image_list)
        ) != 0 or not image_list:
            return None
        vtable = ctypes.cast(
            image_list, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
        ).contents
        release = ctypes.WINFUNCTYPE(
            ctypes.c_ulong, ctypes.c_void_p
        )(vtable[2])
        get_icon = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p, ctypes.c_int, wintypes.UINT,
            ctypes.POINTER(wintypes.HICON),
        )(vtable[10])
        if get_icon(image_list, sfi.iIcon, 1, ctypes.byref(hicon)) != 0 or not hicon:
            return None
        return _image_from_hicon(hicon, size)
    except (OSError, ValueError):
        return None
    finally:
        if hicon:
            user.DestroyIcon(hicon)
        if release:
            release(image_list)


def _extract_icon_legacy(exe_path, size=28):
    exe_path = os.path.normpath(exe_path)
    user, _ = _bind_native()
    sfi = SHFILEINFO()
    try:
        shell32.SHGetFileInfoW(
            exe_path, 0, ctypes.byref(sfi), ctypes.sizeof(sfi), SHGFI_ICON
        )
        return _image_from_hicon(sfi.hIcon, size) if sfi.hIcon else None
    except (OSError, ValueError):
        return None
    finally:
        if sfi.hIcon:
            user.DestroyIcon(sfi.hIcon)


def _extract_icon(exe_path, size=28):
    """Extract icon: try IImageList first (high-res), fallback to legacy."""
    img = _extract_icon_iimagelist(exe_path, size)
    if img:
        return img
    return _extract_icon_legacy(exe_path, size)


def _find_exe_path(app_name):
    """Find exe path from running processes, including aliased names. Cached."""
    app_lower = app_name.lower()
    if app_lower in _exe_path_cache:
        cached_path = _exe_path_cache[app_lower]
        if cached_path and os.path.exists(cached_path):
            return cached_path
        del _exe_path_cache[app_lower]

    import psutil
    from storage import canonical_app_name, get_app_rules

    rules = get_app_rules()

    # 收集所有同类进程名
    aliases = {app_lower}
    for child, parent in rules.items():
        if canonical_app_name(child, rules) == app_lower:
            aliases.add(child)

    result = None
    for proc in psutil.process_iter(['name', 'exe']):
        try:
            if proc.info['name'] and proc.info['name'].lower() in aliases:
                result = proc.info['exe']
                break
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    _exe_path_cache[app_lower] = result
    return result


def _make_fallback_icon(display_name, size=28):
    """Create a colored circle with first letter as fallback."""
    color = "#64748B"
    for key, c in _FALLBACK_COLORS.items():
        if key in display_name:
            color = c
            break

    img = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    pad = 2
    draw.ellipse([pad, pad, size - pad, size - pad], fill=color)

    letter = (display_name[0] if display_name else "?").upper()
    try:
        for font_name in ["msyh.ttc", "msyhbd.ttc", "arial.ttf", "segoeui.ttf"]:
            try:
                font = ImageFont.truetype(font_name, size // 2)
                break
            except (IOError, OSError):
                continue
        else:
            font = ImageFont.load_default()

        bbox = draw.textbbox((0, 0), letter, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        x = (size - tw) // 2
        y = (size - th) // 2 - 1
        draw.text((x, y), letter, fill="white", font=font)
    except Exception:
        pass

    return img


def get_icon(app_name, display_name="", size=28, exe_path=""):
    """Get app icon, preferring the executable path recorded while in use."""
    normalized_path = os.path.normcase(exe_path) if exe_path else ""
    cache_key = f"{app_name}_{normalized_path}_{size}"
    if cache_key in _cache:
        return _cache[cache_key]

    # A canonical executable path is the most reliable source.
    is_canonical_path = (
        exe_path and
        os.path.basename(exe_path).lower() == app_name.lower()
    )
    if is_canonical_path and os.path.exists(exe_path):
        img = _extract_icon(exe_path, size)
        if img:
            _cache[cache_key] = img
            return img

    # An exact shortcut is preferable to a helper process in a merged app.
    sc_info = get_shortcut_info(app_name)
    if sc_info:
        icon_path = sc_info["icon_path"]
        if icon_path and os.path.exists(icon_path):
            img = _extract_icon(icon_path, size)
            if img:
                _cache[cache_key] = img
                return img

    # If only a helper executable was recorded, its icon is still better than
    # a generic fallback when no canonical shortcut exists.
    if exe_path and os.path.exists(exe_path):
        img = _extract_icon(exe_path, size)
        if img:
            _cache[cache_key] = img
            return img

    # Try running process
    exe_path = _find_exe_path(app_name)
    if exe_path:
        img = _extract_icon(exe_path, size)
        if img:
            _cache[cache_key] = img
            return img

    # Try system path directly
    sys_paths = [
        os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), app_name),
        os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", app_name),
    ]
    for path in sys_paths:
        if os.path.exists(path):
            img = _extract_icon(path, size)
            if img:
                _cache[cache_key] = img
                return img

    # Fallback
    img = _make_fallback_icon(display_name or app_name, size)
    _cache[cache_key] = img
    return img
