import ctypes
import ctypes.wintypes as wintypes
import logging
import threading
import time
from datetime import datetime

import psutil
import win32gui
import win32process

from storage import (
    canonical_app_name, clear_all_data, get_app_rules, get_ignored_apps,
    get_setting, record_fragments_batch,
)

log = logging.getLogger(__name__)


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


def _get_idle_seconds():
    lii = LASTINPUTINFO()
    lii.cbSize = ctypes.sizeof(lii)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
        return 0.0
    ctypes.windll.kernel32.GetTickCount.restype = wintypes.DWORD
    return _idle_seconds_from_ticks(
        ctypes.windll.kernel32.GetTickCount(), lii.dwTime
    )


def _idle_seconds_from_ticks(current_tick, last_input_tick):
    return ((int(current_tick) - int(last_input_tick)) & 0xFFFFFFFF) / 1000.0


def _active_time_cutoff(now, idle_seconds, idle_threshold):
    return now - max(0.0, idle_seconds - idle_threshold)


_IGNORED = {
    "searchui.exe", "shellexperiencehost.exe", "openwith.exe",
    "textinputhost.exe", "lockapp.exe", "applicationframehost.exe",
    "searchapp.exe", "startmenuexperiencehost.exe",
    "runtimebroker.exe", "sihost.exe", "fontdrvhost.exe",
    "dwm.exe", "csrss.exe", "usagetracker.exe", "usagetime.exe",
}


