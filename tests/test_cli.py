"""Test the CLI contract without reaching a physical device."""

import asyncio
import json
import sys
from importlib.metadata import version
from unittest.mock import AsyncMock, patch

import pytest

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
    SmartBridge,
    ValidationResult,
)
from gridnet.cli import main
from gridnet.cli.app import run

from . import load_fixtures

HOST = ["--host", "bridge.local"]


@pytest.mark.parametrize("args", [[], ["--help"], ["validate", "--help"]])
def test_help(args: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    """Help needs no device."""
    with patch.object(GridNet, "validate") as read:
        assert run(args) == 0
        read.assert_not_called()
    assert "validate" in capsys.readouterr().out


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    """The entry point prints package metadata."""
    with patch.object(sys, "argv", ["gridnet", "--json", "--version"]):
        assert main() == 0
    assert json.loads(capsys.readouterr().out) == {"version": version("gridnet")}
    assert run(["--version"]) == 0
    assert version("gridnet") in capsys.readouterr().out


@pytest.mark.parametrize(
    "args",
    [
        ["validate"],
        ["--host", "user:private-marker@host", "validate"],
        ["--host", "999.999.999.999", "validate"],
        ["--host", "a%bad", "validate"],
        ["--timeout", "0", "validate"],
        ["--timeout", "nan", "validate"],
        ["--timeout", "infinity", "validate"],
        ["--timeout", "private-marker", "validate"],
        ["unknown"],
        [],
    ],
)
def test_invalid_args(args: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    """Invalid options fail without echoing user input or making requests."""
    with patch.object(GridNet, "validate") as read:
        assert run(["--json", *args]) == 2
        read.assert_not_called()
    out, err = capsys.readouterr()
    assert not out
    assert "private-marker" not in err
    assert json.loads(err)["error"]["code"] == 2


@pytest.mark.parametrize("as_json", [True, False])
def test_validate_cli(*, as_json: bool, capsys: pytest.CaptureFixture[str]) -> None:
    """Use the library, apply global options and expose only public summary fields."""
    result = ValidationResult(
        Device.from_dict(json.loads(load_fixtures("device.json"))),
        SmartBridge(-32, 1.2, 0.0),
    )
    args = ["--host", "192.0.2.1", "--timeout", "2.5", "validate"]
    if as_json:
        args.insert(0, "--json")
    with (
        patch.object(GridNet, "validate", autospec=True, return_value=result) as read,
        patch.object(GridNet, "close", new_callable=AsyncMock) as close,
    ):
        assert run(args) == 0
        read.assert_awaited_once()
        assert read.await_args is not None
        client = read.await_args.args[0]
        assert client.host == "192.0.2.1"
        assert client.request_timeout == 2.5
        close.assert_awaited_once()
    out, err = capsys.readouterr()
    assert not err
    assert result.device.n2g_id not in out
    if as_json:
        assert json.loads(out) == {
            "model": "SBWF3102",
            "firmware": "1.6.16",
            "power_w": -32,
            "import_kwh": 1.2,
            "export_kwh": 0.0,
        }
    else:
        assert "SBWF3102" in out
        assert "Power (W)" in out


@pytest.mark.parametrize(
    ("exception", "code"),
    [
        (GridNetError, 1),
        (GridNetAuthenticationError, 3),
        (GridNetConnectionError, 4),
        (GridNetUnsupportedEndpointError, 5),
        (GridNetUnavailableError, 6),
        (GridNetInvalidResponseError, 7),
        (GridNetAPIError, 8),
        (asyncio.CancelledError, 130),
    ],
)
def test_cli_errors(
    exception: type[BaseException], code: int, capsys: pytest.CaptureFixture[str]
) -> None:
    """Diagnostics go to stderr and never contain the device exception text."""
    with (
        patch.object(GridNet, "validate", side_effect=exception("private-marker")),
        patch.object(GridNet, "close") as close,
    ):
        assert run([*HOST, "--json", "validate"]) == code
        close.assert_awaited_once()
    out, err = capsys.readouterr()
    assert not out
    assert "private-marker" not in err
    assert json.loads(err)["error"]["code"] == code


def test_interrupt(capsys: pytest.CaptureFixture[str]) -> None:
    """A terminal interrupt returns a conventional exit code without a traceback."""
    with patch.object(GridNet, "validate", side_effect=KeyboardInterrupt):
        assert run([*HOST, "validate"]) == 130
    assert capsys.readouterr().err == "Cancelled.\n"


def test_missing_cli_extra(capsys: pytest.CaptureFixture[str]) -> None:
    """The library-only launcher keeps its installation hint machine-readable."""
    with (
        patch.dict(sys.modules, {"typer": None}),
        patch.object(sys, "argv", ["gridnet", "--json", "validate"]),
    ):
        del sys.modules["gridnet.cli.app"]
        assert main() == 1
    out, err = capsys.readouterr()
    assert not out
    assert "gridnet[cli]" in json.loads(err)["error"]["message"]


def test_unrelated_import_error() -> None:
    """Do not misreport a broken package as a missing CLI extra."""
    with (
        patch.dict(sys.modules, {"gridnet.cli.app": None}),
        pytest.raises(ModuleNotFoundError, match=r"gridnet\.cli\.app"),
    ):
        main()
