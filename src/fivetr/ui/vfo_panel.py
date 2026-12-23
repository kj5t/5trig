"""VFO panel: both VFO cards, the split toggle and the TX-offset shortcuts.

Split is always *receive on VFO-A, transmit on VFO-B*.  The panel only reports what
the operator asked for; MainWindow turns that into CAT commands.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..cat.base import VFO, Band, RadioState
from . import theme
from .freq_display import FreqDisplay
from .tune_dial import TuneDial

# TX offsets (kHz) relative to the RX frequency: "up 1, up 2 ..." is how DX pileups are worked.
OFFSETS_KHZ = (-5, -1, 1, 2, 3, 5, 10)

# Dial step sizes in Hz.
DIAL_STEPS = (10, 50, 100, 500, 1000)
DEFAULT_DIAL_STEP = 100


def b_needs_sync(a_hz: int, b_hz: int) -> bool:
    """True if VFO-B sits on another band than VFO-A.

    Switching split on in that state would transmit on whatever B was last left on, so the
    caller copies A into B first.
    """
    return Band.from_hz(a_hz) != Band.from_hz(b_hz) or b_hz <= 0


def offset_text(a_hz: int, b_hz: int, split: bool) -> tuple[str, str]:
    """(text, colour) for the readout under the cards."""
    if not split:
        return "Simplex — TX follows RX", theme.MUTED
    if Band.from_hz(a_hz) != Band.from_hz(b_hz):
        return "⚠ TX is on a different band than RX", theme.WARN
    delta = b_hz - a_hz
    if delta == 0:
        return "Split on — TX = RX", theme.TX
    return f"TX = RX {delta / 1000:+.2f} kHz", theme.TX


class VfoPanel(QFrame):
    freq_entered = Signal(object, int)     # (VFO, Hz)
    split_toggled = Signal(bool)
    copy_requested = Signal()              # A -> B
    swap_requested = Signal()              # A <-> B
    tx_freq_requested = Signal(int)        # Hz for VFO-B (also enables split)
    dial_tuned = Signal(object, int)       # (VFO, signed Hz change) from the tuning knob

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        self._a_hz = 0
        self._b_hz = 0
        self._split = False

        self._card_a = FreqDisplay()
        self._card_a.set_vfo_label("VFO A")
        self._card_a.freq_entered.connect(lambda hz: self.freq_entered.emit(VFO.A, hz))
        self._card_b = FreqDisplay()
        self._card_b.set_vfo_label("VFO B")
        self._card_b.freq_entered.connect(lambda hz: self.freq_entered.emit(VFO.B, hz))

        self._split_btn = QPushButton("SPLIT")
        self._split_btn.setObjectName("splitBtn")
        self._split_btn.setCheckable(True)
        self._split_btn.setToolTip("Split on/off: receive on A, transmit on B   (Ctrl+S)")
        self._split_btn.clicked.connect(self.split_toggled)

        copy_btn = self._chip("A=B", "Copy VFO A into VFO B   (Ctrl+E)")
        copy_btn.clicked.connect(self.copy_requested)
        swap_btn = self._chip("A⇄B", "Swap VFO A and VFO B   (Ctrl+J)")
        swap_btn.clicked.connect(self.swap_requested)

        centre = QVBoxLayout()
        centre.setSpacing(6)
        centre.addStretch()
        centre.addWidget(self._split_btn)
        pair = QHBoxLayout()
        pair.setSpacing(4)
        pair.addWidget(copy_btn)
        pair.addWidget(swap_btn)
        centre.addLayout(pair)
        centre.addStretch()

        cards = QHBoxLayout()
        cards.setSpacing(10)
        cards.addWidget(self._card_a, 1)
        cards.addLayout(centre)
        cards.addWidget(self._card_b, 1)

        # Offset shortcuts + readout
        offsets = QHBoxLayout()
        offsets.setSpacing(4)
        caption = QLabel("TX offset")
        caption.setProperty("muted", True)
        offsets.addWidget(caption)
        self._offset_btns: list[QPushButton] = []
        for khz in OFFSETS_KHZ:
            btn = self._chip(f"{khz:+d}", f"Set TX {khz:+d} kHz from RX and switch split on")
            btn.clicked.connect(lambda _=False, k=khz: self._request_offset(k))
            offsets.addWidget(btn)
            self._offset_btns.append(btn)
        self._offset_caption = caption
        offsets.addStretch()
        self._readout = QLabel("")
        self._readout.setObjectName("offsetReadout")
        offsets.addWidget(self._readout)

        left = QVBoxLayout()
        left.setSpacing(6)
        left.addLayout(cards)
        left.addLayout(offsets)

        root = QHBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 8)
        root.setSpacing(12)
        root.addLayout(left, 1)
        root.addLayout(self._build_dial())

        self._refresh_roles()

    def _build_dial(self) -> QVBoxLayout:
        self._dial_step = DEFAULT_DIAL_STEP
        self._dial_vfo = VFO.A
        self._dial = TuneDial()
        self._dial.stepped.connect(self._on_dial)

        col = QVBoxLayout()
        col.setSpacing(4)
        col.addWidget(self._dial, 0, Qt.AlignmentFlag.AlignHCenter)

        self._dial_extras = QWidget()
        extras = QVBoxLayout(self._dial_extras)
        extras.setContentsMargins(0, 0, 0, 0)
        extras.setSpacing(4)
        target = QHBoxLayout()
        target.setSpacing(2)
        self._target_group = QButtonGroup(self)
        for vfo, tip in ((VFO.A, "Dial tunes VFO A (receive)"), (VFO.B, "Dial tunes VFO B (transmit in split)")):
            btn = self._chip(f"VFO {vfo.name}", tip)
            btn.setCheckable(True)
            btn.setChecked(vfo == VFO.A)
            btn.clicked.connect(lambda _=False, v=vfo: setattr(self, "_dial_vfo", v))
            self._target_group.addButton(btn)
            target.addWidget(btn)
        extras.addLayout(target)

        steps = QHBoxLayout()
        steps.setSpacing(2)
        self._step_group = QButtonGroup(self)
        for hz in DIAL_STEPS:
            label = f"{hz // 1000}k" if hz >= 1000 else str(hz)
            btn = self._chip(label, f"Dial step {hz} Hz per click")
            btn.setCheckable(True)
            btn.setChecked(hz == DEFAULT_DIAL_STEP)
            btn.setMinimumWidth(0)
            btn.clicked.connect(lambda _=False, h=hz: setattr(self, "_dial_step", h))
            self._step_group.addButton(btn)
            steps.addWidget(btn)
        extras.addLayout(steps)
        col.addWidget(self._dial_extras)
        col.addStretch()
        return col

    def set_compact(self, compact: bool) -> None:
        """Small windows: smaller dial, no step/target chips (keys and the wheel still work)."""
        self._dial.set_compact(compact)
        self._dial_extras.setVisible(not compact)
        for card in (self._card_a, self._card_b):
            card.setMinimumHeight(70 if compact else 92)
        for w in (*self._offset_btns, self._offset_caption):
            w.setVisible(not compact)

    def _on_dial(self, detents: int) -> None:
        self.dial_tuned.emit(self._dial_vfo, detents * self._dial_step)

    def show_pending(self, vfo: VFO, hz: int) -> None:
        (self._card_a if vfo == VFO.A else self._card_b).show_pending(hz)

    @staticmethod
    def _chip(text: str, tip: str) -> QPushButton:
        btn = QPushButton(text)
        btn.setProperty("chip", True)
        btn.setToolTip(tip)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        return btn

    # ------------------------------------------------------------------

    def _request_offset(self, khz: int) -> None:
        if self._a_hz > 0:
            self.tx_freq_requested.emit(self._a_hz + khz * 1000)

    def update_state(self, state: RadioState) -> None:
        self._a_hz, self._b_hz, self._split = state.vfo_a_hz, state.vfo_b_hz, state.split
        self._card_a.set_freq(state.vfo_a_hz)
        self._card_b.set_freq(state.vfo_b_hz)
        self._card_a.set_vfo_label(f"VFO A · {state.mode.name.replace('_', '-')}")
        self._card_a.set_transmitting(state.ptt and not state.split)
        self._card_b.set_transmitting(state.ptt and state.split)
        self._split_btn.setChecked(state.split)
        self._refresh_roles()

    def _refresh_roles(self) -> None:
        if self._split:
            self._card_a.set_role("RX", theme.RX, lit=True)
            self._card_b.set_role("TX", theme.TX, lit=True)
        else:
            self._card_a.set_role("RX · TX", theme.ACCENT, lit=True)
            self._card_b.set_role("STANDBY", theme.MUTED, lit=False, dim=True)
        text, colour = offset_text(self._a_hz, self._b_hz, self._split)
        self._readout.setText(text)
        self._readout.setStyleSheet(f"color: {colour};")
