"""On-screen tuning knob: drag around the rim, or use the wheel, to spin a VFO.

The dial only counts detents.  ``stepped(n)`` carries a signed number of detents since the last
signal; the caller multiplies by the tuning step.  Clockwise is up in frequency.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QSizePolicy, QWidget

from . import theme

DETENT_DEG = 6.0          # 60 detents per turn
TICKS = 24


def angle_delta(prev: float, now: float) -> float:
    """Shortest signed difference between two angles in degrees (-180, 180]."""
    d = (now - prev + 180.0) % 360.0 - 180.0
    return 180.0 if d == -180.0 else d


class TuneDial(QWidget):
    stepped = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._angle = 0.0            # visual rotation, degrees clockwise
        self._last_pointer: float | None = None
        self._residue = 0.0          # degrees not yet turned into a detent
        self.setFixedSize(104, 104)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setToolTip("Drag around the knob or scroll to tune.  ←/→ when focused, Shift = ×10")

    def set_compact(self, compact: bool) -> None:
        size = 80 if compact else 104
        self.setFixedSize(size, size)

    # --- input ---------------------------------------------------------

    def _pointer_angle(self, pos: QPointF) -> float:
        c = self.rect().center()
        return math.degrees(math.atan2(pos.y() - c.y(), pos.x() - c.x()))

    def turn(self, degrees: float) -> None:
        """Rotate the knob; emits whole detents."""
        self._angle = (self._angle + degrees) % 360.0
        self._residue += degrees
        n = int(self._residue / DETENT_DEG)
        if n:
            self._residue -= n * DETENT_DEG
            self.stepped.emit(n)
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._last_pointer = self._pointer_angle(event.position())
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.setFocus()

    def mouseMoveEvent(self, event) -> None:
        if self._last_pointer is None:
            return
        now = self._pointer_angle(event.position())
        self.turn(angle_delta(self._last_pointer, now))
        self._last_pointer = now

    def mouseReleaseEvent(self, event) -> None:
        self._last_pointer = None
        self._residue = 0.0
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        if delta:
            self.turn(DETENT_DEG * (1 if delta > 0 else -1) * max(1, abs(delta) // 120))
        event.accept()

    def keyPressEvent(self, event) -> None:
        mult = 10 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
        if event.key() in (Qt.Key.Key_Right, Qt.Key.Key_Up):
            self.turn(DETENT_DEG * mult)
        elif event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Down):
            self.turn(-DETENT_DEG * mult)
        else:
            super().keyPressEvent(event)

    # --- paint ---------------------------------------------------------

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QPointF(self.width() / 2, self.height() / 2)
        r = min(self.width(), self.height()) / 2 - 3

        # rim ticks turn with the knob
        p.save()
        p.translate(c)
        p.rotate(self._angle)
        p.setPen(QPen(QColor(theme.BORDER), 2))
        for i in range(TICKS):
            p.rotate(360.0 / TICKS)
            p.drawLine(QPointF(0, -r), QPointF(0, -r + 6))
        p.restore()

        face_r = r - 9
        grad = QRadialGradient(c - QPointF(face_r * 0.3, face_r * 0.4), face_r * 1.4)
        grad.setColorAt(0.0, QColor("#2B3743"))
        grad.setColorAt(1.0, QColor(theme.PANEL))
        p.setBrush(grad)
        p.setPen(QPen(QColor(theme.BORDER), 1.5))
        p.drawEllipse(c, face_r, face_r)

        # indicator dot
        a = math.radians(self._angle - 90.0)
        dot = c + QPointF(math.cos(a), math.sin(a)) * (face_r - 9)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.ACCENT))
        p.drawEllipse(dot, 4, 4)
        if self.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(theme.ACCENT), 1))
            p.drawEllipse(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r))
