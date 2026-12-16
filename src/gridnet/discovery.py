"""Find SmartBridge candidates on directly connected private IPv4 networks."""

import asyncio
import math
from collections import Counter
from dataclasses import dataclass, field, replace
from ipaddress import IPv4Address, IPv4Interface, IPv4Network
from typing import Literal

from ifaddr import get_adapters
from zeroconf import Error, IPVersion, ServiceStateChange, Zeroconf
from zeroconf.asyncio import AsyncServiceBrowser, AsyncZeroconf

from .exceptions import (
    GridNetAPIError,
    GridNetAuthenticationError,
    GridNetConnectionError,
    GridNetInvalidResponseError,
    GridNetUnavailableError,
    GridNetUnsupportedEndpointError,
)
from .gridnet import GridNet
from .models import Device

_SERVICE = "_http._tcp.local."
_LIMIT = 16
_PRIVATE = tuple(
    IPv4Network(block) for block in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
)


@dataclass(frozen=True)
class Candidate:
    """One advertised address. An identity match is not authentication."""

    host: str
    status: Literal[
        "verified",
        "ambiguous",
        "authentication_required",
        "unreachable",
        "incompatible",
        "unavailable",
        "rejected",
    ]
    model: str | None = None
    firmware: str | None = None
    n2g_id: str | None = field(default=None, repr=False)


def _links(interface: str | None) -> list[tuple[str, IPv4Interface]]:
    """Select local LAN addresses, excluding loopback and point-to-point links."""
    result = []
    for adapter in get_adapters():
        for addr in adapter.ips:
            if not isinstance(addr.ip, str) or (
                interface is not None and addr.ip != interface
            ):
                continue
            local = IPv4Interface((addr.ip, addr.network_prefix))
            if local.network.prefixlen < 31 and any(
                local.network.subnet_of(block) for block in _PRIVATE
            ):
                result.append((adapter.name, local))
    return result


def _interfaces(interface: str | None) -> list[IPv4Interface]:
    """Collect addresses for the multicast browser."""
    return [local for _, local in _links(interface)]


async def _browse(interfaces: list[IPv4Interface], budget: float) -> list[IPv4Address]:
    """Resolve matching names, then filter untrusted addresses before HTTP."""
    names: set[str] = set()

    def update(
        zeroconf: Zeroconf,
        service_type: str,
        name: str,
        state_change: ServiceStateChange,
    ) -> None:
        del zeroconf, service_type
        if state_change is ServiceStateChange.Removed:
            names.discard(name)
        elif name.casefold().startswith("smartbridge") and len(names) < _LIMIT:
            names.add(name)

    local = {item.ip for item in interfaces}
    async with (
        AsyncZeroconf(
            interfaces=[str(ip) for ip in local], ip_version=IPVersion.V4Only
        ) as zc,
        AsyncServiceBrowser(zc.zeroconf, _SERVICE, handlers=[update]),
    ):
        # Reserve 20% for DNS resolution, 25% for identity and 5% for overhead.
        await asyncio.sleep(budget * 0.5)
        answers = await asyncio.gather(
            *(
                zc.async_get_service_info(
                    _SERVICE, name, timeout=max(1, int(budget * 0.2 * 1000))
                )
                for name in sorted(names)
            )
        )

    hosts: set[IPv4Address] = set()
    for answer in answers:
        if answer is None or answer.port != 80 or answer.name not in names:
            continue
        for address in answer.parsed_addresses(IPVersion.V4Only):
            ip = IPv4Address(address)
            if ip not in local and any(
                item.network.network_address < ip < item.network.broadcast_address
                for item in interfaces
            ):
                hosts.add(ip)
    return sorted(hosts)[:_LIMIT]


async def _identify(host: str, budget: float) -> Candidate:
    """Read identity only, with a new credential-free session for each address."""
    try:
        async with GridNet(host, request_timeout=budget) as client:
            device = await client.device()
    except GridNetAuthenticationError:
        return Candidate(host, "authentication_required")
    except GridNetConnectionError:
        return Candidate(host, "unreachable")
    except (GridNetInvalidResponseError, GridNetUnsupportedEndpointError):
        return Candidate(host, "incompatible")
    except GridNetUnavailableError:
        return Candidate(host, "unavailable")
    except GridNetAPIError:
        return Candidate(host, "rejected")
    return _identity(host, device)


def _identity(host: str, device: Device) -> Candidate:
    if device.manufacturer.strip().casefold() != "net2grid":
        return Candidate(host, "incompatible")
    return Candidate(host, "verified", device.model, device.firmware, device.n2g_id)


async def discover(
    *,
    timeout: float = 10.0,  # noqa: ASYNC109 - shared CLI discovery budget
    interface: str | None = None,
) -> list[Candidate]:
    """Browse for SmartBridges and check their identity within a shared time budget.

    Pass a local IPv4 address to restrict browsing to one interface.
    Results are fresh for each call. Never select an ambiguous identity for a write.
    """
    if not math.isfinite(timeout) or timeout <= 0:
        msg = "Discovery timeout must be finite and positive"
        raise ValueError(msg)
    try:
        async with asyncio.timeout(timeout):
            interfaces = await asyncio.to_thread(_interfaces, interface)
            if not interfaces:
                msg = "No eligible local IPv4 interface"
                raise GridNetConnectionError(msg)
            hosts = await _browse(interfaces, timeout)
            results = await asyncio.gather(
                *(_identify(str(ip), timeout * 0.25) for ip in hosts)
            )
    except (OSError, Error) as error:
        msg = "Local discovery failed"
        raise GridNetConnectionError(msg) from error

    counts = Counter(item.n2g_id for item in results if item.n2g_id)
    return [
        replace(item, status="ambiguous")
        if item.n2g_id and counts[item.n2g_id] > 1
        else item
        for item in results
    ]
