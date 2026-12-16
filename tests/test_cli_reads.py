"""Exercise the CLI through the public methods with stored LAN responses."""

import json
from unittest.mock import call, patch

import pytest

from gridnet import (
    GridNet,
    GridNetAuthenticationError,
    GridNetError,
    GridNetUnavailableError,
    GridNetUnsupportedEndpointError,
)
from gridnet.cli.app import run

from . import load_fixtures

HOST = ["--host", "bridge.local"]
NEW = "sbwf4612/3.5.1/"


def _read(
    command: str, responses: dict[str, object], capsys: pytest.CaptureFixture[str]
) -> tuple[str, dict[str, object]]:
    """Check both formats and the exact LAN call sequence."""
    outputs = []
    for flags in ([], ["--json"]):
        with patch.object(
            GridNet, "_request", side_effect=list(responses.values())
        ) as request:
            assert run([*HOST, *flags, *command.split()]) == 0
            assert request.await_args_list == [call(path) for path in responses]
        out, err = capsys.readouterr()
        assert not err
        assert "REDACTED" not in out
        assert "0000:0000" not in out
        outputs.append(out)
    return outputs[0], json.loads(outputs[1])


@pytest.mark.parametrize(
    ("identity", "meter", "model", "expected"),
    [
        ("device.json", "smartbridge.json", "SBWF3102", (338, 17762.1, 21214.6)),
        (NEW + "info.json", NEW + "meter-now.json", "SBWF4612", (330, 1234.6, 0.0)),
    ],
)
def test_device_reads(
    identity: str,
    meter: str,
    model: str,
    expected: tuple[int, float, float],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Compare the two devices, including zero export and legacy precision."""
    device = json.loads(load_fixtures(identity))
    now = json.loads(load_fixtures(meter))
    table, info = _read("info", {"info": device}, capsys)
    assert model in table
    assert info == {
        "manufacturer": "NET2GRID",
        "model": model,
        "firmware": device["fw"],
        "hardware": 1,
    }
    table, data = _read("meter", {"meter/now": now}, capsys)
    assert "kWh" in table
    assert "UTC" in table
    assert (data["power_w"], data["import_kwh"], data["export_kwh"]) == expected
    assert data["power_time"] == now["elec"]["power"]["now"]["time"]
    table, summary = _read("validate", {"info": device, "meter/now": now}, capsys)
    assert model in table
    assert summary["model"] == model
    assert summary["export_kwh"] == expected[2]


def test_meter_info(capsys: pytest.CaptureFixture[str]) -> None:
    """Request status alone and leave serial numbers out of both formats."""
    status = json.loads(load_fixtures(NEW + "meter-info.json"))
    table, data = _read("meter info", {"meter/info": status}, capsys)
    assert "2023-11-14 22:13:21 UTC" in table
    assert "Gas" in table
    assert "—" in table
    assert data == {"time": 1700000001, "electricity": "ok", "gas": None}


def test_phases(capsys: pytest.CaptureFixture[str]) -> None:
    """Keep the original milliamps and sample times for each phase."""
    phases = json.loads(load_fixtures(NEW + "meter-elec-phase.json"))
    table, data = _read("phases", {"meter/elec/phase": phases}, capsys)
    assert "L1" in table
    assert "2000 mA" in table
    assert "231 V" in table
    assert "L2" not in table
    assert data == {"L1": phases["L1"]}


def test_partial_phase(capsys: pytest.CaptureFixture[str]) -> None:
    """Missing, zero and negative measurements remain distinct."""
    phase = {
        "power": {"value": -45, "unit": "W", "time": 0},
        "current": {"value": 0, "unit": "mA", "time": 2},
    }
    table, data = _read("phases", {"meter/elec/phase": {"L2": phase}}, capsys)
    assert "-45 W" in table
    assert "0 mA" in table
    assert "—" in table
    assert "1970-01-01 00:00:00 UTC" in table
    assert data == {"L2": {**phase, "voltage": None}}
    table, data = _read("phases", {"meter/elec/phase": {"status": "ok"}}, capsys)
    assert "No phase" in table
    assert data == {}


def test_meter_times(capsys: pytest.CaptureFixture[str]) -> None:
    """Use each reading's own time and never substitute the local clock."""
    now = json.loads(load_fixtures(NEW + "meter-now.json"))
    now["elec"]["power"]["now"]["value"] = -50
    now["elec"]["import"]["now"]["time"] = 0
    del now["elec"]["export"]["now"]["time"]
    table, data = _read("meter", {"meter/now": now}, capsys)
    assert "-50" in table
    assert "1970-01-01" in table
    assert "—" in table
    assert data["import_time"] == 0
    assert data["export_time"] is None


@pytest.mark.parametrize(
    ("command", "error", "code"),
    [
        ("info", GridNetAuthenticationError, 3),
        ("meter", GridNetUnavailableError, 6),
        ("meter info", GridNetUnsupportedEndpointError, 5),
        ("phases", GridNetAuthenticationError, 3),
    ],
)
def test_read_failure(
    command: str,
    error: type[GridNetError],
    code: int,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Use shared diagnostics with no fallback reads."""
    with patch.object(
        GridNet, "_request", side_effect=error("private-marker")
    ) as request:
        assert run([*HOST, "--json", *command.split()]) == code
        request.assert_awaited_once()
    out, err = capsys.readouterr()
    assert not out
    assert "private-marker" not in err
    assert json.loads(err)["error"]["code"] == code


def test_out_of_range_timestamp(capsys: pytest.CaptureFixture[str]) -> None:
    """Preserve raw seconds when the platform cannot format the device time."""
    seconds = 10**20
    table, data = _read("meter info", {"meter/info": {"time": seconds}}, capsys)
    assert str(seconds) in table
    assert data["time"] == seconds
