"""
EnvSight — Environmental Monitoring and Data Quality Platform

Pydantic v2 schema + environment class with tools.
Deterministic, replay-safe, all state in self.config.
"""

import math
import re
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

PARAM_RANGES = {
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

MODEL_DRIFT_RATES = {
    "PurpleAir PA-II": (0.005, 0.20),
    "MetOne BAM-1020": (0.002, 0.10),
    "Teledyne T200": (0.004, 0.15),
    "Thermo 49i": (0.003, 0.12),
    "Thermo 48i": (0.005, 0.25),
    "Vaisala PTB330": (0.001, 0.05),
    "RM Young 05103": (0.002, 0.08),
    "Vaisala HMP155": (0.002, 0.10),
    "Aeroqual Series 500": (0.006, 0.25),
    "Plantower PMS5003": (0.008, 0.25),
}

DEFAULT_DRIFT_RATE = 0.005
DEFAULT_MAX_DRIFT = 0.25

QUALITY_BANDS = [
    (90, "excellent"),
    (70, "good"),
    (50, "advisory"),
    (30, "caution"),
    (0, "unreliable"),
]

EARTH_RADIUS_KM = 6371.0


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2))
         * math.sin(dlon / 2) ** 2)
    return EARTH_RADIUS_KM * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _ordinal_day(iso_str: str) -> int:
    date_part = iso_str[:10]
    parts = date_part.split("-")
    y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
    return y * 365 + (m - 1) * 30 + d


def _iso_to_days_float(current_time: str, reference_time: Optional[str]) -> float:
    if reference_time is None:
        return 0.0
    current_ord = _ordinal_day(current_time)
    ref_ord = _ordinal_day(reference_time)
    return max(0.0, float(current_ord - ref_ord))


def _add_days_to_iso(iso_str: str, days: int) -> str:
    y, m, d = [int(x) for x in iso_str[:10].split("-")]
    d += days
    while d > 30:
        d -= 30
        m += 1
        if m > 12:
            m = 1
            y += 1
    while d < 1:
        d += 30
        m -= 1
        if m < 1:
            m = 12
            y -= 1
    time_part = iso_str[10:] if len(iso_str) > 10 else "T00:00:00Z"
    return f"{y:04d}-{m:02d}-{d:02d}{time_part}"


def _quality_status_from_score(score: int) -> str:
    for threshold, label in QUALITY_BANDS:
        if score >= threshold:
            return label
    return "unreliable"


def _gen_id(prefix: str, counter: int, digits: int = 8) -> str:
    return f"{prefix}_{counter:0{digits}x}"


# ---------------------------------------------------------------------------
# Pydantic Entities
# ---------------------------------------------------------------------------

class Station(BaseModel):
    """A physical environmental monitoring location."""
    station_id: str = Field(..., description="Unique identifier")
    name: str = Field(..., min_length=1, max_length=200,
                      description="Human-readable station name")
    latitude: float = Field(..., ge=-90.0, le=90.0,
                            description="WGS84 latitude in decimal degrees")
    longitude: float = Field(..., ge=-180.0, le=180.0,
                             description="WGS84 longitude in decimal degrees")
    altitude_m: int = Field(..., ge=-100, le=8000,
                            description="Altitude in meters")
    timezone: str = Field(default="UTC",
                          description="IANA timezone ID")
    status: str = Field(
        default="active",
        pattern=r"^(active|inactive|faulted|decommissioned)$",
        description="Lifecycle state",
    )
    quality_score: int = Field(
        default=100, ge=0, le=100,
        description="Composite data quality score (0-100)",
    )
    quality_status: str = Field(
        default="excellent",
        description="Quality band derived from score",
    )
    epa_region: str = Field(
        ..., pattern=r"^([1-9]|10)$",
        description="EPA region code (1-10)",
    )
    created_at: str = Field(
        ..., description="ISO 8601 creation timestamp",
    )
    last_maintenance_at: Optional[str] = Field(
        default=None, description="ISO 8601 last maintenance timestamp",
    )


class Sensor(BaseModel):
    """A single measurement device at a station."""
    sensor_id: str = Field(..., description="Unique identifier")
    station_id: str = Field(..., description="Parent station ID")
    parameter: str = Field(..., description="Measured parameter")
    model: str = Field(..., min_length=1, max_length=100,
                       description="Sensor model name")
    manufacturer: str = Field(..., min_length=1, max_length=100,
                              description="Sensor manufacturer")
    status: str = Field(
        default="operational",
        pattern=r"^(operational|degraded|faulted|offline|retired)$",
        description="Operational state",
    )
    drift_level: float = Field(
        default=0.0, ge=0.0, le=0.25,
        exclude=True,
        description="HIDDEN — sensor drift factor (not exposed via normal queries)",
    )
    last_calibration_date: Optional[str] = Field(
        default=None,
        description="ISO 8601 timestamp of last calibration",
    )
    calibration_due_date: Optional[str] = Field(
        default=None,
        description="ISO 8601 timestamp when calibration is next due",
    )
    sensitivity: float = Field(
        default=1.0, ge=0.5, le=2.0,
        description="Sensor sensitivity coefficient (set at calibration)",
    )
    offset: float = Field(
        default=0.0, ge=-10.0, le=10.0,
        description="Sensor offset coefficient (set at calibration)",
    )
    installed_date: str = Field(
        ..., description="ISO 8601 deployment timestamp",
    )
    reading_count: int = Field(
        default=0, ge=0,
        description="Total readings produced",
    )
    qc_failure_count: int = Field(
        default=0, ge=0,
        description="Total QC check failures",
    )


class Reading(BaseModel):
    """A single measurement observation."""
    reading_id: str = Field(..., description="Unique identifier")
    sensor_id: str = Field(..., description="Producing sensor")
    timestamp: str = Field(..., description="ISO 8601 measurement timestamp")
    raw_value: float = Field(
        ..., description="Measurement value after drift bias applied",
    )
    corrected_value: Optional[float] = Field(
        default=None,
        description="Value after drift correction (if calibration data available)",
    )
    unit: str = Field(..., description="Unit of measurement")
    qc_flags: List[str] = Field(
        default=[],
        description="QC flags: range_fail, step_fail, persistence_fail, "
                    "spatial_fail, internal_fail, drift_high, drift_critical",
    )
    qc_status: str = Field(
        default="unchecked",
        pattern=r"^(pass|warning|fail|unchecked)$",
        description="Overall QC result",
    )
    quality_weight: float = Field(
        default=1.0, ge=0.0, le=1.0,
        description="Computed data quality weight (0 = unusable)",
    )


class ReferenceStation(BaseModel):
    """A regulatory-grade monitoring station used as ground truth."""
    reference_id: str = Field(..., description="Unique identifier")
    name: str = Field(..., min_length=1, max_length=200,
                      description="Station name")
    latitude: float = Field(..., ge=-90.0, le=90.0,
                            description="WGS84 latitude")
    longitude: float = Field(..., ge=-180.0, le=180.0,
                             description="WGS84 longitude")
    parameters: List[str] = Field(
        ..., description="Parameters this station measures",
    )
    agency: str = Field(..., min_length=1, max_length=100,
                        description="Operating agency")
    is_active: bool = Field(default=True,
                            description="Whether actively reporting")


class CalibrationEvent(BaseModel):
    """Records a sensor calibration session."""
    calibration_id: str = Field(..., description="Unique identifier")
    sensor_id: str = Field(..., description="Calibrated sensor")
    calibration_date: str = Field(
        ..., description="ISO 8601 calibration timestamp",
    )
    calibration_type: str = Field(
        ..., pattern=r"^(factory|field_co_location|lab|remote)$",
        description="Method of calibration",
    )
    reference_station_id: Optional[str] = Field(
        default=None,
        description="Reference station used for co-location calibration",
    )
    sensitivity_new: float = Field(
        ..., ge=0.5, le=2.0,
        description="Updated sensitivity coefficient",
    )
    offset_new: float = Field(
        ..., ge=-10.0, le=10.0,
        description="Updated offset coefficient",
    )
    drift_before: float = Field(
        ..., ge=0.0, le=0.25,
        description="Drift level before calibration — only place drift_level is visible",
    )
    notes: str = Field(
        default="", max_length=1000,
        description="Calibration notes",
    )
    created_at: str = Field(
        ..., description="ISO 8601 record creation timestamp",
    )


class QualityAlert(BaseModel):
    """An automatically generated data quality notification."""
    alert_id: str = Field(..., description="Unique identifier")
    station_id: str = Field(..., description="Affected station")
    sensor_id: Optional[str] = Field(
        default=None,
        description="Affected sensor (null = station-wide)",
    )
    alert_type: str = Field(
        ...,
        pattern=r"^(drift_detected|calibration_overdue|spatial_anomaly|"
                r"range_exceedance|physical_inconsistency|"
                r"quality_degraded|regulatory_breach)$",
        description="Type of alert",
    )
    severity: str = Field(
        ..., pattern=r"^(info|warning|critical)$",
        description="Alert severity",
    )
    description: str = Field(
        ..., max_length=500,
        description="Human-readable description",
    )
    generated_at: str = Field(
        ..., description="ISO 8601 generation timestamp",
    )
    resolved_at: Optional[str] = Field(
        default=None, description="ISO 8601 resolution timestamp",
    )
    resolved_by_action: Optional[str] = Field(
        default=None, description="Tool action that resolved it",
    )


