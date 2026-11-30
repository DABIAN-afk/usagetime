from datetime import date, datetime

from PySide6.QtCore import QDate, Qt, QTimer
from PySide6.QtWidgets import (
    QDateEdit, QDialog, QHBoxLayout, QHeaderView, QLabel,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from appearance import (
    ACCENT, BORDER, GRAY, MUTED, TEXT,
    GlassSurface, button_style, dialog_style,
)
from storage import get_app_day_details, get_setting
from ui_effects import MotionController, apply_backdrop


def precise_duration(seconds):
    seconds = max(0, round(seconds))
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}小时{minutes}分{secs}秒"
    if minutes:
        return f"{minutes}分{secs}秒"
    return f"{secs}秒"


class AppDetailsDialog(QDialog):
    """Daily total, hourly distribution and the actual uninterrupted intervals."""

    def __init__(self, app_name, target_date, monitor=None, parent=None):
        super().__init__(parent)
        from dashboard import _HourlyChart
        self.app_name = app_name
        self.monitor = monitor
        self._last_date = None
        self.motion = MotionController(
            self, enabled=get_setting("animations_enabled", "1") == "1"
        )
        self.setWindowTitle("应用使用详情")
        self.resize(660, 650)
        self.setMinimumSize(560, 480)
        self.setStyleSheet(
            dialog_style()
            + f"QTableWidget{{border:1px solid {BORDER};border-radius:12px;"
              f"background:transparent;alternate-background-color:rgba(170,180,194,45);"
              f"color:{TEXT};selection-background-color:#E6EFFB;"
              f"selection-color:{TEXT};outline:none;}}"
            + f"QHeaderView::section{{background:rgba(190,196,204,100);color:{GRAY};"
              "border:0;padding:10px 8px;font-size:12px;font-weight:500;}"
            + f"QDateEdit{{color:{TEXT};background:rgba(255,255,255,215);"
              f"border:1px solid {BORDER};border-radius:10px;"
              "padding:6px 10px;font-size:12px;}"
            + f"QDateEdit:focus{{border-color:{ACCENT};}}"
            + "QDateEdit::drop-down{width:25px;border:none;}"
        )
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.surface = GlassSurface()
        outer.addWidget(self.surface)
        material_layout = QVBoxLayout(self.surface)
        material_layout.setContentsMargins(0, 0, 0, 0)
        self.foreground = QWidget()
        self.foreground.setAutoFillBackground(False)
        material_layout.addWidget(self.foreground)
        layout = QVBoxLayout(self.foreground)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(14)
        self.title_label = QLabel()
        self.title_label.setWordWrap(True)
        self.title_label.setStyleSheet(
            f"color:{TEXT};font-size:21px;font-weight:600;background:transparent;"
        )
        layout.addWidget(self.title_label)
        nav = QHBoxLayout()
        nav.setSpacing(8)
        prev = QPushButton("前一天")
        self.next_day = QPushButton("后一天")
        for button in (prev, self.next_day):
            button.setCursor(Qt.PointingHandCursor)
            button.setMinimumHeight(34)
            button.setStyleSheet(button_style())
        self.date_edit = QDateEdit(QDate.fromString(target_date, "yyyy-MM-dd"))
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("yyyy年MM月dd日")
        self.date_edit.setMaximumDate(QDate.currentDate())
        self.date_edit.setMinimumHeight(34)
        prev.clicked.connect(lambda: self._move_day(-1))
        self.next_day.clicked.connect(lambda: self._move_day(1))
        nav.addWidget(prev)
        nav.addWidget(self.date_edit)
        nav.addWidget(self.next_day)
        nav.addStretch()
        layout.addLayout(nav)
        self.total_label = QLabel()
        self.total_label.setStyleSheet(
            f"font-size:27px;color:{ACCENT};font-weight:600;background:transparent;"
        )
        layout.addWidget(self.total_label)
        self.note_label = QLabel()
        self.note_label.setWordWrap(True)
        self.note_label.setStyleSheet(
            f"color:{GRAY};font-size:12px;background:transparent;"
        )
        layout.addWidget(self.note_label)
        self.hourly_chart = _HourlyChart(fixed_labels=True)
        self.hourly_chart.setMinimumHeight(130)
        layout.addWidget(self.hourly_chart)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["开始时间", "结束时间", "本次使用时长"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.viewport().setAutoFillBackground(False)
        self.table.verticalHeader().setDefaultSectionSize(38)
        layout.addWidget(self.table, 1)
        self.empty_label = QLabel("这一天没有该应用的使用记录")
        self.empty_label.setAlignment(Qt.AlignCenter)
        self.empty_label.setStyleSheet(
            f"color:{MUTED};padding:8px;font-size:12px;background:transparent;"
        )
        layout.addWidget(self.empty_label)
        close_btn = QPushButton("关闭")
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.setMinimumHeight(34)
        close_btn.setStyleSheet(button_style())
        close_btn.clicked.connect(self.close)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)
        self.date_edit.dateChanged.connect(self.refresh)
        self.timer = QTimer(self)
        self.timer.setInterval(5000)
        self.timer.timeout.connect(self.refresh)
        self.refresh()

    def _move_day(self, amount):
        candidate = self.date_edit.date().addDays(amount)
        if candidate <= QDate.currentDate():
            self.date_edit.setDate(candidate)

    def refresh(self):
        target = self.date_edit.date().toString("yyyy-MM-dd")
        changed_date = self._last_date is not None and target != self._last_date
        self.motion.set_enabled(get_setting("animations_enabled", "1") == "1")
        if self.monitor and target == date.today().isoformat():
            self.monitor.checkpoint()
        details = get_app_day_details(self.app_name, target)
        self.title_label.setText(details["display_name"])
        self.motion.count(
            self.total_label, details["total_seconds"],
            lambda value: "当天总计  " + precise_duration(value),
            animate=self.isVisible() and self._last_date == target,
        )
        self.note_label.setText(
            "按前台应用统计；连续的保存片段已合并，空闲、暂停和切换产生的间隔保留。"
            + (" 部分旧数据仅保留总量，没有对应时间段。"
               if details["missing_detail_seconds"] > 0.01 else "")
        )
        self.hourly_chart.set_data(details["hourly"])
        self.table.setRowCount(len(details["sessions"]))
        for row, session in enumerate(details["sessions"]):
            values = [
                datetime.fromisoformat(session["start_time"]).strftime("%H:%M:%S"),
                datetime.fromisoformat(session["end_time"]).strftime("%H:%M:%S"),
                precise_duration(session["duration_seconds"]),
            ]
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(row, col, item)
        self.empty_label.setVisible(not details["sessions"])
        self.next_day.setEnabled(self.date_edit.date() < QDate.currentDate())
        self._last_date = target
        if changed_date and self.isVisible():
            self.motion.fade(self.foreground)

    def showEvent(self, event):
        super().showEvent(event)
        self.surface.set_glass_active(apply_backdrop(self))
        self.refresh()
        self.timer.start()
        self.motion.enter(self.foreground)

    def hideEvent(self, event):
        self.timer.stop()
        self.motion.finish()
        super().hideEvent(event)

    def done(self, result):
        self.timer.stop()
        self.motion.finish()
        super().done(result)
