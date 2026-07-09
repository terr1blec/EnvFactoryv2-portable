# EnvSight — Environmental Monitoring and Data Quality Platform

## 1. Existing-Environment Analysis

### Domain Coverage Map

| Domain | Environments | Coverage |
|--------|-------------|----------|
| **academic** | 1 (LearnHub) | Thin |
| **agriculture** | 1 (CropCycle) | Good |
| **business** | 2 (DealFlow, StoreFlow) | Good |
| **code** | 2 (DevPlatform, RepoManager) | Good |
| **energy** | 1 (GridFlow) | Good |
| **environment** | **0** | **NONE** |
| **film** | 1 (CinemaPro) | Thin |
| **finance** | 6 (PaymentGate, PaymentGateway, PaymentHub, PaymentProcessing, SubManager, SubscriptionManagement) | **Saturated** |
| **gaming** | 1 (GameStore) | Good |
| **health** | 1 (HealthBridge) | Good |
| **ip** | 1 (DnsManager) | Thin |
| **legal** | 1 (DocketPro) | Thin |
| **resource** | 5 (BucketManager, CloudFrontCDN, CloudInfraManager, CloudInfrastructure, CloudVM) | **Saturated** |
| **security** | 1 (IAManager) | Good |
| **social_media** | 1 (SocialConnect) | Good |
| **travel** | 10 (ActivityBooking, CarRental, CarRentalLegacy, CorporateTravelBooking, FlightBooking, FlightHub, HotelBooking, HotelBookingLegacy, RailConnect, TrainBooking, TravelGuard) | **Saturated** |

**Key finding**: The **environment** domain is the only listed domain with **zero** environments. This is the most significant gap. The `environment.aqi` search sub-domain exists (providing real-time AQI data), confirming the domain has concrete grounding. No existing environment touches environmental monitoring, sensor networks, air/water quality, climate data, or any form of environmental observation.

**Adjacent systems gap**: While GridFlow (energy) touches solar/battery assets and CropCycle (agriculture) touches soil and weather-adjacent data, neither manages environmental monitoring networks, sensor calibration, or air/water quality data — these are fundamentally different domains with different operational logics.

**Mechanics gap**: No existing environment has hidden mechanics around **sensor calibration drift**, **data quality validation through spatial/temporal consistency**, or **regulatory compliance accumulation** — all of which are real-world challenges in environmental monitoring that reward probing and hypothesis formation across multiple tool calls.

---

## 2. Overview

**EnvSight** is an environmental monitoring and data quality platform that manages a network of distributed monitoring stations. Each station is equipped with multiple sensors measuring criteria air pollutants (PM2.5, PM10, NO2, O3, CO) and meteorological parameters (temperature, humidity, barometric pressure, wind speed/direction). The platform ingests sensor readings, assesses their quality through multi-layered validation, manages sensor calibration schedules, and generates regulatory compliance reports against National Ambient Air Quality Standards (NAAQS).

The environment's core challenge: **users must discover that sensor readings degrade over time due to calibration drift, and that data quality — not just data availability — determines whether the platform's outputs are trustworthy.** The hidden mechanics reward probing the consistency between sensors, comparing nearby stations, scheduling calibrations, and understanding how quality accumulates and decays.

### Core Resources

- **Monitoring Stations** — physical locations hosting sensor arrays
- **Sensors** — individual measurement devices (one pollutant/meteorological parameter per sensor)
- **Readings** — timestamped measurement values submitted by sensors
- **Reference Stations** — high-accuracy regulatory-grade stations used as ground truth
- **Calibration Events** — records of when a sensor was recalibrated
- **Quality Alerts** — automatically generated when QC rules are violated
- **Compliance Reports** — regulatory assessments against NAAQS thresholds

### Relationship Map

```
Station (1) ──has many──> Sensor (1) ──produces──> Reading (many)
  │                        │
  │                        ├──has many──> CalibrationEvent
  │                        │
  │                        └──generates──> QualityAlert
  │
  └──compared against──> ReferenceStation (nearby)
                          │
                          └──serves as ground truth for calibration

ComplianceReport aggregates data from Station's Sensors
```

---

## 3. Research Findings

### Grounding Sources (used as reference)

1. **EPA National Ambient Air Quality Standards (NAAQS)** [Source: epa.gov/criteria-air-pollutants/naaqs-table]
   - PM2.5: Primary annual 9.0 μg/m³ (mean over 3 years); 24-hour 35 μg/m³ (98th percentile)
   - PM10: 24-hour 150 μg/m³ (not to exceed >1x/year over 3 years)
   - NO2: 1-hour 100 ppb; Annual 53 ppb
   - O3: 8-hour 0.070 ppm
   - CO: 8-hour 9 ppm; 1-hour 35 ppm
   - These thresholds provide concrete regulatory limits for compliance checking.

