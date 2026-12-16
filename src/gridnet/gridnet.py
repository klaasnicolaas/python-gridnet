"""Asynchronous Python client for NET2GRID devices."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from http import HTTPStatus
from importlib import metadata
from typing import Any, Self

from aiohttp import ClientError, ClientSession
from aiohttp.hdrs import METH_GET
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
    ) -> dict[str, Any]:
        """Handle a request to the device.

        Args:
        ----
            uri: Request URI, without '/', for example, 'status'
            method: HTTP Method to use.
            data: Dictionary of data to send to the API.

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

        try:
            async with (
                asyncio.timeout(self.request_timeout),
                self.session.request(
                    method,
                    url,
                    json=data,
                    headers=headers,
                    raise_for_status=False,
                ) as response,
            ):
                _check_status(response.status)
                body = await response.read()
        except TimeoutError as exception:
            msg = f"Request to {self.host} timed out"
            raise GridNetConnectionError(msg) from exception
        except (ClientError, OSError) as exception:
            msg = f"Error occurred while communicating with {self.host}"
            raise GridNetConnectionError(msg) from exception

        try:
            payload = json.loads(body)
        except (ValueError, RecursionError) as exception:
            msg = f"Invalid JSON from {uri}"
            raise GridNetInvalidResponseError(msg) from exception

        if not isinstance(payload, dict):
            msg = f"Expected a JSON object from {uri}"
            raise GridNetInvalidResponseError(msg)
        if payload.get("status", "ok") != "ok":
            msg = f"Device reported a failure for {uri}"
            raise GridNetAPIError(msg)
        return payload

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
