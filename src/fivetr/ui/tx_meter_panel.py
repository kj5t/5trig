"""TX safety readout: forward power, SWR (with peak hold) and ALC.

Meant to be glanced at while operating remotely.  SWR peaks are held for a
few seconds because CW elements and the poll interval mean the live value
flickers; a banner goes red when the held peak crosses ``SWR_HIGH``.
"""

from __future__ import annotations

import time

from PySide6.QtWidgets import QHBoxLayout, QLabel, QProgressBar, QVBoxLayout, QWidget

from ..cat.base import Meters, RadioState
from ..cat.meter_cal import SWR_HIGH, SWR_WARN, swr_from_raw, watts_from_raw

PEAK_HOLD_S = 5.0
_COLORS = {"ok": "#00AA44", "warn": "#DDAA00", "high": "#CC2200"}


def swr_level(swr: float) -> str:
    return "high" if swr >= SWR_HIGH else "warn" if swr >= SWR_WARN else "ok"


class TxMeterPanel(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._peak_swr = 1.0
        self._peak_at = float("-inf")

        self._banner = QLabel("")
        self._banner.setFixedHeight(20)
        self._banner.setStyleSheet("color:#888; font-family:monospace;")

        self._po_bar, self._po_txt = self._make_bar(100)
        self._swr_bar, self._swr_txt = self._make_bar(100)
        self._alc_bar, self._alc_txt = self._make_bar(255)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        lay.addWidget(self._banner)
        for name, bar, txt in (
            ("PWR", self._po_bar, self._po_txt),
            ("SWR", self._swr_bar, self._swr_txt),
            ("ALC", self._alc_bar, self._alc_txt),
        ):
            row = QHBoxLayout()
            lab = QLabel(name)
            lab.setFixedWidth(34)
            lab.setStyleSheet("color:#888; font-family:monospace;")
            row.addWidget(lab)
            row.addWidget(bar, 1)
            row.addWidget(txt)
            lay.addLayout(row)

    @staticmethod
    def _make_bar(maximum: int) -> tuple[QProgressBar, QLabel]:
        bar = QProgressBar()
        bar.setRange(0, maximum)
        bar.setTextVisible(False)
        bar.setFixedHeight(12)
        txt = QLabel("")
        txt.setFixedWidth(110)
        txt.setStyleSheet("font-family:monospace;")
        return bar, txt

    @staticmethod
    def _color_bar(bar: QProgressBar, level: str) -> None:
        bar.setStyleSheet(
            f"QProgressBar{{background:#1A2030;border:1px solid #333;}}"
            f"QProgressBar::chunk{{background:{_COLORS[level]};}}"
        )

    def update_state(self, state: RadioState, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        mv = state.meter_values
        po_raw = mv.get(Meters.POWER, 0.0) * 255
        swr_raw = mv.get(Meters.SWR, 0.0) * 255
        alc_raw = mv.get(Meters.ALC, 0.0) * 255

        watts = watts_from_raw(po_raw)
        self._po_bar.setValue(int(min(100, watts)))
        self._color_bar(self._po_bar, "ok")
        self._po_txt.setText(f"~{watts:3.0f} W" if po_raw > 0 else "RX")

        transmitting = po_raw > 0
        if transmitting:
            swr = swr_from_raw(swr_raw)
            if swr >= self._peak_swr or now - self._peak_at > PEAK_HOLD_S:
                self._peak_swr, self._peak_at = swr, now
        elif now - self._peak_at > PEAK_HOLD_S:
            self._peak_swr = 1.0
        held = self._peak_swr
        level = swr_level(held)
        # bar: 1.0..4.0 across the width
        self._swr_bar.setValue(int(min(100, max(0.0, (held - 1.0) / 3.0 * 100))))
        self._color_bar(self._swr_bar, level)
        self._swr_txt.setText(f"{held:4.1f}:1 peak" if now - self._peak_at <= PEAK_HOLD_S else "--")

        self._alc_bar.setValue(int(alc_raw))
        self._color_bar(self._alc_bar, "warn" if alc_raw > 160 else "ok")
        self._alc_txt.setText(f"{alc_raw / 255 * 100:3.0f}%" if transmitting else "")

        if level == "high" and now - self._peak_at <= PEAK_HOLD_S:
            self._banner.setText(f"⚠ HIGH SWR {held:.1f}:1 — STOP TX, CHECK ANTENNA/TUNER")
            self._banner.setStyleSheet(
                "background:#CC2200;color:white;font-weight:bold;font-family:monospace;"
            )
        elif level == "warn" and now - self._peak_at <= PEAK_HOLD_S:
            self._banner.setText(f"SWR {held:.1f}:1 elevated")
            self._banner.setStyleSheet("background:#DDAA00;color:black;font-family:monospace;")
        else:
            self._banner.setText("TX meters (power approximate)" if not transmitting else "TX")
            self._banner.setStyleSheet("color:#888;font-family:monospace;")