2. **NOAA MADIS Quality Control Framework** [Source: madis.ncep.noaa.gov/madis_qc.shtml]
   - Multi-level QC: static (range limits, internal consistency) and dynamic (temporal consistency, spatial consistency)
   - Data descriptors/quality flags that combine QC check results
   - Provides the QC methodology I've adapted for EnvSight

3. **Sensor Calibration Drift Research** [Sources: various academic papers]
   - Low-cost sensors lose accuracy over time (drift of up to 27.9 ppm CO2 over 2 years per Cai et al. 2025)
   - Spatial Kriging and Kalman Filtering for drift detection (Kumar et al. 2013)
   - Network calibration approaches using nearby reference stations (Hojeily et al. 2025)
   - These validate the hidden drift mechanic as realistic

4. **OpenWeatherMap Stations API** [Source: openweathermap.org/stations]
   - Station registration (lat/lon, name, external_id)
   - Measurement submission with timestamped readings (temperature, humidity, pressure, wind, rain)
   - Station management CRUD operations
   - Provides the real-world API pattern for the tool design

5. **NOAA NDBC Data Quality Control Handbook** [Source: ndbc.noaa.gov]
   - Range checks, time continuity checks, duplicate sensor checks, related measurement checks
   - Wind-wave checks, gust ratio checks, repeated value checks
   - Comprehensive QC algorithm catalog

6. **WeatherXM Quality Control Documentation** [Source: github.com/WeatherXM/docs]
   - Out-of-Bounds Checks (OBC) against manufacturer limits
   - Self Quality Checks (SQC) for anomalous jumps, constant values, insufficient data
   - Practical field-deployed QC implementation

### Design Inspiration Sources (pure mechanics inspiration, not API references)

