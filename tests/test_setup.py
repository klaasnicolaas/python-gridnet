"""Simulate AP interfaces and verify read-only setup selection."""

import asyncio
import json
import subprocess
from ipaddress import IPv4Address, IPv4Interface
from pathlib import Path
from unittest.mock import call, patch

import pytest
from ifaddr import IP, Adapter

from gridnet import GridNet, GridNetConnectionError
from gridnet.cli import OperationError
from gridnet.cli.app import run
from gridnet.cli.onboarding import _gateway, locate

from . import load_fixtures

LOCAL = IPv4Interface("192.168.10.8/24")
AP = IPv4Address("192.168.10.1")
OTHER = IPv4Address("192.168.10.2")
LINKS = [("en0", LOCAL)]
INFO = json.loads(load_fixtures("sbwf4612/3.5.1/info.json"))
STATUS = {"mode": "AP", "ap_key": "private-marker", "ap_ssid": "private-marker"}


def test_macos_gateway() -> None:
    """Read the selected interface's DHCP router with a bounded command."""
    with patch("sys.platform", "darwin"), patch("subprocess.run") as command:
        command.return_value.stdout = b"192.168.10.1\n"
        assert _gateway("en0") == AP
        assert command.call_args.args[0] == [
            "/usr/sbin/ipconfig",
            "getoption",
            "en0",
            "router",
        ]
        assert command.call_args.kwargs["timeout"] == 1
        command.side_effect = subprocess.TimeoutExpired("ipconfig", 1)
        assert _gateway("en0") is None


def test_linux_gateway() -> None:
    """Ignore other routes, including a VPN default route."""
    routes = """Iface Destination Gateway Flags RefCnt Use Metric Mask
tun0 00000000 0100000A 0003 0 0 0 00000000
wlan0 000AA8C0 00000000 0001 0 0 0 00FFFFFF
wlan0 00000000 010AA8C0 0003 0 0 0 00000000
"""
    with (
        patch("sys.platform", "linux"),
        patch.object(Path, "read_text", return_value=routes),
    ):
        assert _gateway("wlan0") == AP
        assert _gateway("eth0") is None
    with patch("sys.platform", "win32"):
        assert _gateway("Wi-Fi") is None


@pytest.mark.parametrize(
    "host",
    ["http://example", "user:private-marker@host", "999.999.999.999", "", "host:80"],
)
def test_bad_host(host: str, capsys: pytest.CaptureFixture[str]) -> None:
    """Reject invalid inputs before lookup without echoing credentials."""
    with patch("gridnet.cli.onboarding._links") as links:
        assert run(["setup", "--host", host]) == 2
        links.assert_not_called()
    assert "private-marker" not in str(capsys.readouterr())


def test_manual(capsys: pytest.CaptureFixture[str]) -> None:
    """A manual target skips both sources, retaining only public fields."""
    with (
        patch("gridnet.cli.onboarding._links", return_value=LINKS),
        patch("gridnet.cli.onboarding._gateway") as router,
        patch("gridnet.cli.onboarding._browse") as browse,
        patch.object(GridNet, "_request", side_effect=[INFO, STATUS]) as request,
    ):
        assert run(["--json", "setup", "--host", str(AP)]) == 0
        assert request.await_args_list == [call("info"), call("wlan/info")]
        router.assert_not_called()
        browse.assert_not_called()
    out, err = capsys.readouterr()
    assert not err
    assert json.loads(out) == {
        "host": str(AP),
        "model": INFO["model"],
        "firmware": INFO["fw"],
        "mode": "AP",
    }


@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1",
        "192.168.10.0",
        "192.168.10.255",
        "192.168.10.8",
        "192.168.11.1",
        "203.0.113.1",
    ],
)
def test_invalid_destination(host: str) -> None:
    """Reject nonlocal, self and broadcast targets without HTTP."""
    with (
        patch("gridnet.cli.onboarding._links", return_value=LINKS),
        patch.object(GridNet, "_request") as request,
    ):
        assert run(["--host", host, "setup"]) == 1
        request.assert_not_called()


def test_conflicting_hosts() -> None:
    """Never silently choose between two explicit targets."""
    assert run(["--host", str(AP), "setup", "--host", str(OTHER)]) == 1


def test_adapter_selection() -> None:
    """Use only the requested local interface, even with VPN and wired routes."""
    adapters = [
        Adapter("en0", "wifi", [IP(str(LOCAL.ip), 24, "wifi")]),
        Adapter("en1", "wired", [IP("172.16.0.2", 24, "wired")]),
        Adapter("utun0", "vpn", [IP("10.0.0.2", 24, "vpn")]),
    ]
    with (
        patch("gridnet.discovery.get_adapters", return_value=adapters),
        patch("gridnet.cli.onboarding._gateway", return_value=AP) as router,
        patch("gridnet.cli.onboarding._browse", return_value=[AP]) as browse,
        patch.object(GridNet, "_request", side_effect=[INFO, STATUS]) as request,
    ):
        assert run(["setup"]) == 1
        assert run(["setup", "--interface", "10.0.0.2"]) == 1
        assert run(["setup", "--interface", str(LOCAL.ip)]) == 0
        router.assert_called_once_with("en0")
        browse.assert_awaited_once_with([LOCAL], 7.0)
        assert request.await_args_list == [call("info"), call("wlan/info")]


