# Research Report: GridFlow — Distributed Energy Resource Management Platform

---

## 1. Existing-Environment Analysis

**Covered domains and their environments:**

| Domain | Environments | Depth |
|--------|-------------|-------|
| **Travel** | 9 (FlightHub, HotelBooking, RailConnect, TrainBooking, CarRental, CarRentalLegacy, ActivityBooking, CorporateTravelBooking, TravelGuard) | **Very deep** — covers flights, hotels, rail, car rental, activities, insurance, corporate travel with multiple overlapping variants |
| **Finance** | 6 (PaymentGate, PaymentGateway, PaymentHub, PaymentProcessing, SubManager, SubscriptionManagement) | **Very deep** — Stripe Payments (4 variants) + Stripe Billing (2 variants) |
| **Resource/Cloud** | 5 (BucketManager, CloudFrontCDN, CloudInfraManager, CloudInfrastructure, CloudVM) | **Deep** — S3, CloudFront, EC2, VPC, EBS, snapshots, regions |
| **Health** | 1 (HealthBridge — FHIR R4 EHR) | Moderate |
| **Social Media** | 1 (SocialConnect — X/Twitter API v2) | Moderate |
| **Security** | 1 (IAManager — AWS IAM) | Deep |
| **IP/DNS** | 1 (DnsManager — Route 53) | Deep |
| **Code** | 1 (DevPlatform — GitHub) | Deep |
| **Film** | 1 (CinemaPro — Movie theater booking) | Deep |

**Domains with zero coverage:** `academic`, `agriculture`, `business`, **`energy`**, `environment`, `gaming`, `legal`

**Gap identified:** The **energy** domain has zero environments despite having rich, well-documented real-world APIs, complex state machines (battery charge/discharge cycles, demand response events), cross-entity dependencies (sites, assets, tariffs, programs, meters), and realistic constraints (capacity limits, ramp rates, grid interconnection rules, time-of-use pricing). This is the clearest gap.

---

## 2. Proposed Research Directions

### Direction A: Energy — GridFlow (Distributed Energy Resource Management Platform)
Model a Virtual Power Plant / DER management system inspired by Amps AI (unified DER REST API), OpenADR 3.0 (demand response standard), OpenEMS (open-source energy management), and Huawei SmartPVMS / SolarEdge monitoring APIs. Agents manage customer sites with solar, battery, EV charger, and HVAC assets; enroll in demand response programs; dispatch batteries against time-of-use tariffs; and report on energy production/consumption.

**Why commit:** The energy domain has zero coverage, real-world APIs are well-structured and documented, and the domain offers natural complexity: resource lifecycle states, asynchronous dispatching, tariff-based optimization, grid interconnection constraints, and regulatory compliance rules. This direction stands alone as the most promising.

### Direction B: Legal — ContractCLM (Contract Lifecycle Management)
Model a contract management platform (DocuSign CLM/Icertis). Manage contracts, clauses, templates, amendments, signatures, and obligations. Rich approval workflows and versioning. Well-documented but less complex tool-wise than energy.

### Direction C: Gaming — GameHub (Game Platform)
Model a game distribution platform (Steam/Epic). Games, achievements, leaderboards, inventory, store, matchmaking. Interesting but less "real-world API complexity" than energy.

**COMMITTED DIRECTION: GridFlow (Energy Domain)**

---

## 3. Overview

**GridFlow** is a Distributed Energy Resource Management (DERM) platform that allows energy operators (utilities, aggregators, VPP operators) to manage customer sites with distributed energy resources, enroll in demand response programs, dispatch battery storage, and monitor energy production/consumption. The platform is inspired by the Amps AI unified DER API, the OpenADR 3.0 demand response standard, the OpenEMS open-source energy management system, and real-world solar/battery APIs from Huawei, SolarEdge, and SolaX.

**Core resources:**
- **Site** — A customer location (home or business) containing energy assets and a grid connection point
- **EnergyAsset** — A physical DER device (Battery, SolarInverter, EVCharger, SmartThermostat) with type-specific state and capabilities
- **Meter** — Measures net energy flow at a site (import/export in kWh)
- **Tariff** — A rate plan defining time-of-use pricing periods and demand charges
- **DemandResponseProgram** — A utility program that sites can enroll in to receive DR events
- **DREvent** — A specific demand reduction event with start/end times and a load reduction target
- **DispatchSchedule** — A schedule of battery charge/discharge commands with time slots
- **MeterReading** — Interval energy consumption/production data from a meter

**Relationships:** A Site has multiple EnergyAssets and one Meter. Sites can enroll in multiple DRPrograms. DRPrograms can have multiple DREvents. Battery assets can have DispatchSchedules. A Tariff applies to a Site and defines pricing periods.

---

## 4. Research Findings

### 4.1 Amps AI (Unified DER REST API)
Amps provides a single REST contract across five device types: batteries, EV chargers, HVAC, solar inverters, and vehicles. Key patterns:
- **Pull operations**: `GET /{type}/{deviceId}` returns device state with capabilities, commands map, and typed Quantity envelopes (value + unit).
- **Push operations**: `POST /{type}/{deviceId}/actions` sends commands with mode-keyed parameters (`charge`, `discharge`, `idle` for batteries; `heat`, `cool`, `auto` for HVAC; `charge`, `idle` for EV chargers).
- **Actions are asynchronous**: Returns `actionId` immediately; completion reported via webhook. Actions progress: `scheduled` → `acknowledged` → `completed` | `failed`.
- **Conflict resolution**: `onConflict` parameter with `cancel_and_replace`, `queue_after`, or `409 CONFLICT` response.
- **Scheduling**: `PUT /{type}/{deviceId}/schedule` with `slots` array, each with `at`/`time` variant, `command`, `parameters`, and optional recurrence.
- **Settings**: `PATCH /{type}/{deviceId}/settings` for sparse device configuration updates.
- **Device state hierarchy**: cache → live OEM poll → last-known fallback.

