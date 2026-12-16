# SmartBridge LAN capabilities

GridNet reads device identity, current measurements, [meter status and per-phase measurements](../README.md#meter-status-and-per-phase-measurements). History remains deferred.

Sources checked 2026-12-16: [NET2GRID LAN guide](https://docs.net2grid.com/integration-guide/lan-api) and Gen2 User LAN API OpenAPI 0.0.3 (linked per operation below). The guide describes protected meter calls. The client in this phase sends no token and only supports meters accessible that way.

## Validation and live measurements

All four GET requests returned HTTP 200 JSON without credentials on one SBWF4612, firmware 3.5.1, hardware 1. The examples preserve the response shape, units, zero and relative timing. Device ID, batch, meter serial, absolute timestamps and selected readings have been replaced.

| GET path | Client method | SBWF4612 response | Example |
| --- | --- | --- | --- |
| [/info][info] | `device()` | `id`, `mf`, `model`, `fw`, integer `hw` and `batch`. No timestamp. | [Identity][sample-info] |
| [/meter/now][meter-now] | `smartbridge()` | `status: ok`, `elec.power.now` (W), `elec.import.now` and `elec.export.now` (Wh). Export was zero. | [Readings][sample-meter-now] |
| [/meter/info][meter-info] | `meter_info()` | `elec.status`, `elec.meter_serial` and top-level `time`. No `gas` despite the schema marking it required. | [Meter status][sample-meter-info] |
| [/meter/elec/phase][meter-elec-phase] | `phases()` | `status: ok` and only `L1`, with `power` (W), `current` (mA) and `voltage` (V). No total. | [Phase][sample-meter-elec-phase] |

Each live electrical reading has its own integer `value`, string `unit` and integer `time` consistent with Unix seconds. Keep the reported unit and timestamp. The phase and aggregate samples were a second apart. Allow missing phases and individual quantities. A missing reading is unknown, while zero and signed power are valid.

## Hardware compatibility

Each row describes a specific model and firmware. **Live** means the public Python method succeeded on a physical device without credentials. **Fixture** means an automated test replayed a stored response. Untested cells make no claim about support.

| Model | Firmware | Hardware | `device()` | `smartbridge()` | `meter_info()` | `phases()` | `validate()` |
| --- | --- | --- | --- | --- | --- | --- | --- |
| SBWF3102 | 1.6.16 | 1 | Fixture | Fixture, import and export | Untested | Untested | Fixture |
| SBWF4612 | 3.5.1 | 1 | Live + fixture | Live + fixture, import and zero export | Live + fixture, electricity only | Live + fixture, L1 only | Live + fixture |
| SBWF4602 | Unknown | Unknown | Untested | Untested | Untested | Untested | Untested |

On 2026-12-16 we called the four methods sequentially on one SBWF4612 and confirmed that `validate()` returned the same identity and a current reading. The unit reported W, mA and V for L1. Gas, multiple phases and negative instantaneous power have simulated test coverage only. No history requests are needed to repeat these checks.

The [SBWF3102 identity](../tests/fixtures/device.json) and [meter readings](../tests/fixtures/smartbridge.json) cover the existing [public results](../tests/__snapshots__/test_models.ambr), including nonzero export and one-decimal kWh rounding. This response also includes power extrema and an empty gas object. Neither appeared on the SBWF4612. Both devices reported `batch`, which the vendor schema omits. The client defaults it to an empty string when absent.

### Authentication evidence

No physical unit returned HTTP 401 during this verification. The local HTTP tests simulate the [documented authentication response](https://docs.net2grid.com/integration-guide/lan-api) without changing device settings. They cover [validation stopping at either required read](../tests/test_validation.py), [access changing after successful reads](../tests/test_exceptions.py) and [meter and phase requests](../tests/test_meter.py). A generic 403 remains an API error.

The [SBWF4602](https://release-notes.net2grid.com/announcements/sbwf4602-release-notes-v2-30-3) and [SBWF4612](https://release-notes.net2grid.com/announcements/sbwf4612-release-notes-v2-30-3) v2.30.3 notes describe meter-dependent phase data including a total. The schema lists L1–L3. Verify the model and firmware of each additional unit before extending the matrix.

## Finding a SmartBridge on the LAN

**Decision for [#1458](https://github.com/klaasnicolaas/python-gridnet/issues/1458), 2026-12-16.** A separate implementation issue for an explicit `gridnet discover` command is justified. DNS-SD over mDNS located one SBWF4612 in client mode without a known target address. The current CLI still uses `--host`. Reconnection after an actual Wi-Fi change remains unverified.

### Evidence

| Source or test | Finding | Limit |
| --- | --- | --- |
| [NET2GRID LAN guide](https://docs.net2grid.com/integration-guide/lan-api), [identity](https://docs.net2grid.com/lan-api/general/info) and [Wi-Fi status](https://docs.net2grid.com/lan-api/wlan/wlan-info) | The guide describes local HTTP access by address and a cloud management API for obtaining that address. | These pages give no mDNS service name or SSDP search target. Cloud credentials are outside GridNet's scope. |
| Home Assistant Pure Energie [manifest](https://github.com/home-assistant/core/blob/95a79104144c03c3d6164374954d0e00337272d0/homeassistant/components/pure_energie/manifest.json) and [config flow](https://github.com/home-assistant/core/blob/95a79104144c03c3d6164374954d0e00337272d0/homeassistant/components/pure_energie/config_flow.py) | Matches `smartbridge*` on `_http._tcp.local.`, reads identity and uses `n2g_id` to update a known host. | The name is a candidate filter. Other devices can advertise the same prefix. |
| macOS Bonjour, SBWF4612 firmware 3.5.1, hardware 1, WLAN mode `Client` | An eight-second HTTP service browse found one matching instance. Its SRV record pointed to a local hostname on port 80. The IPv4 address matched the authorized device. Two `device()` reads returned the same ID. | Same network and address throughout. No evidence yet for other firmware, SBWF3102, SBWF4602, IPv6 or AP mode. |
| Independent Python 3.14.5 check using [zeroconf 0.154.1](https://pypi.org/project/zeroconf/0.154.1/) | Browsed the default interface for six seconds, filtered the same prefix case-insensitively and resolved one IPv4 endpoint. Compared the address and port with the known device only after resolution. | One macOS host. The observation windows are test parameters, not latency guarantees. |
| Passive SSDP on the same interface | No IPv4 multicast NOTIFY from the known device in 60 seconds. | No active search was sent. A short silent window cannot rule out SSDP. Defer it pending positive evidence. |

The checks used no subnet sweep, requests to unknown HTTP hosts, network changes or reboots. Service names, addresses, identifiers and network credentials are omitted.

### Proposed CLI behavior

1. **Find candidates.** Browse only the HTTP service type for a bounded interval. Resolve matching instances on the selected interface. Keep name collisions separate and deduplicate only after identity checks. Treat advertisements as untrusted. Restrict HTTP checks to local candidates on the supported port, without redirects or credentials. The current HTTP client follows redirects for `/info`, so disable that behavior for candidate checks before implementing discovery. Never issue a write during discovery.
2. **Select explicitly.** List a temporary index, model, firmware and address for each verified candidate. Distinguish unreachable and authentication-blocked candidates. Omit raw IDs, service names and TXT records. Even with one result, let the user choose the address for `gridnet --host HOST validate`. JSON mode returns a list without prompting. An explicit host bypasses browsing. Never select the first reply automatically.
3. **Check the target.** Before a Wi-Fi change, read `device()`, confirm the selected target and retain its ID in memory. An ID match helps prevent accidental mix-ups but cannot authenticate a device over plain HTTP. If identity is unavailable or ambiguous, stop before sending credentials. A readable identity does not guarantee measurement access. Preserve the existing 401 and 403 distinction.
4. **Reconnect.** For [#1459](https://github.com/klaasnicolaas/python-gridnet/issues/1459), treat [join acceptance](https://docs.net2grid.com/lan-api/wlan/wlan-join) as the start of an attempt. Once the operator is on the target network, refresh candidates within a deadline or accept a new manual address. Match a fresh identity against the saved ID before checking `wlan_info()` for client mode and the intended SSID. Only then report verified success. On timeout, conflicting IDs or blocked access, report an unverified outcome. Do not retry the write.
5. **Recover manually.** [mDNS](https://www.rfc-editor.org/rfc/rfc6762) is link-local. VLANs, guest isolation, VPN interfaces and multicast filtering can hide a reachable bridge. Offer interface selection or the address from the router's lease list. Manual addressing still requires a network path. A failed join can return the bridge to AP mode. Connect to its access point and use its documented local address with `--host` if browsing fails.

### Implementation trade-offs and follow-up tests

Use [python-zeroconf's async browser](https://python-zeroconf.readthedocs.io/en/latest/api.html) for [DNS-SD](https://www.rfc-editor.org/rfc/rfc6763) across platforms. The tested version requires Python 3.11+ and adds `ifaddr`. Keep discovery dependencies out of the base client and load them only for discovery. Bound resolution and close browsers and sockets on cancellation.

Test duplicate names, repeated announcements, stale addresses reassigned to a different unit, same ID at a new address, missing identity, cancellation, blocked multicast and non-interactive output with fixtures. Verify interface selection and multicast permissions separately on macOS, Linux and Windows. Confirm AP behavior and a real IP change only in a separately authorized, recoverable setup.

## History (read-only, deferred)

The documented JSON has `status` and `elec.<quantity>` with `interval`, `start_time`, `entry_count`, `unit` and integer `results[]`. All successful reads below returned HTTP 200 with status `ok` and used **`start` and `count`** instead of the two longer names. Counts below are measured array lengths. Intervals are interpreted as seconds.

| GET path | Documented window and spacing | SBWF4612 3.5.1 |
| --- | --- | --- |
| [/meter/elec/power/hour][meter-elec-power-hour] | 1 h, 1 s | 1,800 × 1 s, W |
| [/meter/elec/power/day][meter-elec-power-day] | 24 h, 60 s | 1,440 × 60 s, W |
| [/meter/elec/import/day][meter-elec-import-day], [/meter/elec/export/day][meter-elec-export-day] | 24 h, 5 min | Both 288 × 300 s, Wh |
| [/meter/elec/import/month][meter-elec-import-month], [/meter/elec/export/month][meter-elec-export-month] | 30 days, 1 h | Both 720 × 3,600 s, Wh |
| [/meter/elec/import/year][meter-elec-import-year] | 12 months, 1 h | 365 × 86,400 s, Wh |
| [/meter/elec/export/year][meter-elec-export-year] | 12 months, 1 h | Excluded from implementation and hardware checks pending [#1447](https://github.com/klaasnicolaas/python-gridnet/issues/1447). |

On two occasions the annual export request timed out and previously working LAN reads stopped responding. The specification allows HTTP 503 for insufficient history or a meter without export support. We received no HTTP status. The cause remains unknown.

Before exposing the other history routes, verify the start epoch, sample order, count, gap representation, whether energy values are cumulative, and whether the shorter power series reflects retention or data availability. No household time series is stored here.

## Failure handling for validation and ordinary requests

- A public `/info` success alone cannot establish access. Check identity and read `/meter/now` without credentials. A 401 on a meter route indicates authentication is required. Report that this client needs LAN authentication disabled. Never change device settings. The [iONA report](https://github.com/klaasnicolaas/python-gridnet/issues/81) is historical evidence only.
- The guide lists 503 for temporary unavailability, including insufficient history. Leave the cause open unless the body explains it. A recognized response with missing measurements can still establish endpoint access. Preserve absent values.
- The guide specifies no universal unknown-route response. An explicit missing-route response on a confirmed bridge applies to that operation only. A 403 alone is ambiguous. Keep unexpected JSON or HTML separate from transport failures such as timeouts. Neither establishes lack of support.
- `validate()` reads only `/info` and `/meter/now`. All methods report authentication errors through the same request handler. See [validation and error handling](../README.md#validating-access). No 401 or 503 was observed on the tested unit.

## WLAN operations

On one SBWF4612 running 3.5.1, the status route returned HTTP 200 without credentials. The [status fixture](../tests/fixtures/sbwf4612/3.5.1/wlan-info.json) uses synthetic values based on the observed field types and omits keys and identifiers. The [scan fixture](../tests/fixtures/wlan-scan.json) is synthetic. All WLAN POST requests were tested against mocks only.

See [Wi-Fi management](../README.md#wi-fi-management) for credential handling and verification after a network change. See [diagnostics and reboot](../README.md#diagnostics-and-reboot) for the separate CLI operations. Both POST routes have mock coverage only.

| Method and path | Effect | Documented access and responses |
| --- | --- | --- |
| GET [/wlan/info][wlan-info] | `wlan_info()` reads connection state and discards the AP key | Public, 200 or 503 |
| POST [/wlan/ping][wlan-ping] | `wlan_ping()` tests internet connectivity from the bridge | Public, 200 or 503 |
| POST [/wlan/scan][wlan-scan] | `wlan_scan()` asks the bridge for nearby networks | Protected, 200, 401 or 503 |
| POST [/wlan/join][wlan-join], [/wlan/leave][wlan-leave], [/wlan/wps][wlan-wps] | `wlan_join()`, `wlan_leave()`, `wlan_wps()` request a network change or pairing | Protected, 200, 401 or 503. Join also lists 400 for invalid input. |
| POST [/reset][reset] | `reboot()` requests a bridge reboot | Protected, 200 or 401 |

[info]: https://docs.net2grid.com/lan-api/general/info
[reset]: https://docs.net2grid.com/lan-api/general/reset
[meter-elec-export-day]: https://docs.net2grid.com/lan-api/meter/meter-elec-export-day
[meter-elec-export-month]: https://docs.net2grid.com/lan-api/meter/meter-elec-export-month
[meter-elec-export-year]: https://docs.net2grid.com/lan-api/meter/meter-elec-export-year
[meter-elec-import-day]: https://docs.net2grid.com/lan-api/meter/meter-elec-import-day
[meter-elec-import-month]: https://docs.net2grid.com/lan-api/meter/meter-elec-import-month
[meter-elec-import-year]: https://docs.net2grid.com/lan-api/meter/meter-elec-import-year
[meter-elec-phase]: https://docs.net2grid.com/lan-api/meter/meter-elec-phase
[meter-elec-power-day]: https://docs.net2grid.com/lan-api/meter/meter-elec-power-day
[meter-elec-power-hour]: https://docs.net2grid.com/lan-api/meter/meter-elec-power-hour
[meter-info]: https://docs.net2grid.com/lan-api/meter/meter-info
[meter-now]: https://docs.net2grid.com/lan-api/meter/meter-now
[wlan-info]: https://docs.net2grid.com/lan-api/wlan/wlan-info
[wlan-join]: https://docs.net2grid.com/lan-api/wlan/wlan-join
[wlan-leave]: https://docs.net2grid.com/lan-api/wlan/wlan-leave
[wlan-ping]: https://docs.net2grid.com/lan-api/wlan/wlan-ping
[wlan-scan]: https://docs.net2grid.com/lan-api/wlan/wlan-scan
[wlan-wps]: https://docs.net2grid.com/lan-api/wlan/wlan-wps
[sample-info]: ../tests/fixtures/sbwf4612/3.5.1/info.json
[sample-meter-now]: ../tests/fixtures/sbwf4612/3.5.1/meter-now.json
[sample-meter-info]: ../tests/fixtures/sbwf4612/3.5.1/meter-info.json
[sample-meter-elec-phase]: ../tests/fixtures/sbwf4612/3.5.1/meter-elec-phase.json
