"""Wi-Fi workflows against simulated bridges only."""

import getpass
import json
import sys
from dataclasses import replace
from unittest.mock import patch

import pytest
import typer

from gridnet import (
    AccessPoint,
    Device,
    GridNet,
    GridNetAPIError,
    GridNetAuthenticationError,
    GridNetConnectionError,
    WLANInfo,
)
from gridnet.cli.app import run
from gridnet.discovery import Candidate

WIFI = ["--host", "bridge.local", "wifi"]
CONNECT = [*WIFI, "connect", "--ssid", "Garden"]
DEVICE = Device("private-id", "Bridge", "", "1", 1, "NET2GRID")
ONLINE = WLANInfo(mode="Client", client_ssid="Garden")
NETWORKS = [
    AccessPoint("Garden", -40, encryption=True),
    AccessPoint("Garden", -65, encryption=False),
    AccessPoint(""),
]


@pytest.fixture
def terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    """Simulate an interactive terminal."""
    monkeypatch.setattr("gridnet.cli.wifi._terminal", lambda: True)


def test_wifi_reads(capsys: pytest.CaptureFixture[str]) -> None:
    """Keep duplicates and missing fields. Never expose the AP key."""
    status = WLANInfo.from_dict({"mode": "Client", "ap_key": "private-marker"})
    with (
        patch.object(GridNet, "wlan_info", autospec=True, return_value=status),
        patch.object(GridNet, "wlan_scan", autospec=True, return_value=NETWORKS),
    ):
        assert run(["--json", *WIFI, "status"]) == 0
        data = json.loads(capsys.readouterr().out)
        assert data == {
            "mode": "Client",
            "client_ssid": None,
            "ap_ssid": None,
            "ip": None,
            "join_status": None,
        }
        assert run(["--json", *WIFI, "scan"]) == 0
        rows = json.loads(capsys.readouterr().out)["networks"]
        assert rows == [
            {"ssid": "Garden", "rssi": -40, "encryption": True},
            {"ssid": "Garden", "rssi": -65, "encryption": False},
            {"ssid": "", "rssi": None, "encryption": None},
        ]


@pytest.mark.parametrize("command", ["connect", "disconnect", "wps"])
def test_noninteractive(command: str, capsys: pytest.CaptureFixture[str]) -> None:
    """Neither piped input nor JSON can confirm a change."""
    with (
        patch.object(GridNet, "_request") as request,
        patch.object(sys.stdin, "isatty", return_value=False),
    ):
        assert run([*WIFI, command]) == 1
        assert run(["--json", *WIFI, command]) == 1
        request.assert_not_called()
    assert "interactive" in capsys.readouterr().err


def test_password_argument(capsys: pytest.CaptureFixture[str]) -> None:
    """Do not accept or echo a password option."""
    assert run([*CONNECT, "--password", "private-marker"]) == 2
    assert "private-marker" not in str(capsys.readouterr())


@pytest.mark.usefixtures("terminal")
@pytest.mark.parametrize(
    "command", [["connect", "--ssid", "Garden"], ["disconnect"], ["wps"]]
)
def test_cancel(command: list[str]) -> None:
    """Declining confirmation prevents writes and secret input."""
    with (
        patch.object(GridNet, "device", autospec=True, return_value=DEVICE),
        patch.object(typer, "confirm", side_effect=typer.Abort),
        patch.object(getpass, "getpass") as password,
        patch.object(GridNet, "_request") as request,
    ):
        assert run([*WIFI, *command]) == 130
        request.assert_not_called()
        password.assert_not_called()


