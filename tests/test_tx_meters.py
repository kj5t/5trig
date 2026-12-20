from __future__ import annotations

import pytest

from fivetr.cat.base import Meters
from fivetr.cat.ftdx10 import FTdx10
from fivetr.cat.meter_cal import swr_from_raw, watts_from_raw
from fivetr.cat import txmeters


def test_swr_calibration_points():
    assert swr_from_raw(0) == 1.0
    assert swr_from_raw(52) == pytest.approx(1.5)
    assert swr_from_raw(126) == pytest.approx(3.0)
    assert 1.5 < swr_from_raw(70) < 2.0


def test_power_calibration():
    assert watts_from_raw(0) == 0
    assert watts_from_raw(212) == pytest.approx(100.0)


def test_rm_reply_sets_meters():
    r = FTdx10()
    r._dispatch_response(b"RM5150000;RM6052000;RM4010000;")
    mv = r.state.meter_values
    assert mv[Meters.POWER] == pytest.approx(150 / 255)
    assert mv[Meters.SWR] == pytest.approx(52 / 255)
    assert mv[Meters.ALC] == pytest.approx(10 / 255)


def test_rm_ignores_smeter_and_garbage():
    r = FTdx10()
    r._dispatch_response(b"RM1100000;RM6xx;")
    assert Meters.SMETER not in r.state.meter_values
    assert Meters.SWR not in r.state.meter_values


def test_swr_only_polled_while_transmitting(monkeypatch):
    r = FTdx10()
    raws = lambda: [c.raw for c in r.build_poll_commands()]
    assert b"RM5;" in raws() and b"RM6;" not in raws()
    r._dispatch_response(b"RM5100000;")
    assert b"RM6;" in raws()
    t = [txmeters.time.monotonic() + txmeters.TX_TAIL_S + 1]
    monkeypatch.setattr(txmeters.time, "monotonic", lambda: t[0])
    assert b"RM6;" not in raws()
