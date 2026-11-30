"""Finite UI motion and optional Windows 11 DWM backdrop.

Motion changes presentation only. Native backdrop success reports accepted DWM
calls; Qt painting and desktop composition still determine the visible result.
"""

from dataclasses import dataclass
import ctypes
import math
import sys
import weakref

from PySide6.QtCore import (
    QCoreApplication, QEasingCurve, QEvent, QObject, QPoint, QPointF, QPropertyAnimation,
    QRectF, QSize, Qt, QVariantAnimation,
)
from PySide6.QtGui import QImage, QPainter, QPixmap, QRegion
from PySide6.QtWidgets import QApplication, QGraphicsOpacityEffect, QWidget
from shiboken6 import isValid


def _live(reference):
    widget = reference()
    return widget if widget is not None and isValid(widget) else None


@dataclass
class _Counter:
    widget: object
    current: float
    target: float
    formatter: object
    animation: object = None


@dataclass
class _Fade:
    widget: object
    effect: object
    animation: object


@dataclass
class _Transition:
    widget: object
    effect: object
    animation: object
    overlay: object


class _SnapshotOverlay(QWidget):
    """Paint snapshots above a live host without changing its layout geometry."""

    def __init__(self, host, after, before=None, direction=1, distance=28,
                 scale_from=.975):
        super().__init__(host.parentWidget())
        self.setObjectName("motionSnapshotOverlay")
        self.setAutoFillBackground(False)
        self.setFocusPolicy(Qt.NoFocus)
        self.setGeometry(host.geometry())
        self._after = after
        self._before = before
        self._direction = 1 if direction >= 0 else -1
        self._distance = float(distance)
        self._scale_from = float(scale_from)
        self._progress = 0.0
        self._buffer = None
        if before is not None:
            ratio = after.devicePixelRatio()
            pixels = QSize(round(self.width() * ratio),
                           round(self.height() * ratio))
            self._buffer = QImage(pixels, QImage.Format_ARGB32_Premultiplied)
            self._buffer.setDevicePixelRatio(ratio)

    def event(self, event):
        # A snapshot must not activate stale controls or propagate a page click
        # into the frameless window's drag handler. Navigation outside survives.
        if event.type() in (
            QEvent.MouseButtonPress, QEvent.MouseButtonRelease,
            QEvent.MouseButtonDblClick, QEvent.MouseMove, QEvent.Wheel,
        ):
            event.accept()
            return True
        return super().event(event)
    def set_progress(self, progress):
        self._progress = float(progress)
        self.update()

    def paintEvent(self, event):
        progress = self._progress
        painter = QPainter(self)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        if self._before is None:
            scale = self._scale_from + (1.0 - self._scale_from) * progress
            width, height = self.width() * scale, self.height() * scale
            destination = QRectF((self.width() - width) / 2,
                                 (self.height() - height) / 2, width, height)
            painter.setOpacity(progress)
            painter.drawPixmap(destination, self._after,
                               QRectF(self._after.rect()))
        else:
            # Shifted crossfades show two sets of text/chart edges together.
            # Finish the old page's exit before drawing any incoming pixels.
            if progress < .5:
                phase = progress * 2.0
                eased = phase ** 3  # Accelerate the outgoing page.
                snapshot = self._before
                opacity = 1.0 - eased
                offset = -self._direction * self._distance * eased
            else:
                phase = (progress - .5) * 2.0
                eased = 1.0 - (1.0 - phase) ** 3
                snapshot = self._after
                opacity = eased
                offset = self._direction * self._distance * (1.0 - eased)
            # Clear each frame, including the handoff, so a prior page cannot
            # survive in the transparent layer above the stationary material.
            self._buffer.fill(Qt.transparent)
            frame = QPainter(self._buffer)
            frame.setRenderHint(QPainter.SmoothPixmapTransform)
            frame.setOpacity(opacity)
            frame.drawPixmap(QPointF(offset, 0), snapshot)
            frame.end()
            painter.drawImage(QPoint(0, 0), self._buffer)
        painter.end()


