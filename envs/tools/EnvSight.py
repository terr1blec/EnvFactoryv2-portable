"""
EnvSight — Environmental Monitoring and Data Quality Platform

Manages distributed monitoring stations with hidden sensor calibration drift,
multi-layered quality checks, and shared quality score constraints.
"""

import re
import math
from typing import Dict, List, Optional, Tuple, Any
from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

PARAMETER_INFO = {
    "temperature": {"unit": "°C", "min": -40.0, "max": 55.0},
    "humidity": {"unit": "%", "min": 0.0, "max": 100.0},
    "pressure": {"unit": "hPa", "min": 870.0, "max": 1085.0},
    "wind_speed": {"unit": "m/s", "min": 0.0, "max": 60.0},
    "wind_direction": {"unit": "degrees", "min": 0.0, "max": 360.0},
    "pm2_5": {"unit": "µg/m³", "min": 0.0, "max": 1000.0},
    "pm10": {"unit": "µg/m³", "min": 0.0, "max": 2000.0},
    "no2": {"unit": "ppb", "min": 0.0, "max": 500.0},
    "o3": {"unit": "ppb", "min": 0.0, "max": 300.0},
    "co": {"unit": "ppm", "min": 0.0, "max": 50.0},
}

# NAAQS thresholds (primary standards)
NAAQS_THRESHOLDS = {
    "pm2_5": {"24h": 35.0, "annual": 9.0},
    "pm10": {"24h": 150.0},
    "no2": {"1h": 100.0, "annual": 53.0},
    "o3": {"8h": 70.0},
    "co": {"8h": 9.0, "1h": 35.0},
}

POLLUTANT_PARAMS = {"pm2_5", "pm10", "no2", "o3", "co"}

# Drift accumulation
DRIFT_BASE_RATE = 0.0003
DRIFT_ACCELERATED_RATE = 0.0006
DRIFT_ACCELERATE_AFTER_DAYS = 60
MAX_DRIFT = 0.25

# Quality score constants
QC_FAIL_PENALTY = 0.5
CALIBRATION_BONUS = 5.0
ALERT_RESOLVE_BONUS = 2.0
MAINTENANCE_BONUS = 10.0
CLEAN_DAY_BONUS = 2.0
OVERDUE_PENALTY_PER_SENSOR = 2.0
WARNING_ALERT_PENALTY = 1.0
CRITICAL_ALERT_PENALTY = 3.0
INCOMPLETE_DATA_PENALTY = 1.0

SPATIAL_SIGMA_THRESHOLD = 3.0

# Sensor status transitions
SENSOR_STATUS_TRANSITIONS = {
    "operational": ["degraded", "faulted", "offline", "retired"],
    "degraded": ["operational", "faulted", "offline", "retired"],
    "faulted": ["operational", "offline", "retired"],
    "offline": ["operational", "retired"],
    "retired": [],
}


# ---------------------------------------------------------------------------
# Helpers (deterministic date arithmetic)
# ---------------------------------------------------------------------------

def _parse_date_to_days(date_str: str) -> int:
    """Convert an ISO-8601 date to an integer day count."""
    date_part = date_str[:10]
    parts = date_part.split("-")
    y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
    month_days = [0, 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    days = y * 365 + y // 4 - y // 100 + y // 400
    for i in range(1, m):
        days += month_days[i]
    if m > 2 and (y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)):
        days += 1
    days += d
    return days


def _days_between(d1: str, d2: str) -> int:
    """Days between two ISO date/datetime strings (d2 - d1)."""
    return _parse_date_to_days(d2[:10]) - _parse_date_to_days(d1[:10])