@pytest.mark.parametrize(("router", "answers"), [(None, [AP]), (AP, []), (AP, OSError)])
async def test_single_signal(
    router: IPv4Address | None, answers: list[IPv4Address] | type[OSError]
) -> None:
    """A missing router or unavailable mDNS must not block the other signal."""
    with (
        patch("gridnet.cli.onboarding._links", return_value=LINKS),
        patch("gridnet.cli.onboarding._gateway", return_value=router),
        patch("gridnet.cli.onboarding._browse", side_effect=[answers]),
        patch.object(GridNet, "_request", side_effect=[INFO, STATUS]),
    ):
        target = await locate(None, None, 10)
        assert target.host == str(AP)
        assert INFO["id"] not in repr(target)


@pytest.mark.parametrize(
    ("mode", "hint"),
    [("Client", "client mode"), (None, "Cannot confirm"), ("other", "Cannot confirm")],
)
def test_mode(mode: str | None, hint: str, capsys: pytest.CaptureFixture[str]) -> None:
    """AP fields can be present in other modes. Never infer AP mode from them."""
    with (
        patch("gridnet.cli.onboarding._links", return_value=LINKS),
        patch("gridnet.cli.onboarding._gateway", return_value=AP),
        patch("gridnet.cli.onboarding._browse", return_value=[]),
        patch.object(
            GridNet, "_request", side_effect=[INFO, {**STATUS, "mode": mode}]
        ) as request,
    ):
        assert run(["setup"]) == 1
        assert request.await_args_list == [call("info"), call("wlan/info")]
    out, err = capsys.readouterr()
    assert hint in err
    assert "private-marker" not in out + err


def test_ambiguous(capsys: pytest.CaptureFixture[str]) -> None:
    """Two verified addresses require explicit selection even with the same ID."""
    with (
        patch("gridnet.cli.onboarding._links", return_value=LINKS),
        patch("gridnet.cli.onboarding._gateway", return_value=AP),
        patch("gridnet.cli.onboarding._browse", return_value=[OTHER]),
        patch.object(GridNet, "_request", side_effect=[INFO, STATUS, INFO, STATUS]),
    ):
        assert run(["setup"]) == 1
    assert "Multiple" in capsys.readouterr().err


def test_wrong_target(capsys: pytest.CaptureFixture[str]) -> None:
    """Skip WLAN reads on non-bridges, and do not probe an off-link gateway."""
    with (
        patch("gridnet.cli.onboarding._links", return_value=LINKS),
        patch("gridnet.cli.onboarding._gateway", return_value=IPv4Address("10.0.0.1")),
        patch("gridnet.cli.onboarding._browse", return_value=[AP]),
        patch.object(
            GridNet, "_request", return_value={**INFO, "mf": "Other"}
        ) as request,
    ):
        assert run(["setup"]) == 1
        request.assert_awaited_once_with("info")
    assert "--host" in capsys.readouterr().err


async def test_deadline() -> None:
    """Cancel a stalled browse under the shared deadline."""

    async def stalled(*_args: object) -> None:
        await asyncio.Event().wait()

    with (
        patch("gridnet.cli.onboarding._links", return_value=LINKS),
        patch("gridnet.cli.onboarding._gateway", return_value=None),
        patch("gridnet.cli.onboarding._browse", side_effect=stalled),
        pytest.raises(GridNetConnectionError),
    ):
        await locate(None, None, 0.05)


def test_cancel() -> None:
    """Propagate cancellation and close the client before returning."""
    with (
        patch("gridnet.cli.onboarding._links", return_value=LINKS),
        patch.object(GridNet, "_request", side_effect=asyncio.CancelledError),
        patch.object(GridNet, "close", autospec=True) as close,
    ):
        assert run(["setup", "--host", str(AP)]) == 130
        close.assert_awaited_once()


@pytest.mark.parametrize(
    "addresses", [[AP], [AP, OTHER], [AP, IPv4Address("10.0.0.7")]]
)
async def test_manual_name(addresses: list[IPv4Address]) -> None:
    """Resolve once and use a single numeric destination for both reads."""
    answers = [(2, 1, 6, "", (str(address), 80)) for address in addresses]
    with (
        patch("gridnet.cli.onboarding._links", return_value=LINKS),
        patch.object(
            asyncio.get_running_loop(), "getaddrinfo", return_value=answers
        ) as lookup,
        patch.object(
            GridNet, "_request", autospec=True, side_effect=[INFO, STATUS]
        ) as request,
    ):
        if len(addresses) == 1:
            target = await locate("bridge.local", None, 10)
            assert target.host == str(AP)
            assert [c.args[0].host for c in request.await_args_list] == [str(AP)] * 2
        else:
            with pytest.raises(OperationError):
                await locate("bridge.local", None, 10)
            request.assert_not_called()
        lookup.assert_awaited_once()


def test_no_signal(capsys: pytest.CaptureFixture[str]) -> None:
    """No candidate means no guessed requests."""
    with (
        patch("gridnet.cli.onboarding._links", return_value=LINKS),
        patch("gridnet.cli.onboarding._gateway", return_value=None),
        patch("gridnet.cli.onboarding._browse", return_value=[]),
        patch.object(GridNet, "_request") as request,
    ):
        assert run(["setup"]) == 1
        request.assert_not_called()
    assert "--host" in capsys.readouterr().err
