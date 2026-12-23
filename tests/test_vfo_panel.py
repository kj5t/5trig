"""VFO cards and the split panel: digit tuning, roles, offsets, band-safety on split."""

import os
import time

import pytest

from fivetr.cat.base import VFO, Mode, RadioState


@pytest.fixture(scope="module")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _state(a=14_025_100, b=14_027_100, split=False, ptt=False):
    s = RadioState()
    s.vfo_a_hz, s.vfo_b_hz, s.split, s.ptt, s.mode = a, b, split, ptt, Mode.CW
    return s


class TestFreqHelpers:
    def test_format(self):
        from fivetr.ui.freq_display import format_freq
        assert format_freq(14_074_000) == " 14.074.000"
        assert format_freq(1_840_000) == "  1.840.000"
        assert format_freq(144_300_000) == "144.300.000"

    def test_digit_step_maps_each_digit_to_its_place_value(self):
        from fivetr.ui.freq_display import digit_step, format_freq
        text = format_freq(14_074_000)            # ' 14.074.000'
        assert digit_step(text, 2) == 1_000_000    # the '4' of 14 MHz
        assert digit_step(text, 5) == 10_000       # the '7'
        assert digit_step(text, 6) == 1_000        # the '4' of the kHz group
        assert digit_step(text, 10) == 1           # last Hz digit
        assert digit_step(text, 3) is None         # a '.'
        assert digit_step(text, 0) is None         # leading pad
        assert digit_step(text, 99) is None


class TestSplitHelpers:
    def test_b_on_another_band_needs_sync(self):
        from fivetr.ui.vfo_panel import b_needs_sync
        assert b_needs_sync(14_074_000, 7_074_000)
        assert b_needs_sync(14_074_000, 0)
        assert not b_needs_sync(14_025_100, 14_027_100)

    def test_offset_readout(self):
        from fivetr.ui.vfo_panel import offset_text
        assert "Simplex" in offset_text(14_025_100, 14_027_100, False)[0]
        assert offset_text(14_025_100, 14_027_100, True)[0] == "TX = RX +2.00 kHz"
        assert offset_text(14_025_100, 14_024_600, True)[0] == "TX = RX -0.50 kHz"
        assert "different band" in offset_text(14_025_100, 7_025_000, True)[0]


class TestFreqDisplay:
    def _display(self, qapp, hz=14_025_100):
        from fivetr.ui.freq_display import FreqDisplay
        d = FreqDisplay()
        d.resize(300, 92)
        d.set_freq(hz)
        d.grab()                                   # paint once so digit positions are known
        return d

    def _wheel(self, d, char_index, up=True):
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QWheelEvent
        x = d._text_x0 + (char_index + 0.5) * d._char_w
        ev = QWheelEvent(QPointF(x, 40), QPointF(x, 40), QPoint(0, 0),
                         QPoint(0, 120 if up else -120), Qt.MouseButton.NoButton,
                         Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
        d.wheelEvent(ev)

    def test_wheel_steps_the_digit_under_the_pointer(self, qapp):
        d = self._display(qapp)
        got = []
        d.freq_entered.connect(got.append)
        self._wheel(d, 6)                          # kHz units digit
        self._wheel(d, 6, up=False)
        self._wheel(d, 9)                          # tens of Hz
        assert got == [14_026_100, 14_025_100, 14_025_110]

    def test_radio_value_does_not_bounce_display_back_mid_scroll(self, qapp):
        d = self._display(qapp)
        self._wheel(d, 6)
        d.set_freq(14_025_100)                     # stale poll reply
        assert d.freq() == 14_026_100

    def test_radio_value_is_taken_after_hold_off(self, qapp):
        d = self._display(qapp)
        self._wheel(d, 6)
        d._hold_until = time.monotonic() - 1
        d.set_freq(14_030_000)
        assert d.freq() == 14_030_000

    def test_wheel_never_goes_negative(self, qapp):
        d = self._display(qapp, hz=500)
        self._wheel(d, 2, up=False)
        assert d.freq() >= 0


class TestVfoPanel:
    @pytest.fixture
    def panel(self, qapp):
        from fivetr.ui.vfo_panel import VfoPanel
        p = VfoPanel()
        p.update_state(_state())
        return p

    def test_roles_follow_split(self, panel):
        panel.update_state(_state(split=False))
        assert panel._card_a._role == "RX · TX" and panel._card_b._role == "STANDBY"
        panel.update_state(_state(split=True))
        assert panel._card_a._role == "RX" and panel._card_b._role == "TX"
        assert panel._split_btn.isChecked()

    def test_state_update_does_not_emit_user_signals(self, panel):
        seen = []
        panel.split_toggled.connect(seen.append)
        panel.update_state(_state(split=True))
        panel.update_state(_state(split=False))
        assert seen == []

    def test_split_button_emits_requested_state(self, panel):
        seen = []
        panel.split_toggled.connect(seen.append)
        panel._split_btn.click()
        assert seen == [True]

    def test_offset_buttons_ask_for_rx_plus_offset(self, panel):
        seen = []
        panel.tx_freq_requested.connect(seen.append)
        panel.update_state(_state(a=14_025_100, b=14_080_000))   # B irrelevant: relative to A
        buttons = {b.text(): b for b in panel.findChildren(type(panel._split_btn)) if b.property("chip")}
        buttons["+2"].click()
        buttons["-1"].click()
        assert seen == [14_027_100, 14_024_100]

    def test_transmit_highlight_goes_on_the_tx_card(self, panel):
        panel.update_state(_state(split=True, ptt=True))
        assert panel._card_b._transmitting and not panel._card_a._transmitting
        panel.update_state(_state(split=False, ptt=True))
        assert panel._card_a._transmitting and not panel._card_b._transmitting

    def test_card_edits_are_tagged_with_their_vfo(self, panel):
        seen = []
        panel.freq_entered.connect(lambda v, hz: seen.append((v, hz)))
        panel._card_b.freq_entered.emit(7_030_000)
        panel._card_a.freq_entered.emit(14_030_000)
        assert seen == [(VFO.B, 7_030_000), (VFO.A, 14_030_000)]
