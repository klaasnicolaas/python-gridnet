"""Test optional LAN reads independently of validation."""

import pytest
from aresponses import ResponsesMockServer

from gridnet import (
    GridNet,
    GridNetAuthenticationError,
    GridNetInvalidResponseError,
    GridNetUnsupportedEndpointError,
    Measurement,
    MeterInfo,
    MeterStatus,
    Phase,
)

from . import load_fixtures


async def test_meter_info(
    aresponses: ResponsesMockServer, gridnet_client: GridNet
) -> None:
    """The SBWF4612 response omits gas entirely."""
    aresponses.add(
        "127.0.0.1",
        "/meter/info",
        "GET",
        aresponses.Response(text=load_fixtures("sbwf4612/3.5.1/meter-info.json")),
    )
    assert await gridnet_client.meter_info() == MeterInfo(
        time=1700000001, electricity=MeterStatus("ok", "REDACTED"), gas=None
    )
    aresponses.assert_plan_strictly_followed()


async def test_phases(aresponses: ResponsesMockServer, gridnet_client: GridNet) -> None:
    """The SBWF4612 reports only L1 and uses milliamperes."""
    aresponses.add(
        "127.0.0.1",
        "/meter/elec/phase",
        "GET",
        aresponses.Response(text=load_fixtures("sbwf4612/3.5.1/meter-elec-phase.json")),
    )
    assert await gridnet_client.phases() == {
        "L1": Phase(
            power=Measurement(327, "W", 1700000001),
            current=Measurement(2000, "mA", 1700000001),
            voltage=Measurement(231, "V", 1700000001),
        )
    }
    aresponses.assert_plan_strictly_followed()


async def test_partial_phases(
    aresponses: ResponsesMockServer, gridnet_client: GridNet
) -> None:
    """Keep signed samples and individual times without inventing readings."""
    aresponses.add(
        "127.0.0.1",
        "/meter/elec/phase",
        "GET",
        {
            "status": "ok",
            "L1": {"power": {"value": -12, "unit": "W", "time": 100}},
            "L3": {"current": {"value": 0, "unit": "A", "time": 102}, "power": None},
        },
    )
    assert await gridnet_client.phases() == {
        "L1": Phase(power=Measurement(-12, "W", 100)),
        "L3": Phase(current=Measurement(0, "A", 102)),
    }


async def test_meter_status(
    aresponses: ResponsesMockServer, gridnet_client: GridNet
) -> None:
    """Nested meter status describes the meter and may lack a serial."""
    aresponses.add(
        "127.0.0.1",
        "/meter/info",
        "GET",
        {
            "time": 123,
            "elec": {"status": "ok"},
            "gas": {"status": "offline"},
        },
    )
    info = await gridnet_client.meter_info()
    assert info.electricity == MeterStatus("ok")
    assert info.gas == MeterStatus("offline")


@pytest.mark.parametrize("status", [401, 404])
async def test_optional_errors(
    aresponses: ResponsesMockServer, gridnet_client: GridNet, status: int
) -> None:
    """Preserve the shared HTTP error classification for each call."""
    error = (
        GridNetAuthenticationError if status == 401 else GridNetUnsupportedEndpointError
    )
    for path, read in [
        ("/meter/info", gridnet_client.meter_info),
        ("/meter/elec/phase", gridnet_client.phases),
    ]:
        aresponses.add("127.0.0.1", path, "GET", aresponses.Response(status=status))
        with pytest.raises(error):
            await read()
    aresponses.assert_plan_strictly_followed()


@pytest.mark.parametrize(
    "body",
    [
        {"time": True},
        {"time": 123, "elec": {"status": "ok", "meter_serial": 123}},
        {"time": 123, "gas": "offline"},
    ],
)
async def test_invalid_meter(
    aresponses: ResponsesMockServer, gridnet_client: GridNet, body: dict[str, object]
) -> None:
    """Reject malformed meter fields."""
    aresponses.add("127.0.0.1", "/meter/info", "GET", body)
    with pytest.raises(GridNetInvalidResponseError):
        await gridnet_client.meter_info()


@pytest.mark.parametrize(
    "body",
    [
        {"unexpected": True},
        {"L2": "bad"},
        {"L2": {"power": {"value": True, "time": 1, "unit": "W"}}},
        {"L1": {"current": {"value": 0, "time": 1}}},
        {"L3": {"voltage": 231}},
    ],
)
async def test_invalid_phase(
    aresponses: ResponsesMockServer, gridnet_client: GridNet, body: dict[str, object]
) -> None:
    """Reject malformed samples instead of reporting them as missing."""
    aresponses.add("127.0.0.1", "/meter/elec/phase", "GET", body)
    with pytest.raises(GridNetInvalidResponseError):
        await gridnet_client.phases()


async def test_no_samples(
    aresponses: ResponsesMockServer, gridnet_client: GridNet
) -> None:
    """A successful response may have no phases or an empty sample."""
    aresponses.add("127.0.0.1", "/meter/elec/phase", "GET", {"status": "ok"})
    aresponses.add(
        "127.0.0.1", "/meter/elec/phase", "GET", {"L2": {"power": {"value": None}}}
    )
    assert await gridnet_client.phases() == {}
    assert await gridnet_client.phases() == {"L2": Phase()}
