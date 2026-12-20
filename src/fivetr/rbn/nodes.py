"""RBN skimmer directory: skimmer callsign -> grid square -> US state.

The telnet spot feed carries only the skimmer's callsign.  RBN publishes the list of
skimmers (with their grid squares) on its website; we fetch it, convert each US
skimmer's grid to a state, and use that to tag spots.
"""

from __future__ import annotations

import logging
import re

import httpx

from .states import state_for_grid

logger = logging.getLogger(__name__)

NODES_URL = "https://www.reversebeacon.net/cont_includes/status.php?t=skt"

# DXCC prefixes (as RBN shows them) whose grids we map to US states.
_US_PREFIXES = {"K", "KL", "KH6", "KP4"}

_ROW_RE = re.compile(r"<tr\b.*?</tr>", re.DOTALL | re.IGNORECASE)
_CALL_RE = re.compile(r't=de"[^>]*>\s*([A-Z0-9/]+)\s*</a>', re.IGNORECASE)
_CELLS_RE = re.compile(r"<td\b[^>]*>(.*?)</td>", re.DOTALL | re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")


def parse_nodes(html: str) -> dict[str, str]:
    """Return {skimmer callsign: state} for US skimmers in the RBN skimmer table."""
    out: dict[str, str] = {}
    for row in _ROW_RE.findall(html):
        call_m = _CALL_RE.search(row)
        if not call_m:
            continue
        cells = [_TAG_RE.sub("", c).strip() for c in _CELLS_RE.findall(row)]
        # columns: callsign, bands, grid, dxcc, continent, itu, cq, first seen, status
        if len(cells) < 4:
            continue
        grid, dxcc = cells[2], cells[3]
        if dxcc.upper() not in _US_PREFIXES:
            continue
        state = state_for_grid(grid)
        if state:
            out[call_m.group(1).upper()] = state
    return out


async def fetch_nodes(client: httpx.AsyncClient | None = None) -> dict[str, str]:
    """Download and parse the skimmer directory.  Raises httpx.HTTPError on failure."""
    if client is not None:
        resp = await client.get(NODES_URL)
        resp.raise_for_status()
        return parse_nodes(resp.text)
    async with httpx.AsyncClient(timeout=20.0) as c:
        return await fetch_nodes(c)