class MotionController(QObject):
    """Own finite effects for one window, with no idle animation work.

    Fades/counters last 180 ms. Snapshot entry and page transitions default to
    300 ms. Initial numeric values and invisible widgets are assigned immediately.
    ``finish()`` (also named ``stop()``) resolves every effect to the live final
    state. Hide, close, minimize, and transition-host resize do this automatically.
    """

    DURATION_MS = 180
    TRANSITION_MS = 300

    def __init__(self, window, enabled=True):
        super().__init__(window)
        self._window = weakref.ref(window)
        self._enabled = bool(enabled)
        self._counts = {}
        self._fades = {}
        self._transitions = {}
        self._watched = {}
        window.installEventFilter(self)

    @property
    def enabled(self):
        return self._enabled

    def set_enabled(self, enabled):
        self._enabled = bool(enabled)
        if not self._enabled:
            self.finish()

    def _visible(self, widget):
        window = _live(self._window)
        return bool(
            isValid(widget) and window is not None and window.isVisible()
            and not window.isMinimized() and widget.isVisible()
        )

    def _watch(self, widget):
        key = id(widget)
        if key not in self._watched:
            self._watched[key] = weakref.ref(widget)
            widget.installEventFilter(self)
            controller = weakref.ref(self)

            def destroyed(*_args):
                owner = controller()
                if owner is not None and isValid(owner):
                    owner._forget(key)

            widget.destroyed.connect(destroyed)
        return key

    @staticmethod
    def _dispose(animation):
        if animation is not None and isValid(animation):
            animation.stop()
            animation.deleteLater()

    @staticmethod
    def _has_effect_conflict(widget):
        # Qt does not reliably compose nested widget graphics effects.
        ancestor = widget
        while ancestor is not None:
            if ancestor.graphicsEffect() is not None:
                return True
            ancestor = ancestor.parentWidget()
        return any(child.graphicsEffect() is not None
                   for child in widget.findChildren(QWidget))

    def _render_count(self, state):
        widget = _live(state.widget)
        if widget is not None:
            text = str(state.formatter(state.current))
            if widget.text() != text:
                widget.setText(text)

    def _resolve_count(self, key):
        state = self._counts.get(key)
        if state is None:
            return
        animation, state.animation = state.animation, None
        self._dispose(animation)
        state.current = state.target
        self._render_count(state)

    def _count_value(self, key, animation, value):
        state = self._counts.get(key)
        if state is None or state.animation is not animation:
            return
        widget = _live(state.widget)
        if widget is None:
            self._forget(key)
        elif not self._visible(widget):
            self._resolve_count(key)
        else:
            state.current = float(value)
            self._render_count(state)

    def count(self, label, value, formatter, animate=True):
        """Assign a numeric label; return True only when a new motion starts."""
        value = float(value)
        if not math.isfinite(value):
            raise ValueError("Counter values must be finite")
        key = self._watch(label)
        state = self._counts.get(key)
        if state is None:
            state = _Counter(weakref.ref(label), value, value, formatter)
            self._counts[key] = state
            self._render_count(state)
            return False

        state.formatter = formatter
        can_animate = self._enabled and bool(animate) and self._visible(label)
        if value == state.target:
            if not can_animate:
                self._resolve_count(key)
            else:
                self._render_count(state)
            return False

        animation, state.animation = state.animation, None
        self._dispose(animation)
        state.target = value
        if not can_animate or state.current == value:
            self._resolve_count(key)
            return False

        animation = QVariantAnimation(self)
        animation.setDuration(self.DURATION_MS)
        animation.setEasingCurve(QEasingCurve.OutCubic)
        animation.setStartValue(state.current)
        animation.setEndValue(value)
        state.animation = animation
        animation.valueChanged.connect(
            lambda current: self._count_value(key, animation, current)
        )
        animation.finished.connect(lambda: self._resolve_count(key))
        animation.start()
        return True

    def _resolve_fade(self, key):
        state = self._fades.pop(key, None)
        if state is None:
            return
        self._dispose(state.animation)
        widget = _live(state.widget)
        if isValid(state.effect):
            state.effect.setOpacity(1.0)
            if widget is not None and widget.graphicsEffect() is state.effect:
                # QWidget owns and deletes the detached effect.
                widget.setGraphicsEffect(None)

    def fade(self, widget):
        """Fade visible content to full opacity without replacing other effects."""
        key = id(widget)
        self._resolve_transition(key)
        self._resolve_fade(key)
        if not self._enabled or not self._visible(widget):
            return False
        if self._has_effect_conflict(widget):
            return False

        self._watch(widget)
        effect = QGraphicsOpacityEffect(widget)
        effect.setOpacity(0.0)
        widget.setGraphicsEffect(effect)
        animation = QPropertyAnimation(effect, b"opacity", self)
        animation.setDuration(self.DURATION_MS)
        animation.setEasingCurve(QEasingCurve.OutCubic)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        self._fades[key] = _Fade(weakref.ref(widget), effect, animation)
        animation.finished.connect(lambda: self._resolve_fade(key))
        animation.start()
        return True

    def _can_snapshot(self, host):
        return bool(
            self._enabled and self._visible(host)
            and host.parentWidget() is not None and not host.size().isEmpty()
            and not self._has_effect_conflict(host)
        )

    @staticmethod
    def _activate_layout_tree(widget):
        widget.ensurePolished()
        layout = widget.layout()
        if layout is not None:
            layout.activate()
        for child in widget.children():
            if isinstance(child, QWidget) and child.isVisible():
                MotionController._activate_layout_tree(child)

    @staticmethod
    def _snapshot(host):
        # A tab can resize a nested scroll viewport after its outer layout has
        # already activated. Settle only layout work before freezing the frame;
        # processEvents would also dispatch user input and queued app callbacks.
        for _ in range(2):
            MotionController._activate_layout_tree(host)
            QCoreApplication.sendPostedEvents(None, QEvent.LayoutRequest)
        ratio = host.devicePixelRatioF()
        pixels = QSize(round(host.width() * ratio), round(host.height() * ratio))
        snapshot = QPixmap(pixels)
        snapshot.setDevicePixelRatio(ratio)
        snapshot.fill(Qt.transparent)
        # A transparent page host stays transparent, preserving its stationary
        # glass ancestor. Custom paintEvent surfaces are included for entry.
        host.render(snapshot, QPoint(), QRegion(), QWidget.DrawChildren)
        return snapshot

    def capture(self, host):
        """Capture the old page before changing data/visibility; None snaps.

        Use a stable transparent page host below the navigation and above the
        glass surface. Finish prior motion first so rapid navigation captures
        the authoritative live page rather than an intermediate visual frame.
        """
        self.finish()
        if not self._can_snapshot(host):
            return None
        return self._snapshot(host)

    def _resolve_transition(self, key):
        state = self._transitions.pop(key, None)
        if state is None:
            return
        self._dispose(state.animation)
        widget = _live(state.widget)
        if isValid(state.effect):
            state.effect.setOpacity(1.0)
            if widget is not None and widget.graphicsEffect() is state.effect:
                widget.setGraphicsEffect(None)
        if isValid(state.overlay):
            state.overlay.hide()
            state.overlay.deleteLater()

    def _transition_value(self, key, animation, value):
        state = self._transitions.get(key)
        if state is None or state.animation is not animation:
            return
        widget = _live(state.widget)
        if (widget is None or not self._visible(widget)
                or not isValid(state.overlay)
                or widget.geometry() != state.overlay.geometry()):
            self._resolve_transition(key)
        else:
            state.overlay.set_progress(value)

    def _start_transition(self, host, after, before, duration, direction=1,
                          distance=28, scale_from=.975):
        key = self._watch(host)
        overlay = _SnapshotOverlay(host, after, before, direction,
                                   distance, scale_from)
        effect = QGraphicsOpacityEffect(host)
        effect.setOpacity(0.0)
        host.setGraphicsEffect(effect)
        animation = QVariantAnimation(self)
        animation.setDuration(int(duration))
        # Page phases share equal wall-clock time and ease independently.
        # Keep the existing ease-out curve for window content entry.
        animation.setEasingCurve(QEasingCurve.OutCubic if before is None
                                 else QEasingCurve.Linear)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        self._transitions[key] = _Transition(
            weakref.ref(host), effect, animation, overlay,
        )
        animation.valueChanged.connect(
            lambda value: self._transition_value(key, animation, value)
        )
        animation.finished.connect(lambda: self._resolve_transition(key))
        overlay.show()
        overlay.raise_()
        animation.start()
        return True

    def enter(self, content, duration=300, scale_from=.975):
        """Fade/scale a content snapshot while keeping native geometry fixed."""
        self.finish()
        if not self._can_snapshot(content) or int(duration) <= 0:
            return False
        return self._start_transition(
            content, self._snapshot(content), None, duration,
            scale_from=float(scale_from),
        )

    def slide(self, host, previous, direction=1, duration=300, distance=28):
        """Exit the old snapshot, then enter the new one without doubled text.

        Positive direction enters from the right; negative enters from the left.
        Navigation outside the host stays interactive. The overlay intercepts
        pointer input to page controls while their visible snapshot is moving.
        """
        self.finish()
        if (not self._can_snapshot(host) or not isinstance(previous, QPixmap)
                or previous.isNull() or int(duration) <= 0):
            return False
        size = previous.deviceIndependentSize()
        if (abs(size.width() - host.width()) > .5
                or abs(size.height() - host.height()) > .5):
            return False
        return self._start_transition(
            host, self._snapshot(host), previous, duration,
            direction=direction, distance=distance,
        )

    def _forget(self, key):
        state = self._counts.pop(key, None)
        if state is not None:
            self._dispose(state.animation)
        self._resolve_fade(key)
        self._resolve_transition(key)
        self._watched.pop(key, None)

    def finish(self):
        for key in list(self._counts):
            self._resolve_count(key)
        for key in list(self._fades):
            self._resolve_fade(key)
        for key in list(self._transitions):
            self._resolve_transition(key)

    def stop(self):
        self.finish()

    def eventFilter(self, watched, event):
        kind = event.type()
        if watched is _live(self._window):
            if kind in (QEvent.Hide, QEvent.Close):
                self.finish()
            elif kind == QEvent.WindowStateChange and watched.isMinimized():
                self.finish()
            elif kind in (QEvent.Resize, QEvent.Move):
                for key in list(self._transitions):
                    self._resolve_transition(key)
        elif kind in (QEvent.Hide, QEvent.Close):
            key = id(watched)
            self._resolve_count(key)
            self._resolve_fade(key)
            self._resolve_transition(key)
        elif kind in (QEvent.Resize, QEvent.Move):
            self._resolve_transition(id(watched))
        return super().eventFilter(watched, event)


