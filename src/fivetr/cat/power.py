"""TX power setting (the radio's RF power control, not the output meter).

Checked against Hamlib's newcat backend on a pty for the FT-710, FTdx-10 and
FTdx-101: ``PC050;`` sets 50 W and ``PC;`` reads it back.
"""

from __future__ import annotations

import logging

from .base import CATCommand
from .split import SplitMixin   # reuses _emit_state_now

logger = logging.getLogger(__name__)

MIN_POWER_W = 5


class PowerMixin:
    """Mix in before CATRadio.  Needs ``_emit_state_now`` (from SplitMixin)."""

    POWER_MAX_W = 100

    def power_poll_command(self) -> CATCommand:
        return CATCommand(raw=b"PC;", priority=8)

    def set_power(self, watts: int) -> None:
        watts = max(MIN_POWER_W, min(self.POWER_MAX_W, int(watts)))
        self.enqueue(CATCommand(raw=f"PC{watts:03d};".encode(), priority=3))
        self.state.tx_power_w = watts            # optimistic; the next poll confirms
        SplitMixin._emit_state_now(self)

    def _on_power_reply(self, token: str) -> None:
        """``PC050`` (no trailing ';').  A leading head-type digit (``PC1050``) is dropped."""
        digits = token[2:]
        try:
            watts = int(digits[-3:])
        except ValueError:
            logger.warning("Bad power reply: %r", token)
            return
        self.state.tx_power_w = watts
        SplitMixin._emit_state_now(self)
