"""CWT logic, contest panel, log-table regression, spot tuning and the tuning dial."""

import os
from datetime import datetime, timezone

import pytest

from fivetr.contest.cwt import CwtQso, History, cabrillo, compute_score, is_dupe

HIST = """!!Order!!,Call,Name,Exch1,UserText,
# comment
K3WW,Chas,178,Maryland
2E0DCW,Gerald,,London England
VE3NNT,Les,1701,Ontario
"""


@pytest.fixture
def history(tmp_path):
    p = tmp_path / "cwops.txt"
    p.write_text(HIST.replace("\n", "\r\n"))   # the CWops download is CRLF
    return History.load(p)


def test_history_lookup(history):
    assert len(history) == 3
    e = history.lookup("k3ww")
    assert (e.name, e.number, e.info) == ("Chas", "178", "Maryland")
    assert history.lookup("2E0DCW").number == ""           # non-member: name only
    assert history.lookup("K3WW/P").name == "Chas"          # portable suffix
    assert history.lookup("W9XYZ") is None


def test_history_matches(history):
    assert [m.call for m in history.matches("3WW")] == ["K3WW"]
    assert history.matches("K") == []                       # too short to be useful


def test_score_one_point_per_qso_times_unique_calls():
    q = lambda c, b: CwtQso(c, b)  # noqa: E731
    qsos = [q("K3WW", "40m"), q("K3WW", "20m"), q("VE3NNT", "40m"), q("K3WW", "40m")]
    s = compute_score(qsos)
    assert (s.qsos, s.dupes, s.mults, s.total) == (3, 1, 2, 6)
    assert qsos[3].dupe and not qsos[0].dupe
    assert s.per_band == {"40m": 2, "20m": 1}


def test_dupe_is_per_band():
    worked = [CwtQso("K3WW", "40m")]
    assert is_dupe("k3ww", "40m", worked)
    assert not is_dupe("K3WW", "20m", worked)


def test_cabrillo_lines():
    qsos = [CwtQso("K3WW", "40m", "CHAS", "178", "20251215", "130512", 7028.0)]
    text = cabrillo(qsos, "KJ5T", "STEVE", "3T37")
    assert "CLAIMED-SCORE: 1" in text
    line = next(l for l in text.splitlines() if l.startswith("QSO:"))
    assert line.split() == ["QSO:", "7028", "CW", "2025-12-15", "1305", "KJ5T", "STEVE", "3T37", "K3WW", "CHAS", "178"]


# --- spot tuning -----------------------------------------------------------


@pytest.fixture(scope="module")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_rbn_click_tunes_to_the_spot_not_a_rounded_value(qapp):
    from fivetr.rbn.spot import RbnSpot
    from fivetr.ui.rbn_panel import RbnPanel

    panel = RbnPanel()
    spot = RbnSpot(skimmer="W3LPL-#", freq_khz=14030.55, dx_call="K3WW", mode="CW", snr=20, wpm=25, kind="CQ", time_utc="1305")
    panel._insert_row(spot, 0)
    assert panel._table.item(0, 2).text() == "14030.55"
    got = []
    panel.tune_to.connect(got.append)
    panel._on_row_double_clicked(panel._table.model().index(0, 2))
    assert got == [14_030_550.0]


# --- log table -------------------------------------------------------------


def test_log_table_keeps_every_cell_after_logging(qapp, tmp_path):
    """With sorting on, Qt moved the row after the first cell and left the rest blank."""
    from fivetr.logging.adif import ADIFLog
    from fivetr.ui.log_panel import LogPanel

    panel = LogPanel(ADIFLog(tmp_path / "a.adi"))
    for call in ("W1AW", "K3WW", "AA1AA"):
        panel._call_edit.setText(call)
        panel._name_edit.setText("Bob")
        panel._on_log()
    for row in range(3):
        assert all(panel._table.item(row, col) and panel._table.item(row, col).text() != "" for col in (0, 1, 2, 3, 4, 5, 6))
    assert [panel._table.item(r, 1).text() for r in range(3)] == ["W1AW", "K3WW", "AA1AA"]


# --- contest panel ---------------------------------------------------------


@pytest.fixture
def cpanel(qapp, tmp_path, history):
    from fivetr.cat.base import RadioState
    from fivetr.config.settings import ContestConfig
    from fivetr.logging.adif import ADIFLog
    from fivetr.ui.contest_panel import ContestPanel

    hist = tmp_path / "h.txt"
    hist.write_text(HIST)
    cfg = ContestConfig(my_name="STEVE", my_exchange="3T37", history_file=str(hist))
    log = ADIFLog(tmp_path / "a.adi")
    panel = ContestPanel(log, cfg, "KJ5T")
    st = RadioState()
    st.vfo_a_hz = 7_028_000
    panel.update_radio_state(st)
    panel.log = log
    return panel


