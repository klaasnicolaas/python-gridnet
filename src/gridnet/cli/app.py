"""Command-line access to the asynchronous GridNet client."""

import asyncio
import json
import math
import re
import sys
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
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
    SmartBridge,
)
from gridnet.gridnet import VERSION

from . import OperationError, diagnostic, identify_bridge, terminal
from .live import Monitor, stream
from .wifi import wifi

app = typer.Typer(add_completion=False, pretty_exceptions_enable=False)
app.add_typer(wifi, name="wifi")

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

    def display(self, data: dict[str, object], table: Table | None = None) -> None:
        """Render only fields explicitly selected by the command."""
        if self.as_json:
            sys.stdout.write(json.dumps(data, allow_nan=False) + "\n")
            return
        if table is not None:
            Console().print(table)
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
            cell = (
                _time(value) if key == "time" and isinstance(value, int) else str(value)
            )
            table.add_row(label, Text(cell if value is not None else "—"))
        Console().print(table)


@app.callback(invoke_without_command=True)
def options(
    ctx: typer.Context,
    host: Annotated[
        str | None, typer.Option(help="SmartBridge hostname or IP address.")
    ] = None,
    timeout: Annotated[
        float, typer.Option(help="Seconds per request or entire discovery run.")
    ] = 10.0,
    *,
    as_json: Annotated[
        bool, typer.Option("--json", help="Write machine-readable JSON.")
    ] = False,
    version: Annotated[
        bool, typer.Option("--version", help="Show the installed version.")
    ] = False,
) -> None:
    """Manage a NET2GRID SmartBridge on the local network."""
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
            **_totals(result.smartbridge),
        }
    )


def _check_error(error: GridNetError) -> str:
    """Map failures to fixed labels without copying device or transport details."""
    for cls, label in (
        (GridNetAuthenticationError, "authentication_required"),
        (GridNetConnectionError, "unreachable"),
        (GridNetUnsupportedEndpointError, "unsupported"),
        (GridNetUnavailableError, "unavailable"),
        (GridNetInvalidResponseError, "invalid_response"),
    ):
        if isinstance(error, cls):
            return label
    return "rejected"


async def _diagnose(client: GridNet) -> dict[str, object]:
    """Only ask an identified bridge to perform the internet test."""
    checks: dict[str, object] = {"measurements": "skipped", "internet": "skipped"}
    try:
        await identify_bridge(client)
    except GridNetError as error:
        return {"bridge": _check_error(error), **checks}
    try:
        await client.smartbridge()
    except GridNetError as error:
        checks["measurements"] = _check_error(error)
    else:
        checks["measurements"] = "accessible"
    try:
        checks["internet"] = await client.wlan_ping()
    except GridNetError as error:
        checks["internet"] = _check_error(error)
    return {"bridge": "reachable", **checks}


@app.command()
def diagnose(ctx: typer.Context) -> None:
    """Check LAN access, measurements and the bridge's internet connection."""
    settings: Settings = ctx.obj
    checks = asyncio.run(settings.request(_diagnose))
    settings.display(checks)
    if checks["measurements"] != "accessible" or checks["internet"] != "passed":
        raise typer.Exit(1)


@app.command()
def reboot(ctx: typer.Context) -> None:
    """Request a reboot after interactive confirmation. Access will be interrupted."""
    settings: Settings = ctx.obj
    if settings.as_json or not terminal():
        msg = "Reboot requires an interactive terminal without --json."
        raise OperationError(msg)
    device = asyncio.run(settings.request(identify_bridge))
    typer.confirm(
        f"Reboot {device.model!r} at {settings.host}? "
        "This will temporarily interrupt access and measurements. Continue",
        abort=True,
    )

    async def send(client: GridNet) -> None:
        if (await identify_bridge(client)).n2g_id != device.n2g_id:
            msg = "The target bridge changed. No reboot requested."
            raise OperationError(msg)
        try:
            await client.reboot()
        except (GridNetConnectionError, GridNetInvalidResponseError):
            msg = "Reboot outcome unknown. Run validate before retrying."
            raise OperationError(msg) from None

    asyncio.run(settings.request(send))
    typer.echo(
        "Reboot request accepted. Completion unverified. Checking access in 5 seconds."
    )

    async def check(client: GridNet) -> None:
        await asyncio.sleep(5)
        try:
            same = (await identify_bridge(client)).n2g_id == device.n2g_id
        except GridNetError:
            same = False
        if not same:
            msg = "Could not verify the same bridge. Run validate later."
            raise OperationError(msg)

    asyncio.run(settings.request(check))
    typer.echo("The same bridge is reachable.")


