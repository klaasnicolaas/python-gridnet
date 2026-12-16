"""Run both read-only examples against sanitized LAN responses."""

import json
from unittest.mock import call, patch

import pytest
from examples import device, smartbridge

from gridnet import GridNet

from . import load_fixtures


@pytest.mark.parametrize(
    ("identity", "readings", "power"),
    [
        ("device.json", "smartbridge.json", 338),
        ("sbwf4612/3.5.1/info.json", "sbwf4612/3.5.1/meter-now.json", 330),
    ],
)
async def test_examples(
    identity: str, readings: str, power: int, capsys: pytest.CaptureFixture[str]
) -> None:
    """Expose only public device fields and measurements from the two GETs."""
    info = json.loads(load_fixtures(identity))
    meter = json.loads(load_fixtures(readings))
    with patch.object(GridNet, "_request", side_effect=[info, meter]) as request:
        await device.main("bridge.local")
        await smartbridge.main("bridge.local")
        assert request.await_args_list == [call("info"), call("meter/now")]
    out, err = capsys.readouterr()
    assert not err
    assert info["model"] in out
    assert info["fw"] in out
    assert info["id"] not in out
    assert info["batch"] not in out
    assert f"{power} W" in out
    assert out.count("kWh") == 2
