"""Command-line access to the asynchronous GridNet client."""

import asyncio
import json
import math
import re
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from ipaddress import ip_address
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table
from rich.text import Text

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
from gridnet.gridnet import VERSION

from . import diagnostic

app = typer.Typer(add_completion=False, pretty_exceptions_enable=False)

_ERRORS = {
    GridNetAuthenticationError: (
        3,
        "Contact your provider to arrange access with LAN authentication disabled.",
    ),
    GridNetConnectionError: (
        4,
        "Cannot reach the bridge. Check the host, network and timeout.",
    ),
    GridNetUnsupportedEndpointError: (
        5,
        "Unsupported endpoint. Check the model and firmware.",
    ),
    GridNetUnavailableError: (
        6,
        "Data unavailable. Check the meter connection and try again later.",
    ),
    GridNetInvalidResponseError: (
        7,
        "Invalid response. Check the target device and firmware.",
    ),
    GridNetAPIError: (
        8,
        "Device rejected the request. Check access and device status.",
    ),
}


def _valid_host(host: str) -> bool:
    """Accept bare IP addresses and DNS names, never URLs or credentials."""
    if "%" in host:
        return False
    try:
        ip_address(host)
    except ValueError:
        return (
            len(host) <= 253
            and not re.fullmatch(r"[0-9.]+", host)
            and all(
                re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label)
                for label in host.removesuffix(".").split(".")
            )
        )
    return True


@dataclass(frozen=True)
class Settings:
    """Global options shared by device commands."""

    host: str | None
    timeout: float
    as_json: bool

    async def request[T](self, read: Callable[[GridNet], Awaitable[T]]) -> T:
        """Own one client for the duration of a command."""
        if not self.host or not _valid_host(self.host):
            msg = "Pass --host with a hostname or IP address."
            raise typer.BadParameter(msg)
        async with GridNet(self.host, request_timeout=self.timeout) as client:
            return await read(client)

    def display(self, data: dict[str, str | int | float]) -> None:
        """Render only fields explicitly selected by the command."""
        if self.as_json:
            sys.stdout.write(json.dumps(data, allow_nan=False) + "\n")
            return
        table = Table(show_header=False, box=None, padding=(0, 1))
        table.add_column(style="bold cyan")
        table.add_column()
        for key, value in data.items():
            label = {
                "power_w": "Power (W)",
                "import_kwh": "Import (kWh)",
                "export_kwh": "Export (kWh)",
            }.get(key, key.capitalize())
            table.add_row(label, Text(str(value)))
        Console().print(table)


@app.callback(invoke_without_command=True)
def options(
    ctx: typer.Context,
    host: Annotated[
        str | None, typer.Option(help="SmartBridge hostname or IP address.")
    ] = None,
    timeout: Annotated[
        float, typer.Option(help="Timeout in seconds per request.")
    ] = 10.0,
    *,
    as_json: Annotated[
        bool, typer.Option("--json", help="Write machine-readable JSON.")
    ] = False,
    version: Annotated[
        bool, typer.Option("--version", help="Show the installed version.")
    ] = False,
) -> None:
    """Read a NET2GRID SmartBridge on the local network."""
    if not math.isfinite(timeout) or timeout <= 0:
        msg = "Timeout must be finite and positive."
        raise typer.BadParameter(msg)
    ctx.obj = Settings(host, timeout, as_json)
    if version:
        ctx.obj.display({"version": VERSION})
        raise typer.Exit
    if ctx.invoked_subcommand is None:
        if as_json:
            msg = "Missing command."
            raise typer.BadParameter(msg)
        typer.echo(ctx.get_help())


@app.command()
def validate(ctx: typer.Context) -> None:
    """Check identity and measurement access without changing settings."""
    settings: Settings = ctx.obj
    result = asyncio.run(settings.request(GridNet.validate))
    settings.display(
        {
            "model": result.device.model,
            "firmware": result.device.firmware,
            "power_w": result.smartbridge.power_flow,
            "import_kwh": result.smartbridge.energy_consumption_total,
            "export_kwh": result.smartbridge.energy_production_total,
        }
    )


def run(args: list[str]) -> int:
    """Map parser, client and cancellation failures to stable exit codes."""
    as_json = "--json" in args
    try:
        code = app(args=args, prog_name="gridnet", standalone_mode=False)
    except typer.TyperException:
        return diagnostic(
            2,
            "Use gridnet --host HOST [--timeout SECONDS] [--json] validate. "
            "See gridnet --help.",
            as_json=as_json,
        )
    except GridNetError as error:
        for cls, (status, message) in _ERRORS.items():
            if isinstance(error, cls):
                return diagnostic(status, message, as_json=as_json)
        return diagnostic(
            1, "GridNet request failed. Check the device.", as_json=as_json
        )
    except (KeyboardInterrupt, asyncio.CancelledError, typer.Abort):
        code = 130
    if code == 130:
        return diagnostic(130, "Cancelled.", as_json=as_json)
    return 0
