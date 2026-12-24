"""
Yaesu FTdx-10 CAT implementation.

The FTdx-10 shares most commands with the FT-710 but adds:
  - Sub-receiver control
  - Additional memory/menu commands

Note: the FTdx-10's serial CAT protocol has no command that streams live
band-scope/spectrum sweep data — the "SS" command only configures the
radio's on-screen scope settings (span, mode, speed, etc.), it does not
return sample data. Real-time spectrum data requires the separate SCU-LAN
network interface. The waterfall for this radio is therefore driven from
audio FFT (see spectrum/scope_audio.py), not CAT.

CAT port: USB-B → /dev/ttyUSB0 or /dev/ttyACM0.
Default baud: 38400, 8N2.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging

from .power import PowerMixin
from .split import SplitMixin
from .txmeters import TxMeterMixin
from .base import (
    VFO,
    CATCommand,
    CATRadio,
    Meters,
    Mode,
    RadioEvent,
)
from .filters import IF_SHIFT_MAX, IF_SHIFT_STEP

logger = logging.getLogger(__name__)


class FTdx10(PowerMixin, SplitMixin, TxMeterMixin, CATRadio):
    """Yaesu FTdx-10."""

    MODEL_NAME = "FTdx-10"
    BAUD_RATE = 38400
    BYTESIZE = 8
    PARITY = "N"
    STOPBITS = 2

    # -----------------------------------------------------------------------
    # Command builders (identical to FT-710 for core commands)
    # -----------------------------------------------------------------------

    def build_set_freq(self, vfo: VFO, hz: int) -> bytes:
        letter = "A" if vfo == VFO.A else "B"
        return f"F{letter}{hz:09d};".encode()

    def build_get_freq(self, vfo: VFO) -> CATCommand:
        letter = "A" if vfo == VFO.A else "B"
        return CATCommand(
            raw=f"F{letter};".encode(),
            reply_len=12,
            callback=self._on_freq_reply(vfo),
            priority=6,
        )

    def build_set_mode(self, mode: Mode) -> bytes:
        return f"MD0{mode.value};".encode()

    def build_get_mode(self) -> CATCommand:
        return CATCommand(
            raw=b"MD0;",
            reply_len=5,
            callback=self._on_mode_reply,
            priority=7,
        )

    def build_set_ptt(self, tx: bool) -> bytes:
        return b"TX1;" if tx else b"TX0;"

    def build_poll_commands(self) -> list[CATCommand]:
        return [
            self.build_get_freq(VFO.A),
            self.build_get_freq(VFO.B),
            self.build_get_mode(),
            self._build_get_smeter(),
            *self.tx_meter_poll_commands(),
        ]

    def build_slow_poll_commands(self) -> list[CATCommand]:
        # SH0 = width index, IS0 = IF shift, NA0 = narrow on/off (all MAIN receiver)
        cmds = [CATCommand(raw=raw, priority=8) for raw in (b"SH0;", b"IS0;", b"NA0;")]
        return [*cmds, self.split_poll_command(), self.power_poll_command()]

    # -----------------------------------------------------------------------
    # Receive filter
    # -----------------------------------------------------------------------

    def build_set_filter_width(self, idx: int) -> bytes:
        """SH0 0 pp ; — pp = 00..23, an index into the per-mode width table."""
        return f"SH00{idx:02d};".encode()

    def build_set_if_shift(self, hz: int) -> bytes:
        """IS0 0 +/- hhhh ; — 0..1200 Hz in 20 Hz steps."""
        hz = max(-IF_SHIFT_MAX, min(IF_SHIFT_MAX, hz))
        hz = int(round(hz / IF_SHIFT_STEP)) * IF_SHIFT_STEP
        return f"IS00{'-' if hz < 0 else '+'}{abs(hz):04d};".encode()

    def build_set_narrow(self, on: bool) -> bytes:
        return b"NA01;" if on else b"NA00;"

    def set_filter_width(self, idx: int) -> None:
        idx = max(0, min(23, int(idx)))
        self.enqueue(CATCommand(raw=self.build_set_filter_width(idx), priority=3))
        self.state.filter_width_idx = idx
        self._state_changed()

    def set_if_shift(self, hz: int) -> None:
        raw = self.build_set_if_shift(hz)
        self.enqueue(CATCommand(raw=raw, priority=3))
        self.state.if_shift_hz = int(raw[5:9]) * (-1 if raw[4:5] == b"-" else 1)
        self._state_changed()

    def set_narrow(self, on: bool) -> None:
        self.enqueue(CATCommand(raw=self.build_set_narrow(on), priority=3))
        self.state.narrow = bool(on)
        self._state_changed()

    def _state_changed(self) -> None:
        """Tell listeners now, so the UI doesn't wait for the next slow poll."""
        with contextlib.suppress(RuntimeError):   # no running loop: unit tests, shutdown
            asyncio.get_running_loop().create_task(
                self._emit(RadioEvent.STATE_CHANGED, self.state.clone())
            )

    def _build_get_smeter(self) -> CATCommand:
        return CATCommand(
            raw=b"SM0;",
            reply_len=7,
            callback=self._on_smeter_reply,
            priority=8,
        )

    # -----------------------------------------------------------------------
    # Reply parsers
    # -----------------------------------------------------------------------

    def parse_freq_reply(self, raw: bytes) -> int:
        text = raw.decode(errors="ignore").strip().rstrip(";")
        return int(text[2:])

    def parse_mode_reply(self, raw: bytes) -> Mode:
        text = raw.decode(errors="ignore").strip().rstrip(";")
        return Mode.from_code(text[3:4])

    # -----------------------------------------------------------------------
    # Callbacks
    # -----------------------------------------------------------------------

    def _on_freq_reply(self, vfo: VFO):
        def _cb(raw: bytes) -> None:
            try:
                hz = self.parse_freq_reply(raw)
                if vfo == VFO.A:
                    self.state.vfo_a_hz = hz
                else:
                    self.state.vfo_b_hz = hz
                asyncio.create_task(self._emit(RadioEvent.STATE_CHANGED, self.state.clone()))
            except (ValueError, IndexError):
                logger.warning("Bad freq reply: %r", raw)
        return _cb

    def _on_mode_reply(self, raw: bytes) -> None:
        try:
            self.state.mode = self.parse_mode_reply(raw)
            asyncio.create_task(self._emit(RadioEvent.STATE_CHANGED, self.state.clone()))
        except (ValueError, IndexError):
            logger.warning("Bad mode reply: %r", raw)

    def _on_smeter_reply(self, raw: bytes) -> None:
        try:
            text = raw.decode(errors="ignore").strip().rstrip(";")
            value = int(text[3:])
            self.state.meter_values[Meters.SMETER] = value / 30.0
            asyncio.create_task(self._emit(RadioEvent.STATE_CHANGED, self.state.clone()))
        except (ValueError, IndexError):
            logger.warning("Bad S-meter reply: %r", raw)

    def _on_filter_reply(self, token: str) -> None:
        """SH0pqq / IS0p+hhhh / NA0p — replies to the slow poll."""
        try:
            if token.startswith("SH"):
                self.state.filter_width_idx = int(token[4:6])
            elif token.startswith("IS"):
                sign = -1 if token[4] == "-" else 1
                self.state.if_shift_hz = sign * int(token[5:9])
            elif token.startswith("NA"):
                self.state.narrow = token[3] == "1"
            asyncio.create_task(self._emit(RadioEvent.STATE_CHANGED, self.state.clone()))
        except (ValueError, IndexError):
            logger.warning("Bad filter reply: %r", token)

    # -----------------------------------------------------------------------
    # Response dispatch
    # -----------------------------------------------------------------------

    def _dispatch_response(self, data: bytes) -> None:
        text = data.decode(errors="ignore")
        for token in text.split(";"):
            token = token.strip()
            if not token:
                continue
            raw = (token + ";").encode()
            if token.startswith("FA"):
                self._on_freq_reply(VFO.A)(raw)
            elif token.startswith("FB"):
                self._on_freq_reply(VFO.B)(raw)
            elif token.startswith("MD"):
                self._on_mode_reply(raw)
            elif token.startswith("SM"):
                self._on_smeter_reply(raw)
            elif token.startswith(("SH", "IS", "NA")):
                self._on_filter_reply(token)
            elif token.startswith("RM"):
                self._on_rm_reply(raw)
            elif token.startswith("ST") and len(token) == 3:
                self._on_split_reply(token)
            elif token.startswith("PC") and 4 <= len(token) <= 6:
                self._on_power_reply(token)
            else:
                logger.debug("Unhandled reply: %r", token)