### 4.2 OpenADR 3.0 (Demand Response Standard)
OpenADR 3.0 defines a REST API for demand response between Virtual Top Nodes (VTNs — utilities) and Virtual End Nodes (VENs — customers/aggregators):
- **Programs**: A DR program defines participation terms, payload types (PRICE, USAGE, LOAD_SHED), and event parameters.
- **Events**: A DR event has a start time, duration, and payload (target price, load reduction amount, etc.). Events can be created by VTNs and retrieved/accepted by VENs.
- **Reports**: VENs submit reports back to VTNs with actual usage, baselines, or load shed measurements.
- **VENs**: Each VEN registers with a VTN, has a unique `clientName`, and can opt in/out of events.
- **Payload descriptors**: Contextual metadata for interpreting event payloads (units, currency, multiplier).
- **Key endpoints**: `GET/POST /programs`, `GET/POST /events`, `GET/POST /reports`, `GET /vens`, `POST /vens/{venId}/events/{eventId}/opt`.

### 4.3 OpenEMS (Open-Source Energy Management)
OpenEMS provides a REST API with channel-based access to energy components:
- **Components**: Sites have multiple components (ess0 for battery, meter0 for meter, pv0 for solar).
- **Channels**: Each component has channels like `Soc` (state of charge), `ActivePower`, `GridMode`.
- **Key channels**: `EssSoc` (battery %), `ActivePower` (W, negative=charge, positive=discharge), `ProductionPower`, `ConsumptionPower`, `GridBuyActivePower`, `GridSellActivePower`.

### 4.4 Huawei SmartPVMS (Battery Dispatch API)
Real-world battery dispatch with two control modes:
- **SOC control**: Target state-of-charge percentage.
- **Duration control**: Charge/discharge for N minutes.
- **Power parameter**: Signed integer (positive=charge, negative=discharge).
- **Async task lifecycle**: Task status transitions `RUNNING` → `SUCCESS`/`FAIL`/`TIMEOUT`/`BUSY`.

### 4.5 SolarEdge & SolaX Monitoring APIs
Solar inverters report: `acPower`, `yieldToday`, `yieldTotal`, `soc` (battery state of charge), `batPower`, `powerdc1-4` (PV string power). SolaX provides real-time inverter data via token-based access with rate limits.

### 4.6 Green Button / ESPI Standard
Energy usage data standard: `UsagePoint`, `MeterReading`, `IntervalBlock`, `ElectricPowerUsageSummary`. Time-series data with power-of-ten scaling multipliers and quality-of-reading flags.

### 4.7 Arcadia Tariffs API & OpenEI URDB
Tariff structure: Tariff → TariffRate → TariffRateBand hierarchy. Tariff types: DEFAULT, ALTERNATIVE, OPTIONAL_EXTRA, RIDER. Customer classes: RESIDENTIAL, GENERAL, SPECIAL_USE.

---

## 5. Entities

### Site
A customer location with a grid connection point.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| site_id | string | Auto-generated, prefix `site_` | — | Unique site identifier |
| name | string | 1-200 chars | — | Customer-facing site name |
| address | string | 1-500 chars | — | Physical street address |
| utility_id | string | 1-100 chars | — | Utility company identifier (e.g., "PGE", "SCE") |
| tariff_id | string | FK to Tariff, nullable | null | Currently assigned tariff/rate plan |
| capacity_kw | float | 1.0-10000.0 | — | Maximum grid interconnection capacity in kW |
| net_metering_enabled | boolean | — | false | Whether net metering credits are active |
| status | string | `active`, `inactive`, `pending_commissioning`, `decommissioned` | `pending_commissioning` | Site lifecycle state |
| timezone | string | IANA timezone | — | Site local timezone |
| created_at | string | ISO 8601 | — | Creation timestamp |

### EnergyAsset
A DER device installed at a site. Polymorphic: type field discriminates sub-types.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| asset_id | string | Auto-generated, prefix `asset_` | — | Unique asset identifier |
| site_id | string | FK to Site | — | Parent site |
| type | string | `battery`, `solar_inverter`, `ev_charger`, `hvac` | — | Device type |
| name | string | 1-200 chars | — | Asset display name |
| manufacturer | string | 1-100 chars | — | OEM name (e.g., "Tesla", "Enphase", "LG") |
| model | string | 1-100 chars | — | Device model number |
| status | string | `online`, `offline`, `faulted`, `maintenance`, `commissioning` | `commissioning` | Device connectivity/health |
| firmware_version | string | 1-50 chars | "1.0.0" | Current firmware |
| last_telemetry_at | string | ISO 8601, nullable | null | Timestamp of last data received |
| settings | dict | — | {} | Writable device settings (type-specific) |
| created_at | string | ISO 8601 | — | Installation/creation timestamp |

### BatteryAsset (extends EnergyAsset via type=`battery`)
| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| capacity_kwh | float | 1.0-100000.0 | — | Total energy capacity in kWh |
| usable_capacity_kwh | float | 1.0-100000.0 | — | Usable energy capacity |
| min_soc_pct | float | 0.0-20.0 | 5.0 | Minimum allowed state of charge |
| max_charge_power_kw | float | 0.1-10000.0 | — | Maximum charge rate in kW |
| max_discharge_power_kw | float | 0.1-10000.0 | — | Maximum discharge rate in kW |
| round_trip_efficiency_pct | float | 70.0-99.0 | 90.0 | Round-trip efficiency % |
| soc_pct | float | 0.0-100.0 | 50.0 | Current state of charge (live telemetry) |
| current_power_kw | float | — | 0.0 | Current power flow (positive=discharge, negative=charge) |
| charge_discharge_cycles | integer | 0-999999 | 0 | Accumulated cycle count |

