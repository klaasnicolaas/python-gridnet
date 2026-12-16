"""Console entry point with an installation hint for library-only users."""

import json
import sys

from gridnet import Device, GridNet, GridNetInvalidResponseError


class OperationError(Exception):
    """A safe, user-facing explanation of a refused or unverified operation."""


async def identify_bridge(client: GridNet) -> Device:
    """Check the target before sending any setup or management request."""
    device = await client.device()
    if device.manufacturer.strip().casefold() != "net2grid":
        msg = "Unexpected device manufacturer"
        raise GridNetInvalidResponseError(msg)
    return device


def terminal() -> bool:
    """Check all streams used for prompts and warnings."""
    return all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr))


def diagnostic(code: int, message: str, *, as_json: bool) -> int:
    """Keep diagnostics off stdout, including before Typer is installed."""
    if as_json:
        message = json.dumps({"error": {"code": code, "message": message}})
    sys.stderr.write(f"{message}\n")
    return code


def main() -> int:
    """Load the CLI only when the console script is called."""
    try:
        from .app import run  # noqa: PLC0415 - Typer and Rich are extras
    except ModuleNotFoundError as error:
        if error.name not in {"typer", "rich"}:
            raise
        return diagnostic(
            1,
            'Install the CLI with: python -m pip install "gridnet[cli]"',
            as_json="--json" in sys.argv[1:],
        )
    return run(sys.argv[1:])