def _days_to_date(days: int) -> Tuple[int, int, int]:
    """Convert day count back to (year, month, day)."""
    y = days // 365
    while True:
        leap_days = y // 4 - y // 100 + y // 400
        yd = y * 365 + leap_days
        if yd > days:
            y -= 1
        else:
            break
    leap_days = y // 4 - y // 100 + y // 400
    remaining = days - (y * 365 + leap_days)
    if remaining < 1:
        y -= 1
        leap_days = y // 4 - y // 100 + y // 400
        remaining = days - (y * 365 + leap_days)
    month_days = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    if y % 4 == 0 and (y % 100 != 0 or y % 400 == 0):
        month_days[1] = 29
    m = 1
    for md in month_days:
        if remaining <= md:
            break
        remaining -= md
        m += 1
    return y, m, remaining


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Haversine distance between two lat/lon points in kilometres."""
    R = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _time_diff_minutes(t1: str, t2: str) -> int:
    """Difference in minutes between two ISO time strings (t2 - t1)."""
    h1, m1 = int(t1[11:13]), int(t1[14:16])
    h2, m2 = int(t2[11:13]), int(t2[14:16])
    return (h2 * 60 + m2) - (h1 * 60 + m1)


# ---------------------------------------------------------------------------
# Entity Models
# ---------------------------------------------------------------------------

class Station(BaseModel):
    """A physical environmental monitoring location."""
    station_id: str = Field(default="", description="Unique identifier, pattern stn_[a-z0-9]{8}")
    name: str = Field(..., min_length=1, max_length=200, description="Human-readable station name")
    latitude: float = Field(..., ge=-90.0, le=90.0, description="WGS84 latitude")
    longitude: float = Field(..., ge=-180.0, le=180.0, description="WGS84 longitude")
    altitude_m: int = Field(..., ge=-100, le=8000, description="Altitude in meters")
    timezone: str = Field(default="UTC", description="IANA timezone ID")
    status: str = Field(default="active", pattern=r"^(active|inactive|faulted|decommissioned)$")
    quality_score: int = Field(default=100, ge=0, le=100, description="Composite data quality score")
    quality_status: str = Field(default="excellent", pattern=r"^(excellent|good|advisory|caution|unreliable)$")
    epa_region: str = Field(..., pattern=r"^(?:[1-9]|10)$", description="EPA region code")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp")
    last_maintenance_at: Optional[str] = Field(default=None, description="ISO 8601 last maintenance timestamp")


class Sensor(BaseModel):
    """A single measurement device at a station."""
    sensor_id: str = Field(default="", description="Unique identifier, pattern sen_[a-z0-9]{8}")
    station_id: str = Field(..., description="Parent station identifier")
    parameter: str = Field(..., description="Measured parameter")
    model: str = Field(..., min_length=1, max_length=100, description="Sensor model name")
    manufacturer: str = Field(..., min_length=1, max_length=100, description="Sensor manufacturer")
    status: str = Field(default="operational", pattern=r"^(operational|degraded|faulted|offline|retired)$")
    drift_level: float = Field(default=0.0, ge=0.0, le=0.25, exclude=True, description="Hidden drift factor")
    last_calibration_date: Optional[str] = Field(default=None, description="ISO 8601 calibration timestamp")
    calibration_due_date: Optional[str] = Field(default=None, description="Computed due date (90d after calibration)")
    sensitivity: float = Field(default=1.0, ge=0.5, le=2.0, description="Sensitivity coefficient (applied in drift)")
    offset: float = Field(default=0.0, ge=-10.0, le=10.0, description="Offset coefficient")
    installed_date: str = Field(default="", description="ISO 8601 deployment timestamp")
    reading_count: int = Field(default=0, ge=0, description="Total readings produced")
    qc_failure_count: int = Field(default=0, ge=0, description="Total QC failures")


class Reading(BaseModel):
    """A single measurement observation from a sensor."""
    reading_id: str = Field(default="", description="Unique identifier, pattern rdg_[a-z0-9]{10}")
    sensor_id: str = Field(..., description="Producing sensor identifier")
    timestamp: str = Field(..., description="ISO 8601 reading timestamp")
    raw_value: float = Field(..., description="Raw measurement (may include drift)")
    corrected_value: Optional[float] = Field(default=None, description="Value after drift correction")
    unit: str = Field(..., description="Unit of measurement")
    qc_flags: List[str] = Field(default=[], description="QC flags raised")
    qc_status: str = Field(default="unchecked", pattern=r"^(pass|warning|fail|unchecked)$")
    quality_weight: float = Field(default=1.0, ge=0.0, le=1.0, description="Data quality weight")


class ReferenceStation(BaseModel):
    """A regulatory-grade monitoring station (ground truth)."""
    reference_id: str = Field(default="", description="Unique identifier, pattern ref_[a-z0-9]{6}")
    name: str = Field(..., min_length=1, max_length=200, description="Station name")
    latitude: float = Field(..., ge=-90.0, le=90.0, description="WGS84 latitude")
    longitude: float = Field(..., ge=-180.0, le=180.0, description="WGS84 longitude")
    parameters: List[str] = Field(..., description="Parameters measured")
    agency: str = Field(..., min_length=1, max_length=100, description="Operating agency")
    is_active: bool = Field(default=True, description="Whether actively reporting")


class CalibrationEvent(BaseModel):
    """Records a sensor calibration."""
    calibration_id: str = Field(default="", description="Unique identifier, pattern cal_[a-z0-9]{8}")
    sensor_id: str = Field(..., description="Calibrated sensor")
    calibration_date: str = Field(..., description="ISO 8601 calibration timestamp")
    calibration_type: str = Field(..., pattern=r"^(factory|field_co_location|lab|remote)$")
    reference_station_id: Optional[str] = Field(default=None, description="Reference station used")
    sensitivity_new: float = Field(..., ge=0.5, le=2.0, description="Updated sensitivity")
    offset_new: float = Field(..., ge=-10.0, le=10.0, description="Updated offset")
    drift_before: float = Field(..., ge=0.0, le=0.25, description="Drift before calibration")
    notes: str = Field(default="", max_length=1000, description="Calibration notes")
    created_at: str = Field(default="", description="ISO 8601 record creation timestamp")


class QualityAlert(BaseModel):
    """An automatically generated quality anomaly notice."""
    alert_id: str = Field(default="", description="Unique identifier, pattern alrt_[a-z0-9]{8}")
    station_id: str = Field(..., description="Affected station")
    sensor_id: Optional[str] = Field(default=None, description="Affected sensor (null = station-wide)")
    alert_type: str = Field(..., pattern=r"^(drift_detected|calibration_overdue|spatial_anomaly|range_exceedance|physical_inconsistency|quality_degraded|regulatory_breach)$")
    severity: str = Field(..., pattern=r"^(info|warning|critical)$")
    description: str = Field(..., max_length=500, description="Human-readable description")
    generated_at: str = Field(default="", description="ISO 8601 generation timestamp")
    resolved_at: Optional[str] = Field(default=None, description="ISO 8601 resolution timestamp")
    resolved_by_action: Optional[str] = Field(default=None, description="Which action resolved it")


class ComplianceReport(BaseModel):
    """Regulatory assessment against NAAQS standards."""
    report_id: str = Field(default="", description="Unique identifier, pattern rpt_[a-z0-9]{8}")
    station_id: str = Field(..., description="Assessed station")
    reporting_period_start: str = Field(..., description="ISO 8601 start date")
    reporting_period_end: str = Field(..., description="ISO 8601 end date")
    parameters_assessed: List[str] = Field(..., description="Parameters assessed")
    exceedances: Dict[str, List[Dict[str, Any]]] = Field(default={}, description="Exceedance events per parameter")
    overall_compliance: str = Field(..., pattern=r"^(attainment|non_attainment|insufficient_data)$")
    data_completeness_pct: float = Field(..., ge=0.0, le=100.0, description="Percent expected readings valid")
    quality_at_reporting: str = Field(..., pattern=r"^(excellent|good|advisory|caution|unreliable)$")
    generated_at: str = Field(default="", description="ISO 8601 generation timestamp")


# ---------------------------------------------------------------------------
# Main State Model
# ---------------------------------------------------------------------------

class EnvSightScenario(BaseModel):
    """Top-level scenario model holding the full EnvSight state."""
    current_time: str = Field(default="2024-06-15T00:00:00Z", description="Current simulation time")

    # Counters for deterministic ID generation
    station_counter: int = Field(default=3, ge=0, description="Counter for stn_ IDs")
    sensor_counter: int = Field(default=14, ge=0, description="Counter for sen_ IDs")
    reading_counter: int = Field(default=0, ge=0, description="Counter for rdg_ IDs")
    calibration_counter: int = Field(default=0, ge=0, description="Counter for cal_ IDs")
    alert_counter: int = Field(default=0, ge=0, description="Counter for alrt_ IDs")
    report_counter: int = Field(default=0, ge=0, description="Counter for rpt_ IDs")
    time_advance_days: int = Field(default=0, ge=0, description="Days advanced since start")

    # Core data stores
    stations: Dict[str, Station] = Field(default={}, description="Stations keyed by station_id")
    sensors: Dict[str, Sensor] = Field(default={}, description="Sensors keyed by sensor_id")
    readings: List[Reading] = Field(default=[], description="All readings in order")
    reference_stations: Dict[str, ReferenceStation] = Field(default={}, description="Reference stations keyed by reference_id")
    calibration_events: List[CalibrationEvent] = Field(default=[], description="All calibration events")
    quality_alerts: List[QualityAlert] = Field(default=[], description="All quality alerts")
    compliance_reports: List[ComplianceReport] = Field(default=[], description="All compliance reports")


DATABASE_SCHEMA = [
    Station,
    Sensor,
    Reading,
    ReferenceStation,
    CalibrationEvent,
    QualityAlert,
    ComplianceReport,
    EnvSightScenario,
]


# ---------------------------------------------------------------------------
# Pre-seeded Data
# ---------------------------------------------------------------------------

def _build_pre_seeded_config() -> dict:
    """Build the pre-seeded state with 10 reference stations and 3 regular stations."""
    current_time = "2024-06-15T00:00:00Z"

    # Reference stations
    refs = {
        "ref_001": ReferenceStation(
            reference_id="ref_001", name="Queens College CSNY",
            latitude=40.7361, longitude=-73.8215,
            parameters=["pm2_5", "pm10", "no2", "o3", "co"],
            agency="NYSDEC", is_active=True,
        ),
        "ref_002": ReferenceStation(
            reference_id="ref_002", name="Manhattan PS 59",
            latitude=40.7549, longitude=-73.9840,
            parameters=["pm2_5", "no2", "o3"],
            agency="NYSDEC", is_active=True,
        ),
        "ref_003": ReferenceStation(
            reference_id="ref_003", name="LA North Main",
            latitude=34.0625, longitude=-118.2100,
            parameters=["pm2_5", "pm10", "no2", "o3", "co"],
            agency="CARB", is_active=True,
        ),
        "ref_004": ReferenceStation(
            reference_id="ref_004", name="Chicago Com Ed",
            latitude=41.8781, longitude=-87.6298,
            parameters=["pm2_5", "no2", "o3", "co"],
            agency="USEPA", is_active=True,
        ),
        "ref_005": ReferenceStation(
            reference_id="ref_005", name="Houston Aldine",
            latitude=29.9013, longitude=-95.3256,
            parameters=["pm2_5", "pm10", "no2", "o3"],
            agency="TCEQ", is_active=True,
        ),
        "ref_006": ReferenceStation(
            reference_id="ref_006", name="Phoenix Central",
            latitude=33.4484, longitude=-112.0740,
            parameters=["pm2_5", "pm10", "no2", "o3"],
            agency="ADEQ", is_active=True,
        ),
        "ref_007": ReferenceStation(
            reference_id="ref_007", name="Denver CAMP",
            latitude=39.7392, longitude=-104.9847,
            parameters=["pm2_5", "no2", "o3", "co"],
            agency="CDPHE", is_active=True,
        ),
        "ref_008": ReferenceStation(
            reference_id="ref_008", name="Seattle Beacon Hill",
            latitude=47.5792, longitude=-122.3067,
            parameters=["pm2_5", "no2", "o3"],
            agency="Puget Sound Clean Air", is_active=True,
        ),
        "ref_009": ReferenceStation(
            reference_id="ref_009", name="Miami Kendall",
            latitude=25.6880, longitude=-80.3173,
            parameters=["pm2_5", "no2", "o3", "co"],
            agency="FDEP", is_active=True,
        ),
        "ref_010": ReferenceStation(
            reference_id="ref_010", name="Boston Kenmore",
            latitude=42.3489, longitude=-71.0948,
            parameters=["pm2_5", "no2", "o3"],
            agency="MADEP", is_active=True,
        ),
    }
    ref_by_id = {k: v for k, v in refs.items()}

    def compute_drift(days: int) -> float:
        if days <= 0:
            return 0.0
        if days <= DRIFT_ACCELERATE_AFTER_DAYS:
            d = days * DRIFT_BASE_RATE
        else:
            d = (DRIFT_ACCELERATE_AFTER_DAYS * DRIFT_BASE_RATE +
                 (days - DRIFT_ACCELERATE_AFTER_DAYS) * DRIFT_ACCELERATED_RATE)
        return min(d, MAX_DRIFT)

    stations = {}
    sensors = {}

    # --- Station 1: Downtown Hub (stn_alpha01) ---
    stn1_id = "stn_alpha01"
    stn1_created = "2024-03-01T00:00:00Z"
    cal_date_1 = "2024-03-26T00:00:00Z"
    drift1 = compute_drift(_days_between(cal_date_1, current_time))

    stations[stn1_id] = Station(
        station_id=stn1_id, name="Downtown Hub",
        latitude=40.7400, longitude=-73.9900, altitude_m=10,
        timezone="US/Eastern", status="active",
        quality_score=92, quality_status="excellent",
        epa_region="2", created_at=stn1_created,
    )

    sensor_specs_1 = [
        ("temperature", "HMP155", "Vaisala", 0.035),
        ("humidity", "HMP155", "Vaisala", 0.035),
        ("pm2_5", "BAM-1020", "Met One Instruments", 0.030),
        ("no2", "T200", "Teledyne API", 0.032),
    ]
    for idx, (param, model, mfr, drift_val) in enumerate(sensor_specs_1):
        sid = f"sen_{idx + 1:08x}"
        sensors[sid] = Sensor(
            sensor_id=sid, station_id=stn1_id, parameter=param,
            model=model, manufacturer=mfr, status="operational",
            drift_level=drift_val,
            last_calibration_date=cal_date_1,
            calibration_due_date="2024-06-24T00:00:00Z",
            sensitivity=1.0, offset=0.0,
            installed_date=stn1_created,
        )

    # --- Station 2: Riverside (stn_beta02) ---
    stn2_id = "stn_beta02"
    stn2_created = "2024-03-05T00:00:00Z"
    cal_date_2 = "2024-03-22T00:00:00Z"
    drift2 = compute_drift(_days_between(cal_date_2, current_time))

    stations[stn2_id] = Station(
        station_id=stn2_id, name="Riverside",
        latitude=40.7500, longitude=-73.9700, altitude_m=15,
        timezone="US/Eastern", status="active",
        quality_score=88, quality_status="good",
        epa_region="2", created_at=stn2_created,
    )

    sensor_specs_2 = [
        ("temperature", "HMP155", "Vaisala", 0.038),
        ("humidity", "HMP155", "Vaisala", 0.038),
        ("pm2_5", "PA-II", "PurpleAir", 0.036),
        ("pm10", "PA-II", "PurpleAir", 0.036),
        ("no2", "Series 500", "Aeroqual", 0.040),
        ("o3", "Series 500", "Aeroqual", 0.040),
    ]
    base_idx = len(sensor_specs_1)
    for idx, (param, model, mfr, drift_val) in enumerate(sensor_specs_2):
        sid = f"sen_{base_idx + idx + 1:08x}"
        sensors[sid] = Sensor(
            sensor_id=sid, station_id=stn2_id, parameter=param,
            model=model, manufacturer=mfr, status="operational",
            drift_level=drift_val,
            last_calibration_date=cal_date_2,
            calibration_due_date="2024-06-20T00:00:00Z",
            sensitivity=1.0, offset=0.0,
            installed_date=stn2_created,
        )

    # --- Station 3: Industrial Corridor (stn_gamma03) ---
    stn3_id = "stn_gamma03"
    stn3_created = "2024-02-20T00:00:00Z"
    cal_date_3 = "2024-03-20T00:00:00Z"
    drift3 = compute_drift(_days_between(cal_date_3, current_time))

    stations[stn3_id] = Station(
        station_id=stn3_id, name="Industrial Corridor",
        latitude=40.7200, longitude=-73.9500, altitude_m=20,
        timezone="US/Eastern", status="active",
        quality_score=85, quality_status="good",
        epa_region="2", created_at=stn3_created,
    )

    sensor_specs_3 = [
        ("pm2_5", "PA-II", "PurpleAir", 0.040),
        ("pm10", "PA-II", "PurpleAir", 0.040),
        ("no2", "48i", "Thermo Fisher", 0.038),
        ("o3", "49i", "Thermo Fisher", 0.036),
        ("co", "48i", "Thermo Fisher", 0.042),
    ]
    base_idx2 = len(sensor_specs_1) + len(sensor_specs_2)
    for idx, (param, model, mfr, drift_val) in enumerate(sensor_specs_3):
        sid = f"sen_{base_idx2 + idx + 1:08x}"
        sensors[sid] = Sensor(
            sensor_id=sid, station_id=stn3_id, parameter=param,
            model=model, manufacturer=mfr, status="operational",
            drift_level=drift_val,
            last_calibration_date=cal_date_3,
            calibration_due_date="2024-06-18T00:00:00Z",
            sensitivity=1.0, offset=0.0,
            installed_date=stn3_created,
        )

    return {
        "current_time": current_time,
        "station_counter": 3,
        "sensor_counter": len(sensors),
        "reading_counter": 0,
        "calibration_counter": 0,
        "alert_counter": 0,
        "report_counter": 0,
        "time_advance_days": 0,
        "stations": stations,
        "sensors": sensors,
        "readings": [],
        "reference_stations": ref_by_id,
        "calibration_events": [],
        "quality_alerts": [],
        "compliance_reports": [],
    }


# ===========================================================================
# Environment Class
# ===========================================================================

class EnvSight:
    """Environmental monitoring and data quality platform."""

    def __init__(self, config: dict):
        full = _build_pre_seeded_config()
        full.update(config)
        self.config = EnvSightScenario(**full)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _advance_time(self, days: int = 1):
        """Advance current_time by an integer number of days."""
        if days <= 0:
            return
        self.config.time_advance_days += days
        old = self.config.current_time[:10]
        old_days = _parse_date_to_days(old)
        new_days = old_days + days
        time_part = self.config.current_time[11:19] if "T" in self.config.current_time else "00:00:00"
        y, m, d = _days_to_date(new_days)
        self.config.current_time = f"{y:04d}-{m:02d}-{d:02d}T{time_part}Z"

    def _get_station(self, station_id: str) -> Optional[Station]:
        return self.config.stations.get(station_id)

    def _get_sensor(self, sensor_id: str) -> Optional[Sensor]:
        return self.config.sensors.get(sensor_id)

    def _get_reference(self, ref_id: str) -> Optional[ReferenceStation]:
        return self.config.reference_stations.get(ref_id)

    def _drift_sign(self, parameter: str) -> float:
        """+1 for pollutants (overestimate), -1 for meteorological."""
        return 1.0 if parameter in POLLUTANT_PARAMS else -1.0

    def _compute_drift_at(self, sensor: Sensor, at_time: Optional[str] = None) -> float:
        """Compute drift level for a sensor at a given time."""
        cal = sensor.last_calibration_date
        if cal is None:
            return sensor.drift_level
        ref_time = at_time or self.config.current_time
        days = _days_between(cal, ref_time)
        if days <= 0:
            return 0.0
        if days <= DRIFT_ACCELERATE_AFTER_DAYS:
            drift = days * DRIFT_BASE_RATE
        else:
            drift = (DRIFT_ACCELERATE_AFTER_DAYS * DRIFT_BASE_RATE +
                     (days - DRIFT_ACCELERATE_AFTER_DAYS) * DRIFT_ACCELERATED_RATE)
        return min(drift, MAX_DRIFT)

    def _apply_drift(self, value: float, sensor: Sensor, at_time: Optional[str] = None) -> float:
        """Apply drift + sensitivity + offset: result = value * sensitivity * (1 + drift*sign) + offset."""
        drift = self._compute_drift_at(sensor, at_time)
        sign = self._drift_sign(sensor.parameter)
        return value * sensor.sensitivity * (1.0 + drift * sign) + sensor.offset

    def _correct_drift(self, raw_value: float, sensor: Sensor, at_time: Optional[str] = None) -> float:
        """Undo drift: corrected = (raw - offset) / (sensitivity * (1 + drift*sign))."""
        drift = self._compute_drift_at(sensor, at_time)
        sign = self._drift_sign(sensor.parameter)
        denom = sensor.sensitivity * (1.0 + drift * sign)
        if abs(denom) < 1e-12:
            return raw_value
        return (raw_value - sensor.offset) / denom

    def _update_quality_status(self, station: Station):
        if station.quality_score >= 90:
            station.quality_status = "excellent"
        elif station.quality_score >= 70:
            station.quality_status = "good"
        elif station.quality_score >= 50:
            station.quality_status = "advisory"
        elif station.quality_score >= 30:
            station.quality_status = "caution"
        else:
            station.quality_status = "unreliable"

    def _create_alert(self, station_id: str, sensor_id: Optional[str],
                      alert_type: str, severity: str, description: str) -> QualityAlert:
        self.config.alert_counter += 1
        alert_id = f"alrt_{self.config.alert_counter:08x}"
        alert = QualityAlert(
            alert_id=alert_id, station_id=station_id, sensor_id=sensor_id,
            alert_type=alert_type, severity=severity,
            description=description, generated_at=self.config.current_time,
        )
        self.config.quality_alerts.append(alert)
        return alert

    def _get_or_create_alert(self, station_id: str, sensor_id: Optional[str],
                              alert_type: str, severity: str, description: str) -> QualityAlert:
        sev_order = {"info": 0, "warning": 1, "critical": 2}
        for a in self.config.quality_alerts:
            if (a.station_id == station_id and a.sensor_id == sensor_id
                    and a.alert_type == alert_type and a.resolved_at is None):
                if sev_order.get(severity, 0) > sev_order.get(a.severity, 0):
                    a.severity = severity
                return a
        return self._create_alert(station_id, sensor_id, alert_type, severity, description)

    def _run_qc_checks(self, sensor: Sensor, drifted_value: float, timestamp: str) -> Tuple[List[str], str, float]:
        """Run QC checks. Returns (qc_flags, qc_status, quality_weight)."""
        flags = []
        param = sensor.parameter
        info = PARAMETER_INFO[param]

        # 1. Range check
        if drifted_value < info["min"] or drifted_value > info["max"]:
            flags.append("range_fail")

        # 2. Step check
        sensor_readings = [r for r in self.config.readings if r.sensor_id == sensor.sensor_id]
        if sensor_readings:
            last_val = sensor_readings[-1].raw_value
            step = abs(drifted_value - last_val)
            plausible_range = info["max"] - info["min"]
            if plausible_range > 0 and step > plausible_range * 0.5:
                flags.append("step_fail")

        # 3. Persistence check
        recent = [r for r in self.config.readings if r.sensor_id == sensor.sensor_id][-5:]
        if len(recent) >= 3:
            recent_vals = [r.raw_value for r in recent[-2:]] + [drifted_value]
            if len(set(round(v, 4) for v in recent_vals)) == 1:
                flags.append("persistence_fail")

        # 4. Drift check
        drift = self._compute_drift_at(sensor)
        if drift > 0.15:
            flags.append("drift_critical")
        elif drift > 0.05:
            flags.append("drift_high")

        # 5. Spatial consistency
        station = self._get_station(sensor.station_id)
        if station:
            nearby = self._get_nearby_stations_with_readings(station, sensor.parameter, timestamp)
            if len(nearby) >= 2:
                values = [nv["value"] for nv in nearby]
                mean_val = sum(values) / len(values)
                variance = sum((v - mean_val) ** 2 for v in values) / len(values)
                std_val = math.sqrt(variance + 1e-12)
                if std_val > 0:
                    z_score = abs(drifted_value - mean_val) / std_val
                    if z_score > SPATIAL_SIGMA_THRESHOLD:
                        flags.append("spatial_fail")

        # qc_status
        if "range_fail" in flags:
            qc_status = "fail"
        elif len([f for f in flags if f not in ("drift_high",)]) >= 2:
            qc_status = "fail"
        elif len(flags) >= 1:
            qc_status = "warning"
        else:
            qc_status = "pass"

        quality_weight = 0.0 if qc_status == "fail" else (0.5 if qc_status == "warning" else 1.0)
        return flags, qc_status, quality_weight

    def _get_nearby_stations_with_readings(self, station: Station, parameter: str, timestamp: str) -> list:
        """Get readings for same parameter from nearby stations and reference stations."""
        results = []
        for sid, other_stn in self.config.stations.items():
            if sid == station.station_id:
                continue
            dist = _haversine_km(station.latitude, station.longitude,
                                 other_stn.latitude, other_stn.longitude)
            if dist <= 10.0:
                for sen in self.config.sensors.values():
                    if sen.station_id == sid and sen.parameter == parameter and sen.status in ("operational", "degraded"):
                        s_readings = [r for r in self.config.readings
                                      if r.sensor_id == sen.sensor_id and r.timestamp <= timestamp]
                        if s_readings:
                            results.append({
                                "station_id": sid, "value": s_readings[-1].raw_value,
                                "distance_km": dist, "is_reference": False,
                            })
                        break

        for ref_id, ref in self.config.reference_stations.items():
            if not ref.is_active or parameter not in ref.parameters:
                continue
            dist = _haversine_km(station.latitude, station.longitude,
                                 ref.latitude, ref.longitude)
            if dist <= 10.0:
                results.append({
                    "station_id": ref_id, "value": self._typical_value(parameter),
                    "distance_km": dist, "is_reference": True,
                })
        return results

    @staticmethod
    def _typical_value(parameter: str) -> float:
        typicals = {
            "temperature": 22.0, "humidity": 55.0, "pressure": 1013.0,
            "wind_speed": 5.0, "wind_direction": 180.0,
            "pm2_5": 12.0, "pm10": 25.0, "no2": 20.0, "o3": 35.0, "co": 0.5,
        }
        return typicals.get(parameter, 0.0)

    def _compute_station_quality_score(self, station: Station) -> int:
        """Recompute quality score for a station."""
        score = 100.0
        station_sensors = [s for s in self.config.sensors.values() if s.station_id == station.station_id]

        for sen in station_sensors:
            score -= sen.qc_failure_count * QC_FAIL_PENALTY

        for sen in station_sensors:
            if sen.calibration_due_date and sen.calibration_due_date < self.config.current_time:
                days_overdue = max(0, _days_between(sen.calibration_due_date, self.config.current_time))
                score -= days_overdue * OVERDUE_PENALTY_PER_SENSOR

        for alert in self.config.quality_alerts:
            if alert.station_id == station.station_id and alert.resolved_at is None:
                if alert.severity == "critical":
                    score -= CRITICAL_ALERT_PENALTY
                elif alert.severity == "warning":
                    score -= WARNING_ALERT_PENALTY

        return max(0, min(100, int(round(score))))

    def _update_station_score(self, station: Station):
        station.quality_score = self._compute_station_quality_score(station)
        self._update_quality_status(station)

    def _check_internal_consistency(self, station: Station, timestamp: str) -> List[Tuple[str, str]]:
        """Check internal physical consistency across co-located sensors."""
        results = []
        station_sensors = [s for s in self.config.sensors.values() if s.station_id == station.station_id]

        latest_readings = {}
        for sen in station_sensors:
            s_readings = [r for r in self.config.readings
                          if r.sensor_id == sen.sensor_id and r.timestamp <= timestamp]
            if s_readings:
                latest_readings[sen.parameter] = {
                    "sensor_id": sen.sensor_id, "value": s_readings[-1].raw_value,
                }

        if "temperature" in latest_readings and "humidity" in latest_readings:
            t = latest_readings["temperature"]["value"]
            h = latest_readings["humidity"]["value"]
            if t > 20.0 and h < 15.0:
                results.append((latest_readings["humidity"]["sensor_id"], "internal_fail"))
            if t < 0.0 and h > 90.0:
                results.append((latest_readings["humidity"]["sensor_id"], "internal_fail"))

        if "wind_speed" in latest_readings and "wind_direction" in latest_readings:
            ws = latest_readings["wind_speed"]["value"]
            wd = latest_readings["wind_direction"]["value"]
            if ws > 0 and (wd < 0 or wd > 360):
                results.append((latest_readings["wind_direction"]["sensor_id"], "internal_fail"))

        if "pressure" in latest_readings:
            p_readings = [r for r in self.config.readings
                          if r.sensor_id == latest_readings["pressure"]["sensor_id"]]
            if len(p_readings) >= 2:
                change = abs(p_readings[-1].raw_value - p_readings[-2].raw_value)
                if change > 10.0:
                    results.append((latest_readings["pressure"]["sensor_id"], "internal_fail"))

        return results

    def _check_regulatory_exceedance(self, parameter: str, value: float) -> Optional[Dict]:
        if parameter not in NAAQS_THRESHOLDS:
            return None
        thresholds = NAAQS_THRESHOLDS[parameter]
        for period, threshold in thresholds.items():
            if value > threshold:
                return {
                    "parameter": parameter, "value": value,
                    "threshold": threshold, "averaging_period": period,
                    "timestamp": self.config.current_time,
                }
        return None

    # ------------------------------------------------------------------
    # Station Management Tools
    # ------------------------------------------------------------------

    @tool
    def register_station(self, name: str, latitude: float, longitude: float,
                         altitude_m: int, timezone: str = "UTC", epa_region: str = "1") -> dict:
        """Create a new monitoring station.

        Args:
            name: Unique station name, 1-200 characters.
            latitude: WGS84 latitude, -90 to 90.
            longitude: WGS84 longitude, -180 to 180.
            altitude_m: Altitude in meters, -100 to 8000.
            timezone: IANA timezone ID, default 'UTC'.
            epa_region: EPA region code 1-10.

        Returns:
            Dictionary with the created station details.
        """
        if not (-90.0 <= latitude <= 90.0):
            return {"error": "Latitude must be between -90 and 90"}
        if not (-180.0 <= longitude <= 180.0):
            return {"error": "Longitude must be between -180 and 180"}
        for stn in self.config.stations.values():
            if stn.name.lower() == name.lower():
                return {"error": "Station name already registered"}
        if not re.match(r"^(?:[1-9]|10)$", str(epa_region)):
            return {"error": "EPA region must be between 1 and 10"}

        self.config.station_counter += 1
        station_id = f"stn_{self.config.station_counter:08x}"
        station = Station(
            station_id=station_id, name=name,
            latitude=latitude, longitude=longitude, altitude_m=altitude_m,
            timezone=timezone, status="active",
            quality_score=100, quality_status="excellent",
            epa_region=str(epa_region), created_at=self.config.current_time,
        )
        self.config.stations[station_id] = station
        self._advance_time(1)
        return station.model_dump()

    @tool
    def get_station(self, station_id: str) -> dict:
        """Get full station details.

        Args:
            station_id: Unique station identifier.

        Returns:
            Dictionary with station details including quality_score, quality_status,
            sensor count, and active sensor IDs.
        """
        station = self._get_station(station_id)
        if station is None:
            return {"error": "Station not found"}
        station_sensors = [s for s in self.config.sensors.values() if s.station_id == station_id]
        active_sensors = [s.sensor_id for s in station_sensors if s.status in ("operational", "degraded")]
        result = station.model_dump()
        result["sensor_count"] = len(station_sensors)
        result["active_sensor_ids"] = active_sensors
        return result

    @tool
    def list_stations(self, status: Optional[str] = None, epa_region: Optional[str] = None,
                      page: int = 1, per_page: int = 20) -> dict:
        """Paginated list of stations with optional filters.

        Args:
            status: Filter by station status (optional).
            epa_region: Filter by EPA region (optional).
            page: Page number, default 1.
            per_page: Items per page, default 20.

        Returns:
            Dictionary with stations list and pagination info.
        """
        filtered = []
        for stn in self.config.stations.values():
            if status and stn.status != status:
                continue
            if epa_region and stn.epa_region != epa_region:
                continue
            station_sensors = [s for s in self.config.sensors.values() if s.station_id == stn.station_id]
            filtered.append({
                "station_id": stn.station_id, "name": stn.name,
                "status": stn.status, "quality_status": stn.quality_status,
                "sensor_count": len(station_sensors),
            })
        filtered.sort(key=lambda x: x["station_id"])
        total = len(filtered)
        start = (page - 1) * per_page
        end = start + per_page
        return {
            "stations": filtered[start:end],
            "page": page, "per_page": per_page,
            "total": total,
            "total_pages": (total + per_page - 1) // per_page if total > 0 else 1,
        }

    @tool
    def update_station_status(self, station_id: str, status: str) -> dict:
        """Update a station's lifecycle status.

        Args:
            station_id: Station to update.
            status: New status: active, inactive, faulted, decommissioned.

        Returns:
            Dictionary with updated station status.
        """
        station = self._get_station(station_id)
        if station is None:
            return {"error": "Station not found"}
        current = station.status
        valid_transitions = {
            "active": ["inactive", "faulted", "decommissioned"],
            "inactive": ["active", "decommissioned"],
            "faulted": ["active", "decommissioned"],
            "decommissioned": [],
        }
        if status not in valid_transitions.get(current, []):
            return {"error": f"Cannot transition from {current} to {status}"}

        if status == "decommissioned":
            for sen in self.config.sensors.values():
                if sen.station_id == station_id:
                    recent = [r for r in self.config.readings
                              if r.sensor_id == sen.sensor_id and
                              _days_between(r.timestamp[:10], self.config.current_time[:10]) <= 1]
                    if recent:
                        return {"error": "Cannot decommission station with recent readings (last 24 hours)"}

        station.status = status
        self._advance_time(1)
        return {"station_id": station_id, "status": station.status}

    @tool
    def set_sensor_status(self, sensor_id: str, status: str) -> dict:
        """Manually set a sensor's operational status.

        Args:
            sensor_id: Sensor to update.
            status: New status: operational, degraded, faulted, offline, retired.

        Returns:
            Dictionary with updated sensor status.
        """
        sensor = self._get_sensor(sensor_id)
        if sensor is None:
            return {"error": "Sensor not found"}
        current = sensor.status
        allowed = SENSOR_STATUS_TRANSITIONS.get(current, [])
        if status not in allowed:
            return {"error": f"Cannot transition sensor from {current} to {status}"}
        sensor.status = status
        self._advance_time(1)
        return {"sensor_id": sensor_id, "status": sensor.status}

    # ------------------------------------------------------------------
    # Sensor Management Tools
    # ------------------------------------------------------------------

    @tool
    def install_sensor(self, station_id: str, parameter: str, model: str, manufacturer: str) -> dict:
        """Install a new sensor at an active station.

        Args:
            station_id: Parent station (must be active).
            parameter: Measured parameter.
            model: Sensor model name.
            manufacturer: Sensor manufacturer.

        Returns:
            Dictionary with the created sensor details.
        """
        station = self._get_station(station_id)
        if station is None:
            return {"error": "Station not found"}
        if station.status != "active":
            return {"error": "Station must be active"}
        if parameter not in PARAMETER_INFO:
            return {"error": f"Unknown parameter: {parameter}"}
        for sen in self.config.sensors.values():
            if sen.station_id == station_id and sen.parameter == parameter:
                return {"error": "Sensor for this parameter already exists at station"}

        self.config.sensor_counter += 1
        sensor_id = f"sen_{self.config.sensor_counter:08x}"
        cal_date = self.config.current_time
        due_date_days = _parse_date_to_days(cal_date[:10]) + 90
        y, m, d = _days_to_date(due_date_days)
        time_part = cal_date[11:19] if "T" in cal_date else "00:00:00"
        due_date = f"{y:04d}-{m:02d}-{d:02d}T{time_part}Z"

        sensor = Sensor(
            sensor_id=sensor_id, station_id=station_id, parameter=parameter,
            model=model, manufacturer=manufacturer, status="operational",
            drift_level=0.0, last_calibration_date=cal_date,
            calibration_due_date=due_date, sensitivity=1.0, offset=0.0,
            installed_date=cal_date,
        )
        self.config.sensors[sensor_id] = sensor
        self._advance_time(1)
        return sensor.model_dump()

    @tool
    def get_sensor(self, sensor_id: str) -> dict:
        """Get sensor details (does NOT expose drift_level).

        Args:
            sensor_id: Unique sensor identifier.

        Returns:
            Dictionary with sensor details.
        """
        sensor = self._get_sensor(sensor_id)
        if sensor is None:
            return {"error": "Sensor not found"}
        # drift_level excluded via Field(exclude=True) in model
        return sensor.model_dump()

    @tool
    def list_sensors(self, station_id: Optional[str] = None, parameter: Optional[str] = None,
                     status: Optional[str] = None) -> dict:
        """List sensors with optional filters.

        Args:
            station_id: Filter by parent station (optional).
            parameter: Filter by parameter (optional).
            status: Filter by sensor status (optional).

        Returns:
            Dictionary with list of sensor summaries.
        """
        filtered = []
        for sen in self.config.sensors.values():
            if station_id and sen.station_id != station_id:
                continue
            if parameter and sen.parameter != parameter:
                continue
            if status and sen.status != status:
                continue
            filtered.append({
                "sensor_id": sen.sensor_id, "station_id": sen.station_id,
                "parameter": sen.parameter, "status": sen.status,
                "last_calibration_date": sen.last_calibration_date,
            })
        filtered.sort(key=lambda x: x["sensor_id"])
        return {"sensors": filtered, "count": len(filtered)}

    @tool
    def query_sensor_readings(self, sensor_id: str, start_time: Optional[str] = None,
                              end_time: Optional[str] = None, max_results: int = 50,
                              min_quality: str = "unchecked") -> dict:
        """Query readings from a sensor.

        Args:
            sensor_id: Sensor to query.
            start_time: ISO 8601 start time (optional).
            end_time: ISO 8601 end time (optional).
            max_results: Maximum readings, default 50.
            min_quality: Minimum QC status: unchecked, pass, warning, fail. Default 'unchecked'.

        Returns:
            Dictionary with list of readings.
        """
        sensor = self._get_sensor(sensor_id)
        if sensor is None:
            return {"error": "Sensor not found"}

        all_readings = [r for r in self.config.readings if r.sensor_id == sensor_id]
        if start_time:
            all_readings = [r for r in all_readings if r.timestamp >= start_time]
        if end_time:
            all_readings = [r for r in all_readings if r.timestamp <= end_time]
        if start_time and end_time:
            if _days_between(start_time[:10], end_time[:10]) > 90:
                return {"error": "Query range exceeds maximum of 90 days"}

        if min_quality == "pass":
            all_readings = [r for r in all_readings if r.qc_status == "pass"]
        elif min_quality == "warning":
            all_readings = [r for r in all_readings if r.qc_status in ("pass", "warning")]
        elif min_quality == "fail":
            all_readings = [r for r in all_readings if r.qc_status in ("pass", "warning", "fail")]

        all_readings.sort(key=lambda r: r.timestamp, reverse=True)
        readings = all_readings[:max_results]
        return {
            "sensor_id": sensor_id,
            "readings": [r.model_dump() for r in readings],
            "count": len(readings),
        }

    # ------------------------------------------------------------------
    # Data Ingestion
    # ------------------------------------------------------------------

    @tool
    def submit_reading(self, sensor_id: str, timestamp: str, value: float) -> dict:
        """Submit a raw sensor reading.

        Args:
            sensor_id: Producing sensor identifier.
            timestamp: ISO 8601 timestamp of reading.
            value: Raw measurement value.

        Returns:
            Dictionary with the created Reading including QC results.
        """
        sensor = self._get_sensor(sensor_id)
        if sensor is None:
            return {"error": "Sensor not found"}
        if sensor.status in ("offline", "faulted", "retired"):
            return {"error": "Sensor is not operational"}

        # Future timestamp check
        if timestamp > self.config.current_time:
            date_diff = _days_between(self.config.current_time[:10], timestamp[:10])
            if date_diff > 0:
                return {"error": "Timestamp cannot be in the future"}
            t_self = self.config.current_time
            t_ts = timestamp
            if "T" in t_self and "T" in t_ts:
                mins = _time_diff_minutes(t_self, t_ts)
                if mins > 60:
                    return {"error": "Timestamp cannot be in the future"}

        info = PARAMETER_INFO.get(sensor.parameter)
        if info and (value < info["min"] or value > info["max"]):
            return {"error": "Value outside physically plausible range"}

        # Compute drift at the reading time
        drift_at_reading = self._compute_drift_at(sensor, timestamp)
        sensor.drift_level = drift_at_reading

        # Auto-degrade if drift too high
        if sensor.drift_level > 0.20 and sensor.status == "operational":
            sensor.status = "degraded"

        # Apply drift with sensitivity and offset
        drifted_value = self._apply_drift(value, sensor, timestamp)
        corrected_value = self._correct_drift(drifted_value, sensor, timestamp)

        self.config.reading_counter += 1
        reading_id = f"rdg_{self.config.reading_counter:010x}"

        qc_flags, qc_status, quality_weight = self._run_qc_checks(sensor, drifted_value, timestamp)

        reading = Reading(
            reading_id=reading_id, sensor_id=sensor_id,
            timestamp=timestamp, raw_value=drifted_value,
            corrected_value=corrected_value,
            unit=info["unit"] if info else "",
            qc_flags=qc_flags, qc_status=qc_status, quality_weight=quality_weight,
        )
        self.config.readings.append(reading)

        sensor.reading_count += 1
        if qc_status in ("warning", "fail"):
            sensor.qc_failure_count += 1

        station = self._get_station(sensor.station_id)
        if station:
            self._update_station_score(station)

            if "drift_critical" in qc_flags:
                self._get_or_create_alert(
                    station.station_id, sensor_id, "drift_detected", "critical",
                    f"Sensor {sensor_id} has critical drift level ({sensor.drift_level:.3f})"
                )
            elif "drift_high" in qc_flags:
                self._get_or_create_alert(
                    station.station_id, sensor_id, "drift_detected", "warning",
                    f"Sensor {sensor_id} drift level elevated ({sensor.drift_level:.3f})"
                )
            if "spatial_fail" in qc_flags:
                self._get_or_create_alert(
                    station.station_id, sensor_id, "spatial_anomaly", "warning",
                    f"Sensor {sensor_id} reading deviates from nearby stations"
                )
            if "range_fail" in qc_flags:
                self._get_or_create_alert(
                    station.station_id, sensor_id, "range_exceedance", "critical",
                    f"Sensor {sensor_id} reading outside plausible range"
                )

            exceedance = self._check_regulatory_exceedance(sensor.parameter, drifted_value)
            if exceedance:
                self._get_or_create_alert(
                    station.station_id, sensor_id, "regulatory_breach", "warning",
                    f"NAAQS {sensor.parameter} threshold exceeded: {drifted_value:.2f} > {exceedance['threshold']} ({exceedance['averaging_period']})"
                )

        if sensor.calibration_due_date and sensor.calibration_due_date < self.config.current_time:
            station = self._get_station(sensor.station_id)
            if station:
                self._get_or_create_alert(
                    station.station_id, sensor_id, "calibration_overdue", "warning",
                    f"Sensor {sensor_id} calibration overdue since {sensor.calibration_due_date}"
                )

        self._advance_time(1)
        return reading.model_dump()

    # ------------------------------------------------------------------
    # Calibration Tools
    # ------------------------------------------------------------------

    @tool
    def calibrate_sensor(self, sensor_id: str, calibration_type: str,
                         reference_station_id: Optional[str] = None) -> dict:
        """Calibrate a sensor, resetting drift and updating coefficients.

        Args:
            sensor_id: Sensor to calibrate.
            calibration_type: Method: factory, field_co_location, lab, remote.
            reference_station_id: Reference station ID (required for field_co_location).

        Returns:
            Dictionary with the CalibrationEvent.
        """
        sensor = self._get_sensor(sensor_id)
        if sensor is None:
            return {"error": "Sensor not found"}
        if sensor.status not in ("operational", "degraded"):
            return {"error": "Cannot calibrate a non-operational sensor"}
        if calibration_type == "field_co_location" and reference_station_id is None:
            return {"error": "Co-location calibration requires a reference station"}

        if reference_station_id:
            ref = self._get_reference(reference_station_id)
            if ref is None:
                return {"error": "Reference station not found"}
            station = self._get_station(sensor.station_id)
            if station:
                dist = _haversine_km(station.latitude, station.longitude,
                                     ref.latitude, ref.longitude)
                if dist > 50.0:
                    return {"error": "Reference station is too distant for co-location calibration (max 50km)"}

        drift_before = self._compute_drift_at(sensor)

        # Compute new coefficients based on calibration type
        if calibration_type == "factory":
            sensitivity_new = 1.0
            offset_new = 0.0
        elif calibration_type == "field_co_location" and reference_station_id:
            sensitivity_new = max(0.5, min(2.0, 1.0 - drift_before * 0.5))
            offset_new = max(-10.0, min(10.0, -drift_before * 0.5))
        elif calibration_type == "lab":
            sensitivity_new = max(0.5, min(2.0, 1.0 - drift_before * 0.8))
            offset_new = max(-10.0, min(10.0, -drift_before * 0.3))
        else:  # remote
            sensitivity_new = max(0.5, min(2.0, 1.0 - drift_before * 0.3))
            offset_new = max(-10.0, min(10.0, -drift_before * 0.2))

        due_date_days = _parse_date_to_days(self.config.current_time[:10]) + 90
        y, m, d = _days_to_date(due_date_days)
        time_part = self.config.current_time[11:19] if "T" in self.config.current_time else "00:00:00"
        due_date = f"{y:04d}-{m:02d}-{d:02d}T{time_part}Z"

        sensor.drift_level = 0.0
        sensor.sensitivity = sensitivity_new
        sensor.offset = offset_new
        sensor.last_calibration_date = self.config.current_time
        sensor.calibration_due_date = due_date
        if sensor.status == "degraded":
            sensor.status = "operational"

        self.config.calibration_counter += 1
        cal_id = f"cal_{self.config.calibration_counter:08x}"
        event = CalibrationEvent(
            calibration_id=cal_id, sensor_id=sensor_id,
            calibration_date=self.config.current_time,
            calibration_type=calibration_type,
            reference_station_id=reference_station_id,
            sensitivity_new=sensitivity_new, offset_new=offset_new,
            drift_before=drift_before,
            notes=f"Calibrated via {calibration_type}",
            created_at=self.config.current_time,
        )
        self.config.calibration_events.append(event)

        # Clear calibration_overdue alerts
        for alert in self.config.quality_alerts:
            if (alert.sensor_id == sensor_id and alert.alert_type == "calibration_overdue"
                    and alert.resolved_at is None):
                alert.resolved_at = self.config.current_time
                alert.resolved_by_action = f"calibrate_sensor({calibration_type})"

        # Retroactive correction of last 24h readings if using reference
        if reference_station_id:
            for reading in self.config.readings:
                if reading.sensor_id == sensor_id:
                    days_diff = _days_between(reading.timestamp[:10], self.config.current_time[:10])
                    if 0 <= days_diff <= 1:
                        reading.corrected_value = self._correct_drift(reading.raw_value, sensor,
                                                                       reading.timestamp)

        station = self._get_station(sensor.station_id)
        if station:
            station.quality_score = min(100, station.quality_score + int(CALIBRATION_BONUS))
            self._update_quality_status(station)

        self._advance_time(1)
        return event.model_dump()

    @tool
    def get_calibration_history(self, sensor_id: str) -> dict:
        """Get calibration history for a sensor (exposes drift_before values).

        Args:
            sensor_id: Sensor identifier.

        Returns:
            Dictionary with list of calibration events ordered by date descending.
        """
        if self._get_sensor(sensor_id) is None:
            return {"error": "Sensor not found"}
        events = [e for e in self.config.calibration_events if e.sensor_id == sensor_id]
        events.sort(key=lambda e: e.calibration_date, reverse=True)
        return {
            "sensor_id": sensor_id,
            "calibration_events": [e.model_dump() for e in events],
            "count": len(events),
        }

    # ------------------------------------------------------------------
    # Data Quality Tools
    # ------------------------------------------------------------------

    @tool
    def run_quality_assessment(self, station_id: str) -> dict:
        """Run comprehensive quality assessment on a station.

        Args:
            station_id: Station to assess.

        Returns:
            Dictionary with quality score, status, and per-sensor findings.
        """
        station = self._get_station(station_id)
        if station is None:
            return {"error": "Station not found"}

        station_sensors = [s for s in self.config.sensors.values() if s.station_id == station_id]
        findings = []

        for sen in station_sensors:
            sensor_findings = []
            drift = self._compute_drift_at(sen)
            if drift > 0.05:
                sensor_findings.append(f"Drift level elevated ({drift:.3f})")
            if sen.calibration_due_date and sen.calibration_due_date < self.config.current_time:
                sensor_findings.append("Calibration overdue")
                self._get_or_create_alert(
                    station_id, sen.sensor_id, "calibration_overdue", "warning",
                    f"Sensor {sen.sensor_id} calibration overdue since {sen.calibration_due_date}"
                )

            recent_readings = [r for r in self.config.readings if r.sensor_id == sen.sensor_id]
            fail_count = sum(1 for r in recent_readings if r.qc_status == "fail")
            warn_count = sum(1 for r in recent_readings if r.qc_status == "warning")
            if fail_count > 0:
                sensor_findings.append(f"{fail_count} recent QC failures")
            if warn_count > 0:
                sensor_findings.append(f"{warn_count} recent QC warnings")

            if recent_readings:
                latest = recent_readings[-1]
                nearby = self._get_nearby_stations_with_readings(station, sen.parameter, latest.timestamp)
                if len(nearby) >= 2:
                    values = [nv["value"] for nv in nearby]
                    mean_val = sum(values) / len(values)
                    variance = sum((v - mean_val) ** 2 for v in values) / len(values)
                    std_val = math.sqrt(variance + 1e-12)
                    if std_val > 0:
                        z_score = abs(latest.raw_value - mean_val) / std_val
                        if z_score > SPATIAL_SIGMA_THRESHOLD:
                            sensor_findings.append(f"Spatial anomaly detected (z-score: {z_score:.2f})")
                            self._get_or_create_alert(
                                station_id, sen.sensor_id, "spatial_anomaly", "warning",
                                f"Sensor {sen.sensor_id} spatial inconsistency (z={z_score:.2f})"
                            )

            if recent_readings:
                internal_flags = self._check_internal_consistency(station, recent_readings[-1].timestamp)
                for s_id, flag in internal_flags:
                    if s_id == sen.sensor_id:
                        sensor_findings.append(f"Physical inconsistency detected ({flag})")
                        self._get_or_create_alert(
                            station_id, sen.sensor_id, "physical_inconsistency", "warning",
                            f"Sensor {sen.sensor_id} has physical inconsistency with co-located sensors"
                        )

            findings.append({
                "sensor_id": sen.sensor_id, "parameter": sen.parameter,
                "status": sen.status, "drift_level": drift,
                "findings": sensor_findings if sensor_findings else ["No issues detected"],
            })

        self._update_station_score(station)
        if station.quality_status in ("caution", "unreliable"):
            self._get_or_create_alert(
                station_id, None, "quality_degraded",
                "critical" if station.quality_status == "unreliable" else "warning",
                f"Station quality degraded to {station.quality_status}"
            )

        return {
            "station_id": station_id,
            "quality_score": station.quality_score,
            "quality_status": station.quality_status,
            "sensor_findings": findings,
        }

    @tool
    def list_alerts(self, station_id: Optional[str] = None, severity: Optional[str] = None,
                    alert_type: Optional[str] = None, resolved: bool = False) -> dict:
        """List quality alerts with filters.

        Args:
            station_id: Filter by station (optional).
            severity: Filter by severity (optional).
            alert_type: Filter by alert type (optional).
            resolved: Include resolved alerts if true; default false.

        Returns:
            Dictionary with list of alerts.
        """
        filtered = []
        for alert in self.config.quality_alerts:
            if station_id and alert.station_id != station_id:
                continue
            if severity and alert.severity != severity:
                continue
            if alert_type and alert.alert_type != alert_type:
                continue
            if not resolved and alert.resolved_at is not None:
                continue
            filtered.append(alert)
        filtered.sort(key=lambda a: a.generated_at, reverse=True)
        return {"alerts": [a.model_dump() for a in filtered], "count": len(filtered)}

    @tool
    def resolve_alert(self, alert_id: str, resolution_action: str) -> dict:
        """Mark a QualityAlert as resolved.

        Args:
            alert_id: Alert identifier.
            resolution_action: Note describing the resolution.

        Returns:
            Dictionary with resolved alert details.
        """
        for alert in self.config.quality_alerts:
            if alert.alert_id == alert_id:
                if alert.resolved_at is not None:
                    return {"error": "Alert already resolved"}
                alert.resolved_at = self.config.current_time
                alert.resolved_by_action = resolution_action
                station = self._get_station(alert.station_id)
                if station:
                    station.quality_score = min(100, station.quality_score + int(ALERT_RESOLVE_BONUS))
                    self._update_quality_status(station)
                self._advance_time(1)
                return alert.model_dump()
        return {"error": "Alert not found"}

    # ------------------------------------------------------------------
    # Spatial Analysis Tools
    # ------------------------------------------------------------------

    @tool
    def get_nearby_stations(self, station_id: str, radius_km: float = 10.0) -> dict:
        """Find stations near a given station.

        Args:
            station_id: Central station.
            radius_km: Search radius in km, default 10.0, max 50.0.

        Returns:
            Dictionary with list of nearby stations and distances.
        """
        station = self._get_station(station_id)
        if station is None:
            return {"error": "Station not found"}
        radius_km = min(radius_km, 50.0)
        nearby = []

        for sid, other in self.config.stations.items():
            if sid == station_id:
                continue
            dist = _haversine_km(station.latitude, station.longitude,
                                 other.latitude, other.longitude)
            if dist <= radius_km:
                nearby.append({
                    "station_id": sid, "name": other.name,
                    "distance_km": round(dist, 3), "type": "station",
                })

        for ref_id, ref in self.config.reference_stations.items():
            dist = _haversine_km(station.latitude, station.longitude,
                                 ref.latitude, ref.longitude)
            if dist <= radius_km:
                nearby.append({
                    "station_id": ref_id, "name": ref.name,
                    "distance_km": round(dist, 3), "type": "reference_station",
                })

        nearby.sort(key=lambda x: x["distance_km"])
        return {
            "station_id": station_id, "radius_km": radius_km,
            "nearby_stations": nearby, "count": len(nearby),
        }

    @tool
    def compare_with_reference(self, sensor_id: str, reference_station_id: str,
                               lookback_hours: int = 24) -> dict:
        """Compare sensor readings with a reference station.

        Args:
            sensor_id: Sensor to compare.
            reference_station_id: Reference station ID.
            lookback_hours: Hours to look back, default 24, max 168.

        Returns:
            Dictionary with statistical comparison and drift_level_estimate.
        """
        sensor = self._get_sensor(sensor_id)
        if sensor is None:
            return {"error": "Sensor not found"}
        ref = self._get_reference(reference_station_id)
        if ref is None:
            return {"error": "Reference station not found"}
        if sensor.parameter not in ref.parameters:
            return {"error": "Reference station does not measure this parameter"}

        station = self._get_station(sensor.station_id)
        if station:
            dist = _haversine_km(station.latitude, station.longitude,
                                 ref.latitude, ref.longitude)
            if dist > 50.0:
                return {"error": "Stations are too distant for meaningful comparison"}

        lookback_hours = min(lookback_hours, 168)
        cutoff_days = max(1, lookback_hours // 24)
        recent = []
        for r in self.config.readings:
            if r.sensor_id == sensor_id:
                days_diff = _days_between(r.timestamp[:10], self.config.current_time[:10])
                if 0 <= days_diff <= cutoff_days:
                    recent.append(r)

        if len(recent) < 10:
            return {"error": "Insufficient data for comparison"}

        typical_val = self._typical_value(sensor.parameter)
        sensor_values = [r.raw_value for r in recent]
        mean_sensor = sum(sensor_values) / len(sensor_values)
        mean_diff = mean_sensor - typical_val
        max_dev = max(abs(v - typical_val) for v in sensor_values)

        if len(sensor_values) >= 2:
            mean = sum(sensor_values) / len(sensor_values)
            variance = sum((v - mean) ** 2 for v in sensor_values) / len(sensor_values)
            std_dev = math.sqrt(variance)
            cv = std_dev / abs(mean) if abs(mean) > 1e-9 else 0
            correlation = max(0.0, min(1.0, 1.0 - cv))
        else:
            correlation = 0.0

        drift_estimate = abs(mean_diff) / abs(typical_val) if abs(typical_val) > 1e-9 else abs(mean_diff)
        drift_estimate = min(0.25, drift_estimate)

        return {
            "sensor_id": sensor_id,
            "reference_station_id": reference_station_id,
            "parameter": sensor.parameter,
            "mean_difference": round(mean_diff, 4),
            "max_deviation": round(max_dev, 4),
            "correlation_coefficient": round(correlation, 4),
            "number_of_matched_time_points": len(recent),
            "drift_level_estimate": round(drift_estimate, 4),
            "reference_typical_value": typical_val,
        }

    # ------------------------------------------------------------------
    # Time Management
    # ------------------------------------------------------------------

    @tool
    def advance_time(self, days: int) -> dict:
        """Advance the simulation time by a number of days.

        Use this to observe drift accumulation, trigger calibration due dates,
        or allow retroactive correction windows to elapse.

        Args:
            days: Number of days to advance (must be positive).

        Returns:
            Dictionary with the new current_time.
        """
        if days <= 0:
            return {"error": "Days must be positive"}
        self._advance_time(days)
        return {
            "current_time": self.config.current_time,
            "days_advanced": days,
            "total_days_advanced": self.config.time_advance_days,
        }

    # ------------------------------------------------------------------
    # Compliance Tools
    # ------------------------------------------------------------------

    @tool
    def generate_compliance_report(self, station_id: str, start_date: str, end_date: str) -> dict:
        """Generate a compliance report for a station.

        Args:
            station_id: Station to assess.
            start_date: ISO 8601 start date of period.
            end_date: ISO 8601 end date of period.

        Returns:
            Dictionary with ComplianceReport.
        """
        station = self._get_station(station_id)
        if station is None:
            return {"error": "Station not found"}

        if not _is_iso_date(start_date) or not _is_iso_date(end_date):
            return {"error": "Dates must be in ISO 8601 format (YYYY-MM-DD)"}

        if station.quality_score < 50:
            return {
                "error": f"Station data quality is too low for compliance reporting. "
                         f"Current quality_status: {station.quality_status}. "
                         f"Perform calibration and quality maintenance first."
            }

        station_sensors = [s for s in self.config.sensors.values() if s.station_id == station_id]
        pollutant_sensors = [s for s in station_sensors if s.parameter in POLLUTANT_PARAMS]
        if not pollutant_sensors:
            return {"error": "No pollutant sensors at this station"}

        period_readings = [r for r in self.config.readings
                           if r.sensor_id in {s.sensor_id for s in pollutant_sensors}
                           and r.timestamp[:10] >= start_date
                           and r.timestamp[:10] <= end_date]
        if not period_readings:
            return {"error": "No readings found in the specified period"}

        # Data completeness
        days_in_period = max(1, _days_between(start_date, end_date))
        expected_per_sensor = days_in_period * 24
        total_expected = len(pollutant_sensors) * expected_per_sensor
        data_completeness = min(100.0, (len(period_readings) / total_expected) * 100.0) if total_expected > 0 else 0.0

        if data_completeness < 75.0:
            return {
                "error": f"Insufficient data completeness ({data_completeness:.1f}%) for compliance reporting. "
                         f"Minimum 75% required."
            }

        # Group readings by parameter
        param_readings: Dict[str, List[Reading]] = {}
        for r in period_readings:
            sen = self._get_sensor(r.sensor_id)
            if sen:
                param_readings.setdefault(sen.parameter, []).append(r)

        parameters_assessed = []
        exceedances: Dict[str, List[Dict]] = {}

        for param, readings in param_readings.items():
            parameters_assessed.append(param)
            param_exceedances = []

            if param in NAAQS_THRESHOLDS:
                thresholds = NAAQS_THRESHOLDS[param]
                if "24h" in thresholds:
                    thresh = thresholds["24h"]
                    for r in readings:
                        if r.raw_value > thresh:
                            param_exceedances.append({
                                "date": r.timestamp[:10], "value": r.raw_value,
                                "threshold": thresh, "averaging_period": "24h",
                                "reading_id": r.reading_id,
                            })
                if "1h" in thresholds:
                    thresh = thresholds["1h"]
                    for r in readings:
                        if r.raw_value > thresh:
                            param_exceedances.append({
                                "date": r.timestamp[:10], "value": r.raw_value,
                                "threshold": thresh, "averaging_period": "1h",
                                "reading_id": r.reading_id,
                            })
                if "8h" in thresholds:
                    thresh = thresholds["8h"]
                    sorted_r = sorted(readings, key=lambda x: x.timestamp)
                    for i in range(len(sorted_r) - 7):
                        window = sorted_r[i:i + 8]
                        avg_8h = sum(r.raw_value for r in window) / 8
                        if avg_8h > thresh:
                            param_exceedances.append({
                                "date": window[-1].timestamp[:10], "value": round(avg_8h, 2),
                                "threshold": thresh, "averaging_period": "8h",
                            })

            if param_exceedances:
                exceedances[param] = param_exceedances

        # Determine compliance
        if not exceedances:
            overall_compliance = "attainment"
        else:
            non_attainment = False
            max_allowed = {"pm2_5": 7, "pm10": 1, "no2": 3, "o3": 1, "co": 1}
            for param, events in exceedances.items():
                if len(events) > max_allowed.get(param, 1):
                    non_attainment = True
                    break
            overall_compliance = "non_attainment" if non_attainment else "attainment"

        self.config.report_counter += 1
        report_id = f"rpt_{self.config.report_counter:08x}"
        report = ComplianceReport(
            report_id=report_id, station_id=station_id,
            reporting_period_start=start_date, reporting_period_end=end_date,
            parameters_assessed=parameters_assessed,
            exceedances=exceedances,
            overall_compliance=overall_compliance,
            data_completeness_pct=round(data_completeness, 1),
            quality_at_reporting=station.quality_status,
            generated_at=self.config.current_time,
        )
        self.config.compliance_reports.append(report)
        self._advance_time(1)
        return report.model_dump()


# Helper for date-string validation (used in generate_compliance_report)
def _is_iso_date(ts: str) -> bool:
    return bool(re.match(r"^\d{4}-\d{2}-\d{2}$", ts))


TOOL_CLASS = EnvSight
