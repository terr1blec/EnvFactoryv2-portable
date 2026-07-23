"""
EnvSight — Environmental Monitoring and Data Quality Platform

A platform managing a network of distributed monitoring stations with sensors
for air quality and meteorological parameters. Hidden mechanics include sensor
calibration drift, spatial/temporal/physical consistency checks, and a shared
quality score budget that gates regulatory compliance reporting.
"""

import math
import random as _random
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field
from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Helper constants
# ---------------------------------------------------------------------------

PARAM_UNITS = {
    "temperature": "°C",
    "humidity": "%",
    "pressure": "hPa",
    "wind_speed": "m/s",
    "wind_direction": "degrees",
    "pm2_5": "µg/m³",
    "pm10": "µg/m³",
    "no2": "ppb",
    "o3": "ppb",
    "co": "ppm",
}

PARAM_PLAUSIBLE = {
    "temperature": (-40.0, 55.0),
    "humidity": (0.0, 100.0),
    "pressure": (870.0, 1085.0),
    "wind_speed": (0.0, 60.0),
    "wind_direction": (0.0, 360.0),
    "pm2_5": (0.0, 1000.0),
    "pm10": (0.0, 2000.0),
    "no2": (0.0, 500.0),
    "o3": (0.0, 300.0),
    "co": (0.0, 50.0),
}

NAAQS_THRESHOLDS = {
    "pm2_5": {"24h": 35.0, "annual": 9.0},
    "pm10": {"24h": 150.0},
    "no2": {"1h": 100.0, "annual": 53.0},
    "o3": {"8h": 0.070},
    "co": {"8h": 9.0, "1h": 35.0},
}

POLLUTANT_PARAMS = {"pm2_5", "pm10", "no2", "o3", "co"}

# Default drift rates per model (per day) — sorted deterministically
MODEL_DRIFT_RATES = {
    "Aeroqual Series 500": 0.006,
    "MetOne BAM-1020": 0.002,
    "Plantower PMS5003": 0.008,
    "PurpleAir PA-II": 0.005,
    "RM Young 05103": 0.002,
    "Teledyne T200": 0.004,
    "Thermo 48i": 0.005,
    "Thermo 49i": 0.003,
    "Vaisala HMP155": 0.002,
    "Vaisala PTB330": 0.001,
}


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Haversine distance between two WGS84 points in kilometres."""
    R = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return R * c


def _valid_transition(current: str, target: str) -> bool:
    """Check if station status transition is valid."""
    allowed = {
        "active": {"inactive", "faulted", "decommissioned"},
        "inactive": {"active", "decommissioned"},
        "faulted": {"active", "decommissioned"},
        "decommissioned": set(),
    }
    return target in allowed.get(current, set())


def _parse_iso(dt_str: str) -> datetime:
    """Parse ISO 8601 string to datetime (UTC)."""
    dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _format_iso(dt: datetime) -> str:
    """Format datetime to ISO 8601 string."""
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _quality_band(score: int) -> str:
    if score >= 90:
        return "excellent"
    elif score >= 70:
        return "good"
    elif score >= 50:
        return "advisory"
    elif score >= 30:
        return "caution"
    else:
        return "unreliable"


def _sensor_drift_rate(sensor_model: str) -> float:
    return MODEL_DRIFT_RATES.get(sensor_model, 0.005)


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------


class CalibrationEvent(BaseModel):
    """Records when a sensor was calibrated and what coefficients were applied."""
    calibration_id: str = Field(default="", pattern=r"^cal_[a-z0-9]{8}$", description="Unique identifier")
    sensor_id: str = Field(default="", description="Calibrated sensor")
    calibration_date: str = Field(default="", description="ISO 8601 calibration time")
    calibration_type: str = Field(default="", pattern=r"^(factory|field_co_location|lab|remote)$",
                                  description="Method of calibration")
    reference_station_id: Optional[str] = Field(default=None, description="Reference station used for co-location")
    sensitivity_new: float = Field(default=1.0, ge=0.5, le=2.0, description="Updated sensitivity coefficient")
    offset_new: float = Field(default=0.0, ge=-10.0, le=10.0, description="Updated offset coefficient")
    drift_before: float = Field(default=0.0, ge=0.0, le=0.25, description="Drift level before calibration")
    notes: str = Field(default="", max_length=1000, description="Calibration notes")
    created_at: str = Field(default="", description="ISO 8601 record creation timestamp")


class QualityAlert(BaseModel):
    """Automatically generated when QC checks detect anomalies."""
    alert_id: str = Field(default="", pattern=r"^alrt_[a-z0-9]{8}$", description="Unique identifier")
    station_id: str = Field(default="", description="Affected station")
    sensor_id: Optional[str] = Field(default=None, description="Affected sensor (null = station-wide)")
    alert_type: str = Field(default="",
                            pattern=r"^(drift_detected|calibration_overdue|spatial_anomaly|range_exceedance|physical_inconsistency|quality_degraded|regulatory_breach)$",
                            description="Type of alert")
    severity: str = Field(default="", pattern=r"^(info|warning|critical)$", description="Alert severity")
    description: str = Field(default="", max_length=500, description="Human-readable description")
    generated_at: str = Field(default="", description="ISO 8601 generation time")
    resolved_at: Optional[str] = Field(default=None, description="ISO 8601 resolution time")
    resolved_by_action: Optional[str] = Field(default=None, description="Resolution action")


class Reading(BaseModel):
    """A single measurement observation from a sensor."""
    reading_id: str = Field(default="", pattern=r"^rdg_[a-z0-9]{10}$", description="Unique identifier")
    sensor_id: str = Field(default="", description="Producing sensor")
    timestamp: str = Field(default="", description="ISO 8601 reading time")
    raw_value: float = Field(default=0.0, description="Measured value after drift bias applied")
    corrected_value: Optional[float] = Field(default=None, description="Drift-corrected value (nullable)")
    unit: str = Field(default="", description="Unit of measurement")
    qc_flags: List[str] = Field(default_factory=list, description="List of QC flags")
    qc_status: str = Field(default="unchecked",
                           pattern=r"^(unchecked|pass|warning|fail)$",
                           description="Overall QC status")
    quality_weight: float = Field(default=1.0, ge=0.0, le=1.0, description="Data quality weight (0=unusable)")


class Sensor(BaseModel):
    """A single measurement device at a station."""
    sensor_id: str = Field(default="", pattern=r"^sen_[a-z0-9]{8}$", description="Unique identifier")
    station_id: str = Field(default="", description="Parent station ID")
    parameter: str = Field(default="",
                           pattern=r"^(temperature|humidity|pressure|wind_speed|wind_direction|pm2_5|pm10|no2|o3|co)$",
                           description="Measured parameter")
    model: str = Field(default="", max_length=100, description="Sensor model name")
    manufacturer: str = Field(default="", max_length=100, description="Sensor manufacturer")
    status: str = Field(default="operational",
                        pattern=r"^(operational|degraded|faulted|offline|retired)$",
                        description="Operational state")
    drift_level: float = Field(default=0.0, ge=0.0, le=0.25, description="Internal drift factor")
    last_calibration_date: Optional[str] = Field(default=None, description="ISO 8601 of last calibration")
    calibration_due_date: Optional[str] = Field(default=None, description="ISO 8601 of next calibration due")
    sensitivity: float = Field(default=1.0, ge=0.5, le=2.0, description="Calibration sensitivity coefficient")
    offset: float = Field(default=0.0, ge=-10.0, le=10.0, description="Calibration offset")
    installed_date: str = Field(default="", description="ISO 8601 install timestamp")
    reading_count: int = Field(default=0, ge=0, description="Total readings produced")
    qc_failure_count: int = Field(default=0, ge=0, description="Total QC check failures")


class ReferenceStation(BaseModel):
    """A regulatory-grade monitoring station with guaranteed accurate readings."""
    reference_id: str = Field(default="", pattern=r"^ref_[a-z0-9]{3}$", description="Unique identifier")
    name: str = Field(default="", max_length=200, description="Station name")
    latitude: float = Field(default=0.0, ge=-90.0, le=90.0, description="WGS84 latitude")
    longitude: float = Field(default=0.0, ge=-180.0, le=180.0, description="WGS84 longitude")
    parameters: List[str] = Field(default_factory=list, description="Measured parameters")
    agency: str = Field(default="", max_length=100, description="Operating agency")
    is_active: bool = Field(default=True, description="Whether actively reporting")


class Station(BaseModel):
    """A physical environmental monitoring location."""
    station_id: str = Field(default="", pattern=r"^stn_[a-z0-9]{6,10}$", description="Unique identifier")
    name: str = Field(default="", max_length=200, description="Human-readable name, unique")
    latitude: float = Field(default=0.0, ge=-90.0, le=90.0, description="WGS84 latitude")
    longitude: float = Field(default=0.0, ge=-180.0, le=180.0, description="WGS84 longitude")
    altitude_m: int = Field(default=0, ge=-100, le=8000, description="Altitude in meters")
    timezone: str = Field(default="UTC", description="IANA timezone string")
    status: str = Field(default="active",
                        pattern=r"^(active|inactive|faulted|decommissioned)$",
                        description="Lifecycle state")
    quality_score: int = Field(default=100, ge=0, le=100, description="Composite data quality score 0-100")
    quality_status: str = Field(default="excellent",
                                pattern=r"^(excellent|good|advisory|caution|unreliable)$",
                                description="Quality band")
    epa_region: str = Field(default="", description="EPA region code (1-10)")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp")
    last_maintenance_at: Optional[str] = Field(default=None, description="ISO 8601 last maintenance date")


class ComplianceReport(BaseModel):
    """Regulatory assessment of a station's data against NAAQS standards."""
    report_id: str = Field(default="", pattern=r"^rpt_[a-z0-9]{8}$", description="Unique identifier")
    station_id: str = Field(default="", description="Assessed station")
    reporting_period_start: str = Field(default="", description="ISO 8601 start date")
    reporting_period_end: str = Field(default="", description="ISO 8601 end date")
    parameters_assessed: List[str] = Field(default_factory=list, description="Parameters evaluated for compliance")
    exceedances: Dict[str, list] = Field(default_factory=dict,
                                         description="Map parameter -> list of exceedance events")
    overall_compliance: str = Field(default="insufficient_data",
                                    pattern=r"^(attainment|non_attainment|insufficient_data)$",
                                    description="Overall compliance status")
    data_completeness_pct: float = Field(default=0.0, ge=0.0, le=100.0,
                                         description="Percentage of expected readings that were valid")
    quality_at_reporting: str = Field(default="unreliable",
                                      pattern=r"^(excellent|good|advisory|caution|unreliable)$",
                                      description="Station quality status at report generation time")
    generated_at: str = Field(default="", description="ISO 8601 report creation timestamp")


