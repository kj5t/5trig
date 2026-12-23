"""
Frequency display widget.

A VFO "card": big monospace readout in MHz · kHz · Hz groups, a role badge
(RX / TX / RX+TX / STANDBY) and a border that lights up in the role colour.

  * click           -> type a frequency
  * mouse wheel     -> step the digit under the pointer (wheel over the kHz digit
                       moves 1 kHz, over the tens of Hz moves 10 Hz, ...)
"""

from __future__ import annotations

import time

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import theme

# After the user changes the frequency, ignore the radio's reported value for this long so
# a poll reply that was already in flight cannot bounce the display back mid-scroll.
HOLD_OFF_S = 0.6
_FONT_FAMILIES = ["DS-Digital", "JetBrains Mono", "DejaVu Sans Mono", "monospace"]
MAX_HZ = 999_999_999


def format_freq(hz: int) -> str:
    """14074000 -> ' 14.074.000' (MHz field padded to 3 so the groups line up)."""
    hz = max(0, min(MAX_HZ, int(hz)))
    return f"{hz // 1_000_000:3d}.{(hz % 1_000_000) // 1_000:03d}.{hz % 1_000:03d}"


def digit_step(text: str, index: int) -> int | None:
    """Place value (Hz) of the digit at ``index`` in a ``format_freq`` string, else None."""
    if not 0 <= index < len(text) or not text[index].isdigit():
        return None
    return 10 ** sum(ch.isdigit() for ch in text[index + 1:])


class FreqDisplay(QWidget):
    """Clickable, wheel-tunable frequency card.

    Emits ``freq_entered(int)`` (Hz) when the user types or scrolls to a new frequency.
    """

    freq_entered = Signal(int)   # Hz

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._hz: int = 0
        self._vfo_label = "VFO A"
        self._role = ""
        self._role_color = QColor(theme.MUTED)
        self._lit = False            # border glows in the role colour
        self._dim = False            # standby VFO
        self._transmitting = False
        self._hold_until = 0.0
        self._text_x0 = 0.0
        self._char_w = 1.0
        self._text = format_freq(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(92)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click to type a frequency; scroll over a digit to tune it")

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def set_freq(self, hz: int) -> None:
        if time.monotonic() < self._hold_until and hz != self._hz:
            return
        if hz != self._hz:
            self._hz = hz
            self.update()

    def show_pending(self, hz: int) -> None:
        """Show a frequency we have asked the radio for, ahead of its confirmation."""
        self._hz = hz
        self._hold_until = time.monotonic() + HOLD_OFF_S
        self.update()

    def set_vfo_label(self, label: str) -> None:
        self._vfo_label = label
        self.update()

    def set_role(self, text: str, color: str, lit: bool, dim: bool = False) -> None:
        self._role, self._role_color = text, QColor(color)
        self._lit, self._dim = lit, dim
        self.update()

    def set_transmitting(self, on: bool) -> None:
        if on != self._transmitting:
            self._transmitting = on
            self.update()

    def freq(self) -> int:
        return self._hz

    # ------------------------------------------------------------------
    # Events
    # ------------------------------------------------------------------

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._open_entry_dialog()

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        if not delta or self._hz <= 0:
            return
        x = event.position().x()
        index = int((x - self._text_x0) // self._char_w) if self._char_w else -1
        step = digit_step(self._text, index) or 1_000
        new_hz = max(0, min(MAX_HZ, self._hz + step * (1 if delta > 0 else -1)))
        if new_hz != self._hz:
            self._apply(new_hz)
        event.accept()

    def _apply(self, hz: int) -> None:
        self._hz = hz
        self._hold_until = time.monotonic() + HOLD_OFF_S
        self.update()
        self.freq_entered.emit(hz)

    def _open_entry_dialog(self) -> None:
        dlg = _FreqEntryDialog(self._hz, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            hz = dlg.result_hz()
            if hz > 0:
                self._apply(hz)

    # ------------------------------------------------------------------
    # Paint
    # ------------------------------------------------------------------

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)

        border = QColor(theme.TX) if self._transmitting else (
            self._role_color if self._lit else QColor(theme.BORDER))
        fill = QColor("#2A1013") if self._transmitting else QColor(theme.PANEL)
        p.setBrush(fill)
        p.setPen(QPen(border, 2 if (self._lit or self._transmitting) else 1))
        p.drawRoundedRect(rect, 8, 8)

        # Small caption row: VFO name left, role badge right
        cap = QFont(self.font())
        cap.setPointSize(9)
        cap.setBold(True)
        p.setFont(cap)
        p.setPen(QColor(theme.MUTED))
        p.drawText(14, 20, self._vfo_label)
        if self._role:
            fm = p.fontMetrics()
            bw = fm.horizontalAdvance(self._role) + 18
            badge = QRectF(rect.right() - bw - 8, rect.top() + 7, bw, 18)
            col = QColor(theme.TX) if self._transmitting else self._role_color
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(col.red(), col.green(), col.blue(), 50 if not self._transmitting else 255))
            p.drawRoundedRect(badge, 9, 9)
            p.setPen(QColor("white") if self._transmitting else col)
            p.drawText(badge, Qt.AlignmentFlag.AlignCenter, self._role)

        # Frequency digits, sized to the card and shrunk until they fit
        self._text = format_freq(self._hz)
        font = QFont()
        font.setFamilies(_FONT_FAMILIES)
        font.setStyleHint(QFont.StyleHint.Monospace)
        font.setBold(True)
        avail_w = rect.width() - 28
        size = max(18, int(self.height() * 0.50))
        while size > 12:
            font.setPixelSize(size)
            p.setFont(font)
            if p.fontMetrics().horizontalAdvance(self._text) <= avail_w:
                break
            size -= 2
        fm = p.fontMetrics()
        self._char_w = fm.horizontalAdvance("0")
        text_w = self._char_w * len(self._text)
        self._text_x0 = rect.right() - 14 - text_w            # right-aligned
        baseline = int(rect.bottom() - 12)
        dim = self._dim and not self._lit
        for i, ch in enumerate(self._text):
            if ch == ".":
                col = QColor("#4A5663")
            elif i < 4:                       # MHz group
                col = QColor("#6A7783") if dim else QColor(theme.ACCENT)
            elif i < 8:                       # kHz group
                col = QColor("#6A7783") if dim else QColor(theme.ACCENT)
            else:                             # Hz group a shade dimmer
                col = QColor("#59656F") if dim else QColor("#1E8FBF")
            p.setPen(col)
            p.drawText(int(self._text_x0 + i * self._char_w), baseline, ch)
        p.end()


class _FreqEntryDialog(QDialog):
    """Simple frequency entry dialog."""

    def __init__(self, current_hz: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Enter Frequency")
        self._hz = 0

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Frequency (MHz):"))
        self._edit = QLineEdit()
        self._edit.setText(f"{current_hz / 1_000_000:.6f}")
        self._edit.selectAll()
        layout.addWidget(self._edit)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._edit.returnPressed.connect(self._on_accept)

    def _on_accept(self) -> None:
        try:
            mhz = float(self._edit.text().replace(",", ".").strip())
            self._hz = int(round(mhz * 1_000_000))
            self.accept()
        except ValueError:
            self._edit.setStyleSheet("border: 1px solid red;")

    def result_hz(self) -> int:
        return self._hz
