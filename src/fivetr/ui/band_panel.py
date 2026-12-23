"""Band quick-select strip."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

# (label, FT8 calling frequency in Hz) — where each button parks VFO-A.
BANDS: list[tuple[str, int]] = [
    ("160", 1_840_000), ("80", 3_573_000), ("60", 5_357_000), ("40", 7_074_000),
    ("30", 10_136_000), ("20", 14_074_000), ("17", 18_100_000), ("15", 21_074_000),
    ("12", 24_915_000), ("10", 28_074_000), ("6", 50_313_000),
]


class BandPanel(QWidget):
    """Row of band buttons; emits ``band_selected(hz)``."""

    band_selected = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        caption = QLabel("Band")
        caption.setProperty("muted", True)
        layout.addWidget(caption)
        for label, hz in BANDS:
            btn = QPushButton(label)
            btn.setProperty("chip", True)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setToolTip(f"{label} m — {hz / 1e6:.3f} MHz")
            btn.clicked.connect(lambda _=False, f=hz: self.band_selected.emit(f))
            layout.addWidget(btn)
        layout.addStretch()
