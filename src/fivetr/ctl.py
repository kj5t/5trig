"""5trig-ctl — command-line control for a running 5trig.

    5trig-ctl status
    5trig-ctl connect | disconnect
    5trig-ctl share on | share off
    5trig-ctl up        # connect, then share on
"""

from __future__ import annotations

import socket
import sys

from .control import socket_path


def _send(line: str, timeout: float = 30.0) -> str:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(str(socket_path()))
        s.sendall((line + "\n").encode())
        buf = b""
        while chunk := s.recv(4096):
            buf += chunk
    return buf.decode().rstrip()


def main() -> int:
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    try:
        if args[0] == "up":
            for step in ("connect", "share on"):
                out = _send(step)
                if out.startswith("error"):
                    print(out, file=sys.stderr)
                    return 1
            print(out)
            return 0
        out = _send(" ".join(args))
    except (FileNotFoundError, ConnectionRefusedError):
        print("5trig is not running (no control socket).", file=sys.stderr)
        return 2
    print(out)
    return 1 if out.startswith(("error", "usage")) else 0


if __name__ == "__main__":
    sys.exit(main())
