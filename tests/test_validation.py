"""Check LAN validation through the public client."""

import json
from unittest.mock import patch

import pytest
from aiohttp import ClientConnectionError
from aresponses import ResponsesMockServer

from gridnet import (
    GridNet,
    GridNetAuthenticationError,
    GridNetConnectionError,
    GridNetError,
    GridNetInvalidResponseError,
    GridNetUnavailableError,
    GridNetUnsupportedEndpointError,
    SmartBridge,
)

from . import load_fixtures


@pytest.mark.parametrize(
    ("fixtures", "identity", "expected"),
    [
        (
            ("device.json", "smartbridge.json"),
            ("SBWF3102", "1.6.16"),
            SmartBridge(338, 17762.1, 21214.6),
        ),
        (
            ("sbwf4612/3.5.1/info.json", "sbwf4612/3.5.1/meter-now.json"),
            ("SBWF4612", "3.5.1"),
            SmartBridge(330, 1234.6, 0.0),
        ),
    ],
)
async def test_validate(
    aresponses: ResponsesMockServer,
    gridnet_client: GridNet,
    fixtures: tuple[str, str],
    identity: tuple[str, str],
    expected: SmartBridge,
) -> None:
    """Read only /info and /meter/now, once each."""
    for path, fixture in zip(("/info", "/meter/now"), fixtures, strict=True):
        aresponses.add(
            "127.0.0.1", path, "GET", aresponses.Response(text=load_fixtures(fixture))
        )

    result = await gridnet_client.validate()

    assert result.device.manufacturer == "NET2GRID"
    assert (result.device.model, result.device.firmware) == identity
    assert result.device.hardware == 1
    assert result.smartbridge == expected
    aresponses.assert_plan_strictly_followed()


@pytest.mark.parametrize(
    ("status", "body", "error"),
    [
        (401, "", GridNetAuthenticationError),
        (404, "", GridNetUnsupportedEndpointError),
        (503, "", GridNetUnavailableError),
        (200, '{"status":"ok","elec":{}}', GridNetUnavailableError),
        (
            200,
            '{"status":"ok","elec":{"power":{"now":{"value":null}}}}',
            GridNetUnavailableError,
        ),
        (
            200,
            '{"status":"ok","elec":{"power":{"now":{"value":"bad"}}}}',
            GridNetInvalidResponseError,
        ),
        (200, '{"other":true}', GridNetInvalidResponseError),
    ],
)
async def test_measurement_failure(
    aresponses: ResponsesMockServer,
    gridnet_client: GridNet,
    status: int,
    body: str,
    error: type[GridNetError],
) -> None:
    """Public identity alone cannot establish access to measurements."""
    aresponses.add(
        "127.0.0.1",
        "/info",
        "GET",
        aresponses.Response(text=load_fixtures("device.json")),
    )
    for read in (gridnet_client.validate, gridnet_client.smartbridge):
        aresponses.add(
            "127.0.0.1",
            "/meter/now",
            "GET",
            aresponses.Response(status=status, text=body),
        )
        with pytest.raises(error):
            await read()
    aresponses.assert_plan_strictly_followed()


@pytest.mark.parametrize(("key", "value"), [("id", " "), ("model", None), ("hw", True)])
async def test_invalid_identity_stops_validation(
    aresponses: ResponsesMockServer,
    gridnet_client: GridNet,
    key: str,
    value: object,
) -> None:
    """Reject malformed identity fields before reading the meter."""
    identity = json.loads(load_fixtures("device.json"))
    identity[key] = value
    aresponses.add(
        "127.0.0.1", "/info", "GET", aresponses.Response(text=json.dumps(identity))
    )
    with pytest.raises(GridNetInvalidResponseError):
        await gridnet_client.validate()
    aresponses.assert_plan_strictly_followed()


async def test_unreachable(gridnet_client: GridNet) -> None:
    """Propagate transport errors during validation."""
    with (
        patch("aiohttp.ClientSession.request", side_effect=ClientConnectionError),
        pytest.raises(GridNetConnectionError),
    ):
        await gridnet_client.validate()


async def test_access_can_change(
    aresponses: ResponsesMockServer, gridnet_client: GridNet
) -> None:
    """Accept an unknown model without batch and check access on later reads."""
    identity = json.loads(load_fixtures("device.json"))
    identity.pop("batch")
    identity["model"] = "New model"
    aresponses.add(
        "127.0.0.1", "/info", "GET", aresponses.Response(text=json.dumps(identity))
    )
    aresponses.add(
        "127.0.0.1",
        "/meter/now",
        "GET",
        aresponses.Response(text=load_fixtures("smartbridge.json")),
    )
    aresponses.add("127.0.0.1", "/meter/now", "GET", aresponses.Response(status=401))
    result = await gridnet_client.validate()
    assert result.device.batch == ""
    with pytest.raises(GridNetAuthenticationError):
        await gridnet_client.smartbridge()
    aresponses.assert_plan_strictly_followed()


async def test_authentication_on_identity(
    aresponses: ResponsesMockServer, gridnet_client: GridNet
) -> None:
    """A simulated 401 on the first read stops validation without retrying."""
    aresponses.add("127.0.0.1", "/info", "GET", aresponses.Response(status=401))
    with pytest.raises(GridNetAuthenticationError):
        await gridnet_client.validate()
    aresponses.assert_plan_strictly_followed()