### SolarInverterAsset (extends EnergyAsset via type=`solar_inverter`)
| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| peak_power_kw | float | 0.1-10000.0 | — | DC peak power rating |
| current_production_kw | float | 0.0+ | 0.0 | Current AC output |
| daily_yield_kwh | float | 0.0+ | 0.0 | Today's energy production |
| total_yield_kwh | float | 0.0+ | 0.0 | Lifetime energy production |
| mppt_strings | integer | 1-12 | 2 | Number of MPPT inputs |
| is_read_only | boolean | always true | true | Solar inverters are read-only |

### EVChargerAsset (extends EnergyAsset via type=`ev_charger`)
| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| max_power_kw | float | 1.0-350.0 | — | Maximum charging power |
| connector_type | string | `J1772`, `CCS`, `CHAdeMO`, `NACS`, `Type2` | — | Connector standard |
| charging_status | string | `idle`, `charging`, `scheduled`, `complete`, `faulted` | `idle` | Current charging session state |
| session_power_kw | float | 0.0+ | 0.0 | Current charging power |
| session_energy_kwh | float | 0.0+ | 0.0 | Energy delivered in current session |

### HvacAsset (extends EnergyAsset via type=`hvac`)
| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| mode | string | `off`, `heat`, `cool`, `auto`, `emergency_heat` | `off` | Current HVAC mode |
| setpoint_celsius | float | 10.0-35.0 | 21.0 | Target temperature |
| ambient_temp_celsius | float | -10.0-55.0 | 21.0 | Measured indoor temperature |
| outdoor_temp_celsius | float | -30.0-55.0 | — | Outdoor temperature (if sensor available) |

### Meter
Measures net energy flow at a site (bi-directional).

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| meter_id | string | Auto-generated, prefix `meter_` | — | Unique meter identifier |
| site_id | string | FK to Site | — | Site this meter belongs to |
| utility_meter_id | string | 1-50 chars, nullable | null | Utility's identifier for this meter |
| direction | string | `net`, `production_only`, `consumption_only` | `net` | What the meter measures |
| interval_minutes | integer | 1, 5, 15, 30, 60 | 15 | Meter reading interval |
| status | string | `active`, `inactive`, `faulted` | `active` | Meter operational status |
| reading | float | — | 0.0 | Latest net power reading in kW (positive=import, negative=export) |

### MeterReading
An interval reading from a meter.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| reading_id | string | Auto-generated, prefix `rdg_` | — | Unique reading identifier |
| meter_id | string | FK to Meter | — | Source meter |
| start_time | string | ISO 8601 | — | Interval start |
| end_time | string | ISO 8601 | — | Interval end (must be after start) |
| import_kwh | float | 0.0+ | — | Energy imported from grid in this interval |
| export_kwh | float | 0.0+ | — | Energy exported to grid in this interval |
| net_kwh | float | — | — | import - export |
| quality | string | `valid`, `estimated`, `invalid`, `substituted` | `valid` | Reading quality flag |

### Tariff
A rate plan defining time-of-use pricing periods.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| tariff_id | string | Auto-generated, prefix `tar_` | — | Unique tariff identifier |
| name | string | 1-200 chars | — | Tariff name (e.g., "PG&E E-TOU-C") |
| utility_id | string | 1-100 chars | — | Issuing utility |
| customer_class | string | `residential`, `commercial`, `industrial` | `residential` | Target customer class |
| currency | string | ISO 4217 | "USD" | Pricing currency |
| peak_kwh_rate | float | 0.0+ | — | Price per kWh during peak periods |
| off_peak_kwh_rate | float | 0.0+ | — | Price per kWh during off-peak periods |
| partial_peak_kwh_rate | float | 0.0+ | — | Price per kWh during partial-peak periods |
| peak_periods | list[dict] | — | — | Schedule: [{days, start_hour, end_hour}] |
| demand_charge_kw | float | 0.0+ | 0.0 | Demand charge per kW (commercial) |
| net_export_rate | float | 0.0+ | — | Rate paid for energy exported to grid |
| monthly_fee | float | 0.0+ | 0.0 | Fixed monthly service fee |
| effective_date | string | ISO 8601 date | — | When tariff takes effect |
| expiration_date | string | ISO 8601 date, nullable | null | When tariff expires |

### DemandResponseProgram
A utility DR program that sites can enroll in.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| program_id | string | Auto-generated, prefix `drp_` | — | Unique program identifier |
| name | string | 1-200 chars | — | Program name (e.g., "Summer Peak Saver") |
| utility_id | string | 1-100 chars | — | Operating utility |
| program_type | string | `price_based`, `incentive_based`, `emergency`, `capacity_bidding` | — | DR program type |
| status | string | `active`, `inactive`, `pending_approval`, `retired` | `active` | Program lifecycle state |
| min_reduction_kw | float | 0.0+ | — | Minimum load reduction required per event |
| max_events_per_year | integer | 1-365 | — | Maximum events a site can receive per year |
| max_event_duration_hours | float | 0.5-24.0 | — | Maximum duration of a single event |
| notification_lead_minutes | integer | 5-1440 | — | Minimum advance notice before event start |
| penalty_for_non_compliance | float | 0.0-100.0 | — | Penalty per kWh of shortfall (in currency) |
| incentive_rate | float | 0.0+ | — | Incentive per kWh reduced ($/kWh) |
| created_at | string | ISO 8601 | — | Creation timestamp |

### DREvent
A specific demand reduction event.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| event_id | string | Auto-generated, prefix `dre_` | — | Unique event identifier |
| program_id | string | FK to DemandResponseProgram | — | Parent program |
| site_ids | list[string] | FK to Site, min 1 | — | Sites targeted by this event |
| status | string | `scheduled`, `active`, `completed`, `cancelled`, `expired` | `scheduled` | Event lifecycle state |
| start_time | string | ISO 8601 | — | When load reduction starts |
| end_time | string | ISO 8601 | — | When load reduction ends |
| target_reduction_kw | float | 0.0+ | — | Load reduction target per site |
| actual_reduction_kw | float | 0.0+, nullable | null | Measured reduction after event |
| payload_type | string | `PRICE`, `LOAD_SHED`, `CAPACITY` | `LOAD_SHED` | What the event communicates |
| payload_value | float | — | — | Price $/kWh or load kW target |
| opt_status | string | `opt_in`, `opt_out`, `pending`, `not_applicable` | `pending` | Site's participation status |
| created_at | string | ISO 8601 | — | When the event was created |