class ComplianceReport(BaseModel):
    """Regulatory assessment against NAAQS standards."""
    report_id: str = Field(..., description="Unique identifier")
    station_id: str = Field(..., description="Assessed station")
    reporting_period_start: str = Field(
        ..., description="ISO 8601 start date of assessment period",
    )
    reporting_period_end: str = Field(
        ..., description="ISO 8601 end date of assessment period",
    )
    parameters_assessed: List[str] = Field(
        ..., description="Pollutant parameters assessed",
    )
    exceedances: Dict[str, List[dict]] = Field(
        default={},
        description="Parameter -> list of exceedance events with dates, "
                    "values, and threshold violated",
    )
    overall_compliance: str = Field(
        ...,
        pattern=r"^(attainment|non_attainment|insufficient_data)$",
        description="Overall compliance status",
    )
    data_completeness_pct: float = Field(
        ..., ge=0.0, le=100.0,
        description="Percentage of expected readings that were valid",
    )
    quality_at_reporting: str = Field(
        ..., description="Station quality status at time of report",
    )
    generated_at: str = Field(
        ..., description="ISO 8601 report generation timestamp",
    )


# ---------------------------------------------------------------------------
# Pre-seeded data (module-level constants for default_factory deep-copy)
# ---------------------------------------------------------------------------

INIT_TIME = "2024-06-15T12:00:00Z"
CAL_82_DAYS_AGO = "2024-03-25T12:00:00Z"
DUE_90_AFTER_CAL = "2024-06-23T12:00:00Z"

_PRESEEDED_REF_STATIONS = {
    "ref_001": ReferenceStation(
        reference_id="ref_001", name="Queens College CSNY",
        latitude=40.7361, longitude=-73.8215,
        parameters=["pm2_5", "pm10", "no2", "o3", "co"],
        agency="NYSDEC",
    ),
    "ref_002": ReferenceStation(
        reference_id="ref_002", name="Manhattan PS 59",
        latitude=40.7549, longitude=-73.9840,
        parameters=["pm2_5", "no2", "o3"],
        agency="NYSDEC",
    ),
    "ref_003": ReferenceStation(
        reference_id="ref_003", name="LA North Main",
        latitude=34.0625, longitude=-118.2100,
        parameters=["pm2_5", "pm10", "no2", "o3", "co"],
        agency="CARB",
    ),
    "ref_004": ReferenceStation(
        reference_id="ref_004", name="Chicago Com Ed",
        latitude=41.8781, longitude=-87.6298,
        parameters=["pm2_5", "no2", "o3", "co"],
        agency="USEPA",
    ),
    "ref_005": ReferenceStation(
        reference_id="ref_005", name="Houston Aldine",
        latitude=29.9013, longitude=-95.3256,
        parameters=["pm2_5", "pm10", "no2", "o3"],
        agency="TCEQ",
    ),
    "ref_006": ReferenceStation(
        reference_id="ref_006", name="Phoenix Central",
        latitude=33.4484, longitude=-112.0740,
        parameters=["pm2_5", "pm10", "no2", "o3"],
        agency="ADEQ",
    ),
    "ref_007": ReferenceStation(
        reference_id="ref_007", name="Denver CAMP",
        latitude=39.7392, longitude=-104.9847,
        parameters=["pm2_5", "no2", "o3", "co"],
        agency="CDPHE",
    ),
    "ref_008": ReferenceStation(
        reference_id="ref_008", name="Seattle Beacon Hill",
        latitude=47.5792, longitude=-122.3067,
        parameters=["pm2_5", "no2", "o3"],
        agency="Puget Sound Clean Air",
    ),
    "ref_009": ReferenceStation(
        reference_id="ref_009", name="Miami Kendall",
        latitude=25.6880, longitude=-80.3173,
        parameters=["pm2_5", "no2", "o3", "co"],
        agency="FDEP",
    ),
    "ref_010": ReferenceStation(
        reference_id="ref_010", name="Boston Kenmore",
        latitude=42.3489, longitude=-71.0948,
        parameters=["pm2_5", "no2", "o3"],
        agency="MADEP",
    ),
}

_PRESEEDED_STATIONS = {
    "stn_alpha01": Station(
        station_id="stn_alpha01", name="Downtown Hub",
        latitude=40.7400, longitude=-73.9900,
        altitude_m=10, timezone="America/New_York",
        status="active", quality_score=100, quality_status="excellent",
        epa_region="2", created_at="2024-01-15T08:00:00Z",
    ),
    "stn_beta02": Station(
        station_id="stn_beta02", name="Riverside",
        latitude=40.7500, longitude=-73.9700,
        altitude_m=5, timezone="America/New_York",
        status="active", quality_score=100, quality_status="excellent",
        epa_region="2", created_at="2024-01-20T10:00:00Z",
    ),
    "stn_gamma03": Station(
        station_id="stn_gamma03", name="Industrial Corridor",
        latitude=40.7200, longitude=-73.9500,
        altitude_m=15, timezone="America/New_York",
        status="active", quality_score=100, quality_status="excellent",
        epa_region="2", created_at="2024-02-01T09:00:00Z",
    ),
}

_PRESEEDED_SENSORS = {}

for _sid, _param in [("sen_temp_a01", "temperature"), ("sen_humi_a01", "humidity"),
                      ("sen_pm25_a01", "pm2_5"), ("sen_no2_a01", "no2")]:
    _PRESEEDED_SENSORS[_sid] = Sensor(
        sensor_id=_sid, station_id="stn_alpha01",
        parameter=_param, model="MetOne BAM-1020",
        manufacturer="Met One Instruments",
        status="operational", drift_level=0.0,
        last_calibration_date=CAL_82_DAYS_AGO,
        calibration_due_date=DUE_90_AFTER_CAL,
        sensitivity=1.0, offset=0.0,
        installed_date="2024-01-15T08:00:00Z",
        reading_count=0, qc_failure_count=0,
    )

for _sid, _param, _model, _mfr in [
    ("sen_temp_b02", "temperature", "Vaisala HMP155", "Vaisala"),
    ("sen_humi_b02", "humidity", "Vaisala HMP155", "Vaisala"),
    ("sen_pm25_b02", "pm2_5", "PurpleAir PA-II", "PurpleAir"),
    ("sen_pm10_b02", "pm10", "PurpleAir PA-II", "PurpleAir"),
    ("sen_no2_b02", "no2", "Teledyne T200", "Teledyne API"),
    ("sen_o3_b02", "o3", "Thermo 49i", "Thermo Fisher"),
]:
    _PRESEEDED_SENSORS[_sid] = Sensor(
        sensor_id=_sid, station_id="stn_beta02",
        parameter=_param, model=_model, manufacturer=_mfr,
        status="operational", drift_level=0.0,
        last_calibration_date=CAL_82_DAYS_AGO,
        calibration_due_date=DUE_90_AFTER_CAL,
        sensitivity=1.0, offset=0.0,
        installed_date="2024-01-20T10:00:00Z",
        reading_count=0, qc_failure_count=0,
    )

for _sid, _param, _model, _mfr in [
    ("sen_pm25_g03", "pm2_5", "PurpleAir PA-II", "PurpleAir"),
    ("sen_pm10_g03", "pm10", "PurpleAir PA-II", "PurpleAir"),
    ("sen_no2_g03", "no2", "Teledyne T200", "Teledyne API"),
    ("sen_o3_g03", "o3", "Thermo 49i", "Thermo Fisher"),
    ("sen_co_g03", "co", "Thermo 48i", "Thermo Fisher"),
]:
    _PRESEEDED_SENSORS[_sid] = Sensor(
        sensor_id=_sid, station_id="stn_gamma03",
        parameter=_param, model=_model, manufacturer=_mfr,
        status="operational", drift_level=0.0,
        last_calibration_date=CAL_82_DAYS_AGO,
        calibration_due_date=DUE_90_AFTER_CAL,
        sensitivity=1.0, offset=0.0,
        installed_date="2024-02-01T09:00:00Z",
        reading_count=0, qc_failure_count=0,
    )

_PRESEEDED_STATION_SENSORS = {
    "stn_alpha01": ["sen_temp_a01", "sen_humi_a01", "sen_pm25_a01", "sen_no2_a01"],
    "stn_beta02": [
        "sen_temp_b02", "sen_humi_b02", "sen_pm25_b02", "sen_pm10_b02",
        "sen_no2_b02", "sen_o3_b02",
    ],
    "stn_gamma03": [
        "sen_pm25_g03", "sen_pm10_g03", "sen_no2_g03", "sen_o3_g03", "sen_co_g03",
    ],
}


