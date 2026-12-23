"""Test errors returned by the public GridNet methods."""

import asyncio

import pytest
from aiohttp import ClientSession, web
from aresponses import ResponsesMockServer

from gridnet import (
    GridNet,
    GridNetAPIError,
    GridNetAuthenticationError,
    GridNetConnectionError,
    GridNetError,
    GridNetInvalidResponseError,
    GridNetUnavailableError,
    GridNetUnsupportedEndpointError,
)

from . import load_fixtures


async def test_authentication_after_success(aresponses: ResponsesMockServer) -> None:
    """Check each response even after both required reads have worked."""
    for path, fixture in [("/info", "device.json"), ("/meter/now", "smartbridge.json")]:
        aresponses.add(
            "127.0.0.1", path, "GET", aresponses.Response(text=load_fixtures(fixture))
        )
    for path in ["/meter/now", "/info"]:
        aresponses.add("127.0.0.1", path, "GET", aresponses.Response(status=401))

    async with ClientSession(raise_for_status=True) as session:
        async with GridNet("127.0.0.1", session=session) as client:
            await client.device()
            await client.smartbridge()
            for read in (client.smartbridge, client.device):
                with pytest.raises(
                    GridNetAuthenticationError,
                    match=r"LAN authentication.*disabled.*provider",
                ):
                    await read()
        assert not session.closed
    aresponses.assert_plan_strictly_followed()


@pytest.mark.parametrize(
    ("status", "body", "error"),
    [
        (403, "Forbidden", GridNetAPIError),
        (404, "Not Found", GridNetUnsupportedEndpointError),
        (405, "", GridNetUnsupportedEndpointError),
        (500, '{"status":"nok"}', GridNetAPIError),
        (503, "", GridNetUnavailableError),
        (200, '{"status":"nok"}', GridNetAPIError),
        (200, '{"message":"no success"}', GridNetInvalidResponseError),
        (200, '{"status":"ok","elec":null}', GridNetInvalidResponseError),
        (200, "not JSON", GridNetInvalidResponseError),
        (200, "[]", GridNetInvalidResponseError),
    ],
)
async def test_meter_error(
    aresponses: ResponsesMockServer,
    gridnet_client: GridNet,
    status: int,
    body: str,
    error: type[GridNetError],
) -> None:
    """Distinguish HTTP errors, API failures and invalid payloads."""
    aresponses.add(
        "127.0.0.1", "/meter/now", "GET", aresponses.Response(status=status, text=body)
    )
    with pytest.raises(error) as caught:
        await gridnet_client.smartbridge()
    assert type(caught.value) is error
    aresponses.assert_plan_strictly_followed()


async def test_invalid_identity(
    aresponses: ResponsesMockServer, gridnet_client: GridNet
) -> None:
    """Reject an incomplete identity without leaking a KeyError."""
    aresponses.add("127.0.0.1", "/info", "GET", aresponses.Response(text="{}"))
    with pytest.raises(GridNetInvalidResponseError):
        await gridnet_client.device()


async def test_body_timeout(
    aresponses: ResponsesMockServer, gridnet_client: GridNet
) -> None:
    """Stall only the body after receiving headers and check cleanup."""
    headers_sent = asyncio.Event()

    async def delayed_body(request: web.BaseRequest) -> web.StreamResponse:
        response = web.StreamResponse()
        await response.prepare(request)
        headers_sent.set()
        await asyncio.sleep(0.5)
        return response

    aresponses.add("127.0.0.1", "/info", "GET", delayed_body)
    gridnet_client.request_timeout = 0.1
    with pytest.raises(GridNetConnectionError) as caught:
        await gridnet_client.device()
    assert headers_sent.is_set()
    assert isinstance(caught.value.__cause__, TimeoutError)
