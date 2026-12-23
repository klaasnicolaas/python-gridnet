"""Check WLAN commands against a local test server only."""

import json
import traceback
from dataclasses import asdict
from unittest.mock import patch

import pytest
from aiohttp import ClientSession, ServerDisconnectedError, web
from aresponses import ResponsesMockServer

from gridnet import (
    AccessPoint,
    GridNet,
    GridNetAPIError,
    GridNetAuthenticationError,
    GridNetConnectionError,
    GridNetError,
    GridNetInvalidResponseError,
    GridNetUnavailableError,
    WLANInfo,
)

from . import load_fixtures

MARKER = "test-marker"


async def test_wlan_info(
    aresponses: ResponsesMockServer,
    gridnet_client: GridNet,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Keep only status fields from the sanitized SBWF4612 response shape."""
    data = json.loads(load_fixtures("sbwf4612/3.5.1/wlan-info.json"))
    data.update(ap_key="private-marker", n2g_id="private-marker", key="private-marker")
    aresponses.add("127.0.0.1", "/wlan/info", "GET", data)
    info = await gridnet_client.wlan_info()
    assert info == WLANInfo(
        mode="client",
        ap_ssid="Example bridge",
        client_ssid="Example network",
        join_status=1,
        ip="192.0.2.1",
    )
    assert "private-marker" not in str(asdict(info)) + caplog.text
    assert "Example" not in repr(info)
    assert "192.0.2.1" not in repr(info)
    aresponses.assert_plan_strictly_followed()


async def test_wlan_scan(
    aresponses: ResponsesMockServer, gridnet_client: GridNet
) -> None:
    """Keep duplicate and hidden SSIDs and distinguish false from unknown."""
    aresponses.add(
        "127.0.0.1",
        "/wlan/scan",
        "POST",
        aresponses.Response(text=load_fixtures("wlan-scan.json")),
    )
    aresponses.add("127.0.0.1", "/wlan/scan", "POST", {"APList": []})
    networks = await gridnet_client.wlan_scan()
    assert networks == [
        AccessPoint("Example", -45, encryption=True),
        AccessPoint("Example", -67, encryption=False),
        AccessPoint(""),
    ]
    assert "Example" not in repr(networks)
    assert await gridnet_client.wlan_scan() == []
    aresponses.assert_plan_strictly_followed()


async def test_commands(
    aresponses: ResponsesMockServer, gridnet_client: GridNet
) -> None:
    """Check join payload and no unsolicited follow-up or disconnect."""

    async def join(request: web.BaseRequest) -> web.Response:
        assert await request.json() == {"ssid": "Example", "key": "test-marker"}
        return web.Response(status=200)

    aresponses.add("127.0.0.1", "/wlan/join", "POST", join)
    aresponses.add("127.0.0.1", "/wlan/leave", "POST", aresponses.Response(status=200))
    aresponses.add("127.0.0.1", "/wlan/wps", "POST", {"status": "ok"})
    await gridnet_client.wlan_join("Example", MARKER)
    await gridnet_client.wlan_leave()
    await gridnet_client.wlan_wps()
    aresponses.assert_plan_strictly_followed()


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (400, GridNetAPIError),
        (401, GridNetAuthenticationError),
        (403, GridNetAPIError),
        (503, GridNetUnavailableError),
        (307, GridNetAPIError),
        (308, GridNetAPIError),
    ],
)
async def test_join_failure(
    aresponses: ResponsesMockServer,
    gridnet_client: GridNet,
    status: int,
    error: type[GridNetError],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Never replay a password on redirects or expose an echoed key."""
    aresponses.add(
        "127.0.0.1",
        "/wlan/join",
        "POST",
        aresponses.Response(
            status=status, text="test-marker", headers={"Location": "/unexpected"}
        ),
    )
    with pytest.raises(error) as caught:
        await gridnet_client.wlan_join("Example", MARKER)
    assert type(caught.value) is error
    assert (
        "test-marker"
        not in "".join(traceback.format_exception(caught.value)) + caplog.text
    )
    aresponses.assert_plan_strictly_followed()


async def test_join_disconnected() -> None:
    """Connection loss leaves the result unknown and must not trigger a retry."""
    async with ClientSession() as session:
        with patch.object(
            session, "request", side_effect=ServerDisconnectedError("test-marker")
        ) as send:
            async with GridNet("127.0.0.1", session=session) as client:
                with pytest.raises(GridNetConnectionError) as caught:
                    await client.wlan_join("Example", MARKER)
            send.assert_called_once()
            assert not session.closed
            assert "test-marker" not in "".join(
                traceback.format_exception(caught.value)
            )


@pytest.mark.parametrize(
    "body",
    [
        "",
        "[]",
        '{"APList":{}}',
        '{"APList":[null]}',
        '{"APList":[{"ssid":"x","rssi":true}]}',
        '{"APList":[{"ssid":"x","encryption":1}]}',
    ],
)
async def test_invalid_scan(
    aresponses: ResponsesMockServer, gridnet_client: GridNet, body: str
) -> None:
    """Scanning still requires valid JSON and typed entries."""
    aresponses.add("127.0.0.1", "/wlan/scan", "POST", aresponses.Response(text=body))
    with pytest.raises(GridNetInvalidResponseError):
        await gridnet_client.wlan_scan()


@pytest.mark.parametrize(
    "body",
    [
        "",
        '{"ap_key":"test-marker"}',
        '{"ap_key":"test-marker"',
        '{"join_status":false}',
        '{"ip":123}',
    ],
)
async def test_invalid_status(
    aresponses: ResponsesMockServer, gridnet_client: GridNet, body: str
) -> None:
    """Reject invalid status objects without retaining the JSON decoder error."""
    aresponses.add("127.0.0.1", "/wlan/info", "GET", aresponses.Response(text=body))
    with pytest.raises(GridNetInvalidResponseError) as caught:
        await gridnet_client.wlan_info()
    assert caught.value.__context__ is None
    assert "test-marker" not in str(caught.value)


async def test_rejected_command(
    aresponses: ResponsesMockServer, gridnet_client: GridNet
) -> None:
    """Validate a response body when provided even for commands."""
    aresponses.add("127.0.0.1", "/wlan/leave", "POST", {"status": "nok"})
    with pytest.raises(GridNetAPIError):
        await gridnet_client.wlan_leave()
