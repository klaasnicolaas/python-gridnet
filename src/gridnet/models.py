"""Models for GridNet."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .exceptions import GridNetInvalidResponseError, GridNetUnavailableError


def _reading(elec: dict[str, Any], name: str) -> tuple[int, int | None]:
    """Distinguish a missing sample from a malformed electrical reading."""
    sample = elec.get(name, {}).get("now", {})
    value = sample.get("value")
    if value is None:
        msg = f"Current {name} reading unavailable"
        raise GridNetUnavailableError(msg)
    if type(value) is not int:
        msg = f"Invalid {name} reading"
        raise GridNetInvalidResponseError(msg)
    timestamp = sample.get("time")
    return value, timestamp if type(timestamp) is int else None


@dataclass
class SmartBridge:
    """Object representing an SmartBridge response from the device."""

    power_flow: int
    energy_consumption_total: float
    energy_production_total: float

    # Keep positional construction and equality based on the original readings.
    power_time: int | None = field(default=None, kw_only=True, compare=False)
    import_time: int | None = field(default=None, kw_only=True, compare=False)
    export_time: int | None = field(default=None, kw_only=True, compare=False)

    @staticmethod
    def from_dict(data: dict[str, Any]) -> SmartBridge:
        """Return SmartBridge object from the API response.

        Args:
        ----
            data: Response data from the API.

        Returns:
        -------
            A SmartBridge object.

        """
        elec = data["elec"]
        power, power_time = _reading(elec, "power")
        imported, import_time = _reading(elec, "import")
        exported, export_time = _reading(elec, "export")
        return SmartBridge(
            power_flow=power,
            energy_consumption_total=round(imported / 1000, 1),
            energy_production_total=round(exported / 1000, 1),
            power_time=power_time,
            import_time=import_time,
            export_time=export_time,
        )


@dataclass
class Device:
    """Object representing an Device response from the device."""

    n2g_id: str
    model: str
    batch: str
    firmware: str
    hardware: int
    manufacturer: str

    @staticmethod
    def from_dict(data: dict[str, Any]) -> Device:
        """Return Device object from the API response.

        Args:
        ----
            data: Response data from the API.

        Returns:
        -------
            A Device object.

        """
        for key in ("id", "model", "fw", "mf"):
            if not isinstance(data[key], str) or not data[key].strip():
                msg = f"Invalid device field: {key}"
                raise GridNetInvalidResponseError(msg)
        batch = data.get("batch", "")
        if type(data["hw"]) is not int or not isinstance(batch, str):
            msg = "Invalid device hardware or batch"
            raise GridNetInvalidResponseError(msg)

        return Device(
            n2g_id=data["id"],
            model=data["model"],
            batch=batch,
            firmware=data["fw"],
            hardware=data["hw"],
            manufacturer=data["mf"],
        )


@dataclass(frozen=True)
class ValidationResult:
    """Device identity and first readings from a successful LAN check."""

    device: Device
    smartbridge: SmartBridge


@dataclass(frozen=True)
class MeterStatus:
    """Meter interface status and serial number when reported."""

    status: str
    meter_serial: str | None = None

    @staticmethod
    def from_dict(data: object) -> MeterStatus | None:
        """Read a meter interface if present."""
        if data is None or data == {}:
            return None
        if isinstance(data, dict):
            status = data.get("status")
            serial = data.get("meter_serial")
            if (
                isinstance(status, str)
                and status.strip()
                and isinstance(serial, str | None)
            ):
                return MeterStatus(status, serial)
        msg = "Invalid meter status"
        raise GridNetInvalidResponseError(msg)


@dataclass(frozen=True)
class MeterInfo:
    """Meter interfaces at the device-reported time in Unix seconds."""

    time: int
    electricity: MeterStatus | None
    gas: MeterStatus | None

    @staticmethod
    def from_dict(data: dict[str, Any]) -> MeterInfo:
        """Read the status of each available meter interface."""
        timestamp = data.get("time")
        if type(timestamp) is not int:
            msg = "Invalid meter info timestamp"
            raise GridNetInvalidResponseError(msg)
        return MeterInfo(
            time=timestamp,
            electricity=MeterStatus.from_dict(data.get("elec")),
            gas=MeterStatus.from_dict(data.get("gas")),
        )


@dataclass(frozen=True)
class Measurement:
    """One unscaled integer sample with its unit and Unix time in seconds."""

    value: int
    unit: str
    time: int

    @staticmethod
    def from_dict(data: object) -> Measurement | None:
        """Read a sample without substituting zero for missing data."""
        if data is None:
            return None
        if isinstance(data, dict):
            value = data.get("value")
            if value is None:
                return None
            unit = data.get("unit")
            timestamp = data.get("time")
            if (
                type(value) is int
                and isinstance(unit, str)
                and unit.strip()
                and type(timestamp) is int
            ):
                return Measurement(value, unit, timestamp)
        msg = "Invalid phase measurement"
        raise GridNetInvalidResponseError(msg)


@dataclass(frozen=True)
class Phase:
    """Electrical measurements available for a single phase."""

    power: Measurement | None = None
    current: Measurement | None = None
    voltage: Measurement | None = None

    @staticmethod
    def from_dict(data: dict[str, Any]) -> Phase:
        """Read each quantity independently."""
        return Phase(
            power=Measurement.from_dict(data.get("power")),
            current=Measurement.from_dict(data.get("current")),
            voltage=Measurement.from_dict(data.get("voltage")),
        )