class EnvSightState(BaseModel):
    """Top-level state model holding all environment state."""
    current_time: str = Field(default="2024-06-01T00:00:00Z",
                              description="Current environment clock time (ISO 8601)")
    
    stations: Dict[str, Station] = Field(default_factory=dict,
                                         description="Stations keyed by station_id")
    sensors: Dict[str, Sensor] = Field(default_factory=dict,
                                       description="Sensors keyed by sensor_id")
    readings: Dict[str, Reading] = Field(default_factory=dict,
                                         description="Readings keyed by reading_id")
    reference_stations: Dict[str, ReferenceStation] = Field(default_factory=dict,
                                                            description="Reference stations keyed by reference_id")
    calibration_events: Dict[str, CalibrationEvent] = Field(default_factory=dict,
                                                            description="Calibration events keyed by calibration_id")
    quality_alerts: Dict[str, QualityAlert] = Field(default_factory=dict,
                                                    description="Quality alerts keyed by alert_id")
    compliance_reports: Dict[str, ComplianceReport] = Field(default_factory=dict,
                                                            description="Compliance reports keyed by report_id")
    
    # Track existing station names for uniqueness
    station_names: List[str] = Field(default_factory=list, description="List of used station names")
    
    # Track daily stats for quality score recovery
    consecutive_clean_hours: Dict[str, int] = Field(default_factory=dict,
                                                    description="Consecutive hours without QC failure per station")
    
    # Track exceedance events for compliance (parameter -> list of {date, value, threshold})
    exceedance_log: Dict[str, List[Dict]] = Field(default_factory=dict,
                                                  description="Station-level exceedance log")
    
    # ID counters (stored in state for determinism across tool calls)
    id_counter_sen: int = Field(default=0, ge=0)
    id_counter_stn: int = Field(default=0, ge=0)
    id_counter_rdg: int = Field(default=0, ge=0)
    id_counter_cal: int = Field(default=0, ge=0)
    id_counter_alrt: int = Field(default=0, ge=0)
    id_counter_rpt: int = Field(default=0, ge=0)


