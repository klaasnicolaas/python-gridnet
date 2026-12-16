"""Verify live polling without network access or real delays."""

import asyncio
import json
from unittest.mock import call, patch

import pytest

from gridnet import (
    GridNet,
    GridNetAuthenticationError,
    GridNetConnectionError,
    GridNetUnavailableError,
    GridNetUnsupportedEndpointError,
    Measurement,
    Phase,
    SmartBridge,
)
from gridnet.cli.app import run

from . import load_fixtures

LIVE = ["--host", "bridge.local", "live"]
METER = SmartBridge(-42, 10.1, 0.0, power_time=100, import_time=50)
PHASE = {"L1": Phase(current=Measurement(0, "mA", 100))}


@pytest.mark.parametrize(
    "args", [["--interval", "1"], ["--count", "0"], ["--interval", "nan"]]
)
def test_limits(args: list[str]) -> None:
    """Reject invalid limits before opening the client."""
    with patch.object(GridNet, "_request") as request:
        assert run([*LIVE, *args]) == 2
        request.assert_not_called()


def test_lines(capsys: pytest.CaptureFixture[str]) -> None:
    """Advance the clock past the freshness threshold with no real sleep."""
    with (
        patch("gridnet.cli.live.time", side_effect=[100, 131]),
        patch.object(asyncio, "sleep") as sleep,
        patch.object(GridNet, "smartbridge", autospec=True, return_value=METER) as read,
        patch.object(GridNet, "phases", autospec=True, return_value=PHASE),
        patch.object(GridNet, "close", autospec=True) as close,
    ):
        assert (
            run(["--json", *LIVE, "--count", "2", "--phases", "--interval", "2"]) == 0
        )
        sleep.assert_awaited_once_with(2)
        close.assert_awaited_once()
        assert read.await_args_list[0].args[0] is read.await_args_list[1].args[0]
    out, err = capsys.readouterr()
    assert not err
    first, last = map(json.loads, out.splitlines())
    rows = first["readings"]
    assert rows["power"] == {"value": -42, "unit": "W", "time": 100, "state": "current"}
    assert rows["import"]["state"] == "stale"
    assert rows["export"]["value"] == 0
    assert rows["export"]["state"] == "unknown"
    assert rows["L1.current"] == {
        "value": 0,
        "unit": "mA",
        "time": 100,
        "state": "current",
    }
    assert rows["L1.voltage"]["state"] == "missing"
    assert rows["L1.voltage"]["value"] is None
    assert last["readings"]["power"]["state"] == "stale"


def test_routes(capsys: pytest.CaptureFixture[str]) -> None:
    """Unsupported phases are probed only once. Never fetch identity or history."""
    now = json.loads(load_fixtures("sbwf4612/3.5.1/meter-now.json"))
    with (
        patch.object(
            GridNet, "_request", side_effect=[now, GridNetUnsupportedEndpointError, now]
        ) as request,
        patch.object(asyncio, "sleep") as sleep,
    ):
        assert run(["--json", *LIVE, "--count", "2", "--phases"]) == 0
        assert request.await_args_list == [
            call("meter/now"),
            call("meter/elec/phase"),
            call("meter/now"),
        ]
        sleep.assert_awaited_once_with(5)
    assert all(
        json.loads(line)["phases"] == "unsupported"
        for line in capsys.readouterr().out.splitlines()
    )


def test_backoff(capsys: pytest.CaptureFixture[str]) -> None:
    """Bound retries, clear failures after recovery and keep zero distinct."""
    with (
        patch.object(
            GridNet,
            "smartbridge",
            autospec=True,
            side_effect=[GridNetConnectionError] * 5
            + [METER, GridNetUnavailableError, METER],
        ),
        patch.object(asyncio, "sleep") as sleep,
        patch.object(GridNet, "phases") as phases,
    ):
        assert run(["--json", *LIVE, "--count", "8"]) == 0
        phases.assert_not_called()
        assert sleep.await_args_list == [call(n) for n in (10, 20, 40, 60, 60, 5, 10)]
    frames = list(map(json.loads, capsys.readouterr().out.splitlines()))
    assert frames[6]["readings"]["export"]["value"] is None
    assert frames[6]["backoff_s"] == 10
    assert frames[-1]["backoff_s"] is None


def test_partial(capsys: pytest.CaptureFixture[str]) -> None:
    """Skip phases on a failed meter read and retain totals on a phase failure."""
    with (
        patch.object(
            GridNet,
            "smartbridge",
            autospec=True,
            side_effect=[GridNetUnavailableError, METER, METER],
        ),
        patch.object(
            GridNet, "phases", autospec=True, side_effect=[GridNetConnectionError, {}]
        ) as phases,
        patch.object(asyncio, "sleep") as sleep,
    ):
        assert run(["--json", *LIVE, "--count", "3", "--phases"]) == 0
        assert phases.await_count == 2
        assert sleep.await_args_list == [call(10), call(20)]
    first, second, third = map(json.loads, capsys.readouterr().out.splitlines())
    assert first["phases"] == "unavailable"
    assert second["readings"]["power"]["value"] == -42
    assert third["phases"] == "missing"


@pytest.mark.parametrize(
    ("error", "code"),
    [(GridNetAuthenticationError, 3), (GridNetUnsupportedEndpointError, 5)],
)
def test_stop(error: type[Exception], code: int) -> None:
    """Fatal meter errors terminate even an unlimited stream."""
    with (
        patch.object(GridNet, "smartbridge", autospec=True, side_effect=error) as read,
        patch.object(GridNet, "close", autospec=True) as close,
        patch.object(asyncio, "sleep") as sleep,
    ):
        assert run(LIVE) == code
        read.assert_awaited_once()
        sleep.assert_not_called()
        close.assert_awaited_once()


def test_cancel(capsys: pytest.CaptureFixture[str]) -> None:
    """Cancellation during the wait closes the shared session and live display."""
    with (
        patch.object(GridNet, "smartbridge", autospec=True, return_value=METER),
        patch.object(GridNet, "close", autospec=True) as close,
        patch.object(asyncio, "sleep", side_effect=asyncio.CancelledError),
        patch("gridnet.cli.live.Console.is_terminal", new=True),
        patch("gridnet.cli.live.Live") as live,
    ):
        assert run(LIVE) == 130
        close.assert_awaited_once()
        live.return_value.__exit__.assert_called_once()
    assert "Cancelled" in capsys.readouterr().err


def test_table(capsys: pytest.CaptureFixture[str]) -> None:
    """Render plain tables for redirected output including units and failures."""
    with (
        patch.object(
            GridNet,
            "smartbridge",
            autospec=True,
            side_effect=[GridNetUnavailableError, METER],
        ),
        patch.object(GridNet, "phases", autospec=True, return_value=PHASE),
        patch.object(asyncio, "sleep"),
        patch("gridnet.cli.live.Console.is_terminal", new=False),
    ):
        assert run([*LIVE, "--count", "2", "--phases"]) == 0
    out = capsys.readouterr().out
    for marker in ("Temporary failure", "-42 W", "0.0 kWh", "0 mA", "missing", "stale"):
        assert marker in out
