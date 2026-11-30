import logging
import operator
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, Signal


class IconLoader(QObject):
    loaded = Signal(str, object)
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="AppIcons")
        self._pending = set()

    def request(self, app_name, display_name, exe_path, size=24):
        """Load a PIL icon at physical-pixel size; the receiver owns Qt conversion.

        The legacy 24px request key and callback signature remain unchanged.
        Other sizes use distinct keys so dashboard and high-DPI widget requests
        cannot suppress or overwrite one another.
        """
        if isinstance(size, bool):
            raise TypeError('Icon size must be an integer number of physical pixels')
        size = operator.index(size)
        if size <= 0:
            raise ValueError('Icon size must be positive')
        key = f"{app_name}|{exe_path}"
        if size != 24:
            key += f"|size={size}"
        if key in self._pending:
            return key
        self._pending.add(key)
        if size == 24:
            # Preserve the original submission shape for existing callers/mocks.
            future = self._pool.submit(self._load, app_name, display_name, exe_path)
        else:
            future = self._pool.submit(self._load, app_name, display_name, exe_path, size)
        future.add_done_callback(lambda f: self._complete(key, f))
        return key

    @staticmethod
    def _load(app_name, display_name, exe_path, size=24):
        import pythoncom
        pythoncom.CoInitialize()
        try:
            from icons import get_icon
            return get_icon(app_name, display_name, size=size, exe_path=exe_path)
        finally:
            pythoncom.CoUninitialize()

    def _complete(self, key, future):
        if future.cancelled():
            # Cancellation is normal during shutdown, and must not poison a key.
            self._pending.discard(key)
            return
        try:
            image = future.result()
        except Exception:
            self._pending.discard(key)
            logging.getLogger(__name__).exception("Loading app icon failed")
            self.failed.emit(key)
            return
        if image is None:
            self._pending.discard(key)
            logging.getLogger(__name__).warning("Loading app icon returned no image")
            self.failed.emit(key)
            return
        try:
            self.loaded.emit(key, image)
        except Exception:
            self._pending.discard(key)
            logging.getLogger(__name__).exception("Delivering app icon failed")
            self.failed.emit(key)

    def acknowledge(self, key):
        self._pending.discard(key)

    def shutdown(self):
        self._pool.shutdown(wait=True, cancel_futures=True)
