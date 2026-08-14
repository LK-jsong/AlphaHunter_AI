from __future__ import annotations

from pathlib import Path
import socket
import subprocess
import threading
import time

from app.market_data import MarketDataError


_START_LOCK = threading.Lock()


def _port_is_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=0.5):
            return True
    except OSError:
        return False


def ensure_opend_running(
    host: str,
    port: int,
    executable: Path,
    timeout_seconds: float = 45,
) -> bool:
    """Start the local OpenD process when needed and wait for its API port.

    Returns True when this call started OpenD, and False when it was already
    accepting connections.
    """
    if _port_is_open(host, port):
        return False

    with _START_LOCK:
        if _port_is_open(host, port):
            return False

        executable = Path(executable).expanduser().resolve()
        if not executable.is_file():
            raise MarketDataError(f"OpenD executable was not found: {executable}")

        try:
            process = subprocess.Popen(
                [str(executable)],
                cwd=str(executable.parent),
                close_fds=True,
            )
        except OSError as exc:
            raise MarketDataError(f"Could not start OpenD: {exc}") from exc

        deadline = time.monotonic() + max(0.0, timeout_seconds)
        while time.monotonic() <= deadline:
            if _port_is_open(host, port):
                return True
            return_code = process.poll()
            if return_code is not None:
                raise MarketDataError(
                    f"OpenD exited before its API became available (exit code {return_code})."
                )
            time.sleep(0.25)

        raise MarketDataError(
            f"OpenD started but did not accept connections at {host}:{port} "
            f"within {timeout_seconds:g} seconds."
        )