### DispatchSchedule
A schedule of battery charge/discharge commands.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| schedule_id | string | Auto-generated, prefix `sch_` | — | Unique schedule identifier |
| asset_id | string | FK to BatteryAsset | — | Battery this schedule applies to |
| status | string | `active`, `completed`, `cancelled`, `failed` | `active` | Schedule lifecycle state |
| slots | list[dict] | min 1, max 96 | — | Array of schedule slots |
| created_at | string | ISO 8601 | — | Creation timestamp |

**Slot schema:**
| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| start_time | string | ISO 8601 | — | When this slot takes effect |
| end_time | string | ISO 8601, nullable | null | When this slot ends (null = single action) |
| command | string | `charge`, `discharge`, `idle`, `auto` | — | What to do |
| power_kw | float | 0.0+, nullable | null | Power rate (null = device maximum) |
| target_soc_pct | float | 0.0-100.0, nullable | null | Target SOC (for charge/discharge with SOC target) |

### DRAction
A command generated from a DREvent to achieve load reduction.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| action_id | string | Auto-generated, prefix `act_` | — | Unique action identifier |
| event_id | string | FK to DREvent | — | Parent DR event |
| asset_id | string | FK to EnergyAsset | — | Asset to control |
| command | string | — | — | Device-specific command (e.g., battery: `discharge`, hvac: `cool` at 2°C offset) |
| parameters | dict | — | {} | Command parameters (power, duration, temperature) |
| status | string | `pending`, `acknowledged`, `completed`, `failed`, `skipped` | `pending` | Action execution state |
| started_at | string | ISO 8601, nullable | null | When execution began |
| completed_at | string | ISO 8601, nullable | null | When execution ended |

### MeterAlert
An alarm or notification generated when meter readings or asset conditions violate configured thresholds.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| alert_id | string | Auto-generated, prefix `alert_` | — | Unique alert identifier |
| site_id | string | FK to Site | — | Affected site |
| asset_type | string | nullable | null | Related asset type if asset-specific |
| severity | string | `info`, `warning`, `critical` | — | Alert severity |
| alert_type | string | — | — | Alert category (e.g., `high_import`, `low_soc`, `export_limit`) |
| message | string | 1-500 chars | — | Human-readable alert text |
| value | float | — | — | The value that triggered the alert |
| threshold | float | — | — | The threshold that was exceeded |
| acknowledged | boolean | — | false | Whether the alert has been acknowledged |
| created_at | string | ISO 8601 | — | Alert timestamp |
| resolved_at | string | ISO 8601, nullable | null | When the condition cleared |

---

## 6. Tools

### Site Management

| Tool | Parameters | Behavior | Return Value | Errors |
|------|-----------|----------|-------------|--------|
| **create_site** | name, address, utility_id, capacity_kw, timezone, net_metering_enabled=false, tariff_id=null | Creates a site in `pending_commissioning` status. Validates tariff_id if provided. | Site | `TariffNotFound`, `InvalidCapacity`, `DuplicateName` |
| **get_site** | site_id | Retrieves full site details with asset summary (counts per type, total capacity) | Site | `SiteNotFound` |
| **update_site** | site_id, name?, address?, utility_id?, capacity_kw?, tariff_id?, net_metering_enabled?, status? | Updates mutable fields. Cannot transition from `decommissioned`. Status transitions validated by state machine. | Site | `SiteNotFound`, `InvalidStateTransition`, `TariffNotFound` |
| **list_sites** | status?, utility_id?, page=1, per_page=20 | Paginated list of sites with optional filters | list[Site], total, page | — |
| **delete_site** | site_id | Soft-deletes: sets status to `decommissioned`. Fails if site has active DREvents or running DispatchSchedules. | {deleted: true} | `SiteNotFound`, `SiteHasActiveEvents`, `SiteHasActiveSchedules` |

### Energy Asset Management

| Tool | Parameters | Behavior | Return Value | Errors |
|------|-----------|----------|-------------|--------|
| **register_asset** | site_id, type, name, manufacturer, model, capacity_kwh?, peak_power_kw?, max_power_kw?, connector_type?, mppt_strings?, min_soc_pct?, usable_capacity_kwh?, max_charge_power_kw?, max_discharge_power_kw? | Registers a new energy asset at a site. Type-specific validations. Site must be `active` or `pending_commissioning`. | EnergyAsset | `SiteNotFound`, `SiteNotActive`, `InvalidAssetType`, `MissingRequiredFields` |
| **get_asset** | asset_id | Returns full device state including live telemetry (soc, current_power, etc.) | EnergyAsset (type-specific subclass) | `AssetNotFound` |
| **update_asset_settings** | asset_id, settings (dict) | Writes sparse device settings. Only writable keys accepted. Read-only keys rejected. | EnergyAsset | `AssetNotFound`, `ReadOnlySetting`, `InvalidSettingValue` |
| **list_assets** | site_id?, type?, status?, page=1, per_page=20 | Lists assets with optional filters | list[EnergyAsset], total, page | — |
| **remove_asset** | asset_id | Removes asset. Fails if asset has active DispatchSchedule. | {deleted: true} | `AssetNotFound`, `AssetHasActiveSchedule` |

### Battery Dispatch

