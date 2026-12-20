"""A CW macro sent while the shack link is down must report that it was dropped."""

from __future__ import annotations

from fivetr.remote.client import RemoteRadio


def test_cw_text_reports_drop_when_link_down():
    radio = RemoteRadio("shack.invalid")
    radio._running = True          # started, but no connection (writer is None)
    assert radio._writer is None
    assert radio.cw_send_text("CQ TEST") is False
    assert radio.cw_send_char("E") is False


def test_cw_text_reports_drop_when_not_running():
    radio = RemoteRadio("shack.invalid")
    assert radio.cw_send_text("CQ") is False
