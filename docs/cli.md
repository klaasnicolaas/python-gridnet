# GridNet command line

For a new bridge or a change of network, see [Wi-Fi setup and recovery](wifi.md).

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

## Find a SmartBridge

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

## Read a selected bridge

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

## Diagnostics and reboot

Run `gridnet --host ADDRESS diagnose` to check the bridge on your LAN, measurement access and the bridge's own internet test. The command never changes settings or reboots the bridge. Use `gridnet --host ADDRESS --json diagnose` for a report without addresses, device IDs, network keys or raw responses.

```json
{"bridge":"reachable","measurements":"authentication_required","internet":"passed"}
```

If the bridge cannot be identified, the other checks are `skipped`. Otherwise the internet test runs even if the meter rejects access. The report goes to stdout. Exit code 0 means all three checks passed. Exit code 1 means at least one check failed or could not be verified.

The separate `gridnet --host ADDRESS reboot` command displays the model and address and asks for confirmation in an interactive terminal. It rechecks the device ID before sending one reboot request. Access and measurements may be interrupted. After acknowledgement the CLI waits five seconds and checks the same bridge once. Exit code 0 confirms acknowledgement and reachability only. The API provides no proof that the reboot completed. If the response is lost, check `validate` later. The CLI never repeats the request automatically.

## Live measurements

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