- **Spatial Kriging for sensor networks** — The concept of using neighbor sensors to estimate expected values at a target location informs the spatial consistency check hidden mechanic.
- **GHCN-Daily QA System** (Durre et al. 2010) — The 19-test automated QA workflow with deliberate sequencing (basic integrity → outlier → internal consistency → spatial consistency → megaconsistency) inspired the multi-layered quality assessment concept.
- **Concept Drift Mitigation** (D'Elia et al. 2024) — The idea that sensor concept drift requires ongoing detection and mitigation, not just one-time calibration, inspired the persistent quality score mechanic.

---

## 4. Entities

### `Station`
- **Purpose**: A physical environmental monitoring location with known coordinates. Hosts multiple sensors.
- **Fields**:
  | Field | Type | Constraints | Default | Description |
  |-------|------|-------------|---------|-------------|
  | `station_id` | string | pattern `stn_[a-z0-9]{8}` | auto | Unique identifier |
  | `name` | string | 1-200 chars | — | Human-readable station name |
  | `latitude` | float | -90 to 90 | — | WGS84 latitude in decimal degrees |
  | `longitude` | float | -180 to 180 | — | WGS84 longitude in decimal degrees |
  | `altitude_m` | integer | -100 to 8000 | — | Altitude in meters |
  | `timezone` | string | IANA timezone ID | "UTC" | Station local timezone |
  | `status` | string | one of: `active`, `inactive`, `faulted`, `decommissioned` | `active` | Operational lifecycle state |
  | `quality_score` | integer | 0-100 | 100 | Composite data quality score (read-only, computed) |
  | `quality_status` | string | one of: `excellent`, `good`, `advisory`, `caution`, `unreliable` | `excellent` | Quality band (read-only, derived from score) |
  | `epa_region` | string | 1-10 | — | EPA region code for regulatory purposes |
  | `created_at` | string | ISO 8601 | auto | Creation timestamp |
  | `last_maintenance_at` | string | ISO 8601, nullable | null | Last on-site maintenance date |

### `Sensor`
- **Purpose**: A single measurement device at a station. Each sensor measures one parameter.
- **Fields**:
  | Field | Type | Constraints | Default | Description |
  |-------|------|-------------|---------|-------------|
  | `sensor_id` | string | pattern `sen_[a-z0-9]{8}` | auto | Unique identifier |
  | `station_id` | string | FK to Station | — | Parent station |
  | `parameter` | string | one of: `temperature`, `humidity`, `pressure`, `wind_speed`, `wind_direction`, `pm2_5`, `pm10`, `no2`, `o3`, `co` | — | Measured parameter |
  | `model` | string | 1-100 chars | — | Sensor model name |
  | `manufacturer` | string | 1-100 chars | — | Sensor manufacturer |
  | `status` | string | one of: `operational`, `degraded`, `faulted`, `offline`, `retired` | `operational` | Operational state |
  | `drift_level` | float | 0.0 to 0.25 | 0.0 | **Hidden** — sensor drift factor (not exposed via normal queries, only inferable) |
  | `last_calibration_date` | string | ISO 8601, nullable | null | When the sensor was last calibrated |
  | `calibration_due_date` | string | ISO 8601, nullable | computed | When calibration is next due (90 days after last) |
  | `sensitivity` | float | 0.5-2.0 | 1.0 | Sensor sensitivity coefficient (set at calibration) |
  | `offset` | float | -10.0 to 10.0 | 0.0 | Sensor offset coefficient (set at calibration) |
  | `installed_date` | string | ISO 8601 | auto | When the sensor was deployed |
  | `reading_count` | integer | >= 0 | 0 | Total readings produced |
  | `qc_failure_count` | integer | >= 0 | 0 | Total QC check failures |

### `Reading`
- **Purpose**: A single measurement observation from a sensor at a specific time.
- **Fields**:
  | Field | Type | Constraints | Default | Description |
  |-------|------|-------------|---------|-------------|
  | `reading_id` | string | pattern `rdg_[a-z0-9]{10}` | auto | Unique identifier |
  | `sensor_id` | string | FK to Sensor | — | Producing sensor |
  | `timestamp` | string | ISO 8601 | — | When the reading was taken |
  | `raw_value` | float | varies by parameter | — | The raw measurement value from the sensor (may include drift error) |
  | `corrected_value` | float | nullable | null | The value after drift correction (computed if calibration data available) |
  | `unit` | string | varies by parameter | — | Unit of measurement (e.g., "µg/m³", "°C", "ppb", "hPa") |
  | `qc_flags` | list[string] | empty by default | [] | List of QC flags: `range_fail`, `step_fail`, `persistence_fail`, `spatial_fail`, `internal_fail`, `drift_high`, `drift_critical` |
  | `qc_status` | string | one of: `pass`, `warning`, `fail`, `unchecked` | `unchecked` | Overall QC result |
  | `quality_weight` | float | 0.0-1.0 | 1.0 | Computed data quality weight (0 = unusable) |

### `ReferenceStation`
- **Purpose**: A regulatory-grade monitoring station with guaranteed accurate readings. Used as ground truth for calibration and validation. Pre-seeded in the environment.
- **Fields**:
  | Field | Type | Constraints | Default | Description |
  |-------|------|-------------|---------|-------------|
  | `reference_id` | string | pattern `ref_[a-z0-9]{6}` | auto | Unique identifier |
  | `name` | string | 1-200 chars | — | Station name |
  | `latitude` | float | -90 to 90 | — | WGS84 latitude |
  | `longitude` | float | -180 to 180 | — | WGS84 longitude |
  | `parameters` | list[string] | — | — | Which parameters this reference station measures |
  | `agency` | string | 1-100 chars | — | Operating agency (e.g., "EPA", "State DEC") |
  | `is_active` | boolean | — | true | Whether actively reporting |

### `CalibrationEvent`
- **Purpose**: Records when a sensor was calibrated and what coefficients were applied.
- **Fields**:
  | Field | Type | Constraints | Default | Description |
  |-------|------|-------------|---------|-------------|
  | `calibration_id` | string | pattern `cal_[a-z0-9]{8}` | auto | Unique identifier |
  | `sensor_id` | string | FK to Sensor | — | Calibrated sensor |
  | `calibration_date` | string | ISO 8601 | — | When calibration was performed |
  | `calibration_type` | string | one of: `factory`, `field_co_location`, `lab`, `remote` | — | Method of calibration |
  | `reference_station_id` | string | FK to ReferenceStation, nullable | null | Reference used for co-location calibration |
  | `sensitivity_new` | float | 0.5-2.0 | — | Updated sensitivity coefficient |
  | `offset_new` | float | -10.0 to 10.0 | — | Updated offset coefficient |
  | `drift_before` | float | 0.0-0.25 | — | Drift level before calibration |
  | `notes` | string | max 1000 chars | "" | Calibration notes |
  | `created_at` | string | ISO 8601 | auto | Record creation timestamp |

### `QualityAlert`
- **Purpose**: Automatically generated when QC checks detect anomalies.
- **Fields**:
  | Field | Type | Constraints | Default | Description |
  |-------|------|-------------|---------|-------------|
  | `alert_id` | string | pattern `alrt_[a-z0-9]{8}` | auto | Unique identifier |
  | `station_id` | string | FK to Station | — | Affected station |
  | `sensor_id` | string | FK to Sensor, nullable | null | Affected sensor (null = station-wide) |
  | `alert_type` | string | one of: `drift_detected`, `calibration_overdue`, `spatial_anomaly`, `range_exceedance`, `physical_inconsistency`, `quality_degraded`, `regulatory_breach` | — | Type of alert |
  | `severity` | string | one of: `info`, `warning`, `critical` | — | Alert severity |
  | `description` | string | max 500 chars | — | Human-readable description |
  | `generated_at` | string | ISO 8601 | auto | When the alert was generated |
  | `resolved_at` | string | ISO 8601, nullable | null | When the alert was resolved |
  | `resolved_by_action` | string | nullable | null | Which tool action resolved it |

### `ComplianceReport`
- **Purpose**: Regulatory assessment of a station's data against NAAQS standards.
- **Fields**:
  | Field | Type | Constraints | Default | Description |
  |-------|------|-------------|---------|-------------|
  | `report_id` | string | pattern `rpt_[a-z0-9]{8}` | auto | Unique identifier |
  | `station_id` | string | FK to Station | — | Assessed station |
  | `reporting_period_start` | string | ISO 8601 date | — | Start of assessment period |
  | `reporting_period_end` | string | ISO 8601 date | — | End of assessment period |
  | `parameters_assessed` | list[string] | — | — | Which parameters were assessed |
  | `exceedances` | dict | — | {} | Map of parameter -> list of exceedance events with dates, values, and threshold violated |
  | `overall_compliance` | string | one of: `attainment`, `non_attainment`, `insufficient_data` | — | Overall compliance status |
  | `data_completeness_pct` | float | 0.0-100.0 | — | Percentage of expected readings that were valid |
  | `quality_at_reporting` | string | one of: `excellent`, `good`, `advisory`, `caution`, `unreliable` | — | Station quality status at time of report |
  | `generated_at` | string | ISO 8601 | auto | Report generation timestamp |

---

## 5. Tools

### Station Management

#### `register_station`
- **Parameters**: `name` (string), `latitude` (float), `longitude` (float), `altitude_m` (integer), `timezone` (string, default "UTC"), `epa_region` (string)
- **Behavior**: Creates a new monitoring station. Validates coordinates are within range, name is unique. Sets status to `active` and quality_score to 100. Returns the created Station object.
- **Failures**: If name is duplicate, returns a refusal with message "Station name already registered". If coordinates are invalid (lat out of -90..90 or lon out of -180..180), returns refusal.

#### `get_station`
- **Parameters**: `station_id` (string)
- **Behavior**: Returns full station details including quality_score, quality_status, sensor count, and list of active sensor IDs. Does NOT expose hidden drift_level fields of sensors.
- **Failures**: If station_id not found, returns "Station not found".

#### `list_stations`
- **Parameters**: `status` (string, optional), `epa_region` (string, optional), `page` (int, default 1), `per_page` (int, default 20)
- **Behavior**: Paginated list of stations with optional filters. Returns station summary (id, name, status, quality_status, sensor_count).

#### `update_station_status`
- **Parameters**: `station_id` (string), `status` (string)
- **Behavior**: Updates station lifecycle status. Valid transitions: `active` ↔ `inactive`; `active` → `faulted`; `faulted` → `active`; any → `decommissioned` (terminal). Decommissioning fails if any sensor has readings in the last 24 hours.
- **Failures**: Invalid transition returns "Cannot transition from {current} to {requested}". Active sensors prevent decommissioning.

### Sensor Management

#### `install_sensor`
- **Parameters**: `station_id` (string), `parameter` (string), `model` (string), `manufacturer` (string)
- **Behavior**: Installs a new sensor at a station. Station must be `active`. Sets status to `operational`, drift_level to 0.0, last_calibration_date to now, calibration_due_date to now+90days. Returns the created Sensor object.
- **Failures**: If station is not active, returns "Station must be active". If parameter already exists on this station (duplicate), returns "Sensor for this parameter already exists at station".

#### `get_sensor`
- **Parameters**: `sensor_id` (string)
- **Behavior**: Returns sensor details including status, last_calibration_date, calibration_due_date, reading_count, and qc_failure_count. Does NOT expose `drift_level`.
- **Failures**: If sensor_id not found, returns "Sensor not found".

#### `list_sensors`
- **Parameters**: `station_id` (string, optional), `parameter` (string, optional), `status` (string, optional)
- **Behavior**: Paginated list of sensors with summary fields. Returns id, parameter, status, last_calibration_date.

#### `query_sensor_readings`
- **Parameters**: `sensor_id` (string), `start_time` (string, ISO 8601, optional), `end_time` (string, ISO 8601, optional), `max_results` (int, default 50), `min_quality` (string, default "unchecked", one of: `unchecked`, `pass`, `warning`, `fail`)
- **Behavior**: Returns readings from a sensor within the time range, filtered by minimum QC status. If `min_quality` is "pass", only readings with qc_status="pass" are returned. If `unchecked`, all readings including failed QC are returned.
- **Failures**: If sensor not found, returns "Sensor not found". If date range > 90 days, returns "Query range exceeds maximum of 90 days".

### Data Ingestion

#### `submit_reading`
- **Parameters**: `sensor_id` (string), `timestamp` (string, ISO 8601), `value` (float)
- **Behavior**: Submits a raw sensor reading. The environment:
  1. Applies sensor drift to the value (if drift_level > 0): `drifted_value = value * (1 + drift_level * sign) + offset` (direction depends on parameter type)
  2. Runs automated QC checks (range check, step check, persistence check, internal consistency check, spatial consistency check)
  3. Sets qc_flags and qc_status based on check results
  4. Updates station quality_score (decreases if QC fails, increases if clean)
  5. Generates QualityAlerts if severity thresholds crossed
  6. Stores raw_value (the drifted value), corrected_value (if drift correction was possible), and qc_flags
  7. Returns the Reading object with all QC results visible
- **Failures**: If sensor is `offline` or `faulted`, returns "Sensor is not operational". If timestamp is more than 1 hour in the future, returns "Timestamp cannot be in the future". If value is physically impossible for the parameter (e.g., temperature < -100°C), returns "Value outside physically plausible range".

### Calibration

#### `calibrate_sensor`
- **Parameters**: `sensor_id` (string), `calibration_type` (string), `reference_station_id` (string, optional)
- **Behavior**: Performs sensor calibration which:
  1. Resets drift_level to 0.0
  2. Updates sensitivity and offset coefficients (computed based on calibration_type and reference_station_id if provided)
  3. Sets last_calibration_date to now, calibration_due_date to now+90days
  4. Creates a CalibrationEvent record
  5. Clears any `calibration_overdue` QualityAlerts for this sensor
  6. If reference_station_id provided, also corrects the last 24 hours of readings retroactively
  7. Returns the CalibrationEvent with calibration_id
- **Failures**: If sensor is not operational, returns "Cannot calibrate a non-operational sensor". If calibration_type is `field_co_location` but reference_station_id is not provided, returns "Co-location calibration requires a reference station". If reference_station_id doesn't exist, returns "Reference station not found". If reference_station is more than 50km from the sensor's station, returns "Reference station is too distant for co-location calibration (max 50km)".

#### `get_calibration_history`
- **Parameters**: `sensor_id` (string)
- **Behavior**: Returns all CalibrationEvents for a sensor, ordered by date descending. Each event shows the drift_before value — this is the **only place drift_level is explicitly visible** (historical, after the fact).
- **Failures**: If sensor not found, returns "Sensor not found".

### Data Quality

#### `run_quality_assessment`
- **Parameters**: `station_id` (string)
- **Behavior**: Runs a comprehensive quality assessment on the station:
  1. Checks each sensor's calibration status (overdue? drift_level high?)
  2. Re-runs spatial consistency checks against all nearby stations (within 10km)
  3. Re-runs internal consistency checks across all sensor readings at the same timestamp
  4. Recomputes station quality_score
  5. Updates quality_status bands
  6. Generates any new QualityAlerts
  7. Returns the updated station quality_score, quality_status, and a summary of findings per sensor
- **Failures**: If station not found, returns "Station not found".

#### `list_alerts`
- **Parameters**: `station_id` (string, optional), `severity` (string, optional), `alert_type` (string, optional), `resolved` (boolean, default false)
- **Behavior**: Returns QualityAlerts matching the filters. By default returns unresolved alerts.
- **Failures**: None.

#### `resolve_alert`
- **Parameters**: `alert_id` (string), `resolution_action` (string)
- **Behavior**: Marks a QualityAlert as resolved with the supplied action note. Does not fix the underlying issue — just acknowledges it.
- **Failures**: If alert already resolved, returns "Alert already resolved".

### Spatial Analysis

#### `get_nearby_stations`
- **Parameters**: `station_id` (string), `radius_km` (float, default 10.0, max 50.0)
- **Behavior**: Returns list of other stations (both regular and reference stations) within the specified radius of the given station, including distance. Reference stations are specifically labeled as such.
- **Failures**: If station not found, returns "Station not found".

#### `compare_with_reference`
- **Parameters**: `sensor_id` (string), `reference_station_id` (string), `lookback_hours` (int, default 24, max 168)
- **Behavior**: Compares recent readings from the sensor against readings from the reference station for the same parameter within the lookback period. Returns a statistical comparison: mean_difference, max_deviation, correlation_coefficient, and number of matched time points. Also returns the sensor's current drift_level estimate (computed from the comparison). This is the **only direct way to estimate current drift**.
- **Failures**: If the reference station does not measure the same parameter, returns "Reference station does not measure this parameter". If stations are >50km apart, returns "Stations are too distant for meaningful comparison". If sensor has <10 readings in the lookback period, returns "Insufficient data for comparison".

### Compliance

#### `generate_compliance_report`
- **Parameters**: `station_id` (string), `start_date` (string, ISO 8601), `end_date` (string, ISO 8601)
- **Behavior**: Generates a compliance report for the station. Requires:
  1. The station's quality_score must be >= 50 (data must be at least "caution" level)
  2. Data completeness must be >= 75% for the reporting period
  3. Checks each pollutant parameter against NAAQS thresholds
  4. Counts exceedance events per parameter
  5. Determines overall compliance: "attainment" if no parameters exceed thresholds beyond allowed frequency, "non_attainment" otherwise
  6. Returns the ComplianceReport
- **Failures**: If quality_score < 50, returns "Station data quality is too low for compliance reporting. Current quality_status: {status}. Perform calibration and quality maintenance first." If data completeness < 75%, returns "Insufficient data completeness ({pct}%) for compliance reporting. Minimum 75% required."

---

## 6. Hidden Mechanics

### Rules (Lifecycle/State-Gated Behavior)

#### Rule 1 — Sensor Calibration Drift

**What is hidden**: Each sensor has a hidden `drift_level` (0.0–0.25) that increases over time since the last calibration. Drift increases at a rate of ~0.005 per day, but the rate is not uniform — it accelerates after 60 days. The environment does not expose drift_level directly through `get_sensor` or `submit_reading`. Drift causes the sensor's `raw_value` to become progressively inaccurate (the drift bias is applied to submitted values before storage).

**How it is discovered**:
- **Probe 1 — Calibration history review**: Calling `get_calibration_history(sensor_id)` shows `drift_before` values from past calibrations. An agent who calibrates a sensor, waits, calibrates again, and compares `drift_before` values will see the drift trend.
- **Probe 2 — Comparison with neighbors**: Calling `compare_with_reference(sensor_id, ref_station_id)` returns a `drift_level_estimate` — the only direct drift estimate available. An agent who compares a sensor against a reference station will see the drift level. Comparing across multiple sensors shows that recently calibrated sensors have low drift, while sensors with older calibration dates have higher drift.
- **Probe 3 — QC flag patterns**: Submitting readings from a drifted sensor triggers `drift_high` or `drift_critical` QC flags. An agent who reads back readings with `query_sensor_readings(min_quality="unchecked")` can see these flags appearing. The flags start appearing when drift_level > 0.05.

**Consequence**: If drift is left unaddressed:
- QC flags accumulate, degrading station quality_score
- At quality_score < 50, compliance reports are blocked
- At drift_level > 0.15, the `spatial_fail` QC flag also triggers (the drifted readings diverge from neighbors)
- At drift_level > 0.20, the sensor status auto-changes to `degraded`
- Regulatory reporting becomes impossible, and the station's data is effectively useless

#### Rule 2 — Spatial Consistency & Reference Station Anchoring

**What is hidden**: When a station has neighbors within 10km (including reference stations), the environment computes an expected value for each parameter based on inverse-distance-weighted interpolation of neighbor readings. If a station's reading deviates from the expected value by more than 3 standard deviations (using the neighborhood's natural variability), the reading gets a `spatial_fail` QC flag. The threshold is hidden — the agent doesn't know the 3-sigma rule.

