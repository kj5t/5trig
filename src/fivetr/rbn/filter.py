"""Spot filter for the RBN panel: band, spotter state, and call with wildcards."""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field

from .spot import RbnSpot


def _split(text: str) -> list[str]:
    """Split a filter box into tokens on commas / whitespace."""
    return [t for t in re.split(r"[,\s]+", text.strip()) if t]


def _call_regex(pattern: str) -> re.Pattern[str]:
    # fnmatch's [...] character classes are not useful for callsigns; escape them so
    # only * (any run) and ? (any one character) are wild.
    p = pattern.upper().replace("[", "[[]")
    return re.compile(fnmatch.translate(p), re.IGNORECASE)


@dataclass
class RbnFilter:
    """Empty fields match everything.  Each field accepts several comma/space-separated
    values (any one may match); fields are ANDed together."""

    bands: list[str] = field(default_factory=list)
    states: list[str] = field(default_factory=list)
    calls: list[re.Pattern[str]] = field(default_factory=list)

    @classmethod
    def from_text(cls, band: str = "", state: str = "", call: str = "") -> "RbnFilter":
        return cls(
            bands=[b.lower() for b in _split(band)],
            states=[s.upper() for s in _split(state)],
            calls=[_call_regex(c) for c in _split(call)],
        )

    def matches(self, spot: RbnSpot) -> bool:
        if self.bands and spot.band.lower() not in self.bands:
            return False
        if self.states and spot.spotter_state.upper() not in self.states:
            return False
        if self.calls and not any(rx.match(spot.dx_call) for rx in self.calls):
            return False
        return True
