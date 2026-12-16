"""Sequential live measurements for terminals and JSON Lines consumers."""

import asyncio
import json
import sys
from contextlib import nullcontext
from dataclasses import asdict, dataclass
from time import gmtime, strftime, time

from rich.console import Console
from rich.live import Live
from rich.table import Table
from rich.text import Text

from gridnet import (
    GridNet,
    GridNetConnectionError,
    GridNetUnavailableError,
    GridNetUnsupportedEndpointError,
    Phase,
    SmartBridge,
)

_TEMPORARY = (GridNetConnectionError, GridNetUnavailableError)


@dataclass(frozen=True)
class Sample:
    """One measurement with its original timestamp and freshness."""

    value: int | float | None
    unit: str | None
    time: int | None
    state: str


def _samples(
    meter: SmartBridge | None, phases: dict[str, Phase], now: int, interval: int
) -> dict[str, Sample]:
    """Evaluate freshness independently for each device timestamp."""
    samples: dict[str, Sample] = {}

    def add(
        name: str, value: float | None, unit: str | None, stamp: int | None
    ) -> None:
        if value is None:
            state = "missing"
        elif stamp is None or stamp > now:
            state = "unknown"
        elif now - stamp > max(30, 3 * interval):
            state = "stale"
        else:
            state = "current"
        samples[name] = Sample(value, unit, stamp, state)

    add(
        "power",
        meter.power_flow if meter else None,
        "W",
        meter.power_time if meter else None,
    )
    add(
        "import",
        meter.energy_consumption_total if meter else None,
        "kWh",
        meter.import_time if meter else None,
    )
    add(
        "export",
        meter.energy_production_total if meter else None,
        "kWh",
        meter.export_time if meter else None,
    )
    for name, phase in phases.items():
        for key, sample in (
            ("power", phase.power),
            ("current", phase.current),
            ("voltage", phase.voltage),
        ):
            add(
                f"{name}.{key}",
                sample.value if sample else None,
                sample.unit if sample else None,
                sample.time if sample else None,
            )
    return samples


@dataclass(frozen=True)
class Frame:
    """A single polling cycle, including partial results."""

    observed_at: int
    readings: dict[str, Sample]
    phases: str
    backoff_s: int | None

    def table(self) -> Table:
        """Show live results without treating device strings as markup."""
        table = Table("Measurement", "Value", "State", title="SmartBridge live")
        for key, sample in self.readings.items():
            value = "—" if sample.value is None else f"{sample.value} {sample.unit}"
            table.add_row(key.replace(".", " "), Text(value), sample.state)
        notes = [strftime("%H:%M:%S UTC", gmtime(self.observed_at))]
        if self.phases != "off":
            notes.append(f"Phases: {self.phases}")
        if self.backoff_s is not None:
            notes.append(f"Temporary failure. Backoff {self.backoff_s}s")
        table.caption = " · ".join(notes)
        return table


@dataclass
class Monitor:
    """Keep the backoff and phase support decision within one CLI session."""

    interval: int
    phases: str
    delay: int = 0

    async def read(self, client: GridNet) -> Frame:
        """Read totals first and skip the second request on a meter failure."""
        meter = None
        values: dict[str, Phase] = {}
        try:
            meter = await client.smartbridge()
            if self.phases not in ("off", "unsupported"):
                try:
                    values = await client.phases()
                except GridNetUnsupportedEndpointError:
                    self.phases = "unsupported"
                else:
                    self.phases = "available" if values else "missing"
        except _TEMPORARY:
            if self.phases not in ("off", "unsupported"):
                self.phases = "unavailable"
            self.delay = min(max(self.interval, 60), 2 * (self.delay or self.interval))
        else:
            self.delay = 0

        now = int(time())
        return Frame(
            now,
            _samples(meter, values, now, self.interval),
            self.phases,
            self.delay or None,
        )


async def stream(
    client: GridNet, monitor: Monitor, count: int | None, *, as_json: bool
) -> None:
    """Wait after each completed cycle, never catching up in bursts."""
    console = Console()
    terminal = not as_json and console.is_terminal
    with (
        Live(
            console=console,
            auto_refresh=False,
            redirect_stdout=False,
            redirect_stderr=False,
        )
        if terminal
        else nullcontext() as display
    ):
        while True:
            frame = await monitor.read(client)
            if as_json:
                sys.stdout.write(json.dumps(asdict(frame), allow_nan=False) + "\n")
                sys.stdout.flush()
            elif display is not None:
                display.update(frame.table(), refresh=True)
            else:
                console.print(frame.table())
            if count is not None:
                count -= 1
                if count == 0:
                    return
            await asyncio.sleep(frame.backoff_s or monitor.interval)
