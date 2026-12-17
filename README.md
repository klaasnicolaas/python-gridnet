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

GridNet is an asynchronous Python client for reading a NET2GRID SmartBridge over your local network. You can read the device identity, current power, energy totals, meter status and measurements per phase.

## Before you connect

Use Python 3.13 or later and the local IP address or hostname of your SmartBridge. **LAN authentication must be disabled for GridNet to read measurements.** Providers can configure otherwise identical devices differently. GridNet does not log in to the cloud, accept or renew LAN tokens, or change authentication settings. Wi-Fi changes and reboot have separate commands.

## Supported SmartBridges

[Pure Energie][pure-energie] previously offered the NET2GRID SBWF3102 under its own brand. GridNet continues to support installed units. The table shows the evidence for each firmware version.

| Model | Firmware | Verified methods and limits |
| --- | --- | --- |
| SBWF3102 | 1.6.16 | Stored responses cover `device()`, `smartbridge()` and `validate()`. Meter status and phase measurements remain unverified. |
| SBWF4612 | 3.5.1 | One device provided identity, meter readings, Wi-Fi status and live L1 measurements. Discovery worked on macOS. Gas and multiple phases have only been simulated. |

See the [hardware compatibility matrix](https://github.com/klaasnicolaas/python-gridnet/blob/main/docs/lan-api.md#hardware-compatibility) for the corresponding endpoints and [CLI checks](https://github.com/klaasnicolaas/python-gridnet/blob/main/docs/lan-api.md#cli-verification).

## Installation

```bash
python -m pip install gridnet
```

## Command line

Install the CLI extra to use the `gridnet` command. The library alone does not require Typer or Rich.

```bash
python -m pip install "gridnet[cli]"
gridnet --help
gridnet --version
gridnet discover
gridnet --host 192.0.2.1 info
gridnet --host 192.0.2.1 validate
gridnet --host 192.0.2.1 meter
gridnet --host 192.0.2.1 meter info
gridnet --host 192.0.2.1 phases
gridnet --host 192.0.2.1 --timeout 5 --json validate
```

Replace the example address with the bridge's hostname or IP address, without a URL scheme or port. Put global options before the command. The timeout defaults to 10 seconds per request or for the entire discovery run. From a source checkout, use `uv run --extra cli gridnet --help`.

### Find a SmartBridge

Run `gridnet discover` on the same LAN as your bridge. Choose an address from the results and run `gridnet --host ADDRESS validate` to check measurement access. Discovery never selects a device or changes its settings. Commands with an explicit host only browse if you request discovery after a Wi-Fi change.

```bash
gridnet --timeout 6 --json discover
gridnet discover --interface 192.168.1.25
```

For `--interface`, supply the local IPv4 address of your computer's network adapter. By default, discovery uses directly connected private IPv4 networks. It browses `_http._tcp.local.` for names beginning with `smartbridge` (case-insensitive), resolves up to 16 matching names and reads `/info` at up to 16 distinct local addresses on port 80. Identity reads do not follow redirects. Discovery sends no credentials.

```json
{"devices":[{"host":"192.168.1.20","model":"SBWF4612","firmware":"3.5.1","status":"verified"}]}
```

- `verified` means the address returned a recognizable NET2GRID identity. This does not authenticate the device or guarantee meter access. If several addresses report the same ID, they are marked `ambiguous`. Confirm the target before making changes.
- Other candidates may be `authentication_required` (401), `unreachable`, `unavailable`, `incompatible` or `rejected`. Their model and firmware are `null`.
- An empty result (`{"devices":[]}`) is a successful search. If multicast is blocked, the device uses another naming pattern, or you are on a different network, check the router's lease list and use `--host`. Manual access still requires a network path.

Python callers with `gridnet[cli]` installed can use `from gridnet.discovery import discover` and `await discover(timeout=10)`. Each call returns fresh candidates. For a known device, compare its saved `n2g_id` privately with a unique verified result after an address change. The CLI omits IDs. Discovery was tested on macOS with an SBWF4612 running 3.5.1 in client mode. Access point mode, real network changes, Linux and Windows remain unverified.

### Set up a new SmartBridge

Before switching networks, install the CLI and check that it starts in your terminal. Have the bridge's setup instructions and the name and password of your 2.4 GHz home network ready.

```bash
python -m pip install "gridnet[cli]"
gridnet setup --help
gridnet setup
```

The installed wizard works without internet access. It needs a local connection to the bridge. You switch your computer's Wi-Fi manually. From a source checkout, run `uv sync --locked --extra cli` while online, then use `uv run --offline --no-sync gridnet setup`.

**Check provider support.** The [LAN API](https://docs.net2grid.com/integration-guide/lan-api) allows public identity and Wi-Fi status reads. Scanning and joining are protected operations. GridNet cannot supply a LAN token. If either operation requires authentication on your device, use your provider's setup process. A successful `--check` only confirms that the bridge is in AP mode.

1. Plug the bridge into the meter's P1 port. Follow your model's instructions to join the bridge's access point (AP). Your computer may temporarily lose internet access. Confirm when connected.
2. Check the displayed model and address. Choose a **2.4 GHz** home network from the scan results or enter 0 to type a hidden SSID. If the bridge does not support scanning, the wizard offers manual entry.
3. Confirm the bridge and target network only if you trust the connection. Credentials travel over **unencrypted local HTTP**. Enter the password at the hidden prompt. The wizard rechecks the bridge identity and AP mode before sending a single join request.
4. Switch your computer back to the target Wi-Fi. The wizard waits at the address prompt. Enter the bridge's address from your router's DHCP lease list or type `discover` for a fresh search bounded by `--timeout`. Confirm the suggested address or enter one manually.
5. The wizard verifies the same device ID, client mode and exact SSID. It then reads the meter once and reports measurement access separately. If your provider requires LAN authentication for readings, the verified Wi-Fi connection still counts as a successful setup.

A join acknowledgement only confirms that the bridge accepted the request. If the reply is lost, the wizard uses the same read-only verification and never resends credentials. Skipping verification or an inconclusive check leaves the outcome unverified (exit 1). Interrupting verification (exit 130) does not undo the join. [Check the connection before retrying](#recover-access).

For a read-only check, join the bridge AP first and use `gridnet setup --check`. JSON and non-interactive runs also stop after identification. To try a specific interface or address without starting a join, keep `--check` in the commands below. Omit it to start the interactive wizard.

```bash
gridnet setup --check
gridnet --json setup
gridnet setup --check --interface LOCAL_IPV4
gridnet setup --check --host BRIDGE_ADDRESS
```

If several adapters are available, replace `LOCAL_IPV4` with **your computer's IPv4 address** on the bridge Wi-Fi. Setup uses bounded mDNS discovery and checks the selected interface's on-link gateway when available on macOS or Linux. Other platforms use mDNS. If no bridge is found or multiple bridges respond, supply the known **bridge address** with `--host` to skip browsing and gateway detection. A hostname must resolve to one IPv4 address on a directly connected private network.

For a bridge already in client mode, use [Wi-Fi commands](#wi-fi). Unknown modes stop setup. See the [AP evidence and limitations](https://github.com/klaasnicolaas/python-gridnet/blob/main/docs/lan-api.md#first-setup-via-the-smartbridge-access-point) and [offline test results](https://github.com/klaasnicolaas/python-gridnet/blob/main/docs/lan-api.md#offline-setup-verification). First-time setup has only been tested with simulated devices.

### Read a selected bridge

| Command | Reads | Output |
| --- | --- | --- |
| `info` | `/info` | Manufacturer, model, firmware and hardware revision |
| `validate` | `/info` and `/meter/now` | Model, firmware, signed power in W and import/export totals in kWh |
| `meter` | `/meter/now` | Power, import and export with separate sample times |
| `meter info` | `/meter/info` | Electricity and gas status and the device-reported time |
| `phases` | `/meter/elec/phase` | Power, current and voltage with the original units and times for each reported phase |

The read commands above fetch each route once per command. Both formats omit the device ID, batch and meter serial numbers. Tables show UTC times and use `—` for missing data. JSON uses Unix seconds and `null`. A measured zero stays zero. Missing required meter readings return exit code 6.

With `--json`, commands never prompt. One-shot commands write one JSON object to stdout on success. For example, `validate` returns:

```json
{"model":"SBWF4612","firmware":"3.5.1","power_w":330,"import_kwh":1234.6,"export_kwh":0.0}
```

The `meter` command returns `power_w`, `import_kwh`, `export_kwh` and their respective `power_time`, `import_time` and `export_time` fields. The same three time fields are available on the Python `SmartBridge` object. Totals retain one decimal place. The `phases` object is keyed by phase name, for example:

```json
{"L1":{"power":{"value":-45,"unit":"W","time":1700000000},"current":{"value":0,"unit":"mA","time":1700000001},"voltage":null}}
```

`gridnet --json --version` returns a `version` string. Help is always human-readable. Fatal errors write diagnostics to stderr. Any live samples already written remain on stdout. In JSON mode the error code matches the process exit code:

```json
{"error":{"code":3,"message":"Contact your provider to arrange access with LAN authentication disabled."}}
```

| Exit code | Meaning |
| --- | --- |
| 0 | Success |
| 1 | Incomplete diagnostics, refused or unverified operation, missing CLI dependencies or other GridNet failure |
| 2 | Invalid command or arguments |
| 3 | LAN authentication required |
| 4 | Connection failure or timeout |
| 5 | Unsupported endpoint |
| 6 | Service or measurements unavailable |
| 7 | Invalid response |
| 8 | Other API error |
| 130 | Interrupted |

### Diagnostics and reboot

Run `gridnet --host ADDRESS diagnose` to check the bridge on your LAN, measurement access and the bridge's own internet test. The command never changes settings or reboots the bridge. Use `gridnet --host ADDRESS --json diagnose` for a report without addresses, device IDs, network keys or raw responses.

```json
{"bridge":"reachable","measurements":"authentication_required","internet":"passed"}
```

If the bridge cannot be identified, the other checks are `skipped`. Otherwise the internet test runs even if the meter rejects access. The report goes to stdout. Exit code 0 means all three checks passed. Exit code 1 means at least one check failed or could not be verified.

The separate `gridnet --host ADDRESS reboot` command displays the model and address and asks for confirmation in an interactive terminal. It rechecks the device ID before sending one reboot request. Access and measurements may be interrupted. After acknowledgement the CLI waits five seconds and checks the same bridge once. Exit code 0 confirms acknowledgement and reachability only. The API provides no proof that the reboot completed. If the response is lost, check `validate` later. The CLI never repeats the request automatically.

For Python callers, `await client.wlan_ping()` returns `passed`, `failed` or `unknown`. The [ping schema](https://docs.net2grid.com/lan-api/wlan/wlan-ping) does not enumerate result strings. GridNet treats `ok`, `success` and `passed` as positive, `failed`, `failure` and `error` as negative, and other strings as unknown. `await client.reboot()` sends the [reboot request](https://docs.net2grid.com/lan-api/general/reset) immediately and returns `accepted` on acknowledgement. Both methods raise the standard GridNet exceptions on request errors.

### Live measurements

```bash
gridnet --host 192.0.2.1 live
gridnet --host 192.0.2.1 live --phases --interval 10
gridnet --host 192.0.2.1 --json live --count 3
```

The terminal table refreshes in place until Ctrl+C. Redirected text prints one table per cycle. Use `--count` to limit the number of cycles, including temporary failures. The CLI waits five seconds after each cycle by default. Set `--interval` to a whole number of seconds, minimum two.

Each cycle reads signed power (W) and import and export totals (kWh) from `/meter/now`. With `--phases`, it then reads `/meter/elec/phase` and preserves the reported units. An unsupported phase route is skipped for the rest of the session. No identity or history requests are made.

With `--json`, stdout streams JSON Lines. Each cycle flushes one object with `observed_at` (Unix seconds), `readings`, `phases` and `backoff_s`. Readings use keys such as `power`, `import`, `export` and `L1.current`. Each contains `value`, `unit`, `time` (device Unix seconds) and `state`.

| State | Meaning |
| --- | --- |
| `current` | Sample is within the freshness window. Zero is a valid value. |
| `stale` | Sample is older than 30 seconds or three configured intervals, whichever is longer. |
| `unknown` | Value is present but its timestamp is absent or ahead of the local clock. |
| `missing` | Value is unavailable, shown as `—` or JSON `null`. |

The `phases` field reports `off`, `available`, `missing`, `unsupported` or temporarily `unavailable`. Connection failures and unavailable readings double the delay up to 60 seconds or the configured interval if longer. The stream reports that delay in `backoff_s`, which returns to `null` after recovery. Authentication errors stop the stream immediately with exit code 3.

### Wi-Fi

Run `gridnet --host ADDRESS wifi status` for the bridge's current mode, network names, IP address and raw join status. Use `gridnet --host ADDRESS wifi scan` to ask the bridge to list nearby networks, signal strength and encryption. Both support `--json`. Their output can contain private network names and addresses.

On a trusted network, run `gridnet --host ADDRESS wifi connect`. Choose a numbered result or enter 0 to type a network name. Duplicate names are listed separately, but the bridge selects the radio by SSID. For a hidden network or to skip scanning, use `wifi connect --ssid "Network name"`.

Check the bridge and SSID before confirming. The password prompt hides input and accepts an empty password for an open network. The bridge receives credentials over **unencrypted local HTTP**. Changes require an interactive terminal and cannot run with `--json`. Use `wifi disconnect` to return to access point mode or `wifi wps` to start pairing. Both require confirmation.

An [accepted join](https://docs.net2grid.com/lan-api/wlan/wlan-join) starts an attempt. The CLI checks the original address once. Verification requires the same device ID, client mode and the exact SSID. A lost response never triggers a second write.

### Recover access

| What happened | What to do |
| --- | --- |
| The address changed | Join the target network on your computer. At the address prompt, type `discover` or enter the bridge address from your router. Discovery suggests an address only for a unique identity match. Confirm the address for one more check. |
| The bridge rejected the join | Check the selected network and credentials. If the operation requires authentication or is unsupported, use provider setup. |
| The join is unverified | Run `gridnet --host ADDRESS wifi status` and check the mode and network name before retrying. If the address now belongs to another device, look up the correct lease before trying again. |
| Discovery finds several matches or none | Verify the lease in the router. Guest isolation, multicast filtering or a VPN can hide the bridge. Use the manual address prompt on the same LAN. |
| The bridge returned to access point mode | Check the exact 2.4 GHz network name and password. Connect your computer to the bridge's access point using the setup instructions for your model. Check the device with `gridnet setup --check`. Only start a new `gridnet setup` attempt once you have confirmed the previous join failed. |
| The bridge is unreachable | Check power, the router's lease list and whether your computer can reach the same LAN. Guest isolation or a VPN can interfere. Try `gridnet --host ADDRESS info` first, then `validate`. After a reboot, allow time for the bridge to reconnect. |
| The bridge responds but measurements fail | Run `gridnet --host ADDRESS diagnose`. For `authentication_required`, [contact your provider](#troubleshooting-lan-authentication). For `unavailable`, check the meter connection and try again later. |

Before sharing command output, remove addresses, network names and any identifiers. Never share Wi-Fi credentials or raw WLAN responses.

## Usage

From a source checkout, run either read-only example with the bridge address. Neither example requires a device ID or credentials.

```bash
uv run python examples/device.py 192.0.2.1
uv run python examples/smartbridge.py 192.0.2.1
```

Replace `192.0.2.1` with the local address of your SmartBridge.

```py
import asyncio

from gridnet import GridNet, GridNetAuthenticationError, GridNetError


async def main() -> None:
    async with GridNet(host="192.0.2.1") as client:
        try:
            result = await client.validate()
        except GridNetAuthenticationError:
            print("Contact your provider about LAN authentication.")
        except GridNetError as error:
            print(f"Could not read the SmartBridge: {error}")
        else:
            print(result.device.model, result.device.firmware)
            print(result.smartbridge.power_flow, "W")


if __name__ == "__main__":
    asyncio.run(main())
```

### Validating access

`await client.validate()` calls `device()` (GET `/info`) followed by `smartbridge()` (GET `/meter/now`). It returns a `ValidationResult` containing the `Device` and first `SmartBridge` reading. Reuse these results to avoid duplicate requests. Call either method again for fresh data.

### Troubleshooting LAN authentication

A device can return its identity while refusing access to measurements. If any call raises `GridNetAuthenticationError` (HTTP 401), confirm the local address and contact your device provider. Ask whether they can arrange local access with LAN authentication disabled for your model and firmware. Once the provider confirms access, run `validate()` again.

HTTP 403 alone does not establish that LAN authentication is enabled. For a timeout, check network reachability. If readings are temporarily unavailable, check the meter connection and try again later.

### Handling errors

Catch `GridNetError` to handle all client failures, or catch the specific exceptions below. All are available from `gridnet`.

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

Inside the open client context, use `meter_info()` to check the connected meters and `phases()` to read electrical measurements per phase. Each call makes one GET request.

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

Read the unit from each sample. For example, the tested SBWF4612 reported current in mA, power in W and voltage in V.

## Wi-Fi management

Use these async methods on a connected `GridNet` client. The bridge uses **unencrypted HTTP**. Send a Wi-Fi key only over a trusted network. Keep credentials out of source code, logs and command arguments.

| Call | Result |
| --- | --- |
| `await client.wlan_info()` | A `WLANInfo` with the reported mode, AP and client SSIDs, raw join status code and IP address. Missing fields are `None`. The client discards the AP key. |
| `await client.wlan_scan()` | A list of `AccessPoint` objects. Each has an SSID, RSSI and encryption flag. Missing signal or encryption information is `None`. Duplicate names and empty SSIDs are preserved. |
| `await client.wlan_join(ssid, key)` | Request connection to the specified network. |
| `await client.wlan_leave()` | Request disconnection and a return to access point mode. |
| `await client.wlan_wps()` | Request WPS pairing. |

The last three calls return `None` on acceptance. **A join can still fail after acceptance.** Check the same bridge at its new address with `device()` and `wlan_info()` and verify the target SSID. If the join fails, the bridge may return to access point mode. A connection loss leaves the result unknown. Check the device before retrying.

The client does not retry changes or follow WLAN redirects. The same [error handling](#handling-errors) applies to WLAN and meter requests. Support for meter readings alone does not establish access to network changes.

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
