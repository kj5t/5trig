"""Convert raw Yaesu 0-255 meter readings into SWR and watts.

The radio reports every meter on a 0-255 scale.  These tables are
approximate (Hamlib-style piecewise interpolation for SWR; a square law
for forward power) - good for "is something wrong?" decisions, not for
lab measurement.  Calibrate ``PO_FULL_SCALE_RAW`` against a wattmeter
if you want the watts figure trustworthy.
"""

from __future__ import annotations

# (raw, SWR) points; linear interpolation between them.
SWR_TABLE: list[tuple[int, float]] = [
    (0, 1.0),
    (26, 1.2),
    (52, 1.5),
    (89, 2.0),
    (126, 3.0),
    (255, 25.0),
]

# Raw reading seen at 100 W output (power detector is ~square-law).
PO_FULL_SCALE_RAW = 212
PO_FULL_SCALE_WATTS = 100.0

SWR_WARN = 2.0     # yellow
SWR_HIGH = 3.0     # red + banner; the FTdx-10 starts folding back around here


def swr_from_raw(raw: float) -> float:
    """``raw`` is 0-255 (not normalised)."""
    raw = max(0.0, min(255.0, raw))
    for (r0, s0), (r1, s1) in zip(SWR_TABLE, SWR_TABLE[1:]):
        if raw <= r1:
            return s0 + (s1 - s0) * (raw - r0) / (r1 - r0)
    return SWR_TABLE[-1][1]


def watts_from_raw(raw: float, full_scale_watts: float = PO_FULL_SCALE_WATTS) -> float:
    raw = max(0.0, min(255.0, raw))
    return full_scale_watts * (raw / PO_FULL_SCALE_RAW) ** 2
