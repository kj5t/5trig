"""Tests for RBN spot parsing, skimmer state lookup and spot filtering."""

import pytest

from fivetr.rbn.filter import RbnFilter
from fivetr.rbn.nodes import parse_nodes
from fivetr.rbn.spot import RbnSpot
from fivetr.rbn.states import grid_to_latlon, state_for_grid

_CW = "DX de WZ7I-#:    7054.00  W9DLN          CW    38 dB  15 WPM  CQ      2212Z"
_FT8 = "DX de ON6URE-1-#:  3573.00  DO8MIL         FT8   -2 dB  JO30    CQ      2212Z"
_FT8_NOGRID = "DX de G0TMX-#:   5357.00  HA1AX          FT8   -8 dB          CQ      2212Z"
_BEACON = "DX de W3LPL-#:   14100.00  DK0WCY         CW    20 dB  22 WPM  BEACON  1200Z"


def _spot(call="W9DLN", band_khz=7054.0, state=""):
    s = RbnSpot(skimmer="WZ7I", dx_call=call, freq_khz=band_khz, mode="CW",
                snr=10, wpm=20, kind="CQ", time_utc="1200")
    s.spotter_state = state
    return s


class TestParse:
    def test_cw(self):
        s = RbnSpot.parse(_CW)
        assert s is not None
        assert (s.skimmer, s.dx_call, s.mode, s.snr, s.wpm, s.kind, s.time_utc) == (
            "WZ7I", "W9DLN", "CW", 38, 15, "CQ", "2212")
        assert s.freq_khz == 7054.0
        assert s.band == "40m"

    def test_digital_with_grid_strips_ssid(self):
        s = RbnSpot.parse(_FT8)
        assert s is not None
        assert s.skimmer == "ON6URE"
        assert (s.dx_call, s.mode, s.snr, s.wpm, s.kind) == ("DO8MIL", "FT8", -2, None, "CQ")

    def test_digital_without_grid(self):
        s = RbnSpot.parse(_FT8_NOGRID)
        assert s is not None and s.snr == -8 and s.kind == "CQ"

    def test_beacon(self):
        s = RbnSpot.parse(_BEACON)
        assert s is not None and s.kind == "BEACON" and s.band == "20m"

    @pytest.mark.parametrize("line", ["", "Please enter your call:", "KJ5T de RELAY 20-Dec-2026 22:12Z >"])
    def test_non_spots(self, line):
        assert RbnSpot.parse(line) is None


class TestStates:
    @pytest.mark.parametrize("grid,state", [
        ("EM12", "TX"),      # Dallas
        ("EM12ab", "TX"),
        ("FN20RQ", "NJ"),
        ("DM79", "CO"),      # Denver
        ("CN87", "WA"),      # Seattle
        ("BL11", "HI"),      # Honolulu
    ])
    def test_us_grids(self, grid, state):
        assert state_for_grid(grid) == state

    @pytest.mark.parametrize("grid", ["JO30", "IO91", "PF95", "ZZ99", "", "EM"])
    def test_non_us_or_invalid(self, grid):
        assert state_for_grid(grid) == ""

    def test_grid_centre(self):
        lat, lon = grid_to_latlon("EM12")
        assert (lat, lon) == (32.5, -97.0)


_NODES_HTML = """
<tr class="online total">
<td><a href="/dxsd1.php?f=0&c=KC0VKN&t=de" title="x">
    KC0VKN </a> </td>
<td class="right">40m</a></td>
<td>EN72LO</td>
<td><a href="/dxsd1.php?t=x&id_dxcc_de=179" title="United States">
      K</a></td>
<td>NA</td><td>8</td><td>4</td><td>18 years ago</td><td>online</td>
</tr>
<tr class="online total">
<td><a href="/dxsd1.php?f=0&c=DF7GB&t=de" title="x">
    DF7GB </a> </td>
<td class="right">20m</a></td>
<td>JO31AK</td>
<td><a href="/dxsd1.php?t=x&id_dxcc_de=230" title="Germany">
      DL</a></td>
<td>EU</td><td>28</td><td>14</td><td>3 years ago</td><td>online</td>
</tr>
"""


def test_parse_nodes_keeps_us_skimmers_only():
    assert parse_nodes(_NODES_HTML) == {"KC0VKN": "MI"}


class TestFilter:
    def test_empty_matches_all(self):
        assert RbnFilter.from_text().matches(_spot())

    def test_band(self):
        f = RbnFilter.from_text(band="40m")
        assert f.matches(_spot(band_khz=7054.0))
        assert not f.matches(_spot(band_khz=14025.0))

    def test_band_list_case_insensitive(self):
        f = RbnFilter.from_text(band="20M, 40m")
        assert f.matches(_spot(band_khz=14025.0)) and f.matches(_spot(band_khz=7054.0))
        assert not f.matches(_spot(band_khz=21025.0))

    def test_state(self):
        f = RbnFilter.from_text(state="tx ok")
        assert f.matches(_spot(state="TX")) and f.matches(_spot(state="OK"))
        assert not f.matches(_spot(state="CA"))
        assert not f.matches(_spot(state=""))      # unknown state never matches a state filter

    @pytest.mark.parametrize("pattern,call,expected", [
        ("W1*", "W1AW", True),
        ("W1*", "K1AW", False),
        ("w1*", "W1AW", True),
        ("K?ABC", "K1ABC", True),
        ("K?ABC", "K12ABC", False),
        ("*/P", "N5XX/P", True),
        ("*/P", "N5XX", False),
        ("W9DLN", "W9DLN", True),
        ("W9DLN", "W9DLNX", False),       # no wildcard: exact match
        ("*", "ANYTHING", True),
        ("W1*, K5*", "K5OHY", True),
    ])
    def test_call_wildcards(self, pattern, call, expected):
        assert RbnFilter.from_text(call=pattern).matches(_spot(call=call)) is expected

    def test_brackets_are_literal(self):
        assert not RbnFilter.from_text(call="[A-Z]*").matches(_spot(call="W9DLN"))

    def test_fields_are_anded(self):
        f = RbnFilter.from_text(band="40m", state="TX", call="W9*")
        assert f.matches(_spot(state="TX"))
        assert not f.matches(_spot(state="OK"))
        assert not f.matches(_spot(call="K9X", state="TX"))