**How it is discovered**:
- **Probe 1 — Isolated station testing**: An agent with a station far from any neighbors (no stations within 10km) will never see `spatial_fail` flags, even on clearly bad readings. An agent with a station near others will see them. Comparing behavior between isolated and clustered stations reveals the spatial dependency.
- **Probe 2 — Deliberate divergence**: An agent can submit readings at a station that deliberately differ from the reference station, and observe when `spatial_fail` starts appearing. By gradually increasing the deviation and observing the threshold where flags appear, the agent infers the 3-sigma boundary.
- **Probe 3 — Drift-spatial linkage**: A freshly calibrated sensor (drift=0) near a reference station will not get spatial flags. As drift grows, spatial flags appear. The agent who calibrates a sensor and sees spatial flags disappear learns that calibration fixes both drift and spatial consistency.

**Consequence**: 
- Stations in sensor-dense areas are more sensitive to drift (neighbors catch the divergence)
- Isolated stations may appear healthy even with high drift (no spatial check applies)
- Reference stations serve as crucial ground truth anchors — a station near a reference station is more likely to have accurate data
- Spatial failures contribute to quality_score degradation

#### Rule 3 — Physical Consistency (Internal Consistency)

**What is hidden**: The environment enforces physical relationships between certain meteorological parameters measured at the same station at the same timestamp:
1. **Dew point relationship**: Relative humidity, temperature, and implied dew point must be physically consistent. A temperature of 25°C with humidity 80% implies a dew point around 21°C. If a separate humidity sensor reports 10% at 25°C, that implies dew point around -9°C — both can't be true simultaneously if the temperature sensor is accurate.
2. **Wind relationship**: Wind speed must be >= 0. If wind speed > 0, wind direction must be a valid compass direction (0-360). Sustained wind speed < gust speed.
3. **Pressure-temperature**: Pressure readings should not show large drops without corresponding weather patterns (simplified: pressure change per hour should be < 10 hPa).

