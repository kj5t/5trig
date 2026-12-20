"""Map a waterfall data source onto a real (start_hz, end_hz) display range."""

from __future__ import annotations

from ..cat.base import Mode

# Modes whose demodulated audio passband sits below the tuned/suppressed
# carrier frequency.
_LOWER_SIDEBAND_MODES = {Mode.LSB, Mode.CW_R, Mode.RTTY_LSB, Mode.DATA_LSB}

# Modes with no sideband — the audio content is symmetric around the carrier.
_CENTERED_MODES = {Mode.FM, Mode.AM, Mode.FM_N, Mode.AM_N, Mode.C4FM, Mode.DATA_FM}


def audio_display_range(vfo_hz: float, mode: Mode, bandwidth_hz: float) -> tuple[float, float]:
    """Return (start_hz, end_hz) for a mono-audio-derived FFT display.

    A mono audio capture only contains the demodulated receive passband, not
    the surrounding RF spectrum, so the displayed range has to be anchored
    to the VFO according to which side of the carrier the mode's passband
    falls on rather than centred like a real RF panadapter.
    """
    if mode in _LOWER_SIDEBAND_MODES:
        return vfo_hz - bandwidth_hz, vfo_hz
    if mode in _CENTERED_MODES:
        half = bandwidth_hz / 2.0
        return vfo_hz - half, vfo_hz + half
    return vfo_hz, vfo_hz + bandwidth_hz
