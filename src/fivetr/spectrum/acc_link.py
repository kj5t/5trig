"""
USB packet protocol of the acc-scope Pico firmware (firmware/acc-scope).

The firmware captures the FTDX10's spectrum scope stream from the ACC jack
and forwards it over USB serial as packets::

    A5 5A | type u8 | flags u8 | seq u16 LE | len u16 LE | payload[len]

Packet types:

* ``FRAME``  — one SPI frame exactly as the radio clocked it out.
* ``STATUS`` — firmware counters, sent once a second.
* ``CNT``    — raw bytes the radio sent on the ACC CNT serial line.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from enum import IntEnum

import numpy as np

SYNC = b"\xA5\x5A"
HEADER = struct.Struct("<2sBBHH")
STATUS = struct.Struct("<IIIIIIHH")

FLAG_ECHO = 0x01

# Expected FTDX10 frame layout (from SLTPLAN/FTDX10_WF, same as the FT-710).
FRAME_LEN = 4096
WATERFALL_BINS = 850


class PacketType(IntEnum):
    FRAME = 0x01
    STATUS = 0x02
    CNT = 0x03


@dataclass(frozen=True)
class Packet:
    type: int
    flags: int
    seq: int
    payload: bytes

    @property
    def echo_enabled(self) -> bool:
        return bool(self.flags & FLAG_ECHO)


@dataclass(frozen=True)
class Status:
    uptime_ms: int
    frames_captured: int
    frames_dropped: int
    frames_overlong: int
    heartbeats: int
    cnt_bytes: int
    len_min: int
    len_max: int

    @classmethod
    def from_payload(cls, payload: bytes) -> Status:
        return cls(*STATUS.unpack(payload[: STATUS.size]))


class PacketParser:
    """Incremental parser: feed raw serial bytes, get whole packets back.

    Resynchronises on the next ``A5 5A`` if it starts mid-stream or sees a
    corrupt header.
    """

    def __init__(self, max_payload: int = 8192) -> None:
        self._buf = bytearray()
        self._max_payload = max_payload
        self.resyncs = 0

    def feed(self, data: bytes) -> list[Packet]:
        self._buf += data
        packets: list[Packet] = []
        while True:
            start = self._buf.find(SYNC)
            if start < 0:
                # Keep a trailing A5 in case its 5A is in the next read.
                keep = 1 if self._buf.endswith(SYNC[:1]) else 0
                if len(self._buf) > keep:
                    self.resyncs += 1
                del self._buf[: len(self._buf) - keep]
                return packets
            if start > 0:
                self.resyncs += 1
                del self._buf[:start]
            if len(self._buf) < HEADER.size:
                return packets
            _, ptype, flags, seq, length = HEADER.unpack_from(self._buf)
            if ptype not in PacketType._value2member_map_ or length > self._max_payload:
                # Not a real header; skip this sync and look for the next.
                self.resyncs += 1
                del self._buf[:1]
                continue
            end = HEADER.size + length
            if len(self._buf) < end:
                return packets
            packets.append(Packet(ptype, flags, seq, bytes(self._buf[HEADER.size:end])))
            del self._buf[:end]


def waterfall_line(frame: bytes, channel: int = 0) -> np.ndarray:
    """Return one 850-bin waterfall line from a raw frame.

    The radio sends the scope bytes inverted (0xFF = no signal); this undoes
    that so larger values mean stronger signals.
    """
    start = channel * WATERFALL_BINS
    raw = np.frombuffer(frame, dtype=np.uint8, count=WATERFALL_BINS, offset=start)
    return np.bitwise_not(raw)