**How it is discovered**:
- **Probe 1 — Submit contradictory readings**: An agent can submit temperature=25°C, humidity=10% to one sensor and humidity=80% to a co-located sensor at the same timestamp. The `run_quality_assessment` tool will flag the `internal_fail` on one or both sensors. By systematically varying parameters and checking which combinations pass QC, the agent reverse-engineers the physical constraints.
- **Probe 2 — Parameter correlation analysis**: An agent submitting readings across multiple parameters notices that certain combinations produce consistent `internal_fail` flags while others don't. For example, (T=30°C, H=90%) passes but (T=30°C, H=10%) with a rain sensor reporting precipitation fails.
- **Probe 3 — Controlled experiment**: Install two temperature sensors on the same station (if allowed — actually each station can have only one sensor per parameter, so this probe works differently). Instead, the agent can look at nearby stations' readings and see that the relationship between temperature and humidity follows a consistent curve, and outlier points are the ones flagged.

**Consequence**:
- A station with multiple sensors can have one sensor's readings invalidated by another sensor's inconsistency
- Fixing one sensor (via calibration) may not fix the inconsistency if the other sensor is the one that's wrong
- The agent must reason about which sensor in the inconsistent pair is incorrect, potentially by cross-referencing with a reference station

### Constraints (Shared Limits / Accumulating Budgets)

