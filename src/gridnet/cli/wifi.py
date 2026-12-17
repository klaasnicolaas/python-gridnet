"""Interactive SmartBridge Wi-Fi management."""

from __future__ import annotations

import asyncio
import getpass
import warnings
from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING, Annotated

import typer
from rich.table import Table
from rich.text import Text

from gridnet import (
    AccessPoint,
    Device,
    GridNet,
    GridNetAuthenticationError,
    GridNetConnectionError,
    GridNetError,
    GridNetInvalidResponseError,
)

from . import OperationError, identify_bridge, terminal

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from .app import Settings

AP_MODES = frozenset({"ap", "access point", "accesspoint"})

wifi = typer.Typer(help="Inspect Wi-Fi or change it interactively on a trusted LAN.")
_RECOVERY = (
    "Check the bridge address on the target network and run "
    "gridnet --host ADDRESS wifi status. Check the 2.4 GHz network name and "
    "password. If the bridge returned to AP mode, connect to the "
    "bridge's access point and use its address to run wifi connect again."
)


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


def _show_networks(settings: Settings, networks: list[AccessPoint]) -> None:
    """Keep distinct rows even when several radios advertise one SSID."""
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


@wifi.command()
def scan(ctx: typer.Context) -> None:
    """List nearby networks as seen by the bridge."""
    settings: Settings = ctx.obj
    _show_networks(settings, asyncio.run(settings.request(GridNet.wlan_scan)))


def _interactive(settings: Settings) -> None:
    """Refuse changes before scanning or requesting credentials."""
    if settings.as_json or not terminal():
        msg = "Wi-Fi changes require an interactive terminal without --json."
        raise OperationError(msg)


def select_network(settings: Settings, networks: list[AccessPoint]) -> str:
    """Allow manual entry for hidden networks or an empty scan."""
    _show_networks(settings, networks)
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


async def _verify_connection(
    client: GridNet, identity: str, ssid: str, *, check_meter: bool
) -> None:
    """Verify Wi-Fi first, then report meter access independently."""
    if (await identify_bridge(client)).n2g_id != identity:
        msg = "A different bridge has this address. Check the router's lease list."
        raise OperationError(msg)
    info = await client.wlan_info()
    mode = (info.mode or "").strip().casefold()
    if mode in AP_MODES:
        msg = "The bridge is in access point mode. The join may have failed."
        raise OperationError(msg)
    if mode != "client" or info.client_ssid != ssid:
        msg = "Client mode and the exact target SSID could not be confirmed."
        raise OperationError(msg)

    typer.echo(f"Verified the same bridge on {ssid!r} at {client.host}.")
    if check_meter:
        try:
            await client.smartbridge()
        except GridNetAuthenticationError:
            typer.echo(
                "Measurements require LAN authentication. Contact your provider."
            )
        except GridNetError:
            typer.echo("Measurement access unverified. Run validate later.")
        else:
            typer.echo("Measurement access verified.")


def _new_host(settings: Settings, identity: str) -> str:
    """Offer one fresh lookup after the operator switches networks."""
    host = typer.prompt(
        "On the target network, enter the address from your router's lease list, "
        "'discover' or Enter to skip",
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
    matches = [item for item in devices if item.n2g_id == identity]
    if len(matches) == 1 and matches[0].status == "verified":
        return typer.prompt("Confirm bridge address", default=matches[0].host)
    if matches:
        typer.echo("Ambiguous bridge identity. Check the router's lease list.")
    else:
        typer.echo("No matching bridge found. Guest isolation or a VPN can block mDNS.")
    return typer.prompt(
        "No unique match. Enter address manually or Enter to skip",
        default="",
        show_default=False,
    )


def _check_address(
    settings: Settings, identity: str, ssid: str, *, check_meter: bool
) -> None:
    """Keep failures actionable without exposing addresses from untrusted input."""
    try:
        check = partial(
            _verify_connection, identity=identity, ssid=ssid, check_meter=check_meter
        )
        asyncio.run(settings.request(check))
    except GridNetConnectionError:
        msg = "Bridge unreachable. Check power, LAN access and the router lease."
        raise OperationError(msg) from None
    except (GridNetError, typer.BadParameter):
        msg = "Could not read the bridge identity or Wi-Fi status. Check the address."
        raise OperationError(msg) from None


def verify_join(
    settings: Settings, identity: str, ssid: str, *, accepted: bool, setup: bool = False
) -> None:
    """Wait for a manual network switch after AP setup. Never repeat the write."""
    if accepted:
        typer.echo("Join request accepted. Connection not yet verified.")
    else:
        typer.echo("Join outcome unknown. Checking without resending credentials.")
    if setup:
        typer.echo(f"Switch your computer to {ssid!r} before continuing.")
    else:
        try:
            _check_address(settings, identity, ssid, check_meter=False)
        except OperationError as error:
            typer.echo(str(error))
        else:
            return

    host = _new_host(settings, identity)
    if not host:
        msg = f"Connection unverified. {_RECOVERY}"
        raise OperationError(msg)
    try:
        _check_address(replace(settings, host=host), identity, ssid, check_meter=setup)
    except OperationError as error:
        msg = f"Connection unverified. {error} {_RECOVERY}"
        raise OperationError(msg) from None


def confirm_credentials(host: str | None, device: Device, ssid: str) -> str:
    """Confirm both endpoints and the transport before hidden input."""
    typer.echo(
        f"Connect {device.model!r} at {host} to {ssid!r}? "
        "This can interrupt access. Credentials travel over unencrypted local HTTP."
    )
    typer.confirm("Continue on this trusted network?", abort=True)
    return _password()


async def attempt_join(client: GridNet, ssid: str, key: str) -> bool:
    """Send exactly once. A missing acknowledgement requires readback."""
    try:
        await client.wlan_join(ssid, key)
    except (GridNetConnectionError, GridNetInvalidResponseError):
        return False
    return True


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
    target = ssid or select_network(
        settings, asyncio.run(settings.request(GridNet.wlan_scan))
    )
    device = asyncio.run(settings.request(GridNet.device))
    key = confirm_credentials(settings.host, device, target)

    async def join(client: GridNet) -> bool:
        if (await client.device()).n2g_id != device.n2g_id:
            msg = "The target bridge changed. No credentials sent."
            raise OperationError(msg)
        return await attempt_join(client, target, key)

    accepted = asyncio.run(settings.request(join))
    verify_join(settings, device.n2g_id, target, accepted=accepted)


def _change(
    settings: Settings, action: str, request: Callable[[GridNet], Awaitable[None]]
) -> None:
    """Send exactly one confirmed request, even if the bridge drops off the LAN."""
    _interactive(settings)
    typer.confirm(f"{action} at {settings.host}? This can interrupt access", abort=True)
    try:
        asyncio.run(settings.request(request))
    except (GridNetConnectionError, GridNetInvalidResponseError):
        msg = "Request outcome unknown. Check wifi status before retrying."
        raise OperationError(msg) from None
    typer.echo("Request accepted. Check wifi status to confirm the new state.")


@wifi.command()
def disconnect(ctx: typer.Context) -> None:
    """Leave Wi-Fi and return to access point mode."""
    _change(ctx.obj, "Disconnect", GridNet.wlan_leave)


@wifi.command()
def wps(ctx: typer.Context) -> None:
    """Start WPS pairing."""
    _change(ctx.obj, "Start WPS", GridNet.wlan_wps)