def apply_backdrop(window):
    """Request Windows 11 transient acrylic, round corners, and light captions.

    Set translucent Qt attributes before creating the native handle. A True
    result confirms accepted DWM calls, not that an opaque Qt surface reveals
    desktop blur. Unsupported/headless platforms return False without a handle.
    ``last_hresult`` is None when no native call was possible, otherwise the
    failing HRESULT or zero after all calls succeeded.
    """
    apply_backdrop.last_hresult = None
    app = QApplication.instance()
    if (sys.platform != "win32" or app is None
            or app.platformName().lower() in ("offscreen", "minimal")):
        return False
    try:
        if sys.getwindowsversion().build < 22621:
            return False
        from ctypes import wintypes

        class Margins(ctypes.Structure):
            _fields_ = [("left", ctypes.c_int), ("right", ctypes.c_int),
                        ("top", ctypes.c_int), ("bottom", ctypes.c_int)]

        dwm = ctypes.WinDLL("dwmapi")
        set_attribute = dwm.DwmSetWindowAttribute
        set_attribute.argtypes = [wintypes.HWND, wintypes.DWORD,
                                  ctypes.c_void_p, wintypes.DWORD]
        set_attribute.restype = ctypes.c_long
        extend_frame = dwm.DwmExtendFrameIntoClientArea
        extend_frame.argtypes = [wintypes.HWND, ctypes.POINTER(Margins)]
        extend_frame.restype = ctypes.c_long
        handle = int(window.winId())
        for attribute, value in ((38, 3), (33, 2), (20, 0)):
            data = ctypes.c_int(value)
            result = int(set_attribute(handle, attribute, ctypes.byref(data),
                                       ctypes.sizeof(data)))
            apply_backdrop.last_hresult = result
            if result < 0:
                return False
        margins = Margins(-1, -1, -1, -1)
        result = int(extend_frame(handle, ctypes.byref(margins)))
        apply_backdrop.last_hresult = result
        return result >= 0
    except (AttributeError, OSError, RuntimeError, TypeError, ValueError):
        return False


apply_backdrop.last_hresult = None



