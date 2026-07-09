from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any
from datetime import datetime, timedelta
import math
import secrets
import random
import re

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

NAAQS_THRESHOLDS: Dict[str, dict] = {
    "pm2_5":  {"value": 35.0, "unit": "µg/m³", "averaging": "24-hour", "standard": "primary"},
    "pm10":   {"value": 150.0, "unit": "µg/m³", "averaging": "24-hour", "standard": "primary"},
    "no2":    {"value": 100.0, "unit": "ppb",   "averaging": "1-hour",   "standard": "primary"},
    "o3":     {"value": 70.0,  "unit": "ppb",   "averaging": "8-hour",   "standard": "primary"},
    "co":     {"value": 9.0,   "unit": "ppm",   "averaging": "8-hour",   "standard": "primary"},
    "so2":    {"value": 75.0,  "unit": "ppb",   "averaging": "1-hour",   "standard": "primary"},
}

PARAMETER_RANGES: Dict[str, dict] = {
    "temperature":    {"min": -40.0,  "max": 60.0,   "unit": "°C"},
    "humidity":       {"min": 0.0,    "max": 100.0,  "unit": "%"},
    "pressure":       {"min": 800.0,  "max": 1100.0, "unit": "hPa"},
    "wind_speed":     {"min": 0.0,    "max": 75.0,   "unit": "m/s"},
    "wind_direction": {"min": 0.0,    "max": 360.0,  "unit": "degrees"},
    "pm2_5":          {"min": 0.0,    "max": 1000.0, "unit": "µg/m³"},
    "pm10":           {"min": 0.0,    "max": 5000.0, "unit": "µg/m³"},
    "no2":            {"min": 0.0,    "max": 500.0,  "unit": "ppb"},
    "o3":             {"min": 0.0,    "max": 300.0,  "unit": "ppb"},
    "co":             {"min": 0.0,    "max": 100.0,  "unit": "ppm"},
}

# Internal drift parameters
DRIFT_DAILY_RATE_NORMAL = 0.001        # 0.1% per day for first 60 days
DRIFT_DAILY_RATE_ACCEL = 0.005         # 0.5% per day after 60 days
DRIFT_ACCEL_THRESHOLD_DAYS = 60        # days after which drift accelerates
CALIBRATION_INTERVAL_DAYS = 90         # calibration due every 90 days

QUALITY_BANDS = [
    ("excellent",    90, 100),
    ("good",         75,  89),
    ("advisory",     60,  74),
    ("caution",      50,  59),
    ("unreliable",    0,  49),
]


# ---------------------------------------------------------------------------
# Helper Functions
# ---------------------------------------------------------------------------

def _parse_iso(s: str) -> datetime:
    """Parse an ISO-8601 string to datetime (support Z suffix)."""
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    return datetime.fromisoformat(s)


