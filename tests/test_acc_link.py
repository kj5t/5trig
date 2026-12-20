"""Tests for the acc-scope Pico USB packet parser."""

import struct

import numpy as np
from fivetr.spectrum.acc_link import (
    FRAME_LEN,
    PacketParser,
    PacketType,
    Status,
    waterfall_line,
)


def packet(ptype: int, payload: bytes, seq: int = 0, flags: int = 1) -> bytes:
    return struct.pack("<2sBBHH", b"\xA5\x5A", ptype, flags, seq, len(payload)) + payload


def test_parses_one_frame():
    frame = bytes(range(256)) * 16
    pkts = PacketParser().feed(packet(PacketType.FRAME, frame, seq=7))
    assert len(pkts) == 1
    assert pkts[0].type == PacketType.FRAME
    assert pkts[0].seq == 7
    assert pkts[0].echo_enabled
    assert pkts[0].payload == frame


def test_packet_split_across_reads():
    data = packet(PacketType.CNT, b"alive\0") + packet(PacketType.CNT, b"xyz", seq=1)
    parser = PacketParser()
    got = []
    for i in range(0, len(data), 3):
        got += parser.feed(data[i : i + 3])
    assert [p.payload for p in got] == [b"alive\0", b"xyz"]
    assert parser.resyncs == 0


def test_resyncs_after_garbage():
    parser = PacketParser()
    pkts = parser.feed(b"\x00\x11\xA5\x22" + packet(PacketType.CNT, b"ok"))
    assert [p.payload for p in pkts] == [b"ok"]
    assert parser.resyncs > 0


def test_rejects_bogus_header():
    # A5 5A inside data followed by an unknown type must not swallow the real packet.
    parser = PacketParser()
    pkts = parser.feed(b"\xA5\x5A\x7F\x00\x00\x00\xFF\xFF" + packet(PacketType.CNT, b"ok"))
    assert [p.payload for p in pkts] == [b"ok"]


def test_status_payload():
    payload = struct.pack("<IIIIIIHH", 5000, 120, 2, 0, 5, 30, 4096, 4096)
    s = Status.from_payload(packet(PacketType.STATUS, payload)[8:])
    assert s.uptime_ms == 5000
    assert s.frames_captured == 120
    assert s.heartbeats == 5
    assert (s.len_min, s.len_max) == (4096, 4096)


def test_waterfall_line_is_inverted():
    frame = bytearray(FRAME_LEN)
    frame[0:850] = b"\xFF" * 850
    frame[10] = 0x00
    frame[850:1700] = b"\xF0" * 850
    line = waterfall_line(bytes(frame))
    assert line.shape == (850,)
    assert line[0] == 0
    assert line[10] == 255
    assert np.all(waterfall_line(bytes(frame), channel=1) == 0x0F)
