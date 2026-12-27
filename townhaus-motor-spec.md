# Townhaus Motor — Vehicle Telemetry & Connected Car Platform

**Version:** 0.1 · Draft engineering specification

**Date:** 2026-12-23

**Status:** Discovery and prototype

## 1. Overview

Build a local-first, self-hosted connected vehicle platform for the family's BMW wagon, replacing some of the functionality lost when the original BMW ConnectedDrive 3G service was retired, and adding detailed trip history and vehicle telemetry.

The experience should resemble an endurance activity recorder: automatically capture the entire drive, combine location with vehicle sensor data, preserve it locally, and synchronize it to the Townhaus homelab for visualization and analysis. No phone, manual start button, subscription, or internet connection should be required to record a trip.

A later workstream will investigate the existing aftermarket display and original BMW telematics integration. The initial product is strictly read-only.

## 2. Goals and non-goals

### Goals

- Automatic recording of every drive, including drives by other family members.
- Complete GPS tracks, synchronized vehicle telemetry, and last-known parking location.
- Long-term mileage, fuel consumption, battery health, and maintenance history.
- Local persistent storage and reliable offline synchronization.
- Home Assistant visibility and alerts.
- A mobile-friendly dashboard accessible from iPhone.
- No additional parked battery drain from the recorder when powered only by a switched accessory outlet.
- Minimal new hardware; reuse the existing Pi, OBD adapter, and vehicle equipment.
- Document vehicle-specific capabilities and the feasibility of future ConnectedDrive-style features.

### Non-goals for MVP

- Real-time tracking away from home.
- Remote locking, unlocking, starting, window actuation, ventilation, or other vehicle controls.
- ECU coding, firmware updates, clearing diagnostic codes, or automated diagnostic writes.
- Modification of the infotainment firmware.
- Replacement of BMW safety, anti-theft, emergency-call, or immobilizer systems.
- Dependence on cloud services or a phone for recording.

## 3. Existing equipment

| Item | Current status |
| --- | --- |
| BMW wagon | 2015 BMW 3 Series xDrive Touring (user describes it as 325xi); F31 platform presumed. Verify exact market, engine, and model designation using VIN/build information before selecting BMW-specific diagnostics. Do not publish VIN. |
| OBD interface | Vgate vLinker BM Plus Bluetooth/BLE adapter; used with BimmerCode and BimmerLink. Confirm usable Bluetooth transport, sleep behavior and diagnostic support. |
| Diagnostic applications | BimmerCode for configuration; BimmerLink for sensor readings, diagnostics and logging. |
| Edge computer | Original Raspberry Pi Zero W (not Zero 2 W), 1 GHz ARMv6, 512 MB RAM, Wi-Fi and Bluetooth. |
| Infotainment | BimmerDirect 10.25-inch Basic Model CarPlay/Android Auto replacement display, purchased June 2024. Exact hardware and firmware revision unknown. |
| Legacy telematics | BMW ConnectedDrive previously available; service reportedly ceased following 3G retirement. Original telematics module and exact legacy features need verification. |
| Homelab | Townhaus: Docker/Linux services, Home Assistant, MQTT, PostgreSQL/PostGIS capability, UniFi Wi-Fi, Tailscale. |
| Fabrication | Bambu Lab P2S; custom enclosure possible. |

## 4. Architecture

```mermaid
flowchart TD
  CAR["BMW ECUs · OBD-II"] --> OBD["vLinker BM Plus"]
  OBD -->|BLE or Bluetooth Classic| EDGE["Pi Zero W · Python recorder"]
  GPS["GNSS receiver · UART"] --> EDGE
  PWR["BMW switched 12V socket · regulated 5V USB"] --> EDGE
  EDGE --> DB["Local SQLite · durable upload queue"]
  DB -->|Authenticated HTTPS batch sync| API["Townhaus telemetry API"]
  API --> PG["PostgreSQL + PostGIS"]
  PG --> WEB["Townhaus Motor · trip dashboard"]
  API --> MQTT["MQTT · Home Assistant"]
  WEB --> PHONE["iPhone / web client"]
```

The recorder remains functional with the server offline. The Pi is the only mandatory vehicle-side processor for the MVP. Keep hardware and data interfaces abstract so an ESP32, Android device, or compatible infotainment host could replace it later.

## 5. Hardware plan