# ---------------------------------------------------------------------------
# Main scenario model
# ---------------------------------------------------------------------------

class EnvSightScenario(BaseModel):
    """Top-level scenario model holding the full EnvSight state."""

    current_time: str = Field(
        default=INIT_TIME,
        description="Current simulation time (ISO 8601). "
                    "All time-dependent behavior uses this value.",
    )
    stations: Dict[str, Station] = Field(
        default_factory=lambda: {
            k: v.model_copy(deep=True) for k, v in _PRESEEDED_STATIONS.items()
        },
    )
    sensors: Dict[str, Sensor] = Field(
        default_factory=lambda: {
            k: v.model_copy(deep=True) for k, v in _PRESEEDED_SENSORS.items()
        },
    )
    readings: Dict[str, Reading] = Field(default={})
    reference_stations: Dict[str, ReferenceStation] = Field(
        default_factory=lambda: {
            k: v.model_copy(deep=True) for k, v in _PRESEEDED_REF_STATIONS.items()
        },
    )
    calibration_events: Dict[str, CalibrationEvent] = Field(default={})
    quality_alerts: Dict[str, QualityAlert] = Field(default={})
    compliance_reports: Dict[str, ComplianceReport] = Field(default={})
    station_sensors: Dict[str, List[str]] = Field(
        default_factory=lambda: {
            k: list(v) for k, v in _PRESEEDED_STATION_SENSORS.items()
        },
    )
    sensor_readings: Dict[str, List[str]] = Field(default={})

    next_station_num: int = Field(default=4, ge=1)
    next_sensor_num: int = Field(default=16, ge=1)
    next_reading_num: int = Field(default=1, ge=1)
    next_calibration_num: int = Field(default=1, ge=1)
    next_alert_num: int = Field(default=1, ge=1)
    next_report_num: int = Field(default=1, ge=1)

    last_reading_value: Dict[str, float] = Field(default={})
    last_reading_timestamp: Dict[str, str] = Field(default={})
    consecutive_identical: Dict[str, int] = Field(default={})

    quality_bonus: Dict[str, int] = Field(
        default={},
        description="station_id -> accumulated quality bonus score",
    )
    exceedances: Dict[str, List[dict]] = Field(default={})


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
# Environment Class
# ---------------------------------------------------------------------------

