"""One protected gray material shared by the window and its content."""
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame

BG = "#D3D3D3"
CARD = "rgba(244,246,248,150)"
HOVER = "rgba(192,204,220,150)"
BORDER = "#B7BDC4"
ACCENT = "#3677D7"
BLUE_LT = "#528DE1"
TEXT = "#1D2533"
GRAY = "#505B6A"
MUTED = "#606B7A"
CHART_BG = "#AEBACA"
GREEN = "#43836B"
RED = "#C64E58"


class GlassSurface(QFrame):
    """Opaque neutral tint keeps desktop text out, regardless of DWM support."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("glassSurface")
        self._glass_active = False
        self.setFrameShape(QFrame.NoFrame)

    def set_glass_active(self, active):
        self._glass_active = bool(active)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        # The entire client area uses one material. Native backdrop acceptance
        # alone does not guarantee blur on a translucent Qt window, so content
        # must never rely on it to obscure text behind the application.
        p.setBrush(QColor(BG))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(self.rect()), 8, 8)


class GlassCard(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("glassCard")
        self.setFrameShape(QFrame.NoFrame)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        # Cards delineate groups without introducing another material layer.
        p.setBrush(Qt.NoBrush)
        border = QColor(BORDER)
        border.setAlpha(210)
        p.setPen(QPen(border, 1))
        p.drawRoundedRect(rect, 18, 18)


def button_style(role="secondary", active=False):
    radius, padding = (11, "7px 14px")
    if role == "navigation":
        # Tint the same protected gray material instead of laying a bright
        # white plate over it. Keep selection visible through text and outline.
        background = "rgba(176,184,195,105)" if active else "transparent"
        color = ACCENT if active else GRAY
        border = "rgba(144,155,171,150)" if active else "transparent"
    elif role == "tab":
        background = "rgba(255,255,255,235)" if active else "transparent"
        color = ACCENT if active else GRAY
        border = "rgba(199,215,238,180)" if active else "transparent"
    elif role == "primary" or active:
        background, color, border = ACCENT, "white", ACCENT
    elif role == "quiet":
        background, color, border = "transparent", GRAY, "transparent"
        padding = "5px 9px"
    else:
        background, color, border = CARD, TEXT, "rgba(210,221,235,170)"
    hover = BLUE_LT if role == "primary" else HOVER
    pressed = "#2B66BC" if role == "primary" else "rgba(204,221,244,205)"
    if role == "navigation":
        hover = "rgba(170,180,193,85)"
        pressed = "rgba(153,165,182,120)"
    hover_color = "white" if role == "primary" else ACCENT
    pressed_padding = "6px 9px 4px 9px" if role == "quiet" else "8px 14px 6px 14px"
    return (
        f"QPushButton{{background:{background};color:{color};border:1px solid {border};"
        f"border-radius:{radius}px;padding:{padding};font-size:12px;}}"
        f"QPushButton:hover{{background:{hover};color:{hover_color};}}"
        f"QPushButton:pressed{{background:{pressed};padding:{pressed_padding};}}"
        f"QPushButton:focus{{border-color:{ACCENT};}}"
        f"QPushButton:disabled{{color:{MUTED};background:rgba(235,240,247,130);"
        "border-color:transparent;}}"
    )


def dialog_style():
    return (
        f"QDialog{{background:{BG};}}"
        f"QLabel{{color:{TEXT};background:transparent;}}"
        "QScrollArea,QScrollArea>QWidget>QWidget{background:transparent;border:0;}"
        f"QDateEdit,QComboBox{{background:rgba(255,255,255,215);color:{TEXT};"
        f"border:1px solid {BORDER};border-radius:9px;padding:6px 10px;}}"
        f"QCheckBox{{color:{TEXT};spacing:8px;background:transparent;}}"
        f"QCheckBox::indicator{{width:16px;height:16px;border-radius:5px;"
        f"border:1px solid {BORDER};background:rgba(255,255,255,230);}}"
        f"QCheckBox::indicator:checked{{background:{ACCENT};border-color:{ACCENT};}}"
        f"QSlider::groove:horizontal{{background:{CHART_BG};height:4px;border-radius:2px;}}"
        f"QSlider::handle:horizontal{{background:{ACCENT};width:14px;height:14px;"
        "border-radius:7px;margin:-5px 0;}}"
    )