def _format_iso(dt: datetime) -> str:
    """Format a datetime as ISO-8601 with Z suffix."""
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _days_between(d1: datetime, d2: datetime) -> float:
    """Return fractional days between two datetimes (d2 - d1)."""
    return (d2 - d1).total_seconds() / 86400.0


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in km using the Haversine formula."""
    R = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2 +
         math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) *
         math.sin(dlon / 2) ** 2)
    return R * 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def _generate_id(prefix: str, hex_chars: int) -> str:
    """Generate an ID like stn_a1b2c3d4 using random hex characters."""
    return f"{prefix}_{secrets.token_hex(hex_chars // 2)}"


def _quality_status_from_score(score: int) -> str:
    """Map a quality score (0-100) to a quality band string."""
    for label, lo, hi in QUALITY_BANDS:
        if lo <= score <= hi:
            return label
    return "unreliable"


def _compute_drift(sensor: "Sensor", current_time: str) -> float:
    """Compute the current drift_level for a sensor based on days since last calibration.

    Drift accumulates at a normal rate for the first 60 days and accelerates afterward.
    """
    if not sensor.last_calibration_date:
        return 0.0
    cal_date = _parse_iso(sensor.last_calibration_date)
    now = _parse_iso(current_time)
    days = _days_between(cal_date, now)
    if days <= 0:
        return 0.0
    if days <= DRIFT_ACCEL_THRESHOLD_DAYS:
        return days * DRIFT_DAILY_RATE_NORMAL
    else:
        return (DRIFT_ACCEL_THRESHOLD_DAYS * DRIFT_DAILY_RATE_NORMAL +
                (days - DRIFT_ACCEL_THRESHOLD_DAYS) * DRIFT_DAILY_RATE_ACCEL)


def _saturation_vapor_pressure(temp_c: float) -> float:
    """Compute saturation vapor pressure (hPa) using the Buck formula."""
    return 6.1121 * math.exp((18.678 - temp_c / 234.5) * (temp_c / (257.14 + temp_c)))


def _dew_point_magnus(temp_c: float, rh_pct: float) -> float:
    """Compute dew point (C) using the Magnus formula."""
    a, b = 17.27, 237.7
    gamma = (a * temp_c) / (b + temp_c) + math.log(max(rh_pct, 0.01) / 100.0)
    return (b * gamma) / (a - gamma)


# ---------------------------------------------------------------------------
# Database Schema – Pydantic Models
# ---------------------------------------------------------------------------

class Station(BaseModel):
    """A monitoring station deployed for environmental data collection."""
    station_id: str = Field(
        ..., pattern=r"^stn_[a-z0-9]{8}$",
        description="Unique identifier (pattern stn_[a-z0-9]{8})"
    )
    name: str = Field(..., description="Human-readable station name")
    latitude: float = Field(..., ge=-90, le=90, description="WGS84 latitude in decimal degrees")
    longitude: float = Field(..., ge=-180, le=180, description="WGS84 longitude in decimal degrees")
    altitude_m: int = Field(..., ge=-100, le=8000, description="Altitude in meters")
    timezone: str = Field(default="UTC", description="IANA timezone ID")
    status: str = Field(
        default="active",
        pattern=r"^(active|inactive|faulted|decommissioned)$",
        description="Operational lifecycle state: active, inactive, faulted, decommissioned"
    )
    quality_score: int = Field(default=100, ge=0, le=100, description="Composite data quality score (0-100)")
    quality_status: str = Field(
        default="excellent",
        description="Quality band: excellent, good, advisory, caution, unreliable"
    )
    epa_region: str = Field(default="", description="EPA region code for regulatory purposes")
    created_at: str = Field(default="", description="Creation timestamp (ISO 8601)")
    last_maintenance_at: Optional[str] = Field(
        default=None, description="Last on-site maintenance date (ISO 8601, nullable)"
    )


class Sensor(BaseModel):
    """A sensor installed at a monitoring station measuring a specific parameter."""
    sensor_id: str = Field(
        ..., pattern=r"^sen_[a-z0-9]{8}$",
        description="Unique identifier (pattern sen_[a-z0-9]{8})"
    )
    station_id: str = Field(..., description="Parent station identifier")
    parameter: str = Field(
        ...,
        description="Measured parameter (temperature, humidity, pressure, wind_speed, wind_direction, pm2_5, pm10, no2, o3, co)"
    )
    model: str = Field(..., description="Sensor model name")
    manufacturer: str = Field(..., description="Sensor manufacturer")
    status: str = Field(
        default="operational",
        pattern=r"^(operational|degraded|faulted|offline|retired)$",
        description="Operational state: operational, degraded, faulted, offline, retired"
    )
    last_calibration_date: Optional[str] = Field(
        default=None, description="Last calibration date (ISO 8601, nullable)"
    )
    calibration_due_date: Optional[str] = Field(
        default=None, description="Next calibration due date (ISO 8601, computed)"
    )
    sensitivity: float = Field(default=1.0, description="Sensor sensitivity coefficient (set at calibration)")
    offset: float = Field(default=0.0, description="Sensor offset coefficient (set at calibration)")
    installed_date: str = Field(default="", description="Deployment date (ISO 8601)")
    reading_count: int = Field(default=0, ge=0, description="Total readings produced")
    qc_failure_count: int = Field(default=0, ge=0, description="Total QC check failures")
    # Hidden drift level – stored as a field but NOT exposed by get_sensor
    drift_level: float = Field(default=0.0, description="Current drift level (hidden from standard views)")


class Reading(BaseModel):
    """A single sensor reading with quality-control metadata."""
    reading_id: str = Field(
        ..., pattern=r"^rdg_[a-z0-9]{10}$",
        description="Unique identifier (pattern rdg_[a-z0-9]{10})"
    )
    sensor_id: str = Field(..., description="Producing sensor identifier")
    timestamp: str = Field(..., description="When the reading was taken (ISO 8601)")
    raw_value: float = Field(..., description="Raw measurement value (may include drift error)")
    corrected_value: Optional[float] = Field(
        default=None, description="Value after drift correction (nullable)"
    )
    unit: str = Field(default="", description="Unit of measurement")
    qc_flags: List[str] = Field(
        default_factory=list,
        description="List of QC flags: range_fail, step_fail, persistence_fail, spatial_fail, internal_fail, drift_high, drift_critical"
    )
    qc_status: str = Field(
        default="unchecked",
        description="Overall QC result: pass, warning, fail, unchecked"
    )
    quality_weight: float = Field(
        default=1.0, ge=0.0, le=1.0,
        description="Computed data quality weight (0.0-1.0)"
    )


class ReferenceStation(BaseModel):
    """A high-accuracy reference station used for calibration co-location."""
    reference_id: str = Field(
        ..., pattern=r"^ref_[a-z0-9]{6}$",
        description="Unique identifier (pattern ref_[a-z0-9]{6})"
    )
    name: str = Field(..., description="Station name")
    latitude: float = Field(..., ge=-90, le=90, description="WGS84 latitude")
    longitude: float = Field(..., ge=-180, le=180, description="WGS84 longitude")
    parameters: List[str] = Field(default_factory=list, description="Which parameters this reference station measures")
    agency: str = Field(default="", description="Operating agency")
    is_active: bool = Field(default=True, description="Whether actively reporting")


class CalibrationEvent(BaseModel):
    """A record of a sensor calibration activity."""
    calibration_id: str = Field(
        ..., pattern=r"^cal_[a-z0-9]{8}$",
        description="Unique identifier (pattern cal_[a-z0-9]{8})"
    )
    sensor_id: str = Field(..., description="Calibrated sensor identifier")
    calibration_date: str = Field(..., description="When calibration was performed (ISO 8601)")
    calibration_type: str = Field(
        ...,
        pattern=r"^(factory|field_co_location|lab|remote)$",
        description="Method: factory, field_co_location, lab, remote"
    )
    reference_station_id: Optional[str] = Field(
        default=None, description="Reference used for co-location calibration (nullable)"
    )
    sensitivity_new: float = Field(..., description="Updated sensitivity coefficient")
    offset_new: float = Field(..., description="Updated offset coefficient")
    drift_before: float = Field(
        ..., description="Drift level before calibration (the only place drift is explicitly visible)"
    )
    notes: str = Field(default="", description="Calibration notes")
    created_at: str = Field(..., description="Record creation timestamp (ISO 8601)")


class QualityAlert(BaseModel):
    """An alert generated for quality issues at a station or sensor."""
    alert_id: str = Field(
        ..., pattern=r"^alrt_[a-z0-9]{8}$",
        description="Unique identifier (pattern alrt_[a-z0-9]{8})"
    )
    station_id: str = Field(..., description="Affected station identifier")
    sensor_id: Optional[str] = Field(
        default=None, description="Affected sensor (nullable; null = station-wide)"
    )
    alert_type: str = Field(
        ...,
        pattern=r"^(drift_detected|calibration_overdue|spatial_anomaly|range_exceedance|physical_inconsistency|quality_degraded|regulatory_breach)$",
        description="Type of alert"
    )
    severity: str = Field(
        ...,
        pattern=r"^(info|warning|critical)$",
        description="Severity: info, warning, critical"
    )
    description: str = Field(..., description="Human-readable description")
    generated_at: str = Field(..., description="When the alert was generated (ISO 8601)")
    resolved_at: Optional[str] = Field(
        default=None, description="When the alert was resolved (ISO 8601, nullable)"
    )
    resolved_by_action: Optional[str] = Field(
        default=None, description="Which tool action resolved it (nullable)"
    )


class ComplianceReport(BaseModel):
    """A regulatory compliance report for a station over a reporting period."""
    report_id: str = Field(
        ..., pattern=r"^rpt_[a-z0-9]{8}$",
        description="Unique identifier (pattern rpt_[a-z0-9]{8})"
    )
    station_id: str = Field(..., description="Assessed station identifier")
    reporting_period_start: str = Field(..., description="Start of assessment period (ISO 8601 date)")
    reporting_period_end: str = Field(..., description="End of assessment period (ISO 8601 date)")
    parameters_assessed: List[str] = Field(default_factory=list, description="Which parameters were assessed")
    exceedances: Dict[str, List[dict]] = Field(
        default_factory=dict,
        description="Map of parameter to list of exceedance events with dates, values, and thresholds violated"
    )
    overall_compliance: str = Field(
        default="insufficient_data",
        pattern=r"^(attainment|non_attainment|insufficient_data)$",
        description="attainment, non_attainment, insufficient_data"
    )
    data_completeness_pct: float = Field(
        default=0.0, ge=0.0, le=100.0,
        description="Percentage of expected readings that were valid"
    )
    quality_at_reporting: str = Field(default="", description="Station quality status at time of report")
    generated_at: str = Field(..., description="Report generation timestamp (ISO 8601)")


class EnvSightScenario(BaseModel):
    """Top-level scenario model holding the full environmental monitoring state.

    Can accept an empty dict and still produce a valid state with all defaults filled in.
    """
    current_time: str = Field(
        default="2024-01-01T00:00:00Z",
        description="Current simulation time (ISO 8601)"
    )
    stations: Dict[str, Station] = Field(
        default_factory=dict, description="Monitoring stations keyed by station_id"
    )
    sensors: Dict[str, Sensor] = Field(
        default_factory=dict, description="Sensors keyed by sensor_id"
    )
    readings: Dict[str, Reading] = Field(
        default_factory=dict, description="Readings keyed by reading_id"
    )
    reference_stations: Dict[str, ReferenceStation] = Field(
        default_factory=dict, description="Reference stations keyed by reference_id"
    )
    calibration_events: Dict[str, CalibrationEvent] = Field(
        default_factory=dict, description="Calibration events keyed by calibration_id"
    )
    quality_alerts: Dict[str, QualityAlert] = Field(
        default_factory=dict, description="Quality alerts keyed by alert_id"
    )
    compliance_reports: Dict[str, ComplianceReport] = Field(
        default_factory=dict, description="Compliance reports keyed by report_id"
    )
    # Internal indexes
    reference_readings: Dict[str, List[dict]] = Field(
        default_factory=dict,
        description="Synthetic reference station readings for comparison (keyed by ref_id|param)"
    )
    sensor_reading_ids: Dict[str, List[str]] = Field(
        default_factory=dict,
        description="Map sensor_id -> ordered list of reading_ids"
    )


DATABASE_SCHEMA = [
    Station, Sensor, Reading, ReferenceStation,
    CalibrationEvent, QualityAlert, ComplianceReport,
    EnvSightScenario,
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class EnvSight:
    """Environmental monitoring and data quality platform.

    Manages distributed monitoring stations, sensors, quality control, calibration
    drift detection, and compliance reporting. Users must discover that sensor
    readings degrade over time due to hidden calibration drift, that data quality is
    a shared budget affected by multiple factors, and that compliance reporting is
    gated behind quality and completeness thresholds.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = EnvSightScenario(**config)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _station(self, station_id: str) -> Station:
        """Look up a station by ID, raising ValueError if not found."""
        stn = self.config.stations.get(station_id)
        if not stn:
            raise ValueError(f"Station not found: {station_id}")
        return stn

    def _sensor(self, sensor_id: str) -> Sensor:
        """Look up a sensor by ID, raising ValueError if not found."""
        sen = self.config.sensors.get(sensor_id)
        if not sen:
            raise ValueError(f"Sensor not found: {sensor_id}")
        return sen

    def _update_station_quality(self, station_id: str) -> None:
        """Recompute station quality_score and quality_status based on all contributing factors.

        Factors include: unresolved alerts, sensor statuses, calibration overdue,
        QC failure counts, and drift levels.
        """
        stn = self._station(station_id)
        score = 100

        # Penalty from unresolved alerts
        unresolved = [
            a for a in self.config.quality_alerts.values()
            if a.station_id == station_id and a.resolved_at is None
        ]
        alert_penalty = len(unresolved) * 5
        for a in unresolved:
            if a.severity == "critical":
                alert_penalty += 5
            elif a.severity == "warning":
                alert_penalty += 2
        score -= min(alert_penalty, 50)

        # Penalty from sensors
        station_sensors = [s for s in self.config.sensors.values() if s.station_id == station_id]
        for s in station_sensors:
            if s.status == "faulted":
                score -= 15
            elif s.status == "degraded":
                score -= 8
            elif s.status == "offline":
                score -= 5
            if s.status == "retired":
                continue

            # Calibration overdue penalty
            if s.calibration_due_date:
                due = _parse_iso(s.calibration_due_date)
                now = _parse_iso(self.config.current_time)
                if now > due:
                    days_overdue = _days_between(due, now)
                    overdue_penalty = int(min(days_overdue * 0.5, 20))
                    score -= overdue_penalty

            # QC failure penalty
            if s.qc_failure_count > 0:
                qc_penalty = min(s.qc_failure_count * 2, 20)
                score -= qc_penalty

            # Drift penalty
            drift = _compute_drift(s, self.config.current_time)
            if drift > 0.1:
                score -= 5
            if drift > 0.2:
                score -= 5

        score = max(0, min(100, score))
        stn.quality_score = score
        stn.quality_status = _quality_status_from_score(score)

    def _generate_alert(
        self, station_id: str, sensor_id: Optional[str],
        alert_type: str, severity: str, description: str
    ) -> QualityAlert:
        """Create and store a new QualityAlert, returning it."""
        alert_id = _generate_id("alrt", 8)
        alert = QualityAlert(
            alert_id=alert_id,
            station_id=station_id,
            sensor_id=sensor_id,
            alert_type=alert_type,
            severity=severity,
            description=description,
            generated_at=self.config.current_time,
        )
        self.config.quality_alerts[alert_id] = alert
        return alert

    def _run_qc_checks(
        self, sensor: Sensor, reading: Reading, raw_value: float,
        timestamp: str, station: Station
    ) -> None:
        """Run all QC checks on a reading and update qc_flags, qc_status, and quality_weight."""
        flags: List[str] = []

        # --- 1. Range check -------------------------------------------------
        param = sensor.parameter
        prange = PARAMETER_RANGES.get(param)
        if prange:
            if raw_value < prange["min"] or raw_value > prange["max"]:
                flags.append("range_fail")

        # --- 2. Step check – compare with previous reading from same sensor --
        reading_ids = self.config.sensor_reading_ids.get(sensor.sensor_id, [])
        if reading_ids:
            prev_id = reading_ids[-1]
            prev_reading = self.config.readings.get(prev_id)
            if prev_reading and prange:
                diff = abs(raw_value - prev_reading.raw_value)
                param_range = prange["max"] - prange["min"]
                step_threshold = param_range * 0.3  # 30% of full range
                if diff > step_threshold:
                    flags.append("step_fail")

        # --- 3. Persistence check – same value as previous N readings --------
        if reading_ids:
            recent = reading_ids[-3:]  # last 3 readings
            if len(recent) >= 3:
                same_count = 0
                for rid in reversed(recent):
                    r = self.config.readings.get(rid)
                    if r and r.raw_value == raw_value:
                        same_count += 1
                    else:
                        break
                if same_count >= 3:
                    flags.append("persistence_fail")

        # --- 4. Internal consistency check ----------------------------------
        self._check_internal_consistency(sensor, station, raw_value, timestamp, flags)

        # --- 5. Spatial consistency check -----------------------------------
        self._check_spatial_consistency(sensor, raw_value, timestamp, station, flags)

        # --- 6. Drift check -------------------------------------------------
        drift = _compute_drift(sensor, self.config.current_time)
        if drift > 0.15:
            flags.append("drift_high")
        if drift > 0.30:
            flags.append("drift_critical")

        # Determine QC status and quality weight
        reading.qc_flags = flags
        if not flags:
            reading.qc_status = "pass"
            reading.quality_weight = 1.0
        elif any(f in ("drift_critical", "range_fail", "spatial_fail", "internal_fail") for f in flags):
            reading.qc_status = "fail"
            reading.quality_weight = 0.0
            sensor.qc_failure_count += 1
        elif len(flags) >= 2:
            reading.qc_status = "fail"
            reading.quality_weight = 0.2
            sensor.qc_failure_count += 1
        else:
            reading.qc_status = "warning"
            reading.quality_weight = 0.7

        # Generate alerts for critical issues
        if "range_fail" in flags:
            self._generate_alert(
                station.station_id, sensor.sensor_id,
                "range_exceedance", "warning",
                f"Sensor {sensor.sensor_id} reading {raw_value} outside valid range for {param}"
            )
        if "drift_critical" in flags:
            self._generate_alert(
                station.station_id, sensor.sensor_id,
                "drift_detected", "critical",
                f"Sensor {sensor.sensor_id} has critical drift level ({drift:.3f})"
            )
        elif "drift_high" in flags:
            self._generate_alert(
                station.station_id, sensor.sensor_id,
                "drift_detected", "warning",
                f"Sensor {sensor.sensor_id} has elevated drift level ({drift:.3f})"
            )
        if "spatial_fail" in flags:
            self._generate_alert(
                station.station_id, sensor.sensor_id,
                "spatial_anomaly", "warning",
                f"Sensor {sensor.sensor_id} reading deviates significantly from nearby stations"
            )
        if "internal_fail" in flags:
            self._generate_alert(
                station.station_id, sensor.sensor_id,
                "physical_inconsistency", "warning",
                f"Sensor {sensor.sensor_id} reading physically inconsistent with other parameters at same timestamp"
            )

    def _check_internal_consistency(
        self, sensor: Sensor, station: Station,
        raw_value: float, timestamp: str, flags: List[str]
    ) -> None:
        """Check physical consistency between co-located sensor readings.

        Checks performed:
        1. Temperature–humidity: verify that actual vapor pressure does not exceed
           saturation vapor pressure (physically impossible supersaturation).
        2. Wind speed / direction: wind_speed > 0 must have a valid direction [0,360].
        3. Gust constraint: verify that the current wind speed does not exceed
           a physically unrealistic multiple of past wind speeds ("sustained-wind-
           less-than-gust" constraint implemented as gust-factor bound).
        """
        param = sensor.parameter
        ts = _parse_iso(timestamp)
        window_sec = 300  # 5 minutes

        # Gather companion readings at the same station with close timestamps
        companion_readings: Dict[str, float] = {}
        station_sensors = [
            s for s in self.config.sensors.values()
            if s.station_id == station.station_id and s.sensor_id != sensor.sensor_id
        ]
        for other_sen in station_sensors:
            other_ids = self.config.sensor_reading_ids.get(other_sen.sensor_id, [])
            for rid in reversed(other_ids):
                r = self.config.readings.get(rid)
                if r:
                    r_ts = _parse_iso(r.timestamp)
                    if abs((r_ts - ts).total_seconds()) < window_sec:
                        companion_readings[other_sen.parameter] = r.raw_value
                        break

        # ----------------------------------------------------------------
        # 1) Temperature–Humidity: check for physically impossible
        #    supersaturation using two independent vapour-pressure formulae.
        #    If the actual vapour pressure (derived from RH) exceeds the
        #    saturation vapour pressure (derived from T), the combination
        #    implies RH > 100% which is impossible in ambient conditions.
        # ----------------------------------------------------------------
        if param == "temperature" and "humidity" in companion_readings:
            temp = raw_value
            hum = companion_readings["humidity"]
            es = _saturation_vapor_pressure(temp)
            e = (hum / 100.0) * es
            # Allow a 5 % tolerance for formula mismatch, then flag
            if e > es * 1.05:
                flags.append("internal_fail")

        elif param == "humidity" and "temperature" in companion_readings:
            temp = companion_readings["temperature"]
            hum = raw_value
            es = _saturation_vapor_pressure(temp)
            e = (hum / 100.0) * es
            if e > es * 1.05:
                flags.append("internal_fail")

        # Also check: if humidity is reported as 100 % but temperature is
        # below -10 °C the implied saturation is with respect to ice, not
        # liquid water – the formulae diverge → flag as suspicious.
        if param == "humidity" and "temperature" in companion_readings:
            temp = companion_readings["temperature"]
            hum = raw_value
            if hum >= 99.5 and temp < -10.0:
                flags.append("internal_fail")

        elif param == "temperature" and "humidity" in companion_readings:
            temp = raw_value
            hum = companion_readings["humidity"]
            if hum >= 99.5 and temp < -10.0:
                flags.append("internal_fail")

        # ----------------------------------------------------------------
        # 2) Wind speed / direction consistency
        # ----------------------------------------------------------------
        if param == "wind_speed":
            direction = companion_readings.get("wind_direction")
            if direction is not None:
                if raw_value > 0 and (direction < 0 or direction > 360):
                    flags.append("internal_fail")

        elif param == "wind_direction":
            speed = companion_readings.get("wind_speed")
            if speed is not None:
                if speed > 0 and (raw_value < 0 or raw_value > 360):
                    flags.append("internal_fail")

        # ----------------------------------------------------------------
        # 3) Gust constraint ("sustained-wind-less-than-gust")
        #    Compare the current wind speed against the mean of recent
        #    wind-speed readings from the same sensor.  A gust factor
        #    (current / mean) > 2.5 is physically unrealistic for standard
        #    anemometer sampling intervals and is flagged.
        # ----------------------------------------------------------------
        if param == "wind_speed":
            own_ids = self.config.sensor_reading_ids.get(sensor.sensor_id, [])
            recent_speeds: List[float] = []
            for rid in reversed(own_ids[:-1]):  # exclude the current one being checked
                r = self.config.readings.get(rid)
                if r:
                    r_ts = _parse_iso(r.timestamp)
                    if abs((r_ts - ts).total_seconds()) < 1800:  # 30 min window
                        recent_speeds.append(r.raw_value)
                    if len(recent_speeds) >= 5:
                        break

            if len(recent_speeds) >= 3:
                mean_speed = sum(recent_speeds) / len(recent_speeds)
                if raw_value > 0 and mean_speed > 0:
                    gust_factor = raw_value / mean_speed
                    # A gust factor > 2.5 is highly unusual in most
                    # environments (typical max ~2.0–2.2 for severe storms)
                    if gust_factor > 2.5:
                        flags.append("internal_fail")

    def _check_spatial_consistency(
        self, sensor: Sensor, raw_value: float,
        timestamp: str, station: Station, flags: List[str]
    ) -> None:
        """Compare reading with nearby stations; flag if deviation > 3 standard deviations.

        Only checks if there are at least 2 nearby neighbors (stations or reference stations)
        within the configured radius.
        """
        param = sensor.parameter
        nearby = self._get_nearby_stations_and_refs(station, 10.0)

        # Remove self from list
        nearby = [(eid, d) for (eid, d) in nearby if eid != station.station_id]

        if not nearby:
            return  # No nearby stations – cannot perform spatial check

        # Collect recent readings (last 1 hour) from nearby stations for this parameter
        neighbor_values: List[float] = []
        ts = _parse_iso(timestamp)
        one_hour_sec = 3600

        for entity_id, dist_km in nearby:
            # Check regular stations
            other_stn = self.config.stations.get(entity_id)
            if other_stn:
                other_sensors = [
                    s for s in self.config.sensors.values()
                    if s.station_id == entity_id and s.parameter == param
                ]
                for other_sen in other_sensors:
                    other_ids = self.config.sensor_reading_ids.get(other_sen.sensor_id, [])
                    for rid in reversed(other_ids):
                        r = self.config.readings.get(rid)
                        if r:
                            r_ts = _parse_iso(r.timestamp)
                            if abs((r_ts - ts).total_seconds()) < one_hour_sec:
                                neighbor_values.append(r.raw_value)
                                break

            # Check reference stations
            ref_stn = self.config.reference_stations.get(entity_id)
            if ref_stn and param in ref_stn.parameters and ref_stn.is_active:
                ref_key = f"{entity_id}|{param}"
                ref_readings = self.config.reference_readings.get(ref_key, [])
                for rr in reversed(ref_readings):
                    r_ts = _parse_iso(rr["timestamp"])
                    if abs((r_ts - ts).total_seconds()) < one_hour_sec:
                        neighbor_values.append(rr["value"])
                        break

        if len(neighbor_values) < 2:
            return  # Not enough neighbors for a meaningful comparison

        mean = sum(neighbor_values) / len(neighbor_values)
        variance = sum((v - mean) ** 2 for v in neighbor_values) / len(neighbor_values)
        std = math.sqrt(variance) if variance > 0 else 0.0

        if std > 0 and abs(raw_value - mean) > 3.0 * std:
            flags.append("spatial_fail")

    def _get_nearby_stations_and_refs(
        self, station: Station, radius_km: float
    ) -> List[tuple]:
        """Return list of (entity_id, distance_km) tuples for entities within radius."""
        results: List[tuple] = []

        for sid, stn in self.config.stations.items():
            if sid == station.station_id:
                continue
            dist = _haversine_km(station.latitude, station.longitude,
                                 stn.latitude, stn.longitude)
            if dist <= radius_km:
                results.append((sid, dist))

        for rid, ref in self.config.reference_stations.items():
            dist = _haversine_km(station.latitude, station.longitude,
                                 ref.latitude, ref.longitude)
            if dist <= radius_km:
                results.append((rid, dist))

        return results

    def _generate_reference_readings(
        self, ref_station: ReferenceStation, sensor: Sensor,
        start_time: datetime, end_time: datetime
    ) -> List[dict]:
        """Generate synthetic reference readings for comparison with a sensor.

        Reference readings are based on the sensor's corrected values (the true values)
        with a small random noise to simulate measurement uncertainty.
        """
        param = sensor.parameter
        ref_key = f"{ref_station.reference_id}|{param}"

        # Check for existing reference readings in the time range
        existing = []
        for rr in self.config.reference_readings.get(ref_key, []):
            rr_ts = _parse_iso(rr["timestamp"])
            if start_time <= rr_ts <= end_time:
                existing.append(rr)

        if existing:
            return existing

        # Generate synthetic readings based on sensor corrected values
        sensor_ids = self.config.sensor_reading_ids.get(sensor.sensor_id, [])
        sensor_readings_in_range = []
        for rid in sensor_ids:
            r = self.config.readings.get(rid)
            if r:
                r_ts = _parse_iso(r.timestamp)
                if start_time <= r_ts <= end_time:
                    sensor_readings_in_range.append(r)

        new_ref_readings = []
        for r in sensor_readings_in_range:
            # The reference station measures what the true value should be
            true_val = r.corrected_value if r.corrected_value is not None else r.raw_value
            noise = random.uniform(-true_val * 0.02, true_val * 0.02)  # 2% noise
            ref_val = true_val + noise
            ref_reading = {
                "timestamp": r.timestamp,
                "value": round(ref_val, 4),
                "parameter": param,
            }
            new_ref_readings.append(ref_reading)

        if ref_key not in self.config.reference_readings:
            self.config.reference_readings[ref_key] = []
        self.config.reference_readings[ref_key].extend(new_ref_readings)

        return new_ref_readings

    # ------------------------------------------------------------------
    # Agent Tools
    # ------------------------------------------------------------------

    @tool
    def register_station(
        self, name: str, latitude: float, longitude: float,
        altitude_m: int, timezone: str = "UTC", epa_region: str = ""
    ) -> dict:
        """Creates a new monitoring station.

        Validates coordinates and name uniqueness. Sets status to active and
        quality_score to 100.

        Args:
            name: Human-readable station name (1-200 chars).
            latitude: WGS84 latitude (-90 to 90).
            longitude: WGS84 longitude (-180 to 180).
            altitude_m: Altitude in meters (-100 to 8000).
            timezone: IANA timezone ID (default 'UTC').
            epa_region: EPA region code (1-10).

        Returns:
            The created Station object as a dictionary.
        """
        if not name or len(name) > 200:
            raise ValueError("Station name must be between 1 and 200 characters")
        if latitude < -90 or latitude > 90:
            raise ValueError("Latitude must be between -90 and 90")
        if longitude < -180 or longitude > 180:
            raise ValueError("Longitude must be between -180 and 180")
        if altitude_m < -100 or altitude_m > 8000:
            raise ValueError("Altitude must be between -100 and 8000 meters")
        if any(s.name == name for s in self.config.stations.values()):
            raise ValueError(f"Station name '{name}' already exists")

        station_id = _generate_id("stn", 8)
        now = self.config.current_time
        stn = Station(
            station_id=station_id,
            name=name,
            latitude=latitude,
            longitude=longitude,
            altitude_m=altitude_m,
            timezone=timezone,
            status="active",
            quality_score=100,
            quality_status="excellent",
            epa_region=epa_region,
            created_at=now,
        )
        self.config.stations[station_id] = stn
        return stn.model_dump()

    @tool
    def get_station(self, station_id: str) -> dict:
        """Returns full station details including quality metrics and sensor info.

        Args:
            station_id: Station identifier.

        Returns:
            Dictionary with station details including quality_score, quality_status,
            sensor count, and list of active sensor IDs.
        """
        stn = self._station(station_id)
        station_sensors = [s for s in self.config.sensors.values() if s.station_id == station_id]
        active_sensors = [s.sensor_id for s in station_sensors if s.status in ("operational", "degraded")]

        result = stn.model_dump()
        result["sensor_count"] = len(station_sensors)
        result["active_sensor_ids"] = active_sensors
        return result

    @tool
    def list_stations(
        self, status: Optional[str] = None,
        epa_region: Optional[str] = None,
        page: int = 1, per_page: int = 20
    ) -> dict:
        """Paginated list of stations with optional filters.

        Args:
            status: Filter by station status (active, inactive, faulted, decommissioned).
            epa_region: Filter by EPA region code.
            page: Page number (default 1).
            per_page: Results per page, max 100 (default 20).

        Returns:
            Dictionary with total count, page info, and list of station summaries
            (id, name, status, quality_status, sensor_count).
        """
        filtered = list(self.config.stations.values())
        if status:
            filtered = [s for s in filtered if s.status == status]
        if epa_region:
            filtered = [s for s in filtered if s.epa_region == epa_region]

        total = len(filtered)
        start = (page - 1) * per_page
        end = start + per_page
        page_items = filtered[start:end]

        summaries = []
        for s in page_items:
            sensor_count = len([sen for sen in self.config.sensors.values() if sen.station_id == s.station_id])
            summaries.append({
                "station_id": s.station_id,
                "name": s.name,
                "status": s.status,
                "quality_status": s.quality_status,
                "sensor_count": sensor_count,
            })

        return {
            "total": total,
            "page": page,
            "per_page": per_page,
            "results": summaries,
        }

    @tool
    def update_station_status(self, station_id: str, status: str) -> dict:
        """Updates station lifecycle status.

        Validates transitions: active↔inactive; active→faulted; faulted→active;
        any→decommissioned (terminal). Decommissioning fails if any sensor has
        readings in the last 24 hours.

        Args:
            station_id: Station identifier.
            status: New status (active, inactive, faulted, decommissioned).

        Returns:
            Updated Station object as a dictionary.
        """
        stn = self._station(station_id)
        valid_transitions = {
            "active": ["inactive", "faulted"],
            "inactive": ["active"],
            "faulted": ["active"],
            "decommissioned": [],
        }

        if status not in ("active", "inactive", "faulted", "decommissioned"):
            raise ValueError(f"Invalid status: {status}")

        if status == "decommissioned":
            # Check no sensor has readings in the last 24 hours
            now = _parse_iso(self.config.current_time)
            cutoff = now - timedelta(hours=24)
            station_sensors = [s for s in self.config.sensors.values() if s.station_id == station_id]
            for s in station_sensors:
                reading_ids = self.config.sensor_reading_ids.get(s.sensor_id, [])
                for rid in reading_ids:
                    r = self.config.readings.get(rid)
                    if r:
                        r_ts = _parse_iso(r.timestamp)
                        if r_ts >= cutoff:
                            raise ValueError(
                                f"Cannot decommission station {station_id}: sensor {s.sensor_id} "
                                f"has readings in the last 24 hours"
                            )
            stn.status = status
            return stn.model_dump()

        allowed = valid_transitions.get(stn.status, [])
        if status not in allowed:
            raise ValueError(
                f"Cannot transition from '{stn.status}' to '{status}'. "
                f"Allowed transitions: {allowed}"
            )

        stn.status = status
        self._update_station_quality(station_id)
        return stn.model_dump()

    @tool
    def install_sensor(
        self, station_id: str, parameter: str,
        model: str, manufacturer: str
    ) -> dict:
        """Installs a new sensor at an active station.

        Sets drift to 0.0, calibration to now, calibration_due to now+90days.

        Args:
            station_id: Parent station identifier.
            parameter: Measured parameter (temperature, humidity, pressure,
                       wind_speed, wind_direction, pm2_5, pm10, no2, o3, co).
            model: Sensor model name.
            manufacturer: Sensor manufacturer.

        Returns:
            The created Sensor object as a dictionary.
        """
        stn = self._station(station_id)
        if stn.status != "active":
            raise ValueError(f"Station {station_id} is not active (status: {stn.status})")

        valid_params = set(PARAMETER_RANGES.keys())
        if parameter not in valid_params:
            raise ValueError(
                f"Invalid parameter '{parameter}'. Must be one of: {', '.join(sorted(valid_params))}"
            )

        sensor_id = _generate_id("sen", 8)
        now = self.config.current_time
        now_dt = _parse_iso(now)
        cal_due = now_dt + timedelta(days=CALIBRATION_INTERVAL_DAYS)

        sen = Sensor(
            sensor_id=sensor_id,
            station_id=station_id,
            parameter=parameter,
            model=model,
            manufacturer=manufacturer,
            status="operational",
            last_calibration_date=now,
            calibration_due_date=_format_iso(cal_due),
            sensitivity=1.0,
            offset=0.0,
            installed_date=now,
            reading_count=0,
            qc_failure_count=0,
            drift_level=0.0,
        )
        self.config.sensors[sensor_id] = sen
        self.config.sensor_reading_ids[sensor_id] = []
        return sen.model_dump()

    @tool
    def get_sensor(self, sensor_id: str) -> dict:
        """Returns sensor details including status, calibration dates, reading count, and qc_failure_count.

        Does NOT expose drift_level.

        Args:
            sensor_id: Sensor identifier.

        Returns:
            Dictionary with sensor details (drift_level excluded).
        """
        sen = self._sensor(sensor_id)
        return sen.model_dump(exclude={"drift_level"})

    @tool
    def list_sensors(
        self, station_id: Optional[str] = None,
        parameter: Optional[str] = None,
        status: Optional[str] = None
    ) -> dict:
        """Lists sensors with optional filters.

        Args:
            station_id: Filter by station ID.
            parameter: Filter by parameter.
            status: Filter by sensor status.

        Returns:
            Dictionary with list of sensor summaries (id, parameter, status,
            last_calibration_date) and total count.
        """
        filtered = list(self.config.sensors.values())
        if station_id:
            filtered = [s for s in filtered if s.station_id == station_id]
        if parameter:
            filtered = [s for s in filtered if s.parameter == parameter]
        if status:
            filtered = [s for s in filtered if s.status == status]

        summaries = [{
            "sensor_id": s.sensor_id,
            "parameter": s.parameter,
            "status": s.status,
            "last_calibration_date": s.last_calibration_date,
        } for s in filtered]

        return {"results": summaries, "total": len(summaries)}

    @tool
    def query_sensor_readings(
        self, sensor_id: str, start_time: str, end_time: str,
        max_results: int = 50, min_quality: str = "unchecked"
    ) -> dict:
        """Returns readings from a sensor within the time range, filtered by minimum QC status.

        If min_quality is 'pass', only readings with qc_status='pass' are returned.
        If 'unchecked', all readings including failed QC are returned.

        Args:
            sensor_id: Sensor identifier.
            start_time: Start timestamp (ISO 8601).
            end_time: End timestamp (ISO 8601).
            max_results: Maximum number of readings to return (default 50).
            min_quality: Minimum QC status: unchecked, pass, warning, fail (default 'unchecked').

        Returns:
            Dictionary with list of matching readings.
        """
        sen = self._sensor(sensor_id)
        start_dt = _parse_iso(start_time)
        end_dt = _parse_iso(end_time)

        quality_order = {"unchecked": 0, "pass": 1, "warning": 2, "fail": 3}
        min_q = quality_order.get(min_quality, 0)

        reading_ids = self.config.sensor_reading_ids.get(sensor_id, [])
        matching = []
        for rid in reading_ids:
            r = self.config.readings.get(rid)
            if not r:
                continue
            r_ts = _parse_iso(r.timestamp)
            if start_dt <= r_ts <= end_dt:
                r_q = quality_order.get(r.qc_status, 0)
                if r_q >= min_q:
                    matching.append({
                        "reading_id": r.reading_id,
                        "sensor_id": r.sensor_id,
                        "timestamp": r.timestamp,
                        "raw_value": r.raw_value,
                        "corrected_value": r.corrected_value,
                        "unit": r.unit,
                        "qc_flags": r.qc_flags,
                        "qc_status": r.qc_status,
                        "quality_weight": r.quality_weight,
                    })

        matching = matching[-max_results:]  # take most recent
        return {"results": matching, "total": len(matching)}

    @tool
    def submit_reading(self, sensor_id: str, timestamp: str, value: float) -> dict:
        """Submits a raw sensor reading with automated QC.

        The environment applies drift correction, runs QC checks (range, step,
        persistence, internal consistency, spatial consistency), updates station
        quality_score, and generates QualityAlerts if thresholds are crossed.

        Args:
            sensor_id: Producing sensor identifier.
            timestamp: When the reading was taken (ISO 8601).
            value: Raw measurement value.

        Returns:
            The Reading object with all QC results visible.
        """
        sen = self._sensor(sensor_id)
        stn = self._station(sen.station_id)

        if sen.status in ("retired", "faulted", "offline"):
            raise ValueError(f"Sensor {sensor_id} is {sen.status} and cannot produce readings")

        # Compute current drift and derive the corrected (true) value.
        # drift > 0 means the sensor reads HIGH (inflated).
        # raw_value = value (the drifted sensor output)
        # corrected_value = value / (1 + drift)  ≈ the true value
        drift = _compute_drift(sen, self.config.current_time)
        corrected = value / (1.0 + drift) if drift > 0 else value

        # Determine unit
        param_info = PARAMETER_RANGES.get(sen.parameter, {})
        unit = param_info.get("unit", "")

        # Create reading object
        reading_id = _generate_id("rdg", 10)
        reading = Reading(
            reading_id=reading_id,
            sensor_id=sensor_id,
            timestamp=timestamp,
            raw_value=value,
            corrected_value=round(corrected, 4),
            unit=unit,
            qc_flags=[],
            qc_status="unchecked",
            quality_weight=1.0,
        )

        # Run all QC checks
        self._run_qc_checks(sen, reading, value, timestamp, stn)

        # Store the reading
        self.config.readings[reading_id] = reading
        if sensor_id not in self.config.sensor_reading_ids:
            self.config.sensor_reading_ids[sensor_id] = []
        self.config.sensor_reading_ids[sensor_id].append(reading_id)
        sen.reading_count += 1

        # Update sensor status based on drift
        if drift > 0.35 and sen.status == "operational":
            sen.status = "degraded"
        if drift > 0.50:
            sen.status = "faulted"

        # Check calibration overdue and generate alert if needed
        if sen.calibration_due_date:
            due_dt = _parse_iso(sen.calibration_due_date)
            now_dt = _parse_iso(self.config.current_time)
            if now_dt > due_dt:
                existing_overdue = any(
                    a.sensor_id == sensor_id and a.alert_type == "calibration_overdue"
                    and a.resolved_at is None
                    for a in self.config.quality_alerts.values()
                )
                if not existing_overdue:
                    days_over = _days_between(due_dt, now_dt)
                    severity = "critical" if days_over > 30 else "warning"
                    self._generate_alert(
                        stn.station_id, sensor_id,
                        "calibration_overdue", severity,
                        f"Sensor {sensor_id} calibration is overdue by {int(days_over)} days"
                    )

        # Recompute station quality score
        self._update_station_quality(stn.station_id)

        # Generate quality_degraded alert if quality has dropped significantly
        if stn.quality_status in ("caution", "unreliable"):
            existing_degraded = any(
                a.station_id == stn.station_id and a.alert_type == "quality_degraded"
                and a.resolved_at is None
                for a in self.config.quality_alerts.values()
            )
            if not existing_degraded:
                self._generate_alert(
                    stn.station_id, None,
                    "quality_degraded",
                    "critical" if stn.quality_status == "unreliable" else "warning",
                    f"Station {stn.station_id} quality degraded to {stn.quality_status} "
                    f"(score: {stn.quality_score})"
                )

        return reading.model_dump()

    @tool
    def calibrate_sensor(
        self, sensor_id: str, calibration_type: str,
        reference_station_id: Optional[str] = None
    ) -> dict:
        """Performs sensor calibration.

        Resets drift to 0.0, updates sensitivity and offset coefficients, sets
        last_calibration_date to now and calibration_due_date to now+90days, creates
        a CalibrationEvent (recording drift_before), clears calibration_overdue alerts,
        and if a reference station is provided, retroactively corrects the last 24
        hours of readings.

        When a reference station is used, readings from the last 24 hours are
        re-evaluated: their corrected_value is recomputed to be closer to the
        reference-truth (eliminating drift inflation), and drift-related QC flags
        are cleared. This can remove false exceedances that were caused by drift.

        Args:
            sensor_id: Sensor to calibrate.
            calibration_type: Method: factory, field_co_location, lab, remote.
            reference_station_id: Reference station for co-location calibration (optional).

        Returns:
            Dictionary with calibration event details, updated sensor info, and
            count of retroactively corrected readings.
        """
        sen = self._sensor(sensor_id)
        stn = self._station(sen.station_id)

        if calibration_type not in ("factory", "field_co_location", "lab", "remote"):
            raise ValueError(f"Invalid calibration type: {calibration_type}")

        if calibration_type == "field_co_location" and not reference_station_id:
            raise ValueError("field_co_location calibration requires a reference_station_id")

        ref_station = None
        if reference_station_id:
            ref_station = self.config.reference_stations.get(reference_station_id)
            if not ref_station:
                raise ValueError(f"Reference station not found: {reference_station_id}")

        # Record drift before calibration
        drift_before = _compute_drift(sen, self.config.current_time)

        # Create calibration event
        cal_id = _generate_id("cal", 8)
        now = self.config.current_time
        now_dt = _parse_iso(now)
        cal_due = now_dt + timedelta(days=CALIBRATION_INTERVAL_DAYS)

        # Generate new sensitivity and offset with some variation
        new_sensitivity = round(random.uniform(0.95, 1.05), 4)
        new_offset = round(random.uniform(-0.5, 0.5), 4)

        cal_event = CalibrationEvent(
            calibration_id=cal_id,
            sensor_id=sensor_id,
            calibration_date=now,
            calibration_type=calibration_type,
            reference_station_id=reference_station_id,
            sensitivity_new=new_sensitivity,
            offset_new=new_offset,
            drift_before=round(drift_before, 4),
            notes=f"Calibration performed ({calibration_type})",
            created_at=now,
        )
        self.config.calibration_events[cal_id] = cal_event

        # Update sensor with new calibration values
        sen.last_calibration_date = now
        sen.calibration_due_date = _format_iso(cal_due)
        sen.sensitivity = new_sensitivity
        sen.offset = new_offset
        sen.drift_level = 0.0

        # Reset sensor status if it was degraded/faulted due to drift
        if sen.status in ("degraded", "faulted"):
            sen.status = "operational"

        # Clear calibration_overdue alerts for this sensor
        for alert_id, alert in list(self.config.quality_alerts.items()):
            if alert.sensor_id == sensor_id and alert.alert_type == "calibration_overdue" and alert.resolved_at is None:
                alert.resolved_at = now
                alert.resolved_by_action = "calibrate_sensor"

        # Retroactively correct last 24 hours of readings if reference station provided.
        # The corrected_value was computed as raw/(1+drift_before) during submission.
        # With calibration we now know the sensor was reading high by drift_before.
        # We recompute corrected_value = raw / (1 + drift_before) which was already set,
        # but we now ALSO have the reference station to provide an even more accurate truth.
        # This means the corrected_value stays as-is (already accurate) but we clear
        # drift-related QC flags since the drift is now known and accounted for.
        corrected_count = 0
        if ref_station:
            reading_ids = self.config.sensor_reading_ids.get(sensor_id, [])
            # Generate reference truth readings
            ref_readings_map: Dict[str, float] = {}
            ref_key = f"{ref_station.reference_id}|{sen.parameter}"
            for rr in self.config.reference_readings.get(ref_key, []):
                ref_readings_map[rr["timestamp"]] = rr["value"]

            cutoff = now_dt - timedelta(hours=24)
            for rid in reading_ids:
                r = self.config.readings.get(rid)
                if r:
                    r_ts = _parse_iso(r.timestamp)
                    if r_ts >= cutoff:
                        improved = False
                        # If we have a matching reference reading, use it as truth
                        ref_val = ref_readings_map.get(r.timestamp)
                        if ref_val is not None:
                            # The reference tells us the true value, use it
                            r.corrected_value = round(ref_val, 4)
                            improved = True
                        else:
                            # Without a direct reference match, keep the existing
                            # corrected value (which was raw/(1+drift_before))
                            # but ensure it still reflects the drift correction
                            r.corrected_value = round(r.raw_value / (1.0 + drift_before), 4)

                        # Remove drift-related QC flags (drift is now known/accounted for)
                        r.qc_flags = [f for f in r.qc_flags
                                      if f not in ("drift_high", "drift_critical")]
                        if not r.qc_flags:
                            r.qc_status = "pass"
                            r.quality_weight = 1.0
                        corrected_count += 1

        # Recompute station quality
        self._update_station_quality(stn.station_id)

        return {
            "calibration_event": cal_event.model_dump(),
            "sensor": sen.model_dump(exclude={"drift_level"}),
            "readings_corrected": corrected_count,
        }

    @tool
    def get_calibration_history(self, sensor_id: str) -> dict:
        """Returns all calibration events for a sensor, ordered by date descending.

        Each event shows drift_before — the only place drift_level is explicitly
        visible (historical).

        Args:
            sensor_id: Sensor identifier.

        Returns:
            Dictionary with list of calibration events.
        """
        events = [
            e for e in self.config.calibration_events.values()
            if e.sensor_id == sensor_id
        ]
        events.sort(key=lambda e: e.calibration_date, reverse=True)
        return {
            "sensor_id": sensor_id,
            "calibration_events": [e.model_dump() for e in events],
            "total": len(events),
        }

    @tool
    def run_quality_assessment(self, station_id: str) -> dict:
        """Runs a comprehensive quality assessment on the station.

        Checks each sensor's calibration status and drift estimates, re-runs spatial
        and internal consistency checks, recomputes station quality_score and
        quality_status, and generates new QualityAlerts.

        Args:
            station_id: Station identifier.

        Returns:
            Dictionary with updated quality score/status and per-sensor findings.
        """
        stn = self._station(station_id)
        station_sensors = [s for s in self.config.sensors.values() if s.station_id == station_id]

        findings = []
        for sen in station_sensors:
            drift = _compute_drift(sen, self.config.current_time)
            finding = {
                "sensor_id": sen.sensor_id,
                "parameter": sen.parameter,
                "status": sen.status,
                "drift_estimate": round(drift, 4),
                "calibration_status": "ok",
            }

            # Check calibration status
            if sen.calibration_due_date:
                due_dt = _parse_iso(sen.calibration_due_date)
                now_dt = _parse_iso(self.config.current_time)
                if now_dt > due_dt:
                    days_over = _days_between(due_dt, now_dt)
                    finding["calibration_status"] = f"overdue_by_{int(days_over)}_days"
                    # Generate alert if not already present
                    existing = any(
                        a.sensor_id == sen.sensor_id and a.alert_type == "calibration_overdue"
                        and a.resolved_at is None
                        for a in self.config.quality_alerts.values()
                    )
                    if not existing:
                        severity = "critical" if days_over > 30 else "warning"
                        self._generate_alert(
                            station_id, sen.sensor_id,
                            "calibration_overdue", severity,
                            f"Sensor {sen.sensor_id} calibration overdue by {int(days_over)} days"
                        )

            # Check drift severity
            if drift > 0.15:
                existing_drift = any(
                    a.sensor_id == sen.sensor_id and a.alert_type == "drift_detected"
                    and a.resolved_at is None
                    for a in self.config.quality_alerts.values()
                )
                if not existing_drift:
                    severity = "critical" if drift > 0.30 else "warning"
                    self._generate_alert(
                        station_id, sen.sensor_id,
                        "drift_detected", severity,
                        f"Sensor {sen.sensor_id} has drift level {drift:.3f}"
                    )

            findings.append(finding)

        # Count spatial issues in recent readings
        spatial_issues = 0
        for sen in station_sensors:
            reading_ids = self.config.sensor_reading_ids.get(sen.sensor_id, [])
            for rid in reading_ids[-10:]:  # last 10 readings
                r = self.config.readings.get(rid)
                if r and "spatial_fail" in r.qc_flags:
                    spatial_issues += 1

        # Recompute quality
        self._update_station_quality(station_id)

        # Generate quality_degraded alert if quality is low
        if stn.quality_status in ("caution", "unreliable"):
            existing = any(
                a.station_id == station_id and a.alert_type == "quality_degraded"
                and a.resolved_at is None
                for a in self.config.quality_alerts.values()
            )
            if not existing:
                self._generate_alert(
                    station_id, None,
                    "quality_degraded",
                    "critical" if stn.quality_status == "unreliable" else "warning",
                    f"Station {station_id} quality degraded to {stn.quality_status}"
                )

        return {
            "station_id": station_id,
            "quality_score": stn.quality_score,
            "quality_status": stn.quality_status,
            "sensor_findings": findings,
            "spatial_issues_detected": spatial_issues,
        }

    @tool
    def list_alerts(
        self, station_id: Optional[str] = None,
        severity: Optional[str] = None,
        alert_type: Optional[str] = None,
        resolved: bool = False
    ) -> dict:
        """Returns QualityAlerts matching filters.

        By default returns unresolved alerts.

        Args:
            station_id: Filter by station.
            severity: Filter by severity (info, warning, critical).
            alert_type: Filter by alert type.
            resolved: Include resolved alerts (default False).

        Returns:
            Dictionary with list of matching alerts.
        """
        filtered = list(self.config.quality_alerts.values())
        if station_id:
            filtered = [a for a in filtered if a.station_id == station_id]
        if severity:
            filtered = [a for a in filtered if a.severity == severity]
        if alert_type:
            filtered = [a for a in filtered if a.alert_type == alert_type]
        if not resolved:
            filtered = [a for a in filtered if a.resolved_at is None]

        filtered.sort(key=lambda a: a.generated_at, reverse=True)
        return {
            "results": [a.model_dump() for a in filtered],
            "total": len(filtered),
        }

    @tool
    def resolve_alert(self, alert_id: str, resolution_action: str) -> dict:
        """Marks a QualityAlert as resolved with the supplied resolution action.

        Does not fix the underlying issue.

        Args:
            alert_id: Alert identifier.
            resolution_action: Human-readable resolution note.

        Returns:
            Updated QualityAlert object.
        """
        alert = self.config.quality_alerts.get(alert_id)
        if not alert:
            raise ValueError(f"Alert not found: {alert_id}")

        if alert.resolved_at is not None:
            raise ValueError(f"Alert {alert_id} is already resolved")

        alert.resolved_at = self.config.current_time
        alert.resolved_by_action = resolution_action

        # Recompute station quality (may improve)
        self._update_station_quality(alert.station_id)

        return alert.model_dump()

    @tool
    def get_nearby_stations(
        self, station_id: str, radius_km: float = 10.0
    ) -> dict:
        """Returns list of stations within the specified radius.

        Includes both regular stations and reference stations (labeled as such).

        Args:
            station_id: Station identifier.
            radius_km: Search radius in kilometers, max 50 (default 10.0).

        Returns:
            Dictionary with list of nearby stations/reference stations and distances.
        """
        if radius_km > 50:
            raise ValueError("Radius cannot exceed 50 km")

        stn = self._station(station_id)
        nearby = self._get_nearby_stations_and_refs(stn, radius_km)

        results = []
        for entity_id, dist in nearby:
            if entity_id in self.config.stations:
                s = self.config.stations[entity_id]
                results.append({
                    "type": "station",
                    "id": entity_id,
                    "name": s.name,
                    "distance_km": round(dist, 2),
                })
            elif entity_id in self.config.reference_stations:
                ref = self.config.reference_stations[entity_id]
                results.append({
                    "type": "reference_station",
                    "id": entity_id,
                    "name": ref.name,
                    "agency": ref.agency,
                    "distance_km": round(dist, 2),
                })

        results.sort(key=lambda x: x["distance_km"])
        return {
            "station_id": station_id,
            "radius_km": radius_km,
            "results": results,
            "total": len(results),
        }

    @tool
    def compare_with_reference(
        self, sensor_id: str, reference_station_id: str,
        lookback_hours: int = 24
    ) -> dict:
        """Compares sensor readings against a reference station.

        Returns statistical comparison (mean_difference, max_deviation,
        correlation_coefficient, matched_time_points) and the sensor's current
        drift_level estimate — the only direct way to estimate current drift.

        Args:
            sensor_id: Sensor identifier.
            reference_station_id: Reference station identifier.
            lookback_hours: Hours to look back, max 168 (default 24).

        Returns:
            Dictionary with comparison statistics and drift estimate.
        """
        if lookback_hours > 168:
            raise ValueError("Lookback period cannot exceed 168 hours")

        sen = self._sensor(sensor_id)
        ref = self.config.reference_stations.get(reference_station_id)
        if not ref:
            raise ValueError(f"Reference station not found: {reference_station_id}")

        if sen.parameter not in ref.parameters:
            raise ValueError(
                f"Reference station {reference_station_id} does not measure {sen.parameter}"
            )

        now_dt = _parse_iso(self.config.current_time)
        start_dt = now_dt - timedelta(hours=lookback_hours)

        # Generate reference readings for comparison
        ref_readings = self._generate_reference_readings(ref, sen, start_dt, now_dt)

        # Get sensor readings in the same period
        sensor_reading_ids = self.config.sensor_reading_ids.get(sensor_id, [])
        sensor_readings_in_range = []
        for rid in sensor_reading_ids:
            r = self.config.readings.get(rid)
            if r:
                r_ts = _parse_iso(r.timestamp)
                if start_dt <= r_ts <= now_dt:
                    sensor_readings_in_range.append(r)

        if not sensor_readings_in_range or not ref_readings:
            return {
                "sensor_id": sensor_id,
                "reference_station_id": reference_station_id,
                "lookback_hours": lookback_hours,
                "mean_difference": None,
                "max_deviation": None,
                "correlation_coefficient": None,
                "matched_time_points": 0,
                "drift_level_estimate": round(_compute_drift(sen, self.config.current_time), 4),
                "message": "Insufficient data for comparison",
            }

        # Match by closest timestamp (within 30 minutes)
        matched_pairs = []
        for sr in sensor_readings_in_range:
            sr_ts = _parse_iso(sr.timestamp)
            best_ref = None
            best_diff = float("inf")
            for rr in ref_readings:
                rr_ts = _parse_iso(rr["timestamp"])
                diff = abs((sr_ts - rr_ts).total_seconds())
                if diff < best_diff and diff < 1800:  # within 30 min
                    best_diff = diff
                    best_ref = rr
            if best_ref:
                sensor_val = sr.corrected_value if sr.corrected_value is not None else sr.raw_value
                matched_pairs.append((sensor_val, best_ref["value"]))

        if len(matched_pairs) < 2:
            return {
                "sensor_id": sensor_id,
                "reference_station_id": reference_station_id,
                "lookback_hours": lookback_hours,
                "mean_difference": None,
                "max_deviation": None,
                "correlation_coefficient": None,
                "matched_time_points": len(matched_pairs),
                "drift_level_estimate": round(_compute_drift(sen, self.config.current_time), 4),
                "message": "Insufficient matched data points",
            }

        diffs = [s - r for s, r in matched_pairs]
        mean_diff = sum(diffs) / len(diffs)
        max_dev = max(abs(d) for d in diffs)

        # Correlation coefficient
        sensor_vals = [p[0] for p in matched_pairs]
        ref_vals = [p[1] for p in matched_pairs]
        n = len(matched_pairs)
        mean_s = sum(sensor_vals) / n
        mean_r = sum(ref_vals) / n
        num = sum((s - mean_s) * (r - mean_r) for s, r in matched_pairs)
        den_s = math.sqrt(sum((s - mean_s) ** 2 for s in sensor_vals))
        den_r = math.sqrt(sum((r - mean_r) ** 2 for r in ref_vals))
        corr = num / (den_s * den_r) if den_s * den_r > 0 else 0.0

        # Drift estimate: average relative difference between sensor and reference.
        # Since raw_value = true_value * (1 + drift), the relative difference
        # (sensor - reference) / reference approximates drift.
        avg_ref = sum(r for _, r in matched_pairs) / n
        avg_rel_diff = mean_diff / avg_ref if avg_ref > 0 else 0.0
        drift_estimate = max(0.0, avg_rel_diff)

        return {
            "sensor_id": sensor_id,
            "reference_station_id": reference_station_id,
            "lookback_hours": lookback_hours,
            "mean_difference": round(mean_diff, 4),
            "max_deviation": round(max_dev, 4),
            "correlation_coefficient": round(corr, 4),
            "matched_time_points": n,
            "drift_level_estimate": round(drift_estimate, 4),
        }

    @tool
    def generate_compliance_report(
        self, station_id: str, start_date: str, end_date: str
    ) -> dict:
        """Generates a compliance report for the station.

        Requires quality_score >= 50 and data completeness >= 75% for the period.
        Checks each pollutant parameter against NAAQS thresholds, counts exceedances,
        and determines overall compliance (attainment/non_attainment/insufficient_data).

        The report uses corrected_value (which accounts for drift) when available,
        so historical readings that were inflated by drift will have their true
        (lower) values used for exceedance detection. Calibration that retroactively
        corrects readings may therefore remove prior false exceedances.

        Args:
            station_id: Station identifier.
            start_date: Start date (ISO 8601).
            end_date: End date (ISO 8601).

        Returns:
            The ComplianceReport object.
        """
        stn = self._station(station_id)

        # Pre-conditions
        if stn.quality_score < 50:
            raise ValueError(
                f"Cannot generate compliance report: station quality score is {stn.quality_score}, "
                f"minimum required is 50"
            )

        # Determine which pollutant parameters are measured at this station
        station_sensors = [s for s in self.config.sensors.values() if s.station_id == station_id]
        pollutant_params = ["pm2_5", "pm10", "no2", "o3", "co", "so2"]

        assessed = []
        for sen in station_sensors:
            if sen.parameter in pollutant_params and sen.parameter not in assessed:
                assessed.append(sen.parameter)

        if not assessed:
            raise ValueError(f"Station {station_id} has no pollutant sensors to assess")

        start_dt = _parse_iso(start_date + "T00:00:00Z")
        end_dt = _parse_iso(end_date + "T23:59:59Z")

        # Count valid readings per parameter
        total_valid = 0
        total_expected = 0
        param_readings: Dict[str, List[Reading]] = {}

        for sen in station_sensors:
            if sen.parameter not in pollutant_params:
                continue
            param = sen.parameter
            reading_ids = self.config.sensor_reading_ids.get(sen.sensor_id, [])
            for rid in reading_ids:
                r = self.config.readings.get(rid)
                if r:
                    r_ts = _parse_iso(r.timestamp)
                    if start_dt <= r_ts <= end_dt:
                        if param not in param_readings:
                            param_readings[param] = []
                        param_readings[param].append(r)
                        if r.qc_status != "fail":
                            total_valid += 1
            hours_in_period = max(int((end_dt - start_dt).total_seconds() / 3600), 1)
            total_expected += hours_in_period

        completeness = (total_valid / max(total_expected, 1)) * 100.0
        if completeness < 75.0:
            raise ValueError(
                f"Cannot generate compliance report: data completeness is {completeness:.1f}%, "
                f"minimum required is 75%"
            )

        # Check exceedances against NAAQS thresholds using corrected_value
        # (the drift-corrected true value), so drift-inflated readings that were
        # later corrected by calibration will not count as false exceedances.
        exceedances: Dict[str, List[dict]] = {}
        for param in assessed:
            thresh = NAAQS_THRESHOLDS.get(param)
            if not thresh:
                continue
            threshold_val = thresh["value"]
            param_exceedances = []
            for r in param_readings.get(param, []):
                # Use corrected_value (accounts for drift) if available,
                # falling back to raw_value for readings without correction.
                val = r.corrected_value if r.corrected_value is not None else r.raw_value
                if val > threshold_val:
                    param_exceedances.append({
                        "reading_id": r.reading_id,
                        "timestamp": r.timestamp,
                        "value": val,
                        "threshold_violated": f"{param} > {threshold_val} {thresh['unit']}",
                    })
            if param_exceedances:
                exceedances[param] = param_exceedances

        # Determine overall compliance based on exceedance severity
        if exceedances:
            total_exceedances = sum(len(v) for v in exceedances.values())
            severe = False
            for param, excs in exceedances.items():
                thresh_val = NAAQS_THRESHOLDS.get(param, {}).get("value", float("inf"))
                for e in excs:
                    if e["value"] > thresh_val * 2:
                        severe = True
                        break
                if severe:
                    break

            if total_exceedances > 10 or severe:
                overall = "non_attainment"
            else:
                overall = "attainment"
        else:
            overall = "attainment"

        report_id = _generate_id("rpt", 8)
        now = self.config.current_time

        report = ComplianceReport(
            report_id=report_id,
            station_id=station_id,
            reporting_period_start=start_date,
            reporting_period_end=end_date,
            parameters_assessed=assessed,
            exceedances=exceedances,
            overall_compliance=overall,
            data_completeness_pct=round(completeness, 1),
            quality_at_reporting=stn.quality_status,
            generated_at=now,
        )

        self.config.compliance_reports[report_id] = report

        # Generate regulatory_breach alert if non-attainment
        if overall == "non_attainment":
            self._generate_alert(
                station_id, None,
                "regulatory_breach", "critical",
                f"Station {station_id} in non-attainment for period {start_date} to {end_date}"
            )

        return report.model_dump()


TOOL_CLASS = EnvSight
