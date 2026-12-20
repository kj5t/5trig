"""Reverse Beacon Network spot model and telnet-line parser."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from ..bandplan import freq_to_band

# RBN telnet format (CW/RTTY on port 7000, digital on 7001):
# DX de W3LPL-#:   14036.5  K5OHY          CW    10 dB  24 WPM  CQ      2212Z
# DX de ON6URE-1-#: 3573.0  DO8MIL         FT8   -2 dB          CQ      2212Z
# Digital spots may carry a grid square between the dB and the type column.
_SPOT_RE = re.compile(
    r"DX\s+de\s+(\S+?)(?:-\d+)?-#:\s+"          # skimmer callsign, "-#" and SSID stripped
    r"([\d.]+)\s+"                              # frequency kHz
    r"(\S+)\s+"                                 # spotted callsign
    r"(\S+)\s+"                                 # mode
    r"(-?\d+)\s+dB\s*"                          # SNR
    r"(?:(\d+)\s+WPM\s*)?"                      # speed (CW/RTTY)
    r"(?:([A-R]{2}\d{2}(?:[A-X]{2})?)\s+)?"     # grid (digital)
    r"(\S+)\s+"                                 # type: CQ, DX, BEACON, NCDXF B ...
    r"(\d{4})Z",                                # time HHMM UTC
    re.IGNORECASE,
)


@dataclass
class RbnSpot:
    skimmer: str            # spotter callsign without "-#" (kept with a SSID-less base call)
    dx_call: str
    freq_khz: float
    mode: str
    snr: int
    wpm: int | None
    kind: str               # CQ / DX / BEACON ...
    time_utc: str           # HHMM
    band: str = ""
    spotter_state: str = ""     # US state abbreviation, "" when unknown / non-US
    received_at: datetime = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.received_at is None:
            self.received_at = datetime.now(tz=timezone.utc)
        if not self.band:
            self.band = freq_to_band(self.freq_khz)

    @classmethod
    def parse(cls, line: str) -> Optional["RbnSpot"]:
        m = _SPOT_RE.search(line)
        if not m:
            return None
        return cls(
            skimmer=m.group(1).upper(),
            freq_khz=float(m.group(2)),
            dx_call=m.group(3).upper(),
            mode=m.group(4).upper(),
            snr=int(m.group(5)),
            wpm=int(m.group(6)) if m.group(6) else None,
            kind=m.group(8).upper(),
            time_utc=m.group(9),
        )

    @property
    def freq_mhz(self) -> float:
        return self.freq_khz / 1000.0
