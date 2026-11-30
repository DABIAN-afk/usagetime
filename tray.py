import logging

from PySide6.QtWidgets import QSystemTrayIcon, QMenu, QMessageBox, QApplication
from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon, QImage, QPixmap

from autostart import is_autostart_enabled, toggle_autostart
from generate_icon import build_icon_image


def _create_tray_icon():
    """Use the same antialiased circular crop as the executable icon."""
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        image = build_icon_image(size)
        rgba = image.tobytes("raw", "RGBA")
        qimage = QImage(rgba, size, size, size * 4, QImage.Format_RGBA8888)
        icon.addPixmap(QPixmap.fromImage(qimage))
    return icon


class TrayApp(QSystemTrayIcon):
    def __init__(self, monitor, parent=None):
        super().__init__(parent)
        self.monitor = monitor
        self.dashboard = None
        from desktop_widget import DesktopWidgetController
        self.widget_controller = DesktopWidgetController(monitor, self)
        self.widget_controller.errorOccurred.connect(self._widget_error)
        QApplication.instance().aboutToQuit.connect(self.widget_controller.shutdown)
        QTimer.singleShot(0, self.widget_controller.restore)

        self.setIcon(_create_tray_icon())
        self.setToolTip("屏幕时间统计")

        menu = QMenu()

        act_show = menu.addAction("查看统计")
        act_show.triggered.connect(self._show_dashboard)

        self.act_pause = menu.addAction("暂停统计")
        self.act_pause.triggered.connect(self._toggle_pause)

        self.act_autostart = menu.addAction("开机自启")
        self.act_autostart.setCheckable(True)
        self.act_autostart.setChecked(is_autostart_enabled())
        self.act_autostart.triggered.connect(self._toggle_autostart)

        menu.addSeparator()

        act_quit = menu.addAction("退出")
        act_quit.triggered.connect(self._quit)

        menu.aboutToShow.connect(self._sync_actions)
        self.setContextMenu(menu)
        self.activated.connect(self._on_activated)

    def _show_dashboard(self):
        if self.dashboard is None:
            from dashboard import Dashboard
            self.dashboard = Dashboard(self.monitor, widget_controller=self.widget_controller)
        self.dashboard.showNormal()
        self.dashboard.raise_()
        self.dashboard.activateWindow()
        logging.getLogger(__name__).info("Dashboard shown")
        # Render the window before doing refresh work.
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, self._refresh_dashboard)

    def _refresh_dashboard(self):
        self.monitor.checkpoint()
        self.dashboard._refresh()
        self.widget_controller.refresh()

    def _sync_actions(self):
        self.act_pause.setText("继续统计" if self.monitor.is_paused else "暂停统计")
        self.act_autostart.setChecked(is_autostart_enabled())

    def _toggle_pause(self):
        if self.monitor.is_paused:
            self.monitor.resume()
            self.act_pause.setText("暂停统计")
        else:
            self.monitor.pause()
            self.act_pause.setText("继续统计")
        self.widget_controller.refresh()

    def _widget_error(self, message):
        logging.getLogger(__name__).warning('Desktop widget: %s', message)
        if self.dashboard is not None and self.dashboard.isVisible():
            QMessageBox.warning(self.dashboard, "桌面小组件", message)
        else:
            self.showMessage("桌面小组件", message, QSystemTrayIcon.Warning)

    def _toggle_autostart(self):
        try:
            self.act_autostart.setChecked(toggle_autostart())
        except Exception as exc:
            self._sync_actions()
            QMessageBox.warning(None, "设置失败", str(exc))

    def _on_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self._show_dashboard()

    def _quit(self):
        if not self.monitor.stop():
            QMessageBox.warning(
                self.dashboard, "记录暂未保存",
                "数据库暂时无法写入，记录仍保留在内存中。请检查磁盘后重试退出。"
            )
            self.monitor.start()
            return
        if self.dashboard:
            self.dashboard.close()
        self.widget_controller.shutdown()
        from PySide6.QtWidgets import QApplication
        QApplication.quit()