#### Constraint 1 — Station Quality Score Budget

**What is hidden**: Each station has a `quality_score` (0-100) that starts at 100 and acts as a shared budget. Multiple actions and inactions drain from it:
- Each reading that fails QC: -0.5 points
- Each sensor with calibration overdue (past due_date): -2 points/day per such sensor
- Each unresolved QualityAlert of severity `warning`: -1 point/day
- Each unresolved QualityAlert of severity `critical`: -3 points/day
- Data completeness below 90% (missing >10% of expected readings): -1 point/day

The score recovers when issues are fixed:
- Each calibration performed: +5 points (regardless of sensor)
- Each alert resolved: +2 points
- Station maintenance performed: +10 points
- 24 consecutive hours with no QC failures: +2 points/day

The quality_status bands are:
- 90-100: `excellent`
- 70-89: `good`
- 50-69: `advisory`
- 30-49: `caution`
- 0-29: `unreliable`

**How it is discovered**:
- **Probe 1 — Before and after**: An agent can submit readings that fail QC (e.g., values far from expected), call `get_station` to see quality_score drop, then perform a calibration and see it recover. By changing one variable at a time and observing the score change, the agent can deduce the relative weight of different factors.
- **Probe 2 — Degradation over time**: An agent who leaves a station unmaintained will see quality_score drop ~2-3 points per day (from overdue calibrations and accumulating alerts). After 15-20 days with no action, the station enters `caution` status. The agent discovers that compliance reporting is blocked at quality < 50.
- **Probe 3 — Multi-sensor interaction**: A station with 4 sensors all overdue for calibration will drain quality_score 4x faster than a station with 1 overdue sensor. An agent can compare two stations to discover the per-sensor contribution.

