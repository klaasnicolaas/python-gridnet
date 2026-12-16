"""Interactive SmartBridge Wi-Fi management."""

from __future__ import annotations

import asyncio
import getpass
import sys
import warnings
from dataclasses import replace
from typing import TYPE_CHECKING, Annotated

import typer
from rich.table import Table
from rich.text import Text

from gridnet import (
    AccessPoint,
    GridNet,
    GridNetConnectionError,
    GridNetError,
    GridNetInvalidResponseError,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from .app import Settings

wifi = typer.Typer(help="Inspect Wi-Fi or change it interactively on a trusted LAN.")
_RECOVERY = (
    "Check the bridge address on the target network and run "
    "gridnet --host ADDRESS wifi status. If joining failed, connect to the "
    "bridge's access point and use its address to run wifi connect again."
)


class WifiError(Exception):
    """A safe, user-facing explanation of a refused or unverified operation."""


@wifi.command()
def status(ctx: typer.Context) -> None:
    """Show the current Wi-Fi mode, network names and address."""
    settings: Settings = ctx.obj
    info = asyncio.run(settings.request(GridNet.wlan_info))
    settings.display(
        {
            "mode": info.mode,
            "client_ssid": info.client_ssid,
            "ap_ssid": info.ap_ssid,
            "ip": info.ip,
            "join_status": info.join_status,
        }
    )


def _scan(settings: Settings) -> list[AccessPoint]:
    """Keep distinct rows even when several radios advertise one SSID."""
    networks = asyncio.run(settings.request(GridNet.wlan_scan))
    table = Table("#", "SSID", "RSSI", "Encrypted")
    for number, network in enumerate(networks, 1):
        table.add_row(
            str(number),
            Text(repr(network.ssid) if network.ssid else "(hidden)"),
            str(network.rssi) if network.rssi is not None else "—",
            {True: "yes", False: "no", None: "—"}[network.encryption],
        )
    settings.display(
        {
            "networks": [
                {"ssid": n.ssid, "rssi": n.rssi, "encryption": n.encryption}
                for n in networks
            ]
        },
        table,
    )
    return networks


@wifi.command()
def scan(ctx: typer.Context) -> None:
    """List nearby networks as seen by the bridge."""
    _scan(ctx.obj)


def _terminal() -> bool:
    """Check all streams used for prompts and warnings."""
    return all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr))


def _interactive(settings: Settings) -> None:
    """Refuse changes before scanning or requesting credentials."""
    if settings.as_json or not _terminal():
        msg = "Wi-Fi changes require an interactive terminal without --json."
        raise WifiError(msg)


def _select(settings: Settings) -> str:
    """Allow manual entry for hidden networks or an empty scan."""
    networks = _scan(settings)
    typer.echo("Selection is by SSID. Radios with the same name cannot be pinned.")
    number = typer.prompt("Network number (0 for manual entry)", default=0, type=int)
    if not 0 <= number <= len(networks):
        msg = "Invalid network number"
        raise typer.BadParameter(msg)
    if number and (ssid := networks[number - 1].ssid):
        return ssid
    return typer.prompt("SSID")


def _password() -> str:
    """Fail closed if getpass would fall back to echoed input."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass("Wi-Fi password (empty for open network): ")
        except (getpass.GetPassWarning, OSError, EOFError):
            raise typer.Abort from None


async def _verified(client: GridNet, identity: str, ssid: str) -> bool:
    """Read WLAN state only on the originally selected bridge."""
    if (await client.device()).n2g_id != identity:
        return False
    info = await client.wlan_info()
    return (info.mode or "").casefold() == "client" and info.client_ssid == ssid


def _new_host(settings: Settings, identity: str) -> str:
    """Offer one fresh lookup after the operator switches networks."""
    host = typer.prompt(
        "On the target network, enter the bridge address, 'discover' or Enter to skip",
        default="",
        show_default=False,
    )
    if host != "discover":
        return host

    from gridnet.discovery import discover  # noqa: PLC0415

    try:
        devices = asyncio.run(discover(timeout=settings.timeout))
    except GridNetError:
        devices = []
    matches = [
        item.host
        for item in devices
        if item.status == "verified" and item.n2g_id == identity
    ]
    if len(matches) == 1:
        return typer.prompt("Confirm bridge address", default=matches[0])
    return typer.prompt(
        "No unique match. Enter address manually or Enter to skip",
        default="",
        show_default=False,
    )


def _verify(settings: Settings, identity: str, ssid: str) -> None:
    """Try the original host once, then allow one explicit address change."""
    for attempt in range(2):
        if attempt:
            host = _new_host(settings, identity)
            if not host:
                break
            settings = replace(settings, host=host)
        try:
            if asyncio.run(
                settings.request(lambda client: _verified(client, identity, ssid))
            ):
                typer.echo(f"Verified the same bridge on {ssid!r} at {settings.host}.")
                return
        except (GridNetError, typer.BadParameter):
            pass
    msg = f"Connection unverified. {_RECOVERY}"
    raise WifiError(msg)


@wifi.command()
def connect(
    ctx: typer.Context,
    ssid: Annotated[
        str | None, typer.Option(help="Enter the network name without scanning.")
    ] = None,
) -> None:
    """Join a network directly. Requires confirmation and a hidden password prompt."""
    settings: Settings = ctx.obj
    _interactive(settings)
    target = ssid or _select(settings)
    device = asyncio.run(settings.request(GridNet.device))
    typer.echo(
        f"Connect {device.model!r} at {settings.host} to {target!r}? "
        "This can interrupt access. Credentials travel over unencrypted local HTTP."
    )
    typer.confirm("Continue on this trusted network?", abort=True)
    key = _password()

    async def join(client: GridNet) -> bool:
        if (await client.device()).n2g_id != device.n2g_id:
            msg = "The target bridge changed. No credentials sent."
            raise WifiError(msg)
        try:
            await client.wlan_join(target, key)
        except (GridNetConnectionError, GridNetInvalidResponseError):
            return False
        return True

    accepted = asyncio.run(settings.request(join))
    if accepted:
        typer.echo("Join request accepted. Checking the connection.")
    else:
        typer.echo("Join outcome unknown. Checking without resending credentials.")
    _verify(settings, device.n2g_id, target)


def _change(
    settings: Settings, action: str, request: Callable[[GridNet], Awaitable[None]]
) -> None:
    """Send exactly one confirmed request, even if the bridge drops off the LAN."""
    _interactive(settings)
    typer.confirm(f"{action} at {settings.host}? This can interrupt access", abort=True)
    try:
        asyncio.run(settings.request(request))
    except (GridNetConnectionError, GridNetInvalidResponseError):
        msg = f"Request outcome unknown. {_RECOVERY}"
        raise WifiError(msg) from None
    typer.echo("Request accepted. Check wifi status to confirm the new state.")


@wifi.command()
def disconnect(ctx: typer.Context) -> None:
    """Leave Wi-Fi and return to access point mode."""
    _change(ctx.obj, "Disconnect", GridNet.wlan_leave)


@wifi.command()
def wps(ctx: typer.Context) -> None:
    """Start WPS pairing."""
    _change(ctx.obj, "Start WPS", GridNet.wlan_wps)
