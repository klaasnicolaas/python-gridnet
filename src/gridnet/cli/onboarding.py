"""First-time Wi-Fi setup over the SmartBridge access point."""

from __future__ import annotations

import asyncio
import socket
import subprocess
import sys
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from ipaddress import IPv4Address, IPv4Interface
from pathlib import Path
from typing import TYPE_CHECKING

import typer
from aiohttp import ClientSession, TCPConnector
from zeroconf import Error

from gridnet import (
    AccessPoint,
    Device,
    GridNet,
    GridNetConnectionError,
    GridNetError,
    GridNetUnsupportedEndpointError,
)
from gridnet.discovery import _browse, _links

from . import OperationError, identify_bridge
from .wifi import attempt_join, confirm_credentials, select_network, verify_join

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Awaitable, Callable

    from .app import Settings

_MANUAL = "Check the bridge Wi-Fi or use gridnet setup --host ADDRESS."


@dataclass(frozen=True)
class Target:
    """A verified AP endpoint. Keep its identity private for subsequent checks."""

    host: str
    device: Device = field(repr=False)
    local: IPv4Interface = field(repr=False)

    async def request[T](
        self, budget: float, action: Callable[[GridNet], Awaitable[T]]
    ) -> T:
        """Recheck the AP on the original interface after each user interaction."""
        async with _client(self.host, self.local, budget) as client:
            if (await identify_bridge(client)).n2g_id != self.device.n2g_id:
                msg = "The target bridge changed. Setup stopped."
                raise OperationError(msg)
            await _require_ap(client)
            return await action(client)


def _gateway(name: str) -> IPv4Address | None:
    """Read only the selected adapter's router. Missing routes are normal on APs."""
    try:
        if sys.platform == "darwin":
            result = subprocess.run(  # noqa: S603 - fixed path, adapter from ifaddr
                ["/usr/sbin/ipconfig", "getoption", name, "router"],
                capture_output=True,
                check=True,
                timeout=1,
            )
            return IPv4Address(result.stdout.decode("ascii").strip())
        if sys.platform == "linux":
            for line in Path("/proc/net/route").read_text().splitlines():
                parts = line.split()
                if (
                    len(parts) >= 8
                    and parts[0] == name
                    and parts[1] == parts[7] == "00000000"
                    and int(parts[3], 16) & 3 == 3
                ):
                    return IPv4Address(int(parts[2], 16).to_bytes(4, sys.byteorder))
    except (OSError, ValueError, OverflowError, subprocess.SubprocessError):
        return None
    return None


def _on_link(local: IPv4Interface, address: IPv4Address) -> bool:
    """Exclude the computer, network and broadcast addresses."""
    return (
        local.ip != address
        and local.network.network_address < address < local.network.broadcast_address
    )


@asynccontextmanager
async def _client(
    host: str, local: IPv4Interface, budget: float
) -> AsyncGenerator[GridNet]:
    """Pin reads and writes to the selected source and destination."""
    async with (
        ClientSession(connector=TCPConnector(local_addr=(str(local.ip), 0))) as session,
        GridNet(host, request_timeout=budget, session=session) as client,
    ):
        yield client


async def _inspect(address: IPv4Address, local: IPv4Interface, budget: float) -> Target:
    """Keep the original identity for the join and verification."""
    host = str(address)
    async with _client(host, local, budget) as client:
        device = await identify_bridge(client)
        await _require_ap(client)
    return Target(host, device, local)


async def _require_ap(client: GridNet) -> None:
    """Stop if the bridge has reconnected to its saved network."""
    status = await client.wlan_info()
    mode = (status.mode or "").strip().casefold()
    if mode == "client":
        msg = "Bridge already in client mode. Use wifi status or wifi connect."
        raise OperationError(msg)
    if mode not in {"ap", "access point", "accesspoint"}:
        msg = "Cannot confirm access point mode. Check wifi status."
        raise OperationError(msg)


async def _candidate(
    address: IPv4Address, local: IPv4Interface, budget: float
) -> Target | GridNetError | OperationError:
    """Keep failures separate so a non-bridge router cannot hide a valid AP."""
    try:
        return await _inspect(address, local, budget)
    except (GridNetError, OperationError) as error:
        return error


