from datetime import date, timedelta, datetime

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QScrollArea,
    QPushButton, QFrame, QMessageBox, QDialog, QCheckBox,
    QComboBox, QLineEdit, QStackedWidget, QSlider, QApplication, QProgressBar, QSizePolicy,
)
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QColor, QPainter, QPixmap, QImage, QFontDatabase

from PIL import Image

from storage import (
    get_stats, get_daily_total, get_available_dates,
    get_week_stats, get_week_app_stats,
    get_hourly_stats,
    format_duration_short, format_time_short,
    clear_all_data, get_ignored_apps,
    add_ignored_app, remove_ignored_app,
    get_setting, set_setting, get_display_name, get_known_apps,
)
from icon_loader import IconLoader
from appearance import (
    BG, CARD, HOVER, BORDER, ACCENT, BLUE_LT, TEXT, GRAY, MUTED,
    CHART_BG, GREEN, RED, GlassSurface, GlassCard, button_style, dialog_style,
)
from ui_effects import MotionController, apply_backdrop

# ── Font ──────────────────────────────────────────────────────
def _detect_font():
    available = set(QFontDatabase.families())
    candidates = [
        "PingFang SC", "PingFang HK", "PingFang TC",
        "Microsoft YaHei", "微软雅黑",
        "Noto Sans SC", "Noto Sans CJK SC",
        "Source Han Sans SC", "思源黑体",
        "SimHei", "黑体",
        "WenQuanYi Micro Hei",
        "Hiragino Sans GB",
    ]
    for name in candidates:
        if name in available:
            return name
    return ""


_FONT_FAMILY = _detect_font()


def _font(size, bold=False):
    if _FONT_FAMILY:
        f = QFont(_FONT_FAMILY, size)
    else:
        f = QFont()
        f.setPixelSize(int(size * 1.2))
    f.setBold(bold)
    return f


# Soft blue accents keep the visual hierarchy calm.
APP_COLORS = [
    "#6494D5", "#88A3C8", "#A4B6CE", "#B8C7DA", "#739CCF", "#9CAFC9",
]

DAY_LABELS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
_CN_DAY = {0: "周一", 1: "周二", 2: "周三", 3: "周四",
           4: "周五", 5: "周六", 6: "周日"}

APP_TITLE = "屏幕时间统计"


def _pil_to_pixmap(pil_img, size=24):
    pil_img = pil_img.resize((size, size), Image.LANCZOS)
    data = pil_img.tobytes("raw", "RGBA")
    qimg = QImage(data, size, size, QImage.Format_RGBA8888)
    return QPixmap.fromImage(qimg)


class _Card(GlassCard):
    pass


