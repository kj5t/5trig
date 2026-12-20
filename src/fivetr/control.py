"""Local command-line control for a running 5trig (no GUI needed).

A tiny line-based protocol on a per-user Unix socket
(``$XDG_RUNTIME_DIR/5trig.sock``, mode 0600).  Only the owning user can talk to it.

Commands: ``status``, ``connect``, ``disconnect``, ``share on``, ``share off``.
Use ``5trig-ctl`` (see :mod:`fivetr.ctl`) as the client.
"""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .ui.main_window import MainWindow

logger = logging.getLogger(__name__)


def socket_path() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/5trig-{os.getuid()}"
    Path(base).mkdir(mode=0o700, exist_ok=True)
    return Path(base) / "5trig.sock"


class ControlServer:
    def __init__(self, window: MainWindow) -> None:
        self._w = window
        self._server: asyncio.AbstractServer | None = None
        self._path = socket_path()

    async def start(self) -> None:
        if self._path.exists():
            self._path.unlink()
        old_umask = os.umask(0o177)
        try:
            self._server = await asyncio.start_unix_server(self._handle, path=str(self._path))
        finally:
            os.umask(old_umask)
        os.chmod(self._path, 0o600)
        logger.info("Control socket listening on %s", self._path)

    async def stop(self) -> None:
        if self._server:
            self._server.close()
            self._server = None
        self._path.unlink(missing_ok=True)

    # ------------------------------------------------------------------

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            line = await asyncio.wait_for(reader.readline(), timeout=5)
            reply = await self._dispatch(line.decode(errors="replace").split())
        except Exception as e:  # noqa: BLE001 - report anything back to the client
            reply = f"error: {e}"
        writer.write((reply + "\n").encode())
        await writer.drain()
        writer.close()

    def _status(self) -> str:
        w = self._w
        rm = w._config.remote
        mode = "client" if rm.client_enabled else "shack"
        connected = w._radio is not None
        sharing = w._remote_server is not None
        parts = [
            f"mode: {mode}",
            f"radio: {'connected' if connected else 'disconnected'}",
            f"sharing: {'on' if sharing else 'off'}",
        ]
        if sharing:
            parts.append(
                f"listen: {rm.share_host}:{rm.server_port} "
                f"audio-udp:{rm.audio_udp_port if rm.audio_stream else 'off'} "
                f"tx-udp:{rm.tx_audio_udp_port if rm.tx_audio_sink else 'off'}"
            )
        return "\n".join(parts)

    async def _wait_for(self, predicate, timeout: float = 15.0) -> bool:
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        while loop.time() < end:
            if predicate():
                return True
            await asyncio.sleep(0.2)
        return predicate()

    async def _dispatch(self, argv: list[str]) -> str:
        w = self._w
        cmd = argv[0].lower() if argv else ""

        if cmd == "status":
            return self._status()

        if cmd == "connect":
            if w._radio is None:
                w._connect_btn.setChecked(True)
            ok = await self._wait_for(lambda: w._radio is not None)
            return self._status() if ok else "error: radio did not connect (see 5trig log)"

        if cmd == "disconnect":
            if w._connect_btn.isChecked():
                w._connect_btn.setChecked(False)
            ok = await self._wait_for(lambda: w._radio is None)
            return self._status() if ok else "error: disconnect timed out"

        if cmd == "share" and len(argv) == 2 and argv[1].lower() in ("on", "off"):
            if argv[1].lower() == "on":
                if w._radio is None:
                    return "error: radio is not connected (run: 5trig-ctl connect)"
                if w._remote_server is None:
                    w._share_btn.setChecked(True)
                ok = await self._wait_for(lambda: w._remote_server is not None)
                if not ok:
                    return "error: sharing failed to start (see 5trig log)"
                # _start_remote_server may still be binding; give it a moment to fail
                await asyncio.sleep(0.5)
                if w._remote_server is None:
                    return "error: sharing failed to start (port in use?)"
            else:
                if w._share_btn.isChecked():
                    w._share_btn.setChecked(False)
                if not await self._wait_for(lambda: w._remote_server is None):
                    return "error: could not stop sharing"
            return self._status()

        return "usage: status | connect | disconnect | share on | share off"
