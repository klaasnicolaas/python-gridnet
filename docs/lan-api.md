# SmartBridge LAN capabilities

For [#1440](https://github.com/klaasnicolaas/python-gridnet/issues/1440), keep the two existing reads mandatory for validation and add two optional reads in [#1444](https://github.com/klaasnicolaas/python-gridnet/issues/1444). Start with meter status to diagnose missing data, then add phase measurements. Read each independently on demand. Leave history for a separate change once the time windows and missing samples are understood.

Sources checked 2026-12-16: [NET2GRID LAN guide](https://docs.net2grid.com/integration-guide/lan-api) and Gen2 User LAN API OpenAPI 0.0.3 (linked per operation below). The guide describes protected meter calls. The client in this phase sends no token and only supports meters accessible that way.

## Validation and live measurements

All four GET requests returned HTTP 200 JSON without credentials on one SBWF4612, firmware 3.5.1, hardware 1. The examples preserve the response shape, units, zero and relative timing. Device ID, batch, meter serial, absolute timestamps and selected readings have been replaced.

| GET path | Decision | SBWF4612 response | Example |
| --- | --- | --- | --- |
| [/info][info] | Required for identity | `id`, `mf`, `model`, `fw`, integer `hw` and `batch`. No timestamp. | [Identity][sample-info] |
| [/meter/now][meter-now] | Required for measurement access | `status: ok`, `elec.power.now` (W), `elec.import.now` and `elec.export.now` (Wh). Export was zero. | [Readings][sample-meter-now] |
| [/meter/info][meter-info] | Optional, first priority | `elec.status`, `elec.meter_serial` and top-level `time`. No `gas` despite the schema marking it required. | [Meter status][sample-meter-info] |
| [/meter/elec/phase][meter-elec-phase] | Optional, second priority | `status: ok` and only `L1`, with `power` (W), `current` (mA) and `voltage` (V). No total. | [Phase][sample-meter-elec-phase] |

Each live electrical reading has its own integer `value`, string `unit` and integer `time` consistent with Unix seconds. Keep the reported unit and timestamp. The phase and aggregate samples were a second apart. Allow missing phases and individual quantities. A missing reading is unknown, while zero and signed power are valid.

### Model evidence

- **SBWF3102 1.6.16, hardware 1** — existing [identity](../tests/fixtures/device.json) and [readings](../tests/fixtures/smartbridge.json) fixtures. Same identity fields and live electrical structure as the tested 4612. The 3102 additionally has power min/max (including negative power) and an empty gas object. Neither appeared on the 4612. Both devices include `batch`, which [Device.from_dict](../src/gridnet/models.py) requires but the vendor schema omits. Keep the public field and account for its possible absence during validation. No evidence here for optional reads on the 3102.
- **SBWF4602 and SBWF4612** — the [4602](https://release-notes.net2grid.com/announcements/sbwf4602-release-notes-v2-30-3) and [4612](https://release-notes.net2grid.com/announcements/sbwf4612-release-notes-v2-30-3) v2.30.3 notes describe meter-dependent phase data including a total. The schema lists L1–L3. Only the 4612 above was tested. Verify the next unit's actual model and firmware via `/info` before extending coverage. Gas and multi-phase samples remain open.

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
- A missing required route prevents validation. Optional reads never gate validation. Surface authentication errors even for explicitly requested optional reads. These are handling decisions for [#1442](https://github.com/klaasnicolaas/python-gridnet/issues/1442) and [#1443](https://github.com/klaasnicolaas/python-gridnet/issues/1443). No 401 or 503 was observed on the tested unit.

## Excluded operations (documentation only)

| Method and path | Effect | Documented access and responses |
| --- | --- | --- |
| GET [/wlan/info][wlan-info] | Reads connection state and potentially sensitive network credentials | Public, 200 or 503 |
| POST [/wlan/ping][wlan-ping] | Internet connectivity test | Public, 200 or 503 |
| POST [/wlan/scan][wlan-scan] | Active scan returning nearby networks | Protected, 200, 401 or 503 |
| POST [/wlan/join][wlan-join], [/wlan/leave][wlan-leave], [/wlan/wps][wlan-wps] | Change network connection or enable pairing | Protected, 200, 401 or 503. Join also lists 400 for invalid input. |
| POST [/reset][reset] | Reboots the bridge | Protected, 200 or 401 |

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
