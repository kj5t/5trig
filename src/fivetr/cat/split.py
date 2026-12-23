"""Split operation and VFO transfer commands, shared by the Yaesu radios.

Verified against Hamlib's newcat backend for the FT-710, FTdx-10 and FTdx-101
(captured on a pty): ``ST1;``/``ST0;`` switch split on/off, ``ST;`` reads it
back as ``ST0;``/``ST1;``, ``AB;`` copies VFO-A to VFO-B and ``SV;`` swaps them.

5trig always runs split as *receive on VFO-A, transmit on VFO-B*: with split on
the radio transmits on the VFO that is not the receive VFO.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging

from .base import CATCommand, RadioEvent

logger = logging.getLogger(__name__)


class SplitMixin:
    """Mix in before CATRadio."""

    def build_set_split(self, on: bool) -> bytes:
        return b"ST1;" if on else b"ST0;"

    def split_poll_command(self) -> CATCommand:
        """Read split state; the ``STn;`` reply arrives through _dispatch_response."""
        return CATCommand(raw=b"ST;", priority=8)

    def set_split(self, on: bool) -> None:
        self.enqueue(CATCommand(raw=self.build_set_split(on), priority=3))
        self.state.split = bool(on)           # optimistic; the next poll confirms
        self._emit_state_now()

    def copy_a_to_b(self) -> None:
        self.enqueue(CATCommand(raw=b"AB;", priority=3))

    def swap_vfos(self) -> None:
        self.enqueue(CATCommand(raw=b"SV;", priority=3))

    def _on_split_reply(self, token: str) -> None:
        """``ST0``/``ST1`` (token has no trailing ';'); FTdx-101 may answer 2 = split +5 kHz."""
        try:
            self.state.split = int(token[2]) != 0
        except (ValueError, IndexError):
            logger.warning("Bad split reply: %r", token)
            return
        self._emit_state_now()

    def _emit_state_now(self) -> None:
        with contextlib.suppress(RuntimeError):   # no running loop: unit tests, shutdown
            asyncio.get_running_loop().create_task(
                self._emit(RadioEvent.STATE_CHANGED, self.state.clone())
            )