@pytest.mark.usefixtures("terminal")
@pytest.mark.parametrize("selection", [[1], [0, "Garden"], [3, "Garden"]])
def test_connect(
    selection: list[int | str], capsys: pytest.CaptureFixture[str]
) -> None:
    """Join directly by selection, hidden network or manual input."""
    with (
        patch.object(GridNet, "device", autospec=True, return_value=DEVICE),
        patch.object(GridNet, "wlan_scan", autospec=True, return_value=NETWORKS),
        patch.object(GridNet, "wlan_info", autospec=True, return_value=ONLINE),
        patch.object(GridNet, "wlan_join", autospec=True) as join,
        patch.object(GridNet, "wlan_leave") as leave,
        patch.object(typer, "prompt", side_effect=selection),
        patch.object(typer, "confirm", return_value=True),
        patch.object(getpass, "getpass", return_value="private-marker"),
    ):
        assert run([*WIFI, "connect"]) == 0
        join.assert_awaited_once()
        assert join.await_args is not None
        assert join.await_args.args[1:] == ("Garden", "private-marker")
        leave.assert_not_called()
    out, err = capsys.readouterr()
    assert "HTTP" in out
    assert "bridge.local" in out
    assert "accepted" in out
    assert "Verified" in out
    assert "private" not in out + err


@pytest.mark.usefixtures("terminal")
@pytest.mark.parametrize(
    ("failure", "code"), [(GridNetAuthenticationError, 3), (GridNetAPIError, 8)]
)
def test_rejection(
    failure: type[Exception], code: int, capsys: pytest.CaptureFixture[str]
) -> None:
    """Never relay a rejected request body."""
    with (
        patch.object(GridNet, "device", autospec=True, return_value=DEVICE),
        patch.object(typer, "confirm", return_value=True),
        patch.object(getpass, "getpass", return_value="private-marker"),
        patch.object(
            GridNet, "wlan_join", autospec=True, side_effect=failure("private-marker")
        ) as join,
    ):
        assert run(CONNECT) == code
        join.assert_awaited_once()
    assert "private" not in str(capsys.readouterr())


@pytest.mark.usefixtures("terminal")
def test_new_address(capsys: pytest.CaptureFixture[str]) -> None:
    """A dropped response and new address need only readback."""
    with (
        patch.object(
            GridNet,
            "device",
            autospec=True,
            side_effect=[DEVICE, DEVICE, GridNetConnectionError, DEVICE],
        ),
        patch.object(GridNet, "wlan_info", autospec=True, return_value=ONLINE) as info,
        patch.object(
            GridNet, "wlan_join", autospec=True, side_effect=GridNetConnectionError
        ) as join,
        patch.object(typer, "prompt", return_value="new.local"),
        patch.object(typer, "confirm", return_value=True),
        patch.object(getpass, "getpass", return_value=""),
    ):
        assert run(CONNECT) == 0
        join.assert_awaited_once()
        assert info.await_args is not None
        assert info.await_args.args[0].host == "new.local"
    out = capsys.readouterr().out
    assert "unknown" in out
    assert "Verified" in out


@pytest.mark.usefixtures("terminal")
@pytest.mark.parametrize(
    "status", [replace(ONLINE, mode="AP"), replace(ONLINE, client_ssid="Other")]
)
def test_unverified(status: WLANInfo, capsys: pytest.CaptureFixture[str]) -> None:
    """A different device, AP mode or a different SSID cannot verify a join."""
    with (
        patch.object(
            GridNet,
            "device",
            autospec=True,
            side_effect=[DEVICE, DEVICE, DEVICE, replace(DEVICE, n2g_id="other")],
        ),
        patch.object(GridNet, "wlan_info", autospec=True, return_value=status) as info,
        patch.object(GridNet, "wlan_join", autospec=True) as join,
        patch.object(typer, "prompt", return_value="new.local"),
        patch.object(typer, "confirm", return_value=True),
        patch.object(getpass, "getpass", return_value=""),
    ):
        assert run(CONNECT) == 1
        info.assert_awaited_once()
        join.assert_awaited_once()
    out, err = capsys.readouterr()
    assert "accepted" in out
    assert "access point" in err


