"""Tests for waterfall display-range mapping."""

import pytest
from fivetr.cat.base import Mode
from fivetr.spectrum.range import audio_display_range


class TestAudioDisplayRange:
    def test_usb_is_above_vfo(self):
        start, end = audio_display_range(14_074_000.0, Mode.USB, 3000.0)
        assert start == pytest.approx(14_074_000.0)
        assert end == pytest.approx(14_077_000.0)

    def test_cw_is_above_vfo(self):
        start, end = audio_display_range(14_030_000.0, Mode.CW, 3000.0)
        assert start == pytest.approx(14_030_000.0)
        assert end == pytest.approx(14_033_000.0)

    def test_lsb_is_below_vfo(self):
        start, end = audio_display_range(7_150_000.0, Mode.LSB, 3000.0)
        assert start == pytest.approx(7_147_000.0)
        assert end == pytest.approx(7_150_000.0)

    def test_cw_reverse_is_below_vfo(self):
        start, end = audio_display_range(7_030_000.0, Mode.CW_R, 3000.0)
        assert start == pytest.approx(7_027_000.0)
        assert end == pytest.approx(7_030_000.0)

    def test_fm_is_centred_on_vfo(self):
        start, end = audio_display_range(146_520_000.0, Mode.FM, 3000.0)
        assert start == pytest.approx(146_518_500.0)
        assert end == pytest.approx(146_521_500.0)

    def test_range_width_matches_bandwidth(self):
        start, end = audio_display_range(14_074_000.0, Mode.USB, 3000.0)
        assert end - start == pytest.approx(3000.0)
