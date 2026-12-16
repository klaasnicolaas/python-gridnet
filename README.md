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

A python package with which you can read the data from a [NET2GRID][net2grid] device
via a local api. Net2Grid supplies energy hardware to brands, that can market it as a
white label product.

## Supported SmartBridges

- SBWF3102 ([Pure Energie][pure-energie])
- SBWF4612 (firmware 3.5.1, electricity and L1)

See [hardware compatibility](docs/lan-api.md#hardware-compatibility) for the methods tested on each firmware version.

## Installation

```bash
pip install gridnet
```

## Usage

```py
import asyncio

from gridnet import GridNet


async def main():
    """Show example on getting data from your device."""
    async with GridNet(
        host="127.0.0.1",
    ) as client:
        result = await client.validate()
        print(result.device)
        print(result.smartbridge)


if __name__ == "__main__":
    asyncio.run(main())
```

### Validating access

`await client.validate()` reads `/info` followed by `/meter/now` once each. It returns a `ValidationResult` containing the `Device` and first `SmartBridge` reading. A successful check confirms access at that moment. Later calls to `device()` or `smartbridge()` make fresh requests and can still fail.

Both validation and ordinary reads check the identity fields and expect integer readings in W and Wh. If the device omits `batch`, `Device.batch` is an empty string. Missing measurements are distinct from a measured zero.

### Handling errors

Catch `GridNetError` to handle all client failures. Earlier versions reported HTTP errors as `GridNetConnectionError`. Callers catching only that exception should also handle the new exceptions below. All are available from `gridnet`.

| Exception | When to handle it |
| --- | --- |
| `GridNetAuthenticationError` | HTTP 401 on any request, even after earlier successful reads. This client requires LAN authentication to be disabled. Contact your device provider for assistance. |
| `GridNetConnectionError` | Transport failure or timeout, including while reading the response body. |
| `GridNetUnsupportedEndpointError` | HTTP 404 or 405 for the requested path or method. |
| `GridNetUnavailableError` | HTTP 503 or a missing current power, import or export value in the electrical data. Retry later. |
| `GridNetAPIError` | Other HTTP failures, including 403, or a top-level API status other than `ok`. This also catches the unsupported endpoint and unavailable errors above. |
| `GridNetInvalidResponseError` | Invalid JSON, a non-object response or data that the requested model cannot parse. |

## Data

You can read the following data with this package, the `power flow` entity can also
give a negative value. The `energy` entities are total values of both low and high
tariff together.

### Device

- ID
- Model
- Batch
- Firmware version
- Hardware version
- Manufacturer

### SmartBridge

- Power Flow (W)
- Energy Consumption (kWh)
- Energy Production (kWh)

The existing `smartbridge()` method converts both energy totals from Wh to kWh and rounds to one decimal place.

### Meter status and per-phase measurements

Use `meter_info()` to check the connected meters and `phases()` to read electrical measurements per phase. Each call makes one GET request.

```py
info = await client.meter_info()
if info.electricity is not None:
    print(info.electricity.status, info.time)

for name, phase in (await client.phases()).items():
    if phase.power is not None:
        print(name, phase.power.value, phase.power.unit, phase.power.time)
```

- `meter_info()` calls `/meter/info` and returns a `MeterInfo`. Its `time` is the device-reported status timestamp in Unix seconds. Each of `electricity` and `gas` is a `MeterStatus` or `None` if absent. A `MeterStatus` contains a status string and the `meter_serial` when reported.
- `phases()` calls `/meter/elec/phase` and returns a dictionary of reported phase names (`L1`, `L2`, `L3`) to `Phase` objects. Each `power`, `current` and `voltage` is a `Measurement` or `None`. Each sample retains its own Unix timestamp in seconds, integer value and unit without scaling or rounding. Zero and negative power are preserved.

On one SBWF4612 running 3.5.1 we observed electricity status and L1 readings in W, mA and V. Gas and multiple phases have only been tested with simulated responses. See the [LAN capability matrix](docs/lan-api.md) for hardware evidence and limitations.

## Contributing

This is an active open-source project. We are always open to people who want to
use the code or contribute to it.

We've set up a separate document for our
[contribution guidelines](CONTRIBUTING.md).

Thank you for being involved! :heart_eyes:

## Setting up development environment

The simplest way to begin is by utilizing the [Dev Container][devcontainer]
feature of Visual Studio Code or by opening a CodeSpace directly on GitHub.
By clicking the button below you immediately start a Dev Container in Visual Studio Code.

[![Open in Dev Containers][devcontainer-shield]][devcontainer]

This Python project relies on [uv][uv] as its dependency manager,
providing comprehensive management and control over project dependencies.

You need at least:

- Python 3.13+
- [uv][uv-install]

### Installation

Install all packages, including all development requirements:

```bash
uv sync --locked
```

_uv creates a project virtual environment in `.venv` and installs the locked dependencies._

### Prek

This repository uses the [prek][prek] framework, all changes
are linted and tested with each commit. To setup the prek check, run:

```bash
uv run prek install
```

And to run all checks and tests manually, use the following command:

```bash
uv run prek run --all-files
```

### Testing

It uses [pytest](https://docs.pytest.org/en/stable/) as the test framework. To run the tests:

```bash
uv run pytest
```

To update the [syrupy](https://github.com/tophat/syrupy) snapshot tests:

```bash
uv run pytest --snapshot-update
```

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

[uv-install]: https://docs.astral.sh/uv/getting-started/installation/
[uv]: https://docs.astral.sh/uv/
[prek]: https://github.com/j178/prek
[scorecard-shield]: https://api.scorecard.dev/projects/github.com/klaasnicolaas/python-gridnet/badge
[scorecard-url]: https://scorecard.dev/viewer/?uri=github.com/klaasnicolaas/python-gridnet
