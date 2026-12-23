"""CWops CWT: history-file lookup, dupe checking, scoring and Cabrillo output.

The history file is the ``CWOPS_*.txt`` / ``cwops.txt`` list that yfktest also uses::

    !!Order!!,Call,Name,Exch1,UserText,
    # comment
    2E0IER,Brian,3702,Doncaster England

Exchange is *name + CWops number* for members, *name + state/province/country* for everyone
else.  Scoring: one point per QSO, multiplier = number of different calls worked,
a station counts once per band.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..bandplan import freq_to_band

CONTEST_ID = "CWOPS-CWT"


# ---------------------------------------------------------------------------
# History file
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class HistoryEntry:
    call: str
    name: str = ""
    number: str = ""      # CWops member number, empty for non-members
    info: str = ""        # free text (QTH)


class History:
    """Call -> name / number lookup."""

    def __init__(self, entries: dict[str, HistoryEntry] | None = None) -> None:
        self._by_call = entries or {}

    def __len__(self) -> int:
        return len(self._by_call)

    @classmethod
    def load(cls, path: str | Path) -> "History":
        entries: dict[str, HistoryEntry] = {}
        text = Path(path).expanduser().read_text(encoding="utf-8", errors="replace")
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith(("#", "!")):
                continue
            parts = [p.strip() for p in line.split(",")]
            call = parts[0].upper()
            if not call:
                continue
            get = lambda i: parts[i] if len(parts) > i else ""  # noqa: E731
            entries[call] = HistoryEntry(call, get(1), get(2), get(3))
        return cls(entries)

    def lookup(self, call: str) -> HistoryEntry | None:
        call = call.strip().upper()
        hit = self._by_call.get(call)
        if hit:
            return hit
        # W1AW/P, VE3/W1AW ... fall back to the longest part that looks like a call
        if "/" in call:
            parts = sorted(call.split("/"), key=len, reverse=True)
            for part in parts:
                if part in self._by_call:
                    return self._by_call[part]
        return None

    def matches(self, partial: str, limit: int = 8) -> list[HistoryEntry]:
        """Calls containing *partial* (a super-check), prefix matches first."""
        partial = partial.strip().upper()
        if len(partial) < 2:
            return []
        starts = [e for c, e in self._by_call.items() if c.startswith(partial)]
        inside = [e for c, e in self._by_call.items() if partial in c and not c.startswith(partial)]
        return (sorted(starts, key=lambda e: e.call) + sorted(inside, key=lambda e: e.call))[:limit]


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------


@dataclass
class CwtQso:
    call: str
    band: str
    name: str = ""
    exch: str = ""
    date: str = ""         # YYYYMMDD
    time: str = ""         # HHMM or HHMMSS
    freq_khz: float = 0.0
    dupe: bool = False


@dataclass
class CwtScore:
    qsos: int = 0          # counted QSOs (dupes excluded)
    dupes: int = 0
    mults: int = 0
    per_band: dict[str, int] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return self.qsos * self.mults


def is_dupe(call: str, band: str, worked: list[CwtQso]) -> bool:
    call = call.strip().upper()
    return any(q.call == call and q.band == band and not q.dupe for q in worked)


def compute_score(qsos: list[CwtQso]) -> CwtScore:
    """Score QSOs given in logging order; flags ``dupe`` on the records it finds."""
    score = CwtScore()
    seen: set[tuple[str, str]] = set()
    calls: set[str] = set()
    for q in qsos:
        key = (q.call, q.band)
        q.dupe = key in seen
        if q.dupe:
            score.dupes += 1
            continue
        seen.add(key)
        calls.add(q.call)
        score.qsos += 1
        score.per_band[q.band] = score.per_band.get(q.band, 0) + 1
    score.mults = len(calls)
    return score


def band_for(freq_khz: float) -> str:
    return freq_to_band(freq_khz)


# ---------------------------------------------------------------------------
# Cabrillo
# ---------------------------------------------------------------------------


def cabrillo(
    qsos: list[CwtQso], my_call: str, my_name: str, my_exch: str, score: CwtScore | None = None
) -> str:
    """Cabrillo 3.0 log.  Dupes are kept in the log (the sponsor's checker drops them)."""
    score = score or compute_score(qsos)
    lines = [
        "START-OF-LOG: 3.0",
        f"CONTEST: {CONTEST_ID}",
        f"CALLSIGN: {my_call}",
        "CATEGORY-MODE: CW",
        f"CLAIMED-SCORE: {score.total}",
        "CREATED-BY: 5trig",
        f"NAME: {my_name}",
    ]
    for q in qsos:
        d = q.date
        date = f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 else d
        lines.append(
            f"QSO: {round(q.freq_khz):>5} CW {date} {q.time[:4]} "
            f"{my_call:<13} {my_name:<10} {my_exch:<6} "
            f"{q.call:<13} {q.name:<10} {q.exch:<6}"
        )
    lines.append("END-OF-LOG:")
    return "\n".join(lines) + "\n"