| Tool | Parameters | Behavior | Return Value | Errors |
|------|-----------|----------|-------------|--------|
| **get_battery_state** | asset_id | Returns current battery state: soc_pct, current_power_kw, capacity_kwh, grid_mode, charge_discharge_cycles. Asset must be type=battery. | BatteryState dict | `AssetNotFound`, `WrongAssetType` |
| **dispatch_battery** | asset_id, command (`charge`/`discharge`/`idle`/`auto`), power_kw? (null=max), target_soc_pct? (null=no target), duration_minutes? (null=indefinite), on_conflict=`cancel_and_replace`/`queue_after`/`raise` | Sends an immediate push command to a battery. Async: returns action_id. For `auto`, power is ignored. Validates command against device capabilities. on_conflict controls overlap behavior. | {action_id, status: `acknowledged`} | `AssetNotFound`, `WrongAssetType`, `CommandUnsupported`, `Conflict`, `DeviceOffline` |
| **set_battery_schedule** | asset_id, slots (list of {start_time, end_time?, command, power_kw?, target_soc_pct?}), on_conflict=`cancel_and_replace`/`queue_after` | Sets or replaces the battery's dispatch schedule. Clears previous schedule on conflict strategy. Max 96 slots. | DispatchSchedule | `AssetNotFound`, `WrongAssetType`, `InvalidSlot`, `TooManySlots`, `SchedulerNotAvailable` |
| **get_battery_schedule** | asset_id | Returns the currently active schedule. | DispatchSchedule | `AssetNotFound`, `WrongAssetType` |
| **clear_battery_schedule** | asset_id | Cancels and removes the current schedule. | {cleared: true} | `AssetNotFound`, `WrongAssetType` |
| **get_action_status** | action_id | Polls the status of an asynchronous dispatch action. | {action_id, status, asset_id, command, parameters, started_at, completed_at?, error?} | `ActionNotFound` |
| **list_actions** | asset_id?, status?, page=1, per_page=20 | Paginated list of dispatch actions. | list | — |

### Solar Monitoring (Read-Only)

| Tool | Parameters | Behavior | Return Value | Errors |
|------|-----------|----------|-------------|--------|
| **get_solar_state** | asset_id | Returns current solar production: current_production_kw, daily_yield_kwh, total_yield_kwh. Asset must be type=solar_inverter. | SolarState dict | `AssetNotFound`, `WrongAssetType` |
| **list_solar_assets** | site_id? | Lists all solar inverter assets (read-only type). | list[SolarInverterAsset] | — |

### EV Charger Control

| Tool | Parameters | Behavior | Return Value | Errors |
|------|-----------|----------|-------------|--------|
| **get_ev_charger_state** | asset_id | Returns EV charger state: charging_status, session_power_kw, session_energy_kwh, connector_type. | EVChargerState dict | `AssetNotFound`, `WrongAssetType` |
| **set_ev_charger** | asset_id, command (`charge`/`idle`), power_kw? | Start or stop EV charging. Optionally cap charging power. | {action_id, status} | `AssetNotFound`, `WrongAssetType`, `DeviceOffline` |

### Metering & Energy Data

| Tool | Parameters | Behavior | Return Value | Errors |
|------|-----------|----------|-------------|--------|
| **get_meter** | meter_id | Returns meter details and latest reading. | Meter | `MeterNotFound` |
| **list_meters** | site_id?, status? | Lists meters for site(s). | list[Meter] | — |
| **get_meter_readings** | meter_id, start_time, end_time, granularity_minutes? (must match meter interval) | Returns interval reading data for the time range. Max range 90 days. | list[MeterReading], total_kwh_import, total_kwh_export | `MeterNotFound`, `InvalidTimeRange`, `GranularityMismatch` |
| **get_site_energy_summary** | site_id, date (YYYY-MM-DD) | Daily summary: total_import_kwh, total_export_kwh, net_kwh, peak_import_kw, peak_export_kw, estimated_cost (based on tariff). | EnergySummary dict | `SiteNotFound`, `NoTariffAssigned` |
| **get_live_site_flow** | site_id | Real-time snapshot: grid_import_kw, grid_export_kw, solar_production_kw, battery_power_kw, consumption_kw, net_load_kw. Calculated from all site assets. | SiteFlow dict | `SiteNotFound` |

### Demand Response

| Tool | Parameters | Behavior | Return Value | Errors |
|------|-----------|----------|-------------|--------|
| **create_dr_program** | name, utility_id, program_type, min_reduction_kw, max_events_per_year, max_event_duration_hours, notification_lead_minutes, penalty_for_non_compliance, incentive_rate | Creates a new DR program in `active` status. | DemandResponseProgram | `InvalidProgramType`, `InvalidParameters` |
| **list_dr_programs** | utility_id?, status? | Lists available DR programs. | list[DemandResponseProgram] | — |
| **get_dr_program** | program_id | Full program details. | DemandResponseProgram | `ProgramNotFound` |
| **enroll_site_in_program** | site_id, program_id | Enrolls an active site in a DR program. Fails if site has capacity < min_reduction_kw. | {enrollment_id, status: `active`} | `SiteNotFound`, `ProgramNotFound`, `SiteInsufficientCapacity`, `AlreadyEnrolled` |
| **unenroll_site_from_program** | site_id, program_id | Removes enrollment. Fails if site has active events for this program. | {unenrolled: true} | `NotEnrolled`, `SiteHasActiveEvents` |
| **list_enrolled_sites** | program_id | Lists sites enrolled in a program. | list[{site_id, enrollment_date, status}] | `ProgramNotFound` |
| **create_dr_event** | program_id, site_ids, start_time, end_time, target_reduction_kw, payload_type=`LOAD_SHED`, payload_value | Creates a DR event targeting specific enrolled sites. Validates all sites are enrolled, start/end times, max duration, and lead time. | DREvent | `ProgramNotFound`, `SiteNotEnrolled`, `InvalidTimeRange`, `DurationExceedsMax`, `LeadTimeTooShort`, `EventsPerYearExceeded` |
| **get_dr_event** | event_id | Returns event details, site opt statuses, and actual reduction. | DREvent | `EventNotFound` |
| **list_dr_events** | program_id?, site_id?, status?, from_time?, to_time? | Lists DR events with filters. | list[DREvent] | — |
| **opt_site_in_event** | event_id, site_id | Site voluntarily opts into an event. Only if event is `scheduled`. | {opt_status: `opt_in`} | `EventNotFound`, `SiteNotEnrolled`, `EventNotSchedulable` |
| **opt_site_out_event** | event_id, site_id | Site opts out of an event. | {opt_status: `opt_out`} | `EventNotFound`, `SiteNotEnrolled` |
| **cancel_dr_event** | event_id | Cancels an event. Only if status is `scheduled`. Sites released from obligations. | DREvent (status=`cancelled`) | `EventNotFound`, `EventNotSchedulable` |
| **report_event_results** | event_id | For an event in `active` or `completed` status, calculates actual_reduction_kw per site from meter readings during the event window vs baseline. | {site_results: [{site_id, baseline_kw, actual_kw, reduction_kw, target_kw, compliance_pct, penalty_amount?}]} | `EventNotFound`, `EventNotStarted`, `InsufficientMeterData` |

