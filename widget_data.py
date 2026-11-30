"""Read-only presentation snapshots for the desktop usage widget.

The application's existing WindowMonitor remains the sole owner of sampling,
persistence, pause and clear. This provider never starts it, checkpoints it or
projects extra usage from wall-clock time. Call from the GUI thread.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
import math
import time
from typing import Callable, Iterable, Mapping


@dataclass(frozen=True, slots=True)
class WidgetApp:
    app_name: str
    display_name: str
    exe_path: str
    total_seconds: float


@dataclass(frozen=True, slots=True)
class WidgetSnapshot:
    day: str
    total_seconds: float
    apps: tuple[WidgetApp, ...]
    paused: bool
    last_error: str | None
    revision: int
    read_error: str | None = None

    @property
    def error(self) -> str | None:
        """The most relevant message to display, without losing monitor errors."""
        return self.read_error or self.last_error


class WidgetSnapshotProvider:
    """Cache complete daily statistics, invalidating by day/revision/age.

    A successful query commits its captured date and revision. A failed query
    preserves the last complete data snapshot and stays invalidated, so the
    failed revision is retried rather than silently acknowledged. The fallback
    (at most five seconds) covers rule changes that do not update monitor.revision.
    """

    def __init__(self, monitor, *, stats_reader: Callable | None = None,
                 today: Callable | None = None, monotonic: Callable | None = None,
                 fallback_interval: float = 5.0):
        interval = float(fallback_interval)
        if not math.isfinite(interval) or not 0 < interval <= 5.0:
            raise ValueError('fallback_interval must be greater than zero and at most five seconds')
        if stats_reader is None:
            from storage import get_stats
            stats_reader = get_stats
        self.monitor = monitor
        self._stats_reader = stats_reader
        self._today = today or date.today
        self._monotonic = monotonic or time.monotonic
        self._fallback_interval = interval
        self._invalidated = True
        self._last_success: float | None = None
        self._snapshot = WidgetSnapshot(self._day(), 0.0, (), self._paused(),
                                        self._monitor_error(), -1)

    def _day(self) -> str:
        value = self._today()
        return date.fromisoformat(value.isoformat() if isinstance(value, date) else str(value)).isoformat()

    def _revision(self) -> int:
        return int(getattr(self.monitor, 'revision', 0))

    def _paused(self) -> bool:
        return bool(getattr(self.monitor, 'is_paused', False))

    def _monitor_error(self) -> str | None:
        value = getattr(self.monitor, 'last_error', None)
        return str(value) if value else None

    def invalidate(self) -> None:
        """Mark cached statistics stale without querying or changing monitor state."""
        self._invalidated = True

    def force_refresh(self) -> WidgetSnapshot:
        return self.get_snapshot(force_refresh=True)

    @staticmethod
    def _rows_snapshot(rows: Iterable[Mapping]) -> tuple[float, tuple[WidgetApp, ...]]:
        apps = []
        for row in rows:
            seconds = float(row['total_seconds'])
            if not math.isfinite(seconds) or seconds < 0:
                raise ValueError('Usage duration must be finite and nonnegative')
            app_name = str(row['app_name'])
            apps.append(WidgetApp(app_name, str(row.get('display_name') or app_name),
                                  str(row.get('exe_path') or ''), seconds))
        total = math.fsum(app.total_seconds for app in apps)
        if not math.isfinite(total):
            raise ValueError('Daily usage total must be finite')
        apps.sort(key=lambda app: app.total_seconds, reverse=True)
        return total, tuple(apps[:4])

    def _sync_live_state(self) -> WidgetSnapshot:
        paused, error = self._paused(), self._monitor_error()
        if self._snapshot.paused != paused or self._snapshot.last_error != error:
            self._snapshot = replace(self._snapshot, paused=paused, last_error=error)
        return self._snapshot

    def get_snapshot(self, force_refresh: bool = False) -> WidgetSnapshot:
        # Capture BEFORE the query: a monitor commit during a read must remain
        # visible as a revision change on the following call.
        day, revision = self._day(), self._revision()
        now = float(self._monotonic())
        expired = (self._last_success is None or now < self._last_success
                   or now - self._last_success >= self._fallback_interval)
        if (force_refresh or self._invalidated or expired
                or day != self._snapshot.day or revision != self._snapshot.revision):
            try:
                total, apps = self._rows_snapshot(self._stats_reader(day))
            except Exception as exc:
                # Never consume the failed revision/date or discard complete
                # prior data. Retry on the next presentation tick.
                self._invalidated = True
                self._snapshot = replace(self._snapshot, read_error=f'统计读取失败，将重试：{exc}')
            else:
                self._snapshot = WidgetSnapshot(day, total, apps, self._paused(),
                                                self._monitor_error(), revision)
                self._last_success = now
                self._invalidated = False
        return self._sync_live_state()