| Component | Selection / requirement | Rough incremental budget (USD) |
| --- | --- | ---: |
| Pi | Existing original Zero W | 0 |
| OBD | Existing vLinker BM Plus | 0 |
| GNSS | Prefer modern u-blox M10-class receiver with UART and suitable antenna; exact module to validate | 20–35 |
| Car power | Reputable 12V socket adapter, regulated 5V, at least 2.4 A on one USB port | 10–20 |
| Cable | Short, good-quality micro-USB power cable | 0–8 |
| Storage | High-endurance microSD | 10–15 |
| Enclosure | Heat-tolerant ASA, secure mount, strain relief and ventilation | 2–5 |
| **Total** | **No UPS or hardwiring initially** | **42–83** |

Budget is indicative, not a verified shopping quote.

Candidate receiver: [DIYmalls GPS receiver (Amazon ASIN B0BTM5N5GS)](https://www.amazon.com/dp/B0BTM5N5GS). Verify actual GNSS chipset, NMEA/UBX support, supply voltage, UART logic levels, pinout, antenna and temperature range before purchasing or wiring. Its advertised compass is unnecessary for basic route recording.

### GPS wiring concept

| Pi Zero W | GNSS receiver |
| --- | --- |
| Ground | GND |
| GPIO15 / physical pin 10 (RX) | TX |
| GPIO14 / physical pin 8 (TX) | RX, if configuration is needed |
| Appropriate regulated supply | VCC, only after checking module specifications |

Pi GPIO is 3.3 V logic; do not connect 5 V serial signals directly. Confirm hardware UART availability alongside Bluetooth on the Zero W; its UART assignment and mini-UART configuration may need adjustment. Prefer a USB GNSS receiver if UART/Bluetooth coexistence or serial timing proves troublesome. An exposed antenna near the windshield is preferable to placing GNSS inside a metal-shielded cargo cavity.

Secure electronics away from pedals, airbags, seat mechanisms and driver sightlines. Confirm realistic vehicle-interior temperature limits.

## 6. Power lifecycle (primary engineering risk)

### Phase 1: stock accessory power

Use the rear cargo-area 12V socket if present and suitable, through the regulated USB adapter. Test front/rear sockets and existing USB ports for output stability and behavior before changing any coding.

BMW F-series power management includes switched accessory circuits and delayed shutdown; this does **not** establish that a specific socket or USB port has a guaranteed delay. The working hypothesis is that the socket remains powered long enough after ignition-off to finalize a drive. Measure it.

Record timing and power behavior during:
- Unlock, accessory mode, engine start and normal driving.
- Automatic engine start/stop, ignition off, door opening, locking, key away from vehicle and eventual sleep.
- Immediate restart, short errands, overnight parking and battery-saving behavior.
- Cranking and repeated power cycles.

Use a USB power indicator and safe voltage/current instrumentation. Check Pi undervoltage with `vcgencmd get_throttled` when supported; verify that the reading stays clear through cranking, GNSS acquisition and Wi-Fi transmission.

### Strategy

1. Pi starts automatically when outlet power appears.
2. A systemd service initializes GNSS and OBD independently, starts recording as soon as data is available.
3. Detect engine/ignition state conservatively; zero RPM alone is insufficient because of automatic start/stop.
4. Finalize the trip after confirmed end or recover an unfinished trip at next boot.
5. Attempt synchronization whenever trusted home Wi-Fi is available, including before the outlet shuts off.
6. Disconnect OBD promptly when parked; do not poll a sleeping car.
7. Perform graceful shutdown only if a reliable power-cycle or wake mechanism exists. A halted Pi will not reliably restart merely because ignition returns while the outlet remains powered.

Fallback: design for abrupt power loss from day one. Use a read-only root filesystem (e.g., overlayfs), a separate writable data filesystem, SQLite durable transactions and automatic recovery. This mitigates but does not eliminate storage corruption. Avoid prolonged post-shutdown upload attempts and never extend vehicle module wake time solely for uploading.

### Phase 2: optional power supervisor

Only add hardware if the stock power tests fail.

| Option | Trade-off |
| --- | --- |
| USB supercapacitor UPS | No hardwiring; can support short graceful shutdown. Must have power-fail signal, regulated 5V output, cutoff and automatic boot-on-return. Integrated boards may be disproportionately expensive. |
| Automotive power controller | Constant fused battery power plus protected ignition sense, timed shutdown, physical power cutoff, low-voltage protection. More reliable, but requires permanent installation. |
| ESP32-C3 supervisor | Custom low-power version of the controller; must have permanent power separate from the switched ignition signal. ESP32 cannot create energy after USB power disappears. |
| ESP32 as entire recorder | Low-power fast-boot alternative; more firmware development, no Linux filesystem to shut down. |

For any hardwired installation, use professionally appropriate automotive transient protection, fusing, regulator and low-voltage cutoff. Verify full-system parked current, not just the microcontroller datasheet. A 1 mA added standby draw consumes about 0.72 Ah per 30 days; the existing vLinker and vehicle have separate draw. Do not use a conventional consumer lithium UPS left permanently inside the car without a suitable operating/safety rating.

## 7. Edge software

- Raspberry Pi OS Lite 32-bit with verified ARMv6 support.
- Python (asyncio), minimal dependencies; avoid Docker on the original Zero W.
- BlueZ with BLE GATT via Bleak or Bluetooth Classic RFCOMM if confirmed; a transport abstraction with serialized command/response access.
- ELM-compatible read-only OBD protocol; python-OBD where feasible.
- gpsd or direct NMEA/UBX serial ingestion.
- SQLite transaction-backed storage and upload queue.
- systemd automatic startup, supervised restart and bounded logs.
- Optional SSH/Tailscale only if compatible with ARMv6 and justified; never expose the recorder directly to the public internet.

### Logical modules

```text
edge/
  obd/          # device discovery, protocol, capabilities, read-only whitelist
  gnss/         # fixes, quality, time, position, speed
  trip/         # lifecycle / stop-start handling / crash recovery
  storage/      # migrations, durable samples, outbox
  sync/         # authenticated resumable batch uploads
  health/       # power, uptime, disk, logging and diagnostics
  config/       # per-vehicle settings, safe rates
server/
  api/          # ingest, trip, query, export
  db/           # migrations, PostgreSQL / PostGIS
  integrations/ # Home Assistant / MQTT
web/
  dashboard/    # vehicle overview, trips, maps, analytics
```

### Trip state machine

```mermaid
stateDiagram-v2
  [*] --> Boot
  Boot --> Ready
  Ready --> Recording: evidence of drive
  Recording --> StopCandidate: ignition/activity change
  StopCandidate --> Recording: activity resumes
  StopCandidate --> Finalizing: confirmed drive end
  Finalizing --> Ready: save trip and release OBD
  Ready --> Shutdown: controlled power-off available
  Shutdown --> [*]
```

GPS and OBD should not block one another. Recover partial trips after sudden power loss. Mark unknown start/end times and missing data rather than inventing samples. Avoid duplicate drives on restart. Buffer non-fix data while waiting for satellite acquisition.

## 8. Telemetry requirements

### GPS and general trip data

- UTC timestamp, latitude, longitude, altitude, speed, course, fix status, reported accuracy and satellite count where available.
- Target 1 Hz GNSS while driving; record actual sample timestamps and quality.
- Start/end times, start/end parking locations, elapsed and moving time, distance (GPS-derived separately from odometer), max/average speed.
- OBD and GNSS readings may arrive at different times; preserve timestamps per observation, do not silently substitute stale data.
- Preserve GPS gaps and invalid fixes, including tunnels and garages. GPS course is useful only when moving.
- Use GNSS time or trusted network time to correct the Pi's clock where appropriate; preserve monotonic acquisition times and handle clock jumps (Pi Zero W has no battery-backed RTC by default).

### OBD read-only telemetry

| Metric | Source | Target cadence |
| --- | --- | --- |
| RPM | Standard OBD PID 0C | 1–2 Hz |
| Vehicle speed | Standard OBD PID 0D | 1–2 Hz |
| Coolant temperature | PID 05 | 0.2–1 Hz |
| Fuel level | PID 2F, if supported | 0.05–0.2 Hz |
| Engine load/throttle | PIDs 04/11, if supported | 0.5–1 Hz |
| Oil temperature | PID 5C, if supported | 0.2–1 Hz |
| Battery voltage | Adapter reading / supported ECU voltage | 0.1–0.5 Hz |
| Fuel rate | PID 5E, if supported, or carefully labeled estimate | 0.2–1 Hz |
| Odometer | Verify standard PID availability or BMW-specific read-only data | Trip boundaries |
| Diagnostic codes | Read-only standard/BMW-specific data where validated | On demand or infrequent |
| Service intervals | BMW-specific read-only data | Infrequent |

Rates are aspirational per metric, not guaranteed aggregate throughput. Limit total ECU requests and adapt to bus/device latency. Determine supported PIDs and valid units before enabling. Avoid raw CAN injection, unverified proprietary requests, clearing faults, coding, or actuator commands. Log unsupported data as null. Do not assume the OBD adapter exposes every BMW network or module.

## 9. Storage and synchronization

### Data model (conceptual)

| Entity | Fields |
| --- | --- |
| Vehicle | vehicle_id, local alias, model/platform, configuration |
| Device | device_id, firmware/software version, last_seen |
| Trip | trip_id UUID, vehicle_id, started_at, ended_at, status, distance_m, provenance, start/end location |
| GPS fix | trip_id, sequence, recorded_at, position, altitude_m, speed_mps, course_deg, fix quality |
| OBD sample | trip_id, sequence, recorded_at, metric, value, unit, source |
| Event | trip_id, time, type, detail (ignition evidence, gaps, faults, restart) |
| Sync batch | batch_id, range, checksum, acknowledgement state |

Example observation envelope:

```json
{
  "schema_version": 1,
  "device_id": "bmw-recorder-01",
  "trip_id": "example-uuid",
  "sequence": 42,
  "recorded_at": "2026-12-23T20:30:01Z",
  "type": "obd",
  "source": "standard_obd",
  "metric": "engine_rpm",
  "value": 1820,
  "unit": "rpm"
}
```

All example values are synthetic. GPS geometry will use WGS84/SRID 4326; store canonical SI values with display conversion for miles, mpg and Fahrenheit where needed. Keep raw observations separate from derived summaries and version the calculation method.

### Durability and sync

- SQLite WAL + `synchronous=FULL` (benchmark and confirm configuration on actual device); transaction batches small enough to bound data loss.
- Recover and label incomplete sessions; run integrity checks after unexpected power loss.
- Immutable trip IDs and per-observation deduplication keys.
- Persistent outbox, acknowledged server ingest, retry with backoff; keep unacknowledged data.
- Validate schema, batch size and checksum; support partial uploads/resume.
- Retention policy and disk-space thresholds; never silently overwrite unsynced trips.
- No dependency on cellular coverage or location services requiring an internet connection.
- Normal use: connect to trusted home Wi-Fi, synchronize over TLS (or through an authenticated private network), then retain a configurable local history.

Illustrative volume: 1 GPS/telemetry envelope per second at 200–400 bytes is 0.7–1.4 MB/hour before database overhead; per-metric rows and faster sampling will increase actual volume.

### Backend

Python/FastAPI or Starlette, Pydantic, SQLAlchemy, PostgreSQL/PostGIS. Run via the existing Docker-based homelab. Suggested endpoints:

- `POST /v1/ingest/batches` — idempotent device upload
- `GET /v1/trips` — paginated list
- `GET /v1/trips/{id}` — summary
- `GET /v1/trips/{id}/route` — GeoJSON
- `GET /v1/trips/{id}/telemetry` — bounded, optionally downsampled time series
- `GET /v1/vehicles/{id}/status` — last observed state, with timestamps
- `GET /v1/trips/{id}/export` — GPX or CSV

Authenticate each device independently, scope credentials to ingestion, and require user authentication for location history. Consider FIT export later; custom automotive data fields and interoperability would need validation.

## 10. User experience

### Vehicle overview
- Actual odometer when supported; otherwise separately labeled estimated/logged mileage.
- Fuel level/range, voltage, last update, last parked location and telemetry recorder health.
- Distinguish current vs last-observed data; no implication of live parked status without connectivity.

### Trip detail
- Mapbox GL JS route map with trip start/end and GPS gaps.
- Synchronized map cursor and charts; optional color encoding by speed, RPM, temperature or measured fuel economy.
- Trip distance, duration, stopped time and fuel consumed if available.
- GPX and CSV export.

### Analytics
- Weekly/monthly/yearly mileage and fuel use.
- Engine warm-up trends, resting/operating battery voltage, maintenance mileage, diagnostic history.
- Distinguish measured fuel use from estimates; only derive mpg when inputs support it.
- Responsive web UI; optional native SwiftUI iPhone client later.

### Home Assistant
Publish last-known status via MQTT or a dedicated API integration: vehicle tracker with stale-data timestamp, odometer, fuel, voltage, last trip, DTC changes, service reminders and sync health. Restrict location visibility to the family. No control entities in the MVP.

Consider Traccar if its data model and reporting meet requirements; a custom service may be preferable for high-resolution GPS/OBD correlation.

## 11. BMW coding and ConnectedDrive discovery

BimmerCode demonstrates that supported BMW ECU configuration parameters can be read and written through the adapter. That is a useful sign of diagnostic access, but **coding access is not proof that arbitrary runtime functions can be invoked**. Configuration, live telemetry, telematics services and actuator control have different protocols, authorization, module dependencies, and safety requirements.

- Identify vehicle platform and installed modules through authorized apps and vehicle documentation.
- In BimmerLink, inventory available live data (particularly odometer, ignition state, fuel and oil temperature) and compare with known readings. A sample CSV log is valuable.
- In BimmerCode, inspect available documented options and original backups. Do not change settings merely to see what happens. No verified USB or accessory-power timeout coding option has been established for this specific car.
- Determine actual accessory delay experimentally; avoid extending unrelated module wake durations.
- Identify the original telematics unit, supported carrier bands, antenna, hardware/software compatibility, and official BMW retrofit/service options.
- Determine which historical ConnectedDrive functions were truly provided on this exact vehicle. Remote engine start, ventilation, locking and windows must not be assumed available solely from the owner's recollection.
- Explore compatible LTE hardware and official supported interfaces where feasible.

Future parked status: an independent low-power network gateway would be needed for continuous remote access if the recorder switches off. Real-time remote vehicle status and control are separate projects. Any future approved control work requires documented supported interfaces, security review, explicit manual authorization, appropriate professional automotive validation and safety interlocks; never bypass immobilizer, anti-theft, safety or emergency-call systems. Do not implement remote actuation in this specification.

## 12. Infotainment research track

The BimmerDirect Basic display may be an embedded Linux device, but the installed 2024 revision has not been verified. It is not the BimmerTech MMI Prime/Pro unit initially discussed. Do not assume shell access, HDMI input, CAN exposure, or that it can run arbitrary applications.

### First on-car session (non-invasive)

- Photograph the native settings, system information, firmware/MCU versions, hardware model, and available connectivity options, redacting identifiers/credentials.
- Record normal boot time, power-off behavior, and availability of any USB output.
- Look for vendor-supported firmware/recovery documentation and the exact hardware revision.
- Inventory existing functions (CarPlay, audio, touch, iDrive, backup camera) to preserve them.

### Follow-up investigation

- Identify the OEM platform and vendor-supported extension or diagnostic interfaces.
- If an exact official firmware package is available, analyze a copy offline to identify architecture, filesystem, and UI runtime; do not flash it as part of discovery.
- Assess whether an authorized, supported connection can display read-only data from the Pi. Use the factory interface unchanged if no safe integration exists.
- Avoid opening the installed unit, changing factory settings, flashing, or modifying its vehicle interface until a separate recovery and risk assessment exists.
- The preferred architecture is still standalone Pi recording; consider running a collector on the display only if independently validated for reliable lifecycle, storage, isolation, and recovery.

CarPlay does not generally provide a mechanism to render arbitrary custom telemetry apps; a parked phone/web dashboard is the simplest alternative. Do not present distracting charts on the driver display while driving.

## 13. Security and privacy

- Read-only allowlist, intentionally bounded polling and no externally reachable vehicle command API.
- Untrusted BLE or network responses must be parsed, size-limited and validated.
- Restrict access to OBD and imports; verify adapter pairing/connectivity and sleep after collection.
- Store per-device secrets outside the repository, rotate/revoke as needed.
- Authenticated encrypted transport; private dashboard access over trusted LAN/VPN.
- Treat routes and parking coordinates as sensitive personal data; no public sharing by default.
- Back up server data, define retention/deletion, and obtain family drivers' consent.
- Never log private credentials, full VIN or unnecessary personal identifiers.

## 14. Delivery roadmap and exit criteria

| Phase | Deliverable | Exit criteria |
| --- | --- | --- |
| 0 — Discovery | Hardware, socket timing, display info, BimmerLink sensor inventory | Verify car/module identity, vLinker transport, power stability and outlet behavior; document unknowns |
| 1 — OBD proof | Pi OS Lite, read-only OBD command client, diagnostics log | Read supported RPM/speed consistently, disconnect cleanly, no parked ECU wake issues |
| 2 — GNSS / recorder | Time-synchronized GPS and OBD SQLite logs | Valid route, quality metadata, automatic start and recovery; no manual record step |
| 3 — Power reliability | Auto-boot, shutdown/power-loss handling | Repeated cold starts, short-trip restarts and abrupt-loss tests without unrecoverable data loss |
| 4 — Homelab | Ingest API, PostGIS schema, Wi-Fi sync | Offline recording, repeated batch retries without duplicates, accurate timestamped status |
| 5 — UX | Web overview, route/telemetry charts, Home Assistant | Compare mileage and trip data against independent reference; reliable last-known status |
| 6 — Field trial | Normal family driving for at least two weeks | Capture target, battery and reliability reviewed; decide if additional hardware needed |
| 7 — Research | Display / LTE / legacy telematics feasibility | Document safe options, costs and separate go/no-go; no vehicle control implementation |

### Suggested reliability targets (validate during field trial)
- At least 99% automatic trip capture as a design target, not a promise.
- No manual steps after initial setup.
- Capture first useful GPS/OBD samples promptly; measure cold boot and first fix separately. Report any lost start-of-trip coverage.
- No known duplicate upload records or silent data corruption under fault tests.
- Bound abrupt-loss data exposure to a few seconds where feasible; validate with repeated controlled power interruption.
- No added parked draw from the switched-power recorder after outlet cutoff; verify the adapter sleeps separately.
- Acceptable Pi/GNSS power stability and thermal performance in actual mounting location.

## 15. Open decisions

- Exact BMW model, engine, market, module set and factory telematics hardware.
- vLinker BLE GATT vs Bluetooth Classic transport on the Pi and firmware/version behavior.
- Actual USB/12V socket power timing, current and transient performance.
- GNSS model, pinout and antenna placement.
- Whether the original Pi's boot time misses short trips; consider an ESP32 or Zero 2 W only if tests justify it.
- Actual supported BMW odometer, ignition, fuel and service data; distinguish stop/start from true ignition-off.
- Need for power supervisor or supercapacitor UPS after field testing.
- Installed display architecture, recovery options and supported integration.
- Whether to add cellular for live tracking; cost and ability to avoid battery drain.
- Dashboard implementation choices and retention defaults.

## 16. Reference links

These are starting points from the design discussion, not evidence that the exact installed hardware supports all proposed features.

- [BimmerLink](https://bimmerlink.app/)
- [BimmerCode](https://bimmercode.app/)
- [BimmerCode F30/F31 family coding options](https://bimmercode.app/vehicles/bmw/3-series-m3/f30/)
- [Raspberry Pi Zero W documentation](https://www.raspberrypi.com/products/raspberry-pi-zero-w/)
- [GPS receiver candidate](https://www.amazon.com/dp/B0BTM5N5GS)
- [python-OBD](https://github.com/brendan-w/python-OBD)
- [Bleak](https://github.com/hbldh/bleak)
- [EdiabasLib](https://github.com/uholeschak/ediabaslib)
- [gpsd](https://gpsd.gitlab.io/gpsd/)
- [Traccar](https://www.traccar.org/)
- [PostGIS](https://postgis.net/)
- [Home Assistant MQTT](https://www.home-assistant.io/integrations/mqtt/)

## 17. Immediate next steps

- [ ] Capture BimmerDirect system information photos in the car.
- [ ] Inventory BimmerLink sensor values and export a sample log if available.
- [ ] Inspect documented BimmerCode settings without changing them; retain existing backups.
- [ ] Test cargo socket with a USB adapter/indicator through lock, sleep and restart.
- [ ] Boot existing Pi from known-good USB power; prove Bluetooth OBD read-only collection.
- [ ] Confirm GNSS electrical specifications; order receiver if suitable.
- [x] Create a Git repository for the collector/backend and add this specification.
- [ ] Prototype automated offline trip logging before investing in permanent power/cellular hardware.
