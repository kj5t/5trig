"""TX power control, the shack capability check, and split confirmation."""

import os

import pytest

from fivetr.cat.base import VFO, RadioState
from fivetr.cat.ft710 import FT710
from fivetr.cat.ftdx10 import FTdx10
from fivetr.cat.ftdx101 import FTdx101
from fivetr.remote.client import RemoteRadio

from .test_split import queued


@pytest.mark.parametrize("cls", [FT710, FTdx10, FTdx101])
class TestCatPower:
    def test_set_power_command_and_clamp(self, cls):
        r = cls()
        r.set_power(50)
        r.set_power(500)      # above the radio's maximum
        r.set_power(1)        # below the minimum
        assert queued(r) == [b"PC050;", b"PC100;", b"PC005;"]
        assert r.state.tx_power_w == 5

    def test_reply_updates_state(self, cls):
        r = cls()
        r._dispatch_response(b"PC075;")
        assert r.state.tx_power_w == 75
        r._dispatch_response(b"PC1100;")             # head-type digit in front
        assert r.state.tx_power_w == 100

    def test_power_is_slow_polled(self, cls):
        assert b"PC;" in [c.raw for c in cls().build_slow_poll_commands()]

    async def test_reply_mixed_with_split(self, cls):
        r = cls()
        r._dispatch_response(b"ST1;PC030;")
        assert r.state.split is True and r.state.tx_power_w == 30


class TestRemotePower:
    def test_client_sends_and_reads_power(self, monkeypatch):
        r = RemoteRadio("127.0.0.1", 5040)
        sent = []
        monkeypatch.setattr(r, "_send_nowait", lambda msg: sent.append(msg) or True)
        r.set_power(40)
        assert sent == [{"t": "set_power", "watts": 40}] and r.state.tx_power_w == 40

    def test_caps(self):
        r = RemoteRadio("127.0.0.1", 5040)
        assert not r.supports("split") and not r.supports("power")   # an old shack sends none
        r.server_caps = {"split", "power"}
        assert r.supports("power")

    def test_server_announces_caps_and_dispatches_power(self):
        from fivetr.remote.protocol import SERVER_CAPS
        from fivetr.remote.server import RemoteServer
        assert {"split", "power"} <= set(SERVER_CAPS)
        state = RadioState(); state.tx_power_w = 60
        assert RemoteServer._state_to_dict(state)["power_w"] == 60


# --- UI --------------------------------------------------------------------


@pytest.fixture(scope="module")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_power_control_steps_and_holds_off(qapp):
    from fivetr.ui.power_control import PowerControl

    w = PowerControl()
    got = []
    w.power_requested.connect(got.append)
    st = RadioState(); st.tx_power_w = 50
    w.step(5)                      # not reported yet: nothing to step from
    assert got == []
    w.update_state(st)
    w.step(10); w.step(-5)
    assert got == [60, 55]
    st.tx_power_w = 50             # the radio hasn't caught up: must not snap back
    w.update_state(st)
    assert w._readout.text() == "55 W"
    w.step(1000)
    assert got[-1] == 100          # clamped to the maximum


def test_power_control_disabled_without_a_reading(qapp):
    from fivetr.ui.power_control import PowerControl
    w = PowerControl()
    w.update_state(RadioState())
    assert not w._slider.isEnabled()


@pytest.fixture
def window(tmp_path, monkeypatch, qapp):
    from fivetr.config.settings import AppConfig
    from fivetr.ui import main_window as mw

    cfg = AppConfig()
    cfg.logging.log_dir = str(tmp_path / "log")
    cfg.pota.enabled = cfg.rbn.enabled = False
    cfg.remote.client_enabled = False
    monkeypatch.setattr(mw, "load_config", lambda: cfg)
    monkeypatch.setattr(mw, "save_config", lambda _cfg: None)
    monkeypatch.setattr(mw.QTimer, "singleShot", staticmethod(lambda *a, **k: None))
    w = mw.MainWindow()
    yield w
    w._radio = None
    w.deleteLater()


class OldShack(RemoteRadio):
    """A RemoteRadio whose server announced no capabilities (an older 5trig)."""
    def __init__(self):
        super().__init__("127.0.0.1", 5040)
        self.sent = []
        self._send_nowait = lambda msg: self.sent.append(msg) or True


def test_old_shack_is_reported_not_silently_ignored(window):
    radio = window._radio = OldShack()
    window._on_split_toggled(True)
    window._on_power_requested(50)
    window._on_copy_a_to_b()
    assert radio.sent == []                                  # nothing sent into the void
    assert "too old" in window.statusBar().currentMessage()
    assert radio.state.split is False                        # button not left lit


def test_new_shack_gets_the_commands(window):
    radio = window._radio = OldShack()
    radio.server_caps = {"split", "power"}
    radio.state.vfo_a_hz = radio.state.vfo_b_hz = 14_025_000
    window._on_split_toggled(True)
    window._on_power_requested(50)
    assert [m["t"] for m in radio.sent] == ["set_split", "set_power"]


def test_split_not_confirmed_is_reported_and_button_reverts(window):
    radio = window._radio = OldShack()
    radio.server_caps = {"split", "power"}
    radio.state.vfo_a_hz = radio.state.vfo_b_hz = 14_025_000
    window._on_split_toggled(True)       # optimistic: radio.state.split is now True
    radio.state.split = False            # ...but the shack's next frame says otherwise
    window._verify_split(True)
    assert "did not confirm" in window.statusBar().currentMessage()
    assert not window._vfo_panel._split_btn.isChecked()


def test_old_shack_warning_stays_in_the_status_bar(window):
    radio = window._radio = OldShack()
    radio.state.model = "FTdx-10"
    window._on_connection_changed(True)
    assert "out of date" in window._status_radio.text()
    radio.server_caps = {"split", "power"}
    window._on_connection_changed(True)
    assert "out of date" not in window._status_radio.text()