def _time(timestamp: int | None) -> str:
    """Format Unix seconds in UTC without guessing missing sample times."""
    if timestamp is None:
        return "—"
    try:
        return datetime.fromtimestamp(timestamp, UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
    except (ValueError, OverflowError, OSError):
        return str(timestamp)


def _totals(reading: SmartBridge) -> dict[str, int | float]:
    return {
        "power_w": reading.power_flow,
        "import_kwh": reading.energy_consumption_total,
        "export_kwh": reading.energy_production_total,
    }


@app.command()
def info(ctx: typer.Context) -> None:
    """Show the manufacturer, model, firmware and hardware revision."""
    settings: Settings = ctx.obj
    device = asyncio.run(settings.request(GridNet.device))
    settings.display(
        {
            "manufacturer": device.manufacturer,
            "model": device.model,
            "firmware": device.firmware,
            "hardware": device.hardware,
        }
    )


meter_app = typer.Typer(help="Show current readings or inspect meter status.")
app.add_typer(meter_app, name="meter")


@meter_app.callback(invoke_without_command=True)
def meter(ctx: typer.Context) -> None:
    """Read power and energy totals unless a subcommand was selected."""
    if ctx.invoked_subcommand is not None:
        return
    settings: Settings = ctx.obj
    reading = asyncio.run(settings.request(GridNet.smartbridge))
    table = Table("Measurement", "Value", "Sample time")
    table.add_row("Power", f"{reading.power_flow} W", _time(reading.power_time))
    table.add_row(
        "Import",
        f"{reading.energy_consumption_total:.1f} kWh",
        _time(reading.import_time),
    )
    table.add_row(
        "Export",
        f"{reading.energy_production_total:.1f} kWh",
        _time(reading.export_time),
    )
    settings.display(
        {
            **_totals(reading),
            "power_time": reading.power_time,
            "import_time": reading.import_time,
            "export_time": reading.export_time,
        },
        table,
    )


@meter_app.command("info")
def meter_info(ctx: typer.Context) -> None:
    """Show electricity and gas meter status without serial numbers."""
    settings: Settings = ctx.obj
    status = asyncio.run(settings.request(GridNet.meter_info))
    settings.display(
        {
            "electricity": status.electricity.status if status.electricity else None,
            "gas": status.gas.status if status.gas else None,
            "time": status.time,
        }
    )


@app.command()
def live(
    ctx: typer.Context,
    interval: Annotated[
        int,
        typer.Option(min=2, help="Seconds between completed reads and the next poll."),
    ] = 5,
    count: Annotated[
        int | None, typer.Option(min=1, help="Stop after this many cycles.")
    ] = None,
    *,
    phases: Annotated[
        bool, typer.Option("--phases", help="Include per-phase readings.")
    ] = False,
) -> None:
    """Monitor current measurements until Ctrl+C. Use --json for JSON Lines."""
    settings: Settings = ctx.obj
    monitor = Monitor(interval, "pending" if phases else "off")
    asyncio.run(
        settings.request(
            lambda client: stream(client, monitor, count, as_json=settings.as_json)
        )
    )


@app.command()
def phases(ctx: typer.Context) -> None:
    """Show power, current and voltage per reported phase."""
    settings: Settings = ctx.obj
    readings = asyncio.run(settings.request(GridNet.phases))
    table = Table("Phase", "Measurement", "Value", "Sample time")
    for name, phase in readings.items():
        for label, sample in (
            ("Power", phase.power),
            ("Current", phase.current),
            ("Voltage", phase.voltage),
        ):
            table.add_row(
                name,
                label,
                Text(f"{sample.value} {sample.unit}") if sample else "—",
                _time(sample.time) if sample else "—",
            )
    if not readings:
        table.caption = "No phase measurements reported."
    settings.display({name: asdict(phase) for name, phase in readings.items()}, table)


@app.command()
def setup(
    ctx: typer.Context,
    host: Annotated[
        str | None, typer.Option(help="Bridge address or hostname. Skip discovery.")
    ] = None,
    interface: Annotated[
        str | None, typer.Option(help="Computer's IPv4 address on the bridge Wi-Fi.")
    ] = None,
    *,
    check: Annotated[
        bool, typer.Option("--check", help="Only identify the access point.")
    ] = False,
) -> None:
    """Guide first-time Wi-Fi setup. JSON and non-interactive use only check the AP."""
    from .onboarding import locate, prepare, provision  # noqa: PLC0415

    settings: Settings = ctx.obj
    if settings.host is not None and host is not None:
        msg = "Supply --host only once."
        raise OperationError(msg)
    target = host if host is not None else settings.host
    if target is not None and (not target or not _valid_host(target)):
        msg = "Invalid host."
        raise typer.BadParameter(msg)
    interactive = not check and not settings.as_json and terminal()
    if interactive:
        prepare()
    bridge = asyncio.run(locate(target, interface, settings.timeout))
    settings.display(
        {
            "host": bridge.host,
            "model": bridge.device.model,
            "firmware": bridge.device.firmware,
            "mode": "AP",
        }
    )
    if interactive:
        provision(settings, bridge)


@app.command()
def discover(
    ctx: typer.Context,
    interface: Annotated[
        str | None, typer.Option(help="Local IPv4 address to browse from.")
    ] = None,
) -> None:
    """Find SmartBridges on the LAN without choosing a target."""
    from gridnet.discovery import discover as find_bridges  # noqa: PLC0415

    settings: Settings = ctx.obj
    if settings.host is not None:
        msg = "Use discover without --host."
        raise typer.BadParameter(msg)
    candidates = asyncio.run(
        find_bridges(timeout=settings.timeout, interface=interface)
    )
    table = Table("Address", "Model", "Firmware", "Status")
    devices = []
    for item in candidates:
        devices.append(
            {
                "host": item.host,
                "model": item.model,
                "firmware": item.firmware,
                "status": item.status,
            }
        )
        table.add_row(
            item.host, Text(item.model or "—"), Text(item.firmware or "—"), item.status
        )
    if any(item.status == "verified" for item in candidates):
        table.caption = "Choose a verified address with gridnet --host HOST validate."
    elif candidates:
        table.caption = "No unique identity confirmed. Check the bridge first."
    else:
        table.caption = "No SmartBridges found. Check the network or use --host."
    settings.display({"devices": devices}, table)


def run(args: list[str]) -> int:
    """Map parser, client and cancellation failures to stable exit codes."""
    as_json = "--json" in args
    try:
        code = app(args=args, prog_name="gridnet", standalone_mode=False)
    except OperationError as error:
        return diagnostic(1, str(error), as_json=as_json)
    except typer.TyperException:
        return diagnostic(
            2,
            "Use gridnet discover or gridnet --host HOST COMMAND. See gridnet --help.",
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
    return code or 0