class EnvSight:
    """Environmental monitoring and data quality platform.

    Manages a network of monitoring stations with sensors for air pollutants
    and meteorological parameters. Hidden mechanics include sensor calibration
    drift, multi-layered quality control (range, step, persistence, spatial,
    internal consistency), station quality-score budget, and regulatory
    exceedance accumulation.
    """

    def __init__(self, config: dict):
        self.config = EnvSightScenario(**config)
        self._refresh_all_drift_levels()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _compute_drift_level(self, sensor: Sensor) -> float:
        if sensor.last_calibration_date is None:
            return 0.0
        days = _iso_to_days_float(self.config.current_time,
                                   sensor.last_calibration_date)
        base_rate, max_drift = MODEL_DRIFT_RATES.get(
            sensor.model, (DEFAULT_DRIFT_RATE, DEFAULT_MAX_DRIFT),
        )
        if days <= 60.0:
            drift = base_rate * days
        else:
            drift = base_rate * 60.0 + 2.0 * base_rate * (days - 60.0)
        return round(min(max_drift, drift), 6)

    def _refresh_all_drift_levels(self):
        for sensor in self.config.sensors.values():
            sensor.drift_level = self._compute_drift_level(sensor)
            if sensor.drift_level >= 0.20 and sensor.status == "operational":
                sensor.status = "degraded"

    def _get_station(self, station_id: str) -> Optional[Station]:
        return self.config.stations.get(station_id)

    def _get_sensor(self, sensor_id: str) -> Optional[Sensor]:
        return self.config.sensors.get(sensor_id)

    def _get_sensor_ids_for_station(self, station_id: str) -> List[str]:
        return self.config.station_sensors.get(station_id, [])

    def _next_id(self, prefix: str, counter_attr: str, digits: int = 8) -> str:
        counter = getattr(self.config, counter_attr)
        ident = _gen_id(prefix, counter, digits)
        setattr(self.config, counter_attr, counter + 1)
        return ident

    def _compute_due_date(self, from_date: str, days_ahead: int) -> str:
        return _add_days_to_iso(from_date, days_ahead)

    def _recompute_station_quality(self, station_id: str) -> tuple:
        station = self._get_station(station_id)
        if station is None:
            return 0, "unreliable"

        score = 100.0
        sensor_ids = self._get_sensor_ids_for_station(station_id)

        for sid in sensor_ids:
            sensor = self._get_sensor(sid)
            if sensor is None:
                continue
            if (sensor.calibration_due_date
                    and sensor.calibration_due_date < self.config.current_time):
                days_overdue = _iso_to_days_float(
                    self.config.current_time, sensor.calibration_due_date,
                )
                score -= 2.0 * days_overdue

        for alert in self.config.quality_alerts.values():
            if alert.station_id == station_id and alert.resolved_at is None:
                days_open = _iso_to_days_float(
                    self.config.current_time, alert.generated_at,
                )
                if alert.severity == "warning":
                    score -= 1.0 * days_open
                elif alert.severity == "critical":
                    score -= 3.0 * days_open

        for sid in sensor_ids:
            sensor = self._get_sensor(sid)
            if sensor is None:
                continue
            score -= sensor.qc_failure_count * 0.5

        one_day_ago = _add_days_to_iso(self.config.current_time, -1)
        recent_count = 0
        expected_recent = len(sensor_ids) * 24
        for sid in sensor_ids:
            for rid in self.config.sensor_readings.get(sid, []):
                rdg = self.config.readings.get(rid)
                if rdg is not None and rdg.timestamp >= one_day_ago:
                    recent_count += 1
        if expected_recent > 0 and recent_count < 0.9 * expected_recent:
            score -= 1.0

        bonus = self.config.quality_bonus.get(station_id, 0)
        score += bonus

        has_recent_failure = False
        for sid in sensor_ids:
            for rid in self.config.sensor_readings.get(sid, []):
                rdg = self.config.readings.get(rid)
                if (rdg is not None and rdg.timestamp >= one_day_ago
                        and rdg.qc_status != "pass"):
                    has_recent_failure = True
                    break
            if has_recent_failure:
                break
        if not has_recent_failure and recent_count > 0:
            score += 2.0

        score = max(0, min(100, int(round(score))))
        status = _quality_status_from_score(score)
        return score, status

    def _update_station_quality(self, station_id: str):
        station = self._get_station(station_id)
        if station is None:
            return
        score, status = self._recompute_station_quality(station_id)
        station.quality_score = score
        station.quality_status = status

    def _check_all_station_quality(self):
        for sid in self.config.stations:
            self._update_station_quality(sid)

    def _add_quality_bonus(self, station_id: str, amount: int):
        current = self.config.quality_bonus.get(station_id, 0)
        self.config.quality_bonus[station_id] = current + amount

    def _apply_drift(self, value: float, sensor: Sensor) -> float:
        param_hash = sum(ord(c) for c in sensor.parameter)
        sign = 1 if (param_hash % 2 == 0) else -1
        drifted = value * (1.0 + sensor.drift_level * sign * 0.5) + sensor.offset * 0.1
        return round(drifted, 4)

    def _correct_value(self, raw_value: float, sensor: Sensor) -> Optional[float]:
        if sensor.sensitivity is not None and sensor.sensitivity > 0:
            corrected = (raw_value - sensor.offset) / sensor.sensitivity
            return round(corrected, 4)
        return None

    # ------------------------------------------------------------------
    # Quality-control checks
    # ------------------------------------------------------------------

    def _qc_range_check(self, value: float, parameter: str) -> bool:
        lo, hi = PARAM_RANGES.get(parameter, (-1e9, 1e9))
        return lo <= value <= hi

    def _qc_step_check(self, sensor_id: str, value: float, parameter: str) -> bool:
        prev = self.config.last_reading_value.get(sensor_id)
        if prev is None:
            return True
        diff = abs(value - prev)
        max_steps = {
            "temperature": 10.0, "humidity": 30.0, "pressure": 10.0,
            "wind_speed": 20.0, "wind_direction": 180.0,
            "pm2_5": 100.0, "pm10": 200.0, "no2": 50.0, "o3": 50.0, "co": 10.0,
        }
        return diff <= max_steps.get(parameter, 50.0)

    def _qc_persistence_check(self, sensor_id: str, value: float) -> bool:
        prev = self.config.last_reading_value.get(sensor_id)
        if prev is None:
            self.config.consecutive_identical[sensor_id] = 1
            return True
        if value == prev:
            count = self.config.consecutive_identical.get(sensor_id, 0) + 1
            self.config.consecutive_identical[sensor_id] = count
            return count < 5
        else:
            self.config.consecutive_identical[sensor_id] = 1
            return True

    def _qc_spatial_check(self, station_id: str, parameter: str,
                          value: float) -> bool:
        station = self._get_station(station_id)
        if station is None:
            return True

        neighbors = []

        for other_id, other_stn in self.config.stations.items():
            if other_id == station_id:
                continue
            dist = _haversine_km(station.latitude, station.longitude,
                                 other_stn.latitude, other_stn.longitude)
            if dist <= 10.0 and dist > 0.001:
                for sid in self._get_sensor_ids_for_station(other_id):
                    s = self._get_sensor(sid)
                    if (s is not None and s.parameter == parameter
                            and s.status in ("operational", "degraded")):
                        rids = self.config.sensor_readings.get(sid, [])
                        if rids:
                            last_rdg = self.config.readings.get(rids[-1])
                            if last_rdg is not None:
                                neighbors.append((dist, last_rdg.raw_value))
                        break

        typical = {
            "temperature": 22.0, "humidity": 50.0, "pressure": 1013.0,
            "wind_speed": 4.0, "wind_direction": 180.0,
            "pm2_5": 12.0, "pm10": 25.0, "no2": 18.0, "o3": 0.035, "co": 0.4,
        }
        for ref_stn in self.config.reference_stations.values():
            if not ref_stn.is_active or parameter not in ref_stn.parameters:
                continue
            dist = _haversine_km(station.latitude, station.longitude,
                                 ref_stn.latitude, ref_stn.longitude)
            if dist <= 10.0 and dist > 0.001:
                ref_val = typical.get(parameter, 0.0)
                neighbors.append((dist, ref_val))

        if len(neighbors) < 2:
            return True

        weights = [1.0 / d for d, _ in neighbors]
        total_w = sum(weights)
        expected = sum(v * w for (_, v), w in zip(neighbors, weights)) / total_w

        vals = [v for _, v in neighbors]
        mean = sum(vals) / len(vals)
        variance = sum((v - mean) ** 2 for v in vals) / len(vals)
        std = math.sqrt(variance) if variance > 0 else 0.1

        if std < 0.01:
            return True
        return abs(value - expected) <= 3.0 * std

    def _qc_internal_consistency(self, station_id: str, sensor_id: str,
                                 parameter: str, value: float,
                                 timestamp: str) -> bool:
        sensor = self._get_sensor(sensor_id)
        if sensor is None:
            return True

        others = {}
        for sid in self._get_sensor_ids_for_station(station_id):
            if sid == sensor_id:
                continue
            s = self._get_sensor(sid)
            if s is None:
                continue
            rids = self.config.sensor_readings.get(sid, [])
            for rid in reversed(rids):
                rdg = self.config.readings.get(rid)
                if rdg is not None and rdg.timestamp[:10] == timestamp[:10]:
                    others[s.parameter] = rdg.raw_value
                    break

        if parameter == "wind_direction" and not (0 <= value <= 360):
            return False
        if parameter == "wind_speed" and value < 0:
            return False
        wd = value if parameter == "wind_direction" else others.get("wind_direction")
        if parameter == "wind_speed" and value > 0 and wd is not None and wd == 0:
            return False

        temp = value if parameter == "temperature" else others.get("temperature")
        hum = value if parameter == "humidity" else others.get("humidity")
        if temp is not None and hum is not None:
            if temp > 35 and hum > 95:
                return False
            if temp < -5 and hum > 95:
                return False

        if parameter == "pressure":
            rids = self.config.sensor_readings.get(sensor_id, [])
            if len(rids) >= 2:
                prev_rdg = self.config.readings.get(rids[-1])
                if prev_rdg is not None and prev_rdg.timestamp[:10] == timestamp[:10]:
                    if abs(value - prev_rdg.raw_value) > 10.0:
                        return False

        return True

    def _run_qc(self, sensor_id: str, raw_value: float, station_id: str,
                parameter: str, timestamp: str, sensor: Sensor) -> List[str]:
        flags = []
        if not self._qc_range_check(raw_value, parameter):
            flags.append("range_fail")
        if not self._qc_step_check(sensor_id, raw_value, parameter):
            flags.append("step_fail")
        if not self._qc_persistence_check(sensor_id, raw_value):
            flags.append("persistence_fail")
        if not self._qc_spatial_check(station_id, parameter, raw_value):
            flags.append("spatial_fail")
        if not self._qc_internal_consistency(station_id, sensor_id, parameter,
                                              raw_value, timestamp):
            flags.append("internal_fail")
        if sensor.drift_level > 0.15:
            flags.append("drift_critical")
        elif sensor.drift_level > 0.05:
            flags.append("drift_high")
        return flags

    def _generate_alert(self, station_id: str, sensor_id: Optional[str],
                        alert_type: str, severity: str, description: str) -> str:
        alert_id = self._next_id("alrt", "next_alert_num")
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
        return alert_id

    # ------------------------------------------------------------------
    # Station Management Tools
    # ------------------------------------------------------------------

    @tool
    def register_station(self, name: str, latitude: float, longitude: float,
                         altitude_m: int, epa_region: str,
                         timezone: str = "UTC") -> dict:
        """Creates a new monitoring station.

        Validates coordinates and unique name. Sets status=active,
        quality_score=100.

        Args:
            name: Human-readable station name (1-200 chars, must be unique).
            latitude: WGS84 latitude in decimal degrees (-90 to 90).
            longitude: WGS84 longitude in decimal degrees (-180 to 180).
            altitude_m: Altitude in meters (-100 to 8000).
            epa_region: EPA region code (1-10).
            timezone: IANA timezone ID (default "UTC").

        Returns:
            Created Station object details.
        """
        if not (-90.0 <= latitude <= 90.0):
            return {"error": "Latitude must be between -90 and 90"}
        if not (-180.0 <= longitude <= 180.0):
            return {"error": "Longitude must be between -180 and 180"}
        if not (-100 <= altitude_m <= 8000):
            return {"error": "Altitude must be between -100 and 8000 meters"}
        if not re.match(r"^([1-9]|10)$", str(epa_region)):
            return {"error": "EPA region must be 1-10"}
        if not (1 <= len(name) <= 200):
            return {"error": "Station name must be 1-200 characters"}

        for stn in self.config.stations.values():
            if stn.name == name:
                return {"error": "Station name already registered"}

        station_id = self._next_id("stn", "next_station_num")
        station = Station(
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
            created_at=self.config.current_time,
        )
        self.config.stations[station_id] = station
        self.config.station_sensors[station_id] = []
        return station.model_dump()

    @tool
    def get_station(self, station_id: str) -> dict:
        """Returns full station details.

        Args:
            station_id: Station identifier (e.g., stn_alpha01).

        Returns:
            Station details including quality_score, quality_status,
            sensor_count, and active_sensor_ids.
        """
        station = self._get_station(station_id)
        if station is None:
            return {"error": "Station not found"}

        self._refresh_all_drift_levels()
        self._update_station_quality(station_id)

        sensor_ids = self._get_sensor_ids_for_station(station_id)
        active_sensors = []
        for sid in sensor_ids:
            s = self._get_sensor(sid)
            if s is not None and s.status in ("operational", "degraded"):
                active_sensors.append(sid)

        result = station.model_dump()
        result["sensor_count"] = len(sensor_ids)
        result["active_sensor_ids"] = active_sensors
        return result

    @tool
    def list_stations(self, status: Optional[str] = None,
                      epa_region: Optional[str] = None,
                      page: int = 1, per_page: int = 20) -> dict:
        """Paginated list of stations with optional filters.

        Args:
            status: Filter by station status (active, inactive, faulted,
                    decommissioned).
            epa_region: Filter by EPA region.
            page: Page number (>=1).
            per_page: Items per page (1-100).

        Returns:
            Dict with stations list and pagination metadata.
        """
        self._refresh_all_drift_levels()
        self._check_all_station_quality()

        stations_list = []
        for stn in self.config.stations.values():
            if status and stn.status != status:
                continue
            if epa_region and stn.epa_region != epa_region:
                continue
            sensor_ids = self._get_sensor_ids_for_station(stn.station_id)
            stations_list.append({
                "station_id": stn.station_id,
                "name": stn.name,
                "status": stn.status,
                "quality_status": stn.quality_status,
                "sensor_count": len(sensor_ids),
            })

        stations_list.sort(key=lambda x: x["station_id"])
        per_page = max(1, min(100, per_page))
        page = max(1, page)
        total = len(stations_list)
        start = (page - 1) * per_page
        end = start + per_page
        items = stations_list[start:end]

        return {
            "stations": items,
            "page": page,
            "per_page": per_page,
            "total": total,
            "total_pages": max(1, (total + per_page - 1) // per_page),
        }

    @tool
    def update_station_status(self, station_id: str, status: str) -> dict:
        """Updates station lifecycle status.

        Valid transitions:
        - active <-> inactive
        - active -> faulted
        - faulted -> active
        - any -> decommissioned (terminal)

        Decommissioning fails if any sensor has readings in the last 24h.

        Args:
            station_id: Station identifier.
            status: New status (active, inactive, faulted, decommissioned).

        Returns:
            Updated station details, or error dict on invalid transition.
        """
        station = self._get_station(station_id)
        if station is None:
            return {"error": "Station not found"}

        transitions = {
            "active": ["inactive", "faulted", "decommissioned"],
            "inactive": ["active", "decommissioned"],
            "faulted": ["active", "decommissioned"],
            "decommissioned": [],
        }
        allowed = transitions.get(station.status, [])
        if status not in allowed:
            return {
                "error": f"Cannot transition from {station.status} to {status}",
            }

        if status == "decommissioned":
            for sid in self._get_sensor_ids_for_station(station_id):
                for rid in self.config.sensor_readings.get(sid, []):
                    rdg = self.config.readings.get(rid)
                    if rdg is not None:
                        days_ago = _iso_to_days_float(self.config.current_time,
                                                       rdg.timestamp)
                        if days_ago < 1.0:
                            return {
                                "error": "Cannot decommission: sensors have "
                                         "readings within the last 24 hours",
                            }

        station.status = status
        return station.model_dump()

    # ------------------------------------------------------------------
    # Sensor Management Tools
    # ------------------------------------------------------------------

    @tool
    def install_sensor(self, station_id: str, parameter: str,
                       model: str, manufacturer: str) -> dict:
        """Installs a new sensor at an active station.

        Sensor starts with drift_level=0, last_calibration=now,
        calibration_due=now+90days, status=operational.

        Args:
            station_id: Parent station ID (must be active).
            parameter: Parameter to measure (temperature, humidity, pressure,
                       wind_speed, wind_direction, pm2_5, pm10, no2, o3, co).
            model: Sensor model name (1-100 chars).
            manufacturer: Sensor manufacturer (1-100 chars).

        Returns:
            Created Sensor object details.
        """
        station = self._get_station(station_id)
        if station is None:
            return {"error": "Station not found"}
        if station.status != "active":
            return {"error": "Station must be active"}

        if parameter not in PARAM_UNITS:
            valid = ", ".join(sorted(PARAM_UNITS))
            return {"error": f"Invalid parameter. Must be one of: {valid}"}

        for sid in self._get_sensor_ids_for_station(station_id):
            s = self._get_sensor(sid)
            if s is not None and s.parameter == parameter and s.status != "retired":
                return {
                    "error": "Sensor for this parameter already exists at station",
                }

        if not (1 <= len(model) <= 100):
            return {"error": "Model must be 1-100 characters"}
        if not (1 <= len(manufacturer) <= 100):
            return {"error": "Manufacturer must be 1-100 characters"}

        sensor_id = self._next_id("sen", "next_sensor_num")
        sensor = Sensor(
            sensor_id=sensor_id,
            station_id=station_id,
            parameter=parameter,
            model=model,
            manufacturer=manufacturer,
            status="operational",
            drift_level=0.0,
            last_calibration_date=self.config.current_time,
            calibration_due_date=self._compute_due_date(
                self.config.current_time, 90,
            ),
            sensitivity=1.0,
            offset=0.0,
            installed_date=self.config.current_time,
        )
        self.config.sensors[sensor_id] = sensor
        self.config.station_sensors.setdefault(station_id, []).append(sensor_id)
        self.config.sensor_readings[sensor_id] = []
        return sensor.model_dump()

    @tool
    def get_sensor(self, sensor_id: str) -> dict:
        """Returns sensor details.

        Does NOT expose drift_level (hidden mechanic).

        Args:
            sensor_id: Sensor identifier (sen_...).

        Returns:
            Sensor details without the drift_level field.
        """
        self._refresh_all_drift_levels()
        sensor = self._get_sensor(sensor_id)
        if sensor is None:
            return {"error": "Sensor not found"}
        result = sensor.model_dump()
        result.pop("drift_level", None)
        return result

    @tool
    def list_sensors(self, station_id: Optional[str] = None,
                     parameter: Optional[str] = None,
                     status: Optional[str] = None) -> dict:
        """List sensors with optional filters.

        Args:
            station_id: Filter by station.
            parameter: Filter by parameter.
            status: Filter by sensor status.

        Returns:
            Dict with sensors list including id, parameter, status,
            last_calibration_date.
        """
        self._refresh_all_drift_levels()
        sensors_list = []
        for sensor in self.config.sensors.values():
            if station_id and sensor.station_id != station_id:
                continue
            if parameter and sensor.parameter != parameter:
                continue
            if status and sensor.status != status:
                continue
            sensors_list.append({
                "sensor_id": sensor.sensor_id,
                "station_id": sensor.station_id,
                "parameter": sensor.parameter,
                "status": sensor.status,
                "last_calibration_date": sensor.last_calibration_date,
            })

        sensors_list.sort(key=lambda x: x["sensor_id"])
        return {"sensors": sensors_list, "count": len(sensors_list)}

    @tool
    def update_sensor_status(self, sensor_id: str, status: str) -> dict:
        """Updates a sensor's operational status.

        Valid transitions:
        - operational <-> faulted
        - operational -> offline
        - offline -> operational
        - degraded -> operational, faulted, offline, retired
        - faulted -> operational, retired
        - any -> retired (terminal, cannot be undone)

        Args:
            sensor_id: Sensor identifier.
            status: New status (operational, faulted, offline, retired).

        Returns:
            Updated sensor details (drift_level excluded).
        """
        sensor = self._get_sensor(sensor_id)
        if sensor is None:
            return {"error": "Sensor not found"}

        transitions = {
            "operational": ["faulted", "offline", "retired"],
            "degraded": ["operational", "faulted", "offline", "retired"],
            "faulted": ["operational", "retired"],
            "offline": ["operational", "retired"],
            "retired": [],
        }
        allowed = transitions.get(sensor.status, [])
        if status not in allowed:
            return {
                "error": f"Cannot transition from {sensor.status} to {status}",
            }

        sensor.status = status
        result = sensor.model_dump()
        result.pop("drift_level", None)
        return result

    @tool
    def query_sensor_readings(self, sensor_id: str,
                              start_time: Optional[str] = None,
                              end_time: Optional[str] = None,
                              max_results: int = 50,
                              min_quality: str = "unchecked") -> dict:
        """Returns readings from a sensor, filtered by time and QC status.

        Args:
            sensor_id: Sensor identifier.
            start_time: ISO 8601 start of range (optional).
            end_time: ISO 8601 end of range (optional).
            max_results: Maximum readings to return (1-100).
            min_quality: Minimum QC status: unchecked, pass, warning, fail.

        Returns:
            Dict with readings list.
        """
        sensor = self._get_sensor(sensor_id)
        if sensor is None:
            return {"error": "Sensor not found"}

        if start_time and end_time:
            days_range = _iso_to_days_float(end_time, start_time)
            if days_range > 90:
                return {"error": "Query range exceeds maximum of 90 days"}

        max_results = max(1, min(100, max_results))
        quality_order = {"unchecked": 0, "fail": 1, "warning": 2, "pass": 3}
        min_q = quality_order.get(min_quality, 0)

        results = []
        for rid in reversed(self.config.sensor_readings.get(sensor_id, [])):
            rdg = self.config.readings.get(rid)
            if rdg is None:
                continue
            if start_time and rdg.timestamp < start_time:
                continue
            if end_time and rdg.timestamp > end_time:
                continue
            if quality_order.get(rdg.qc_status, 0) < min_q:
                continue
            results.append(rdg.model_dump())
            if len(results) >= max_results:
                break

        return {"readings": results, "count": len(results)}

    # ------------------------------------------------------------------
    # Time Advancement Tool
    # ------------------------------------------------------------------

    @tool
    def advance_time(self, days: int = 0, hours: int = 0) -> dict:
        """Advances the simulation clock by the specified duration.

        Drift levels, calibration due dates, and quality scores are all
        time-dependent. Calling this tool updates current_time and refreshes
        all time-derived values (drift, overdue alerts, quality penalties).

        Args:
            days: Number of days to advance (0-365).
            hours: Number of hours to advance (0-23).

        Returns:
            Dict with new current_time and a summary of changes.
        """
        days = max(0, min(365, days))
        hours = max(0, min(23, hours))
        total_days = days + hours / 24.0

        if total_days <= 0:
            return {
                "current_time": self.config.current_time,
                "days_advanced": 0.0,
                "message": "No time advanced.",
            }

        new_time = _add_days_to_iso(self.config.current_time, int(total_days))
        self.config.current_time = new_time

        self._refresh_all_drift_levels()

        alerts_generated = 0
        for sensor in self.config.sensors.values():
            if (sensor.calibration_due_date
                    and sensor.calibration_due_date < self.config.current_time):
                has = any(
                    a.sensor_id == sensor.sensor_id
                    and a.alert_type == "calibration_overdue"
                    and a.resolved_at is None
                    for a in self.config.quality_alerts.values()
                )
                if not has:
                    self._generate_alert(
                        sensor.station_id, sensor.sensor_id,
                        "calibration_overdue", "warning",
                        f"Sensor {sensor.sensor_id} calibration overdue "
                        f"(due: {sensor.calibration_due_date})",
                    )
                    alerts_generated += 1

        self._check_all_station_quality()

        return {
            "current_time": self.config.current_time,
            "days_advanced": round(total_days, 2),
            "alerts_generated": alerts_generated,
        }

    # ------------------------------------------------------------------
    # Data Ingestion Tools
    # ------------------------------------------------------------------

    @tool
    def submit_reading(self, sensor_id: str, timestamp: str,
                       value: float) -> dict:
        """Submits a raw sensor reading.

        The environment applies hidden drift bias, runs automated QC checks
        (range, step, persistence, spatial, internal consistency, drift),
        stores the reading, updates station quality_score, and generates
        QualityAlerts on threshold crossing.

        Args:
            sensor_id: Sensor identifier.
            timestamp: ISO 8601 measurement timestamp.
            value: Raw measurement value.

        Returns:
            The complete Reading object with QC results.
        """
        sensor = self._get_sensor(sensor_id)
        if sensor is None:
            return {"error": "Sensor not found"}
        if sensor.status not in ("operational", "degraded"):
            return {"error": "Sensor is not operational"}

        days_future = _iso_to_days_float(timestamp, self.config.current_time)
        if days_future > 0.042:
            return {"error": "Timestamp cannot be in the future"}

        self._refresh_all_drift_levels()
        sensor = self._get_sensor(sensor_id)

        if not self._qc_range_check(value, sensor.parameter):
            return {"error": "Value outside physically plausible range"}

        raw_value = self._apply_drift(value, sensor)
        corrected_value = self._correct_value(raw_value, sensor)
        unit = PARAM_UNITS.get(sensor.parameter, "")

        station_id = sensor.station_id
        qc_flags = self._run_qc(sensor_id, raw_value, station_id,
                                 sensor.parameter, timestamp, sensor)

        if not qc_flags:
            qc_status = "pass"
        elif any(f in ("range_fail", "spatial_fail", "internal_fail",
                       "drift_critical") for f in qc_flags):
            qc_status = "fail"
        else:
            qc_status = "warning"

        quality_weight = 1.0 if qc_status == "pass" else (
            0.7 if qc_status == "warning" else 0.0
        )

        reading_id = self._next_id("rdg", "next_reading_num", digits=10)
        reading = Reading(
            reading_id=reading_id,
            sensor_id=sensor_id,
            timestamp=timestamp,
            raw_value=raw_value,
            corrected_value=corrected_value,
            unit=unit,
            qc_flags=qc_flags,
            qc_status=qc_status,
            quality_weight=quality_weight,
        )
        self.config.readings[reading_id] = reading
        self.config.sensor_readings.setdefault(sensor_id, []).append(reading_id)

        sensor.reading_count += 1
        if qc_flags:
            sensor.qc_failure_count += 1

        self.config.last_reading_value[sensor_id] = value
        self.config.last_reading_timestamp[sensor_id] = timestamp

        self._update_station_quality(station_id)

        if qc_flags:
            if "drift_critical" in qc_flags:
                self._generate_alert(
                    station_id, sensor_id, "drift_detected", "critical",
                    f"Sensor {sensor_id} critical drift ({sensor.drift_level:.4f})",
                )
            elif "drift_high" in qc_flags:
                self._generate_alert(
                    station_id, sensor_id, "drift_detected", "warning",
                    f"Sensor {sensor_id} elevated drift ({sensor.drift_level:.4f})",
                )
            if "spatial_fail" in qc_flags:
                self._generate_alert(
                    station_id, sensor_id, "spatial_anomaly", "warning",
                    f"Sensor {sensor_id} deviates from nearby stations",
                )
            if "range_fail" in qc_flags:
                self._generate_alert(
                    station_id, sensor_id, "range_exceedance", "warning",
                    f"Sensor {sensor_id} outside plausible range",
                )
            if "internal_fail" in qc_flags:
                self._generate_alert(
                    station_id, sensor_id, "physical_inconsistency", "warning",
                    f"Sensor {sensor_id} inconsistent with co-located sensors",
                )
            if sensor.qc_failure_count >= 10 and sensor.qc_failure_count % 10 == 0:
                self._generate_alert(
                    station_id, None, "quality_degraded", "warning",
                    f"Station {station_id} degrading "
                    f"({sensor.qc_failure_count} failures on {sensor_id})",
                )

        if (sensor.calibration_due_date
                and sensor.calibration_due_date < self.config.current_time):
            has = any(
                a.sensor_id == sensor_id
                and a.alert_type == "calibration_overdue"
                and a.resolved_at is None
                for a in self.config.quality_alerts.values()
            )
            if not has:
                self._generate_alert(
                    station_id, sensor_id, "calibration_overdue", "warning",
                    f"Sensor {sensor_id} calibration overdue "
                    f"(due: {sensor.calibration_due_date})",
                )

        if sensor.parameter in NAAQS_THRESHOLDS:
            thresholds = NAAQS_THRESHOLDS[sensor.parameter]
            if "24h" in thresholds and raw_value > thresholds["24h"]:
                self.config.exceedances.setdefault(station_id, []).append({
                    "timestamp": timestamp,
                    "value": raw_value,
                    "threshold": thresholds["24h"],
                    "threshold_type": "24h",
                    "parameter": sensor.parameter,
                })

        return reading.model_dump()

    # ------------------------------------------------------------------
    # Calibration Tools
    # ------------------------------------------------------------------

    @tool
    def calibrate_sensor(self, sensor_id: str, calibration_type: str,
                         reference_station_id: Optional[str] = None) -> dict:
        """Performs sensor calibration.

        Resets drift_level to 0.0, updates sensitivity/offset, creates a
        CalibrationEvent (including drift_before), clears overdue alerts,
        and retroactively corrects last 24h readings if a reference station
        is provided. Adds +5 to station quality bonus.

        Args:
            sensor_id: Sensor identifier.
            calibration_type: One of: factory, field_co_location, lab, remote.
            reference_station_id: Reference station ID (required for
                                  field_co_location).

        Returns:
            The CalibrationEvent details.
        """
        sensor = self._get_sensor(sensor_id)
        if sensor is None:
            return {"error": "Sensor not found"}
        if sensor.status not in ("operational", "degraded"):
            return {"error": "Cannot calibrate a non-operational sensor"}

        valid_types = ("factory", "field_co_location", "lab", "remote")
        if calibration_type not in valid_types:
            return {
                "error": f"Invalid type. Must be one of: {', '.join(valid_types)}",
            }

        if calibration_type == "field_co_location" and not reference_station_id:
            return {
                "error": "Co-location calibration requires a reference station",
            }

        if reference_station_id:
            ref_stn = self.config.reference_stations.get(reference_station_id)
            if ref_stn is None:
                return {"error": "Reference station not found"}
            station = self._get_station(sensor.station_id)
            if station is None:
                return {"error": "Parent station not found"}
            dist = _haversine_km(station.latitude, station.longitude,
                                 ref_stn.latitude, ref_stn.longitude)
            if dist > 50.0:
                return {
                    "error": "Reference station is too distant for "
                             "co-location calibration (max 50km)",
                }

        self._refresh_all_drift_levels()
        sensor = self._get_sensor(sensor_id)
        drift_before = sensor.drift_level

        new_sensitivity = 1.0
        new_offset = 0.0

        cal_id = self._next_id("cal", "next_calibration_num")
        cal_event = CalibrationEvent(
            calibration_id=cal_id,
            sensor_id=sensor_id,
            calibration_date=self.config.current_time,
            calibration_type=calibration_type,
            reference_station_id=reference_station_id,
            sensitivity_new=new_sensitivity,
            offset_new=new_offset,
            drift_before=drift_before,
            notes=f"Calibrated via {calibration_type}",
            created_at=self.config.current_time,
        )
        self.config.calibration_events[cal_id] = cal_event

        sensor.drift_level = 0.0
        sensor.sensitivity = new_sensitivity
        sensor.offset = new_offset
        sensor.last_calibration_date = self.config.current_time
        sensor.calibration_due_date = self._compute_due_date(
            self.config.current_time, 90,
        )
        if sensor.status == "degraded":
            sensor.status = "operational"

        for alert in list(self.config.quality_alerts.values()):
            if (alert.sensor_id == sensor_id
                    and alert.alert_type == "calibration_overdue"
                    and alert.resolved_at is None):
                alert.resolved_at = self.config.current_time
                alert.resolved_by_action = "calibrate_sensor"

        if reference_station_id:
            for rid in self.config.sensor_readings.get(sensor_id, []):
                rdg = self.config.readings.get(rid)
                if rdg is None:
                    continue
                days_ago = _iso_to_days_float(self.config.current_time,
                                               rdg.timestamp)
                if days_ago <= 1.0:
                    corrected = self._correct_value(rdg.raw_value, sensor)
                    if corrected is not None:
                        rdg.corrected_value = corrected
                    rdg.qc_flags = [
                        f for f in rdg.qc_flags
                        if f not in ("drift_high", "drift_critical", "spatial_fail")
                    ]
                    if not rdg.qc_flags:
                        rdg.qc_status = "pass"
                    elif any(f in ("range_fail", "internal_fail")
                             for f in rdg.qc_flags):
                        rdg.qc_status = "fail"
                    else:
                        rdg.qc_status = "warning"
                    rdg.quality_weight = (
                        1.0 if rdg.qc_status == "pass" else 0.7
                    )

        self._add_quality_bonus(sensor.station_id, 5)
        self._update_station_quality(sensor.station_id)

        return cal_event.model_dump()

    @tool
    def get_calibration_history(self, sensor_id: str) -> dict:
        """Returns all CalibrationEvents for a sensor, ordered by date desc.

        Each event shows drift_before — the only place drift_level is
        explicitly visible (historical past values).

        Args:
            sensor_id: Sensor identifier.

        Returns:
            Dict with calibration events list.
        """
        sensor = self._get_sensor(sensor_id)
        if sensor is None:
            return {"error": "Sensor not found"}

        events = [
            cal.model_dump()
            for cal in self.config.calibration_events.values()
            if cal.sensor_id == sensor_id
        ]
        events.sort(key=lambda x: x["calibration_date"], reverse=True)
        return {"calibration_events": events, "count": len(events)}

    # ------------------------------------------------------------------
    # Data Quality Tools
    # ------------------------------------------------------------------

    @tool
    def run_quality_assessment(self, station_id: str) -> dict:
        """Runs comprehensive quality assessment on a station.

        Checks each sensor's calibration status, re-runs spatial consistency
        against nearby stations (within 10 km), re-runs internal consistency
        across co-located sensors. Recomputes quality_score, quality_status,
        and generates new QualityAlerts.

        Reports qualitative drift status (normal/elevated/critical) rather
        than the exact numeric drift_level.

        Args:
            station_id: Station identifier.

        Returns:
            Dict with updated quality info and per-sensor findings.
        """
        station = self._get_station(station_id)
        if station is None:
            return {"error": "Station not found"}

        self._refresh_all_drift_levels()
        sensor_ids = self._get_sensor_ids_for_station(station_id)
        findings = {}

        for sid in sensor_ids:
            sensor = self._get_sensor(sid)
            if sensor is None:
                continue

            drift = sensor.drift_level
            if drift > 0.15:
                drift_status = "critical"
            elif drift > 0.05:
                drift_status = "elevated"
            else:
                drift_status = "normal"

            finding = {
                "sensor_id": sid,
                "parameter": sensor.parameter,
                "status": sensor.status,
                "drift_status": drift_status,
                "reading_count": sensor.reading_count,
                "qc_failure_count": sensor.qc_failure_count,
                "calibration_status": "ok",
                "issues": [],
            }

            if sensor.last_calibration_date is None:
                finding["calibration_status"] = "never_calibrated"
                finding["issues"].append("Sensor has never been calibrated")
            elif (sensor.calibration_due_date
                  and sensor.calibration_due_date < self.config.current_time):
                finding["calibration_status"] = "overdue"
                days_od = int(_iso_to_days_float(
                    self.config.current_time, sensor.calibration_due_date,
                ))
                finding["issues"].append(
                    f"Calibration overdue by {days_od} days",
                )

            if drift > 0.15:
                finding["issues"].append(
                    "Critical drift detected — calibration required",
                )
            elif drift > 0.05:
                finding["issues"].append(
                    "Elevated drift — calibration recommended",
                )

            spatial_fails = 0
            internal_fails = 0
            for rid in self.config.sensor_readings.get(sid, [])[-20:]:
                rdg = self.config.readings.get(rid)
                if rdg is None:
                    continue
                if not self._qc_spatial_check(station_id, sensor.parameter,
                                               rdg.raw_value):
                    spatial_fails += 1
                if not self._qc_internal_consistency(
                    station_id, sid, sensor.parameter,
                    rdg.raw_value, rdg.timestamp,
                ):
                    internal_fails += 1

            if spatial_fails:
                finding["issues"].append(
                    f"{spatial_fails} recent spatial consistency failures",
                )
            if internal_fails:
                finding["issues"].append(
                    f"{internal_fails} recent internal consistency failures",
                )

            findings[sid] = finding

            if spatial_fails >= 3:
                has = any(
                    a.alert_type == "spatial_anomaly" and a.sensor_id == sid
                    and a.resolved_at is None
                    for a in self.config.quality_alerts.values()
                )
                if not has:
                    self._generate_alert(
                        station_id, sid, "spatial_anomaly", "warning",
                        f"Sensor {sid} has {spatial_fails} spatial failures",
                    )

            if drift > 0.15:
                has = any(
                    a.alert_type == "drift_detected" and a.sensor_id == sid
                    and a.resolved_at is None
                    for a in self.config.quality_alerts.values()
                )
                if not has:
                    self._generate_alert(
                        station_id, sid, "drift_detected", "critical",
                        f"Sensor {sid} drift exceeds critical threshold",
                    )

        self._update_station_quality(station_id)

        return {
            "station_id": station_id,
            "quality_score": station.quality_score,
            "quality_status": station.quality_status,
            "sensor_findings": findings,
        }

    @tool
    def list_alerts(self, station_id: Optional[str] = None,
                    severity: Optional[str] = None,
                    alert_type: Optional[str] = None,
                    resolved: bool = False) -> dict:
        """Returns QualityAlerts matching filters.

        By default returns only unresolved alerts.

        Args:
            station_id: Filter by station (optional).
            severity: Filter by severity (info, warning, critical).
            alert_type: Filter by alert type.
            resolved: If True, include resolved alerts (default False).

        Returns:
            Dict with alerts list.
        """
        results = []
        for alert in self.config.quality_alerts.values():
            if station_id and alert.station_id != station_id:
                continue
            if severity and alert.severity != severity:
                continue
            if alert_type and alert.alert_type != alert_type:
                continue
            if not resolved and alert.resolved_at is not None:
                continue
            results.append(alert.model_dump())

        results.sort(key=lambda x: x["generated_at"], reverse=True)
        return {"alerts": results, "count": len(results)}

    @tool
    def resolve_alert(self, alert_id: str, resolution_action: str) -> dict:
        """Marks a QualityAlert as resolved.

        Does not fix the underlying issue — just acknowledges it.
        Grants a +2 quality score bonus.

        Args:
            alert_id: Alert identifier (alrt_...).
            resolution_action: Free-text action note (max 200 chars).

        Returns:
            Updated alert details.
        """
        alert = self.config.quality_alerts.get(alert_id)
        if alert is None:
            return {"error": "Alert not found"}
        if alert.resolved_at is not None:
            return {"error": "Alert already resolved"}

        alert.resolved_at = self.config.current_time
        alert.resolved_by_action = resolution_action[:200]

        self._add_quality_bonus(alert.station_id, 2)
        self._update_station_quality(alert.station_id)

        return alert.model_dump()

    @tool
    def perform_maintenance(self, station_id: str) -> dict:
        """Performs on-site maintenance at a station.

        Resets the last_maintenance_at timestamp and grants a +10 quality
        bonus. Does not auto-resolve alerts or calibrate sensors.

        Args:
            station_id: Station identifier.

        Returns:
            Updated station details.
        """
        station = self._get_station(station_id)
        if station is None:
            return {"error": "Station not found"}

        station.last_maintenance_at = self.config.current_time
        self._add_quality_bonus(station_id, 10)
        self._update_station_quality(station_id)

        return station.model_dump()

    # ------------------------------------------------------------------
    # Spatial Analysis Tools
    # ------------------------------------------------------------------

    @tool
    def get_nearby_stations(self, station_id: str,
                            radius_km: float = 10.0) -> dict:
        """Returns nearby stations and reference stations within radius.

        Reference stations are labeled as such.

        Args:
            station_id: Station identifier.
            radius_km: Search radius in km (0.1-50, default 10.0).

        Returns:
            Dict with nearby stations list including type and distance.
        """
        station = self._get_station(station_id)
        if station is None:
            return {"error": "Station not found"}

        radius_km = max(0.1, min(50.0, radius_km))
        nearby = []

        for other_id, other_stn in self.config.stations.items():
            if other_id == station_id:
                continue
            dist = _haversine_km(station.latitude, station.longitude,
                                 other_stn.latitude, other_stn.longitude)
            if dist <= radius_km:
                nearby.append({
                    "station_id": other_id,
                    "name": other_stn.name,
                    "type": "station",
                    "distance_km": round(dist, 4),
                    "sensor_count": len(
                        self._get_sensor_ids_for_station(other_id),
                    ),
                })

        for ref_stn in self.config.reference_stations.values():
            if not ref_stn.is_active:
                continue
            dist = _haversine_km(station.latitude, station.longitude,
                                 ref_stn.latitude, ref_stn.longitude)
            if dist <= radius_km:
                nearby.append({
                    "station_id": ref_stn.reference_id,
                    "name": ref_stn.name,
                    "type": "reference_station",
                    "distance_km": round(dist, 4),
                    "agency": ref_stn.agency,
                })

        nearby.sort(key=lambda x: (x["distance_km"], x["station_id"]))
        return {"nearby_stations": nearby, "count": len(nearby)}

    @tool
    def compare_with_reference(self, sensor_id: str,
                               reference_station_id: str,
                               lookback_hours: int = 24) -> dict:
        """Compares sensor readings against a reference station.

        Returns statistical comparison and a drift_level_estimate — the only
        direct way to estimate current drift.

        Requires >= 10 readings in the lookback window and stations within
        50 km.

        Args:
            sensor_id: Sensor identifier.
            reference_station_id: Reference station identifier.
            lookback_hours: Hours to look back (1-168, default 24).

        Returns:
            Dict with comparison stats including drift_level_estimate.
        """
        sensor = self._get_sensor(sensor_id)
        if sensor is None:
            return {"error": "Sensor not found"}

        ref_stn = self.config.reference_stations.get(reference_station_id)
        if ref_stn is None:
            return {"error": "Reference station not found"}
        if sensor.parameter not in ref_stn.parameters:
            return {
                "error": "Reference station does not measure this parameter",
            }

        station = self._get_station(sensor.station_id)
        if station is None:
            return {"error": "Parent station not found"}
        dist = _haversine_km(station.latitude, station.longitude,
                             ref_stn.latitude, ref_stn.longitude)
        if dist > 50.0:
            return {
                "error": "Stations are too distant for meaningful comparison",
            }

        lookback_hours = max(1, min(168, lookback_hours))
        cutoff_days = lookback_hours / 24.0

        readings_in_window = []
        for rid in self.config.sensor_readings.get(sensor_id, []):
            rdg = self.config.readings.get(rid)
            if rdg is None:
                continue
            days_ago = _iso_to_days_float(self.config.current_time,
                                           rdg.timestamp)
            if days_ago <= cutoff_days:
                readings_in_window.append(rdg)

        if len(readings_in_window) < 10:
            return {"error": "Insufficient data for comparison"}

        typical = {
            "temperature": 22.0, "humidity": 50.0, "pressure": 1013.0,
            "wind_speed": 4.0, "wind_direction": 180.0,
            "pm2_5": 12.0, "pm10": 25.0, "no2": 18.0, "o3": 0.035, "co": 0.4,
        }
        ref_val = typical.get(sensor.parameter, 0.0)

        diffs = [rdg.raw_value - ref_val for rdg in readings_in_window]
        mean_diff = sum(diffs) / len(diffs)
        max_dev = max(abs(d) for d in diffs)

        correlation = 0.0

        drift_estimate = 0.0
        if abs(ref_val) > 0.001:
            drift_estimate = round(abs(mean_diff / ref_val), 6)
        drift_estimate = min(0.25, drift_estimate)

        return {
            "sensor_id": sensor_id,
            "reference_station_id": reference_station_id,
            "parameter": sensor.parameter,
            "lookback_hours": lookback_hours,
            "matched_time_points": len(readings_in_window),
            "mean_difference": round(mean_diff, 4),
            "max_deviation": round(max_dev, 4),
            "correlation_coefficient": correlation,
            "drift_level_estimate": drift_estimate,
        }

    # ------------------------------------------------------------------
    # Compliance Tools
    # ------------------------------------------------------------------

    @tool
    def generate_compliance_report(self, station_id: str, start_date: str,
                                   end_date: str) -> dict:
        """Generates a regulatory compliance report against NAAQS standards.

        Requires station quality_score >= 50 and data completeness >= 75%.
        Checks each pollutant parameter against NAAQS thresholds and counts
        exceedance events. Reporting period is inclusive of both dates.

        Args:
            station_id: Station identifier.
            start_date: ISO 8601 date (YYYY-MM-DD).
            end_date: ISO 8601 date (YYYY-MM-DD).

        Returns:
            ComplianceReport object.
        """
        station = self._get_station(station_id)
        if station is None:
            return {"error": "Station not found"}

        self._refresh_all_drift_levels()
        self._update_station_quality(station_id)

        if station.quality_score < 50:
            return {
                "error": f"Station data quality is too low for compliance "
                         f"reporting. Current quality_status: "
                         f"{station.quality_status}. Perform calibration and "
                         f"quality maintenance first.",
            }

        sensor_ids = self._get_sensor_ids_for_station(station_id)
        total_expected = 0
        total_valid = 0
        pollutant_sensors = []

        days_diff = _iso_to_days_float(end_date + "T00:00:00Z",
                                        start_date + "T00:00:00Z")
        days_in_period = int(days_diff) + 1

        for sid in sensor_ids:
            sensor = self._get_sensor(sid)
            if sensor is None:
                continue
            if sensor.parameter not in NAAQS_THRESHOLDS:
                continue
            pollutant_sensors.append(sensor)

            expected = days_in_period * 24
            total_expected += expected

            valid_count = 0
            for rid in self.config.sensor_readings.get(sid, []):
                rdg = self.config.readings.get(rid)
                if rdg is None:
                    continue
                if start_date <= rdg.timestamp[:10] <= end_date:
                    if rdg.qc_status == "pass":
                        valid_count += 1
            total_valid += valid_count

        completeness = 100.0
        if total_expected > 0:
            raw_pct = (total_valid / total_expected) * 100.0
            completeness = min(100.0, round(raw_pct, 1))

        if completeness < 75.0:
            return {
                "error": f"Insufficient data completeness ({completeness}%) "
                         f"for compliance reporting. Minimum 75% required.",
            }

        parameters_assessed = []
        exceedances = {}

        for sensor in pollutant_sensors:
            param = sensor.parameter
            parameters_assessed.append(param)
            thresholds = NAAQS_THRESHOLDS.get(param, {})
            param_exceedances = []

            period_rdgs = []
            for rid in self.config.sensor_readings.get(sensor.sensor_id, []):
                rdg = self.config.readings.get(rid)
                if rdg is None:
                    continue
                if start_date <= rdg.timestamp[:10] <= end_date:
                    period_rdgs.append(rdg)

            if "24h" in thresholds:
                for rdg in period_rdgs:
                    if rdg.raw_value > thresholds["24h"]:
                        param_exceedances.append({
                            "timestamp": rdg.timestamp,
                            "value": rdg.raw_value,
                            "threshold": thresholds["24h"],
                            "threshold_type": "24h",
                        })

            if "1h" in thresholds:
                for rdg in period_rdgs:
                    if rdg.raw_value > thresholds["1h"]:
                        param_exceedances.append({
                            "timestamp": rdg.timestamp,
                            "value": rdg.raw_value,
                            "threshold": thresholds["1h"],
                            "threshold_type": "1h",
                        })

            if "8h" in thresholds:
                for rdg in period_rdgs:
                    if rdg.raw_value > thresholds["8h"]:
                        param_exceedances.append({
                            "timestamp": rdg.timestamp,
                            "value": rdg.raw_value,
                            "threshold": thresholds["8h"],
                            "threshold_type": "8h",
                        })

            if "annual" in thresholds and period_rdgs:
                avg = sum(r.raw_value for r in period_rdgs) / len(period_rdgs)
                if avg > thresholds["annual"]:
                    param_exceedances.append({
                        "timestamp": f"{start_date}/{end_date}",
                        "value": round(avg, 4),
                        "threshold": thresholds["annual"],
                        "threshold_type": "annual_mean",
                    })

            if param_exceedances:
                exceedances[param] = param_exceedances

        if not exceedances:
            overall = "attainment"
        else:
            allowed_exceedances = {"pm2_5": 7, "pm10": 3, "no2": 8,
                                   "o3": 4, "co": 1}
            serious = any(
                len(events) > allowed_exceedances.get(param, 1)
                for param, events in exceedances.items()
            )
            overall = "non_attainment" if serious else "attainment"

        report_id = self._next_id("rpt", "next_report_num")
        report = ComplianceReport(
            report_id=report_id,
            station_id=station_id,
            reporting_period_start=start_date,
            reporting_period_end=end_date,
            parameters_assessed=parameters_assessed,
            exceedances=exceedances,
            overall_compliance=overall,
            data_completeness_pct=completeness,
            quality_at_reporting=station.quality_status,
            generated_at=self.config.current_time,
        )
        self.config.compliance_reports[report_id] = report
        return report.model_dump()


TOOL_CLASS = EnvSight
