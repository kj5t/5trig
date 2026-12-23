"""MainWindow split handling, checked against a fake radio (no hardware, no real config)."""

import os

import pytest

from fivetr.cat.base import VFO, RadioState


class FakeRadio:
    def __init__(self, a=14_025_100, b=14_027_100, split=False):
        self.state = RadioState()
        self.state.vfo_a_hz, self.state.vfo_b_hz, self.state.split = a, b, split
        self.calls: list[tuple] = []

    def set_freq(self, hz, vfo=VFO.A):
        self.calls.append(("freq", vfo.value, hz))

    def set_split(self, on):
        self.calls.append(("split", on))
        self.state.split = on

    def copy_a_to_b(self):
        self.calls.append(("copy",))

    def swap_vfos(self):
        self.calls.append(("swap",))


@pytest.fixture
def window(tmp_path, monkeypatch, qapp):
    """A MainWindow that never touches the real config, log or network."""
    from fivetr.config.settings import AppConfig
    from fivetr.ui import main_window as mw

    cfg = AppConfig()
    cfg.logging.log_dir = str(tmp_path / "log")
    cfg.pota.enabled = cfg.rbn.enabled = False
    cfg.remote.client_enabled = False
    monkeypatch.setattr(mw, "load_config", lambda: cfg)
    monkeypatch.setattr(mw, "save_config", lambda _cfg: None)
    # Startup hooks (control socket, feeds) need the qasync loop; not wanted here.
    monkeypatch.setattr(mw.QTimer, "singleShot", staticmethod(lambda *a, **k: None))
    w = mw.MainWindow()
    yield w
    w._radio = None
    w.deleteLater()


@pytest.fixture(scope="module")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_split_on_same_band_leaves_b_alone(window):
    window._radio = FakeRadio()
    window._on_split_toggled(True)
    assert window._radio.calls == [("split", True)]


def test_split_on_with_b_on_another_band_copies_a_first(window):
    window._radio = FakeRadio(a=14_025_100, b=7_030_000)
    window._on_split_toggled(True)
    assert window._radio.calls == [("freq", "B", 14_025_100), ("split", True)]


def test_split_off(window):
    window._radio = FakeRadio(split=True)
    window._on_split_toggled(False)
    assert window._radio.calls == [("split", False)]


def test_tx_request_sets_b_then_enables_split(window):
    window._radio = FakeRadio()
    window._on_tx_freq_requested(14_027_000)
    assert window._radio.calls == [("freq", "B", 14_027_000), ("split", True)]


def test_tx_request_with_split_already_on_only_moves_b(window):
    window._radio = FakeRadio(split=True)
    window._on_tx_freq_requested(14_028_000)
    assert window._radio.calls == [("freq", "B", 14_028_000)]


def test_band_or_spot_click_in_split_resyncs_tx(window):
    window._radio = FakeRadio(split=True)
    window._tune_to(21_025_000.0)
    assert window._radio.calls == [("freq", "A", 21_025_000), ("freq", "B", 21_025_000)]


def test_band_or_spot_click_without_split_moves_a_only(window):
    window._radio = FakeRadio()
    window._tune_to(21_025_000.0)
    assert window._radio.calls == [("freq", "A", 21_025_000)]


def test_nudge_only_applies_in_split(window):
    window._radio = FakeRadio(split=False)
    window._nudge_tx(1000)
    assert window._radio.calls == []
    window._radio = FakeRadio(split=True, b=14_027_100)
    window._nudge_tx(-1000)
    assert window._radio.calls == [("freq", "B", 14_026_100)]


def test_copy_and_swap_reach_the_radio(window):
    window._radio = FakeRadio()
    window._on_copy_a_to_b()
    window._on_swap_vfos()
    assert window._radio.calls == [("copy",), ("swap",)]


def test_no_radio_is_a_no_op(window):
    window._radio = None
    window._on_split_toggled(True)
    window._on_tx_freq_requested(1)
    window._tune_to(1.0)


def test_dial_coalesces_and_does_not_restart_from_stale_state(window):
    """Spinning faster than the poll must accumulate, and send only the latest target."""
    radio = window._radio = FakeRadio(a=14_025_000)
    for _ in range(5):
        window._on_dial_tuned(VFO.A, 100)
    window._flush_dial()
    assert radio.calls == [("freq", VFO.A.value, 14_025_500)]


def test_contest_mode_swaps_the_log_dock_for_the_entry_panel(window):
    window.show()
    window._set_contest_mode(True)
    assert window._contest_panel.isVisible() and not window._log_dock.isVisible()
    assert not window._mode_panel.isVisible()
    window._set_contest_mode(False)
    assert not window._contest_panel.isVisible() and window._mode_panel.isVisible()


def test_small_window_is_allowed_and_folds_extras(window):
    window.resize(900, 560)
    window.show()
    window._apply_responsive()
    assert window.minimumSizeHint().width() < 900 and window.minimumSizeHint().height() < 560
    assert not window._meters_card.isVisible()
    assert not window._cw_tray.isVisible()