class WindowMonitor:
    """One serialized owner for tracking state; failed batches stay in memory."""

    def __init__(self, poll_interval=0.25):
        self.poll_interval = poll_interval
        self._running = False
        self._paused = False
        self._thread = None
        self._wake = threading.Event()
        self._state_lock = threading.RLock()
        self._buffer_lock = self._state_lock
        self._buffer = []
        self._flush_interval = 5.0
        self._last_flush = time.monotonic()
        self._last_sample = None
        self._last_sample_mono = None
        self._last_hwnd = self._last_app = self._last_title = None
        self._last_exe = self._last_start = None
        self._was_idle = False
        self._window_key = None
        self._window_info = None
        self._window_resolved_at = 0.0
        self.revision = 0
        self.last_error = None

    @property
    def is_paused(self):
        return self._paused

    @property
    def idle_threshold(self):
        try:
            return max(60, min(3600, int(get_setting("idle_threshold", "300"))))
        except (ValueError, TypeError):
            return 300

    def start(self):
        with self._state_lock:
            if self._running:
                return
            self._running = True
            self._wake.clear()
            self._last_sample = self._last_sample_mono = None
            self._thread = threading.Thread(
                target=self._loop, name="UsageMonitor", daemon=True
            )
            self._thread.start()

    def _reset_active(self):
        self._last_hwnd = self._last_app = self._last_title = None
        self._last_exe = self._last_start = None

    def _settle(self):
        now = time.time()
        # A shutdown after a long sampling gap must not charge unobserved sleep.
        mono = time.monotonic()
        if self._last_sample is not None and (
            mono - self._last_sample_mono > max(5.0, self.poll_interval * 5)
            or abs((now - self._last_sample)
                   - (mono - self._last_sample_mono)) > 2.0
        ):
            self._flush_current(self._last_sample)
        else:
            self._flush_current(
                _active_time_cutoff(now, _get_idle_seconds(), self.idle_threshold)
            )
        self._reset_active()

    def stop(self):
        self._running = False
        self._wake.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join()
        with self._state_lock:
            if not self._paused:
                self._settle()
            self._reset_active()
            return self._flush_to_db()

    def pause(self):
        with self._state_lock:
            if not self._paused:
                self._settle()
                self._paused = True
                self._was_idle = False
                self.revision += 1
                self._flush_to_db()

    def resume(self):
        with self._state_lock:
            if self._paused:
                self._paused = False
                self._reset_active()
                self._last_sample = self._last_sample_mono = None
                self.revision += 1
                self._wake.set()

    def clear_data(self):
        with self._state_lock:
            # If DELETE fails, retain both the active state and pending data.
            clear_all_data()
            self._buffer.clear()
            self._reset_active()
            self._last_sample = self._last_sample_mono = None
            self._was_idle = False
            self.last_error = None
            self.revision += 1

    def checkpoint(self):
        with self._state_lock:
            if self._running and not self._paused:
                self._sample()
                self._flush_current(time.time())
            return self._flush_to_db()

    def _get_active_window_info(self):
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd or not win32gui.IsWindowVisible(hwnd):
            return None, None, None, None
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            key = (hwnd, pid)
            mono = time.monotonic()
            if key != self._window_key or mono - self._window_resolved_at > 5:
                proc = psutil.Process(pid)
                self._window_info = (proc.name().lower(), proc.exe() or "")
                self._window_key = key
                self._window_resolved_at = mono
            name, exe = self._window_info
            if name in _IGNORED:
                return None, None, None, None
            # Also exclude the source-run tracker without excluding all Python apps.
            if pid == __import__("os").getpid():
                return None, None, None, None
            name = canonical_app_name(name, get_app_rules(), exe)
            if name in get_ignored_apps():
                return None, None, None, None
            title = (win32gui.GetWindowText(hwnd)
                     if get_setting("save_window_title", "0") == "1" else "")
            return hwnd, name, title, exe
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            return None, None, None, None

    def _add_to_buffer(self, fragment):
        with self._state_lock:
            self._buffer.append(fragment)

    def _flush_to_db(self):
        with self._state_lock:
            if not self._buffer:
                return True
            batch = self._buffer[:]
            try:
                record_fragments_batch(batch)
            except Exception as exc:
                self.last_error = f"记录暂未保存，将自动重试：{exc}"
                log.exception("Persisting usage failed; retaining %d fragments", len(batch))
                return False
            del self._buffer[:len(batch)]
            self.last_error = None
            self.revision += 1
            return True

    def _flush_current(self, end_time=None):
        if self._last_app is None or self._last_start is None:
            return
        end_time = time.time() if end_time is None else end_time
        duration = end_time - self._last_start
        if duration < 0.001:
            return
        self._add_to_buffer({
            "app_name": self._last_app, "window_title": self._last_title,
            "exe_path": self._last_exe or "",
            "start_time": datetime.fromtimestamp(self._last_start).isoformat(),
            "end_time": datetime.fromtimestamp(end_time).isoformat(),
            "duration": duration, "is_idle": False,
        })
        # Consuming the interval here prevents pause/checkpoint/stop duplication.
        self._last_start = end_time

    def _sample(self, now=None, mono=None, idle_secs=None, info=None):
        now = time.time() if now is None else now
        mono = time.monotonic() if mono is None else mono
        if self._last_sample is not None:
            wall_delta = now - self._last_sample
            mono_delta = mono - self._last_sample_mono
            if (mono_delta > max(5.0, self.poll_interval * 5)
                    or wall_delta < 0 or abs(wall_delta - mono_delta) > 2.0):
                # Sleep / clock adjustment: close at the last observed instant.
                self._flush_current(self._last_sample)
                self._reset_active()
        self._last_sample, self._last_sample_mono = now, mono

        idle_secs = _get_idle_seconds() if idle_secs is None else idle_secs
        if idle_secs > self.idle_threshold:
            self._flush_current(_active_time_cutoff(
                now, idle_secs, self.idle_threshold
            ))
            self._reset_active()
            self._was_idle = True
            return

        self._was_idle = False
        hwnd, app, title, exe = self._get_active_window_info() if info is None else info
        if not hwnd or not app:
            self._flush_current(now)
            self._reset_active()
            return
        if (hwnd, app, title) != (
            self._last_hwnd, self._last_app, self._last_title
        ):
            self._flush_current(now)
            self._last_hwnd, self._last_app = hwnd, app
            self._last_title, self._last_exe = title, exe
            self._last_start = now

    def _loop(self):
        while self._running:
            try:
                with self._state_lock:
                    if not self._paused:
                        self._sample()
                    mono = time.monotonic()
                    if mono - self._last_flush >= self._flush_interval:
                        if not self._paused:
                            self._flush_current(self._last_sample)
                        self._flush_to_db()
                        self._last_flush = mono
            except Exception as exc:
                log.exception("Sampling failed")
                with self._state_lock:
                    # Never attribute the failed/unobserved interval to an old app.
                    if self._last_sample is not None:
                        self._flush_current(self._last_sample)
                    self._reset_active()
                    self.last_error = f"采样异常，将自动重试：{exc}"
            self._wake.wait(self.poll_interval)
            self._wake.clear()