### Tariff Management

| Tool | Parameters | Behavior | Return Value | Errors |
|------|-----------|----------|-------------|--------|
| **create_tariff** | name, utility_id, customer_class, peak_kwh_rate, off_peak_kwh_rate, partial_peak_kwh_rate, peak_periods, demand_charge_kw, net_export_rate, monthly_fee, effective_date, expiration_date | Creates a new tariff. Validates period schedule. | Tariff | `InvalidPeakPeriods`, `InvalidDateRange` |
| **get_tariff** | tariff_id | Retrieves tariff details. | Tariff | `TariffNotFound` |
| **list_tariffs** | utility_id?, customer_class? | Lists available tariffs. | list[Tariff] | — |

### Alert Management

| Tool | Parameters | Behavior | Return Value | Errors |
|------|-----------|----------|-------------|--------|
| **list_alerts** | site_id?, severity?, alert_type?, resolved=false, page=1, per_page=20 | Lists alerts with filters. | list[MeterAlert], total, page | — |
| **acknowledge_alert** | alert_id | Marks an alert as acknowledged. | MeterAlert | `AlertNotFound` |

---

## 7. Complexity Design

### Resource Lifecycles & State Machines

**Site State Machine:**
```
pending_commissioning → active ↔ inactive
                         ↓
                  decommissioned (terminal)
```

Rules: A site must have at least one registered EnergyAsset before transitioning from `pending_commissioning` to `active`. Sites with active DREvents cannot be set to `inactive`.

**DREvent State Machine:**
```
scheduled → active → completed
    ↓          ↓
cancelled   expired
```

Constraints: `scheduled` → `active` happens automatically when start_time is reached if end_time > start_time. `active` → `completed` auto-transitions at end_time. `active` → `expired` occurs if end_time passes without meter data. Cancellation only from `scheduled`.

**Dispatch Action Lifecycle:**
```
pending → acknowledged → completed
             ↓        ↓
          failed    skipped
```

`skipped` occurs when a later slot with `cancel_and_replace` overrides a pending slot.

### Rules

1. **Minimum site capacity for DR enrollment**: A site cannot be enrolled in a demand response program unless its total dispatchable capacity (battery max_discharge_power_kw + EV charger max_power_kw for V2G) is at least the program's `min_reduction_kw`. This prevents undersized sites from joining programs they cannot serve.

2. **Single active schedule per battery**: A battery can have at most one active DispatchSchedule at any time. Creating a new schedule with `on_conflict=cancel_and_replace` replaces the old one. Using `queue_after` causes a 409 `CONFLICT` error — the agent must resolve before proceeding.

3. **DR event lead time enforcement**: A DR event's `start_time` must be at least `notification_lead_minutes` after the current simulation time. An agent cannot create events starting in the next 5 minutes if the program requires 30-minute lead time. This models real utility notification requirements.

4. **Simultaneous DR and dispatch conflict**: If a battery has an active DispatchSchedule (`discharge` slots) during a DR event window that also requests load reduction from the same battery, the DR event takes priority and the overlapping slots are marked `skipped`. The agent should query both schedules and plan accordingly.

5. **Net metering cap**: If a site has `net_metering_enabled=true` and cumulative monthly export exceeds 110% of monthly import, further export credits are paid at 50% of the net_export_rate. This models utilities' reduced compensation for net generators.

6. **Solar-only sites can't participate in DR events**: Sites with only solar_inverter assets (no battery, no EV charger with V2G) cannot enroll in programs requiring active load reduction. Solar inverters are read-only — they cannot be dispatched.

7. **Battery simultaneous charge/discharge forbidden**: A battery asset cannot receive both a `charge` and `discharge` command in the same schedule slot or overlapping time period. The system rejects overlapping conflicting commands with a 409 `CONFLICT` error.

8. **DR event compliance penalty**: If a site's actual reduction is below 80% of the target_reduction_kw, the penalty_for_non_compliance is applied to the shortfall (penalty × (target - actual) × duration_hours). This is calculated in `report_event_results`.

9. **Tariff auto-assignment on create**: When a site transitions to `active` status and has no tariff assigned, the system auto-assigns the default residential tariff for its utility (if one exists). The agent should explicitly set a tariff before activating for optimal economics.

10. **Meter reading data retention**: Meter readings older than 90 days are not accessible via `get_meter_readings`. For longer-term analysis, agents must use `get_site_energy_summary` which provides daily aggregates.

### Dependencies

1. **Site activation requires assets**: Before a site can transition from `pending_commissioning` to `active`, it must have at least one registered EnergyAsset. Calling `update_site` with status=`active` on a site with zero assets returns `SiteRequiresAssets`.

2. **DR event creation requires enrollment**: `create_dr_event` validates that every site in `site_ids` is currently enrolled in the specified program. If any site is not enrolled, the entire creation fails with `SiteNotEnrolled` listing the unenrolled sites.

