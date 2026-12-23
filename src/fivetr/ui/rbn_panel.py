"""
Reverse Beacon Network spots panel.

Shows incoming RBN spots in a table with Band, Spotter State and Call filters.
The call filter accepts wildcards (``*`` any run of characters, ``?`` one character),
e.g. ``W1*``, ``K?ABC``, ``*/P``.  Each filter box also accepts several comma- or
space-separated values.  Double-clicking a row tunes the radio to that frequency
(emits ``tune_to(float)`` with Hz).
"""

from __future__ import annotations

from collections import deque

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..rbn.filter import RbnFilter
from ..rbn.spot import RbnSpot

_MAX_ROWS = 200        # rows shown
_MAX_HISTORY = 3000    # spots remembered so a filter change can look back further than the table
_FLUSH_MS = 250        # spots are batched into the table at this interval


class RbnPanel(QWidget):
    """RBN spot table with band / spotter-state / call filters and click-to-tune."""

    tune_to = Signal(float)   # Hz

    _COLUMNS = ["Time", "Call", "Freq (kHz)", "Band", "Mode", "SNR", "WPM", "Type", "Spotter", "State"]
    _FREQ_COL = 2

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._history: deque[RbnSpot] = deque(maxlen=_MAX_HISTORY)   # newest first
        self._pending: list[RbnSpot] = []
        self._filter = RbnFilter()

        layout = QVBoxLayout(self)
        layout.addLayout(self._build_filter_bar())
        layout.addWidget(self._build_table())

        self._flush_timer = QTimer(self)
        self._flush_timer.setInterval(_FLUSH_MS)
        self._flush_timer.timeout.connect(self._flush)
        self._flush_timer.start()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def add_spot(self, spot: RbnSpot) -> None:
        """Queue a spot (call from the RbnClient callback → Qt signal bridge)."""
        self._pending.append(spot)

    # ------------------------------------------------------------------
    # Table updates
    # ------------------------------------------------------------------

    def _flush(self) -> None:
        if not self._pending:
            return
        batch, self._pending = self._pending, []
        # Oldest first so the newest ends up on top after each insert at row 0.
        shown = [s for s in batch if self._filter.matches(s)]
        for s in batch:
            self._history.appendleft(s)
        if not shown:
            return
        self._table.setUpdatesEnabled(False)
        try:
            for s in shown:
                self._insert_row(s, 0)
            excess = self._table.rowCount() - _MAX_ROWS
            for _ in range(max(excess, 0)):
                self._table.removeRow(self._table.rowCount() - 1)
        finally:
            self._table.setUpdatesEnabled(True)

    def _apply_filter(self) -> None:
        self._table.setUpdatesEnabled(False)
        try:
            self._table.setRowCount(0)
            for spot in self._history:
                if self._filter.matches(spot):
                    self._insert_row(spot, self._table.rowCount())
                    if self._table.rowCount() >= _MAX_ROWS:
                        break
        finally:
            self._table.setUpdatesEnabled(True)

    # ------------------------------------------------------------------
    # UI builders
    # ------------------------------------------------------------------

    def _build_filter_bar(self) -> QHBoxLayout:
        layout = QHBoxLayout()

        layout.addWidget(QLabel("Band:"))
        self._band_edit = QLineEdit()
        self._band_edit.setPlaceholderText("20m, 40m")
        self._band_edit.setMaximumWidth(90)
        self._band_edit.textChanged.connect(self._on_filter_changed)
        layout.addWidget(self._band_edit)

        layout.addWidget(QLabel("Spotter State:"))
        self._state_edit = QLineEdit()
        self._state_edit.setPlaceholderText("TX, OK")
        self._state_edit.setMaximumWidth(90)
        self._state_edit.textChanged.connect(self._on_filter_changed)
        layout.addWidget(self._state_edit)

        layout.addWidget(QLabel("Call:"))
        self._call_edit = QLineEdit()
        self._call_edit.setPlaceholderText("W1*, K?ABC, */P")
        self._call_edit.setToolTip("* matches any characters, ? matches one character")
        self._call_edit.setMaximumWidth(150)
        self._call_edit.textChanged.connect(self._on_filter_changed)
        layout.addWidget(self._call_edit)

        clear_btn = QPushButton("Clear Filter")
        clear_btn.clicked.connect(self._on_clear_filter)
        layout.addWidget(clear_btn)
        layout.addStretch()
        return layout

    def _build_table(self) -> QTableWidget:
        self._table = QTableWidget(0, len(self._COLUMNS))
        self._table.setHorizontalHeaderLabels(self._COLUMNS)
        self._table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self._table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.doubleClicked.connect(self._on_row_double_clicked)
        return self._table

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def _on_filter_changed(self) -> None:
        self._filter = RbnFilter.from_text(
            band=self._band_edit.text(),
            state=self._state_edit.text(),
            call=self._call_edit.text(),
        )
        self._apply_filter()

    def _on_clear_filter(self) -> None:
        self._band_edit.clear()
        self._state_edit.clear()
        self._call_edit.clear()

    def _on_row_double_clicked(self, index) -> None:
        item = self._table.item(index.row(), self._FREQ_COL)
        hz = item.data(Qt.ItemDataRole.UserRole) if item else None
        if hz:
            self.tune_to.emit(float(hz))

    # ------------------------------------------------------------------
    # Table helpers
    # ------------------------------------------------------------------

    def _insert_row(self, spot: RbnSpot, at_row: int) -> None:
        self._table.insertRow(at_row)
        t = spot.time_utc
        cells = [
            f"{t[:2]}:{t[2:]}" if len(t) == 4 else t,
            spot.dx_call,
            f"{spot.freq_khz:.2f}",
            spot.band,
            spot.mode,
            str(spot.snr),
            str(spot.wpm) if spot.wpm is not None else "",
            spot.kind,
            spot.skimmer,
            spot.spotter_state,
        ]
        for col, text in enumerate(cells):
            item = QTableWidgetItem(text)
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if spot.mode == "CW":
                item.setForeground(Qt.GlobalColor.yellow)
            elif spot.mode in ("FT8", "FT4"):
                item.setForeground(Qt.GlobalColor.cyan)
            if col == self._FREQ_COL:
                item.setData(Qt.ItemDataRole.UserRole, round(spot.freq_khz * 1000))
            self._table.setItem(at_row, col, item)
