import ctypes
import ctypes.wintypes as wintypes
import os
import sys

_INSTANCE_MUTEX_NAME = "Local\\DABIAN-afk.UsageTracker"
_SHOW_EVENT_NAME = "Local\\DABIAN-afk.UsageTracker.ShowDashboard"

# Isolated data profiles must not signal or attach to the user's normal tracker.
if os.environ.get("USAGETIME_DATA_DIR"):
    import hashlib
    profile = os.path.normcase(os.path.abspath(os.environ["USAGETIME_DATA_DIR"]))
    suffix = "." + hashlib.sha256(profile.encode("utf-8")).hexdigest()[:16]
    _INSTANCE_MUTEX_NAME += suffix
    _SHOW_EVENT_NAME += suffix


def _kernel32():
    kernel = ctypes.windll.kernel32
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CreateEventW.argtypes = [
        ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR
    ]
    kernel.CreateEventW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.SetEvent.argtypes = [wintypes.HANDLE]
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    return kernel


def _acquire_single_instance():
    kernel = _kernel32()
    handle = kernel.CreateMutexW(None, False, _INSTANCE_MUTEX_NAME)
    if not handle:
        raise ctypes.WinError()
    if kernel.GetLastError() == 183:
        kernel.CloseHandle(handle)
        return None
    return handle


def main():
    # Signal an existing process before importing Qt/Win32 UI dependencies.
    kernel = _kernel32()
    show_event = kernel.CreateEventW(None, False, False, _SHOW_EVENT_NAME)
    if not show_event:
        raise ctypes.WinError()
    event_already_exists = kernel.GetLastError() == 183
    instance_mutex = _acquire_single_instance()
    if instance_mutex is None:
        if event_already_exists:
            ctypes.windll.user32.AllowSetForegroundWindow(wintypes.DWORD(-1))
            kernel.SetEvent(show_event)
        else:
            ctypes.windll.user32.MessageBoxW(
                None, "旧版程序已在托盘运行。请先从托盘右键退出旧版，再打开新版。",
                "屏幕时间统计", 0x40
            )
        kernel.CloseHandle(show_event)
        return 0

    try:
        import logging
        from logging.handlers import RotatingFileHandler
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication, QDialog
        from storage import DB_PATH, init_db, is_first_run
        log_path = os.path.join(os.path.dirname(DB_PATH), "usagetime.log")
        handler = RotatingFileHandler(
            log_path, maxBytes=1024 * 1024, backupCount=2, encoding="utf-8"
        )
        logging.basicConfig(
            level=logging.INFO, handlers=[handler],
            format="%(asctime)s %(levelname)s %(name)s %(message)s",
        )
        init_db()
        app = QApplication(sys.argv)
        app.setQuitOnLastWindowClosed(False)
        app.setApplicationName("UsageTime")
        from tray import TrayApp, _create_tray_icon
        app.setWindowIcon(_create_tray_icon())

        if is_first_run():
            from dashboard import _FirstRunWizard
            if _FirstRunWizard().exec() != QDialog.Accepted:
                return 0

        from monitor import WindowMonitor
        monitor = WindowMonitor(poll_interval=0.25)
        monitor.start()
        tray = TrayApp(monitor)
        tray.show()
        app.aboutToQuit.connect(monitor.stop)

        activation_timer = QTimer(app)
        activation_timer.setInterval(80)
        activation_timer.timeout.connect(
            lambda: tray._show_dashboard()
            if kernel.WaitForSingleObject(show_event, 0) == 0 else None
        )
        activation_timer.start()
        if "--background" not in sys.argv:
            QTimer.singleShot(0, tray._show_dashboard)
        return app.exec()
    except Exception as exc:
        import logging
        logging.exception("Application startup failed")
        ctypes.windll.user32.MessageBoxW(
            None, f"程序未能启动：{exc}\n请查看数据目录中的 usagetime.log。",
            "屏幕时间统计", 0x10
        )
        return 1
    finally:
        kernel.CloseHandle(instance_mutex)
        kernel.CloseHandle(show_event)


if __name__ == "__main__":
    sys.exit(main())
