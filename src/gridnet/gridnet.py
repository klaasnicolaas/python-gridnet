"""Asynchronous Python client for NET2GRID devices."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from http import HTTPStatus
from importlib import metadata
from typing import Any, Literal, Self

from aiohttp import ClientError, ClientSession
from aiohttp.hdrs import METH_GET, METH_POST
from yarl import URL

from .exceptions import (
    GridNetAPIError,
    GridNetAuthenticationError,
    GridNetConnectionError,
    GridNetInvalidResponseError,
    GridNetUnavailableError,
    GridNetUnsupportedEndpointError,
)
from .models import Device, MeterInfo, Phase, SmartBridge, ValidationResult
from .wlan import AccessPoint, WLANInfo

VERSION = metadata.version("gridnet")


def _check_status(status: int) -> None:
    """Classify HTTP errors before attempting to decode the body."""
    if status == HTTPStatus.UNAUTHORIZED:
        msg = (
            "GridNet requires LAN authentication to be disabled. "
            "Contact your device provider for assistance."
        )
        raise GridNetAuthenticationError(msg)
    if status in (HTTPStatus.NOT_FOUND, HTTPStatus.METHOD_NOT_ALLOWED):
        msg = f"Unsupported endpoint or method (HTTP {status})"
        raise GridNetUnsupportedEndpointError(msg)
    if status == HTTPStatus.SERVICE_UNAVAILABLE:
        msg = "Device service unavailable (HTTP 503)"
        raise GridNetUnavailableError(msg)
    if not 200 <= status < 300:
        msg = f"Device returned HTTP {status}"
        raise GridNetAPIError(msg)


def _decode_response(body: bytes, uri: str, *, allow_empty: bool) -> dict[str, Any]:
    """Decode JSON or an empty acknowledgement for a command."""
    if allow_empty and not body.strip():
        return {}
    try:
        payload = json.loads(body)
    except (ValueError, RecursionError):
        # JSONDecodeError retains the entire body, including WLAN secrets.
        payload = None
    if not isinstance(payload, dict):
        msg = f"Expected a JSON object from {uri}"
        raise GridNetInvalidResponseError(msg)
    if payload.get("status", "ok") != "ok":
        msg = f"Device reported a failure for {uri}"
        raise GridNetAPIError(msg)
    return payload


@dataclass
class GridNet:
    """Main class for handling connections with the devices."""

    host: str
    request_timeout: float = 10.0
    session: ClientSession | None = None

    _close_session: bool = False

    async def _request(
        self,
        uri: str,
        *,
        method: str = METH_GET,
        data: dict[str, Any] | None = None,
        allow_empty: bool = False,
    ) -> dict[str, Any]:
        """Handle a request to the device.

        Args:
        ----
            uri: Request URI, without '/', for example, 'status'
            method: HTTP Method to use.
            data: Dictionary of data to send to the API.
            allow_empty: Accept an empty acknowledgement for a command.

        Returns:
        -------
            The decoded JSON object.

        Raises:
        ------
            GridNetError: The request failed or the response was invalid.

        """
        url = URL.build(scheme="http", host=self.host, path="/").join(URL(uri))

        headers = {
            "User-Agent": f"PythonGridNet/{VERSION}",
            "Accept": "application/json, text/plain, */*",
        }

        if self.session is None:
            self.session = ClientSession()
            self._close_session = True

        wlan = uri.startswith("wlan/")
        try:
            async with (
                asyncio.timeout(self.request_timeout),
                self.session.request(
                    method,
                    url,
                    json=data,
                    headers=headers,
                    raise_for_status=False,
                    allow_redirects=method == METH_GET and not wlan and uri != "info",
                ) as response,
            ):
                _check_status(response.status)
                body = await response.read()
        except (ClientError, OSError) as exception:
            if isinstance(exception, TimeoutError):
                msg = f"Request to {self.host} timed out"
            else:
                msg = f"Error occurred while communicating with {self.host}"
            if not wlan:
                raise GridNetConnectionError(msg) from exception
        else:
            return _decode_response(body, uri, allow_empty=allow_empty)

        # A transport exception may contain a partial WLAN response with keys.
        # Raise outside the handler to avoid retaining it as exception context.
        raise GridNetConnectionError(msg)

    async def validate(self) -> ValidationResult:
        """Read identity and current measurements once, in that order."""
        device = await self.device()
        return ValidationResult(device=device, smartbridge=await self.smartbridge())

    async def device(self) -> Device:
        """Get the latest values from the device.

        Returns
        -------
            A Device data object from the API.

        """
        data = await self._request("info")
        try:
            return Device.from_dict(data)
        except KeyError as exception:
            msg = "Invalid Device response"
            raise GridNetInvalidResponseError(msg) from exception

    async def smartbridge(self) -> SmartBridge:
        """Get the latest values from the device.

        Returns
        -------
            A SmartBridge data object from the API.

        """
        data = await self._request("meter/now")
        try:
            return SmartBridge.from_dict(data)
        except (KeyError, TypeError, AttributeError, OverflowError) as exception:
            msg = "Invalid SmartBridge response"
            raise GridNetInvalidResponseError(msg) from exception

    async def meter_info(self) -> MeterInfo:
        """Read the status of the connected meter interfaces."""
        return MeterInfo.from_dict(await self._request("meter/info"))

    async def phases(self) -> dict[str, Phase]:
        """Read available electrical phases keyed by L1, L2 or L3."""
        data = await self._request("meter/elec/phase")
        phases = {}
        for name in ("L1", "L2", "L3"):
            phase = data.get(name)
            if phase is None:
                continue
            if not isinstance(phase, dict):
                msg = f"Invalid phase data for {name}"
                raise GridNetInvalidResponseError(msg)
            phases[name] = Phase.from_dict(phase)
        if not phases and "status" not in data:
            msg = "Unrecognized phase response"
            raise GridNetInvalidResponseError(msg)
        return phases

    async def wlan_info(self) -> WLANInfo:
        """Read the current WLAN status without exposing the AP key."""
        return WLANInfo.from_dict(await self._request("wlan/info"))

    async def wlan_ping(self) -> Literal["passed", "failed", "unknown"]:
        """Run the bridge's internet test without exposing arbitrary result text."""
        data = await self._request("wlan/ping", method=METH_POST)
        result = data.get("result")
        if not isinstance(result, str):
            msg = "Invalid internet test response"
            raise GridNetInvalidResponseError(msg)
        match result.strip().casefold():
            case "ok" | "success" | "passed":
                return "passed"
            case "failed" | "failure" | "error":
                return "failed"
            case _:
                return "unknown"

    async def reboot(self) -> Literal["accepted"]:
        """Request one reboot. Acknowledgement does not establish completion."""
        await self._request("reset", method=METH_POST, allow_empty=True)
        return "accepted"

    async def wlan_scan(self) -> list[AccessPoint]:
        """Ask the bridge to scan for Wi-Fi networks."""
        data = await self._request("wlan/scan", method=METH_POST)
        networks = data.get("APList")
        if not isinstance(networks, list):
            msg = "Invalid WLAN scan response"
            raise GridNetInvalidResponseError(msg)
        return [AccessPoint.from_dict(network) for network in networks]

    async def wlan_join(self, ssid: str, key: str) -> None:
        """Request a join over local HTTP. Acceptance does not confirm connection."""
        await self._request(
            "wlan/join",
            method=METH_POST,
            data={"ssid": ssid, "key": key},
            allow_empty=True,
        )

    async def wlan_leave(self) -> None:
        """Request disconnection and a return to access point mode."""
        await self._request("wlan/leave", method=METH_POST, allow_empty=True)

    async def wlan_wps(self) -> None:
        """Request WPS pairing on the bridge."""
        await self._request("wlan/wps", method=METH_POST, allow_empty=True)

    async def close(self) -> None:
        """Close open client session."""
        if self.session and self._close_session:
            await self.session.close()

    async def __aenter__(self) -> Self:
        """Async enter.

        Returns
        -------
            The GridNet object.

        """
        return self

    async def __aexit__(self, *_exc_info: object) -> None:
        """Async exit.

        Args:
        ----
            _exc_info: Exec type.

        """
        await self.close()
