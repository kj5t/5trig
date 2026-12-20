"""Tests for AudioScopeSource FFT bandwidth cropping."""

import numpy as np
from fivetr.spectrum.scope_audio import AudioScopeSource


class TestDisplayBandwidthCrop:
    def test_crops_to_display_bandwidth(self):
        received = []
        src = AudioScopeSource(sample_rate=48000, fft_size=4096, display_bandwidth_hz=3000.0)
        src.add_callback(received.append)
        src._emit_fft(np.zeros(4096, dtype=np.float32))
        assert len(received) == 1
        # bin_hz = 48000/4096 = 11.71875; 3000 Hz / bin_hz = 256 bins + 1
        assert len(received[0]) == 257

    def test_uncropped_bandwidth_returns_full_nyquist_range(self):
        received = []
        src = AudioScopeSource(sample_rate=48000, fft_size=4096, display_bandwidth_hz=24000.0)
        src.add_callback(received.append)
        src._emit_fft(np.zeros(4096, dtype=np.float32))
        assert len(received[0]) == 4096 // 2 + 1

    def test_default_bandwidth_is_narrow(self):
        """The default should be a realistic SSB/CW passband, not full Nyquist."""
        src = AudioScopeSource(sample_rate=48000, fft_size=4096)
        assert src.display_bandwidth_hz < 6000.0