3. **Battery dispatch requires online state**: `dispatch_battery` fails with `DeviceOffline` if the battery's `status` is not `online`. An agent must first check the asset status and potentially investigate why it's offline.

4. **DR event opt-out requires enrollment**: `opt_site_in_event` and `opt_site_out_event` both check that the site is enrolled in the event's parent program. Unenrolled sites receive `SiteNotEnrolled`.

5. **Schedule clearance for decommissioning**: `delete_site` checks that the site's battery assets have no active (non-completed, non-cancelled) DispatchSchedules. The agent must explicitly clear schedules before decommissioning.

6. **Meter reading requires valid meter**: `get_meter_readings` requires `meter_id` to reference an existing meter with `status=active`. Inactive meters return `MeterNotActive`.

7. **Cost estimation requires tariff**: `get_site_energy_summary` calculates estimated_cost using the site's assigned tariff. If no tariff is assigned, estimated_cost is null and a `NoTariffAssigned` warning is returned.

8. **Asset removal requires no active schedule**: `remove_asset` checks for active DispatchSchedules on battery assets. Solar, EV charger, and HVAC assets can be removed freely (they are independently controllable).

9. **Program retirement blocks enrollment**: When a program's status changes to `retired`, `enroll_site_in_program` fails with `ProgramRetired`. Existing enrollments remain but no new events can be created.

10. **DR event reporting requires meter data overlapping event window**: `report_event_results` requires that the site's meter has readings covering at least 80% of the event duration. Otherwise returns `InsufficientMeterData` — the agent must wait for data or check the meter status.

### Constraints

1. **Max 5 assets per site**: A site can have at most 5 registered EnergyAssets. Attempting to register a 6th returns `MaxAssetsExceeded`.

2. **Max 96 schedule slots per battery**: A battery's DispatchSchedule can contain at most 96 slots (24 hours at 15-minute granularity). Attempting more returns `TooManySlots`.

3. **Max 10 DR programs per site**: A site can be enrolled in at most 10 DR programs simultaneously.

4. **Max 3 concurrent DR events per site**: A site cannot have more than 3 DREvents in `scheduled` or `active` status at the same time (overlapping time windows count against this limit).

5. **Min/max battery SOC constraints**: `dispatch_battery` with `discharge` cannot target a `target_soc_pct` below the battery's `min_soc_pct`. Similarly, `charge` cannot target above 100%.

6. **Meter reading granularity fixed**: A meter's `interval_minutes` is set at creation and cannot be changed. `get_meter_readings` with a `granularity_minutes` that doesn't match returns `GranularityMismatch`.

7. **DR event max duration per program**: Each program has a `max_event_duration_hours`. `create_dr_event` validates the event's duration (end_time - start_time) does not exceed this.

8. **DR event annual cap per site**: Each program has a `max_events_per_year`. `create_dr_event` increments a counter; exceeding it returns `EventsPerYearExceeded`.

9. **Name uniqueness**: Site names must be unique across the entire system (not per user). Tariff names must be unique per utility.

10. **Power output ramp rate**: `dispatch_battery` changes in power greater than ±50% of max_power_kw/minute are clamped to this ramp rate. A battery going from idle to full discharge at 100kW in under 1 minute is automatically rate-limited.

11. **EV charger minimum session**: An EV charger `charge` command with no explicit end or schedule automatically stops after 8 hours (`faulted` with reason `session_timeout`). The agent must set an explicit schedule for longer sessions.

12. **String field length limits**: All name fields capped at 200 chars. Address fields capped at 500 chars. Manufacturer/model at 100 chars.

---

## 8. Reference Data

### Pre-populated Sites (5 entries)

| site_id | name | utility_id | capacity_kw | tariff_id | status |
|---------|------|-----------|-------------|-----------|--------|
| site_demo_home | Green Home Solar | PGE | 10.0 | tar_pge_tou_c | active |
| site_demo_warehouse | Acme Warehouse | SCE | 500.0 | tar_sce_tou_8 | active |
| site_demo_office | Bright Office Park | PGE | 150.0 | tar_pge_e19 | active |
| site_pending | New Build Solar | PGE | 8.0 | null | pending_commissioning |
| site_retired | Old Factory Site | LADWP | 1000.0 | null | decommissioned |

### Pre-populated EnergyAssets (10 entries)

| asset_id | site_id | type | name | manufacturer | capacity/power |
|----------|---------|------|------|-------------|---------------|
| asset_bat_1 | site_demo_home | battery | Garage Tesla PW2 | Tesla | 13.5 kWh, 5.0 kW |
| asset_sol_1 | site_demo_home | solar_inverter | Roof Array 1 | Enphase | 5.2 kW peak |
| asset_ev_1 | site_demo_home | ev_charger | Driveway Charger | ChargePoint | 7.2 kW |
| asset_hvac_1 | site_demo_home | hvac | Upstairs Thermostat | Nest | — |
| asset_bat_2 | site_demo_warehouse | battery | Battery Bank A | LG | 200 kWh, 100 kW |
| asset_sol_2 | site_demo_warehouse | solar_inverter | Roof Array South | SolarEdge | 150 kW peak |
| asset_sol_3 | site_demo_warehouse | solar_inverter | Roof Array North | SolarEdge | 100 kW peak |
| asset_ev_2 | site_demo_office | ev_charger | Fleet Charger 1 | Tesla | 11.5 kW |
| asset_ev_3 | site_demo_office | ev_charger | Fleet Charger 2 | Tesla | 11.5 kW |
| asset_bat_3 | site_demo_office | battery | Basement UPS | Tesla | 27 kWh, 10 kW |

### Pre-populated Meters (5 entries)

| meter_id | site_id | utility_meter_id | direction | interval_minutes | status |
|----------|---------|-----------------|-----------|-----------------|--------|
| meter_home | site_demo_home | 1000123456 | net | 15 | active |
| meter_wh | site_demo_warehouse | 2000789012 | net | 15 | active |
| meter_off | site_demo_office | 2000345678 | net | 15 | active |
| meter_new | site_pending | null | net | 15 | inactive |
| meter_old | site_retired | 1000987654 | production_only | 60 | inactive |

