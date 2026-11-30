"""A read-only desktop view of the application's existing usage statistics."""
from datetime import date
import json
import logging
import time
from shiboken6 import isValid

from PySide6.QtCore import QObject, QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QSizePolicy, QVBoxLayout, QWidget,
)

from icon_loader import IconLoader
from storage import format_duration_short, get_setting, set_setting
from widget_data import WidgetSnapshotProvider
from widget_wallpaper import WallpaperCache

LOG = logging.getLogger(__name__)
ENABLED_KEY = 'desktop_widget_enabled'
POSITION_KEY = 'desktop_widget_position'


def _font(pixels, weight=QFont.Normal):
    font = QFont()
    available = set(QFontDatabase.families())
    for family in ('Microsoft YaHei UI', 'Microsoft YaHei', 'Noto Sans CJK SC', 'Segoe UI'):
        if family in available:
            font.setFamily(family)
            break
    font.setPixelSize(pixels)
    font.setWeight(weight)
    return font


class WidgetToggleSwitch(QAbstractButton):
    """Small accessible on/off control, used in the main settings page."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setFixedSize(44, 26)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName('显示桌面小组件')
        self.setToolTip('显示或隐藏小马盯盯桌面小组件')
        self.toggled.connect(self.update)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(1.0 if self.isEnabled() else .45)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor('#4C91F4' if self.isChecked() else '#B8C1CC'))
        p.drawRoundedRect(QRectF(1, 2, 42, 22), 11, 11)
        x = 23 if self.isChecked() else 3
        p.setBrush(QColor(46, 64, 87, 22))
        p.drawEllipse(QRectF(x, 4, 19, 19))
        p.setBrush(QColor('#FFFFFF'))
        p.drawEllipse(QRectF(x, 3, 18, 18))
        if self.hasFocus():
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor('#5B7AA8'), .8, Qt.DotLine))
            p.drawRoundedRect(QRectF(.5, .5, 43, 25), 12, 12)


class _ProgressTrack(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.fraction = 0.0
        self.setFixedHeight(5)
        self.setMinimumWidth(65)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect())
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(113, 136, 166, 34))
        p.drawRoundedRect(rect, 2.5, 2.5)
        if self.fraction > 0:
            p.setBrush(QColor('#3C94F9'))
            p.drawRoundedRect(QRectF(0, 0, max(3, rect.width() * self.fraction), rect.height()), 2.5, 2.5)


class _AppCell(QFrame):
    ICON_SIZE = 42

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setStyleSheet('background:transparent;border:0;')
        self.icon_key = None
        self.app_item = None
        self.fraction = 0.0
        self.setFixedHeight(54)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(11)
        self.icon = QLabel()
        self.icon.setFixedSize(self.ICON_SIZE, self.ICON_SIZE)
        self.icon.setAlignment(Qt.AlignCenter)
        self.icon.setStyleSheet('background:rgba(255,255,255,85);border:1px solid rgba(255,255,255,130);border-radius:12px;')
        row.addWidget(self.icon)
        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 2)
        text.setSpacing(2)
        self.duration = QLabel('—')
        self.duration.setFont(_font(17, QFont.DemiBold))
        self.duration.setStyleSheet('color:#424A56;')
        self.name = QLabel('暂无记录')
        self.name.setFont(_font(11))
        self.name.setStyleSheet('color:#707A88;')
        self.name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.name.setMinimumWidth(0)
        self.bar = _ProgressTrack()
        text.addWidget(self.duration)
        text.addWidget(self.name)
        text.addSpacing(3)
        text.addWidget(self.bar)
        row.addLayout(text, 1)

    def set_item(self, item, maximum):
        identity = None if item is None else (item.app_name, item.exe_path)
        previous = None if self.app_item is None else (self.app_item.app_name, self.app_item.exe_path)
        self.app_item = item
        if identity != previous:
            self.icon_key = None
            self.icon.clear()
        self.duration.setText('—' if item is None else format_duration_short(item.total_seconds))
        self.name.setText('暂无记录' if item is None else item.display_name)
        self.setToolTip('' if item is None else item.display_name + ' · ' + self.duration.text())
        self.fraction = 0 if item is None or maximum <= 0 else min(1, max(0, item.total_seconds / maximum))
        self.bar.fraction = self.fraction
        self.bar.update()


class DesktopUsageWidget(QWidget):
    """Frameless glass card. A separate native host owns desktop positioning."""
    positionRequested = Signal(int, int)
    positionCommitted = Signal(int, int)
    hideRequested = Signal()
    SHADOW = 18

    def __init__(self, monitor, parent=None, *, provider=None, wallpaper=None):
        super().__init__(parent, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle('小马盯盯')
        self.setAccessibleName('小马盯盯桌面小组件')
        self.setFixedSize(460, 280)
        self.provider = provider or WidgetSnapshotProvider(monitor)
        self.wallpaper = wallpaper or WallpaperCache()
        self._loader = IconLoader(self)
        self._loader.loaded.connect(self._on_icon)
        self._icon_cache = {}
        self._icon_failures = {}
        self._disposed = False
        self._desktop_position = QPoint()
        self._drag_origin = None
        self._material = None
        self._last_wallpaper_check = 0.0
        self.snapshot = None
        self._native_move = False
        self._build_ui()
        if hasattr(self._loader, 'failed'):
            self._loader.failed.connect(self._on_icon_failed)
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(1000)
        self._refresh_timer.timeout.connect(self.refresh_data)
        self._material_timer = QTimer(self)
        self._material_timer.setSingleShot(True)
        self._material_timer.setInterval(16)
        self._material_timer.timeout.connect(self._refresh_material)

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(42, 35, 42, 36)
        layout.setSpacing(0)
        heading = QHBoxLayout()
        self.brand_label = QLabel('小马盯盯')
        self.brand_label.setFont(_font(13, QFont.DemiBold))
        self.brand_label.setStyleSheet('color:#647181;background:transparent;')
        self.status_label = QLabel('今日')
        self.status_label.setFont(_font(11))
        self.status_label.setStyleSheet('color:#7C8795;background:transparent;')
        heading.addWidget(self.brand_label)
        heading.addStretch()
        heading.addWidget(self.status_label)
        layout.addLayout(heading)
        layout.addSpacing(5)
        self.total_label = QLabel('0秒')
        self.total_label.setFont(_font(41, QFont.Normal))
        self.total_label.setStyleSheet('color:#303844;background:transparent;')
        self.total_label.setFixedHeight(53)
        layout.addWidget(self.total_label)
        layout.addSpacing(14)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(21)
        grid.setVerticalSpacing(8)
        self.cells = [_AppCell(self) for _ in range(4)]
        for index, cell in enumerate(self.cells):
            grid.addWidget(cell, index // 2, index % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)
        for label in (self.brand_label, self.status_label, self.total_label):
            label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setCursor(Qt.OpenHandCursor)

    @property
    def desktop_position(self):
        return QPoint(self._desktop_position)

    def set_desktop_position(self, point):
        self._desktop_position = QPoint(point)
        self._material_timer.start()

    def _request_icons(self):
        pixels = max(24, min(256, round(_AppCell.ICON_SIZE * self.devicePixelRatioF())))
        for cell in self.cells:
            app = cell.app_item
            if app is None:
                continue
            key = f'{app.app_name}|{app.exe_path}' + ('' if pixels == 24 else f'|size={pixels}')
            if cell.icon_key == key:
                continue
            failure = self._icon_failures.get(key)
            if failure is not None and time.monotonic() < failure[1]:
                continue
            cell.icon_key = key
            if key in self._icon_cache:
                self._apply_icon(cell, self._icon_cache[key])
            else:
                self._loader.request(app.app_name, app.display_name, app.exe_path, size=pixels)

    def _apply_icon(self, cell, image):
        rgba = image.convert('RGBA')
        data = rgba.tobytes('raw', 'RGBA')
        qimage = QImage(data, rgba.width, rgba.height, rgba.width * 4, QImage.Format_RGBA8888).copy()
        dpr = self.devicePixelRatioF()
        pixels = round(_AppCell.ICON_SIZE * dpr)
        pixmap = QPixmap.fromImage(qimage).scaled(pixels, pixels, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        pixmap.setDevicePixelRatio(dpr)
        cell.icon.setPixmap(pixmap)

    def _on_icon(self, key, image):
        self._loader.acknowledge(key)
        if image is None:
            self._on_icon_failed(key)
            return
        if self._disposed or not self.isVisible():
            return
        current = [cell for cell in self.cells if cell.icon_key == key and cell.app_item is not None]
        if not current:
            return
        self._icon_cache[key] = image
        self._icon_failures.pop(key, None)
        while len(self._icon_cache) > 32:
            self._icon_cache.pop(next(iter(self._icon_cache)))
        for cell in current:
            self._apply_icon(cell, image)

    def _on_icon_failed(self, key):
        self._loader.acknowledge(key)
        if self._disposed:
            return
        attempts = min(5, self._icon_failures.get(key, (0, 0))[0] + 1)
        self._icon_failures[key] = (attempts, time.monotonic() + min(30, 2 ** attempts))
        while len(self._icon_failures) > 64:
            self._icon_failures.pop(next(iter(self._icon_failures)))
        for cell in self.cells:
            if cell.icon_key == key:
                cell.icon_key = None

    def refresh_data(self, force=False):
        if self._disposed or not self.isVisible():
            return
        try:
            snapshot = self.provider.get_snapshot(force_refresh=bool(force))
            self.snapshot = snapshot
            stale_day = snapshot.day != date.today().isoformat()
            self.total_label.setText('—' if stale_day else format_duration_short(snapshot.total_seconds))
            status = '等待更新' if snapshot.error else ('今日 · 已暂停' if snapshot.paused else '今日')
            self.status_label.setText(status)
            self.status_label.setToolTip('统计暂时无法更新，已保留之前的数据。' if snapshot.error else '')
            apps = () if stale_day else snapshot.apps
            maximum = max((app.total_seconds for app in apps), default=0)
            for index, cell in enumerate(self.cells):
                cell.set_item(apps[index] if index < len(apps) else None, maximum)
            self._request_icons()
        except Exception:
            LOG.exception('Refreshing desktop widget failed')
            self.status_label.setText('等待更新')
        if time.monotonic() - self._last_wallpaper_check >= 15:
            self._last_wallpaper_check = time.monotonic()
            try:
                changed = self.wallpaper.refresh()
                if changed or self._material is None:
                    self._refresh_material()
            except Exception:
                LOG.exception('Refreshing desktop wallpaper material failed')

    def _refresh_material(self):
        if self._disposed or not self.isVisible():
            return
        panel = self.rect().adjusted(self.SHADOW, self.SHADOW, -self.SHADOW, -self.SHADOW)
        try:
            rect = QRect(self._desktop_position + panel.topLeft(), panel.size())
            self._material = self.wallpaper.image_for(rect, self.screen(), self.devicePixelRatioF())
        except Exception:
            self._material = None
            LOG.exception('Desktop widget wallpaper sampling unavailable')
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.fillRect(self.rect(), Qt.transparent)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        panel = QRectF(self.rect().adjusted(self.SHADOW, self.SHADOW, -self.SHADOW, -self.SHADOW))
        p.setPen(Qt.NoPen)
        for spread in range(16, 0, -1):
            p.setBrush(QColor(41, 55, 75, 2 if spread > 6 else 3))
            shadow = panel.adjusted(-spread * .7, -spread * .4, spread * .7, spread)
            p.drawRoundedRect(shadow, 30 + spread * .4, 30 + spread * .4)
        path = QPainterPath()
        path.addRoundedRect(panel, 30, 30)
        p.save()
        p.setClipPath(path)
        if self._material is not None and not self._material.isNull():
            p.setOpacity(.82)
            p.drawImage(panel, self._material)
            p.setOpacity(1)
        tint = QLinearGradient(panel.topLeft(), panel.bottomRight())
        tint.setColorAt(0, QColor(255, 255, 255, 218))
        tint.setColorAt(.55, QColor(248, 252, 255, 193))
        tint.setColorAt(1, QColor(242, 248, 255, 200))
        p.fillPath(path, tint)
        sheen = QLinearGradient(panel.topLeft(), panel.bottomLeft())
        sheen.setColorAt(0, QColor(255, 255, 255, 55))
        sheen.setColorAt(.5, QColor(255, 255, 255, 0))
        p.fillPath(path, sheen)
        p.restore()
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 205), .85))
        p.drawRoundedRect(panel.adjusted(.5, .5, -.5, -.5), 30, 30)

    def showEvent(self, event):
        super().showEvent(event)
        if not self._native_move:
            self._desktop_position = self.pos()
        self._last_wallpaper_check = 0
        self._refresh_timer.start()
        self.refresh_data(force=True)
        self._refresh_material()

    def hideEvent(self, event):
        self._refresh_timer.stop()
        self._material_timer.stop()
        for cell in self.cells:
            cell.icon_key = None
        super().hideEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_origin = (event.globalPosition().toPoint(), self.desktop_position)
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_origin is not None and event.buttons() & Qt.LeftButton:
            start, origin = self._drag_origin
            point = origin + event.globalPosition().toPoint() - start
            if self._native_move:
                self.positionRequested.emit(point.x(), point.y())
            else:
                self.move(point)
                self.set_desktop_position(point)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._drag_origin is not None and event.button() == Qt.LeftButton:
            self._drag_origin = None
            self.setCursor(Qt.OpenHandCursor)
            point = self.desktop_position
            self.positionCommitted.emit(point.x(), point.y())
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def closeEvent(self, event):
        if self._disposed:
            event.accept()
        else:
            event.ignore()
            self.hideRequested.emit()

    def dispose(self):
        if self._disposed:
            return
        self._disposed = True
        self._refresh_timer.stop()
        self._material_timer.stop()
        self.hide()
        self._loader.loaded.disconnect(self._on_icon)
        if hasattr(self._loader, 'failed'):
            self._loader.failed.disconnect(self._on_icon_failed)
        self._loader.shutdown()
        self.close()


class DesktopWidgetController(QObject):
    enabledChanged = Signal(bool)
    errorOccurred = Signal(str)

    def __init__(self, monitor, parent=None, *, widget_factory=None, host_factory=None):
        super().__init__(parent)
        self.monitor = monitor
        self._widget_factory = widget_factory or DesktopUsageWidget
        if host_factory is None:
            from desktop_host import NativeDesktopHost
            host_factory = NativeDesktopHost
        self._host_factory = host_factory
        self.widget = None
        self.host = None
        self.enabled = False
        self._disposed = False
        self._recovering = False
        self._recovery_position = None
        self._host_timer = QTimer(self)
        self._host_timer.setInterval(2500)
        self._host_timer.timeout.connect(self._check_host)

    def restore(self):
        if isValid(self) and not self._disposed and get_setting(ENABLED_KEY, '0') == '1':
            if not self.set_enabled(True, persist=False):
                # HKCU startup can run before Explorer has created the desktop.
                # Preserve the saved user preference and retry without stealing focus.
                self.enabled = True
                self._recovering = True
                self._recovery_position = self._restore_position()
                self._host_timer.start(5000)
                self.enabledChanged.emit(True)

    def _bounded_position(self, point=None):
        app = QApplication.instance()
        screens = app.screens() if app else []
        if not screens:
            return QPoint(40, 80)
        width, height = self.widget.width(), self.widget.height()
        if point is not None:
            screen = next((screen for screen in screens if screen.availableGeometry().intersects(QRect(point, self.widget.size()))), screens[0])
        else:
            screen = app.primaryScreen() or screens[0]
        rect = screen.availableGeometry()
        if point is None:
            point = QPoint(rect.right() - width - 24, rect.top() + 70)
        return QPoint(max(rect.left(), min(point.x(), rect.right() - width + 1)),
                      max(rect.top(), min(point.y(), rect.bottom() - height + 1)))

    def _restore_position(self):
        point = None
        try:
            saved = json.loads(get_setting(POSITION_KEY, '{}'))
            if all(isinstance(saved.get(k), int) and not isinstance(saved[k], bool) for k in ('x', 'y')):
                point = QPoint(saved['x'], saved['y'])
        except (ValueError, TypeError, KeyError):
            pass
        return self._bounded_position(point)

    def _create(self):
        self.widget = self._widget_factory(self.monitor)
        self.host = self._host_factory()
        self.widget._native_move = True
        self.widget.positionRequested.connect(self._move)
        self.widget.positionCommitted.connect(self._save_position)
        self.widget.hideRequested.connect(lambda: self.set_enabled(False))

    def _show_widget(self, point=None):
        if self.widget is None:
            self._create()
        if point is None:
            point = self._restore_position()
        self.widget.move(point)
        self.widget.set_desktop_position(point)
        if not self.host.attach(self.widget):
            raise RuntimeError(getattr(self.host, 'last_error', None) or 'Desktop hosting unavailable')
        self.widget.show()
        if not self._move(point.x(), point.y()):
            raise RuntimeError(getattr(self.host, 'last_error', None) or 'Desktop positioning unavailable')
        if not self.host.ensure_attached():
            raise RuntimeError(getattr(self.host, 'last_error', None) or 'Desktop hosting unavailable')

    def set_enabled(self, enabled, *, persist=True):
        if self._disposed or not isValid(self):
            return False
        enabled = bool(enabled)
        if enabled == self.enabled:
            return True
        try:
            if enabled:
                self._show_widget()
                if persist:
                    set_setting(ENABLED_KEY, '1')
                self.enabled = True
                self._recovering = False
                self._host_timer.start()
            else:
                if persist:
                    set_setting(ENABLED_KEY, '0')
                self._host_timer.stop()
                self._recovering = False
                if self.widget is not None:
                    self.widget.hide()
                self.enabled = False
            self.enabledChanged.emit(self.enabled)
            return True
        except Exception:
            LOG.exception('Changing desktop widget visibility failed')
            if enabled and self.widget is not None:
                self.widget.hide()
            self.enabledChanged.emit(self.enabled)
            self.errorOccurred.emit('桌面小组件暂时无法显示，请稍后在设置中重试。' if enabled else '无法保存小组件设置，请稍后重试。')
            return False

    def _move(self, x, y):
        if self.host is None or self.widget is None:
            return False
        point = self._bounded_position(QPoint(x, y))
        if self.host.move_to(point.x(), point.y()) is not False:
            self.widget.set_desktop_position(point)
            return True
        return False

    def _save_position(self, x, y):
        try:
            point = self._bounded_position(QPoint(x, y))
            set_setting(POSITION_KEY, json.dumps({'x':point.x(), 'y':point.y()}, separators=(',', ':')))
        except Exception:
            LOG.exception('Saving desktop widget position failed')

    def refresh(self):
        if self.enabled and self.widget is not None:
            self.widget.refresh_data(force=True)

    def _check_host(self):
        if not self.enabled or self._disposed:
            return
        if not self._recovering and self.host is not None and self.host.ensure_attached():
            return
        if not self._recovering:
            # The shell can take several checks to recreate its desktop. Retire
            # only our old widget, then keep one hidden replacement for retries.
            self._recovery_position = self.widget.desktop_position
            self.widget.hide()
            self.host.detach()
            self.widget.dispose()
            self.widget.deleteLater()
            self.widget = None
            self.host = None
            self._recovering = True
            LOG.info('Waiting for Windows desktop host to recover')
        try:
            self._show_widget(self._recovery_position)
        except Exception:
            if self.widget is not None:
                self.widget.hide()
            self._host_timer.start(5000)
            return
        self._recovering = False
        self._host_timer.start(2500)
        self.enabledChanged.emit(True)

    def shutdown(self):
        if self._disposed:
            return
        self._disposed = True
        self._recovering = False
        if isValid(self._host_timer):
            self._host_timer.stop()
        if self.widget is not None and isValid(self.widget):
            self.widget.hide()
        if self.host is not None:
            self.host.detach()
        if self.widget is not None and isValid(self.widget):
            self.widget.dispose()
        self.enabled = False
