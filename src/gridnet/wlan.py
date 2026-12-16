"""Public WLAN data, excluding device keys and identifiers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .exceptions import GridNetInvalidResponseError


@dataclass(frozen=True)
class WLANInfo:
    """Connection state with the device's raw join status code."""

    mode: str | None = None
    ap_ssid: str | None = field(default=None, repr=False)
    client_ssid: str | None = field(default=None, repr=False)
    join_status: int | None = None
    ip: str | None = field(default=None, repr=False)

    @staticmethod
    def from_dict(data: dict[str, Any]) -> WLANInfo:
        """Select only known status fields. The response may also contain AP keys."""
        info = WLANInfo(
            mode=data.get("mode"),
            ap_ssid=data.get("ap_ssid"),
            client_ssid=data.get("client_ssid"),
            join_status=data.get("join_status"),
            ip=data.get("ip"),
        )
        fields = (info.mode, info.ap_ssid, info.client_ssid, info.ip)
        if (
            (all(value is None for value in fields) and info.join_status is None)
            or not all(isinstance(value, str | None) for value in fields)
            or (info.join_status is not None and type(info.join_status) is not int)
        ):
            msg = "Invalid WLAN status"
            raise GridNetInvalidResponseError(msg)
        return info


@dataclass(frozen=True)
class AccessPoint:
    """One advertised Wi-Fi network. Hidden networks may have an empty SSID."""

    ssid: str = field(repr=False)
    rssi: int | None = None
    encryption: bool | None = None

    @staticmethod
    def from_dict(data: object) -> AccessPoint:
        """Validate a scan entry without coercing unknown signal or security data."""
        if isinstance(data, dict):
            ssid = data.get("ssid")
            rssi = data.get("rssi")
            encryption = data.get("encryption")
            if (
                isinstance(ssid, str)
                and (rssi is None or type(rssi) is int)
                and isinstance(encryption, bool | None)
            ):
                return AccessPoint(ssid, rssi, encryption)
        msg = "Invalid WLAN access point"
        raise GridNetInvalidResponseError(msg)
