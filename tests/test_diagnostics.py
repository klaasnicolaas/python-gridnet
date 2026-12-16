"""Diagnostic and reboot contracts using local responses and fake clients."""

import asyncio
import json
from dataclasses import replace
from unittest.mock import call, patch

import pytest
import typer
from aiohttp import ClientSession, ServerDisconnectedError
from aresponses import ResponsesMockServer

from gridnet import (
    Device,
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

from . import load_fixtures

HOST = ["--host", "bridge.local"]
DEVICE = Device("private-id", "SBWF4612", "private-batch", "1", 1, "NET2GRID")


@pytest.mark.parametrize(
    ("result", "expected"),
    [(" OK ", "passed"), ("failed", "failed"), ("private-marker", "unknown")],
)
async def test_ping(
    aresponses: ResponsesMockServer, gridnet_client: GridNet, result: str, expected: str
) -> None:
    """Expose only normalized internet outcomes."""
    aresponses.add(
        "127.0.0.1", "/wlan/ping", "POST", {"result": result, "key": "private-marker"}
    )
    assert await gridnet_client.wlan_ping() == expected
    aresponses.assert_plan_strictly_followed()


async def test_bad_ping(
    aresponses: ResponsesMockServer, gridnet_client: GridNet
) -> None:
    """Reject malformed results and preserve service errors."""
    aresponses.add("127.0.0.1", "/wlan/ping", "POST", {"result": False})
    aresponses.add("127.0.0.1", "/wlan/ping", "POST", aresponses.Response(status=503))
    with pytest.raises(GridNetInvalidResponseError):
        await gridnet_client.wlan_ping()
    with pytest.raises(GridNetUnavailableError):
        await gridnet_client.wlan_ping()
    aresponses.assert_plan_strictly_followed()


async def test_reboot(aresponses: ResponsesMockServer, gridnet_client: GridNet) -> None:
    """Accept an empty acknowledgement and never replay a redirect."""
    for status in (200, 401, 307):
        aresponses.add(
            "127.0.0.1",
            "/reset",
            "POST",
            aresponses.Response(status=status, headers={"Location": "/unexpected"}),
        )
    assert await gridnet_client.reboot() == "accepted"
    with pytest.raises(GridNetAuthenticationError):
        await gridnet_client.reboot()
    with pytest.raises(GridNetAPIError):
        await gridnet_client.reboot()
    aresponses.assert_plan_strictly_followed()


@pytest.mark.parametrize("failure", [TimeoutError, ServerDisconnectedError])
async def test_lost_response(failure: type[Exception]) -> None:
    """A missing response is a shared transport error, never a retry."""
    async with ClientSession() as session:
        with (
            patch.object(session, "request", side_effect=failure) as send,
            pytest.raises(GridNetConnectionError),
        ):
            await GridNet("127.0.0.1", session=session).reboot()
        send.assert_called_once()


@pytest.mark.parametrize("as_json", [True, False])
def test_diagnose(*, as_json: bool, capsys: pytest.CaptureFixture[str]) -> None:
    """Follow a fixed plan without returning serials, keys or readings."""
    identity = json.loads(load_fixtures("device.json"))
    meter = json.loads(load_fixtures("smartbridge.json"))
    with patch.object(
        GridNet,
        "_request",
        side_effect=[
            identity,
            meter,
            {"result": "success", "ap_key": "private-marker"},
        ],
    ) as request:
        assert run([*HOST, *(["--json"] if as_json else []), "diagnose"]) == 0
        assert request.await_args_list == [
            call("info"),
            call("meter/now"),
            call("wlan/ping", method="POST"),
        ]
    out, err = capsys.readouterr()
    assert not err
    for private in (
        identity["id"],
        identity["batch"],
        "private-marker",
        "bridge.local",
    ):
        assert private not in out
    for label in ("reachable", "accessible", "passed"):
        assert label in out


@pytest.mark.parametrize(
    ("failure", "label"),
    [
        (GridNetAuthenticationError, "authentication_required"),
        (GridNetUnavailableError, "unavailable"),
        (GridNetUnsupportedEndpointError, "unsupported"),
        (GridNetAPIError, "rejected"),
    ],
)
def test_independent_checks(
    failure: type[GridNetError], label: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """A failed measurement check does not imply a failed internet test."""
    with (
        patch.object(GridNet, "device", autospec=True, return_value=DEVICE),
        patch.object(GridNet, "smartbridge", side_effect=failure("private-marker")),
        patch.object(GridNet, "wlan_ping", return_value="passed"),
    ):
        assert run([*HOST, "--json", "diagnose"]) == 1
    assert json.loads(capsys.readouterr().out) == {
        "bridge": "reachable",
        "measurements": label,
        "internet": "passed",
    }


def test_internet_unavailable(capsys: pytest.CaptureFixture[str]) -> None:
    """A failed ping request is separate from local access."""
    with (
        patch.object(GridNet, "device", autospec=True, return_value=DEVICE),
        patch.object(GridNet, "smartbridge"),
        patch.object(GridNet, "wlan_ping", side_effect=GridNetUnavailableError),
    ):
        assert run([*HOST, "--json", "diagnose"]) == 1
    assert json.loads(capsys.readouterr().out) == {
        "bridge": "reachable",
        "measurements": "accessible",
        "internet": "unavailable",
    }


@pytest.mark.parametrize(
    ("response", "label"),
    [
        (GridNetConnectionError, "unreachable"),
        (replace(DEVICE, manufacturer="other"), "invalid_response"),
    ],
)
def test_unidentified(
    response: Device | type[GridNetError],
    label: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An unrecognized target receives no POST."""
    with (
        patch.object(GridNet, "device", autospec=True, side_effect=[response]),
        patch.object(GridNet, "_request") as request,
    ):
        assert run([*HOST, "--json", "diagnose"]) == 1
        request.assert_not_called()
    assert json.loads(capsys.readouterr().out) == {
        "bridge": label,
        "measurements": "skipped",
        "internet": "skipped",
    }


def test_noninteractive() -> None:
    """No automated confirmation or JSON write."""
    with (
        patch("gridnet.cli.app.terminal", return_value=False),
        patch.object(GridNet, "_request") as request,
    ):
        assert run([*HOST, "--json", "reboot"]) == 1
        assert run([*HOST, "reboot"]) == 1
        request.assert_not_called()


def test_cancel() -> None:
    """Show the target before confirmation and stop on cancellation."""
    with (
        patch("gridnet.cli.app.terminal", return_value=True),
        patch.object(GridNet, "device", autospec=True, return_value=DEVICE),
        patch.object(typer, "confirm", side_effect=typer.Abort) as confirm,
        patch.object(GridNet, "reboot") as reboot,
    ):
        assert run([*HOST, "reboot"]) == 130
        assert confirm.call_args.kwargs["abort"]
        prompt = confirm.call_args.args[0]
        assert "bridge.local" in prompt
        assert DEVICE.model in prompt
        assert "interrupt" in prompt
        assert DEVICE.n2g_id not in prompt
        reboot.assert_not_called()


def test_changed_target() -> None:
    """A device swap during confirmation blocks reboot."""
    with (
        patch("gridnet.cli.app.terminal", return_value=True),
        patch.object(
            GridNet,
            "device",
            autospec=True,
            side_effect=[DEVICE, replace(DEVICE, n2g_id="different")],
        ),
        patch.object(typer, "confirm", return_value=True),
        patch.object(GridNet, "reboot") as reboot,
    ):
        assert run([*HOST, "reboot"]) == 1
        reboot.assert_not_called()


@pytest.mark.parametrize(
    ("failure", "code"),
    [
        (GridNetAuthenticationError, 3),
        (GridNetConnectionError, 1),
        (GridNetInvalidResponseError, 1),
    ],
)
def test_no_ack(
    failure: type[GridNetError], code: int, capsys: pytest.CaptureFixture[str]
) -> None:
    """No positive outcome without an acknowledgement."""
    with (
        patch("gridnet.cli.app.terminal", return_value=True),
        patch.object(GridNet, "device", autospec=True, return_value=DEVICE),
        patch.object(typer, "confirm", return_value=True),
        patch.object(
            GridNet, "reboot", side_effect=failure("private-marker")
        ) as reboot,
    ):
        assert run([*HOST, "reboot"]) == code
        reboot.assert_awaited_once()
    out, err = capsys.readouterr()
    assert "accepted" not in out
    assert "private" not in err


@pytest.mark.parametrize(
    ("response", "code"),
    [(DEVICE, 0), (GridNetConnectionError, 1), (replace(DEVICE, n2g_id="other"), 1)],
)
def test_after_acceptance(
    response: Device | type[GridNetError], code: int, capsys: pytest.CaptureFixture[str]
) -> None:
    """Report only reachability after acceptance, even if the device disappears."""
    with (
        patch("gridnet.cli.app.terminal", return_value=True),
        patch.object(
            GridNet, "device", autospec=True, side_effect=[DEVICE, DEVICE, response]
        ),
        patch.object(typer, "confirm", return_value=True),
        patch.object(GridNet, "reboot") as reboot,
        patch.object(asyncio, "sleep") as sleep,
    ):
        assert run([*HOST, "reboot"]) == code
        reboot.assert_awaited_once()
        sleep.assert_awaited_once_with(5)
    out, err = capsys.readouterr()
    assert "accepted" in out
    assert "unverified" in out
    assert ("is reachable" in out) == (code == 0)
    assert "private" not in out + err