async def _automatic(name: str, local: IPv4Interface, budget: float) -> Target:
    """Combine the interface router with bounded, filtered mDNS announcements."""
    router = await asyncio.to_thread(_gateway, name)
    try:
        hosts = set(await _browse([local], budget * 0.7))
    except (OSError, Error):
        hosts = set()
    if router is not None and _on_link(local, router):
        hosts.add(router)
    results = await asyncio.gather(
        *(_candidate(ip, local, budget * 0.2) for ip in sorted(hosts))
    )
    targets = [result for result in results if isinstance(result, Target)]
    if len(targets) == 1:
        return targets[0]
    if len(targets) > 1:
        msg = f"Multiple bridges in AP mode. {_MANUAL}"
        raise OperationError(msg)
    for result in results:
        if isinstance(result, OperationError):
            raise result
    msg = f"No verified SmartBridge access point found. {_MANUAL}"
    raise OperationError(msg)


async def locate(host: str | None, interface: str | None, budget: float) -> Target:
    """Use one deadline for adapter selection, discovery and both checks."""
    try:
        async with asyncio.timeout(budget):
            links = [
                (name, local)
                for name, local in await asyncio.to_thread(_links, interface)
                if not name.casefold().startswith(("utun", "tun", "tap", "wg", "ppp"))
            ]
            if not links:
                msg = "No local IPv4 link. Check AP access and --interface."
                raise OperationError(msg)
            if host is not None:
                answers = await asyncio.get_running_loop().getaddrinfo(
                    host, 80, family=socket.AF_INET, type=socket.SOCK_STREAM
                )
                addresses = {IPv4Address(str(answer[4][0])) for answer in answers}
                matches = [
                    (local, ip)
                    for _, local in links
                    for ip in addresses
                    if _on_link(local, ip)
                ]
                if len(addresses) != 1 or len(matches) != 1:
                    msg = (
                        "Select one directly connected private IPv4 host and interface."
                    )
                    raise OperationError(msg)
                local, address = matches[0]
                return await _inspect(address, local, budget)
            if len(links) != 1:
                msg = "Select Wi-Fi with gridnet setup --interface LOCAL_IPV4."
                raise OperationError(msg)
            name, local = links[0]
            return await _automatic(name, local, budget)
    except OSError as error:
        msg = "Could not resolve the setup address before the deadline."
        raise GridNetConnectionError(msg) from error


def prepare() -> None:
    """Pause before detection so the user can change networks manually."""
    typer.echo(
        "Plug the SmartBridge into the meter's P1 port. Use the instructions for "
        "your model to join its Wi-Fi access point on this computer. "
        "Internet access may stop temporarily. Setup works offline."
    )
    typer.confirm("Connected to the SmartBridge access point?", abort=True)


async def _scan(client: GridNet) -> list[AccessPoint] | None:
    """Offer manual entry only when the scan itself is unsupported."""
    try:
        return await client.wlan_scan()
    except GridNetUnsupportedEndpointError:
        return None


def _submit(bridge: Target, budget: float, ssid: str) -> bool:
    """Keep the secret local to the confirmed submission."""
    key = confirm_credentials(bridge.host, bridge.device, ssid)
    return asyncio.run(
        bridge.request(budget, lambda client: attempt_join(client, ssid, key))
    )


def provision(settings: Settings, bridge: Target) -> None:
    """Select a home network and hand off to read-only verification."""
    typer.echo("Choose a 2.4 GHz home network. Enter 0 for a hidden network.")
    networks = asyncio.run(bridge.request(settings.timeout, _scan))
    if networks is None:
        typer.echo("Wi-Fi scanning is unsupported. Enter the network name manually.")
        ssid = typer.prompt("SSID")
    else:
        ssid = select_network(settings, networks)
    accepted = _submit(bridge, settings.timeout, ssid)
    verify_join(
        replace(settings, host=None), bridge.device.n2g_id, ssid, accepted=accepted
    )
