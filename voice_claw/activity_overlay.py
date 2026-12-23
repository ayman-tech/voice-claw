"""Small, non-interactive view of Donna's active voice turn."""

from math import sin, tau

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget


VOICE_STATE_COLORS = {
    "listening": "#4ae4b2",
    "thinking": "#ffbe58",
    "speaking": "#bf92ff",
}


class ActivityOverlay(QWidget):
    def __init__(self):
        flags = (
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTransparentForInput
        )
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setFixedSize(162, 48)
        self._state = ""
        self._frame = 0
        self._screen = None
        self._timer = QTimer(self, interval=33)
        self._timer.timeout.connect(self._tick)
        QGuiApplication.instance().screenRemoved.connect(self._screen_removed)

    def set_state(self, state):
        self._state = state
        if state not in VOICE_STATE_COLORS:
            self._timer.stop()
            self.hide()
            return
        if not self.isVisible():
            self._place(QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen())
            self._timer.start()
            self.show()
        self._frame = 0
        self.setAccessibleName(f"Donna is {state}")
        self.update()

    def _place(self, screen):
        if self._screen is not None:
            self._screen.availableGeometryChanged.disconnect(self._position)
        self._screen = screen
        if screen is not None:
            screen.availableGeometryChanged.connect(self._position)
            self._position(screen.availableGeometry())

    def _position(self, available):
        self.move(available.x() + available.width() - self.width() - 18, available.y() + 14)

    def _screen_removed(self, screen):
        if screen is self._screen:
            self._place(QGuiApplication.primaryScreen())

    def _tick(self):
        self._frame = (self._frame + 1) % 120
        self.update()

    def paintEvent(self, _event):
        if self._state not in VOICE_STATE_COLORS:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#4c5266"), 1))
        painter.setBrush(QColor(15, 17, 27, 242))
        painter.drawRoundedRect(QRectF(0.5, 0.5, 161, 47), 24, 24)

        color = QColor(VOICE_STATE_COLORS[self._state])
        center = QPointF(26, 24)
        if self._state == "speaking":
            pen = QPen(color, 2.5)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            for index in range(5):
                height = 2 + (1 - abs(index - 2) / 3) * (4 + 4 * sin(self._frame * tau / 30 + index))
                x = center.x() - 10 + index * 5
                painter.drawLine(QPointF(x, 24 - height), QPointF(x, 24 + height))
        else:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            if self._state == "listening":
                phase = (self._frame % 40) / 40
                for offset in (0, 0.5):
                    pulse = (phase + offset) % 1
                    ring = QColor(color)
                    ring.setAlphaF((1 - pulse) * 0.7)
                    painter.setPen(QPen(ring, 1))
                    radius = 8 + pulse * 9
                    painter.drawEllipse(center, radius, radius)
            else:
                pen = QPen(color, 1.5)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                painter.drawArc(QRectF(14, 12, 24, 24), self._frame * 48, 135 * 16)
            glow = QRadialGradient(center, 6)
            glow.setColorAt(0, color.lighter(145))
            glow.setColorAt(1, color)
            painter.setBrush(glow)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(center, 5.5, 5.5)

        painter.setPen(QColor("#f0f1f9"))
        font = painter.font()
        font.setPixelSize(14)
        painter.setFont(font)
        painter.drawText(QRectF(49, 0, 104, 48), Qt.AlignmentFlag.AlignVCenter, self._state.capitalize())
