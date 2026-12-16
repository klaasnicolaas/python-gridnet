"""Console entry point with an installation hint for library-only users."""

import json
import sys


class OperationError(Exception):
    """A safe, user-facing explanation of a refused or unverified operation."""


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
