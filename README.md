<!-- Banner -->
![alt Banner of the gridnet package](https://raw.githubusercontent.com/klaasnicolaas/python-gridnet/main/assets/header_gridnet-min.png)

<!-- PROJECT SHIELDS -->
[![GitHub Release][releases-shield]][releases]
[![Python Versions][python-versions-shield]][pypi]
![Project Stage][project-stage-shield]
![Project Maintenance][maintenance-shield]
[![License][license-shield]](LICENSE)

[![GitHub Activity][commits-shield]][commits-url]
[![PyPi Downloads][downloads-shield]][downloads-url]
[![GitHub Last Commit][last-commit-shield]][commits-url]
[![Open in Dev Containers][devcontainer-shield]][devcontainer]

[![Build Status][build-shield]][build-url]
[![Typing Status][typing-shield]][typing-url]
[![Code Coverage][codecov-shield]][codecov-url]
[![OpenSSF Scorecard][scorecard-shield]][scorecard-url]

Asynchronous Python client for Net2Grid devices.

## About

GridNet lets you read a [NET2GRID][net2grid] SmartBridge over your local network from the command line or an asynchronous Python application. It reports current power, energy totals, meter status and measurements per phase.

Use Python 3.13 or later. **LAN authentication must be disabled for meter readings.** GridNet cannot use LAN tokens or change your provider’s authentication settings.

## Command line

```bash
python -m pip install "gridnet[cli]"
gridnet discover
```

**New SmartBridge?** Follow the [Wi-Fi setup guide](https://github.com/klaasnicolaas/python-gridnet/blob/main/docs/wifi.md) before running `gridnet setup`. Use a trusted network because the bridge receives credentials over unencrypted HTTP.

For a connected bridge, replace `192.0.2.1` with the address from discovery or your router. Check meter access, then watch live readings until you press Ctrl+C.

```bash
gridnet --host 192.0.2.1 validate
gridnet --host 192.0.2.1 live
```

## Python

```bash
python -m pip install gridnet
```

```python
import asyncio

from gridnet import GridNet


async def main() -> None:
    async with GridNet(host="192.0.2.1") as client:
        result = await client.validate()
        print(result.device.model, result.smartbridge.power_flow, "W")


asyncio.run(main())
```

## Guides

- [Command line](https://github.com/klaasnicolaas/python-gridnet/blob/main/docs/cli.md) covers discovery, meter readings, JSON output, diagnostics and reboot.
- [Wi-Fi setup and recovery](https://github.com/klaasnicolaas/python-gridnet/blob/main/docs/wifi.md) explains how to connect a new bridge, switch networks and regain access.
- [Python client](https://github.com/klaasnicolaas/python-gridnet/blob/main/docs/python.md) describes the data fields, error handling and Wi-Fi methods.
- [LAN API](https://github.com/klaasnicolaas/python-gridnet/blob/main/docs/lan-api.md) lists endpoints, firmware differences and hardware test results.

## Supported SmartBridges

[Pure Energie][pure-energie] previously offered the NET2GRID SBWF3102 under its own brand. GridNet continues to support installed units. The table shows the evidence for each firmware version.

| Model | Firmware | Verified methods and limits |
| --- | --- | --- |
| SBWF3102 | 1.6.16 | Stored responses cover `device()`, `smartbridge()` and `validate()`. Meter status and phase measurements remain unverified. |
| SBWF4612 | 3.5.1 | One device provided identity, meter readings, Wi-Fi status and live L1 measurements. Discovery worked on macOS. Gas and multiple phases have only been simulated. |

## Contributing

See the [contribution guidelines](https://github.com/klaasnicolaas/python-gridnet/blob/main/CONTRIBUTING.md) for development setup, checks and tests.

## Trademark Legal Notices

All product names, trademarks and registered trademarks in this repository, are
property of their respective owners, and are used by the author for identification
purposes only. The use of these names, trademarks and brands, do not imply endorsement
or affiliation.

## License

MIT License

Copyright (c) 2021-2026 Klaas Schoute

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

[pure-energie]: https://pure-energie.nl
[net2grid]: https://www.net2grid.com

<!-- MARKDOWN LINKS & IMAGES -->
[build-shield]: https://github.com/klaasnicolaas/python-gridnet/actions/workflows/tests.yaml/badge.svg
[build-url]: https://github.com/klaasnicolaas/python-gridnet/actions/workflows/tests.yaml
[commits-shield]: https://img.shields.io/github/commit-activity/y/klaasnicolaas/python-gridnet.svg
[commits-url]: https://github.com/klaasnicolaas/python-gridnet/commits/main
[codecov-shield]: https://codecov.io/gh/klaasnicolaas/python-gridnet/branch/main/graph/badge.svg?token=CXCSJBsRPE
[codecov-url]: https://codecov.io/gh/klaasnicolaas/python-gridnet
[devcontainer-shield]: https://img.shields.io/static/v1?label=Dev%20Containers&message=Open&color=blue&logo=visualstudiocode
[devcontainer]: https://vscode.dev/redirect?url=vscode://ms-vscode-remote.remote-containers/cloneInVolume?url=https://github.com/klaasnicolaas/python-gridnet
[downloads-shield]: https://img.shields.io/pypi/dm/gridnet
[downloads-url]: https://pypistats.org/packages/gridnet
[license-shield]: https://img.shields.io/github/license/klaasnicolaas/python-gridnet.svg
[last-commit-shield]: https://img.shields.io/github/last-commit/klaasnicolaas/python-gridnet.svg
[maintenance-shield]: https://img.shields.io/maintenance/yes/2026.svg
[project-stage-shield]: https://img.shields.io/badge/project%20stage-production%20ready-brightgreen.svg
[pypi]: https://pypi.org/project/gridnet/
[python-versions-shield]: https://img.shields.io/pypi/pyversions/gridnet
[typing-shield]: https://github.com/klaasnicolaas/python-gridnet/actions/workflows/typing.yaml/badge.svg
[typing-url]: https://github.com/klaasnicolaas/python-gridnet/actions/workflows/typing.yaml
[releases-shield]: https://img.shields.io/github/release/klaasnicolaas/python-gridnet.svg
[releases]: https://github.com/klaasnicolaas/python-gridnet/releases

[scorecard-shield]: https://api.scorecard.dev/projects/github.com/klaasnicolaas/python-gridnet/badge
[scorecard-url]: https://scorecard.dev/viewer/?uri=github.com/klaasnicolaas/python-gridnet
