"""Simulate local service advertisements without using the physical LAN."""

import asyncio
import json
from ipaddress import IPv4Address, IPv4Interface
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aresponses import ResponsesMockServer
from ifaddr import IP, Adapter
from zeroconf import ServiceStateChange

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
from gridnet.cli.app import run
from gridnet.discovery import Candidate, _browse, _identify, _interfaces, discover

from . import load_fixtures

LOCAL = IPv4Interface("192.168.10.2/24")
FIRST = "192.168.10.10"
SECOND = "192.168.10.20"


def test_interface_filter() -> None:
    """Allow explicit private LAN interfaces only."""
    addresses = [
        IP(str(LOCAL.ip), 24, "wifi"),
        IP("10.0.0.2", 24, "wired"),
        IP("127.0.0.1", 8, "loopback"),
        IP("192.0.2.1", 24, "other"),
        IP("172.16.0.2", 32, "point"),
        IP(("::1", 0, 0), 128, "loopback"),
    ]
    with patch(
        "gridnet.discovery.get_adapters",
        return_value=[Adapter("test", "test", addresses)],
    ):
        assert _interfaces(str(LOCAL.ip)) == [LOCAL]
        assert _interfaces(None) == [LOCAL, IPv4Interface("10.0.0.2/24")]


async def test_filter_and_resolve() -> None:
    """Ignore unrelated names, withdrawn instances and unsafe destinations."""
    with (
        patch("gridnet.discovery.AsyncZeroconf") as zc,
        patch("gridnet.discovery.AsyncServiceBrowser") as browser,
    ):

        def advertise() -> None:
            handler = browser.call_args.kwargs["handlers"][0]
            for name in (
                "Other",
                "SmartBridge",
                "SmartBridge",
                "smartbridge-2",
                "SMARTBRIDGE-3",
                "SmartBridge-4",
                "SmartBridge-old",
            ):
                handler(None, "_http._tcp.local.", name, ServiceStateChange.Added)
            handler(
                None, "_http._tcp.local.", "SmartBridge-old", ServiceStateChange.Removed
            )

        browser.return_value.__aenter__.side_effect = advertise
        server = zc.return_value.__aenter__.return_value

        def resolve(service: str, name: str, *, timeout: int) -> MagicMock | None:
            assert service == "_http._tcp.local."
            assert timeout > 0
            if name == "SMARTBRIDGE-3":
                return None
            answer = MagicMock(port=81 if name == "SmartBridge-4" else 80)
            answer.name = name
            answer.parsed_addresses.return_value = (
                ["192.168.10.80"]
                if answer.port != 80
                else [
                    SECOND,
                    FIRST,
                    FIRST,
                    "192.168.11.3",
                    "127.0.0.1",
                    "169.254.169.254",
                    "192.168.10.0",
                    "192.168.10.255",
                    str(LOCAL.ip),
                    "224.0.0.251",
                    "203.0.113.1",
                ]
            )
            return answer

        server.async_get_service_info = AsyncMock(side_effect=resolve)
        assert await _browse([LOCAL], 0.05) == [IPv4Address(FIRST), IPv4Address(SECOND)]
        assert server.async_get_service_info.await_count == 4
        browser.return_value.__aexit__.assert_awaited_once()
        zc.return_value.__aexit__.assert_awaited_once()


async def test_cancel_browse() -> None:
    """An interrupted browse releases the browser and multicast sockets."""
    ready = asyncio.Event()
    with (
        patch("gridnet.discovery.AsyncZeroconf") as zc,
        patch("gridnet.discovery.AsyncServiceBrowser") as browser,
    ):
        browser.return_value.__aenter__.side_effect = ready.set
        task = asyncio.create_task(_browse([LOCAL], 10))
        await asyncio.wait_for(ready.wait(), 1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        browser.return_value.__aexit__.assert_awaited_once()
        zc.return_value.__aexit__.assert_awaited_once()


async def test_identity_conflicts_and_address_change() -> None:
    """Never select a duplicate ID or reuse a previous result by address."""
    data = json.loads(load_fixtures("device.json"))
    other = {**data, "id": "second"}
    with (
        patch("gridnet.discovery._interfaces", return_value=[LOCAL]),
        patch(
            "gridnet.discovery._browse",
            side_effect=[
                [IPv4Address(FIRST), IPv4Address(SECOND)],
                [IPv4Address(FIRST), IPv4Address(SECOND)],
                [IPv4Address(SECOND)],
            ],
        ),
        patch.object(
            GridNet, "_request", side_effect=[data, other, data, data, data]
        ) as request,
    ):
        initial = await discover()
        assert [x.status for x in initial] == ["verified", "verified"]
        assert data["id"] not in repr(initial)
        assert [x.status for x in await discover()] == ["ambiguous", "ambiguous"]
        moved = await discover()
        assert moved[0].host == SECOND
        assert moved[0].n2g_id == initial[0].n2g_id
        assert moved[0].status == "verified"
        assert [c.args for c in request.await_args_list] == [("info",)] * 5


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (GridNetAuthenticationError, "authentication_required"),
        (GridNetConnectionError, "unreachable"),
        (GridNetInvalidResponseError, "incompatible"),
        (GridNetUnsupportedEndpointError, "incompatible"),
        (GridNetUnavailableError, "unavailable"),
        (GridNetAPIError, "rejected"),
    ],
)
async def test_failed_identity(error: type[GridNetError], status: str) -> None:
    """No private error text or unverified metadata in discovery output."""
    with patch.object(GridNet, "device", side_effect=error("private")):
        result = await _identify(FIRST, 1)
    assert result.status == status
    assert result.model is None
    assert "private" not in repr(result)