def type_call(panel, text):
    panel._call.setText(text)
    panel._call.textEdited.emit(text)


def test_autofill_and_log(cpanel):
    type_call(cpanel, "K3WW")
    assert (cpanel._name.text(), cpanel._exch.text()) == ("CHAS", "178")
    cpanel._log_qso()
    rec = cpanel.log.records[0]
    assert (rec.call, rec.name, rec.band, rec.mode) == ("K3WW", "CHAS", "40m", "CW")
    assert rec.extra["CONTEST_ID"] == "CWOPS-CWT" and rec.extra["STX_STRING"] == "STEVE 3T37"
    assert cpanel._score_labels["total"].text() == "1"
    assert cpanel._call.text() == "" and cpanel._name.text() == ""


def test_typed_exchange_survives_call_edits_and_dupes_do_not_score(cpanel):
    type_call(cpanel, "K3W")
    cpanel._name.setText("BOB")
    cpanel._name.textEdited.emit("BOB")           # operator copied a different name
    type_call(cpanel, "K3WW")
    assert cpanel._name.text() == "BOB"
    cpanel._log_qso()
    type_call(cpanel, "K3WW")
    assert "DUPE" in cpanel._status.text()
    cpanel._log_qso()
    assert (cpanel._score_labels["qsos"].text(), cpanel._score_labels["dupes"].text()) == ("1", "1")


def test_second_band_counts(cpanel):
    from fivetr.cat.base import RadioState
    type_call(cpanel, "K3WW"); cpanel._log_qso()
    st = RadioState(); st.vfo_a_hz = 14_030_000
    cpanel.update_radio_state(st)
    type_call(cpanel, "K3WW")
    assert "counts" in cpanel._status.text()
    cpanel._log_qso()
    assert cpanel._score_labels["total"].text() == "2"      # 2 QSOs x 1 call


def test_session_resumes_only_when_recent():
    from fivetr.contest.cwt import CONTEST_ID
    from fivetr.logging.adif import QSORecord
    from fivetr.ui.contest_panel import SESSION_KEY, session_id_for

    now = datetime(2025, 12, 17, 13, 40, tzinfo=timezone.utc)
    rec = QSORecord(call="K3WW", qso_date="20251217", time_on="130500",
                    extra={"CONTEST_ID": CONTEST_ID, SESSION_KEY: "20251217-1300"})
    assert session_id_for([rec], now) == "20251217-1300"
    later = datetime(2025, 12, 17, 19, 0, tzinfo=timezone.utc)
    assert session_id_for([rec], later) == "20251217-1900"


# --- tuning dial -----------------------------------------------------------


def test_dial_angle_delta_wraps():
    from fivetr.ui.tune_dial import angle_delta
    assert angle_delta(170, -170) == 20          # crossing the ±180 seam
    assert angle_delta(-170, 170) == -20
    assert angle_delta(0, 90) == 90


def test_dial_emits_detents(qapp):
    from fivetr.ui.tune_dial import DETENT_DEG, TuneDial

    dial = TuneDial()
    got = []
    dial.stepped.connect(got.append)
    dial.turn(DETENT_DEG * 3 + 1)
    dial.turn(-DETENT_DEG * 3 - 1)
    assert sum(got) == 0 and 3 in got and -3 in got
    dial.turn(DETENT_DEG / 2)
    assert got[-1] != 0 and len(got) == 2                 # less than a detent: nothing yet


def test_vfo_panel_dial_uses_step_and_target(qapp):
    from fivetr.cat.base import VFO
    from fivetr.ui.vfo_panel import VfoPanel

    panel = VfoPanel()
    got = []
    panel.dial_tuned.connect(lambda v, hz: got.append((v, hz)))
    panel._dial.stepped.emit(2)
    assert got == [(VFO.A, 200)]
    panel._dial_vfo, panel._dial_step = VFO.B, 1000
    panel._dial.stepped.emit(-1)
    assert got[-1] == (VFO.B, -1000)


def test_adif_export_is_only_this_session(cpanel, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog
    from fivetr.logging.adif import ADIFLog, QSORecord

    cpanel.log.add(QSORecord(call="W4LOO", qso_date="20260615", time_on="180418"))   # ordinary QSO
    type_call(cpanel, "K3WW"); cpanel._log_qso()
    type_call(cpanel, "VE3NNT"); cpanel._log_qso()
    dest = tmp_path / "out.adi"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(dest), "")))
    cpanel._export_adif()
    back = ADIFLog(dest).records
    assert [r.call for r in back] == ["K3WW", "VE3NNT"]
    assert back[0].extra["STX_STRING"] == "STEVE 3T37" and back[0].name == "CHAS"
