"""Split operation: CAT commands, reply parsing, rigctl and the remote link."""

import pytest

from fivetr.cat.base import VFO
from fivetr.cat.ft710 import FT710
from fivetr.cat.ftdx10 import FTdx10
from fivetr.cat.ftdx101 import FTdx101
from fivetr.remote.client import RemoteRadio
from fivetr.vcat.rigctl import RigctlHandler

RADIOS = [FT710, FTdx10, FTdx101]


def queued(radio) -> list[bytes]:
    """Raw bytes of everything waiting in the send queue, in priority order."""
    items = []
    while not radio._queue.empty():
        items.append(radio._queue.get_nowait())
    return [cmd.raw for _prio, _seq, cmd in sorted(items, key=lambda i: i[:2])]


@pytest.mark.parametrize("cls", RADIOS)
class TestCatSplit:
    def test_split_on_off_commands(self, cls):
        r = cls()
        r.set_split(True)
        r.set_split(False)
        assert queued(r) == [b"ST1;", b"ST0;"]

    def test_set_split_is_optimistic(self, cls):
        r = cls()
        r.set_split(True)
        assert r.state.split is True

    def test_copy_and_swap(self, cls):
        r = cls()
        r.copy_a_to_b()
        r.swap_vfos()
        assert queued(r) == [b"AB;", b"SV;"]

    def test_reply_updates_state(self, cls):
        r = cls()
        r._dispatch_response(b"ST1;")
        assert r.state.split is True
        r._dispatch_response(b"ST0;")
        assert r.state.split is False

    def test_split_is_slow_polled(self, cls):
        assert b"ST;" in [c.raw for c in cls().build_slow_poll_commands()]

    async def test_reply_mixed_with_freq(self, cls):
        r = cls()
        r._dispatch_response(b"FA014074000;ST1;")
        assert r.state.vfo_a_hz == 14_074_000 and r.state.split is True


class RecordingFT710(FT710):
    def __init__(self) -> None:
        super().__init__()
        self.freqs: list[tuple[int, VFO]] = []
        self.splits: list[bool] = []

    def set_freq(self, hz, vfo=VFO.A):
        self.freqs.append((hz, vfo))

    def set_split(self, on):
        self.splits.append(on)
        self.state.split = on


class TestRigctlSplit:
    @pytest.fixture
    def radio(self):
        r = RecordingFT710()
        r.state.vfo_a_hz = 14_074_000
        r.state.vfo_b_hz = 14_076_000
        return r

    @pytest.fixture
    def handler(self, radio):
        return RigctlHandler(radio)

    def test_set_split_on_and_off(self, handler, radio):
        assert handler.process("S 1 VFOB") == "RPRT 0\n"
        assert handler.process("s") == "1\nVFOB\n"
        assert handler.process("S 0 VFOA") == "RPRT 0\n"
        assert radio.splits == [True, False]

    def test_long_name(self, handler, radio):
        handler.process("\\set_split_vfo 1 VFOB")
        assert radio.splits == [True]

    def test_set_split_rejects_garbage(self, handler, radio):
        assert handler.process("S") == "RPRT -1\n"
        assert handler.process("S x VFOB") == "RPRT -1\n"
        assert radio.splits == []

    def test_split_freq(self, handler, radio):
        assert handler.process("i") == "14076000\n"
        assert handler.process("I 14077500") == "RPRT 0\n"
        assert radio.freqs == [(14_077_500, VFO.B)]


class TestRemoteSplit:
    def test_client_sends_frames(self, monkeypatch):
        r = RemoteRadio("127.0.0.1", 5040)
        sent = []
        monkeypatch.setattr(r, "_send_nowait", lambda msg: sent.append(msg) or True)
        r.set_split(True)
        r.copy_a_to_b()
        r.swap_vfos()
        assert sent == [{"t": "set_split", "on": True}, {"t": "copy_a_to_b"}, {"t": "swap_vfos"}]
        assert r.state.split is True
