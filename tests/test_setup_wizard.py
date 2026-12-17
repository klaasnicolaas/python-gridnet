"""Simulate first-time provisioning without connecting to a physical AP."""

import getpass
import json
from ipaddress import IPv4Interface
from secrets import token_hex
from unittest.mock import patch

import pytest
import typer

from gridnet import (
    GridNet,
    GridNetAPIError,
    GridNetAuthenticationError,
    GridNetConnectionError,
    GridNetUnsupportedEndpointError,
)
from gridnet.cli.app import run

from . import load_fixtures

HOST = "192.168.10.1"
SETUP = ["setup", "--host", HOST]
INFO = json.loads(load_fixtures("sbwf4612/3.5.1/info.json"))
AP = {"mode": "AP"}
SCAN = {
    "APList": [
        {"ssid": "Garden", "rssi": -42},
        {"ssid": "Garden", "rssi": -50},
        {"ssid": ""},
    ]
}
CLIENT = {"mode": "Client", "client_ssid": "Garden"}
BEFORE_SCAN = [INFO, AP, INFO, AP]
BEFORE_JOIN = [*BEFORE_SCAN, SCAN, INFO, AP]


@pytest.fixture(autouse=True)
def adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    """Restrict the wizard to a simulated AP interface."""
    monkeypatch.setattr("gridnet.cli.app.terminal", lambda: True)
    monkeypatch.setattr(
        "gridnet.cli.onboarding._links",
        lambda _interface: [("en0", IPv4Interface("192.168.10.2/24"))],
    )


