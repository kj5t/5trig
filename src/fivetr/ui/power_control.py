"""TX power control: slider, ±5/±10 W chips and a readout.

The slider commits on release (not on every tick), the wheel is ignored so scrolling past
the card can't change your power, and the radio's own value is ignored for a moment after we
set one so it doesn't snap back before the radio has caught up.
"""

from __future__ import annotations

import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout, QWidget

from ..cat.base import RadioState
from ..cat.power import MIN_POWER_W

HOLD_OFF_S = 1.5
STEPS = (-10, -5, 5, 10)


class _NoWheelSlider(QSlider):
    def wheelEvent(self, event) -> None:
        event.ignore()


class PowerControl(QWidget):
    power_requested = Signal(int)      # watts

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._watts: int | None = None
        self._hold_until = 0.0
        self._max = 100

        self._title = QLabel("TX power")
        self._title.setProperty("muted", True)
        self._readout = QLabel("— W")
        self._readout.setStyleSheet("font-weight: bold;")
        self._readout.setMinimumWidth(52)
        self._readout.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self._slider = _NoWheelSlider(Qt.Orientation.Horizontal)
        self._slider.setRange(MIN_POWER_W, self._max)
        self._slider.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self._slider.valueChanged.connect(self._on_slider_value)
        self._slider.sliderReleased.connect(lambda: self._request(self._slider.value()))

        head = QHBoxLayout()
        head.addWidget(self._title)
        head.addStretch()
        head.addWidget(self._readout)

        chips = QHBoxLayout()
        chips.setSpacing(3)
        self._chips: list[QPushButton] = []
        for d in STEPS:
            b = QPushButton(f"{d:+d}")
            b.setProperty("chip", True)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setToolTip(f"{d:+d} W")
            b.clicked.connect(lambda _=False, step=d: self.step(step))
            chips.addWidget(b)
            self._chips.append(b)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        lay.addLayout(head)
        lay.addWidget(self._slider)
        lay.addLayout(chips)
        self._set_enabled(False)

    # ------------------------------------------------------------------

    def set_max(self, watts: int) -> None:
        self._max = watts
        self._slider.setMaximum(watts)

    def step(self, delta: int) -> None:
        if self._watts is None:
            return
        self._request(self._watts + delta)

    def _request(self, watts: int) -> None:
        watts = max(MIN_POWER_W, min(self._max, int(watts)))
        self._show(watts)
        self._hold_until = time.monotonic() + HOLD_OFF_S
        self.power_requested.emit(watts)

    def _on_slider_value(self, value: int) -> None:
        if self._slider.isSliderDown():          # dragging: show it, commit on release
            self._readout.setText(f"{value} W")

    def update_state(self, state: RadioState) -> None:
        if state.tx_power_w is None:
            self._set_enabled(False)
            return
        self._set_enabled(True)
        if time.monotonic() < self._hold_until or self._slider.isSliderDown():
            return
        self._show(state.tx_power_w)

    def _show(self, watts: int) -> None:
        self._watts = watts
        self._readout.setText(f"{watts} W")
        self._slider.blockSignals(True)
        self._slider.setValue(watts)
        self._slider.blockSignals(False)

    def _set_enabled(self, on: bool) -> None:
        for w in (self._slider, *self._chips):
            w.setEnabled(on)
        if not on:
            self._watts = None
            self._readout.setText("— W")
