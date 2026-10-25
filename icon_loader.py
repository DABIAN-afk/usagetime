import logging
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, Signal


class IconLoader(QObject):
    loaded = Signal(str, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="AppIcons")
        self._pending = set()

    def request(self, app_name, display_name, exe_path):
        key = f"{app_name}|{exe_path}"
        if key in self._pending:
            return key
        self._pending.add(key)
        future = self._pool.submit(
            self._load, app_name, display_name, exe_path
        )
        future.add_done_callback(lambda f: self._complete(key, f))
        return key

    @staticmethod
    def _load(app_name, display_name, exe_path):
        import pythoncom
        pythoncom.CoInitialize()
        try:
            from icons import get_icon
            return get_icon(app_name, display_name, size=24, exe_path=exe_path)
        finally:
            pythoncom.CoUninitialize()

    def _complete(self, key, future):
        if future.cancelled():
            return
        try:
            self.loaded.emit(key, future.result())
        except Exception:
            logging.getLogger(__name__).exception("Loading app icon failed")

    def acknowledge(self, key):
        self._pending.discard(key)

    def shutdown(self):
        self._pool.shutdown(wait=True, cancel_futures=True)