@pytest.mark.parametrize(
    ("scan", "selection"),
    [
        (SCAN, [2]),
        (SCAN, [3, "Garden"]),
        (SCAN, [0, "Garden"]),
        (GridNetUnsupportedEndpointError, ["Garden"]),
    ],
)
def test_wizard(
    scan: object,
    selection: list[int | str],
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify prompt order, a single join, and the handoff to a new address."""
    secret = token_hex()
    home = "192.168.20.2"

    def password(_prompt: str) -> str:
        out = capsys.readouterr().out
        for marker in (
            "P1",
            "access point",
            "offline",
            "2.4 GHz",
            "unencrypted local HTTP",
            INFO["model"],
            HOST,
            "Garden",
        ):
            assert marker in out
        assert INFO["id"] not in out
        return secret

    with (
        patch.object(
            GridNet,
            "_request",
            autospec=True,
            side_effect=[*BEFORE_SCAN, scan, INFO, AP, {}, INFO, CLIENT],
        ) as request,
        patch.object(typer, "confirm", return_value=True) as confirm,
        patch.object(typer, "prompt", side_effect=[*selection, home]),
        patch.object(getpass, "getpass", side_effect=password),
    ):
        assert run(SETUP) == 0
        assert confirm.call_count == 2
        assert "trusted" in confirm.call_args.args[0]
        assert confirm.call_args.kwargs["abort"]
        calls = request.await_args_list
        assert [c.args[1] for c in calls] == [
            "info",
            "wlan/info",
            "info",
            "wlan/info",
            "wlan/scan",
            "info",
            "wlan/info",
            "wlan/join",
            "info",
            "wlan/info",
        ]
        assert calls[7].args[0] is calls[5].args[0]
        assert calls[7].args[0].host == HOST
        assert calls[7].kwargs["data"] == {"ssid": "Garden", "key": secret}
        assert calls[8].args[0].host == home
    out, err = capsys.readouterr()
    assert "accepted" in out
    assert "Switch your computer" in out
    assert "Verified" in out
    assert secret not in out + err + caplog.text


@pytest.mark.parametrize("stage", ["start", "network", "confirm", "password"])
def test_cancel(stage: str) -> None:
    """Cancellation can never submit credentials."""
    with (
        patch.object(
            GridNet, "_request", autospec=True, side_effect=[*BEFORE_SCAN, SCAN]
        ) as request,
        patch.object(
            typer,
            "confirm",
            side_effect=[typer.Abort]
            if stage == "start"
            else [True, typer.Abort if stage == "confirm" else True],
        ),
        patch.object(
            typer, "prompt", side_effect=typer.Abort if stage == "network" else [1]
        ),
        patch.object(getpass, "getpass", side_effect=EOFError) as password,
    ):
        assert run(SETUP) == 130
        assert request.await_count == (0 if stage == "start" else 5)
        assert password.call_count == int(stage == "password")


@pytest.mark.parametrize("args", [["--json", *SETUP], [*SETUP, "--check"], SETUP])
def test_read_only(args: list[str]) -> None:
    """JSON, explicit checks and redirected input never scan or join."""
    with (
        patch("gridnet.cli.app.terminal", return_value=args != SETUP),
        patch.object(GridNet, "_request", side_effect=[INFO, AP]) as request,
        patch.object(typer, "confirm") as confirm,
    ):
        assert run(args) == 0
        confirm.assert_not_called()
        assert [c.args[0] for c in request.await_args_list] == ["info", "wlan/info"]


@pytest.mark.parametrize("changed", [[{**INFO, "id": "another"}], [INFO, CLIENT]])
def test_changed_target(changed: list[dict[str, object]]) -> None:
    """Recheck the original identity and AP mode after the password prompt."""
    with (
        patch.object(
            GridNet, "_request", side_effect=[*BEFORE_SCAN, SCAN, *changed]
        ) as request,
        patch.object(typer, "confirm", return_value=True),
        patch.object(typer, "prompt", return_value=1),
        patch.object(getpass, "getpass", return_value=""),
    ):
        assert run(SETUP) == 1
        assert request.await_count == 5 + len(changed)


@pytest.mark.parametrize(
    ("responses", "code"),
    [
        ([*BEFORE_SCAN, GridNetAuthenticationError], 3),
        ([INFO, AP, INFO, GridNetUnsupportedEndpointError], 5),
        ([*BEFORE_JOIN, GridNetAuthenticationError], 3),
        ([*BEFORE_JOIN, GridNetUnsupportedEndpointError], 5),
        ([*BEFORE_JOIN, GridNetAPIError], 8),
    ],
)
def test_rejection(
    responses: list[object], code: int, capsys: pytest.CaptureFixture[str]
) -> None:
    """Only an unsupported scan allows manual entry. Never retry a rejection."""
    secret = token_hex()
    with (
        patch.object(GridNet, "_request", side_effect=responses) as request,
        patch.object(typer, "confirm", return_value=True),
        patch.object(typer, "prompt", return_value=1),
        patch.object(getpass, "getpass", return_value=secret) as password,
    ):
        assert run(SETUP) == code
        assert request.await_count == len(responses)
        assert password.call_count == int(len(responses) == 8)
    out, err = capsys.readouterr()
    assert "accepted" not in out
    assert secret not in out + err


def test_lost_acknowledgement(capsys: pytest.CaptureFixture[str]) -> None:
    """Pass the original identity and SSID to verification without retrying."""
    with (
        patch.object(
            GridNet, "_request", side_effect=[*BEFORE_JOIN, GridNetConnectionError]
        ) as request,
        patch.object(typer, "confirm", return_value=True),
        patch.object(typer, "prompt", side_effect=[1, ""]),
        patch.object(getpass, "getpass", return_value=""),
    ):
        assert run(SETUP) == 1
        assert request.await_count == 8
    out, err = capsys.readouterr()
    assert "unknown" in out
    assert "unverified" in err


def test_password_argument(capsys: pytest.CaptureFixture[str]) -> None:
    """Reject password arguments before any device interaction."""
    secret = token_hex()
    with patch.object(GridNet, "_request") as request:
        assert run([*SETUP, "--password", secret]) == 2
        request.assert_not_called()
    assert secret not in str(capsys.readouterr())
