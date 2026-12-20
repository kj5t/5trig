#!/usr/bin/env python3
"""
Capture FTDX10 scope frames from the acc-scope Pico and check the layout.

Prints the firmware's status once a second, optionally saves every frame,
and on exit reports which byte ranges of the 4096-byte frames change from
frame to frame, so the documented layout can be checked against your radio.

    python scripts/acc_scope_capture.py /dev/serial/by-id/usb-5trig_5trig_ACC_Scope_*-if00
    python scripts/acc_scope_capture.py PORT --out capture.bin --count 300
    python scripts/acc_scope_capture.py PORT --no-echo     # watch the heartbeat only

Saved files are a sequence of records: u16 LE length, then the raw frame.
"""

from __future__ import annotations

import argparse
import struct
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np
import serial

from fivetr.spectrum.acc_link import (
    FRAME_LEN,
    PacketParser,
    PacketType,
    Status,
    waterfall_line,
)


def changing_ranges(frames: np.ndarray, min_gap: int = 8) -> list[tuple[int, int]]:
    """Return [start, end) offsets of bytes that vary across *frames*."""
    varies = np.flatnonzero(frames.min(axis=0) != frames.max(axis=0))
    ranges: list[tuple[int, int]] = []
    for off in varies:
        if ranges and off - ranges[-1][1] < min_gap:
            ranges[-1] = (ranges[-1][0], off + 1)
        else:
            ranges.append((off, off + 1))
    return ranges


def report(frames: list[bytes], lengths: Counter[int]) -> None:
    print("\nFrame lengths:", ", ".join(f"{n} B x{c}" for n, c in lengths.most_common()))
    full = [f for f in frames if len(f) == FRAME_LEN]
    if len(full) < 2:
        print(f"Need at least two {FRAME_LEN}-byte frames to compare layout.")
        return
    arr = np.frombuffer(b"".join(full), dtype=np.uint8).reshape(len(full), FRAME_LEN)
    print(f"Byte ranges that change across {len(full)} frames:")
    for start, end in changing_ranges(arr):
        print(f"  {start:5d}-{end - 1:5d}  ({end - start} bytes)")
    line = waterfall_line(full[-1])
    print(f"Last waterfall line (bins 0-849, inverted): min {line.min()} "
          f"max {line.max()} mean {line.mean():.1f}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("port", help="acc-scope Pico serial port")
    ap.add_argument("--out", type=Path, help="save frames to this file")
    ap.add_argument("--count", type=int, default=0, help="stop after this many frames")
    ap.add_argument("--keep", type=int, default=200,
                    help="frames held in memory for the layout report (default 200)")
    ap.add_argument("--no-echo", action="store_true",
                    help="don't answer the radio's heartbeat, so it won't stream")
    ap.add_argument("--hex-cnt", action="store_true",
                    help="print every byte the radio sends on the CNT line")
    args = ap.parse_args()

    ser = serial.Serial(args.port, 115200, timeout=0.1)
    ser.dtr = True  # the firmware only sends while the port is open
    ser.write(b"e" if args.no_echo else b"E")

    parser = PacketParser()
    out = args.out.open("wb") if args.out else None
    frames: list[bytes] = []
    lengths: Counter[int] = Counter()
    total = 0
    last_seq: int | None = None
    seq_gaps = 0
    t_last = time.monotonic()
    frames_since = 0

    try:
        while not args.count or total < args.count:
            for pkt in parser.feed(ser.read(8192)):
                if last_seq is not None and pkt.seq != (last_seq + 1) & 0xFFFF:
                    seq_gaps += 1
                last_seq = pkt.seq

                if pkt.type == PacketType.FRAME:
                    total += 1
                    frames_since += 1
                    lengths[len(pkt.payload)] += 1
                    frames.append(pkt.payload)
                    del frames[: -args.keep]
                    if out:
                        out.write(struct.pack("<H", len(pkt.payload)) + pkt.payload)
                elif pkt.type == PacketType.STATUS:
                    s = Status.from_payload(pkt.payload)
                    now = time.monotonic()
                    fps = frames_since / (now - t_last)
                    t_last, frames_since = now, 0
                    echo = "on" if pkt.echo_enabled else "off"
                    print(f"[{s.uptime_ms / 1000:8.1f}s] echo={echo} "
                          f"heartbeats={s.heartbeats} cnt_bytes={s.cnt_bytes} "
                          f"frames={s.frames_captured} ({fps:.1f}/s rx) "
                          f"dropped={s.frames_dropped} overlong={s.frames_overlong} "
                          f"len={s.len_min}-{s.len_max} usb_gaps={seq_gaps} "
                          f"resyncs={parser.resyncs}")
                elif pkt.type == PacketType.CNT and args.hex_cnt:
                    print(f"CNT: {pkt.payload.hex(' ')}  {pkt.payload!r}")
    except KeyboardInterrupt:
        pass
    finally:
        ser.close()
        if out:
            out.close()

    report(frames, lengths)
    return 0


if __name__ == "__main__":
    sys.exit(main())