**Consequence**: 
- The quality_score is a **shared resource** — neglecting any sensor harms the entire station's reporting ability
- An agent cannot "save up" quality; it must be actively maintained
- Compliance reporting is gated behind quality_score >= 50, creating a forcing function
- The budget model means that fixing the worst problem first may not be optimal — fixing many small problems (resolving alerts) may be more efficient

#### Constraint 2 — Regulatory Exceedance Accumulation

**What is hidden**: Each station tracks pollutant exceedance events within a rolling 3-year window. When a reading exceeds a NAAQS threshold, the environment records an exceedance event. For each pollutant, there is a maximum allowed exceedance frequency:
- PM2.5 24-hour: 98th percentile not to exceed 35 µg/m³ (meaning ~7 exceedances allowed per year, or 1 above the 98th percentile)
- PM10 24-hour: Not to exceed 150 µg/m³ more than once per year on average over 3 years
- O3 8-hour: Annual fourth-highest daily maximum 8-hour average ≤ 0.070 ppm
- NO2 1-hour: Annual 98th percentile ≤ 100 ppb

The environment simplifies to: each station has a hidden yearly "exceedance budget" per pollutant. Exceeding the budget moves the station toward `non_attainment` status in compliance reports.

Drifted readings cause **false exceedances** — the drift makes the sensor read higher or lower than reality. Calibrating the sensor retroactively corrects the last 24 hours of readings (reducing spurious exceedances) but older data stays corrupted.