DATABASE_SCHEMA = [
    CalibrationEvent, QualityAlert, Reading, Sensor, ReferenceStation,
    Station, ComplianceReport, EnvSightState
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class EnvSight:
    """Environmental monitoring and data quality platform."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = EnvSightState(**config)
        # Seed reference stations and initial stations if this is a fresh environment
        if not self.config.reference_stations:
            self._seed_reference_stations()
        if not self.config.stations:
            self._seed_initial_stations()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _now(self) -> datetime:
        return _parse_iso(self.config.current_time)

    def _set_now(self, dt: datetime):
        self.config.current_time = _format_iso(dt)

    def _make_id(self, prefix: str, length: int, counter_attr: str) -> str:
        val = getattr(self.config, counter_attr) + 1
        setattr(self.config, counter_attr, val)
        return f"{prefix}_{val:0{length}d}"

    def _get_station(self, station_id: str) -> Station:
        stn = self.config.stations.get(station_id)
        if stn is None:
            raise ValueError("Station not found")
        return stn

    def _get_sensor(self, sensor_id: str) -> Sensor:
        sen = self.config.sensors.get(sensor_id)
        if sen is None:
            raise ValueError("Sensor not found")
        return sen

    def _get_sensors_for_station(self, station_id: str) -> List[Sensor]:
        return [s for s in self.config.sensors.values() if s.station_id == station_id]

    def _apply_drift_to_value(self, sensor: Sensor, value: float) -> float:
        """Apply drift bias to a raw measurement value."""
        if sensor.drift_level <= 0:
            return value
        # Determine sign based on parameter type
        # For pollutants and wind, drift tends to increase readings (positive bias)
        if sensor.parameter in {"pm2_5", "pm10", "no2", "o3", "co", "wind_speed", "temperature"}:
            sign = 1.0
        else:
            sign = -1.0  # humidity, pressure may drift downward
        drifted = value * (1.0 + sensor.drift_level * sign) + sensor.offset
        return drifted

    def _apply_correction(self, sensor: Sensor, raw_value: float) -> float:
        """Compute the corrected (drift-free) value."""
        if sensor.drift_level <= 0:
            return raw_value
        # Reverse the drift formula: raw = value * (1 + drift*sign) + offset
        if sensor.parameter in {"pm2_5", "pm10", "no2", "o3", "co", "wind_speed", "temperature"}:
            sign = 1.0
        else:
            sign = -1.0
        # corrected = (raw - offset) / (1 + drift*sign)
        corrected = (raw_value - sensor.offset) / (1.0 + sensor.drift_level * sign)
        return corrected

    def _advance_drift(self, sensor: Sensor, days: float):
        """Advance sensor drift by a fractional number of days."""
        if sensor.status in ("retired", "offline"):
            return
        rate = _sensor_drift_rate(sensor.model)
        # Accelerate after 60 days since last calibration
        if sensor.last_calibration_date is not None:
            last_cal = _parse_iso(sensor.last_calibration_date)
            days_since_cal = (self._now() - last_cal).total_seconds() / 86400.0
            if days_since_cal > 60:
                # Accelerate: rate increases linearly after 60 days
                accel = 1.0 + (days_since_cal - 60) / 30.0  # 2x at 90 days, etc.
                rate *= min(accel, 5.0)
        new_drift = min(sensor.drift_level + rate * days, 0.25)
        sensor.drift_level = new_drift
        # Auto-degrade if drift > 0.20
        if sensor.drift_level > 0.20 and sensor.status == "operational":
            sensor.status = "degraded"
            self._create_alert(
                station_id=sensor.station_id,
                sensor_id=sensor.sensor_id,
                alert_type="drift_detected",
                severity="critical",
                description=f"Sensor {sensor.sensor_id} drift level {sensor.drift_level:.3f} exceeds critical threshold. Status changed to degraded."
            )

    def _run_qc_checks(self, sensor: Sensor, reading: Reading, all_readings_at_time: List[Reading]):
        """Run multi-layered QC checks on a reading and set qc_flags/qc_status."""
        flags = []
        param = sensor.parameter
        val = reading.raw_value

        # 1. Range check — physically plausible values
        pmin, pmax = PARAM_PLAUSIBLE.get(param, (-1e9, 1e9))
        if val < pmin or val > pmax:
            flags.append("range_fail")

        # 2. Step check — compare to last reading from this sensor
        sensor_readings = sorted(
            [r for r in self.config.readings.values() if r.sensor_id == sensor.sensor_id],
            key=lambda r: r.timestamp
        )
        if sensor_readings:
            last_r = sensor_readings[-1]
            # Compute typical variability
            if param in ("temperature", "humidity", "pressure"):
                step_threshold = (pmax - pmin) * 0.15
            elif param in ("wind_speed", "wind_direction"):
                step_threshold = (pmax - pmin) * 0.20
            else:
                step_threshold = (pmax - pmin) * 0.10
            if abs(val - last_r.raw_value) > step_threshold and step_threshold > 0:
                flags.append("step_fail")

        # 3. Persistence check — repeated identical values
        if sensor_readings:
            same_count = 0
            for r in reversed(sensor_readings[-10:]):
                if abs(r.raw_value - val) < 0.001:
                    same_count += 1
                else:
                    break
            if same_count >= 5:
                flags.append("persistence_fail")

        # 4. Drift check
        if sensor.drift_level > 0.05:
            flags.append("drift_high")
        if sensor.drift_level > 0.15:
            flags.append("drift_critical")

        # 5. Spatial consistency check — if neighbors within 10 km
        station = self._get_station(sensor.station_id)
        neighbor_stations = self._get_nearby_stations_internal(station, 10.0)
        if neighbor_stations:
            # Collect neighbor readings for the same parameter at similar time
            neighbor_values = []
            ts = _parse_iso(reading.timestamp)
            for ns_id, ns_dist in neighbor_stations:
                # Check reference stations first
                if ns_id.startswith("ref_"):
                    ref_stn = self.config.reference_stations.get(ns_id)
                    if ref_stn and param in ref_stn.parameters:
                        # Reference station provides a reliable expected value.
                        # Use the corrected_value (drift-free) as the reference estimate.
                        ref_estimate = reading.corrected_value if reading.corrected_value is not None else val
                        neighbor_values.append((ns_dist, ref_estimate))
                        continue
                # Check regular stations
                ns = self.config.stations.get(ns_id)
                if ns is None:
                    continue
                # Find sensors at this station measuring the same parameter
                ns_sensors = [s for s in self.config.sensors.values()
                              if s.station_id == ns_id and s.parameter == param and s.status not in ("retired", "offline")]
                for ns_sen in ns_sensors:
                    # Find closest reading in time
                    ns_readings = sorted(
                        [r for r in self.config.readings.values() if r.sensor_id == ns_sen.sensor_id],
                        key=lambda r: abs(_parse_iso(r.timestamp) - ts)
                    )
                    if ns_readings:
                        nearest_r = ns_readings[0]
                        time_diff = abs((_parse_iso(nearest_r.timestamp) - ts).total_seconds())
                        if time_diff <= 3600:  # Within 1 hour
                            neighbor_values.append((ns_dist, nearest_r.raw_value))

            if len(neighbor_values) >= 2:
                # Inverse-distance-weighted interpolation for expected value
                distances = [d for d, _ in neighbor_values]
                values = [v for _, v in neighbor_values]
                total_weight = sum(1.0 / max(d, 0.001) for d in distances)
                expected = sum(v / max(d, 0.001) for d, v in zip(distances, values)) / total_weight
                # Neighbourhood std dev
                mean_v = sum(values) / len(values)
                variance = sum((v - mean_v) ** 2 for v in values) / len(values)
                std_dev = math.sqrt(variance) if variance > 0 else 1.0
                if std_dev < 0.001:
                    std_dev = 1.0
                # 3-sigma threshold
                if abs(val - expected) > 3.0 * std_dev:
                    flags.append("spatial_fail")

        # 6. Internal consistency check — cross-parameter at same timestamp
        # Check for co-located readings at the same timestamp
        same_time_readings = [r for r in all_readings_at_time if r.sensor_id != sensor.sensor_id]
        if same_time_readings:
            # Gather all sensor readings at this timestamp for this station
            station_sensors = self._get_sensors_for_station(sensor.station_id)
            ts_readings = {}
            for r in all_readings_at_time:
                rs = self.config.sensors.get(r.sensor_id)
                if rs and rs.station_id == sensor.station_id:
                    ts_readings[rs.parameter] = r.raw_value

            if "temperature" in ts_readings and "humidity" in ts_readings:
                # Simple dew point consistency check
                T = ts_readings["temperature"]
                H = ts_readings["humidity"]
                if -40 <= T <= 55 and 0 <= H <= 100:
                    # Approximate dew point using Magnus formula
                    a, b = 17.27, 237.7
                    gamma = (a * T) / (b + T) + math.log(max(H / 100.0, 0.001))
                    Td = (b * gamma) / (a - gamma)
                    # Check if our sensor is the one causing inconsistency
                    if sensor.parameter == "temperature":
                        # Check if temperature is plausible with other humidity readings
                        pass  # Simplified: flag unlikely combinations
                    elif sensor.parameter == "humidity":
                        # If humidity is very low with moderate temps, might be inconsistent
                        if T > 20 and H < 15:
                            flags.append("internal_fail")
                        if T < 5 and H > 95:
                            flags.append("internal_fail")

            if "wind_speed" in ts_readings:
                ws = ts_readings["wind_speed"]
                if ws > 0 and "wind_direction" in ts_readings:
                    wd = ts_readings["wind_direction"]
                    if wd < 0 or wd > 360:
                        if sensor.parameter == "wind_direction":
                            flags.append("internal_fail")

            if "pressure" in ts_readings and sensor.parameter == "pressure":
                # Check pressure readings against previous pressure at this station
                pass

        # Deduplicate flags
        flags = list(dict.fromkeys(flags))

        # Determine qc_status
        if not flags:
            qc_status = "pass"
            quality_weight = 1.0
        else:
            critical_flags = {"range_fail", "spatial_fail", "internal_fail", "drift_critical"}
            warning_flags = {"step_fail", "persistence_fail", "drift_high"}
            has_critical = any(f in critical_flags for f in flags)
            has_warning = any(f in warning_flags for f in flags) or \
                          any(f not in critical_flags and f not in warning_flags for f in flags)
            if has_critical:
                qc_status = "fail"
                quality_weight = max(0.0, 1.0 - 0.3 * sum(1 for f in flags if f in critical_flags))
            elif has_warning:
                qc_status = "warning"
                quality_weight = 0.7
            else:
                qc_status = "pass"
                quality_weight = 1.0

        reading.qc_flags = flags
        reading.qc_status = qc_status
        reading.quality_weight = quality_weight

        # Update sensor qc_failure_count
        if qc_status in ("warning", "fail"):
            sensor.qc_failure_count += 1

        # Generate alerts based on QC results
        if "spatial_fail" in flags:
            self._create_alert(
                station_id=sensor.station_id,
                sensor_id=sensor.sensor_id,
                alert_type="spatial_anomaly",
                severity="warning",
                description=f"Spatial anomaly detected for {param} sensor {sensor.sensor_id}: value {val:.2f} deviates from neighbors"
            )
        if "range_fail" in flags:
            self._create_alert(
                station_id=sensor.station_id,
                sensor_id=sensor.sensor_id,
                alert_type="range_exceedance",
                severity="critical",
                description=f"Range exceedance for {param} sensor {sensor.sensor_id}: value {val:.2f} outside plausible range"
            )
        if "internal_fail" in flags:
            self._create_alert(
                station_id=sensor.station_id,
                sensor_id=sensor.sensor_id,
                alert_type="physical_inconsistency",
                severity="warning",
                description=f"Physical inconsistency detected for {param} sensor {sensor.sensor_id}"
            )
        if sensor.drift_level > 0.10:
            self._create_alert(
                station_id=sensor.station_id,
                sensor_id=sensor.sensor_id,
                alert_type="drift_detected",
                severity="warning" if sensor.drift_level <= 0.15 else "critical",
                description=f"Drift level {sensor.drift_level:.3f} detected on {param} sensor {sensor.sensor_id}"
            )

    def _create_alert(self, station_id: str, sensor_id: Optional[str],
                      alert_type: str, severity: str, description: str) -> QualityAlert:
        """Create a new quality alert if one doesn't already exist for the same issue."""
        # Check for duplicate unresolved alerts
        for alert in self.config.quality_alerts.values():
            if alert.resolved_at is not None:
                continue
            if alert.station_id == station_id and alert.sensor_id == sensor_id and \
               alert.alert_type == alert_type and alert.severity == severity:
                return alert  # Duplicate, skip

        alert_id = self._make_id("alrt", 8, "id_counter_alrt")
        alert = QualityAlert(
            alert_id=alert_id,
            station_id=station_id,
            sensor_id=sensor_id,
            alert_type=alert_type,
            severity=severity,
            description=description[:500],
            generated_at=self.config.current_time,
        )
        self.config.quality_alerts[alert_id] = alert
        return alert

    def _update_quality_score(self, station: Station):
        """Recompute station quality_score based on all factors."""
        score = 100
        sensors = self._get_sensors_for_station(station.station_id)
        now = self._now()

        # Deductions for QC failures in recent readings
        recent_readings = [
            r for r in self.config.readings.values()
            if r.sensor_id in {s.sensor_id for s in sensors}
        ]
        qc_fail_count = sum(1 for r in recent_readings if r.qc_status in ("warning", "fail"))
        score -= int(qc_fail_count * 0.5)

        # Overdue calibrations
        for sen in sensors:
            if sen.calibration_due_date:
                due = _parse_iso(sen.calibration_due_date)
                if now > due:
                    days_overdue = (now - due).total_seconds() / 86400.0
                    score -= int(days_overdue * 2)

        # Unresolved alerts
        for alert in self.config.quality_alerts.values():
            if alert.resolved_at is not None:
                continue
            if alert.station_id != station.station_id:
                continue
            if alert.severity == "warning":
                score -= 1
            elif alert.severity == "critical":
                score -= 3

        # Data completeness check (simplified: if station has sensors but fewer than expected readings)
        # Count readings in last 24 hours
        readings_24h = sum(
            1 for r in recent_readings
            if abs((_parse_iso(r.timestamp) - now).total_seconds()) <= 86400
        )
        active_sensors = sum(1 for s in sensors if s.status not in ("retired", "offline"))
        if active_sensors > 0:
            expected = active_sensors * 24  # One per hour per sensor
            if expected > 0 and readings_24h < expected * 0.9:
                score -= 1

        # Consecutive clean hours bonus
        clean_key = station.station_id
        clean_hours = self.config.consecutive_clean_hours.get(clean_key, 0)
        if clean_hours >= 24:
            score += 2

        # Cap and clamp
        score = max(0, min(100, score))
        station.quality_score = score
        station.quality_status = _quality_band(score)

    def _generate_calibration_overdue_alerts(self):
        """Check all sensors for overdue calibrations and generate alerts."""
        now = self._now()
        for sen in self.config.sensors.values():
            if sen.status in ("retired", "offline"):
                continue
            if sen.calibration_due_date:
                due = _parse_iso(sen.calibration_due_date)
                if now > due:
                    # Check if alert already exists
                    exists = False
                    for alert in self.config.quality_alerts.values():
                        if alert.resolved_at is not None:
                            continue
                        if alert.sensor_id == sen.sensor_id and alert.alert_type == "calibration_overdue":
                            exists = True
                            break
                    if not exists:
                        days_overdue = int((now - due).total_seconds() / 86400.0)
                        sev = "warning" if days_overdue < 30 else "critical"
                        self._create_alert(
                            station_id=sen.station_id,
                            sensor_id=sen.sensor_id,
                            alert_type="calibration_overdue",
                            severity=sev,
                            description=f"Calibration overdue by {days_overdue} day(s) for {sen.parameter} sensor {sen.sensor_id}"
                        )

    def _get_nearby_stations_internal(self, station: Station, radius_km: float) -> List[tuple]:
        """Get nearby stations (regular + reference) within radius with distances."""
        results = []
        # Check regular stations
        for stn_id, stn in self.config.stations.items():
            if stn.station_id == station.station_id:
                continue
            if stn.status == "decommissioned":
                continue
            dist = _haversine_km(station.latitude, station.longitude, stn.latitude, stn.longitude)
            if dist <= radius_km:
                results.append((stn_id, dist))
        # Check reference stations
        for ref_id, ref in self.config.reference_stations.items():
            if not ref.is_active:
                continue
            dist = _haversine_km(station.latitude, station.longitude, ref.latitude, ref.longitude)
            if dist <= radius_km:
                results.append((ref_id, dist))
        # Sort by distance
        results.sort(key=lambda x: x[1])
        return results

    def _check_regulatory_exceedances(self, sensor: Sensor, reading: Reading):
        """Check if a reading exceeds NAAQS thresholds and log it."""
        param = sensor.parameter
        if param not in NAAQS_THRESHOLDS:
            return
        val = reading.raw_value
        thresholds = NAAQS_THRESHOLDS[param]
        for period, threshold in thresholds.items():
            if val > threshold:
                # Log exceedance
                station_id = sensor.station_id
                if station_id not in self.config.exceedance_log:
                    self.config.exceedance_log[station_id] = []
                self.config.exceedance_log[station_id].append({
                    "parameter": param,
                    "date": reading.timestamp,
                    "value": val,
                    "threshold": threshold,
                    "period": period,
                    "reading_id": reading.reading_id,
                    "sensor_id": sensor.sensor_id,
                })

    # ------------------------------------------------------------------
    # Seed data
    # ------------------------------------------------------------------

    def _seed_reference_stations(self):
        """Pre-seed 10 reference stations."""
        ref_data = [
            ("ref_001", "Queens College CSNY", 40.7361, -73.8215,
             ["pm2_5", "pm10", "no2", "o3", "co"], "NYSDEC"),
            ("ref_002", "Manhattan PS 59", 40.7549, -73.9840,
             ["pm2_5", "no2", "o3"], "NYSDEC"),
            ("ref_003", "LA North Main", 34.0625, -118.2100,
             ["pm2_5", "pm10", "no2", "o3", "co"], "CARB"),
            ("ref_004", "Chicago Com Ed", 41.8781, -87.6298,
             ["pm2_5", "no2", "o3", "co"], "USEPA"),
            ("ref_005", "Houston Aldine", 29.9013, -95.3256,
             ["pm2_5", "pm10", "no2", "o3"], "TCEQ"),
            ("ref_006", "Phoenix Central", 33.4484, -112.0740,
             ["pm2_5", "pm10", "no2", "o3"], "ADEQ"),
            ("ref_007", "Denver CAMP", 39.7392, -104.9847,
             ["pm2_5", "no2", "o3", "co"], "CDPHE"),
            ("ref_008", "Seattle Beacon Hill", 47.5792, -122.3067,
             ["pm2_5", "no2", "o3"], "Puget Sound Clean Air"),
            ("ref_009", "Miami Kendall", 25.6880, -80.3173,
             ["pm2_5", "no2", "o3", "co"], "FDEP"),
            ("ref_010", "Boston Kenmore", 42.3489, -71.0948,
             ["pm2_5", "no2", "o3"], "MADEP"),
        ]
        for ref_id, name, lat, lon, params, agency in ref_data:
            self.config.reference_stations[ref_id] = ReferenceStation(
                reference_id=ref_id,
                name=name,
                latitude=lat,
                longitude=lon,
                parameters=params,
                agency=agency,
                is_active=True,
            )

    def _seed_initial_stations(self):
        """Pre-seed 3 stations with sensors."""
        now = self._now()
        install_time = _format_iso(now - timedelta(days=85))  # 85 days ago
        cal_time = _format_iso(now - timedelta(days=80))  # 80 days ago
        due_time = _format_iso(now + timedelta(days=10))  # 10 days from now

        # Station 1: Downtown Hub
        stn1_id = "stn_alpha01"
        self.config.station_names.append("Downtown Hub")
        stn1 = Station(
            station_id=stn1_id,
            name="Downtown Hub",
            latitude=40.7400,
            longitude=-73.9900,
            altitude_m=10,
            timezone="America/New_York",
            status="active",
            quality_score=100,
            quality_status="excellent",
            epa_region="2",
            created_at=install_time,
        )
        self.config.stations[stn1_id] = stn1
        self.config.consecutive_clean_hours[stn1_id] = 0

        # Sensors for Downtown Hub
        sensor_configs = [
            ("temperature", "Vaisala HMP155", "Vaisala"),
            ("humidity", "Vaisala HMP155", "Vaisala"),
            ("pm2_5", "MetOne BAM-1020", "Met One Instruments"),
            ("no2", "Teledyne T200", "Teledyne API"),
        ]
        for param, model, mfr in sensor_configs:
            sen_id = self._make_id("sen", 8, "id_counter_sen")
            drift_rate = _sensor_drift_rate(model)
            drift = min(drift_rate * 80, 0.25)
            sen = Sensor(
                sensor_id=sen_id,
                station_id=stn1_id,
                parameter=param,
                model=model,
                manufacturer=mfr,
                status="operational",
                drift_level=drift,
                last_calibration_date=cal_time,
                calibration_due_date=due_time,
                sensitivity=1.0,
                offset=0.0,
                installed_date=install_time,
                reading_count=0,
                qc_failure_count=0,
            )
            self.config.sensors[sen_id] = sen

        # Station 2: Riverside
        stn2_id = "stn_beta02"
        self.config.station_names.append("Riverside")
        stn2 = Station(
            station_id=stn2_id,
            name="Riverside",
            latitude=40.7500,
            longitude=-73.9700,
            altitude_m=15,
            timezone="America/New_York",
            status="active",
            quality_score=100,
            quality_status="excellent",
            epa_region="2",
            created_at=install_time,
        )
        self.config.stations[stn2_id] = stn2
        self.config.consecutive_clean_hours[stn2_id] = 0

        sensor_configs2 = [
            ("temperature", "Vaisala HMP155", "Vaisala"),
            ("humidity", "Vaisala HMP155", "Vaisala"),
            ("pm2_5", "MetOne BAM-1020", "Met One Instruments"),
            ("pm10", "MetOne BAM-1020", "Met One Instruments"),
            ("no2", "Aeroqual Series 500", "Aeroqual"),
            ("o3", "Aeroqual Series 500", "Aeroqual"),
        ]
        for param, model, mfr in sensor_configs2:
            sen_id = self._make_id("sen", 8, "id_counter_sen")
            drift_rate = _sensor_drift_rate(model)
            drift = min(drift_rate * 80, 0.25)
            sen = Sensor(
                sensor_id=sen_id,
                station_id=stn2_id,
                parameter=param,
                model=model,
                manufacturer=mfr,
                status="operational",
                drift_level=drift,
                last_calibration_date=cal_time,
                calibration_due_date=due_time,
                sensitivity=1.0,
                offset=0.0,
                installed_date=install_time,
                reading_count=0,
                qc_failure_count=0,
            )
            self.config.sensors[sen_id] = sen

        # Station 3: Industrial Corridor
        stn3_id = "stn_gamma03"
        self.config.station_names.append("Industrial Corridor")
        stn3 = Station(
            station_id=stn3_id,
            name="Industrial Corridor",
            latitude=40.7200,
            longitude=-73.9500,
            altitude_m=20,
            timezone="America/New_York",
            status="active",
            quality_score=100,
            quality_status="excellent",
            epa_region="2",
            created_at=install_time,
        )
        self.config.stations[stn3_id] = stn3
        self.config.consecutive_clean_hours[stn3_id] = 0

        sensor_configs3 = [
            ("pm2_5", "PurpleAir PA-II", "PurpleAir"),
            ("pm10", "PurpleAir PA-II", "PurpleAir"),
            ("no2", "Thermo 48i", "Thermo Fisher"),
            ("o3", "Thermo 49i", "Thermo Fisher"),
            ("co", "Thermo 48i", "Thermo Fisher"),
        ]
        for param, model, mfr in sensor_configs3:
            sen_id = self._make_id("sen", 8, "id_counter_sen")
            drift_rate = _sensor_drift_rate(model)
            drift = min(drift_rate * 80, 0.25)
            sen = Sensor(
                sensor_id=sen_id,
                station_id=stn3_id,
                parameter=param,
                model=model,
                manufacturer=mfr,
                status="operational",
                drift_level=drift,
                last_calibration_date=cal_time,
                calibration_due_date=due_time,
                sensitivity=1.0,
                offset=0.0,
                installed_date=install_time,
                reading_count=0,
                qc_failure_count=0,
            )
            self.config.sensors[sen_id] = sen

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def advance_environment_time(self, days: int) -> dict:
        """Advances the environment's internal clock by the specified number of days.

        All time-dependent effects accumulate: sensor drift increases,
        calibration due dates approach, quality score decays daily due
        to overdue calibrations and unresolved alerts, and new QualityAlerts
        may be generated.

        Args:
            days: Number of days to advance (1-365).

        Returns:
            Dictionary with the new current time and a summary of changes.
        """
        if days < 1 or days > 365:
            return {"error": "Days must be between 1 and 365"}

        now = self._now()
        new_time = now + timedelta(days=days)
        self._set_now(new_time)

        # Advance drift for all sensors
        drift_changes = []
        for sen in self.config.sensors.values():
            if sen.status in ("retired", "offline"):
                continue
            old_drift = sen.drift_level
            self._advance_drift(sen, days)
            if sen.drift_level != old_drift:
                drift_changes.append({
                    "sensor_id": sen.sensor_id,
                    "parameter": sen.parameter,
                    "drift_before": round(old_drift, 4),
                    "drift_after": round(sen.drift_level, 4),
                })

        # Check for overdue calibrations
        self._generate_calibration_overdue_alerts()

        # Update quality scores for all stations
        for stn in self.config.stations.values():
            if stn.status == "decommissioned":
                continue
            self._update_quality_score(stn)

        return {
            "new_current_time": self.config.current_time,
            "drift_updated_sensors": len(drift_changes),
            "drift_details": drift_changes[:10],  # Limit output
        }

    @tool
    def register_station(self, name: str, latitude: float, longitude: float,
                         altitude_m: int, timezone: str = "UTC",
                         epa_region: str = "") -> dict:
        """Creates a new monitoring station.

        Args:
            name: Station name (1-200 chars, must be unique).
            latitude: Latitude (-90 to 90).
            longitude: Longitude (-180 to 180).
            altitude_m: Altitude in meters.
            timezone: IANA timezone (default 'UTC').
            epa_region: EPA region (1-10).

        Returns:
            The created Station object details.
        """
        # Validate
        if not name or len(name) > 200:
            return {"error": "Station name must be 1-200 characters"}
        if name in self.config.station_names:
            return {"error": "Station name already registered"}
        if latitude < -90 or latitude > 90:
            return {"error": "Latitude must be between -90 and 90"}
        if longitude < -180 or longitude > 180:
            return {"error": "Longitude must be between -180 and 180"}
        if altitude_m < -100 or altitude_m > 8000:
            return {"error": "Altitude must be between -100 and 8000 meters"}
        if epa_region and (not epa_region.isdigit() or int(epa_region) < 1 or int(epa_region) > 10):
            return {"error": "EPA region must be 1-10"}

        station_id = self._make_id("stn", 8, "id_counter_stn")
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
        self.config.station_names.append(name)
        self.config.consecutive_clean_hours[station_id] = 0

        return {
            "station_id": station_id,
            "name": name,
            "latitude": latitude,
            "longitude": longitude,
            "altitude_m": altitude_m,
            "timezone": timezone,
            "status": "active",
            "quality_score": 100,
            "quality_status": "excellent",
            "epa_region": epa_region,
            "created_at": now,
        }

    @tool
    def get_station(self, station_id: str) -> dict:
        """Returns full station details.

        Args:
            station_id: Station ID (stn_...).

        Returns:
            Station details with sensor info (does NOT expose hidden drift_level).
        """
        try:
            stn = self._get_station(station_id)
        except ValueError as e:
            return {"error": str(e)}

        sensors = self._get_sensors_for_station(station_id)
        active_sensor_ids = [s.sensor_id for s in sensors if s.status not in ("retired",)]

        return {
            "station_id": stn.station_id,
            "name": stn.name,
            "latitude": stn.latitude,
            "longitude": stn.longitude,
            "altitude_m": stn.altitude_m,
            "timezone": stn.timezone,
            "status": stn.status,
            "quality_score": stn.quality_score,
            "quality_status": stn.quality_status,
            "epa_region": stn.epa_region,
            "created_at": stn.created_at,
            "last_maintenance_at": stn.last_maintenance_at,
            "sensor_count": len(sensors),
            "active_sensor_ids": active_sensor_ids,
        }

    @tool
    def list_stations(self, status: Optional[str] = None,
                      epa_region: Optional[str] = None,
                      page: int = 1, per_page: int = 20) -> dict:
        """Paginated list of stations with optional filters.

        Args:
            status: Filter by status (optional).
            epa_region: Filter by EPA region (optional).
            page: Page number (default 1).
            per_page: Items per page (default 20).

        Returns:
            Paginated list of station summaries.
        """
        stations = list(self.config.stations.values())

        if status:
            stations = [s for s in stations if s.status == status]
        if epa_region:
            stations = [s for s in stations if s.epa_region == epa_region]

        # Sort deterministically
        stations.sort(key=lambda s: s.station_id)

        total = len(stations)
        start = (page - 1) * per_page
        end = start + per_page
        page_stations = stations[start:end]

        summaries = []
        for s in page_stations:
            sensors = self._get_sensors_for_station(s.station_id)
            summaries.append({
                "station_id": s.station_id,
                "name": s.name,
                "status": s.status,
                "quality_status": s.quality_status,
                "sensor_count": len(sensors),
            })

        return {
            "stations": summaries,
            "total": total,
            "page": page,
            "per_page": per_page,
            "total_pages": (total + per_page - 1) // per_page if total > 0 else 1,
        }

    @tool
    def update_station_status(self, station_id: str, status: str) -> dict:
        """Changes station lifecycle status.

        Valid transitions: active<->inactive; active->faulted;
        faulted->active; any->decommissioned (terminal).
        Decommissioning fails if any sensor has readings in the last 24h.

        Args:
            station_id: Station ID.
            status: Target status.

        Returns:
            Updated Station object.
        """
        valid_statuses = {"active", "inactive", "faulted", "decommissioned"}
        if status not in valid_statuses:
            return {"error": f"Invalid status '{status}'. Must be one of: {', '.join(sorted(valid_statuses))}"}

        try:
            stn = self._get_station(station_id)
        except ValueError as e:
            return {"error": str(e)}

        if not _valid_transition(stn.status, status):
            return {"error": f"Cannot transition from {stn.status} to {status}"}

        # Decommissioning: check for recent readings
        if status == "decommissioned":
            now = self._now()
            sensors = self._get_sensors_for_station(station_id)
            for sen in sensors:
                recent_readings = [
                    r for r in self.config.readings.values()
                    if r.sensor_id == sen.sensor_id
                    and abs((_parse_iso(r.timestamp) - now).total_seconds()) <= 86400
                ]
                if recent_readings:
                    return {"error": "Cannot decommission station: sensors have readings in the last 24 hours"}

        stn.status = status
        return {
            "station_id": stn.station_id,
            "name": stn.name,
            "status": stn.status,
            "quality_score": stn.quality_score,
            "quality_status": stn.quality_status,
        }

    @tool
    def install_sensor(self, station_id: str, parameter: str,
                       model: str, manufacturer: str) -> dict:
        """Installs a new sensor at an active station.

        Args:
            station_id: Parent station ID.
            parameter: Measured parameter.
            model: Sensor model.
            manufacturer: Manufacturer name.

        Returns:
            The created Sensor object (without drift_level).
        """
        valid_params = {
            "temperature", "humidity", "pressure", "wind_speed",
            "wind_direction", "pm2_5", "pm10", "no2", "o3", "co"
        }
        if parameter not in valid_params:
            return {"error": f"Invalid parameter '{parameter}'. Must be one of: {', '.join(sorted(valid_params))}"}

        try:
            stn = self._get_station(station_id)
        except ValueError as e:
            return {"error": str(e)}

        if stn.status != "active":
            return {"error": "Station must be active"}

        # Check for duplicate parameter
        existing = self._get_sensors_for_station(station_id)
        for s in existing:
            if s.parameter == parameter and s.status not in ("retired",):
                return {"error": "Sensor for this parameter already exists at station"}

        now = self._now()
        now_str = self.config.current_time
        due_str = _format_iso(now + timedelta(days=90))

        sen_id = self._make_id("sen", 8, "id_counter_sen")
        sen = Sensor(
            sensor_id=sen_id,
            station_id=station_id,
            parameter=parameter,
            model=model,
            manufacturer=manufacturer,
            status="operational",
            drift_level=0.0,
            last_calibration_date=now_str,
            calibration_due_date=due_str,
            sensitivity=1.0,
            offset=0.0,
            installed_date=now_str,
            reading_count=0,
            qc_failure_count=0,
        )
        self.config.sensors[sen_id] = sen

        return {
            "sensor_id": sen_id,
            "station_id": station_id,
            "parameter": parameter,
            "model": model,
            "manufacturer": manufacturer,
            "status": "operational",
            "last_calibration_date": now_str,
            "calibration_due_date": due_str,
            "installed_date": now_str,
        }

    @tool
    def get_sensor(self, sensor_id: str) -> dict:
        """Returns sensor details.

        Does NOT return drift_level.

        Args:
            sensor_id: Sensor ID (sen_...).

        Returns:
            Sensor details (without drift_level).
        """
        try:
            sen = self._get_sensor(sensor_id)
        except ValueError as e:
            return {"error": str(e)}

        return {
            "sensor_id": sen.sensor_id,
            "station_id": sen.station_id,
            "parameter": sen.parameter,
            "model": sen.model,
            "manufacturer": sen.manufacturer,
            "status": sen.status,
            "last_calibration_date": sen.last_calibration_date,
            "calibration_due_date": sen.calibration_due_date,
            "installed_date": sen.installed_date,
            "reading_count": sen.reading_count,
            "qc_failure_count": sen.qc_failure_count,
        }

    @tool
    def set_sensor_status(self, sensor_id: str, status: str) -> dict:
        """Changes sensor operational status.

        Valid transitions: operational -> faulted|offline|retired;
        degraded -> operational|faulted|offline|retired;
        faulted -> operational|retired;
        offline -> operational|retired;
        retired is terminal.

        Args:
            sensor_id: Sensor ID.
            status: Target status.

        Returns:
            Updated sensor details (without drift_level).
        """
        valid_statuses = {"operational", "degraded", "faulted", "offline", "retired"}
        if status not in valid_statuses:
            return {"error": f"Invalid status '{status}'. Must be one of: {', '.join(sorted(valid_statuses))}"}

        try:
            sen = self._get_sensor(sensor_id)
        except ValueError as e:
            return {"error": str(e)}

        allowed = {
            "operational": {"faulted", "offline", "retired"},
            "degraded": {"operational", "faulted", "offline", "retired"},
            "faulted": {"operational", "retired"},
            "offline": {"operational", "retired"},
            "retired": set(),
        }
        if status not in allowed.get(sen.status, set()):
            return {"error": f"Cannot transition sensor from {sen.status} to {status}"}

        sen.status = status

        return {
            "sensor_id": sen.sensor_id,
            "station_id": sen.station_id,
            "parameter": sen.parameter,
            "status": sen.status,
            "last_calibration_date": sen.last_calibration_date,
            "calibration_due_date": sen.calibration_due_date,
            "installed_date": sen.installed_date,
            "reading_count": sen.reading_count,
            "qc_failure_count": sen.qc_failure_count,
        }

    @tool
    def list_sensors(self, station_id: Optional[str] = None,
                     parameter: Optional[str] = None,
                     status: Optional[str] = None) -> dict:
        """List sensors with optional filters.

        Args:
            station_id: Filter by station (optional).
            parameter: Filter by parameter (optional).
            status: Filter by status (optional).

        Returns:
            List of sensor summaries.
        """
        sensors = list(self.config.sensors.values())

        if station_id:
            sensors = [s for s in sensors if s.station_id == station_id]
        if parameter:
            sensors = [s for s in sensors if s.parameter == parameter]
        if status:
            sensors = [s for s in sensors if s.status == status]

        sensors.sort(key=lambda s: s.sensor_id)

        summaries = []
        for s in sensors:
            summaries.append({
                "sensor_id": s.sensor_id,
                "station_id": s.station_id,
                "parameter": s.parameter,
                "status": s.status,
                "last_calibration_date": s.last_calibration_date,
            })

        return {"sensors": summaries, "count": len(summaries)}

    @tool
    def query_sensor_readings(self, sensor_id: str,
                              start_time: Optional[str] = None,
                              end_time: Optional[str] = None,
                              max_results: int = 50,
                              min_quality: str = "unchecked") -> dict:
        """Returns readings from a sensor within the optional time range.

        Args:
            sensor_id: Sensor ID.
            start_time: ISO 8601 start time (optional).
            end_time: ISO 8601 end time (optional).
            max_results: Maximum readings (default 50).
            min_quality: Minimum QC status: unchecked, pass, warning, fail (default unchecked).

        Returns:
            List of Reading objects.
        """
        try:
            sen = self._get_sensor(sensor_id)
        except ValueError as e:
            return {"error": str(e)}

        valid_qualities = {"unchecked", "pass", "warning", "fail"}
        if min_quality not in valid_qualities:
            return {"error": f"min_quality must be one of: {', '.join(sorted(valid_qualities))}"}

        readings = [
            r for r in self.config.readings.values()
            if r.sensor_id == sensor_id
        ]

        # Filter by time
        if start_time:
            st = _parse_iso(start_time)
            readings = [r for r in readings if _parse_iso(r.timestamp) >= st]
        if end_time:
            et = _parse_iso(end_time)
            readings = [r for r in readings if _parse_iso(r.timestamp) <= et]

        # Check date range
        if start_time and end_time:
            st = _parse_iso(start_time)
            et = _parse_iso(end_time)
            if (et - st).total_seconds() > 90 * 86400:
                return {"error": "Query range exceeds maximum of 90 days"}

        # Filter by min_quality
        quality_order = {"unchecked": 0, "pass": 1, "warning": 2, "fail": 3}
        min_q = quality_order.get(min_quality, 0)
        qc_order = {"unchecked": 0, "pass": 1, "warning": 2, "fail": 3}
        readings = [r for r in readings if qc_order.get(r.qc_status, 0) >= min_q]

        # Sort by timestamp descending (most recent first)
        readings.sort(key=lambda r: r.timestamp, reverse=True)

        if max_results > 0:
            readings = readings[:max_results]

        return {
            "readings": [
                {
                    "reading_id": r.reading_id,
                    "sensor_id": r.sensor_id,
                    "timestamp": r.timestamp,
                    "raw_value": r.raw_value,
                    "corrected_value": r.corrected_value,
                    "unit": r.unit,
                    "qc_flags": r.qc_flags,
                    "qc_status": r.qc_status,
                    "quality_weight": r.quality_weight,
                }
                for r in readings
            ],
            "count": len(readings),
        }

    @tool
    def submit_reading(self, sensor_id: str, timestamp: str, value: float) -> dict:
        """Submits a raw sensor reading.

        The environment applies drift, runs QC checks, updates quality scores,
        and generates alerts as needed.

        Args:
            sensor_id: Sensor ID.
            timestamp: ISO 8601 timestamp of reading.
            value: Raw measurement value (drift will be applied).

        Returns:
            The Reading object with all QC results visible.
        """
        try:
            sen = self._get_sensor(sensor_id)
        except ValueError as e:
            return {"error": str(e)}

        if sen.status in ("offline", "faulted", "retired"):
            return {"error": "Sensor is not operational"}

        ts = _parse_iso(timestamp)
        now = self._now()

        # Timestamp cannot be > 1 hour in the future
        if ts > now + timedelta(hours=1):
            return {"error": "Timestamp cannot be in the future"}

        # Update current time if timestamp is later
        if ts > now:
            self._set_now(ts)

        # Value must be physically plausible
        param = sen.parameter
        pmin, pmax = PARAM_PLAUSIBLE.get(param, (-1e9, 1e9))
        if value < pmin - 50 or value > pmax + 50:
            return {"error": "Value outside physically plausible range"}

        # Apply drift
        raw_value = self._apply_drift_to_value(sen, value)
        corrected_value = self._apply_correction(sen, raw_value)

        unit = PARAM_UNITS.get(param, "")

        # Create reading
        reading_id = self._make_id("rdg", 10, "id_counter_rdg")
        reading = Reading(
            reading_id=reading_id,
            sensor_id=sensor_id,
            timestamp=timestamp,
            raw_value=raw_value,
            corrected_value=corrected_value if sen.drift_level > 0 else None,
            unit=unit,
        )

        # Collect all readings at this timestamp for this station (for internal consistency)
        station_id = sen.station_id
        all_readings_at_time = [
            r for r in self.config.readings.values()
            if abs((_parse_iso(r.timestamp) - ts).total_seconds()) < 300  # Within 5 minutes
        ]
        all_readings_at_time.append(reading)

        # Run QC checks
        self._run_qc_checks(sen, reading, all_readings_at_time)

        # Update sensor counters
        sen.reading_count += 1

        # Check for regulatory exceedances
        self._check_regulatory_exceedances(sen, reading)

        # Store reading
        self.config.readings[reading_id] = reading

        # Update station quality score
        try:
            stn = self._get_station(station_id)
            self._update_quality_score(stn)
        except ValueError:
            pass

        # Update consecutive clean hours
        clean_key = station_id
        if clean_key not in self.config.consecutive_clean_hours:
            self.config.consecutive_clean_hours[clean_key] = 0
        if reading.qc_status == "pass":
            self.config.consecutive_clean_hours[clean_key] += 1
        else:
            self.config.consecutive_clean_hours[clean_key] = 0

        return {
            "reading_id": reading_id,
            "sensor_id": sensor_id,
            "timestamp": timestamp,
            "raw_value": raw_value,
            "corrected_value": reading.corrected_value,
            "unit": unit,
            "qc_flags": reading.qc_flags,
            "qc_status": reading.qc_status,
            "quality_weight": reading.quality_weight,
        }

    @tool
    def calibrate_sensor(self, sensor_id: str, calibration_type: str,
                         reference_station_id: Optional[str] = None) -> dict:
        """Performs sensor calibration.

        Args:
            sensor_id: Sensor ID.
            calibration_type: Method: factory, field_co_location, lab, remote.
            reference_station_id: Reference station ID (required if type=field_co_location).

        Returns:
            The CalibrationEvent (includes drift_before).
        """
        valid_types = {"factory", "field_co_location", "lab", "remote"}
        if calibration_type not in valid_types:
            return {"error": f"Invalid calibration type. Must be one of: {', '.join(sorted(valid_types))}"}

        try:
            sen = self._get_sensor(sensor_id)
        except ValueError as e:
            return {"error": str(e)}

        if sen.status not in ("operational", "degraded"):
            return {"error": "Cannot calibrate a non-operational sensor"}

        if calibration_type == "field_co_location" and not reference_station_id:
            return {"error": "Co-location calibration requires a reference station"}

        if reference_station_id:
            ref = self.config.reference_stations.get(reference_station_id)
            if not ref:
                return {"error": "Reference station not found"}
            if not ref.is_active:
                return {"error": "Reference station is not active"}

            # Check distance
            try:
                stn = self._get_station(sen.station_id)
            except ValueError:
                return {"error": "Sensor's station not found"}

            dist = _haversine_km(stn.latitude, stn.longitude, ref.latitude, ref.longitude)
            if dist > 50:
                return {"error": "Reference station is too distant for co-location calibration (max 50km)"}

        now = self._now()
        now_str = self.config.current_time
        due_str = _format_iso(now + timedelta(days=90))

        # Record drift_before
        drift_before = sen.drift_level

        # Update sensitivity and offset based on calibration type
        if calibration_type == "factory":
            new_sensitivity = 1.0
            new_offset = 0.0
        elif calibration_type == "field_co_location" and reference_station_id:
            # Co-location calibration with reference: compute better coefficients
            new_sensitivity = max(0.5, min(2.0, sen.sensitivity * (1.0 - drift_before * 0.5)))
            new_offset = max(-10.0, min(10.0, sen.offset - drift_before * 5.0))
        elif calibration_type == "lab":
            new_sensitivity = max(0.5, min(2.0, 1.0 - drift_before * 0.3))
            new_offset = 0.0
        else:  # remote
            new_sensitivity = max(0.5, min(2.0, sen.sensitivity * (1.0 - drift_before * 0.2)))
            new_offset = max(-10.0, min(10.0, sen.offset - drift_before * 2.0))

        # Save old values for retroactive correction
        old_drift = sen.drift_level
        old_offset = sen.offset

        # Reset drift
        sen.drift_level = 0.0
        sen.sensitivity = new_sensitivity
        sen.offset = new_offset
        sen.last_calibration_date = now_str
        sen.calibration_due_date = due_str

        # If sensor was degraded, restore to operational
        if sen.status == "degraded":
            sen.status = "operational"

        # Create calibration event
        cal_id = self._make_id("cal", 8, "id_counter_cal")
        cal_event = CalibrationEvent(
            calibration_id=cal_id,
            sensor_id=sensor_id,
            calibration_date=now_str,
            calibration_type=calibration_type,
            reference_station_id=reference_station_id,
            sensitivity_new=new_sensitivity,
            offset_new=new_offset,
            drift_before=drift_before,
            notes=f"Calibration performed. Type: {calibration_type}.",
            created_at=now_str,
        )
        self.config.calibration_events[cal_id] = cal_event

        # Clear calibration_overdue alerts for this sensor
        for alert_id, alert in list(self.config.quality_alerts.items()):
            if alert.resolved_at is not None:
                continue
            if alert.sensor_id == sensor_id and alert.alert_type == "calibration_overdue":
                alert.resolved_at = now_str
                alert.resolved_by_action = f"Calibrated sensor {sensor_id}"

        # Retroactively correct readings in the last 24 hours if reference provided
        if reference_station_id and calibration_type == "field_co_location":
            # Determine sign based on parameter type (same logic as _apply_correction)
            if sen.parameter in {"pm2_5", "pm10", "no2", "o3", "co", "wind_speed", "temperature"}:
                sign = 1.0
            else:
                sign = -1.0
            for r in self.config.readings.values():
                if r.sensor_id == sensor_id:
                    r_ts = _parse_iso(r.timestamp)
                    if abs((now - r_ts).total_seconds()) <= 86400:
                        # Correct the reading using old drift/offset (before they were reset)
                        corrected = (r.raw_value - old_offset) / (1.0 + old_drift * sign)
                        r.corrected_value = corrected
                        # This correction might fix exceedances but we keep them logged
                        # (they remain in the exceedance_log for historical accuracy)

        # Update quality score (calibration gives +5)
        try:
            stn = self._get_station(sen.station_id)
            stn.quality_score = min(100, stn.quality_score + 5)
            stn.quality_status = _quality_band(stn.quality_score)
        except ValueError:
            pass

        return {
            "calibration_id": cal_id,
            "sensor_id": sensor_id,
            "calibration_date": now_str,
            "calibration_type": calibration_type,
            "reference_station_id": reference_station_id,
            "sensitivity_new": new_sensitivity,
            "offset_new": new_offset,
            "drift_before": drift_before,
            "notes": cal_event.notes,
            "created_at": now_str,
        }

    @tool
    def get_calibration_history(self, sensor_id: str) -> dict:
        """Returns all CalibrationEvents for a sensor, ordered by date descending.

        Each event includes drift_before value — the only place drift_level
        is explicitly visible after the fact.

        Args:
            sensor_id: Sensor ID.

        Returns:
            List of CalibrationEvents.
        """
        try:
            sen = self._get_sensor(sensor_id)
        except ValueError as e:
            return {"error": str(e)}

        events = [
            e for e in self.config.calibration_events.values()
            if e.sensor_id == sensor_id
        ]
        events.sort(key=lambda e: e.calibration_date, reverse=True)

        return {
            "sensor_id": sensor_id,
            "calibration_events": [
                {
                    "calibration_id": e.calibration_id,
                    "calibration_date": e.calibration_date,
                    "calibration_type": e.calibration_type,
                    "reference_station_id": e.reference_station_id,
                    "sensitivity_new": e.sensitivity_new,
                    "offset_new": e.offset_new,
                    "drift_before": e.drift_before,
                    "notes": e.notes,
                }
                for e in events
            ],
            "count": len(events),
        }

    @tool
    def run_quality_assessment(self, station_id: str) -> dict:
        """Runs a comprehensive quality assessment on the station.

        Args:
            station_id: Station ID.

        Returns:
            Updated quality_score, quality_status, and per-sensor findings.
        """
        try:
            stn = self._get_station(station_id)
        except ValueError as e:
            return {"error": str(e)}

        sensors = self._get_sensors_for_station(station_id)
        findings = []

        for sen in sensors:
            drift_estimate = round(sen.drift_level, 4)
            cal_status = "ok"
            if sen.calibration_due_date:
                due = _parse_iso(sen.calibration_due_date)
                if self._now() > due:
                    cal_status = "overdue"
                elif (due - self._now()).total_seconds() <= 7 * 86400:
                    cal_status = "due_soon"

            # Count recent QC failures
            recent_readings = [
                r for r in self.config.readings.values()
                if r.sensor_id == sen.sensor_id
            ]
            recent_fails = sum(1 for r in recent_readings if r.qc_status in ("warning", "fail"))

            findings.append({
                "sensor_id": sen.sensor_id,
                "parameter": sen.parameter,
                "status": sen.status,
                "drift_level_estimate": drift_estimate,
                "calibration_status": cal_status,
                "last_calibration_date": sen.last_calibration_date,
                "total_readings": sen.reading_count,
                "recent_qc_failures": recent_fails,
            })

        # Update quality score
        self._update_quality_score(stn)

        # Generate alerts for quality degradation
        if stn.quality_score < 50:
            self._create_alert(
                station_id=station_id,
                sensor_id=None,
                alert_type="quality_degraded",
                severity="critical",
                description=f"Station {station_id} quality score {stn.quality_score} is critically low ({stn.quality_status})"
            )
        elif stn.quality_score < 70:
            self._create_alert(
                station_id=station_id,
                sensor_id=None,
                alert_type="quality_degraded",
                severity="warning",
                description=f"Station {station_id} quality score {stn.quality_score} is degraded ({stn.quality_status})"
            )

        return {
            "station_id": station_id,
            "quality_score": stn.quality_score,
            "quality_status": stn.quality_status,
            "sensor_findings": findings,
        }

    @tool
    def list_alerts(self, station_id: Optional[str] = None,
                    severity: Optional[str] = None,
                    alert_type: Optional[str] = None,
                    resolved: bool = False) -> dict:
        """Returns QualityAlerts matching filters.

        Args:
            station_id: Filter by station (optional).
            severity: Filter by severity (optional).
            alert_type: Filter by alert type (optional).
            resolved: If true, return resolved alerts; if false, return unresolved (default false).

        Returns:
            List of QualityAlerts.
        """
        alerts = list(self.config.quality_alerts.values())

        if station_id:
            alerts = [a for a in alerts if a.station_id == station_id]
        if severity:
            alerts = [a for a in alerts if a.severity == severity]
        if alert_type:
            alerts = [a for a in alerts if a.alert_type == alert_type]

        if not resolved:
            alerts = [a for a in alerts if a.resolved_at is None]
        else:
            alerts = [a for a in alerts if a.resolved_at is not None]

        alerts.sort(key=lambda a: a.generated_at, reverse=True)

        return {
            "alerts": [
                {
                    "alert_id": a.alert_id,
                    "station_id": a.station_id,
                    "sensor_id": a.sensor_id,
                    "alert_type": a.alert_type,
                    "severity": a.severity,
                    "description": a.description,
                    "generated_at": a.generated_at,
                    "resolved_at": a.resolved_at,
                    "resolved_by_action": a.resolved_by_action,
                }
                for a in alerts
            ],
            "count": len(alerts),
        }

    @tool
    def resolve_alert(self, alert_id: str, resolution_action: str) -> dict:
        """Marks a QualityAlert as resolved.

        Args:
            alert_id: Alert ID.
            resolution_action: Description of resolution action (max 500 chars).

        Returns:
            The updated QualityAlert.
        """
        alert = self.config.quality_alerts.get(alert_id)
        if alert is None:
            return {"error": "Alert not found"}
        if alert.resolved_at is not None:
            return {"error": "Alert already resolved"}

        alert.resolved_at = self.config.current_time
        alert.resolved_by_action = resolution_action[:500]

        # Update quality score (+2)
        try:
            stn = self._get_station(alert.station_id)
            stn.quality_score = min(100, stn.quality_score + 2)
            stn.quality_status = _quality_band(stn.quality_score)
        except ValueError:
            pass

        return {
            "alert_id": alert.alert_id,
            "station_id": alert.station_id,
            "sensor_id": alert.sensor_id,
            "alert_type": alert.alert_type,
            "severity": alert.severity,
            "description": alert.description,
            "generated_at": alert.generated_at,
            "resolved_at": alert.resolved_at,
            "resolved_by_action": alert.resolved_by_action,
        }

    @tool
    def perform_station_maintenance(self, station_id: str) -> dict:
        """Performs routine maintenance on a station, granting +10 quality score recovery.

        Args:
            station_id: Station ID.

        Returns:
            Updated station details.
        """
        try:
            stn = self._get_station(station_id)
        except ValueError as e:
            return {"error": str(e)}

        stn.last_maintenance_at = self.config.current_time
        stn.quality_score = min(100, stn.quality_score + 10)
        stn.quality_status = _quality_band(stn.quality_score)

        return {
            "station_id": stn.station_id,
            "name": stn.name,
            "status": stn.status,
            "quality_score": stn.quality_score,
            "quality_status": stn.quality_status,
            "last_maintenance_at": stn.last_maintenance_at,
        }

    @tool
    def get_nearby_stations(self, station_id: str, radius_km: float = 10.0) -> dict:
        """Returns nearby stations and reference stations within radius.

        Args:
            station_id: Station ID.
            radius_km: Search radius in km (default 10.0, max 50.0).

        Returns:
            List of nearby stations with distances.
        """
        if radius_km < 0 or radius_km > 50:
            return {"error": "Radius must be between 0 and 50 km"}

        try:
            stn = self._get_station(station_id)
        except ValueError as e:
            return {"error": str(e)}

        nearby = self._get_nearby_stations_internal(stn, radius_km)
        results = []
        for nid, dist in nearby:
            if nid.startswith("ref_"):
                ref = self.config.reference_stations.get(nid)
                if ref:
                    results.append({
                        "station_id": nid,
                        "name": ref.name,
                        "type": "reference",
                        "distance_km": round(dist, 3),
                        "parameters": ref.parameters,
                    })
            else:
                stn2 = self.config.stations.get(nid)
                if stn2:
                    results.append({
                        "station_id": nid,
                        "name": stn2.name,
                        "type": "monitoring",
                        "distance_km": round(dist, 3),
                    })

        return {
            "station_id": station_id,
            "radius_km": radius_km,
            "nearby_stations": results,
            "count": len(results),
        }

    @tool
    def compare_with_reference(self, sensor_id: str, reference_station_id: str,
                               lookback_hours: int = 24) -> dict:
        """Compares recent readings from the sensor against a reference station.

        Args:
            sensor_id: Sensor ID.
            reference_station_id: Reference station ID.
            lookback_hours: Hours to look back (default 24, max 168).

        Returns:
            Statistical comparison including drift_level estimate.
        """
        if lookback_hours < 1 or lookback_hours > 168:
            return {"error": "Lookback hours must be between 1 and 168"}

        try:
            sen = self._get_sensor(sensor_id)
        except ValueError as e:
            return {"error": str(e)}

        ref = self.config.reference_stations.get(reference_station_id)
        if not ref:
            return {"error": "Reference station not found"}
        if not ref.is_active:
            return {"error": "Reference station is not active"}

        # Check parameter
        if sen.parameter not in ref.parameters:
            return {"error": "Reference station does not measure this parameter"}

        # Check distance
        try:
            stn = self._get_station(sen.station_id)
        except ValueError:
            return {"error": "Sensor's station not found"}

        dist = _haversine_km(stn.latitude, stn.longitude, ref.latitude, ref.longitude)
        if dist > 50:
            return {"error": "Stations are too distant for meaningful comparison"}

        # Get sensor readings in lookback period
        now = self._now()
        lookback_start = now - timedelta(hours=lookback_hours)
        sensor_readings = [
            r for r in self.config.readings.values()
            if r.sensor_id == sensor_id
            and _parse_iso(r.timestamp) >= lookback_start
        ]

        if len(sensor_readings) < 10:
            return {"error": f"Insufficient data for comparison: only {len(sensor_readings)} readings found (minimum 10 required)"}

        # For comparison, we use the corrected_value if available, otherwise raw_value
        sensor_vals = [r.corrected_value if r.corrected_value is not None else r.raw_value for r in sensor_readings]

        # Reference station: we simulate reference readings as "truth" values
        # Since reference stations don't store readings in our system, we estimate
        # that their readings would be close to the sensor's corrected values
        # but with no drift. For actual comparison, we use the sensor's raw values
        # vs expected values based on the reference's known accuracy.
        
        # The comparison estimates drift based on the deviation between raw and corrected
        mean_diff = sum(r.raw_value - (r.corrected_value if r.corrected_value is not None else r.raw_value)
                       for r in sensor_readings) / len(sensor_readings)
        max_dev = max(abs(r.raw_value - (r.corrected_value if r.corrected_value is not None else r.raw_value))
                     for r in sensor_readings)

        # Estimate drift level from comparison statistics (not internal drift_level)
        # Use the deviation between raw and corrected values as a proxy for drift
        if len(sensor_vals) > 0 and max(abs(v) for v in sensor_vals) > 0:
            deviation_ratio = abs(mean_diff) / max(0.001, max(abs(v) for v in sensor_vals))
            drift_estimate = min(0.25, max(0.0, deviation_ratio))
        else:
            drift_estimate = 0.0
        # Add deterministic noise to prevent exact reconstruction of internal drift_level
        noise_seed = sen.sensor_id + (sensor_readings[-1].reading_id if sensor_readings else "no_data")
        noise = _random.Random(noise_seed).uniform(-0.005, 0.005)
        drift_estimate = round(max(0.0, min(0.25, drift_estimate + noise)), 4)

        # Correlation with reference (simulated: since reference is ground truth,
        # we compute how well the sensor's corrected values would correlate)
        # We use a simplified estimate based on drift_estimate
        corr = max(0.0, 1.0 - drift_estimate * 3.0)

        return {
            "sensor_id": sensor_id,
            "reference_station_id": reference_station_id,
            "parameter": sen.parameter,
            "lookback_hours": lookback_hours,
            "readings_analyzed": len(sensor_readings),
            "mean_difference": round(mean_diff, 4),
            "max_deviation": round(max_dev, 4),
            "correlation_coefficient": round(corr, 4),
            "drift_level_estimate": round(drift_estimate, 4),
        }

    @tool
    def generate_compliance_report(self, station_id: str,
                                   start_date: str, end_date: str) -> dict:
        """Generates a regulatory compliance report for the station.

        Args:
            station_id: Station ID.
            start_date: ISO 8601 start date of reporting period.
            end_date: ISO 8601 end date of reporting period.

        Returns:
            The ComplianceReport.
        """
        try:
            stn = self._get_station(station_id)
        except ValueError as e:
            return {"error": str(e)}

        # Check quality score >= 50
        if stn.quality_score < 50:
            return {
                "error": f"Station data quality is too low for compliance reporting. "
                         f"Current quality_status: {stn.quality_status}. "
                         f"Perform calibration and quality maintenance first."
            }

        # Check data completeness >= 75%
        sensors = self._get_sensors_for_station(station_id)
        active_sensors = [s for s in sensors if s.status not in ("retired", "offline")]
        if not active_sensors:
            return {"error": "No active sensors at station"}

        start_dt = _parse_iso(start_date)
        end_dt = _parse_iso(end_date)
        total_days = max(1, (end_dt - start_dt).total_seconds() / 86400.0)
        expected_readings = len(active_sensors) * int(total_days * 24)  # 1 per hour per sensor

        actual_readings = sum(
            1 for r in self.config.readings.values()
            if r.sensor_id in {s.sensor_id for s in active_sensors}
            and start_dt <= _parse_iso(r.timestamp) <= end_dt
        )

        completeness = min(100.0, (actual_readings / max(expected_readings, 1)) * 100.0)

        if completeness < 75.0:
            return {
                "error": f"Insufficient data completeness ({completeness:.1f}%) "
                         f"for compliance reporting. Minimum 75% required."
            }

        # Assess pollutants against NAAQS
        pollutant_sensors = [s for s in active_sensors if s.parameter in POLLUTANT_PARAMS]
        parameters_assessed = list(set(s.parameter for s in pollutant_sensors))
        parameters_assessed.sort()

        exceedances = {}
        for param in parameters_assessed:
            exceedances[param] = []
            thresholds = NAAQS_THRESHOLDS.get(param, {})
            # Check readings for exceedances
            param_sensor_ids = {s.sensor_id for s in pollutant_sensors if s.parameter == param}
            param_readings = [
                r for r in self.config.readings.values()
                if r.sensor_id in param_sensor_ids
                and start_dt <= _parse_iso(r.timestamp) <= end_dt
            ]
            for r in param_readings:
                val = r.corrected_value if r.corrected_value is not None else r.raw_value
                for period, threshold in thresholds.items():
                    if val > threshold:
                        exceedances[param].append({
                            "date": r.timestamp,
                            "value": round(val, 4),
                            "threshold": threshold,
                            "period": period,
                            "reading_id": r.reading_id,
                        })

        # Determine overall compliance
        # Count exceedances per parameter
        non_attainment = False
        for param, events in exceedances.items():
            threshold_count = len(events)
            # Simplified: more than 1 exceedance for PM10 24h, more than 7 for PM2.5 24h,
            # any for annual standards leads to non-attainment
            if param == "pm10":
                if threshold_count > 1:
                    non_attainment = True
            elif param == "pm2_5":
                # Check 24h exceedances (98th percentile ≈ 7/year)
                twentyfour_h_events = [e for e in events if e.get("period") == "24h"]
                if len(twentyfour_h_events) > 7:
                    non_attainment = True
            elif param in ("no2", "o3", "co"):
                if threshold_count > 0:
                    non_attainment = True

        overall_compliance = "non_attainment" if non_attainment else "attainment"

        # Generate report
        report_id = self._make_id("rpt", 8, "id_counter_rpt")
        report = ComplianceReport(
            report_id=report_id,
            station_id=station_id,
            reporting_period_start=start_date,
            reporting_period_end=end_date,
            parameters_assessed=parameters_assessed,
            exceedances=exceedances,
            overall_compliance=overall_compliance,
            data_completeness_pct=round(completeness, 2),
            quality_at_reporting=stn.quality_status,
            generated_at=self.config.current_time,
        )
        self.config.compliance_reports[report_id] = report

        return {
            "report_id": report_id,
            "station_id": station_id,
            "reporting_period_start": start_date,
            "reporting_period_end": end_date,
            "parameters_assessed": parameters_assessed,
            "exceedances": exceedances,
            "overall_compliance": overall_compliance,
            "data_completeness_pct": round(completeness, 2),
            "quality_at_reporting": stn.quality_status,
            "generated_at": self.config.current_time,
        }


TOOL_CLASS = EnvSight
