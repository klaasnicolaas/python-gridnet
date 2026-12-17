"""Exercise the installed CLI offline with only the wheel's own dependencies."""

import getpass
import json
import socket
import sys
import unittest
from io import StringIO
from ipaddress import IPv4Address, IPv4Interface
from pathlib import Path
from secrets import token_hex
from unittest.mock import AsyncMock, MagicMock, patch

from aiohttp import ClientSession, ServerDisconnectedError
from yarl import URL

from gridnet.cli import main

FIXTURES = Path(__file__).parent / "fixtures" / "sbwf4612" / "3.5.1"
INFO = (FIXTURES / "info.json").read_bytes()
METER = (FIXTURES / "meter-now.json").read_bytes()
AP = "192.168.10.1"
HOME = "192.168.20.2"


def _response(body: bytes, status: int = 200) -> MagicMock:
    """Supply raw HTTP responses to the real GridNet decoder."""
    context = MagicMock()
    response = context.__aenter__.return_value
    response.status = status
    response.read = AsyncMock(return_value=body)
    return context


class OfflineSetup(unittest.TestCase):
    """Run the actual prompts, parser and LAN client with simulated I/O."""

    def test_setup(self) -> None:
        """Check the complete flow when neither network advertises mDNS."""
        for case, code, message in (
            ("connected", 0, "Measurement access verified"),
            ("cancel", 130, "Cancelled"),
            ("rejected", 8, "Device rejected"),
            ("lost", 1, "Connection unverified"),
            ("fallback", 1, "access point mode"),
        ):
            with self.subTest(case=case):
                self._run_setup(case, code, message)

    def _run_setup(self, case: str, code: int, message: str) -> None:
        secret = token_hex()
        ap_key = token_hex()
        status = json.dumps({"mode": "AP", "ap_key": ap_key}).encode()
        address = AP if case == "fallback" else HOME
        writes: list[str] = []

        def respond(method: str, url: URL, **options: object) -> MagicMock:
            joined = "/wlan/join" in writes
            assert url.host == (address if joined else AP)
            if method == "POST":
                writes.append(url.path)
                if url.path == "/wlan/scan":
                    return _response(
                        b'{"APList":[{"ssid":"Garden","encryption":true}]}'
                    )
                assert url.path == "/wlan/join"
                assert not joined
                payload = options["json"]
                assert isinstance(payload, dict)
                assert payload["ssid"] == "Garden"
                assert payload["key"] == secret
                if case == "rejected":
                    return _response(secret.encode(), 400)
                if case == "lost":
                    raise ServerDisconnectedError(secret)
                return _response(b"")
            assert method == "GET"
            assert options["json"] is None
            if url.path == "/info":
                return _response(INFO)
            if url.path == "/wlan/info":
                client = b'{"mode":"Client","client_ssid":"Garden"}'
                return _response(client if joined and case == "connected" else status)
            assert url.path == "/meter/now"
            assert joined
            assert case == "connected"
            return _response(METER)

        answers = "y\n1\nn\n" if case == "cancel" else "y\n1\ny\ndiscover\n"
        answers += "\n" if case == "lost" else f"{address}\n"
        with (
            patch.object(sys, "argv", ["gridnet", "setup"]),
            patch.object(sys, "stdin", StringIO(answers)),
            patch.object(sys, "stdout", StringIO()) as out,
            patch.object(sys, "stderr", StringIO()) as err,
            patch("gridnet.cli.app.terminal", return_value=True),
            patch.object(getpass, "getpass", return_value=secret) as password,
            patch.object(socket.socket, "connect", side_effect=AssertionError),
            patch.object(socket, "getaddrinfo", side_effect=AssertionError),
            patch(
                "gridnet.cli.onboarding._links",
                return_value=[("wifi", IPv4Interface("192.168.10.2/24"))],
            ),
            patch("gridnet.cli.onboarding._gateway", return_value=IPv4Address(AP)),
            patch("gridnet.cli.onboarding._browse", return_value=[]),
            patch("gridnet.discovery.discover", return_value=[]) as discover,
            patch.object(ClientSession, "request", side_effect=respond),
        ):
            result = main()
        output = out.getvalue() + err.getvalue()
        assert secret not in output
        assert ap_key not in output
        assert json.loads(INFO)["id"] not in output
        assert result == code
        assert message in output
        assert password.call_count == int(case != "cancel")
        assert discover.await_count == int(case not in {"cancel", "rejected"})
        assert writes == (
            ["/wlan/scan"] if case == "cancel" else ["/wlan/scan", "/wlan/join"]
        )


if __name__ == "__main__":
    unittest.main()
