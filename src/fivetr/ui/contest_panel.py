"""CWops CWT entry panel: history auto-fill, live dupe check, scoring.

Keys (like a contest logger): type the call, **Space** jumps to the next field, **Enter**
logs, **Esc** wipes the entry.  Name and number are filled from the history file as soon as
the call is known; anything you type over stays.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..cat.base import RadioState
from ..config.settings import ContestConfig
from ..contest.cwt import (
    CONTEST_ID,
    CwtQso,
    History,
    band_for,
    cabrillo,
    compute_score,
    is_dupe,
)
from ..logging.adif import ADIFLog, QSORecord
from ..logging.udp_log import UDPLogger
from . import theme

SESSION_KEY = "APP_5TRIG_SESS"
SESSION_RESUME = timedelta(hours=3)     # a restart within this window continues the same CWT


class _Field(QLineEdit):
    """Upper-cased entry field: Space = next field, Esc = wipe."""

    next_field = Signal()
    wipe = Signal()

    def __init__(self, placeholder: str, width: int, big: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        self.setMaximumWidth(width)
        self.setMinimumHeight(52 if big else 40)
        self.setStyleSheet(f"font-size: {28 if big else 20}px; font-weight: bold;")
        self.textEdited.connect(self._upper)

    def _upper(self, text: str) -> None:
        if text != text.upper():
            pos = self.cursorPosition()
            self.setText(text.upper())
            self.setCursorPosition(pos)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Space:
            self.next_field.emit()
            return
        if event.key() == Qt.Key.Key_Escape:
            self.wipe.emit()
            return
        super().keyPressEvent(event)


def session_id_for(records: list[QSORecord], now: datetime) -> str:
    """Continue the last CWT session if it was recent, otherwise start a new one."""
    for rec in reversed(records):
        if rec.extra.get("CONTEST_ID") != CONTEST_ID:
            continue
        sess = rec.extra.get(SESSION_KEY, "")
        try:
            when = datetime.strptime(rec.qso_date + rec.time_on[:4], "%Y%m%d%H%M").replace(tzinfo=timezone.utc)
        except ValueError:
            break
        if sess and now - when < SESSION_RESUME:
            return sess
        break
    return now.strftime("%Y%m%d-%H%M")


class ContestPanel(QWidget):
    """CWT logging strip + running score."""

    qso_logged = Signal(object)        # QSORecord
    qso_removed = Signal()             # the last QSO was undone
    config_changed = Signal()          # name / number / history path edited

    def __init__(
        self,
        adif_log: ADIFLog,
        config: ContestConfig,
        callsign: str,
        udp_logger: UDPLogger | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._log = adif_log
        self._cfg = config
        self._callsign = callsign.upper()
        self._udp = udp_logger
        self._history = History()
        self._freq_khz = 0.0
        self._name_auto = True       # field still holds (or may take) an auto-filled value
        self._exch_auto = True
        self._session = session_id_for(adif_log.records, datetime.now(tz=timezone.utc))
        self._qsos: list[CwtQso] = []
        self._records: list[QSORecord] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)
        root.addLayout(self._build_setup_row())
        root.addWidget(self._build_entry_card())
        self._hint = QLabel("")
        self._hint.setProperty("muted", True)
        self._hint.setWordWrap(True)
        root.addWidget(self._hint)
        root.addLayout(self._build_score_row())
        root.addWidget(self._build_table(), 1)

        self._load_history(self._cfg.history_file)
        self._reload_session()

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------

    def _build_setup_row(self) -> QVBoxLayout:
        col = QVBoxLayout()
        col.setSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(6)
        menu_btn = QToolButton()
        menu_btn.setText("⋯")
        menu_btn.setToolTip("History file, new session, Cabrillo export")
        menu_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(menu_btn)
        menu.addAction("Choose history file…", self._choose_history)
        menu.addAction("New session", self._new_session)
        menu.addAction("Export ADIF…", self._export_adif)
        menu.addAction("Export Cabrillo…", self._export_cabrillo)
        menu_btn.setMenu(menu)
        row.addWidget(menu_btn)
        row.addWidget(QLabel("I send"))
        self._my_name = QLineEdit(self._cfg.my_name)
        self._my_name.setPlaceholderText("Name")
        self._my_exch = QLineEdit(self._cfg.my_exchange)
        self._my_exch.setPlaceholderText("# / SPC")
        for edit in (self._my_name, self._my_exch):
            edit.textEdited.connect(lambda t, e=edit: e.setText(t.upper()) if t != t.upper() else None)
            edit.editingFinished.connect(self._save_setup)
            row.addWidget(edit, 1)
        col.addLayout(row)
        self._hist_label = QLabel("")
        self._hist_label.setProperty("muted", True)
        col.addWidget(self._hist_label)
        return col

    def _build_entry_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        grid = QGridLayout(card)
        grid.setContentsMargins(10, 10, 10, 10)
        grid.setSpacing(8)
        self._call = _Field("CALL", 16000, big=True)
        self._name = _Field("NAME", 16000)
        self._exch = _Field("# / SPC", 16000)
        self._call.textEdited.connect(self._on_call_edited)
        self._name.textEdited.connect(lambda _t: setattr(self, "_name_auto", False))
        self._exch.textEdited.connect(lambda _t: setattr(self, "_exch_auto", False))
        self._call.next_field.connect(self._name.setFocus)
        self._name.next_field.connect(self._exch.setFocus)
        self._exch.next_field.connect(self._call.setFocus)
        for f in (self._call, self._name, self._exch):
            f.wipe.connect(self._wipe)
            f.returnPressed.connect(self._log_qso)
        grid.addWidget(self._call, 0, 0, 1, 2)
        grid.addWidget(self._name, 1, 0)
        grid.addWidget(self._exch, 1, 1)

        self._status = QLabel("")
        self._status.setMinimumHeight(24)
        grid.addWidget(self._status, 2, 0, 1, 2)

        log_btn = QPushButton("Log  ⏎")
        log_btn.setMinimumHeight(38)
        log_btn.setObjectName("connectBtn")
        log_btn.clicked.connect(self._log_qso)
        undo = QPushButton("Undo last")
        undo.setMinimumHeight(38)
        undo.clicked.connect(self._undo_last)
        grid.addWidget(log_btn, 3, 0)
        grid.addWidget(undo, 3, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        return card

    def _build_score_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(6)
        self._score_labels: dict[str, QLabel] = {}
        for key, title in (("qsos", "QSOs"), ("dupes", "Dupes"), ("mults", "Mults"), ("total", "Score")):
            tile = QFrame()
            tile.setObjectName("card")
            lay = QVBoxLayout(tile)
            lay.setContentsMargins(8, 4, 8, 4)
            lay.setSpacing(0)
            cap = QLabel(title)
            cap.setProperty("muted", True)
            val = QLabel("0")
            val.setStyleSheet(
                f"font-size: {20 if key == 'total' else 17}px; font-weight: bold; "
                f"color: {theme.ACCENT if key == 'total' else theme.TEXT};"
            )
            lay.addWidget(cap)
            lay.addWidget(val)
            row.addWidget(tile, 2 if key == "total" else 1)
            self._score_labels[key] = val
        return row

    def _build_table(self) -> QWidget:
        wrap = QWidget()
        lay = QVBoxLayout(wrap)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self._bands = QLabel("")
        self._bands.setProperty("muted", True)
        lay.addWidget(self._bands)
        self._table = QTableWidget(0, 6)
        self._table.setHorizontalHeaderLabels(["UTC", "Call", "Name", "#", "Band", ""])
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self._table.verticalHeader().setVisible(False)
        self._table.setMinimumHeight(80)
        lay.addWidget(self._table, 1)
        return wrap

    # ------------------------------------------------------------------
    # Radio / setup
    # ------------------------------------------------------------------

    def update_radio_state(self, state: RadioState) -> None:
        khz = state.vfo_a_hz / 1000.0
        if khz != self._freq_khz:
            self._freq_khz = khz
            self._check_call()

    def set_callsign(self, callsign: str) -> None:
        self._callsign = callsign.upper()

    def _save_setup(self) -> None:
        self._cfg.my_name = self._my_name.text().strip()
        self._cfg.my_exchange = self._my_exch.text().strip()
        self.config_changed.emit()

    def _choose_history(self) -> None:
        start = self._cfg.history_file or str(Path.home())
        path, _ = QFileDialog.getOpenFileName(self, "CWops history file", start, "Text files (*.txt);;All files (*)")
        if path:
            self._cfg.history_file = path
            self._load_history(path)
            self.config_changed.emit()

    def _load_history(self, path: str) -> None:
        self._history = History()
        if not path:
            self._hist_label.setText("no history file")
            return
        try:
            self._history = History.load(path)
            self._hist_label.setText(f"{len(self._history)} calls · {Path(path).name}")
        except OSError as exc:
            self._hist_label.setText(f"history: {exc.strerror or exc}")

    # ------------------------------------------------------------------
    # Entry
    # ------------------------------------------------------------------

    def _on_call_edited(self, _text: str) -> None:
        call = self._call.text().strip()
        entry = self._history.lookup(call) if len(call) >= 3 else None
        if entry:
            if self._name_auto:
                self._name.setText(entry.name.upper())
            if self._exch_auto:
                self._exch.setText(entry.number.upper())
        else:
            if self._name_auto:
                self._name.clear()
            if self._exch_auto:
                self._exch.clear()
        self._check_call()
        self._show_matches(call, entry)

    def _show_matches(self, call: str, entry) -> None:
        if entry:
            extra = f" · {entry.info}" if entry.info else ""
            member = f"#{entry.number}" if entry.number else "not a member"
            self._hint.setText(f"{entry.call}: {entry.name} {member}{extra}")
            return
        near = self._history.matches(call)
        self._hint.setText("  ".join(e.call for e in near) if near else "")

    def _check_call(self) -> None:
        call = self._call.text().strip().upper()
        if not call:
            self._set_status("", theme.MUTED)
            return
        band = band_for(self._freq_khz)
        if is_dupe(call, band, self._qsos):
            self._set_status(f"DUPE on {band}", theme.TX)
        elif any(q.call == call for q in self._qsos):
            self._set_status(f"worked on another band — counts here", theme.WARN)
        else:
            self._set_status("new multiplier", theme.RX)

    def _set_status(self, text: str, colour: str) -> None:
        self._status.setText(text)
        self._status.setStyleSheet(f"font-size: 16px; font-weight: bold; color: {colour};")

    def _wipe(self) -> None:
        for f in (self._call, self._name, self._exch):
            f.clear()
        self._name_auto = self._exch_auto = True
        self._hint.setText("")
        self._set_status("", theme.MUTED)
        self._call.setFocus()

    def focus_call(self) -> None:
        self._call.setFocus()

    # ------------------------------------------------------------------
    # Logging
    # ------------------------------------------------------------------

    def _log_qso(self) -> None:
        call = self._call.text().strip().upper()
        if not call:
            self._call.setFocus()
            return
        now = datetime.now(tz=timezone.utc)
        band = band_for(self._freq_khz)
        name, exch = self._name.text().strip(), self._exch.text().strip()
        sent = f"{self._cfg.my_name} {self._cfg.my_exchange}".strip()
        rec = QSORecord(
            call=call,
            freq_khz=self._freq_khz,
            band=band,
            mode="CW",
            rst_sent="599",
            rst_rcvd="599",
            name=name,
            notes=exch,
            qso_date=now.strftime("%Y%m%d"),
            time_on=now.strftime("%H%M%S"),
            extra={
                "CONTEST_ID": CONTEST_ID,
                "SRX_STRING": f"{name} {exch}".strip(),
                "STX_STRING": sent,
                SESSION_KEY: self._session,
            },
        )
        dupe = is_dupe(call, band, self._qsos)
        self._log.add(rec)
        if self._udp:
            self._udp.log_qso(rec)
        self._append(rec)
        self.qso_logged.emit(rec)
        self._wipe()
        warn = " (dupe, no points)" if dupe else ""
        self._set_status(f"logged {call}{warn}", theme.WARN if dupe else theme.RX)

    def _undo_last(self) -> None:
        if not self._records:
            return
        last = self._records[-1]
        reply = QMessageBox.question(
            self, "Undo", f"Remove {last.call} from the log?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        records = self._log.records
        for i in range(len(records) - 1, -1, -1):
            if records[i].call == last.call and records[i].time_on == last.time_on:
                self._log.delete(i)
                break
        self.qso_removed.emit()
        self._reload_session()

    def _new_session(self) -> None:
        self._session = datetime.now(tz=timezone.utc).strftime("%Y%m%d-%H%M")
        self._reload_session()
        self._set_status("new session", theme.ACCENT)

    # ------------------------------------------------------------------
    # Session state
    # ------------------------------------------------------------------

    def _reload_session(self) -> None:
        self._records = [
            r for r in self._log.records
            if r.extra.get("CONTEST_ID") == CONTEST_ID and r.extra.get(SESSION_KEY) == self._session
        ]
        self._qsos = [self._to_qso(r) for r in self._records]
        self._table.setRowCount(0)
        self._rescore()
        for i, rec in enumerate(self._records):
            self._table_row(rec, self._qsos[i].dupe)

    @staticmethod
    def _to_qso(rec: QSORecord) -> CwtQso:
        return CwtQso(
            call=rec.call.upper(), band=rec.band or band_for(rec.freq_khz), name=rec.name,
            exch=rec.notes, date=rec.qso_date, time=rec.time_on, freq_khz=rec.freq_khz,
        )

    def _append(self, rec: QSORecord) -> None:
        self._records.append(rec)
        self._qsos.append(self._to_qso(rec))
        self._rescore()
        self._table_row(rec, self._qsos[-1].dupe)

    def _rescore(self) -> None:
        score = compute_score(self._qsos)
        self._score_labels["qsos"].setText(str(score.qsos))
        self._score_labels["dupes"].setText(str(score.dupes))
        self._score_labels["mults"].setText(str(score.mults))
        self._score_labels["total"].setText(f"{score.total:,}")
        order = ["160m", "80m", "60m", "40m", "30m", "20m", "17m", "15m", "12m", "10m", "6m"]
        parts = [f"{b[:-1]}: {score.per_band[b]}" for b in order if b in score.per_band]
        self._bands.setText("   ".join(parts))

    def _table_row(self, rec: QSORecord, dupe: bool) -> None:
        t = rec.time_on
        cells = [f"{t[:2]}:{t[2:4]}", rec.call, rec.name, rec.notes, rec.band, "DUPE" if dupe else ""]
        self._table.insertRow(0)
        for col, text in enumerate(cells):
            item = QTableWidgetItem(text)
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if col == 5 and text:
                item.setForeground(Qt.GlobalColor.red)
            self._table.setItem(0, col, item)

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------

    def _export_adif(self) -> None:
        if not self._records:
            QMessageBox.information(self, "ADIF", "No CWT QSOs in this session yet.")
            return
        first = self._records[0]
        name = f"{self._callsign or 'cwt'}-CWT-{first.qso_date}-{first.time_on[:4]}.adi"
        dest, _ = QFileDialog.getSaveFileName(
            self, "Export ADIF", str(Path.home() / name), "ADIF (*.adi *.adif)"
        )
        if dest:
            ADIFLog.write_adif(dest, self._records)
            self._set_status(f"exported {len(self._records)} QSOs", theme.ACCENT)

    def _export_cabrillo(self) -> None:
        if not self._qsos:
            QMessageBox.information(self, "Cabrillo", "No CWT QSOs in this session yet.")
            return
        dest, _ = QFileDialog.getSaveFileName(
            self, "Export Cabrillo", str(Path.home() / f"{self._callsign or 'cwt'}-cwt.log"),
            "Cabrillo (*.log *.cbr)",
        )
        if dest:
            text = cabrillo(self._qsos, self._callsign, self._cfg.my_name, self._cfg.my_exchange)
            Path(dest).write_text(text, encoding="utf-8")