### Pre-populated Tariffs (4 entries)

| tariff_id | name | utility_id | customer_class | peak_rate | off_peak_rate | peak_periods |
|-----------|------|-----------|---------------|-----------|--------------|-------------|
| tar_pge_tou_c | PG&E E-TOU-C | PGE | residential | 0.42 | 0.28 | Mon-Fri 16:00-21:00 |
| tar_pge_e19 | PG&E E-19 | PGE | commercial | 0.18 | 0.12 | Mon-Fri 12:00-18:00, demand $15.25/kW |
| tar_sce_tou_8 | SCE TOU-8 | SCE | commercial | 0.20 | 0.14 | Mon-Fri 14:00-20:00, demand $18.50/kW |
| tar_ladwp_r1 | LADWP R-1 | LADWP | residential | 0.15 | 0.11 | Mon-Fri 13:00-17:00 |

### Pre-populated DR Programs (3 entries)

| program_id | name | utility_id | program_type | min_reduction_kw | max_events_per_year | notification_lead_minutes | incentive_rate |
|-----------|------|-----------|-------------|-----------------|-------------------|------------------------|---------------|
| drp_summer | Summer Peak Saver | PGE | price_based | 3.0 | 15 | 30 | 0.50 |
| drp_capacity | Capacity Bidding Program | SCE | capacity_bidding | 50.0 | 30 | 60 | 0.75 |
| drp_emergency | Emergency Load Response | PGE | emergency | 5.0 | 10 | 15 | 1.25 |

### Pre-populated Enrollments

| site_id | program_id | enrollment_date |
|---------|-----------|----------------|
| site_demo_home | drp_summer | (3 months ago) |
| site_demo_warehouse | drp_capacity | (6 months ago) |
| site_demo_office | drp_summer | (2 months ago) |

### Initial Battery States

| asset_id | soc_pct | current_power_kw | status |
|----------|---------|-----------------|--------|
| asset_bat_1 (Tesla in garage) | 75.0 | 0.0 | online |
| asset_bat_2 (Warehouse bank) | 60.0 | 0.0 | online |
| asset_bat_3 (Office UPS) | 95.0 | 0.0 | online |

### Mock DR Events (1 pre-created)

| event_id | program_id | status | start_time (relative) | end_time (relative) | target_reduction_kw |
|----------|-----------|--------|---------------------|-------------------|-------------------|
| dre_upcoming | drp_summer | scheduled | T+45min | T+3h45min | 5.0 |

(Sites targeted: site_demo_home, site_demo_office; opt_status: pending)

---

## 9. Sources

1. **Amps AI Documentation** (docs.amps.ai) — Core inspiration for unified DER REST API design: device state/capabilities/commands model, action lifecycle (acknowledged→completed→failed), conflict resolution strategies, scheduling patterns. https://docs.amps.ai/

2. **OpenADR 3.0 Specification** (github.com/grid-coordination/openadr3-specification) — Demand response program/event/report model, VTN/VEN roles, payload descriptors, opt in/out pattern, event lifecycle from scheduled through completed. https://github.com/grid-coordination/openadr3-specification

3. **Switch Market OpenADR 3 API** (developer.switchmarket.se) — Concrete REST API implementation of OpenADR 3 showing programs, events, reports, VEN registration endpoints and their parameter schemas. https://developer.switchmarket.se/openadr-3/api-reference/production/models

4. **OpenEMS Documentation** (openems.github.io) — Open-source energy management system with REST API channel model: component/channel hierarchy, battery SOC/active power channels, meter channels, PV production channels. https://openems.github.io/openems.io/openems/latest/

5. **Huawei SmartPVMS Northbound API** (support.huawei.com) — Real battery dispatch API with SOC control, duration control, power parameters, async task lifecycle (RUNNING→SUCCESS/FAIL/TIMEOUT). https://support.huawei.com/enterprise/en/doc/EDOC1100544235

6. **SolarEdge Monitoring API** (knowledge-center.solaredge.com) — Solar inverter data model: acPower, dailyYield, totalYield, battery SOC, PV string power. https://knowledge-center.solaredge.com/sites/kc/files/se_monitoring_api.pdf

7. **SolaX Cloud Monitoring API** (solaxcloud.com) — Real-time inverter data: AC power, battery power, SOC, PV power, inverter status codes. https://www.solaxcloud.com/user_api/SolaxCloud_User_Monitoring_API_V6.1.pdf

8. **Green Button / ESPI Standard** (greenbuttonalliance.org, energy.gov) — Energy usage data standard: UsagePoint, MeterReading, IntervalBlock, scaling multipliers, quality-of-reading flags. https://www.greenbuttonalliance.org/developer-resources

9. **Arcadia Tariffs API** (docs.arcadia.com) — Tariff hierarchy (Tariff→TariffRate→TariffRateBand), tariff types (DEFAULT/ALTERNATIVE/OPTIONAL_EXTRA/RIDER), customer classes, time-of-use period structure. https://docs.arcadia.com/v2022-12-21-Switch/reference/tariffs-api

10. **OpenEI Utility Rate Database API** (openei.org) — REST API for utility rate structures across 3700+ utilities: sector classification, demand charges, energy rates, tiered pricing. https://apps.openei.org/services/doc/rest/util_rates/?version=4

11. **Leap VPP API** (leap.energy, developer.leap.energy) — VPP operations API: meter management, dispatch events with timeslots, nomination/performance tracking, programs. https://www.leap.energy/product/api

12. **DERMS Open Source Platform** (github.com/AUREX-ML/DERMS) — Open-source DER management with FastAPI REST API: resource registration, optimization triggering, telemetry ingestion, OpenADR integration. https://github.com/AUREX-ML/DERMS