class _BarChart(QWidget):
    def __init__(self, parent=None):
        super().__init__()
        self.setMinimumHeight(130)
        self._data = []
        self._hovered = -1
        self._bar_rects = []  # [(x, y_top, bar_w, bar_h, val), ...]
        self.setMouseTracking(True)

    def set_data(self, week_stats, today_str):
        self._data = week_stats
        self._today = today_str
        self._hovered = -1
        self.update()

    def mouseMoveEvent(self, event):
        pos = event.position()
        found = -1
        for i, (rx, ry, rw, rh, _) in enumerate(self._bar_rects):
            if rx <= pos.x() <= rx + rw and ry <= pos.y() <= ry + rh:
                found = i
                break
        if found != self._hovered:
            self._hovered = found
            self.update()

    def leaveEvent(self, event):
        if self._hovered != -1:
            self._hovered = -1
            self.update()

    def paintEvent(self, event):
        if not self._data:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        w = self.width()
        h = self.height()
        max_val = max((d["total_seconds"] for d in self._data), default=1) or 1

        # 左侧留 55px 给时间刻度
        margin_left = 55
        n = len(self._data)
        gap = 20
        avail = w - margin_left - 20
        bar_w = max(14, (avail - gap * (n - 1)) // n)
        total_w = bar_w * n + gap * (n - 1)
        sx = margin_left + (avail - total_w) // 2

        chart_b = h - 20
        chart_t = 8
        chart_h = chart_b - chart_t

        self._bar_rects = []

        # 左侧时间刻度（按 1 小时分档）
        p.setFont(_font(9))
        p.setPen(QColor(GRAY))
        max_hours = max(1, int((max_val + 3599) // 3600))  # 向上取整到小时
        for h in range(0, max_hours + 1):
            t = h * 3600
            ty = chart_b - int(t / max_val * chart_h) if max_val > 0 else chart_b
            label = f"{h}h"
            p.drawText(0, ty - 7, margin_left - 6, 14,
                       Qt.AlignRight | Qt.AlignVCenter, label)
            # 刻度线
            p.setPen(QColor(BORDER))
            p.drawLine(margin_left - 2, ty, margin_left, ty)
            p.setPen(QColor(GRAY))

        for i, day in enumerate(self._data):
            x = sx + i * (bar_w + gap)
            val = day["total_seconds"]
            d = date.fromisoformat(day["date"])
            day_name = DAY_LABELS[d.weekday()]
            is_today = day["date"] == self._today

            if val > 0:
                bar_h = max(4, int(val / max_val * chart_h))
            else:
                bar_h = 0
            y_top = chart_b - bar_h if bar_h > 0 else chart_b

            self._bar_rects.append((x, y_top, bar_w, bar_h, val))

            # 柱子
            color = QColor(ACCENT if is_today else CHART_BG)
            if val > 0:
                p.setBrush(color)
                p.setPen(Qt.NoPen)
                p.drawRoundedRect(x, y_top, bar_w, bar_h, 4, 4)

            # 悬停高亮
            if i == self._hovered and val > 0:
                hl = QColor(ACCENT)
                hl.setAlpha(40)
                p.setBrush(hl)
                p.setPen(Qt.NoPen)
                p.drawRoundedRect(x - 2, y_top - 2, bar_w + 4, bar_h + 4, 6, 6)
                p.setBrush(color)
                p.drawRoundedRect(x, y_top, bar_w, bar_h, 4, 4)

            # 日名
            p.setFont(_font(9, is_today))
            p.setPen(QColor(ACCENT if is_today else GRAY))
            p.drawText(x, chart_b + 2, bar_w, 16,
                       Qt.AlignCenter, day_name)

        # 悬停时显示时间（柱子居中位置）
        if 0 <= self._hovered < len(self._data):
            day = self._data[self._hovered]
            val = day["total_seconds"]
            if val > 0:
                rx, ry, rw, rh, _ = self._bar_rects[self._hovered]
                label = format_duration_short(val)

                p.setFont(_font(9, True))
                fm = p.fontMetrics()
                tw = fm.horizontalAdvance(label) + 14
                th = 22
                lx = rx + (rw - tw) // 2
                ly = ry + (rh - th) // 2

                p.setBrush(QColor(0, 0, 0, 180))
                p.setPen(Qt.NoPen)
                p.drawRoundedRect(lx, ly, tw, th, 4, 4)

                p.setPen(QColor("white"))
                p.drawText(lx, ly, tw, th, Qt.AlignCenter, label)

        p.end()


class _HourlyChart(QWidget):
    """24 小时柱状图，每根柱子代表 1 小时。"""

    def __init__(self, fixed_labels=False, parent=None):
        super().__init__()
        self.setMinimumHeight(120)
        self._hourly = [0.0] * 24
        self._hovered = -1
        self._bar_rects = []
        self._fixed_labels = fixed_labels
        self.setMouseTracking(True)

    def set_data(self, hourly):
        self._hourly = hourly
        self._hovered = -1
        self.update()

    def mouseMoveEvent(self, event):
        pos = event.position()
        found = -1
        for i, (rx, ry, rw, rh) in enumerate(self._bar_rects):
            if rx <= pos.x() <= rx + rw and ry <= pos.y() <= ry + rh:
                found = i
                break
        if found != self._hovered:
            self._hovered = found
            self.update()

    def leaveEvent(self, event):
        if self._hovered != -1:
            self._hovered = -1
            self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        w = self.width()
        h = self.height()
        max_val = (3600 if self._fixed_labels else
                   max(1, max(self._hourly)))

        margin_left = 40
        margin_bottom = 20
        margin_top = 6
        gap = 2
        avail = w - margin_left - 10
        n = 24
        bar_w = max(4, (avail - gap * (n - 1)) // n)
        total_w = bar_w * n + gap * (n - 1)
        sx = margin_left + (avail - total_w) // 2

        chart_b = h - margin_bottom
        chart_h = chart_b - margin_top

        self._bar_rects = []

        # 左侧刻度
        p.setFont(_font(8))
        p.setPen(QColor(GRAY))
        if self._fixed_labels:
            ticks = [(0, "0"), (0.5, "30m"), (1, "60m")]
        else:
            ticks = [(0, "0"), (0.25, format_duration_short(max_val * 0.25)),
                     (0.5, format_duration_short(max_val * 0.5)),
                     (0.75, format_duration_short(max_val * 0.75)),
                     (1, format_duration_short(max_val))]
        for frac, label in ticks:
            ty = chart_b - int(frac * chart_h)
            p.drawText(0, ty - 6, margin_left - 4, 12,
                       Qt.AlignRight | Qt.AlignVCenter, label)

        for i in range(24):
            x = sx + i * (bar_w + gap)
            val = self._hourly[i]
            pct = val / max_val if max_val > 0 else 0
            bar_h = max(0, int(pct * chart_h))
            y_top = chart_b - bar_h

            self._bar_rects.append((x, y_top, bar_w, bar_h))

            # 柱子
            is_now = i == datetime.now().hour
            if val > 0:
                color = QColor(ACCENT if is_now else CHART_BG)
                p.setBrush(color)
                p.setPen(Qt.NoPen)
                p.drawRoundedRect(x, y_top, bar_w, bar_h, 2, 2)

            # 悬停高亮
            if i == self._hovered and val > 0:
                hl = QColor(ACCENT)
                hl.setAlpha(40)
                p.setBrush(hl)
                p.setPen(Qt.NoPen)
                p.drawRoundedRect(x - 1, y_top - 1, bar_w + 2, bar_h + 2, 3, 3)
                color = QColor(ACCENT if is_now else CHART_BG)
                p.setBrush(color)
                p.drawRoundedRect(x, y_top, bar_w, bar_h, 2, 2)

            # 整点标签
            if i % 3 == 0:
                p.setFont(_font(7))
                p.setPen(QColor(GRAY if not is_now else ACCENT))
                p.drawText(x, chart_b + 2, bar_w, 14,
                           Qt.AlignCenter, f"{i}")

        # 悬停提示
        if 0 <= self._hovered < 24:
            val = self._hourly[self._hovered]
            if val > 0:
                rx, ry, rw, rh = self._bar_rects[self._hovered]
                label = format_duration_short(val)
                hour_label = f"{self._hovered}:00-{self._hovered + 1}:00 {label}"

                p.setFont(_font(9, True))
                fm = p.fontMetrics()
                tw = fm.horizontalAdvance(hour_label) + 14
                th = 22
                lx = rx + (rw - tw) // 2
                ly = ry - th - 4
                if ly < 0:
                    ly = ry + rh + 4

                p.setBrush(QColor(0, 0, 0, 180))
                p.setPen(Qt.NoPen)
                p.drawRoundedRect(lx, ly, tw, th, 4, 4)

                p.setPen(QColor("white"))
                p.drawText(lx, ly, tw, th, Qt.AlignCenter, hour_label)

        p.end()


class _TimelineView(QWidget):
    """时间线视图：显示一天中应用切换的时间线。"""

    def __init__(self, parent=None):
        super().__init__()
        self._fragments = []

    def set_data(self, fragments):
        self._fragments = fragments
        self.update()

    def paintEvent(self, event):
        if not self._fragments:
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QColor(MUTED))
            p.setFont(_font(12))
            p.drawText(self.rect(), Qt.AlignCenter, "暂无时间线数据")
            p.end()
            return

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        w = self.width()
        h = self.height()
        margin_left = 55
        margin_right = 12
        row_h = 28
        bar_h = 18
        label_w = w - margin_left - margin_right

        try:
            first = datetime.fromisoformat(self._fragments[0]["start_time"])
            last = datetime.fromisoformat(self._fragments[-1]["end_time"])
        except Exception:
            p.end()
            return

        total_secs = (last - first).total_seconds()
        if total_secs <= 0:
            total_secs = 1

        segments = []
        for f in self._fragments:
            if segments and segments[-1]["app_name"] == f["app_name"]:
                segments[-1]["end_time"] = f["end_time"]
                segments[-1]["duration"] += f["duration_seconds"]
            else:
                segments.append({
                    "app_name": f["app_name"],
                    "display_name": get_display_name(f["app_name"]),
                    "start_time": f["start_time"],
                    "end_time": f["end_time"],
                    "duration": f["duration_seconds"],
                })

        y = 8
        for i, seg in enumerate(segments):
            if y + row_h > h:
                break
            try:
                s_dt = datetime.fromisoformat(seg["start_time"])
                e_dt = datetime.fromisoformat(seg["end_time"])
            except Exception:
                continue

            s_offset = (s_dt - first).total_seconds() / total_secs
            e_offset = (e_dt - first).total_seconds() / total_secs
            seg_w = max(4, int((e_offset - s_offset) * label_w))
            x = margin_left + int(s_offset * label_w)

            color = QColor(APP_COLORS[i % len(APP_COLORS)])
            p.setBrush(color)
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(x, y, seg_w, bar_h, 4, 4)

            p.setPen(QColor(GRAY))
            p.setFont(_font(8))
            p.drawText(2, y, margin_left - 6, bar_h,
                       Qt.AlignRight | Qt.AlignVCenter,
                       format_time_short(seg["start_time"]))

            if seg_w > 40:
                p.setPen(QColor(255, 255, 255))
                p.setFont(_font(8))
                display = seg["display_name"]
                if len(display) > seg_w // 6:
                    display = display[:seg_w // 6] + "…"
                p.drawText(x + 4, y, seg_w - 8, bar_h,
                           Qt.AlignLeft | Qt.AlignVCenter, display)

            y += row_h

        if segments and y <= h:
            p.setPen(QColor(GRAY))
            p.setFont(_font(8))
            last_seg = segments[-1]
            p.drawText(2, y - row_h + bar_h, margin_left - 6, bar_h,
                       Qt.AlignRight | Qt.AlignVCenter,
                       format_time_short(last_seg["end_time"]))

        p.end()


class _FirstRunWizard(QDialog):
    """首次运行引导。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(APP_TITLE)
        self.setMinimumWidth(420)
        self.setStyleSheet(
            f"QDialog{{background:{BG};}}"
            f"QLabel{{color:{TEXT};font-size:13px;}}"
            f"QComboBox{{background:white;color:{TEXT};border:1px solid {BORDER};"
            f"border-radius:8px;padding:6px 10px;font-size:13px;}}"
            f"QSlider::handle:horizontal{{background:{ACCENT};width:16px;height:16px;"
            f"border-radius:8px;margin:-5px 0;}}"
            f"QSlider::groove:horizontal{{background:{BORDER};height:4px;border-radius:2px;}}"
        )
        self._build_ui()

    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setSpacing(16)
        lay.setContentsMargins(28, 24, 28, 24)

        title = QLabel(APP_TITLE)
        title.setFont(_font(22, True))
        title.setStyleSheet(f"color:{TEXT};")
        title.setAlignment(Qt.AlignCenter)
        lay.addWidget(title)

        desc = QLabel(
            "只在本地统计应用使用时间\n"
            "不会记录键盘输入 | 不会截图 | 不会上传数据"
        )
        desc.setFont(_font(12))
        desc.setStyleSheet(f"color:{GRAY};")
        desc.setAlignment(Qt.AlignCenter)
        lay.addWidget(desc)

        lay.addSpacing(8)

        idle_lbl = QLabel("无操作判定时间：")
        idle_lbl.setFont(_font(13))
        lay.addWidget(idle_lbl)

        self.idle_combo = QComboBox()
        self.idle_combo.addItems(["3 分钟", "5 分钟", "10 分钟"])
        self.idle_combo.setCurrentIndex(1)
        lay.addWidget(self.idle_combo)

        self.chk_autostart = QCheckBox("开机自动启动")
        self.chk_autostart.setStyleSheet(f"color:{TEXT};font-size:13px;spacing:8px;")
        lay.addWidget(self.chk_autostart)

        self.chk_save_title = QCheckBox("保存窗口标题（更详细的使用记录）")
        self.chk_save_title.setStyleSheet(f"color:{TEXT};font-size:13px;spacing:8px;")
        lay.addWidget(self.chk_save_title)

        lay.addSpacing(8)

        btn = QPushButton("开始使用")
        btn.setFixedHeight(40)
        btn.setStyleSheet(
            f"QPushButton{{background:{ACCENT};color:white;border:none;"
            f"border-radius:10px;font-size:15px;font-weight:bold;}}"
            f"QPushButton:hover{{background:{BLUE_LT};}}"
        )
        btn.clicked.connect(self._on_start)
        lay.addWidget(btn)

    def _on_start(self):
        idle_map = {0: 180, 1: 300, 2: 600}
        idle_val = idle_map.get(self.idle_combo.currentIndex(), 300)
        set_setting("idle_threshold", str(idle_val))
        if self.chk_autostart.isChecked():
            try:
                from autostart import enable_autostart
                enable_autostart()
            except Exception as exc:
                QMessageBox.warning(self, "设置失败", f"无法修改开机自启：{exc}")
                return
        set_setting("autostart", "1" if self.chk_autostart.isChecked() else "0")
        set_setting("save_window_title", "1" if self.chk_save_title.isChecked() else "0")
        set_setting("first_run_done", "1")
        self.accept()


class Dashboard(QWidget):
    def __init__(self, monitor=None, *, widget_controller=None):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.monitor = monitor
        self.widget_controller = widget_controller
        self.motion = MotionController(
            self, enabled=get_setting("animations_enabled", "1") == "1"
        )
        self._backdrop_attempted = False
        self._total_context = None
        self.setStyleSheet(dialog_style())
        self._current_tab = "daily"
        self._icon_cache = {}
        self._icon_waiters = {}
        self._icon_loader = IconLoader(self)
        self._icon_loader.loaded.connect(self._on_icon_loaded)
        self._seen_revision = -1
        self._follow_today = True
        self._view_date = date.today()
        self._drag_pos = None
        self._build_ui()
        self._stats_timer = QTimer(self)
        self._stats_timer.timeout.connect(self._refresh_if_changed)
        self._stats_timer.start(1000)
        QApplication.instance().aboutToQuit.connect(self._icon_loader.shutdown)

    def _build_ui(self):
        self.setWindowTitle(APP_TITLE)
        self.setMinimumSize(520, 600)
        self.resize(600, 750)

        # One material reaches the client edges; no exposed DWM-colored ring.
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Native window chrome and the protected gray reading surface align.
        content = GlassSurface()
        self._content = content
        material_lay = QVBoxLayout(content)
        material_lay.setContentsMargins(0, 0, 0, 0)
        self._foreground = QWidget()
        self._foreground.setAutoFillBackground(False)
        material_lay.addWidget(self._foreground)
        content_lay = QVBoxLayout(self._foreground)
        content_lay.setContentsMargins(22, 0, 22, 20)
        content_lay.setSpacing(14)

        # ── 自定义标题栏 ──
        title_bar = QHBoxLayout()
        title_bar.setContentsMargins(0, 14, 0, 6)
        title_bar.setSpacing(8)

        from tray import _create_tray_icon
        brand_icon = QLabel()
        brand_icon.setFixedSize(30, 30)
        brand_icon.setPixmap(_create_tray_icon().pixmap(28, 28))
        title_bar.addWidget(brand_icon)
        lbl_title = QLabel(APP_TITLE)
        lbl_title.setFont(_font(12, True))
        lbl_title.setStyleSheet(f"color:{TEXT};")
        title_bar.addWidget(lbl_title)
        title_bar.addStretch()

        self.lbl_clock = QLabel()
        self.lbl_clock.setFont(_font(10))
        self.lbl_clock.setStyleSheet(f"color:{GRAY};")
        self.lbl_clock.setAlignment(Qt.AlignCenter)
        title_bar.addWidget(self.lbl_clock)
        self._update_clock()
        self._clock_timer = QTimer(self)
        self._clock_timer.timeout.connect(self._update_clock)
        self._clock_timer.start(1000)

        self.btn_min = QPushButton("─")
        self.btn_min.setFixedSize(28, 28)
        self.btn_min.setStyleSheet(
            f"QPushButton{{background:transparent;color:{GRAY};border:none;"
            f"border-radius:14px;font-size:14px;}}"
            f"QPushButton:hover{{background:{HOVER};color:{TEXT};}}"
        )
        self.btn_min.clicked.connect(self.showMinimized)

        self.btn_close = QPushButton("✕")
        self.btn_close.setFixedSize(28, 28)
        self.btn_close.setStyleSheet(
            f"QPushButton{{background:transparent;color:{GRAY};border:none;"
            f"border-radius:14px;font-size:13px;}}"
            f"QPushButton:hover{{background:{RED};color:white;}}"
        )
        self.btn_close.clicked.connect(self.hide)

        title_bar.addWidget(self.btn_min)
        title_bar.addWidget(self.btn_close)
        content_lay.addLayout(title_bar)

        # A restrained segmented control, without a solid blue block.
        tab_rail = QFrame()
        tab_rail.setObjectName("tabRail")
        tab_rail.setStyleSheet(
            "QFrame#tabRail{background:rgba(190,196,204,100);"
            "border:1px solid rgba(183,189,196,160);border-radius:15px;}"
        )
        toggle_bar = QHBoxLayout(tab_rail)
        toggle_bar.setContentsMargins(4, 4, 4, 4)
        toggle_bar.setSpacing(3)
        self.btn_daily = QPushButton("今日")
        self.btn_weekly = QPushButton("近7天")
        self.btn_settings = QPushButton("设置")
        for btn in (self.btn_daily, self.btn_weekly, self.btn_settings):
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFixedHeight(34)
            btn.setMinimumWidth(82)
            btn.setStyleSheet(
                f"QPushButton{{background:transparent;color:{GRAY};border:none;"
                f"border-radius:8px;padding:0 16px;font-size:13px;}}"
                f"QPushButton:hover{{background:{HOVER};}}"
            )
        self.btn_daily.clicked.connect(lambda: self._switch_tab("daily"))
        self.btn_weekly.clicked.connect(lambda: self._switch_tab("weekly"))
        self.btn_settings.clicked.connect(lambda: self._switch_tab("settings"))
        toggle_bar.addWidget(self.btn_daily)
        toggle_bar.addWidget(self.btn_weekly)
        toggle_bar.addWidget(self.btn_settings)
        tab_center = QHBoxLayout()
        tab_center.addStretch()
        tab_center.addWidget(tab_rail)
        tab_center.addStretch()
        content_lay.addLayout(tab_center)

        # One stable, transparent host lets page snapshots move while the
        # shared blue material and navigation stay in place.
        self.page_host = QWidget()
        self.page_host.setAutoFillBackground(False)
        page_lay = QVBoxLayout(self.page_host)
        page_lay.setContentsMargins(0, 0, 0, 0)
        page_lay.setSpacing(0)
        content_lay.addWidget(self.page_host, 1)

        # ── Stats container (hero + actions + charts + list) ──
        self.stats_container = QWidget()
        stats_lay = QVBoxLayout(self.stats_container)
        stats_lay.setContentsMargins(0, 0, 0, 0)
        stats_lay.setSpacing(14)

        # ── Hero card ──
        self.hero_card = _Card()
        hero_lay = QVBoxLayout(self.hero_card)
        hero_lay.setContentsMargins(20, 18, 20, 18)
        hero_lay.setSpacing(2)

        top_row = QHBoxLayout()
        self.lbl_title = QLabel("屏幕使用时间")
        self.lbl_title.setFont(_font(11))
        self.lbl_title.setStyleSheet(f"color:{GRAY};")
        top_row.addWidget(self.lbl_title)
        top_row.addStretch()
        self.lbl_apps = QLabel()
        self.lbl_apps.setFont(_font(12))
        self.lbl_apps.setStyleSheet(f"color:{GRAY};")
        self.lbl_apps.setAlignment(Qt.AlignRight)
        top_row.addWidget(self.lbl_apps)
        hero_lay.addLayout(top_row)

        mid_row = QHBoxLayout()

        # 左箭头
        self.btn_prev = QPushButton("◀")
        self.btn_prev.setFixedSize(36, 36)
        self.btn_prev.setCursor(Qt.PointingHandCursor)
        self.btn_prev.setStyleSheet(
            f"QPushButton{{background:{CARD};color:{ACCENT};border:1px solid {BORDER};"
            f"border-radius:18px;font-size:15px;font-weight:bold;}}"
            f"QPushButton:hover{{background:{ACCENT};color:white;border-color:{ACCENT};}}"
        )
        self.btn_prev.clicked.connect(self._prev_period)
        mid_row.addWidget(self.btn_prev)

        # 日期显示
        left_col = QVBoxLayout()
        left_col.setAlignment(Qt.AlignCenter)
        self.lbl_day = QLabel()
        self.lbl_day.setFont(_font(16, True))
        self.lbl_day.setStyleSheet(f"color:{TEXT};")
        self.lbl_day.setAlignment(Qt.AlignCenter)
        self.lbl_date = QLabel()
        self.lbl_date.setFont(_font(10))
        self.lbl_date.setStyleSheet(f"color:{GRAY};")
        self.lbl_date.setAlignment(Qt.AlignCenter)
        left_col.addWidget(self.lbl_day)
        left_col.addWidget(self.lbl_date)
        mid_row.addLayout(left_col)

        # 右箭头
        self.btn_next = QPushButton("▶")
        self.btn_next.setFixedSize(36, 36)
        self.btn_next.setCursor(Qt.PointingHandCursor)
        self.btn_next.setStyleSheet(
            f"QPushButton{{background:{CARD};color:{ACCENT};border:1px solid {BORDER};"
            f"border-radius:18px;font-size:15px;font-weight:bold;}}"
            f"QPushButton:hover{{background:{ACCENT};color:white;border-color:{ACCENT};}}"
        )
        self.btn_next.clicked.connect(self._next_period)
        mid_row.addWidget(self.btn_next)

        mid_row.addStretch()
        self.lbl_total = QLabel()
        self.lbl_total.setFont(_font(28, True))
        self.lbl_total.setStyleSheet(f"color:{TEXT};")
        self.lbl_total.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        mid_row.addWidget(self.lbl_total)
        hero_lay.addLayout(mid_row)

        stats_lay.addWidget(self.hero_card)

        # ── Action bar ──
        act_bar = QHBoxLayout()
        act_bar.setSpacing(8)
        self.btn_pause = QPushButton("暂停统计")
        self.btn_clear = QPushButton("清空数据")
        self.btn_ignore = QPushButton("忽略列表")
        for btn in (self.btn_pause, self.btn_clear, self.btn_ignore):
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFixedHeight(28)
            btn.setStyleSheet(
                f"QPushButton{{background:{CARD};color:{GRAY};border:none;"
                f"border-radius:8px;padding:0 14px;font-size:12px;}}"
                f"QPushButton:hover{{color:{TEXT};}}"
            )
        self.btn_pause.clicked.connect(self._toggle_pause)
        self.btn_clear.clicked.connect(self._clear_data)
        self.btn_ignore.clicked.connect(self._show_ignore_dialog)
        act_bar.addWidget(self.btn_pause)
        act_bar.addWidget(self.btn_clear)
        act_bar.addWidget(self.btn_ignore)
        act_bar.addStretch()
        self.btn_clear.setStyleSheet(button_style("quiet"))
        self.btn_ignore.setStyleSheet(button_style("quiet"))
        stats_lay.addLayout(act_bar)
        self.lbl_status = QLabel()
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setStyleSheet("color:#C2410C;font-size:11px;")
        self.lbl_status.hide()
        stats_lay.addWidget(self.lbl_status)

        # ── Bar chart (weekly) ──
        self.chart_card = _Card()
        chart_lay = QVBoxLayout(self.chart_card)
        chart_lay.setContentsMargins(14, 10, 14, 10)
        lbl_chart = QLabel("每日使用")
        lbl_chart.setFont(_font(11, True))
        lbl_chart.setStyleSheet(f"color:{GRAY};")
        chart_lay.addWidget(lbl_chart)
        self.bar_chart = _BarChart()
        chart_lay.addWidget(self.bar_chart)
        self.chart_card.hide()
        stats_lay.addWidget(self.chart_card)

        # ── Hourly chart (daily) ──
        self.hourly_card = _Card()
        hourly_lay = QVBoxLayout(self.hourly_card)
        hourly_lay.setContentsMargins(14, 10, 14, 10)
        lbl_hourly = QLabel("每小时使用")
        lbl_hourly.setFont(_font(11, True))
        lbl_hourly.setStyleSheet(f"color:{GRAY};")
        hourly_lay.addWidget(lbl_hourly)
        self.hourly_chart = _HourlyChart(fixed_labels=True)
        hourly_lay.addWidget(self.hourly_chart)
        self.hourly_card.hide()
        stats_lay.addWidget(self.hourly_card)

        # ── App list card ──
        list_card = _Card()
        list_lay = QVBoxLayout(list_card)
        list_lay.setContentsMargins(6, 14, 6, 12)
        list_lay.setSpacing(0)

        self.lbl_list_title = QLabel("  应用使用排行")
        self.lbl_list_title.setFont(_font(10, True))
        self.lbl_list_title.setStyleSheet(f"color:{GRAY};padding:0 14px;")
        list_lay.addWidget(self.lbl_list_title)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet(
            f"QScrollArea{{border:none;background:transparent;}}"
            f"QScrollBar:vertical{{background:transparent;width:6px;border-radius:3px;}}"
            f"QScrollBar::handle:vertical{{background:{BORDER};border-radius:3px;min-height:20px;}}"
            f"QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{{height:0;}}"
        )
        self.list_container = QWidget()
        self.list_layout = QVBoxLayout(self.list_container)
        self.list_layout.setContentsMargins(0, 0, 0, 0)
        self.list_layout.setSpacing(1)
        self.list_layout.addStretch()
        scroll.setWidget(self.list_container)
        scroll.viewport().setAutoFillBackground(False)
        self.list_container.setAutoFillBackground(False)
        list_lay.addWidget(scroll)

        stats_lay.addWidget(list_card, 1)

        # Add stats container to content
        page_lay.addWidget(self.stats_container)

        # ── Settings page ──
        self.settings_widget = self._build_settings_page()
        self.settings_widget.hide()
        page_lay.addWidget(self.settings_widget)

        outer.addWidget(content)
        self._switch_tab("daily")

    def showEvent(self, event):
        super().showEvent(event)
        if not self._backdrop_attempted:
            self._content.set_glass_active(apply_backdrop(self))
            self._backdrop_attempted = True
        self.motion.enter(self._foreground)

    def hideEvent(self, event):
        self.motion.finish()
        super().hideEvent(event)

    # ── 窗口拖动 ──────────────────────────────────────────────

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.pos()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_pos = None

    def _build_settings_page(self):
        widget = QWidget()
        lay = QVBoxLayout(widget)
        lay.setSpacing(14)

        # ── 隐私说明 ──
        priv_card = _Card()
        priv_lay = QVBoxLayout(priv_card)
        priv_lay.setContentsMargins(20, 18, 20, 18)
        priv_lay.setSpacing(10)

        priv_title = QLabel("  隐私与安全")
        priv_title.setFont(_font(13, True))
        priv_title.setStyleSheet(f"color:{TEXT};")
        priv_lay.addWidget(priv_title)
        self.chk_save_title = QCheckBox("保存窗口标题（可能包含文档名和网页标题）")
        self.chk_save_title.setChecked(get_setting("save_window_title", "0") == "1")
        self.chk_save_title.toggled.connect(
            lambda enabled: set_setting("save_window_title", "1" if enabled else "0")
        )
        priv_lay.addWidget(self.chk_save_title)


        items = [
            ("✓", "所有数据仅存储在本地，不上传至任何服务器"),
            ("✓", "不记录键盘输入或屏幕截图；窗口标题仅在启用后保存"),
            ("✓", "不联网，无任何网络请求"),
            ("✓", "关闭软件后不会在后台运行任何数据采集"),
        ]
        for icon, text in items:
            row = QHBoxLayout()
            row.setSpacing(8)
            icon_lbl = QLabel(icon)
            icon_lbl.setFont(_font(12))
            icon_lbl.setStyleSheet(f"color:{GREEN};")
            icon_lbl.setFixedWidth(16)
            text_lbl = QLabel(text)
            text_lbl.setFont(_font(11))
            text_lbl.setStyleSheet(f"color:{GRAY};")
            text_lbl.setWordWrap(True)
            row.addWidget(icon_lbl)
            row.addWidget(text_lbl, 1)
            priv_lay.addLayout(row)

        lay.addWidget(priv_card)

        # ── 无操作休眠 ──
        idle_card = _Card()
        idle_lay = QVBoxLayout(idle_card)
        idle_lay.setContentsMargins(20, 18, 20, 18)
        idle_lay.setSpacing(12)

        idle_title = QLabel("  无操作休眠")
        idle_title.setFont(_font(13, True))
        idle_title.setStyleSheet(f"color:{TEXT};")
        idle_lay.addWidget(idle_title)

        idle_desc = QLabel("无操作达到设定时间后停止计时；阈值以内仍计入使用时间")
        idle_desc.setFont(_font(11))
        idle_desc.setStyleSheet(f"color:{GRAY};")
        idle_desc.setWordWrap(True)
        idle_lay.addWidget(idle_desc)

        current_idle = int(get_setting("idle_threshold", "300"))

        # 快捷按钮行
        preset_row = QHBoxLayout()
        preset_row.setSpacing(8)
        self._idle_presets = []
        for label, secs in [("1 分钟", 60), ("3 分钟", 180), ("5 分钟", 300), ("10 分钟", 600)]:
            btn = QPushButton(label)
            btn.setFixedHeight(30)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setProperty("idle_secs", secs)
            btn.clicked.connect(lambda checked, b=btn: self._on_idle_preset(b))
            self._idle_presets.append(btn)
            preset_row.addWidget(btn)
        self._update_idle_preset_style(current_idle)
        idle_lay.addLayout(preset_row)

        # 滑块
        slider_row = QHBoxLayout()
        slider_row.setSpacing(12)
        self.idle_slider = QSlider(Qt.Horizontal)
        self.idle_slider.setMinimum(60)
        self.idle_slider.setMaximum(600)
        self.idle_slider.setSingleStep(60)
        self.idle_slider.setTickInterval(60)
        self.idle_slider.setValue(current_idle)
        self.idle_slider.valueChanged.connect(self._on_idle_changed)
        self.lbl_idle_val = QLabel(f"{current_idle // 60} 分钟")
        self.lbl_idle_val.setFont(_font(12, True))
        self.lbl_idle_val.setStyleSheet(f"color:{ACCENT};min-width:48px;")
        self.lbl_idle_val.setAlignment(Qt.AlignCenter)
        slider_row.addWidget(self.idle_slider)
        slider_row.addWidget(self.lbl_idle_val)
        idle_lay.addLayout(slider_row)

        lay.addWidget(idle_card)

        # ── 开机自启 ──
        auto_card = _Card()
        auto_lay = QVBoxLayout(auto_card)
        auto_lay.setContentsMargins(20, 18, 20, 18)
        auto_lay.setSpacing(8)

        auto_title = QLabel("  开机自启")
        auto_title.setFont(_font(13, True))
        auto_title.setStyleSheet(f"color:{TEXT};")
        auto_lay.addWidget(auto_title)

        self.chk_autostart = QCheckBox("开机时自动启动并最小化到系统托盘")
        self.chk_autostart.setFont(_font(11))
        self.chk_autostart.setStyleSheet(
            f"QCheckBox{{color:{TEXT};spacing:8px;}}"
            f"QCheckBox::indicator{{width:16px;height:16px;border-radius:8px;"
            f"border:2px solid {BORDER};background:white;}}"
            f"QCheckBox::indicator:checked{{background:{ACCENT};border-color:{ACCENT};}}"
        )
        try:
            from autostart import is_autostart_enabled
            self.chk_autostart.setChecked(is_autostart_enabled())
        except Exception:
            self.chk_autostart.setChecked(False)
        self.chk_autostart.toggled.connect(self._on_autostart_toggled)
        auto_lay.addWidget(self.chk_autostart)

        lay.addWidget(auto_card)

        # Desktop widget is owned by the same tray/monitor process.
        from desktop_widget import WidgetToggleSwitch
        widget_card = _Card()
        widget_lay = QVBoxLayout(widget_card)
        widget_lay.setContentsMargins(20, 18, 20, 18)
        widget_lay.setSpacing(8)
        widget_row = QHBoxLayout()
        widget_title = QLabel("桌面小组件")
        widget_title.setFont(_font(13, True))
        widget_title.setStyleSheet(f"color:{TEXT};")
        widget_row.addWidget(widget_title)
        widget_row.addStretch()
        self.desktop_widget_switch = WidgetToggleSwitch()
        self.desktop_widget_switch.setObjectName("desktopWidgetSwitch")
        self.desktop_widget_switch.setEnabled(self.widget_controller is not None)
        self.desktop_widget_switch.setChecked(bool(self.widget_controller and self.widget_controller.enabled))
        self.desktop_widget_switch.toggled.connect(self._on_desktop_widget_toggled)
        if self.widget_controller is not None:
            self.widget_controller.enabledChanged.connect(self._sync_desktop_widget_switch)
        widget_row.addWidget(self.desktop_widget_switch)
        widget_lay.addLayout(widget_row)
        widget_note = QLabel("小马盯盯 · 今日总时长与前四应用，可拖动调整位置。按 Win+D 回到桌面查看。")
        widget_note.setFont(_font(10))
        widget_note.setStyleSheet(f"color:{GRAY};")
        widget_note.setWordWrap(True)
        widget_lay.addWidget(widget_note)
        lay.insertWidget(0, widget_card)

        motion_card = _Card()
        motion_lay = QVBoxLayout(motion_card)
        motion_lay.setContentsMargins(20, 18, 20, 18)
        motion_lay.setSpacing(8)
        title = QLabel("界面动效")
        title.setFont(_font(13, True))
        motion_lay.addWidget(title)
        self.chk_animations = QCheckBox("开启界面动画")
        self.chk_animations.setChecked(self.motion.enabled)
        self.chk_animations.toggled.connect(self._on_motion_toggled)
        motion_lay.addWidget(self.chk_animations)
        note = QLabel("窗口淡入与轻微缩放，页面滑动过渡；关闭后直接显示内容。")
        note.setFont(_font(10))
        note.setStyleSheet(f"color:{GRAY};")
        note.setWordWrap(True)
        motion_lay.addWidget(note)
        lay.addWidget(motion_card)
        lay.addStretch()
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setWidget(widget)
        scroll.setStyleSheet(
            "QScrollArea,QScrollArea>QWidget>QWidget{background:transparent;border:0;}"
            "QScrollBar:vertical{background:transparent;width:5px;}"
            f"QScrollBar::handle:vertical{{background:{BORDER};border-radius:2px;}}"
            "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}"
        )
        scroll.viewport().setAutoFillBackground(False)
        widget.setAutoFillBackground(False)
        return scroll

    def _on_motion_toggled(self, enabled):
        set_setting("animations_enabled", "1" if enabled else "0")
        self.motion.set_enabled(enabled)

    def _sync_desktop_widget_switch(self, enabled):
        self.desktop_widget_switch.blockSignals(True)
        self.desktop_widget_switch.setChecked(bool(enabled))
        self.desktop_widget_switch.blockSignals(False)

    def _on_desktop_widget_toggled(self, enabled):
        if self.widget_controller is not None:
            self.widget_controller.set_enabled(bool(enabled))
            self._sync_desktop_widget_switch(self.widget_controller.enabled)

    def _update_idle_preset_style(self, current_secs):
        for btn in self._idle_presets:
            btn.setStyleSheet(button_style(
                "tab", active=btn.property("idle_secs") == current_secs
            ))

    def _on_idle_preset(self, btn):
        secs = btn.property("idle_secs")
        self.idle_slider.setValue(secs)

    def _update_clock(self):
        now = datetime.now()
        self.lbl_clock.setText(now.strftime("%H:%M:%S"))

    def _on_idle_changed(self, val):
        rounded = max(60, (val // 60) * 60)
        self.lbl_idle_val.setText(f"{rounded // 60} 分钟")
        self._update_idle_preset_style(rounded)
        set_setting("idle_threshold", str(rounded))

    def _on_autostart_toggled(self, checked):
        try:
            from autostart import enable_autostart, disable_autostart
            if checked:
                enable_autostart()
            else:
                disable_autostart()
            set_setting("autostart", "1" if checked else "0")
        except Exception as exc:
            from autostart import is_autostart_enabled
            self.chk_autostart.blockSignals(True)
            self.chk_autostart.setChecked(is_autostart_enabled())
            self.chk_autostart.blockSignals(False)
            QMessageBox.warning(self, "设置失败", f"无法修改开机自启：{exc}")

    # ── Tab switch ────────────────────────────────────────────

    def _switch_tab(self, tab):
        previous_tab = self._current_tab
        changed = tab != previous_tab
        previous = self.motion.capture(self.page_host) if changed else None
        self._current_tab = tab
        self._view_date = date.today()
        self._follow_today = True
        if tab == "settings":
            from autostart import is_autostart_enabled
            self.chk_autostart.blockSignals(True)
            self.chk_autostart.setChecked(is_autostart_enabled())
            self.chk_autostart.blockSignals(False)
        active_style = button_style("navigation", active=True)
        inactive_style = button_style("navigation")

        for btn in (self.btn_daily, self.btn_weekly, self.btn_settings):
            btn.setStyleSheet(inactive_style)

        tab_map = {
            "daily": self.btn_daily,
            "weekly": self.btn_weekly,
            "settings": self.btn_settings,
        }
        tab_map[tab].setStyleSheet(active_style)

        show_stats = tab in ("daily", "weekly")
        self.stats_container.setVisible(show_stats)
        self.chart_card.setVisible(tab == "weekly")
        self.hourly_card.setVisible(tab == "daily")
        self.settings_widget.setVisible(tab == "settings")

        if show_stats:
            self._refresh()
        self._update_pause_button()
        if changed:
            self.page_host.layout().activate()
            tab_order = {"daily": 0, "weekly": 1, "settings": 2}
            direction = 1 if tab_order[tab] > tab_order[previous_tab] else -1
            self.motion.slide(self.page_host, previous, direction=direction)

    # ── 导航 ──────────────────────────────────────────────────

    def _prev_period(self):
        self._follow_today = False
        if self._current_tab == "daily":
            self._view_date -= timedelta(days=1)
        elif self._current_tab == "weekly":
            self._view_date -= timedelta(days=7)
        self._refresh()

    def _next_period(self):
        today = date.today()
        if self._current_tab == "daily":
            new_date = self._view_date + timedelta(days=1)
            if new_date <= today:
                self._view_date = new_date
        elif self._current_tab == "weekly":
            new_date = self._view_date + timedelta(days=7)
            if new_date <= today:
                self._view_date = new_date
        self._follow_today = self._view_date == today
        self._refresh()

    def _update_arrow_state(self):
        today = date.today()
        is_today = self._view_date >= today
        self.btn_next.setEnabled(not is_today)
        if is_today:
            self.btn_next.setStyleSheet(
                f"QPushButton{{background:{CARD};color:{MUTED};border:1px solid {BORDER};"
                f"border-radius:18px;font-size:15px;font-weight:bold;}}"
            )
        else:
            self.btn_next.setStyleSheet(
                f"QPushButton{{background:{CARD};color:{ACCENT};border:1px solid {BORDER};"
                f"border-radius:18px;font-size:15px;font-weight:bold;}}"
                f"QPushButton:hover{{background:{ACCENT};color:white;border-color:{ACCENT};}}"
            )

    # ── Refresh ───────────────────────────────────────────────

    def _refresh_if_changed(self):
        if not self.isVisible():
            return
        error = self.monitor.last_error if self.monitor else None
        self.lbl_status.setText(error or "")
        self.lbl_status.setVisible(bool(error))
        if self._follow_today and self._view_date != date.today():
            self._view_date = date.today()
            self._refresh()
        elif self.monitor and self.monitor.revision != self._seen_revision:
            self._refresh()

    def _refresh(self):
        if self.monitor:
            self._seen_revision = self.monitor.revision
        if self._current_tab == "daily":
            self._refresh_daily()
        elif self._current_tab == "weekly":
            self._refresh_weekly()
        self._update_pause_button()

    def _refresh_daily(self):
        target = self._view_date.isoformat()
        stats = get_stats(target)
        total = get_daily_total(target)
        hourly = get_hourly_stats(target)

        d = self._view_date
        is_today = d == date.today()
        self.lbl_day.setText("今日" if is_today else _CN_DAY.get(d.weekday(), ""))
        self.lbl_date.setText(f"{d.year}年{d.month}月{d.day}日")

        self._set_total(total)
        self.lbl_apps.setText(f"{len(stats)} 个应用")
        self._populate_list(stats, total)
        self.hourly_chart.set_data(hourly)
        self._update_arrow_state()

    def _refresh_weekly(self):
        d = self._view_date
        week_end = d
        week_start = d - timedelta(days=6)
        week_stats = get_week_stats(week_end.isoformat())
        app_stats = get_week_app_stats(week_end.isoformat())
        week_total = sum(d["total_seconds"] for d in week_stats)

        is_this_week = week_end >= date.today()
        self.lbl_day.setText("近7天")
        self.lbl_date.setText(f"{week_start.month}月{week_start.day}日 - {week_end.month}月{week_end.day}日")
        self._set_total(week_total)
        self.lbl_apps.setText(f"{len(app_stats)} 个应用")

        self.bar_chart.set_data(week_stats, week_end.isoformat())
        self._populate_list(app_stats, week_total)
        self._update_arrow_state()

    def _set_total(self, total):
        context = (self._current_tab, self._view_date)
        animate = context == self._total_context
        self.motion.count(self.lbl_total, total, format_duration_short, animate=animate)
        self._total_context = context

    def _populate_list(self, stats, total):
        self._icon_waiters = {}
        while self.list_layout.count() > 1:
            item = self.list_layout.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()

        if not stats:
            lbl = QLabel("暂无使用数据")
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setFont(_font(13))
            lbl.setStyleSheet(f"color:{MUTED};padding:40px;")
            self.list_layout.insertWidget(0, lbl)
            lbl.show()
            return

        for i, s in enumerate(stats):
            color = APP_COLORS[i % len(APP_COLORS)]
            pct = (s["total_seconds"] / total * 100) if total > 0 else 0
            row = self._make_row(
                s["app_name"], s["display_name"],
                s["total_seconds"], pct, color, s.get("exe_path", ""))
            self.list_layout.insertWidget(self.list_layout.count() - 1, row)
            row.show()

    def _make_row(self, app_name, display_name, seconds, pct, color,
                  exe_path=""):
        row = QFrame()
        row.setObjectName("appRow")
        row.setStyleSheet(
            "QFrame#appRow{background:transparent;border:0;border-radius:10px;}"
            f"QFrame#appRow:hover{{background:{HOVER};}}"
        )
        lay = QHBoxLayout(row)
        lay.setContentsMargins(12, 9, 12, 9)
        lay.setSpacing(6)

        # Icon
        icon_lbl = QLabel()
        icon_lbl.setFixedSize(20, 20)
        key = f"{app_name}|{exe_path}"
        if key in self._icon_cache:
            icon_lbl.setPixmap(self._icon_cache[key])
        else:
            icon_lbl.setText((display_name or app_name)[:1])
            self._icon_waiters.setdefault(key, []).append(icon_lbl)
            self._icon_loader.request(app_name, display_name, exe_path)
        lay.addWidget(icon_lbl)

        # Name + bar
        mid = QVBoxLayout()
        mid.setSpacing(2)
        name_lbl = QLabel(display_name)
        name_lbl.setFont(_font(10))
        name_lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        name_lbl.setToolTip(display_name)
        name_lbl.setStyleSheet(f"color:{TEXT};")
        mid.addWidget(name_lbl)

        bar = QProgressBar()
        bar.setRange(0, 10000)
        bar.setValue(max(0, min(10000, round(pct * 100))))
        bar.setTextVisible(False)
        bar.setFixedHeight(4)
        bar.setStyleSheet(
            f"QProgressBar{{border:0;background:{CHART_BG};border-radius:2px;}}"
            f"QProgressBar::chunk{{background:{color};border-radius:2px;}}"
        )
        mid.addWidget(bar)

        lay.addLayout(mid, 1)

        # Time + pct
        right = QVBoxLayout()
        right.setSpacing(2)
        time_lbl = QLabel(format_duration_short(seconds))
        time_lbl.setFont(_font(10, True))
        time_lbl.setStyleSheet(f"color:{TEXT};")
        time_lbl.setAlignment(Qt.AlignRight)
        pct_lbl = QLabel(f"{pct:.1f}%")
        pct_lbl.setFont(_font(9))
        pct_lbl.setStyleSheet(f"color:{MUTED};")
        pct_lbl.setAlignment(Qt.AlignRight)
        right.addWidget(time_lbl)
        right.addWidget(pct_lbl)
        lay.addLayout(right)
        detail_btn = QPushButton("查看时段")
        detail_btn.setCursor(Qt.PointingHandCursor)
        detail_btn.setStyleSheet(button_style("quiet"))
        detail_btn.clicked.connect(
            lambda checked=False, name=app_name: self._show_app_details(name)
        )
        lay.addWidget(detail_btn)

        return row

    def _on_icon_loaded(self, key, image):
        self._icon_loader.acknowledge(key)
        pixmap = _pil_to_pixmap(image, 20)
        self._icon_cache[key] = pixmap
        for label in self._icon_waiters.pop(key, []):
            try:
                label.setPixmap(pixmap)
            except RuntimeError:
                pass

    def _show_app_details(self, app_name):
        from app_details import AppDetailsDialog
        dialog = AppDetailsDialog(
            app_name, self._view_date.isoformat(), self.monitor, self
        )
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()


    # ── Actions ───────────────────────────────────────────────

    def _toggle_pause(self):
        if self.monitor is None:
            return
        if self.monitor.is_paused:
            self.monitor.resume()
        else:
            self.monitor.pause()
        self._update_pause_button()

    def _update_pause_button(self):
        paused = bool(self.monitor and self.monitor.is_paused)
        self.btn_pause.setText("继续统计" if paused else "暂停统计")
        self.btn_pause.setStyleSheet(button_style("primary" if paused else "secondary"))

    def _clear_data(self):
        ret = QMessageBox.question(
            self, "确认清空", "确定要清空所有统计数据吗？此操作不可恢复。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ret == QMessageBox.Yes:
            try:
                if self.monitor:
                    self.monitor.clear_data()
                else:
                    clear_all_data()
                self._refresh()
                if self.widget_controller is not None:
                    self.widget_controller.refresh()
            except Exception as exc:
                QMessageBox.warning(self, "清空失败", str(exc))

    def _show_ignore_dialog(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("忽略列表")
        dlg.setMinimumWidth(320)
        dlg.setStyleSheet(
            dialog_style()
        )

        lay = QVBoxLayout(dlg)
        lay.setSpacing(8)

        lbl = QLabel("勾选的应用将不计入统计：")
        lbl.setFont(_font(13))
        lay.addWidget(lbl)

        all_stats = [
            {"app_name": name, "display_name": get_display_name(name)}
            for name in get_known_apps()
        ]
        ignored = get_ignored_apps()
        app_scroll = QScrollArea()
        app_scroll.setWidgetResizable(True)
        app_content = QWidget()
        app_layout = QVBoxLayout(app_content)
        dlg.resize(420, 480)
        for s in all_stats:
            cb = QLabel(s["display_name"])
            cb.setFont(_font(13))
            cb_name = s["app_name"]
            is_ignored = cb_name.lower() in ignored
            toggle_btn = QPushButton("已忽略" if is_ignored else "忽略")
            toggle_btn.setFixedHeight(28)
            toggle_btn.setStyleSheet(
                f"QPushButton{{background:{RED if is_ignored else CARD};"
                f"color:{'white' if is_ignored else TEXT};border:none;border-radius:6px;"
                f"padding:0 12px;font-size:12px;}}")
            row = QHBoxLayout()
            row.addWidget(cb)
            row.addStretch()
            row.addWidget(toggle_btn)

            def make_toggle(name, btn, is_ign):
                def toggle():
                    nonlocal is_ign
                    is_ign = name.lower() in get_ignored_apps()
                    if is_ign:
                        remove_ignored_app(name)
                        is_ign = False
                        btn.setText("忽略")
                        btn.setStyleSheet(
                            f"QPushButton{{background:{CARD};color:{TEXT};"
                            f"border:none;border-radius:6px;"
                            f"padding:0 12px;font-size:12px;}}")
                    else:
                        add_ignored_app(name)
                        is_ign = True
                        btn.setText("已忽略")
                        btn.setStyleSheet(
                            f"QPushButton{{background:{RED};color:white;"
                            f"border:none;border-radius:6px;"
                            f"padding:0 12px;font-size:12px;}}")
                return toggle

            toggle_btn.clicked.connect(make_toggle(cb_name, toggle_btn, is_ignored))
            app_layout.addLayout(row)
        app_layout.addStretch()
        app_scroll.setWidget(app_content)
        lay.addWidget(app_scroll)

        btn_box = QPushButton("关闭")
        btn_box.setStyleSheet(
            f"QPushButton{{background:{CARD};color:{GRAY};border:none;"
            f"border-radius:8px;padding:8px 24px;font-size:12px;}}"
            f"QPushButton:hover{{color:{TEXT};}}")
        btn_box.clicked.connect(dlg.close)
        lay.addWidget(btn_box, alignment=Qt.AlignCenter)

        try:
            dlg.exec()
        finally:
            dlg.deleteLater()