async def test_wrong_manufacturer() -> None:
    """A matching name alone is insufficient."""
    data = json.loads(load_fixtures("device.json"))
    with patch.object(GridNet, "_request", return_value={**data, "mf": "Other"}):
        assert (await _identify(FIRST, 1)).status == "incompatible"


async def test_no_redirect(aresponses: ResponsesMockServer) -> None:
    """Do not follow an advertised HTTP service to a different resource."""
    aresponses.add(
        FIRST,
        "/info",
        "GET",
        aresponses.Response(status=302, headers={"Location": "/unexpected"}),
    )
    assert (await _identify(FIRST, 1)).status == "rejected"
    aresponses.assert_plan_strictly_followed()


async def test_deadline() -> None:
    """A stalled discovery operation is cancelled at the shared deadline."""

    async def stalled(*_args: object) -> None:
        await asyncio.Event().wait()

    with (
        patch("gridnet.discovery._interfaces", return_value=[LOCAL]),
        patch("gridnet.discovery._browse", side_effect=stalled),
        pytest.raises(GridNetConnectionError) as caught,
    ):
        await discover(timeout=0.05)
    assert isinstance(caught.value.__cause__, TimeoutError)


async def test_interface_failure_and_cancellation() -> None:
    """Never fall back to another interface or swallow cancellation."""
    with pytest.raises(ValueError, match="timeout"):
        await discover(timeout=0)
    with (
        patch("gridnet.discovery._interfaces", return_value=[]),
        pytest.raises(GridNetConnectionError),
    ):
        await discover(interface="invalid")
    with (
        patch("gridnet.discovery._interfaces", return_value=[LOCAL]),
        patch("gridnet.discovery._browse", side_effect=asyncio.CancelledError),
        pytest.raises(asyncio.CancelledError),
    ):
        await discover()


def test_discovery_cli(capsys: pytest.CaptureFixture[str]) -> None:
    """Both modes list candidates without leaking identifiers or choosing a host."""
    results = [
        Candidate(FIRST, "verified", "SBWF4612", "3.5.1", "private"),
        Candidate(SECOND, "unreachable"),
    ]
    with patch("gridnet.discovery.discover", return_value=results) as find:
        assert (
            run(["--timeout", "4", "--json", "discover", "--interface", str(LOCAL.ip)])
            == 0
        )
        find.assert_awaited_once_with(timeout=4, interface=str(LOCAL.ip))
        output = capsys.readouterr()
        assert not output.err
        assert "private" not in output.out
        assert json.loads(output.out)["devices"][0] == {
            "host": FIRST,
            "model": "SBWF4612",
            "firmware": "3.5.1",
            "status": "verified",
        }
        assert run(["discover"]) == 0
        table = capsys.readouterr().out
        assert FIRST in table
        assert SECOND in table
        assert "private" not in table
        assert run(["--host", FIRST, "discover"]) == 2
        assert find.await_count == 2


def test_empty_discovery(capsys: pytest.CaptureFixture[str]) -> None:
    """An empty browse is a valid result with a manual fallback."""
    with patch("gridnet.discovery.discover", return_value=[]):
        assert run(["discover"]) == 0
        assert "--host" in capsys.readouterr().out
        assert run(["--json", "discover"]) == 0
        assert json.loads(capsys.readouterr().out) == {"devices": []}


def test_unverified_candidates(capsys: pytest.CaptureFixture[str]) -> None:
    """Do not suggest picking a blocked or ambiguous address."""
    with patch(
        "gridnet.discovery.discover", return_value=[Candidate(FIRST, "ambiguous")]
    ):
        assert run(["discover"]) == 0
        assert "No unique identity" in capsys.readouterr().out
