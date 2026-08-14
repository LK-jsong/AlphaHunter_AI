from pathlib import Path

import pytest

from app.market_data import MarketDataError
from app.opend_process import ensure_opend_running


def test_ensure_opend_running_does_not_start_when_port_is_open(monkeypatch):
    monkeypatch.setattr("app.opend_process._port_is_open", lambda host, port: True)

    def unexpected_start(*args, **kwargs):
        raise AssertionError("OpenD should not be started")

    monkeypatch.setattr("app.opend_process.subprocess.Popen", unexpected_start)

    assert ensure_opend_running("127.0.0.1", 11111, Path("OpenD.exe")) is False


def test_ensure_opend_running_starts_and_waits_for_port(monkeypatch):
    executable = Path("test-opend") / "OpenD.exe"
    monkeypatch.setattr(Path, "is_file", lambda self: True)
    port_states = iter((False, False, True))
    monkeypatch.setattr(
        "app.opend_process._port_is_open",
        lambda host, port: next(port_states),
    )

    class Process:
        def poll(self):
            return None

    calls = []

    def start(args, **kwargs):
        calls.append((args, kwargs))
        return Process()

    monkeypatch.setattr("app.opend_process.subprocess.Popen", start)

    assert ensure_opend_running("127.0.0.1", 11111, executable) is True
    assert calls == [
        (
            [str(executable.resolve())],
            {"cwd": str(executable.resolve().parent), "close_fds": True},
        )
    ]


def test_ensure_opend_running_reports_missing_executable(monkeypatch):
    monkeypatch.setattr("app.opend_process._port_is_open", lambda host, port: False)

    with pytest.raises(MarketDataError, match="executable was not found"):
        ensure_opend_running("127.0.0.1", 11111, Path("missing") / "OpenD.exe")
