# GridNet Python client

```bash
python -m pip install gridnet
```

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

## Validating access

`await client.validate()` calls `device()` (GET `/info`) followed by `smartbridge()` (GET `/meter/now`). It returns a `ValidationResult` containing the `Device` and first `SmartBridge` reading. Reuse these results to avoid duplicate requests. Call either method again for fresh data.

## Troubleshooting LAN authentication

A device can return its identity while refusing access to measurements. If any call raises `GridNetAuthenticationError` (HTTP 401), confirm the local address and contact your device provider. Ask whether they can arrange local access with LAN authentication disabled for your model and firmware. Once the provider confirms access, run `validate()` again.

HTTP 403 alone does not establish that LAN authentication is enabled. For a timeout, check network reachability. If readings are temporarily unavailable, check the meter connection and try again later.

## Handling errors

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

Power flow can be negative. Energy totals combine the low and high tariffs.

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

## Discovery

Python callers with `gridnet[cli]` installed can use `from gridnet.discovery import discover` and `await discover(timeout=10)`. Each call returns fresh candidates. For a known device, compare its saved `n2g_id` privately with a unique verified result after an address change. The CLI omits IDs. Discovery was tested on macOS with an SBWF4612 running 3.5.1 in client mode. Access point mode, real network changes, Linux and Windows remain unverified.

## Diagnostics and reboot

`await client.wlan_ping()` returns `passed`, `failed` or `unknown`. The [ping schema](https://docs.net2grid.com/lan-api/wlan/wlan-ping) does not enumerate result strings. GridNet treats `ok`, `success` and `passed` as positive, `failed`, `failure` and `error` as negative, and other strings as unknown. `await client.reboot()` sends the [reboot request](https://docs.net2grid.com/lan-api/general/reset) immediately and returns `accepted` on acknowledgement. Both methods raise the standard GridNet exceptions on request errors.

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
