"""TX meter polling (PO / SWR / ALC) for Yaesu radios using the RM command.

``RMp;`` reads a meter; the answer is ``RMpPPP000;`` with PPP = 0-255.
p: 1 S, 3 COMP, 4 ALC, 5 PO, 6 SWR, 7 IDD, 8 VDD  (FTdx-10 CAT manual).

Strategy: poll PO (RM5) every round - a non-zero reading means we are
transmitting.  Only then (plus a short tail) poll SWR (RM6) and ALC (RM4),
so receive-time polling stays as light as before.  Values are stored in
``state.meter_values`` normalised 0.0-1.0 (raw / 255), which already
syncs to remote clients; use ``meter_cal`` to turn them into SWR / watts.
"""

from __future__ import annotations

import asyncio
import logging
import time

from .base import CATCommand, Meters, RadioEvent

logger = logging.getLogger(__name__)

_RM_CODE = {5: Meters.POWER, 6: Meters.SWR, 4: Meters.ALC}
TX_TAIL_S = 1.0     # keep polling SWR this long after PO drops to zero


class TxMeterMixin:
    """Mix in before CATRadio."""

    _tx_seen_at: float = float("-inf")

    def _build_get_rm(self, p1: int) -> CATCommand:
        return CATCommand(
            raw=f"RM{p1};".encode(),
            reply_len=10,
            callback=self._on_rm_reply,
            priority=5,
        )

    def tx_meter_poll_commands(self) -> list[CATCommand]:
        cmds = [self._build_get_rm(5)]
        if time.monotonic() - self._tx_seen_at < TX_TAIL_S:
            cmds += [self._build_get_rm(6), self._build_get_rm(4)]
        return cmds

    def _on_rm_reply(self, raw: bytes) -> None:
        try:
            text = raw.decode(errors="ignore").strip().rstrip(";")
            p1 = int(text[2])
            value = int(text[3:6])
        except (ValueError, IndexError):
            logger.warning("Bad RM reply: %r", raw)
            return
        meter = _RM_CODE.get(p1)
        if meter is None:
            return                       # S-meter etc. are handled elsewhere
        norm = max(0, min(255, value)) / 255.0
        if meter == Meters.POWER and value > 0:
            self._tx_seen_at = time.monotonic()
        self.state.meter_values[meter] = norm
        try:
            asyncio.get_running_loop().create_task(
                self._emit(RadioEvent.STATE_CHANGED, self.state.clone())
            )
        except RuntimeError:             # no loop (unit tests)
            pass