**How it is discovered**:
- **Probe 1 — Generate compliance report**: Calling `generate_compliance_report` on a station with drifted sensors that have been producing high readings will show exceedances. An agent who calibrates the sensor and generates a new report may see FEWER exceedances (if within 24 hours), discovering the retroactive correction.
- **Probe 2 — Compare drift vs. exceedances**: An agent can note that a station with high drift has many PM2.5 exceedances, while a similar station in the same area with low drift has none. This reveals that drift is causing false exceedances.
- **Probe 3 — Controlled submission**: Submit deliberately elevated readings at a freshly calibrated sensor (drift=0). The readings pass spatial QC (they're high but consistent with what the sensor reports) but may trigger regulatory exceedances. Submit the same elevated values at a drifted sensor and see additional exceedances from the drift bias. The difference reveals the false exceedance contribution.

**Consequence**:
- Drift not only degrades quality_score but can also cause **permanent regulatory non-attainment** (the false exceedances stay in the record)
- The 24-hour retroactive correction window creates a time-sensitive opportunity: calibrating quickly after bad data can salvage regulatory compliance
- An agent who ignores calibration for too long may permanently damage a station's compliance record, requiring the data to be flagged as invalid (which can only be done through manual intervention)
- This creates a multi-dimensional optimization: balance calibration frequency (cost in effort) against regulatory risk

---

## 7. Reference Data

### Reference Stations (pre-seeded, 10 entries)

| reference_id | name | latitude | longitude | parameters | agency |
|-------------|------|----------|-----------|------------|--------|
| ref_001 | Queens College CSNY | 40.7361 | -73.8215 | pm2_5, pm10, no2, o3, co | NYSDEC |
| ref_002 | Manhattan PS 59 | 40.7549 | -73.9840 | pm2_5, no2, o3 | NYSDEC |
| ref_003 | LA North Main | 34.0625 | -118.2100 | pm2_5, pm10, no2, o3, co | CARB |
| ref_004 | Chicago Com Ed | 41.8781 | -87.6298 | pm2_5, no2, o3, co | USEPA |
| ref_005 | Houston Aldine | 29.9013 | -95.3256 | pm2_5, pm10, no2, o3 | TCEQ |
| ref_006 | Phoenix Central | 33.4484 | -112.0740 | pm2_5, pm10, no2, o3 | ADEQ |
| ref_007 | Denver CAMP | 39.7392 | -104.9847 | pm2_5, no2, o3, co | CDPHE |
| ref_008 | Seattle Beacon Hill | 47.5792 | -122.3067 | pm2_5, no2, o3 | Puget Sound Clean Air |
| ref_009 | Miami Kendall | 25.6880 | -80.3173 | pm2_5, no2, o3, co | FDEP |
| ref_010 | Boston Kenmore | 42.3489 | -71.0948 | pm2_5, no2, o3 | MADEP |

### Sensor Parameters Reference

| Parameter | Unit | Plausible Min | Plausible Max | Typical Range | NAAQS Threshold (if applicable) |
|-----------|------|---------------|---------------|--------------|----------------------------------|
| temperature | °C | -40 | 55 | -10 to 40 | — |
| humidity | % | 0 | 100 | 20 to 90 | — |
| pressure | hPa | 870 | 1085 | 980 to 1040 | — |
| wind_speed | m/s | 0 | 60 | 0 to 15 | — |
| wind_direction | degrees | 0 | 360 | 0 to 360 | — |
| pm2_5 | µg/m³ | 0 | 1000 | 0 to 50 | 35 (24h), 9.0 (annual) |
| pm10 | µg/m³ | 0 | 2000 | 0 to 100 | 150 (24h) |
| no2 | ppb | 0 | 500 | 0 to 60 | 100 (1h), 53 (annual) |
| o3 | ppb | 0 | 300 | 0 to 70 | 70 (8h) |
| co | ppm | 0 | 50 | 0 to 5 | 9 (8h), 35 (1h) |

### Sensor Models Reference

| Model | Manufacturer | Parameters | Drift Rate (per day) | Max Drift |
|-------|-------------|------------|---------------------|-----------|
| PurpleAir PA-II | PurpleAir | pm2_5, pm10 | 0.005 | 0.20 |
| MetOne BAM-1020 | Met One Instruments | pm2_5, pm10 | 0.002 | 0.10 |
| Teledyne T200 | Teledyne API | no2 | 0.004 | 0.15 |
| Thermo 49i | Thermo Fisher | o3 | 0.003 | 0.12 |
| Thermo 48i | Thermo Fisher | co | 0.005 | 0.25 |
| Vaisala PTB330 | Vaisala | pressure | 0.001 | 0.05 |
| RM Young 05103 | R.M. Young | wind_speed, wind_direction | 0.002 | 0.08 |
| Vaisala HMP155 | Vaisala | temperature, humidity | 0.002 | 0.10 |
| Aeroqual Series 500 | Aeroqual | no2, o3 | 0.006 | 0.25 |
| Plantower PMS5003 | Plantower | pm2_5, pm10 | 0.008 | 0.25 |

### Initial Stations (pre-seeded, 3 entries for testing)

| station_id | name | latitude | longitude | epa_region | sensors |
|-----------|------|----------|-----------|------------|---------|
| stn_alpha01 | Downtown Hub | 40.7400 | -73.9900 | 2 | temperature, humidity, pm2_5, no2 (all MetOne models) |
| stn_beta02 | Riverside | 40.7500 | -73.9700 | 2 | temperature, humidity, pm2_5, pm10, no2, o3 (mixed models) |
| stn_gamma03 | Industrial Corridor | 40.7200 | -73.9500 | 2 | pm2_5, pm10, no2, o3, co (PurpleAir + Thermo) |

All pre-seeded stations have sensors that are 80+ days since last calibration (drift_level already 0.03-0.04) — creating an immediate discoverable pattern for agents who check calibration_history or compare with nearby reference stations.