@pytest.mark.usefixtures("terminal")
@pytest.mark.parametrize(
    ("command", "method"), [("disconnect", "wlan_leave"), ("wps", "wlan_wps")]
)
def test_disruptive(
    command: str, method: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """A lost acknowledgement never causes a second POST."""
    with (
        patch.object(typer, "confirm", return_value=True),
        patch.object(
            GridNet, method, autospec=True, side_effect=[None, GridNetConnectionError]
        ) as write,
    ):
        assert run([*WIFI, command]) == 0
        assert run([*WIFI, command]) == 1
        assert write.await_count == 2
    out, err = capsys.readouterr()
    assert "accepted" in out
    assert "unknown" in err


@pytest.mark.usefixtures("terminal")
def test_changed_target() -> None:
    """A reassigned address must not receive the password."""
    with (
        patch.object(
            GridNet,
            "device",
            autospec=True,
            side_effect=[DEVICE, replace(DEVICE, n2g_id="other")],
        ),
        patch.object(typer, "confirm", return_value=True),
        patch.object(getpass, "getpass", return_value=""),
        patch.object(GridNet, "wlan_join") as join,
    ):
        assert run(CONNECT) == 1
        join.assert_not_called()


@pytest.mark.usefixtures("terminal")
def test_unsafe_prompt() -> None:
    """Stop when the terminal cannot disable echo."""
    with (
        patch.object(GridNet, "device", autospec=True, return_value=DEVICE),
        patch.object(typer, "confirm", return_value=True),
        patch.object(getpass, "getpass", side_effect=getpass.GetPassWarning),
        patch.object(GridNet, "wlan_join") as join,
    ):
        assert run(CONNECT) == 130
        join.assert_not_called()


@pytest.mark.usefixtures("terminal")
def test_invalid_number() -> None:
    """An invalid row cannot select another network."""
    with (
        patch.object(GridNet, "wlan_scan", autospec=True, return_value=[]),
        patch.object(typer, "prompt", return_value=1),
    ):
        assert run([*WIFI, "connect"]) == 2


@pytest.mark.usefixtures("terminal")
def test_skip_readback() -> None:
    """Declining the second check preserves the unverified outcome."""
    with (
        patch.object(GridNet, "device", autospec=True, return_value=DEVICE),
        patch.object(GridNet, "wlan_join", autospec=True) as join,
        patch.object(
            GridNet, "wlan_info", autospec=True, side_effect=GridNetConnectionError
        ) as info,
        patch.object(typer, "prompt", return_value=""),
        patch.object(typer, "confirm", return_value=True),
        patch.object(getpass, "getpass", return_value=""),
    ):
        assert run(CONNECT) == 1
        join.assert_awaited_once()
        info.assert_awaited_once()


@pytest.mark.usefixtures("terminal")
@pytest.mark.parametrize(
    "result",
    [
        [Candidate("192.0.2.2", "verified", n2g_id=DEVICE.n2g_id)],
        [Candidate("192.0.2.2", "ambiguous", n2g_id=DEVICE.n2g_id)],
        GridNetConnectionError(),
    ],
)
def test_rediscover(result: list[Candidate] | GridNetConnectionError) -> None:
    """Only a fresh unique match may suggest an address. Always recheck it."""
    with (
        patch.object(
            GridNet,
            "device",
            autospec=True,
            side_effect=[DEVICE, DEVICE, GridNetConnectionError, DEVICE],
        ),
        patch.object(GridNet, "wlan_join", autospec=True) as join,
        patch.object(GridNet, "wlan_info", autospec=True, return_value=ONLINE),
        patch("gridnet.discovery.discover", side_effect=[result]) as browse,
        patch.object(typer, "prompt", side_effect=["discover", "192.0.2.2"]) as prompt,
        patch.object(typer, "confirm", return_value=True),
        patch.object(getpass, "getpass", return_value=""),
    ):
        assert run(CONNECT) == 0
        browse.assert_awaited_once_with(timeout=10.0)
        join.assert_awaited_once()
        expected = (
            "192.0.2.2"
            if isinstance(result, list) and result[0].status == "verified"
            else ""
        )
        assert prompt.call_args.kwargs["default"] == expected
