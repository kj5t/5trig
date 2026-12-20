"""Map a Maidenhead grid square to a US state using bundled boundary polygons."""

from __future__ import annotations

import json
import math
from functools import lru_cache
from importlib import resources

# A grid centre that falls just outside every polygon (coast, coarse boundaries) is
# assigned to the nearest state if one lies within this many degrees.
_NEAREST_MAX_DEG = 0.6


def grid_to_latlon(grid: str) -> tuple[float, float] | None:
    """Centre of a 4- or 6-character Maidenhead locator as (lat, lon), or None."""
    g = grid.strip()
    if len(g) not in (4, 6):
        return None
    try:
        lon = (ord(g[0].upper()) - 65) * 20 - 180
        lat = (ord(g[1].upper()) - 65) * 10 - 90
        lon += int(g[2]) * 2
        lat += int(g[3])
        if len(g) == 6:
            lon += (ord(g[4].upper()) - 65) * (2 / 24) + (1 / 24)
            lat += (ord(g[5].upper()) - 65) * (1 / 24) + (1 / 48)
        else:
            lon += 1.0
            lat += 0.5
    except (ValueError, TypeError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return lat, lon


@lru_cache(maxsize=1)
def _load() -> dict[str, list[list[list[float]]]]:
    with resources.files("fivetr").joinpath("resources", "us_states.json").open("r") as f:
        return json.load(f)


def _inside(lon: float, lat: float, ring: list[list[float]]) -> bool:
    inside = False
    j = len(ring) - 1
    for i, (xi, yi) in enumerate(ring):
        xj, yj = ring[j]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _ring_distance(lon: float, lat: float, ring: list[list[float]]) -> float:
    return min(math.hypot(x - lon, y - lat) for x, y in ring)


def state_for_latlon(lat: float, lon: float) -> str:
    """US state abbreviation containing the point, or '' if none is close enough."""
    polys = _load()
    best, best_d = "", _NEAREST_MAX_DEG
    for abbr, rings in polys.items():
        for ring in rings:
            if _inside(lon, lat, ring):
                return abbr
            d = _ring_distance(lon, lat, ring)
            if d < best_d:
                best, best_d = abbr, d
    return best


def state_for_grid(grid: str) -> str:
    pos = grid_to_latlon(grid)
    return state_for_latlon(*pos) if pos else ""
