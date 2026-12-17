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

### CLI verification

On 2026-12-17, the installed CLI wheel on macOS with Python 3.14.10 read one SBWF4612 running firmware 3.5.1, hardware 1, in client mode. The checks used an explicit host and JSON output. Only the observations below are retained. The discovery result is from the earlier macOS test on the same unit.

| Commands | Evidence | Observed behavior and limits |
| --- | --- | --- |
| `info`, `validate`, `meter` | Live and fixtures | Model and firmware matched. Validation and meter output included signed power in W and import and export in kWh. SBWF3102 firmware 1.6.16 has fixture coverage only. |
| `meter info`, `phases` | Live and fixtures | Electricity reported OK, gas was absent and only L1 was present. |
| `live --phases --count 2` | Live and mocks | Both cycles reported three current aggregate values and L1 power, current and voltage. Tests simulate stale samples, missing values, cancellation and retry delays. |
| `wifi status` | Live and fixture | Client mode with the expected status fields. No key in the CLI output. |
| `discover` | Live and mocks | Terminal and JSON discovery found the address on the same LAN. Address changes and ambiguous identities were simulated. |
| `setup`, `setup --check`, `--json setup` | [Simulation only](#offline-setup-verification) | No physical AP onboarding, DHCP, AP discovery or provider authorization test. |
| `wifi scan`, `wifi connect`, `wifi disconnect`, `wifi wps` | Mocks only | No physical scan, network change, pairing, access point recovery or reconnection test. |
| `diagnose`, `reboot` | Mocks only | No physical internet test or reboot. Firmware-specific ping text and reboot timing remain unknown. |

No physical CLI tests were performed on SBWF3102 or SBWF4602. The example scripts were tested with sanitized responses for SBWF3102 and SBWF4612. The [test workflow](../.github/workflows/tests.yaml) installs the wheel in separate base and CLI environments on Python 3.13, 3.14 and 3.15. It checks dependency isolation, example and command help, JSON output and exit codes without a bridge.

For another unit, start with the [read commands](../README.md#read-a-selected-bridge). Record the model, firmware, hardware revision, platform and command outcomes. Omit addresses, service names, IDs, serials, network names and raw payloads. Test disruptive operations only with separate authorization and a way to [recover access](../README.md#recover-access).

### Offline setup verification

The [installed-wheel test](../tests/test_setup_offline.py) runs the CLI entry point outside the checkout with Python's isolated mode and only the CLI dependencies. It supplies terminal input, simulates password entry, adapter and gateway data, mDNS and HTTP responses, and blocks outbound socket connections and DNS lookup. The real prompts, device response decoder and verification logic run together. The simulated bridge uses sanitized SBWF4612 3.5.1 identity and meter fixtures. Its AP behavior is synthetic.

| Simulated scenario | Expected result | Exit |
| --- | --- | --- |
| No mDNS on either network | Use the AP gateway, then a different address entered manually. Confirm the same identity, client mode and SSID before reading the meter. | 0 |
| User declines the target | Stop before password entry or join. | 130 |
| Bridge rejects the request | Report rejection without echoing the response. | 8 |
| Acknowledgement lost and verification skipped | Leave the connection unverified. | 1 |
| Bridge back in AP mode | Explain recovery without repeating the join. | 1 |

Each scenario checks that the output omits the generated Wi-Fi password, AP key and original ID. The test allows one scan and at most one join. [Wizard tests](../tests/test_setup_wizard.py) also cover authentication, changed identities, ambiguous discovery, hidden networks and a verified connection without meter access.

The earlier macOS client-mode checks above remain the only hardware evidence. No physical AP test was performed for this workflow on any model or OS. See [first setup](../README.md#set-up-a-new-smartbridge) and [recovery](../README.md#recover-access) for user instructions.

### Authentication evidence

No physical unit returned HTTP 401 during this verification. The local HTTP tests simulate the [documented authentication response](https://docs.net2grid.com/integration-guide/lan-api) without changing device settings. They cover [validation stopping at either required read](../tests/test_validation.py), [access changing after successful reads](../tests/test_exceptions.py) and [meter and phase requests](../tests/test_meter.py). A generic 403 remains an API error.

The [SBWF4602](https://release-notes.net2grid.com/announcements/sbwf4602-release-notes-v2-30-3) and [SBWF4612](https://release-notes.net2grid.com/announcements/sbwf4612-release-notes-v2-30-3) v2.30.3 notes describe meter-dependent phase data including a total. The schema lists L1–L3. Verify the model and firmware of each additional unit before extending the matrix.

## First setup via the SmartBridge access point

The [AP research](https://github.com/klaasnicolaas/python-gridnet/issues/1475) informed the read-only `gridnet setup --check` and the interactive `gridnet setup` wizard. The [LAN guide](https://docs.net2grid.com/integration-guide/lan-api) includes the bridge's own access point (AP) as a way to reach the API. It gives no universal AP address or exemption from authentication. A complete join using GridNet depends on the device allowing the protected operation without a token.

### Recognize the setup state

The [onboarding guide](https://docs.net2grid.com/integration-guide/device-and-onboarding) covers **SBWF4602 and SBWF4612**. These are documented behaviors, not observations on a new unit.

| Situation | Expected behavior |
| --- | --- |
| First boot without saved credentials | The AP is active and the LED flashes quickly (0.3 s). The bridge waits for credentials. A failed join leaves the AP available. |
| Boot with saved credentials | The bridge tries the saved network first. If that fails, the same fast blink and AP can appear while it retries every minute. |
| Connection lost after joining | The bridge attempts to reconnect ten times before falling back to AP mode. |
| Slow blink (1 s) or steady light | A slow blink indicates a pending Wi-Fi or platform connection. A steady light indicates platform connectivity. Neither proves permission to configure Wi-Fi. |

The [SBWF4612 3.5.1 firmware notes](https://release-notes.net2grid.com/announcements/net2grid-energyai-firmware-release-notes-sbwf4612) also describe an automatic restart after six hours without a connection despite valid saved credentials. For **SBWF3102 1.6.16**, the available fixtures establish neither LED behavior nor AP support.

A fast blink cannot distinguish first setup from recovery. The wizard rechecks identity and mode before submitting credentials because the bridge may have rejoined its saved network. If already in client mode, setup stops and suggests the existing [Wi-Fi workflow](../README.md#wi-fi).

### Locate the bridge without guessing its address

1. Have the user join the AP using the model's instructions. Leave IPv4 configuration automatic. Check whether the selected Wi-Fi interface receives a DHCP lease and subnet. Its assigned address belongs to the computer. A lease, subnet and gateway on this AP remain unverified.
2. If present, consider the on-link router from that interface's lease as a candidate. [DHCP router and server identifier options](https://www.rfc-editor.org/rfc/rfc2132.html#section-3.5) have different roles. Neither identifies a SmartBridge. Ignore default routes belonging to Ethernet, VPNs and other adapters.
3. Allow a bounded [mDNS lookup](#finding-a-smartbridge-on-the-lan) on that interface. Only client mode has produced a verified advertisement. An empty result in AP mode is inconclusive.
4. If there is no unique candidate, ask for the address supplied by the provider or device instructions. An explicit host bypasses discovery. If there is no usable local route, stop and check AP association and IPv4 configuration. Do not invent a subnet, sweep addresses or reuse the home LAN address.
5. Check NET2GRID identity and current WLAN mode before offering setup. Require explicit selection on ambiguity. A gateway, SSID, service name or HTTP response alone is insufficient. The API does not enumerate mode strings. Treat an unknown mode as unverified.

### Access requirements and fallback

The Gen2 User LAN API 0.0.3 specifies the following access rules. **All four routes remain untested on a physical AP.** The client-mode observations are from one SBWF4612 running 3.5.1.

| Route | Documented access | Client-mode evidence |
| --- | --- | --- |
| GET [`/info`][info] | Public | HTTP 200 without a token |
| GET [`/wlan/info`][wlan-info] | Public | HTTP 200, mode `Client`. AP fields may also be present. |
| POST [`/wlan/scan`][wlan-scan] | Protected | Mock only |
| POST [`/wlan/join`][wlan-join] | Protected | Mock only |

GridNet has no LAN token support. Neither a public read nor a successful scan establishes join permission. On 401, stop and direct the user to the provider's setup process. A 403 does not identify the cause. If only scanning is unsupported, manual SSID entry can replace network selection where join is supported. If joining is unsupported, use provider setup. A 503 may be temporary. Never test access by sending dummy credentials or automatically repeating a join.

A 200 from join acknowledges an attempt. Follow [recovery guidance](../README.md#recover-access) and verify the original identity, client mode and exact target SSID. A lost response leaves the outcome unknown.

### Remaining hardware evidence

Use a separately authorized, recoverable test unit. Keep a working bridge connected. Record the model, firmware, OS, first-boot or recovery state, LED pattern, lease and router presence, mDNS availability, whether each candidate matches the bridge, mode and HTTP statuses. Keep network names, addresses, identifiers, keys and raw responses private. Test the two reads first. A scan and a real join require separate permission. Record the join acknowledgement and subsequent verification separately.

## Finding a SmartBridge on the LAN

The [discovery research](https://github.com/klaasnicolaas/python-gridnet/issues/1458) identified DNS-SD over mDNS as a way to find an SBWF4612 in client mode. GridNet implements this in [`gridnet discover`](../README.md#find-a-smartbridge). Use `--host` to select a bridge explicitly.

### Evidence

| Source or test | Finding | Limit |
| --- | --- | --- |
| [NET2GRID LAN guide](https://docs.net2grid.com/integration-guide/lan-api), [identity](https://docs.net2grid.com/lan-api/general/info) and [Wi-Fi status](https://docs.net2grid.com/lan-api/wlan/wlan-info) | The guide describes local HTTP access by address and a cloud management API for obtaining that address. | These pages give no mDNS service name or SSDP search target. Cloud credentials are outside GridNet's scope. |
| Home Assistant Pure Energie [manifest](https://github.com/home-assistant/core/blob/95a79104144c03c3d6164374954d0e00337272d0/homeassistant/components/pure_energie/manifest.json) and [config flow](https://github.com/home-assistant/core/blob/95a79104144c03c3d6164374954d0e00337272d0/homeassistant/components/pure_energie/config_flow.py) | Matches `smartbridge*` on `_http._tcp.local.`, reads identity and uses `n2g_id` to update a known host. | The name is a candidate filter. Other devices can advertise the same prefix. |
| macOS Bonjour, SBWF4612 firmware 3.5.1, hardware 1, WLAN mode `Client` | An eight-second HTTP service browse found one matching instance. Its SRV record pointed to a local hostname on port 80. The IPv4 address matched the authorized device. Two `device()` reads returned the same ID. | Same network and address throughout. No evidence yet for other firmware, SBWF3102, SBWF4602, IPv6 or AP mode. |
| Independent Python 3.14.5 check using [zeroconf 0.154.1](https://pypi.org/project/zeroconf/0.154.1/) | Browsed the default interface for six seconds, filtered the same prefix case-insensitively and resolved one IPv4 endpoint. Compared the address and port with the known device only after resolution. | One macOS host. The observation windows are test parameters, not latency guarantees. |
| Passive SSDP on the same interface | No IPv4 multicast NOTIFY from the known device in 60 seconds. | No active search was sent. A short silent window cannot rule out SSDP. Defer it pending positive evidence. |

The checks used no subnet sweep, requests to unknown HTTP hosts, network changes or reboots. Service names, addresses, identifiers and network credentials are omitted.

### Selection and reconnection

Discovery treats service names as hints. It restricts candidates to directly connected private IPv4 networks and port 80. The identity request uses no credentials and follows no redirects. A verified identity does not authenticate a device over HTTP or establish access to measurements.

The operator selects a host. Before a Wi-Fi join, the CLI reads the device ID and rechecks it after confirmation. After the join request, it checks the original address first. At the operator's request it can run a fresh discovery or check a manually entered address. Only a unique verified discovery match can suggest an address. The final check reads identity again and requires client mode and the requested SSID. See [recovery steps](../README.md#recover-access) if the bridge moves to another network or [mDNS](https://www.rfc-editor.org/rfc/rfc6762) cannot cross a network boundary.

### Implementation trade-offs and follow-up tests

GridNet uses [python-zeroconf's async browser](https://python-zeroconf.readthedocs.io/en/latest/api.html) for [DNS-SD](https://www.rfc-editor.org/rfc/rfc6763) across platforms. The tested version requires Python 3.11+ and adds `ifaddr`. The base install excludes discovery dependencies. The CLI loads them only for discovery.

The [discovery tests](../tests/test_discovery.py) cover filtering, duplicate identities, address changes, deadlines and cancellation. Physical discovery on Linux and Windows remains untested. Confirm AP behavior and a real IP change only in a separately authorized, recoverable setup.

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
