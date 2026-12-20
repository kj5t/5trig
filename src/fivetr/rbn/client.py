"""
Reverse Beacon Network telnet client.

Connects to the RBN spot feed, logs in with a callsign and emits RbnSpot objects
via registered callbacks.  Spots are tagged with the spotter's US state when the
skimmer directory (see nodes.py) knows the skimmer.

Feeds:
  telnet.reversebeacon.net:7000   CW, RTTY, PSK  (~4 spots/s)
  telnet.reversebeacon.net:7001   FT8, FT4        (~30 spots/s)
"""

from __future__ import annotations

import asyncio
import logging
from typing import Callable

import httpx

from ..cluster.client import ClusterClient
from .nodes import fetch_nodes
from .spot import RbnSpot

logger = logging.getLogger(__name__)

SpotCallback = Callable[[RbnSpot], None]


class RbnClient:
    """Async RBN telnet client with automatic reconnect."""

    RECONNECT_DELAY = 30        # seconds between connection attempts
    NODES_REFRESH = 6 * 3600    # seconds between skimmer-directory refreshes
    NODES_RETRY = 300           # retry delay after a failed directory fetch

    def __init__(self, host: str, port: int, callsign: str) -> None:
        self.host = host
        self.port = port
        self.callsign = callsign.upper()

        self._spot_callbacks: list[SpotCallback] = []
        self._running = False
        self._tasks: list[asyncio.Task] = []
        self._writer: asyncio.StreamWriter | None = None
        self.connected = False
        self._skimmer_states: dict[str, str] = {}

    def add_spot_callback(self, cb: SpotCallback) -> None:
        self._spot_callbacks.append(cb)

    async def start(self) -> None:
        self._running = True
        self._tasks = [
            asyncio.create_task(self._run_loop()),
            asyncio.create_task(self._nodes_loop()),
        ]

    async def stop(self) -> None:
        self._running = False
        for t in self._tasks:
            t.cancel()
        self._tasks = []
        if self._writer:
            self._writer.close()

    # ------------------------------------------------------------------

    async def _nodes_loop(self) -> None:
        async with httpx.AsyncClient(timeout=20.0) as client:
            while self._running:
                delay = self.NODES_REFRESH
                try:
                    self._skimmer_states = await fetch_nodes(client)
                    logger.info("RBN skimmer directory: %d US skimmers located",
                                len(self._skimmer_states))
                except httpx.HTTPError as e:
                    logger.warning("RBN skimmer directory fetch failed: %s", e)
                    delay = self.NODES_RETRY
                except Exception:
                    logger.exception("RBN skimmer directory error")
                    delay = self.NODES_RETRY
                await asyncio.sleep(delay)

    async def _run_loop(self) -> None:
        while self._running:
            try:
                await self._connect_and_read()
            except (ConnectionRefusedError, OSError, TimeoutError) as e:
                logger.warning("RBN connection failed: %s — retry in %ds", e, self.RECONNECT_DELAY)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("RBN client error")
            if self._running:
                await asyncio.sleep(self.RECONNECT_DELAY)

    async def _connect_and_read(self) -> None:
        logger.info("Connecting to RBN %s:%d", self.host, self.port)
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port), timeout=15
        )
        self._writer = writer
        # The "Please enter your call:" prompt has no trailing newline, so line-based
        # prompt detection would never see it.  Send the callsign straight away.
        writer.write((self.callsign + "\r\n").encode())
        await writer.drain()
        self.connected = True
        logger.info("RBN connected as %s", self.callsign)

        try:
            async for line in ClusterClient._read_lines(reader):
                spot = RbnSpot.parse(line)
                if spot is None:
                    continue
                spot.spotter_state = self._skimmer_states.get(spot.skimmer, "")
                for cb in self._spot_callbacks:
                    try:
                        cb(spot)
                    except Exception:
                        logger.exception("RBN spot callback error")
        finally:
            writer.close()
            self.connected = False
            self._writer = None
