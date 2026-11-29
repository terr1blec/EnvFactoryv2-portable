"""SkyWatch: the regional weather service duty meteorologist's desk.

Publishes numbered, citable hourly forecast versions per shared park site code and
serves station-observed hourly conditions and past-date historical readings as
separate results. SkyWatch owns the forecast and observation record only.
"""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

LOCAL_TZ = timezone(timedelta(hours=-4))
LOCAL_SUFFIX = "-04:00"
SHARED_SITE_CODES = ("SLATE_ROCK", "TURKEY_CREEK")
CONDITION_CODES = (
    "CLEAR",
    "MOSTLY_CLEAR",
    "PARTLY_CLOUDY",
    "MOSTLY_CLOUDY",
    "CLOUDY",
    "FOG",
    "DRIZZLE",
    "RAIN",
    "RAIN_SHOWERS",
    "THUNDERSTORMS",
)
COMPASS_POINTS = (
    "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
    "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW",
)
FORECAST_HORIZON_HOURS = 156
VERSION_STATUSES = ("current", "superseded", "withdrawn")
WITHDRAWAL_REASONS = ("ISSUED_IN_ERROR", "WRONG_SITE", "WRONG_WINDOW", "SOURCE_CORRECTION")
CORRECTION_REASONS = ("BAD_SENSOR_VALUE", "MISKEYED_VALUE", "WRONG_STATION", "WRONG_TIME")
BASIS_CODES = ("SOURCE_HOURLY_PRODUCT", "METEOROLOGIST_AMENDMENT")
WET_TOKENS = ("rain", "drizzle", "shower", "thunder", "precip")
# Marker used as a parameter default so an omitted argument is distinguishable from an
# explicit null on correct_observation's nullable measured fields.
ARG_UNSET = "__SKYWATCH_ARG_UNSET__"

CompassPoint = Literal[
    "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
    "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW",
]
ConditionCode = Literal[
    "CLEAR",
    "MOSTLY_CLEAR",
    "PARTLY_CLOUDY",
    "MOSTLY_CLOUDY",
    "CLOUDY",
    "FOG",
    "DRIZZLE",
    "RAIN",
    "RAIN_SHOWERS",
    "THUNDERSTORMS",
]
VersionStatus = Literal["current", "superseded", "withdrawn"]
WithdrawalReason = Literal["ISSUED_IN_ERROR", "WRONG_SITE", "WRONG_WINDOW", "SOURCE_CORRECTION"]
CorrectionReason = Literal["BAD_SENSOR_VALUE", "MISKEYED_VALUE", "WRONG_STATION", "WRONG_TIME"]
BasisCode = Literal["SOURCE_HOURLY_PRODUCT", "METEOROLOGIST_AMENDMENT"]


# --------------------------------------------------------------------------- helpers


class _Refusal(Exception):
    """Internal control-flow error carrying a public refusal envelope."""

    def __init__(self, code: str, message: str, field: str, status: int) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.status = status

    def payload(self) -> dict:
        return {
            "code": self.code,
            "message": self.message,
            "field": self.field,
            "status": self.status,
        }


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _parse_instant(value: object) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _parse_local_hour(value: object) -> Optional[datetime]:
    parsed = _parse_instant(value)
    if parsed is None:
        return None
    if parsed.utcoffset() != timedelta(hours=-4):
        return None
    if parsed.minute or parsed.second or parsed.microsecond:
        return None
    return parsed.astimezone(LOCAL_TZ)


def _parse_local_time_of_day(value: object) -> Optional[time]:
    """Parses a whole local hour-of-day such as 06:00:00-04:00."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or not text.endswith(LOCAL_SUFFIX):
        return None
    body = text[: -len(LOCAL_SUFFIX)]
    try:
        clock = time.fromisoformat(body)
    except ValueError:
        return None
    if clock.tzinfo is not None:
        return None
    if clock.minute or clock.second or clock.microsecond:
        return None
    return time(clock.hour, 0, 0)


def _period_dict(period: ForecastPeriod) -> dict:
    return {
        "period_start_local": period.period_start_local,
        "period_end_local": period.period_end_local,
        "is_daytime": period.is_daytime,
        "temperature_f": period.temperature_f,
        "precipitation_chance_pct": period.precipitation_chance_pct,
        "thunder_risk_pct": period.thunder_risk_pct,
        "wind_speed_mph": period.wind_speed_mph,
        "wind_gust_mph": period.wind_gust_mph,
        "wind_direction": period.wind_direction,
        "condition_code": period.condition_code,
        "short_forecast": period.short_forecast,
        "relative_humidity_pct": period.relative_humidity_pct,
        "dewpoint_f": period.dewpoint_f,
    }


def _version_header(version: ForecastVersion) -> dict:
    return {
        "forecast_ref": version.forecast_ref,
        "site_code": version.site_code,
        "version": version.version,
        "status": version.status,
        "issued_at": version.issued_at,
        "grid_updated_at": version.grid_updated_at,
        "window_start_local": version.window_start_local,
        "window_end_local": version.window_end_local,
        "units": version.units,
        "basis": version.basis,
        "wfo": version.wfo,
        "grid_x": version.grid_x,
        "grid_y": version.grid_y,
        "elevation_ft": version.elevation_ft,
        "period_count": version.period_count,
        "supersedes": version.supersedes,
        "superseded_by": version.superseded_by,
        "withdrawal_reason": version.withdrawal_reason,
        "withdrawn_at": version.withdrawn_at,
    }


def _version_full(version: ForecastVersion) -> dict:
    payload = _version_header(version)
    payload["periods"] = [_period_dict(period) for period in version.periods]
    return payload


def _cloud_layer_dict(layer: CloudLayer) -> dict:
    return {"amount": layer.amount, "base_ft": layer.base_ft}


def _observation_dict(row: ObservationReport) -> dict:
    return {
        "observation_id": row.observation_id,
        "station_id": row.station_id,
        "observed_at": row.observed_at,
        "local_hour": row.local_hour,
        "temperature_f": row.temperature_f,
        "dewpoint_f": row.dewpoint_f,
        "relative_humidity_pct": row.relative_humidity_pct,
        "wind_speed_mph": row.wind_speed_mph,
        "wind_gust_mph": row.wind_gust_mph,
        "wind_direction_deg": row.wind_direction_deg,
        "text_description": row.text_description,
        "present_weather": list(row.present_weather),
        "precipitation_last_hour_in": row.precipitation_last_hour_in,
        "cloud_layers": [_cloud_layer_dict(layer) for layer in row.cloud_layers],
        "raw_message": row.raw_message,
        "status": row.status,
        "correction_reason": row.correction_reason,
        "superseded_by": row.superseded_by,
        "recorded_at": row.recorded_at,
    }


def _site_dict(site: SiteForecastBinding) -> dict:
    return {
        "site_code": site.site_code,
        "site_name": site.site_name,
        "latitude": site.latitude,
        "longitude": site.longitude,
        "elevation_ft": site.elevation_ft,
        "elevation_m": site.elevation_m,
        "time_zone": site.time_zone,
        "wfo": site.wfo,
        "grid_x": site.grid_x,
        "grid_y": site.grid_y,
        "observation_station_id": site.observation_station_id,
        "bound_at": site.bound_at,
        "updated_at": site.updated_at,
    }


def _station_dict(station: ObservationStation) -> dict:
    return {
        "station_id": station.station_id,
        "name": station.name,
        "elevation_ft": station.elevation_ft,
        "time_zone": station.time_zone,
        "reporting_cadence": station.reporting_cadence,
        "bound_site_codes": list(station.bound_site_codes),
    }


def _fmt_local(value: datetime) -> str:
    return value.astimezone(LOCAL_TZ).isoformat()


def _hour_sequence(start: datetime, end: datetime) -> List[datetime]:
    hours: List[datetime] = []
    cursor = start
    while cursor < end:
        hours.append(cursor)
        cursor = cursor + timedelta(hours=1)
    return hours


def _parse_calendar_date(value: object) -> Optional[date]:
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _compact_utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y%m%dT%H%MZ")


def _is_daytime(local_hour: datetime) -> bool:
    return 6 <= local_hour.astimezone(LOCAL_TZ).hour < 20


# --------------------------------------------------------------------------- models


class SiteForecastBinding(BaseModel):
    site_code: str = Field(description="Shared park site code carried from TrailGuide.")
    site_name: str = Field(description="Display name of the trailhead or campground day-use area.")
    latitude: float = Field(description="Forecast-location latitude in decimal degrees, at most four decimals.")
    longitude: float = Field(description="Forecast-location longitude in decimal degrees, at most four decimals.")
    elevation_ft: int = Field(description="Forecast-location elevation in feet.")
    elevation_m: float = Field(description="Same elevation in metres, derived for provenance.")
    time_zone: str = Field(description="Always America/New_York.")
    wfo: str = Field(description="Forecast office identifier, GSP for this region.")
    grid_x: int = Field(description="Gridpoint x coordinate of the resolved forecast grid.")
    grid_y: int = Field(description="Gridpoint y coordinate of the resolved forecast grid.")
    observation_station_id: str = Field(description="Station whose reports supply this site's observations.")
    bound_at: str = Field(description="ISO instant when the binding was first recorded.")
    updated_at: str = Field(description="ISO instant when the binding was last changed.")


class ForecastPeriod(BaseModel):
    period_start_local: str = Field(description="Start of the hour, America/New_York, inclusive.")
    period_end_local: str = Field(description="End of the hour, exactly one hour later, exclusive.")
    is_daytime: bool = Field(description="True when the local hour falls between 06:00 and 20:00.")
    temperature_f: int = Field(description="Whole degrees Fahrenheit.")
    precipitation_chance_pct: Optional[int] = Field(default=None, description="0-100 or null when unreported.")
    thunder_risk_pct: Optional[int] = Field(default=None, description="0-100 local thunder-risk adaptation or null.")
    wind_speed_mph: int = Field(description="Sustained wind in mph, collapsed to the source range upper bound.")
    wind_gust_mph: Optional[int] = Field(default=None, description="Gust in mph, null when absent.")
    wind_direction: CompassPoint = Field(description="16-point compass direction.")
    condition_code: ConditionCode = Field(description="Local closed condition vocabulary.")
    short_forecast: str = Field(description="Verbatim source wording.")
    relative_humidity_pct: Optional[int] = Field(default=None, description="0-100 or null.")
    dewpoint_f: Optional[float] = Field(default=None, description="Dewpoint in Fahrenheit or null.")


class ForecastVersion(BaseModel):
    forecast_ref: str = Field(description="Opaque citation reference shaped fcst_{site_code}_v{n}.")
    site_code: str = Field(description="Bound site code the version was issued for.")
    version: int = Field(description="Per-site sequence number starting at 1, never reused.")
    status: VersionStatus = Field(description="current, superseded or withdrawn.")
    issued_at: str = Field(description="ISO instant the forecast was generated.")
    grid_updated_at: Optional[str] = Field(default=None, description="Source grid update instant, or null.")
    window_start_local: str = Field(description="First covered local hour, inclusive.")
    window_end_local: str = Field(description="Window end, exclusive.")
    units: str = Field(default="us", description="Always us: Fahrenheit, mph, percent.")
    basis: BasisCode = Field(description="How the hours were derived.")
    wfo: str = Field(description="Grid snapshot: forecast office at issue time.")
    grid_x: int = Field(description="Grid snapshot: gridpoint x at issue time.")
    grid_y: int = Field(description="Grid snapshot: gridpoint y at issue time.")
    elevation_ft: int = Field(description="Grid snapshot: site elevation in feet at issue time.")
    period_count: int = Field(description="Number of hourly periods stored.")
    supersedes: Optional[str] = Field(default=None, description="Reference of the replaced version, or null.")
    superseded_by: Optional[str] = Field(default=None, description="Reference of the replacing version, or null.")
    withdrawal_reason: Optional[WithdrawalReason] = Field(default=None, description="Withdrawal reason code, or null.")
    withdrawn_at: Optional[str] = Field(default=None, description="ISO instant of withdrawal, or null.")
    periods: List[ForecastPeriod] = Field(default_factory=list, description="Ordered hourly periods.")


class CloudLayer(BaseModel):
    amount: str = Field(description="Source layer amount code, e.g. FEW, SCT, BKN, OVC.")
    base_ft: Optional[int] = Field(default=None, description="Layer base in feet, or null.")


class ObservationStation(BaseModel):
    station_id: str = Field(description="Station identifier such as KAVL.")
    name: str = Field(description="Station name.")
    elevation_ft: int = Field(description="Station elevation in feet.")
    time_zone: str = Field(description="America/New_York; the zone used to bucket reports into local hours.")
    reporting_cadence: str = Field(description="Caveat text about the reporting cadence.")
    bound_site_codes: List[str] = Field(default_factory=list, description="Site codes served by this station.")


class ObservationReport(BaseModel):
    observation_id: str = Field(description="Local identifier for this stored row.")
    station_id: str = Field(description="Station that reported.")
    observed_at: str = Field(description="Exact report instant with offset.")
    local_hour: str = Field(description="America/New_York hour bucket of the report instant.")
    temperature_f: Optional[int] = Field(default=None, description="Whole Fahrenheit, or null.")
    dewpoint_f: Optional[float] = Field(default=None, description="Dewpoint Fahrenheit, or null.")
    relative_humidity_pct: Optional[int] = Field(default=None, description="0-100, or null.")
    wind_speed_mph: Optional[int] = Field(default=None, description="Whole mph, or null.")
    wind_gust_mph: Optional[int] = Field(default=None, description="Gust mph, or null when unreported.")
    wind_direction_deg: Optional[int] = Field(default=None, description="0-359, or null.")
    text_description: str = Field(default="", description="Source text description.")
    present_weather: List[str] = Field(default_factory=list, description="Source presentWeather entries.")
    precipitation_last_hour_in: Optional[float] = Field(default=None, description="Inches in the preceding hour, or null.")
    cloud_layers: List[CloudLayer] = Field(default_factory=list, description="Cloud layers with bases in feet.")
    raw_message: str = Field(default="", description="Original METAR text.")
    status: Literal["active", "superseded"] = Field(description="Only active rows supply an hour's value.")
    correction_reason: Optional[CorrectionReason] = Field(default=None, description="Reason for supersession, or null.")
    superseded_by: Optional[str] = Field(default=None, description="Replacement observation id, or null.")
    recorded_at: str = Field(description="ISO instant the row was stored locally.")


# --------------------------------------------------------------------------- fixtures


def _mk_period(
    local_date: str,
    clock: str,
    temperature_f: int,
    precipitation_chance_pct: Optional[int],
    thunder_risk_pct: Optional[int],
    wind_speed_mph: int,
    wind_gust_mph: Optional[int],
    wind_direction: str,
    condition_code: str,
    short_forecast: str,
    relative_humidity_pct: Optional[int],
    dewpoint_f: Optional[float],
) -> ForecastPeriod:
    start = datetime.fromisoformat("%sT%s:00%s" % (local_date, clock, LOCAL_SUFFIX))
    end = start + timedelta(hours=1)
    return ForecastPeriod(
        period_start_local=start.isoformat(),
        period_end_local=end.isoformat(),
        is_daytime=_is_daytime(start),
        temperature_f=temperature_f,
        precipitation_chance_pct=precipitation_chance_pct,
        thunder_risk_pct=thunder_risk_pct,
        wind_speed_mph=wind_speed_mph,
        wind_gust_mph=wind_gust_mph,
        wind_direction=wind_direction,
        condition_code=condition_code,
        short_forecast=short_forecast,
        relative_humidity_pct=relative_humidity_pct,
        dewpoint_f=dewpoint_f,
    )


_SLATE_ROCK_V1_ROWS = [
    ("06:00", 68, 0, None, 6, None, "NW", "MOSTLY_CLEAR", "Sunny", 82, 61.0),
    ("07:00", 70, 0, None, 6, None, "NW", "MOSTLY_CLEAR", "Sunny", 80, 61.0),
    ("08:00", 72, 0, None, 5, None, "NW", "MOSTLY_CLEAR", "Mostly Sunny", 76, 61.5),
    ("09:00", 75, 0, None, 5, None, "NW", "PARTLY_CLOUDY", "Mostly Sunny", 70, 62.0),
    ("10:00", 78, 0, None, 4, None, "NNW", "PARTLY_CLOUDY", "Partly Cloudy", 64, 62.5),
    ("11:00", 80, 0, None, 4, None, "NNW", "PARTLY_CLOUDY", "Partly Cloudy", 60, 62.5),
    ("12:00", 81, 0, None, 5, None, "N", "PARTLY_CLOUDY", "Partly Cloudy", 57, 62.0),
    ("13:00", 82, 0, None, 5, None, "N", "PARTLY_CLOUDY", "Partly Cloudy", 55, 62.0),
]

_TURKEY_CREEK_V1_ROWS = [
    ("06:00", 69, 0, None, 5, None, "NW", "MOSTLY_CLEAR", "Sunny", 84, 62.0),
    ("07:00", 71, 0, None, 5, None, "NW", "MOSTLY_CLEAR", "Sunny", 82, 62.0),
    ("08:00", 73, 0, None, 4, None, "NW", "MOSTLY_CLEAR", "Mostly Sunny", 78, 62.5),
    ("09:00", 76, 0, None, 4, None, "NW", "PARTLY_CLOUDY", "Mostly Sunny", 72, 63.0),
    ("10:00", 79, 0, None, 3, None, "N", "PARTLY_CLOUDY", "Partly Cloudy", 66, 63.5),
    ("11:00", 81, 0, None, 3, None, "N", "PARTLY_CLOUDY", "Partly Cloudy", 62, 63.5),
    ("12:00", 82, 0, None, 4, None, "N", "PARTLY_CLOUDY", "Partly Cloudy", 59, 63.0),
    ("13:00", 83, 0, None, 4, None, "N", "PARTLY_CLOUDY", "Partly Cloudy", 57, 63.0),
]


def _opening_sites() -> Dict[str, SiteForecastBinding]:
    slate = SiteForecastBinding(
        site_code="SLATE_ROCK",
        site_name="Slate Rock Trailhead",
        latitude=35.4362,
        longitude=-82.5419,
        elevation_ft=2300,
        elevation_m=round(2300 / 3.28084, 2),
        time_zone="America/New_York",
        wfo="GSP",
        grid_x=41,
        grid_y=62,
        observation_station_id="KAVL",
        bound_at="2026-07-20T13:00:00+00:00",
        updated_at="2026-07-20T13:00:00+00:00",
    )
    turkey = SiteForecastBinding(
        site_code="TURKEY_CREEK",
        site_name="Turkey Creek Campground day-use area",
        latitude=35.4102,
        longitude=-82.6188,
        elevation_ft=2000,
        elevation_m=round(2000 / 3.28084, 2),
        time_zone="America/New_York",
        wfo="GSP",
        grid_x=38,
        grid_y=58,
        observation_station_id="KAVL",
        bound_at="2026-07-20T13:00:00+00:00",
        updated_at="2026-07-20T13:00:00+00:00",
    )
    return {"SLATE_ROCK": slate, "TURKEY_CREEK": turkey}


def _opening_stations() -> Dict[str, ObservationStation]:
    kavl = ObservationStation(
        station_id="KAVL",
        name="Asheville Regional Airport",
        elevation_ft=2162,
        time_zone="America/New_York",
        reporting_cadence="roughly hourly at :51-:54 past the hour; on-the-hour series is bucketed",
        bound_site_codes=["SLATE_ROCK", "TURKEY_CREEK"],
    )
    return {"KAVL": kavl}


def _opening_forecasts() -> Dict[str, ForecastVersion]:
    versions: Dict[str, ForecastVersion] = {}
    for site_code, rows, elevation_ft, grid_x, grid_y in (
        ("SLATE_ROCK", _SLATE_ROCK_V1_ROWS, 2300, 41, 62),
        ("TURKEY_CREEK", _TURKEY_CREEK_V1_ROWS, 2000, 38, 58),
    ):
        periods = [
            _mk_period("2026-07-25", row[0], row[1], row[2], row[3], row[4], row[5],
                       row[6], row[7], row[8], row[9], row[10])
            for row in rows
        ]
        ref = "fcst_%s_v1" % site_code
        versions[ref] = ForecastVersion(
            forecast_ref=ref,
            site_code=site_code,
            version=1,
            status="current",
            issued_at="2026-07-20T12:41:00+00:00",
            grid_updated_at="2026-07-20T12:19:00+00:00",
            window_start_local="2026-07-25T06:00:00-04:00",
            window_end_local="2026-07-25T14:00:00-04:00",
            units="us",
            basis="SOURCE_HOURLY_PRODUCT",
            wfo="GSP",
            grid_x=grid_x,
            grid_y=grid_y,
            elevation_ft=elevation_ft,
            period_count=len(periods),
            supersedes=None,
            superseded_by=None,
            withdrawal_reason=None,
            withdrawn_at=None,
            periods=periods,
        )
    return versions


_HISTORY_11_TEMPS = [68, 69, 72, 75, 78, 80, 82, 83]
_HISTORY_11_RH = [90, 88, 83, 78, 72, 68, 65, 63]
_HISTORY_11_WIND = [1, 1, 2, 2, 3, 3, 4, 4]
_HISTORY_11_DIR = [160, 160, 170, 180, 190, 190, 200, 200]
_HISTORY_11_TEXT = ["Clear", "Clear", "Mostly Sunny", "Partly Cloudy",
                    "Mostly Cloudy", "Mostly Cloudy", "Partly Cloudy", "Partly Cloudy"]

_HISTORY_18_TEMPS = [68, 70, 73, 77, 80, 84, 85, 86]
_HISTORY_18_RH = [88, 85, 80, 74, 68, 62, 60, 58]
_HISTORY_18_WIND = [2, 2, 3, 3, 4, 4, 5, 5]
_HISTORY_18_DIR = [180, 180, 200, 200, 210, 220, 220, 230]
_HISTORY_18_TEXT = ["Clear", "Clear", "Mostly Sunny", "Partly Cloudy",
                    "Partly Cloudy", "Partly Cloudy", "Partly Cloudy", "Mostly Cloudy"]


def _mk_obs(
    station_id: str,
    local_date: str,
    hour: int,
    temperature_f: int,
    dewpoint_f: float,
    relative_humidity_pct: int,
    wind_speed_mph: int,
    wind_direction_deg: int,
    text_description: str,
    layers: List[CloudLayer],
    recorded_at: str,
) -> ObservationReport:
    bucket = datetime.fromisoformat("%sT%02d:00:00%s" % (local_date, hour, LOCAL_SUFFIX))
    observed = bucket + timedelta(minutes=54)
    raw = "KAVL %02d%02d54Z %03d%02dKT 10SM %s %02d/%02d A3006" % (
        int(local_date[5:7]),
        int(local_date[8:10]),
        wind_direction_deg,
        wind_speed_mph,
        "FEW060" if layers and layers[0].amount == "FEW" else "BKN045",
        temperature_f,
        int(round(dewpoint_f)),
    )
    return ObservationReport(
        observation_id="obs_%s_%s" % (station_id, _compact_utc(observed)),
        station_id=station_id,
        observed_at=observed.isoformat(),
        local_hour=bucket.isoformat(),
        temperature_f=temperature_f,
        dewpoint_f=dewpoint_f,
        relative_humidity_pct=relative_humidity_pct,
        wind_speed_mph=wind_speed_mph,
        wind_gust_mph=None,
        wind_direction_deg=wind_direction_deg,
        text_description=text_description,
        present_weather=[],
        precipitation_last_hour_in=None,
        cloud_layers=layers,
        raw_message=raw,
        status="active",
        correction_reason=None,
        superseded_by=None,
        recorded_at=recorded_at,
    )


def _opening_observations() -> Dict[str, ObservationReport]:
    rows: Dict[str, ObservationReport] = {}
    for local_date, temps, rhs, winds, dirs, texts, recorded_at in (
        ("2026-07-11", _HISTORY_11_TEMPS, _HISTORY_11_RH, _HISTORY_11_WIND,
         _HISTORY_11_DIR, _HISTORY_11_TEXT, "2026-07-12T12:00:00+00:00"),
        ("2026-07-18", _HISTORY_18_TEMPS, _HISTORY_18_RH, _HISTORY_18_WIND,
         _HISTORY_18_DIR, _HISTORY_18_TEXT, "2026-07-19T12:00:00+00:00"),
    ):
        for index, hour in enumerate(range(6, 14)):
            text = texts[index]
            if text == "Mostly Cloudy":
                layers = [CloudLayer(amount="BKN", base_ft=4500)]
            elif text == "Partly Cloudy":
                layers = [CloudLayer(amount="SCT", base_ft=5500)]
            else:
                layers = [CloudLayer(amount="FEW", base_ft=6000)]
            row = _mk_obs(
                "KAVL",
                local_date,
                hour,
                temps[index],
                round(temps[index] - 7.0, 1),
                rhs[index],
                winds[index],
                dirs[index],
                text,
                layers,
                recorded_at,
            )
            rows[row.observation_id] = row
    return rows


# --------------------------------------------------------------------------- state


class SkyWatchState(BaseModel):
    current_time: str = Field(default="2026-07-20T13:00:00+00:00", description="Current instant, ISO-8601.")
    sites: Dict[str, SiteForecastBinding] = Field(default_factory=_opening_sites)
    stations: Dict[str, ObservationStation] = Field(default_factory=_opening_stations)
    forecast_versions: Dict[str, ForecastVersion] = Field(default_factory=_opening_forecasts)
    observations: Dict[str, ObservationReport] = Field(default_factory=_opening_observations)


AUTHORING_POLICY = {
    "seed": ["/sites", "/forecast_versions", "/observations"],
    "advance": ["/observations"],
    "protected": [
        "/sites/*/site_code",
        "/stations",
    ],
    "collections": {
        "/forecast_versions": {"key": "forecast_ref"},
        "/observations": {"key": "observation_id"},
    },
}


def _version_immutable_fields() -> tuple:
    return (
        "forecast_ref",
        "site_code",
        "version",
        "issued_at",
        "grid_updated_at",
        "window_start_local",
        "window_end_local",
        "units",
        "basis",
        "wfo",
        "grid_x",
        "grid_y",
        "elevation_ft",
        "period_count",
        "periods",
        "supersedes",
    )


def _observation_immutable_fields() -> tuple:
    return (
        "observation_id",
        "station_id",
        "observed_at",
        "local_hour",
        "temperature_f",
        "dewpoint_f",
        "relative_humidity_pct",
        "wind_speed_mph",
        "wind_gust_mph",
        "wind_direction_deg",
        "text_description",
        "present_weather",
        "precipitation_last_hour_in",
        "cloud_layers",
        "raw_message",
        "recorded_at",
    )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants a Seed or Advance edit must not break."""
    sites = after.get("sites") or {}
    stations = after.get("stations") or {}
    versions = after.get("forecast_versions") or {}
    observations = after.get("observations") or {}
    now = _parse_instant(after.get("current_time"))

    for code, site in sites.items():
        if code not in SHARED_SITE_CODES:
            raise ValueError(
                "site %r: site_code must be one of %s" % (code, ", ".join(SHARED_SITE_CODES))
            )
        if site.get("site_code") != code:
            raise ValueError(
                "site %r: field site_code must equal the collection key %r" % (code, code)
            )
        station_id = site.get("observation_station_id")
        if station_id not in stations:
            raise ValueError(
                "site %r: field observation_station_id %r is not a stored station; accepted values are %s"
                % (code, station_id, ", ".join(sorted(stations)) or "none")
            )

    current_counts: Dict[str, int] = {}
    previous_max: Dict[str, int] = {}
    for ref, old in (before.get("forecast_versions") or {}).items():
        previous_max[old.get("site_code")] = max(
            previous_max.get(old.get("site_code"), 0), old.get("version") or 0
        )

    for ref, version in versions.items():
        site_code = version.get("site_code")
        if site_code not in sites:
            raise ValueError(
                "forecast version %r: field site_code %r is not a bound site; accepted values are %s"
                % (ref, site_code, ", ".join(sorted(sites)) or "none")
            )
        if version.get("forecast_ref") != ref:
            raise ValueError(
                "forecast version %r: field forecast_ref must equal the collection key" % (ref,)
            )
        periods = version.get("periods") or []
        if version.get("period_count") != len(periods):
            raise ValueError(
                "forecast version %r: field period_count must equal the %d stored periods"
                % (ref, len(periods))
            )
        for link_field in ("supersedes", "superseded_by"):
            link = version.get(link_field)
            if link is not None and link not in versions:
                raise ValueError(
                    "forecast version %r: field %s points at %r which is not a stored version"
                    % (ref, link_field, link)
                )
        if version.get("status") == "current":
            current_counts[site_code] = current_counts.get(site_code, 0) + 1
        if version.get("status") == "withdrawn" and not version.get("withdrawal_reason"):
            raise ValueError(
                "forecast version %r: field withdrawal_reason is required when status is withdrawn; "
                "accepted values are %s" % (ref, ", ".join(WITHDRAWAL_REASONS))
            )
    for site_code, count in current_counts.items():
        if count > 1:
            raise ValueError(
                "site %r: field status has %d current forecast versions; exactly one current version is allowed"
                % (site_code, count)
            )

    for ref, version in versions.items():
        old = (before.get("forecast_versions") or {}).get(ref)
        if old is None:
            floor = previous_max.get(version.get("site_code"), 0)
            if (version.get("version") or 0) <= floor:
                raise ValueError(
                    "forecast version %r: field version %r must be greater than the existing maximum %d for site %r"
                    % (ref, version.get("version"), floor, version.get("site_code"))
                )
            continue
        for field in _version_immutable_fields():
            if old.get(field) != version.get(field):
                raise ValueError(
                    "forecast version %r: field %s is immutable once published; publish a new numbered version"
                    % (ref, field)
                )
        if old.get("status") == "withdrawn" and version.get("status") != "withdrawn":
            raise ValueError(
                "forecast version %r: field status withdrawn is terminal; publish a new numbered version"
                % (ref,)
            )
        if old.get("status") == "superseded" and version.get("status") != "superseded":
            raise ValueError(
                "forecast version %r: field status %r is invalid; superseded is terminal and cannot become %r"
                " — publish a new numbered version"
                % (ref, version.get("status"), version.get("status"))
            )

    active_seen: Dict[tuple, str] = {}
    for oid, row in observations.items():
        if row.get("observation_id") != oid:
            raise ValueError(
                "observation %r: field observation_id must equal the collection key" % (oid,)
            )
        if row.get("station_id") not in stations:
            raise ValueError(
                "observation %r: field station_id %r is not a stored station; accepted values are %s"
                % (oid, row.get("station_id"), ", ".join(sorted(stations)) or "none")
            )
        observed = _parse_instant(row.get("observed_at"))
        if observed is None:
            raise ValueError(
                "observation %r: field observed_at must be an ISO-8601 instant with an offset" % (oid,)
            )
        if now is not None and observed > now:
            raise ValueError(
                "observation %r: field observed_at %s is later than current_time %s"
                % (oid, row.get("observed_at"), after.get("current_time"))
            )
        expected_hour = _fmt_local(observed.astimezone(LOCAL_TZ).replace(minute=0, second=0, microsecond=0))
        if row.get("local_hour") != expected_hour:
            raise ValueError(
                "observation %r: field local_hour must be %s, the floored America/New_York hour of observed_at"
                % (oid, expected_hour)
            )
        if row.get("status") == "active":
            key = (row.get("station_id"), observed.astimezone(timezone.utc))
            if key in active_seen:
                raise ValueError(
                    "observation %r: field observed_at duplicates active report %r for station %r at the same instant"
                    % (oid, active_seen[key], row.get("station_id"))
                )
            active_seen[key] = oid

    for oid, old in (before.get("observations") or {}).items():
        row = observations.get(oid)
        if row is None:
            raise ValueError("observation %r: rows cannot be deleted from the archive" % (oid,))
        for field in _observation_immutable_fields():
            if old.get(field) != row.get(field):
                raise ValueError(
                    "observation %r: field %s is immutable; append a replacement with correct_observation"
                    % (oid, field)
                )
        if old.get("status") == "superseded" and row.get("status") == "active":
            raise ValueError(
                "observation %r: field status cannot return to active; append a replacement instead" % (oid,)
            )


# --------------------------------------------------------------------------- environment


class SkyWatch:
    """The regional weather service duty meteorologist's desk for the Blue Ridge foothills."""

    def __init__(self, config: dict) -> None:
        self.config = SkyWatchState(**config)

    # ------------------------------------------------------------- internals

    def _now(self) -> datetime:
        now = _parse_instant(self.config.current_time)
        if now is None:
            raise _Refusal(
                "INVALID_STATE",
                "current_time is not an ISO-8601 instant",
                "current_time",
                500,
            )
        return now

    def _commit(self, candidate: SkyWatchState) -> None:
        self.config = SkyWatchState(**candidate.model_dump())

    def _bound_site(self, site_code):
        if not isinstance(site_code, str) or not site_code.strip():
            raise _Refusal(
                "SITE_NOT_BOUND",
                "site_code must be a non-empty string; bound codes are %s"
                % ", ".join(sorted(self.config.sites)),
                "site_code",
                404,
            )
        site = self.config.sites.get(site_code)
        if site is None:
            raise _Refusal(
                "SITE_NOT_BOUND",
                "site_code %s is not bound in SkyWatch; bound codes are %s"
                % (site_code, ", ".join(sorted(self.config.sites))),
                "site_code",
                404,
            )
        return site

    def _versions_sorted(self, site_code: str) -> List[ForecastVersion]:
        rows = [v for v in self.config.forecast_versions.values() if v.site_code == site_code]
        rows.sort(key=lambda v: v.version)
        return rows

    def _current_version(self, site_code: str) -> Optional[ForecastVersion]:
        for version in self._versions_sorted(site_code):
            if version.status == "current":
                return version
        return None

    def _active_reports(self, station_id: str) -> List[ObservationReport]:
        rows = [
            row
            for row in self.config.observations.values()
            if row.station_id == station_id and row.status == "active"
        ]
        rows.sort(key=lambda row: (_parse_instant(row.observed_at), row.observation_id))
        return rows

    def _hour_index(self, station_id: str) -> Dict[str, ObservationReport]:
        index: Dict[str, ObservationReport] = {}
        for row in self._active_reports(station_id):
            index[row.local_hour] = row
        return index

    def _report_instants_for_hour(self, station_id: str, local_hour: str) -> List[ObservationReport]:
        return [
            row
            for row in self.config.observations.values()
            if row.station_id == station_id and row.local_hour == local_hour
        ]

    def _current_head(self, site_code: str) -> Optional[dict]:
        current = self._current_version(site_code)
        if current is None:
            return None
        return {
            "forecast_ref": current.forecast_ref,
            "version": current.version,
            "issued_at": current.issued_at,
            "window_start_local": current.window_start_local,
            "window_end_local": current.window_end_local,
        }

    def _build_period(self, hour, raw, index):
        where = "periods[%d]" % index
        if not isinstance(raw, dict):
            raise _Refusal(
                "INVALID_PERIOD",
                "%s must be an object with the hourly forecast fields" % where,
                "periods",
                400,
            )

        def required_int(key: str, minimum: Optional[int]) -> int:
            if key not in raw or not _is_int(raw[key]):
                raise _Refusal(
                    "INVALID_PERIOD",
                    "%s.%s must be an integer%s" % (where, key, " >= %d" % minimum if minimum is not None else ""),
                    "periods",
                    400,
                )
            value = raw[key]
            if minimum is not None and value < minimum:
                raise _Refusal(
                    "INVALID_PERIOD",
                    "%s.%s must be an integer >= %d" % (where, key, minimum),
                    "periods",
                    400,
                )
            return value

        def optional_pct(key: str) -> Optional[int]:
            value = raw.get(key)
            if value is None:
                return None
            if not _is_int(value) or value < 0 or value > 100:
                raise _Refusal(
                    "INVALID_PERIOD",
                    "%s.%s must be an integer 0-100 or null" % (where, key),
                    "periods",
                    400,
                )
            return value

        temperature_f = required_int("temperature_f", None)
        wind_speed_mph = required_int("wind_speed_mph", 0)
        gust_raw = raw.get("wind_gust_mph")
        if gust_raw is None:
            wind_gust_mph = None
        elif not _is_int(gust_raw):
            raise _Refusal(
                "INVALID_PERIOD",
                "%s.wind_gust_mph must be an integer or null" % where,
                "periods",
                400,
            )
        else:
            wind_gust_mph = gust_raw
        if wind_gust_mph is not None and wind_gust_mph < wind_speed_mph:
            raise _Refusal(
                "INVALID_PERIOD",
                "%s.wind_gust_mph %d must be >= wind_speed_mph %d" % (where, wind_gust_mph, wind_speed_mph),
                "periods",
                400,
            )
        wind_direction = raw.get("wind_direction")
        if wind_direction not in COMPASS_POINTS:
            raise _Refusal(
                "INVALID_PERIOD",
                "%s.wind_direction must be one of %s" % (where, ", ".join(COMPASS_POINTS)),
                "periods",
                400,
            )
        condition_code = raw.get("condition_code")
        if condition_code not in CONDITION_CODES:
            raise _Refusal(
                "INVALID_PERIOD",
                "%s.condition_code must be one of %s" % (where, ", ".join(CONDITION_CODES)),
                "periods",
                400,
            )
        short_forecast = raw.get("short_forecast")
        if not isinstance(short_forecast, str):
            raise _Refusal(
                "INVALID_PERIOD",
                "%s.short_forecast must be the source wording as a string" % where,
                "periods",
                400,
            )
        dewpoint_raw = raw.get("dewpoint_f")
        if dewpoint_raw is None:
            dewpoint_f = None
        elif _is_number(dewpoint_raw):
            dewpoint_f = float(dewpoint_raw)
        else:
            raise _Refusal(
                "INVALID_PERIOD",
                "%s.dewpoint_f must be a finite number or null" % where,
                "periods",
                400,
            )
        return ForecastPeriod(
            period_start_local=_fmt_local(hour),
            period_end_local=_fmt_local(hour + timedelta(hours=1)),
            is_daytime=_is_daytime(hour),
            temperature_f=temperature_f,
            precipitation_chance_pct=optional_pct("precipitation_chance_pct"),
            thunder_risk_pct=optional_pct("thunder_risk_pct"),
            wind_speed_mph=wind_speed_mph,
            wind_gust_mph=wind_gust_mph,
            wind_direction=wind_direction,
            condition_code=condition_code,
            short_forecast=short_forecast,
            relative_humidity_pct=optional_pct("relative_humidity_pct"),
            dewpoint_f=dewpoint_f,
        )

    def _narrow_window(
        self,
        version: ForecastVersion,
        window_start_local: Optional[str],
        window_end_local: Optional[str],
    ) -> dict:
        version_start = _parse_local_hour(version.window_start_local)
        version_end = _parse_local_hour(version.window_end_local)
        if window_start_local is None and window_end_local is None:
            return {
                "periods": [_period_dict(period) for period in version.periods],
                "uncovered_hours": [],
            }
        start = _parse_local_hour(window_start_local)
        end = _parse_local_hour(window_end_local)
        if start is None or end is None:
            raise _Refusal(
                "WINDOW_NOT_WHOLE_HOURS",
                "window_start_local and window_end_local must both be whole America/New_York hours with "
                "the -04:00 offset, e.g. 2026-07-25T06:00:00-04:00",
                "window_start_local" if start is None else "window_end_local",
                400,
            )
        if end <= start:
            raise _Refusal(
                "WINDOW_NOT_WHOLE_HOURS",
                "window_end_local must be after window_start_local",
                "window_end_local",
                400,
            )
        wanted = _hour_sequence(start, end)
        covered_starts = set(period.period_start_local for period in version.periods)
        periods: List[dict] = []
        uncovered: List[dict] = []
        for hour in wanted:
            label = _fmt_local(hour)
            if label in covered_starts:
                periods.append(_period_dict(self._period_at(version, label)))
            elif hour < version_start:
                uncovered.append({"local_hour": label, "reason": "BEFORE_VERSION_WINDOW"})
            elif hour >= version_end:
                uncovered.append({"local_hour": label, "reason": "AFTER_VERSION_WINDOW"})
            else:
                uncovered.append({"local_hour": label, "reason": "BEFORE_VERSION_WINDOW"})
        return {"periods": periods, "uncovered_hours": uncovered}

    @staticmethod
    def _period_at(version: ForecastVersion, label: str) -> ForecastPeriod:
        for period in version.periods:
            if period.period_start_local == label:
                return period
        raise _Refusal(
            "PERIOD_NOT_FOUND",
            "forecast %s has no period starting %s" % (version.forecast_ref, label),
            "forecast_ref",
            404,
        )

    def _refusal(self, error: _Refusal) -> dict:
        return error.payload()

    # ------------------------------------------------------------- discovery

    @tool
    def list_sites(self, site_code: Optional[str] = None) -> dict:
        """Lists the shared park site codes SkyWatch is bound to, with each site's forecast grid, observation station and current forecast head.

        Args:
            site_code: Optional shared park site code to filter on: SLATE_ROCK or TURKEY_CREEK. Omit to list all bound sites.

        Returns:
            Dict with a sites array (each: site_code, site_name, latitude, longitude, elevation_ft, time_zone, wfo, grid_x, grid_y, observation_station_id, current_forecast head or null) and count. Never returns hourly periods; an unbound code yields an empty sites array.
        """
        try:
            if site_code is not None:
                if not isinstance(site_code, str) or site_code not in SHARED_SITE_CODES:
                    raise _Refusal(
                        "INVALID_SITE_CODE",
                        "site_code must be one of %s" % ", ".join(SHARED_SITE_CODES),
                        "site_code",
                        400,
                    )
                codes = [site_code] if site_code in self.config.sites else []
            else:
                codes = sorted(self.config.sites)
            sites: List[dict] = []
            for code in codes:
                site = self.config.sites[code]
                payload = _site_dict(site)
                payload["current_forecast"] = self._current_head(code)
                sites.append(payload)
            return {"sites": sites, "count": len(sites)}
        except _Refusal as error:
            return self._refusal(error)

    @tool
    def bind_site(
        self,
        site_code: str,
        site_name: str,
        latitude: float,
        longitude: float,
        elevation_ft: int,
        wfo: str,
        grid_x: int,
        grid_y: int,
        observation_station_id: str,
    ) -> dict:
        """Records or corrects the forecast grid and observation station a TrailGuide-issued site code resolves to.

        Args:
            site_code: Shared park site code to bind: SLATE_ROCK or TURKEY_CREEK.
            site_name: Display name of the trailhead or campground day-use area.
            latitude: Forecast-location latitude in decimal degrees, at most four decimal places.
            longitude: Forecast-location longitude in decimal degrees, at most four decimal places.
            elevation_ft: Forecast-location elevation in feet, a positive integer; metres are derived.
            wfo: Forecast office identifier, GSP for the Blue Ridge foothills.
            grid_x: Gridpoint x coordinate of the forecast grid.
            grid_y: Gridpoint y coordinate of the forecast grid.
            observation_station_id: Seeded station supplying this site's observations, e.g. KAVL.

        Returns:
            The stored binding with bound_at, updated_at and current_forecast (null after a successful bind). Refused with SITE_HAS_CURRENT_FORECAST while the site still holds a current version, so withdraw or supersede it first.
        """
        try:
            if not isinstance(site_code, str) or site_code not in SHARED_SITE_CODES:
                raise _Refusal(
                    "SITE_CODE_NOT_SHARED",
                    "site_code must be one of %s; SkyWatch does not mint site codes"
                    % ", ".join(SHARED_SITE_CODES),
                    "site_code",
                    400,
                )
            if not isinstance(site_name, str) or not site_name.strip():
                raise _Refusal(
                    "INVALID_SITE_NAME",
                    "site_name must be a non-empty display name",
                    "site_name",
                    400,
                )
            for field_name, value, limit in (
                ("latitude", latitude, 90.0),
                ("longitude", longitude, 180.0),
            ):
                if not _is_number(value):
                    raise _Refusal(
                        "INVALID_COORDINATE",
                        "%s must be a finite number of decimal degrees" % field_name,
                        field_name,
                        400,
                    )
                if abs(float(value)) > limit:
                    raise _Refusal(
                        "INVALID_COORDINATE",
                        "%s must be between -%s and %s" % (field_name, limit, limit),
                        field_name,
                        400,
                    )
                try:
                    exponent = Decimal(str(value)).as_tuple().exponent
                except (InvalidOperation, ValueError):
                    exponent = None
                if not isinstance(exponent, int) or exponent < -4:
                    raise _Refusal(
                        "INVALID_COORDINATE",
                        "%s accepts at most four decimal places; %r has more" % (field_name, value),
                        field_name,
                        400,
                    )
            if not _is_int(elevation_ft) or elevation_ft <= 0:
                raise _Refusal(
                    "INVALID_ELEVATION",
                    "elevation_ft must be a positive integer number of feet",
                    "elevation_ft",
                    400,
                )
            if not isinstance(wfo, str) or not wfo.strip():
                raise _Refusal(
                    "INVALID_WFO",
                    "wfo must be a non-empty forecast office identifier such as GSP",
                    "wfo",
                    400,
                )
            for field_name, value in (("grid_x", grid_x), ("grid_y", grid_y)):
                if not _is_int(value):
                    raise _Refusal(
                        "INVALID_GRID",
                        "%s must be an integer grid coordinate" % field_name,
                        field_name,
                        400,
                    )
            if not isinstance(observation_station_id, str) or observation_station_id not in self.config.stations:
                raise _Refusal(
                    "STATION_UNKNOWN",
                    "observation_station_id %r is not a registered station; registered stations are %s"
                    % (observation_station_id, ", ".join(sorted(self.config.stations))),
                    "observation_station_id",
                    404,
                )
            existing = self.config.sites.get(site_code)
            current = self._current_version(site_code)
            if existing is not None and current is not None:
                raise _Refusal(
                    "SITE_HAS_CURRENT_FORECAST",
                    "%s has current forecast %s; withdraw it before re-binding the site"
                    % (site_code, current.forecast_ref),
                    "site_code",
                    409,
                )
            now = self._now()
            stamp = self.config.current_time
            bound_at = existing.bound_at if existing is not None else stamp
            binding = SiteForecastBinding(
                site_code=site_code,
                site_name=site_name,
                latitude=float(latitude),
                longitude=float(longitude),
                elevation_ft=elevation_ft,
                elevation_m=round(elevation_ft / 3.28084, 2),
                time_zone="America/New_York",
                wfo=wfo,
                grid_x=grid_x,
                grid_y=grid_y,
                observation_station_id=observation_station_id,
                bound_at=bound_at,
                updated_at=stamp,
            )
            candidate = self.config.model_copy(deep=True)
            candidate.sites[site_code] = binding
            self._commit(candidate)
            payload = _site_dict(self.config.sites[site_code])
            payload["current_forecast"] = self._current_head(site_code)
            return payload
        except _Refusal as error:
            return self._refusal(error)

    # ------------------------------------------------------------- forecast writes

    @tool
    def publish_forecast(
        self,
        site_code: str,
        issued_at: str,
        window_start_local: str,
        window_end_local: str,
        periods: List[Dict[str, Union[str, int, float, bool, None]]],
        basis: Optional[str] = None,
        grid_updated_at: Optional[str] = None,
    ) -> dict:
        """Freezes one numbered hourly forecast version for a site and local hour window and supersedes the site's previous current version.

        Args:
            site_code: Bound site code to forecast: SLATE_ROCK or TURKEY_CREEK.
            issued_at: ISO-8601 instant the forecast was generated, e.g. 2026-07-20T12:41:00+00:00; not later than current_time.
            window_start_local: First covered local hour, inclusive, with the -04:00 offset, e.g. 2026-07-25T06:00:00-04:00.
            window_end_local: Exclusive end of the window, a whole local hour after the start, e.g. 2026-07-25T14:00:00-04:00.
            periods: One object per hour in chronological order: temperature_f int, precipitation_chance_pct int|null, thunder_risk_pct int|null, wind_speed_mph int >= 0, wind_gust_mph int|null, wind_direction 16-point compass, condition_code local code, short_forecast verbatim string, relative_humidity_pct int|null, dewpoint_f number|null.
            basis: Provenance: SOURCE_HOURLY_PRODUCT (default) or METEOROLOGIST_AMENDMENT.
            grid_updated_at: Optional ISO-8601 instant of the underlying grid update; stored as null when omitted.

        Returns:
            The stored version header (forecast_ref shaped fcst_{site}_v{n}, version, status, window, grid snapshot, supersedes) plus every stored period. Hours already begun, hours beyond current_time + 156 h and period-count mismatches are refused and change nothing.
        """
        try:
            site = self._bound_site(site_code)
            now = self._now()
            issued = _parse_instant(issued_at)
            if issued is None:
                raise _Refusal(
                    "INVALID_ISSUED_AT",
                    "issued_at must be an ISO-8601 instant with an offset, e.g. 2026-07-20T12:41:00+00:00",
                    "issued_at",
                    400,
                )
            if issued > now:
                raise _Refusal(
                    "ISSUED_AT_IN_FUTURE",
                    "issued_at %s is later than current_time %s" % (issued_at, self.config.current_time),
                    "issued_at",
                    400,
                )
            if grid_updated_at is not None:
                if _parse_instant(grid_updated_at) is None:
                    raise _Refusal(
                        "INVALID_GRID_UPDATED_AT",
                        "grid_updated_at must be an ISO-8601 instant with an offset, or omitted",
                        "grid_updated_at",
                        400,
                    )
            chosen_basis = "SOURCE_HOURLY_PRODUCT" if basis is None else basis
            if chosen_basis not in BASIS_CODES:
                raise _Refusal(
                    "INVALID_BASIS",
                    "basis must be one of %s" % ", ".join(BASIS_CODES),
                    "basis",
                    400,
                )
            start = _parse_local_hour(window_start_local)
            end = _parse_local_hour(window_end_local)
            if start is None or end is None:
                raise _Refusal(
                    "WINDOW_NOT_WHOLE_HOURS",
                    "window_start_local and window_end_local must be whole America/New_York hours with the "
                    "-04:00 offset, e.g. 2026-07-25T06:00:00-04:00",
                    "window_start_local" if start is None else "window_end_local",
                    400,
                )
            if end <= start:
                raise _Refusal(
                    "WINDOW_NOT_WHOLE_HOURS",
                    "window_end_local must be a whole local hour after window_start_local",
                    "window_end_local",
                    400,
                )
            hours = _hour_sequence(start, end)
            began = [hour for hour in hours if hour <= now]
            if began:
                raise _Refusal(
                    "WINDOW_IN_PAST",
                    "hours %s have already begun at current_time %s"
                    % (", ".join(_fmt_local(hour) for hour in began), self.config.current_time),
                    "window_start_local",
                    400,
                )
            horizon = now + timedelta(hours=FORECAST_HORIZON_HOURS)
            beyond = [hour for hour in hours if hour > horizon]
            if beyond:
                raise _Refusal(
                    "WINDOW_BEYOND_HORIZON",
                    "hours %s start later than current_time + %d hours"
                    % (", ".join(_fmt_local(hour) for hour in beyond), FORECAST_HORIZON_HOURS),
                    "window_end_local",
                    400,
                )
            if not isinstance(periods, list):
                raise _Refusal(
                    "PERIOD_COUNT_MISMATCH",
                    "periods must be an array with one object per hour; the window covers %d hours" % len(hours),
                    "periods",
                    400,
                )
            if len(periods) != len(hours):
                raise _Refusal(
                    "PERIOD_COUNT_MISMATCH",
                    "periods has %d entries but the window covers %d hours" % (len(periods), len(hours)),
                    "periods",
                    400,
                )
            built = [self._build_period(hour, raw, index) for index, (hour, raw) in enumerate(zip(hours, periods))]
            previous = self._current_version(site_code)
            if previous is not None and previous.issued_at == issued_at \
                    and previous.window_start_local == _fmt_local(start) \
                    and previous.window_end_local == _fmt_local(end):
                raise _Refusal(
                    "DUPLICATE_VERSION",
                    "%s already holds the identical window issued at %s; publish a later issue instant for a revision"
                    % (previous.forecast_ref, issued_at),
                    "issued_at",
                    409,
                )
            next_number = 0
            for version in self.config.forecast_versions.values():
                if version.site_code == site_code:
                    next_number = max(next_number, version.version)
            next_number += 1
            ref = "fcst_%s_v%d" % (site_code, next_number)
            while ref in self.config.forecast_versions:
                next_number += 1
                ref = "fcst_%s_v%d" % (site_code, next_number)
            candidate = self.config.model_copy(deep=True)
            if previous is not None:
                stored_previous = candidate.forecast_versions[previous.forecast_ref]
                stored_previous.status = "superseded"
                stored_previous.superseded_by = ref
            version = ForecastVersion(
                forecast_ref=ref,
                site_code=site_code,
                version=next_number,
                status="current",
                issued_at=issued_at,
                grid_updated_at=grid_updated_at,
                window_start_local=_fmt_local(start),
                window_end_local=_fmt_local(end),
                units="us",
                basis=chosen_basis,
                wfo=site.wfo,
                grid_x=site.grid_x,
                grid_y=site.grid_y,
                elevation_ft=site.elevation_ft,
                period_count=len(built),
                supersedes=previous.forecast_ref if previous is not None else None,
                superseded_by=None,
                withdrawal_reason=None,
                withdrawn_at=None,
                periods=built,
            )
            candidate.forecast_versions[ref] = version
            SkyWatchState(**candidate.model_dump())
            self._commit(candidate)
            return _version_full(self.config.forecast_versions[ref])
        except _Refusal as error:
            return self._refusal(error)

    @tool
    def withdraw_forecast_version(self, forecast_ref: str, reason: str) -> dict:
        """Withdraws a site's current forecast version so it can never be read as the current forecast again, without resurrecting an older version.

        Args:
            forecast_ref: Reference of the current version to withdraw, shaped fcst_{site_code}_v{n}.
            reason: Withdrawal reason code: ISSUED_IN_ERROR, WRONG_SITE, WRONG_WINDOW or SOURCE_CORRECTION.

        Returns:
            The withdrawn version header with status withdrawn, withdrawal_reason, withdrawn_at (current_time), superseded_by null and site_has_current_forecast. A superseded version is refused with FORECAST_NOT_CURRENT and an already withdrawn one with FORECAST_ALREADY_WITHDRAWN; both stay readable through get_forecast_version.
        """
        try:
            if not isinstance(forecast_ref, str) or not forecast_ref.strip():
                raise _Refusal(
                    "FORECAST_NOT_FOUND",
                    "forecast_ref must be a non-empty reference shaped fcst_{site_code}_v{n}",
                    "forecast_ref",
                    404,
                )
            version = self.config.forecast_versions.get(forecast_ref)
            if version is None:
                raise _Refusal(
                    "FORECAST_NOT_FOUND",
                    "no forecast version with reference %s" % forecast_ref,
                    "forecast_ref",
                    404,
                )
            if reason not in WITHDRAWAL_REASONS:
                raise _Refusal(
                    "INVALID_WITHDRAWAL_REASON",
                    "reason must be one of %s" % ", ".join(WITHDRAWAL_REASONS),
                    "reason",
                    400,
                )
            if version.status == "withdrawn":
                raise _Refusal(
                    "FORECAST_ALREADY_WITHDRAWN",
                    "%s is already withdrawn" % forecast_ref,
                    "forecast_ref",
                    409,
                )
            if version.status != "current":
                raise _Refusal(
                    "FORECAST_NOT_CURRENT",
                    "%s is %s; only the current version can be withdrawn"
                    % (forecast_ref, version.status),
                    "forecast_ref",
                    409,
                )
            candidate = self.config.model_copy(deep=True)
            stored = candidate.forecast_versions[forecast_ref]
            stored.status = "withdrawn"
            stored.withdrawal_reason = reason
            stored.withdrawn_at = self.config.current_time
            SkyWatchState(**candidate.model_dump())
            self._commit(candidate)
            stored = self.config.forecast_versions[forecast_ref]
            head = self._current_version(stored.site_code)
            return {
                "forecast_ref": stored.forecast_ref,
                "site_code": stored.site_code,
                "version": stored.version,
                "status": stored.status,
                "withdrawal_reason": stored.withdrawal_reason,
                "withdrawn_at": stored.withdrawn_at,
                "superseded_by": stored.superseded_by,
                "site_has_current_forecast": head is not None,
            }
        except _Refusal as error:
            return self._refusal(error)

    # ------------------------------------------------------------- forecast reads

    @tool
    def get_forecast_version(
        self,
        forecast_ref: str,
        window_start_local: Optional[str] = None,
        window_end_local: Optional[str] = None,
    ) -> dict:
        """Reads one frozen forecast version by reference, with its status and periods exactly as published, so a citation survives later supersession or withdrawal.

        Args:
            forecast_ref: Reference returned by publish_forecast, shaped fcst_{site_code}_v{n}.
            window_start_local: Optional first whole local hour to return with the -04:00 offset; omit with window_end_local to return the whole stored window.
            window_end_local: Optional exclusive whole local hour; must be after window_start_local.

        Returns:
            The version header (status, supersedes, superseded_by, withdrawal_reason, withdrawn_at, grid snapshot), its periods, and uncovered_hours naming requested hours outside the stored window with reason BEFORE_VERSION_WINDOW or AFTER_VERSION_WINDOW.
        """
        try:
            if not isinstance(forecast_ref, str) or not forecast_ref.strip():
                raise _Refusal(
                    "FORECAST_NOT_FOUND",
                    "forecast_ref must be a non-empty reference shaped fcst_{site_code}_v{n}",
                    "forecast_ref",
                    404,
                )
            version = self.config.forecast_versions.get(forecast_ref)
            if version is None:
                raise _Refusal(
                    "FORECAST_NOT_FOUND",
                    "no forecast version with reference %s" % forecast_ref,
                    "forecast_ref",
                    404,
                )
            narrowed = self._narrow_window(version, window_start_local, window_end_local)
            payload = _version_header(version)
            payload["periods"] = narrowed["periods"]
            payload["uncovered_hours"] = narrowed["uncovered_hours"]
            return payload
        except _Refusal as error:
            return self._refusal(error)

    @tool
    def list_forecast_versions(self, site_code: str, status: Optional[str] = None) -> dict:
        """Lists every forecast version for a bound site newest first, including superseded and withdrawn versions, as headers without periods.

        Args:
            site_code: Bound site code whose versions to list: SLATE_ROCK or TURKEY_CREEK.
            status: Optional filter: current, superseded or withdrawn. Omit for all versions.

        Returns:
            Dict with site_code, a versions array ordered by version descending (forecast_ref, version, status, issued_at, window, supersedes, superseded_by, withdrawal_reason, withdrawn_at) and count.
        """
        try:
            self._bound_site(site_code)
            if status is not None and status not in VERSION_STATUSES:
                raise _Refusal(
                    "INVALID_STATUS",
                    "status must be one of %s" % ", ".join(VERSION_STATUSES),
                    "status",
                    400,
                )
            rows = [
                version
                for version in self._versions_sorted(site_code)
                if status is None or version.status == status
            ]
            rows.reverse()
            return {
                "site_code": site_code,
                "versions": [_version_header(version) for version in rows],
                "count": len(rows),
            }
        except _Refusal as error:
            return self._refusal(error)

    @tool
    def get_current_forecast(
        self,
        site_code: str,
        window_start_local: Optional[str] = None,
        window_end_local: Optional[str] = None,
    ) -> dict:
        """Resolves a site's single current forecast version and returns its hourly rows for a requested local window with an explicit coverage statement.

        Args:
            site_code: Bound site code: SLATE_ROCK or TURKEY_CREEK.
            window_start_local: Optional first whole local hour with the -04:00 offset, e.g. 2026-07-25T06:00:00-04:00; defaults to the current version's window start.
            window_end_local: Optional exclusive whole local hour; defaults to the current version's window end.

        Returns:
            Dict naming the current forecast_ref, version, issued_at, stored window, observation_station_id, the periods intersecting the request and coverage with covered_hours plus uncovered_hours carrying BEFORE_VERSION_WINDOW or AFTER_VERSION_WINDOW. Refused with NO_CURRENT_FORECAST when the head was withdrawn; never falls back to a superseded version.
        """
        try:
            site = self._bound_site(site_code)
            current = self._current_version(site_code)
            if current is None:
                raise _Refusal(
                    "NO_CURRENT_FORECAST",
                    "%s has no current forecast version; the previous head was withdrawn or none was published. "
                    "Publish a new version or list versions for history." % site_code,
                    "site_code",
                    409,
                )
            narrowed = self._narrow_window(current, window_start_local, window_end_local)
            covered = [period["period_start_local"] for period in narrowed["periods"]]
            return {
                "site_code": site_code,
                "observation_station_id": site.observation_station_id,
                "forecast_ref": current.forecast_ref,
                "version": current.version,
                "status": current.status,
                "issued_at": current.issued_at,
                "window_start_local": current.window_start_local,
                "window_end_local": current.window_end_local,
                "units": current.units,
                "periods": narrowed["periods"],
                "coverage": {
                    "covered_hours": covered,
                    "uncovered_hours": narrowed["uncovered_hours"],
                },
            }
        except _Refusal as error:
            return self._refusal(error)

    # ------------------------------------------------------------- observation helpers

    def _hour_rows(
        self,
        station_id: str,
        hours: List[datetime],
        now: datetime,
    ) -> dict:
        index = self._hour_index(station_id)
        rows: List[dict] = []
        missing: List[dict] = []
        future: List[str] = []
        for hour in hours:
            label = _fmt_local(hour)
            if hour + timedelta(hours=1) > now:
                future.append(label)
                continue
            row = index.get(label)
            if row is not None:
                rows.append(
                    {
                        "local_hour": label,
                        "observation_id": row.observation_id,
                        "observed_at": row.observed_at,
                        "temperature_f": row.temperature_f,
                        "dewpoint_f": row.dewpoint_f,
                        "relative_humidity_pct": row.relative_humidity_pct,
                        "wind_speed_mph": row.wind_speed_mph,
                        "wind_gust_mph": row.wind_gust_mph,
                        "wind_direction_deg": row.wind_direction_deg,
                        "text_description": row.text_description,
                        "present_weather": list(row.present_weather),
                        "precipitation_last_hour_in": row.precipitation_last_hour_in,
                    }
                )
                continue
            stored = self._report_instants_for_hour(station_id, label)
            missing.append(
                {
                    "local_hour": label,
                    "reason": "CORRECTED_AWAY" if stored else "NO_REPORT",
                }
            )
        return {"hours": rows, "missing_hours": missing, "not_yet_elapsed_hours": future}

    @staticmethod
    def _summarize(rows: List[dict], missing: List[dict]) -> dict:
        temps = [row["temperature_f"] for row in rows if row.get("temperature_f") is not None]
        winds = [row["wind_speed_mph"] for row in rows if row.get("wind_speed_mph") is not None]
        gusts = [row["wind_gust_mph"] for row in rows if row.get("wind_gust_mph") is not None]
        precip = False
        thunder = False
        for row in rows:
            amount = row.get("precipitation_last_hour_in")
            if amount is not None and amount > 0:
                precip = True
            for token in row.get("present_weather") or []:
                lowered = token.lower()
                if "thunder" in lowered:
                    thunder = True
                    precip = True
                elif any(word in lowered for word in WET_TOKENS):
                    precip = True
        end_row = rows[-1] if rows else None
        return {
            "temperature_f_at_window_end": end_row["temperature_f"] if end_row else None,
            "window_end_hour": end_row["local_hour"] if end_row else None,
            "min_temperature_f": min(temps) if temps else None,
            "max_temperature_f": max(temps) if temps else None,
            "max_wind_speed_mph": max(winds) if winds else None,
            "max_wind_gust_mph": max(gusts) if gusts else None,
            "precipitation_observed": precip,
            "thunder_observed": thunder,
            "hours_covered": len(rows),
            "hours_missing": len(missing),
        }

    def _validate_measured(
        self,
        temperature_f,
        dewpoint_f,
        relative_humidity_pct,
        wind_speed_mph,
        wind_gust_mph,
        wind_direction_deg,
        precipitation_last_hour_in,
    ):
        values: dict = {}
        if temperature_f is not None:
            if not _is_int(temperature_f):
                raise _Refusal(
                    "INVALID_OBSERVATION",
                    "temperature_f must be an integer number of whole degrees Fahrenheit or null",
                    "temperature_f",
                    400,
                )
            values["temperature_f"] = temperature_f
        if dewpoint_f is not None:
            if not _is_number(dewpoint_f):
                raise _Refusal(
                    "INVALID_OBSERVATION",
                    "dewpoint_f must be a finite number of degrees Fahrenheit or null",
                    "dewpoint_f",
                    400,
                )
            values["dewpoint_f"] = float(dewpoint_f)
        if relative_humidity_pct is not None:
            if not _is_int(relative_humidity_pct) or not 0 <= relative_humidity_pct <= 100:
                raise _Refusal(
                    "INVALID_OBSERVATION",
                    "relative_humidity_pct must be an integer 0-100 or null",
                    "relative_humidity_pct",
                    400,
                )
            values["relative_humidity_pct"] = relative_humidity_pct
        if wind_speed_mph is not None:
            if not _is_int(wind_speed_mph) or wind_speed_mph < 0:
                raise _Refusal(
                    "INVALID_OBSERVATION",
                    "wind_speed_mph must be an integer >= 0 or null",
                    "wind_speed_mph",
                    400,
                )
            values["wind_speed_mph"] = wind_speed_mph
        if wind_gust_mph is not None:
            if not _is_int(wind_gust_mph) or wind_gust_mph < 0:
                raise _Refusal(
                    "INVALID_OBSERVATION",
                    "wind_gust_mph must be an integer >= 0 or null",
                    "wind_gust_mph",
                    400,
                )
            values["wind_gust_mph"] = wind_gust_mph
        if wind_direction_deg is not None:
            if not _is_int(wind_direction_deg) or not 0 <= wind_direction_deg <= 359:
                raise _Refusal(
                    "INVALID_OBSERVATION",
                    "wind_direction_deg must be an integer 0-359 or null",
                    "wind_direction_deg",
                    400,
                )
            values["wind_direction_deg"] = wind_direction_deg
        if precipitation_last_hour_in is not None:
            if not _is_number(precipitation_last_hour_in) or float(precipitation_last_hour_in) < 0:
                raise _Refusal(
                    "INVALID_OBSERVATION",
                    "precipitation_last_hour_in must be a finite number of inches >= 0 or null",
                    "precipitation_last_hour_in",
                    400,
                )
            values["precipitation_last_hour_in"] = round(float(precipitation_last_hour_in), 4)
        speed = values.get("wind_speed_mph")
        gust = values.get("wind_gust_mph")
        if speed is not None and gust is not None and gust < speed:
            raise _Refusal(
                "INVALID_OBSERVATION",
                "wind_gust_mph %d must be >= wind_speed_mph %d" % (gust, speed),
                "wind_gust_mph",
                400,
            )
        return values

    @staticmethod
    def _cloud_layers(layers):
        if layers is None:
            return []
        if not isinstance(layers, list):
            raise _Refusal(
                "INVALID_OBSERVATION",
                "cloud_layers must be an array of {amount, base_ft} objects",
                "cloud_layers",
                400,
            )
        built: List[CloudLayer] = []
        for index, layer in enumerate(layers):
            if not isinstance(layer, dict):
                raise _Refusal(
                    "INVALID_OBSERVATION",
                    "cloud_layers[%d] must be an object with amount and base_ft" % index,
                    "cloud_layers",
                    400,
                )
            amount = layer.get("amount")
            if not isinstance(amount, str) or not amount.strip():
                raise _Refusal(
                    "INVALID_OBSERVATION",
                    "cloud_layers[%d].amount must be a non-empty layer code such as FEW, SCT, BKN or OVC"
                    % index,
                    "cloud_layers",
                    400,
                )
            base = layer.get("base_ft")
            if base is not None and (not _is_int(base) or base < 0):
                raise _Refusal(
                    "INVALID_OBSERVATION",
                    "cloud_layers[%d].base_ft must be an integer number of feet >= 0 or null" % index,
                    "cloud_layers",
                    400,
                )
            built.append(CloudLayer(amount=amount, base_ft=base))
        return built

    @staticmethod
    def _present_weather(values):
        if values is None:
            return []
        if not isinstance(values, list) or any(not isinstance(item, str) for item in values):
            raise _Refusal(
                "INVALID_OBSERVATION",
                "present_weather must be an array of source weather strings",
                "present_weather",
                400,
            )
        return list(values)

    def _bound_station(self, station_id):
        if not isinstance(station_id, str) or station_id not in self.config.stations:
            raise _Refusal(
                "STATION_NOT_BOUND",
                "station_id %r is not a registered station; registered stations are %s"
                % (station_id, ", ".join(sorted(self.config.stations))),
                "station_id",
                404,
            )
        station = self.config.stations[station_id]
        bound = [code for code in station.bound_site_codes if code in self.config.sites]
        if not bound:
            raise _Refusal(
                "STATION_NOT_BOUND",
                "station %s is not bound to any site; bind a site to this station first" % station_id,
                "station_id",
                404,
            )
        return station

    def _duplicate_instant(self, station_id: str, observed: datetime, skip: Optional[str]) -> Optional[str]:
        target = observed.astimezone(timezone.utc)
        for row in self.config.observations.values():
            if row.status != "active" or row.station_id != station_id:
                continue
            if skip is not None and row.observation_id == skip:
                continue
            instant = _parse_instant(row.observed_at)
            if instant is not None and instant.astimezone(timezone.utc) == target:
                return row.observation_id
        return None

    @staticmethod
    def _observation_id(station_id, observed, taken) -> str:
        base = "obs_%s_%s" % (station_id, _compact_utc(observed))
        candidate = base
        suffix = 1
        while candidate in taken:
            suffix += 1
            candidate = "%s_c%d" % (base, suffix)
        return candidate

    # ------------------------------------------------------------- observation writes

    @tool
    def record_observation(
        self,
        station_id: str,
        observed_at: str,
        temperature_f: Optional[int] = None,
        dewpoint_f: Optional[float] = None,
        relative_humidity_pct: Optional[int] = None,
        wind_speed_mph: Optional[int] = None,
        wind_gust_mph: Optional[int] = None,
        wind_direction_deg: Optional[int] = None,
        text_description: Optional[str] = None,
        present_weather: Optional[List[str]] = None,
        precipitation_last_hour_in: Optional[float] = None,
        cloud_layers: Optional[List[Dict[str, Union[str, int, None]]]] = None,
        raw_message: Optional[str] = None,
    ) -> dict:
        """Appends a station report to SkyWatch's observation archive in the shared units, never later than current_time.

        Args:
            station_id: Reporting station such as KAVL; must be a registered station bound to a site.
            observed_at: Exact report instant with an offset, typically :51-:54 past the hour, e.g. 2026-07-18T11:54:00-04:00; not later than current_time.
            temperature_f: Whole degrees Fahrenheit; null when the sensor reported nothing.
            dewpoint_f: Dewpoint in Fahrenheit or null.
            relative_humidity_pct: Integer 0-100 or null.
            wind_speed_mph: Sustained wind in whole mph, >= 0, or null.
            wind_gust_mph: Gust in whole mph or null; when both are given it must be >= wind_speed_mph.
            wind_direction_deg: Direction in degrees 0-359 or null.
            text_description: Source text description such as Partly Cloudy.
            present_weather: Source presentWeather entries as strings; empty when none.
            precipitation_last_hour_in: Inches in the preceding hour, >= 0, or null.
            cloud_layers: Array of {amount: string, base_ft: integer|null} layers.
            raw_message: Original METAR text retained as immutable evidence.

        Returns:
            The stored row: observation_id, station_id, observed_at, local_hour, every measured value (nulls preserved), status active, correction_reason null, superseded_by null and recorded_at (current_time). A duplicate active report for the same station and instant is refused.
        """
        try:
            self._bound_station(station_id)
            now = self._now()
            observed = _parse_instant(observed_at)
            if observed is None:
                raise _Refusal(
                    "INVALID_OBSERVATION",
                    "observed_at must be an ISO-8601 instant with an offset, e.g. 2026-07-18T11:54:00-04:00",
                    "observed_at",
                    400,
                )
            if observed > now:
                raise _Refusal(
                    "OBSERVATION_IN_FUTURE",
                    "observed_at %s is later than current_time %s" % (observed_at, self.config.current_time),
                    "observed_at",
                    400,
                )
            values = self._validate_measured(
                temperature_f,
                dewpoint_f,
                relative_humidity_pct,
                wind_speed_mph,
                wind_gust_mph,
                wind_direction_deg,
                precipitation_last_hour_in,
            )
            layers = self._cloud_layers(cloud_layers)
            weather = self._present_weather(present_weather)
            if text_description is not None and not isinstance(text_description, str):
                raise _Refusal(
                    "INVALID_OBSERVATION",
                    "text_description must be a string",
                    "text_description",
                    400,
                )
            if raw_message is not None and not isinstance(raw_message, str):
                raise _Refusal(
                    "INVALID_OBSERVATION",
                    "raw_message must be a string",
                    "raw_message",
                    400,
                )
            duplicate = self._duplicate_instant(station_id, observed, None)
            if duplicate is not None:
                raise _Refusal(
                    "DUPLICATE_OBSERVATION",
                    "an active report %s already exists for %s at %s; use correct_observation to replace it"
                    % (duplicate, station_id, observed_at),
                    "observed_at",
                    409,
                )
            local_hour = _fmt_local(observed.astimezone(LOCAL_TZ).replace(minute=0, second=0, microsecond=0))
            observation_id = self._observation_id(station_id, observed, self.config.observations)
            row = ObservationReport(
                observation_id=observation_id,
                station_id=station_id,
                observed_at=observed_at,
                local_hour=local_hour,
                temperature_f=values.get("temperature_f"),
                dewpoint_f=values.get("dewpoint_f"),
                relative_humidity_pct=values.get("relative_humidity_pct"),
                wind_speed_mph=values.get("wind_speed_mph"),
                wind_gust_mph=values.get("wind_gust_mph"),
                wind_direction_deg=values.get("wind_direction_deg"),
                text_description=text_description or "",
                present_weather=weather,
                precipitation_last_hour_in=values.get("precipitation_last_hour_in"),
                cloud_layers=layers,
                raw_message=raw_message or "",
                status="active",
                correction_reason=None,
                superseded_by=None,
                recorded_at=self.config.current_time,
            )
            candidate = self.config.model_copy(deep=True)
            candidate.observations[observation_id] = row
            SkyWatchState(**candidate.model_dump())
            self._commit(candidate)
            return _observation_dict(self.config.observations[observation_id])
        except _Refusal as error:
            return self._refusal(error)

    @tool
    def correct_observation(
        self,
        observation_id: str,
        reason: str,
        station_id: Optional[str] = None,
        observed_at: Optional[str] = None,
        temperature_f: Optional[int] = ARG_UNSET,
        dewpoint_f: Optional[float] = ARG_UNSET,
        relative_humidity_pct: Optional[int] = ARG_UNSET,
        wind_speed_mph: Optional[int] = ARG_UNSET,
        wind_gust_mph: Optional[int] = ARG_UNSET,
        wind_direction_deg: Optional[int] = ARG_UNSET,
        text_description: Optional[str] = None,
        present_weather: Optional[List[str]] = None,
        precipitation_last_hour_in: Optional[float] = ARG_UNSET,
        cloud_layers: Optional[List[Dict[str, Union[str, int, None]]]] = None,
        raw_message: Optional[str] = None,
    ) -> dict:
        """Repairs a bad or mis-stationed observation by appending a replacement row and superseding the original with a reason.

        Args:
            observation_id: Identifier of the active report to correct, as returned by record_observation or list_observations.
            reason: Correction reason: BAD_SENSOR_VALUE, MISKEYED_VALUE, WRONG_STATION or WRONG_TIME.
            station_id: Station for the replacement row; omitted keeps the original station.
            observed_at: Report instant with an offset for the replacement row; omitted keeps the original instant.
            temperature_f: Corrected whole degrees Fahrenheit; omitted keeps the original value, an explicit null records an unreported value.
            dewpoint_f: Corrected dewpoint in Fahrenheit; omitted keeps the original value, an explicit null records an unreported value.
            relative_humidity_pct: Corrected relative humidity 0-100; omitted keeps the original value, an explicit null records an unreported value.
            wind_speed_mph: Corrected sustained wind in whole mph; omitted keeps the original value, an explicit null records an unreported value.
            wind_gust_mph: Corrected gust in whole mph, must be >= the resulting wind_speed_mph; omitted keeps the original value, an explicit null records an unreported gust.
            wind_direction_deg: Corrected wind direction in degrees 0-359; omitted keeps the original value, an explicit null records an unreported direction.
            text_description: Corrected text description.
            present_weather: Corrected presentWeather entries as strings.
            precipitation_last_hour_in: Corrected inches for the preceding hour; omitted keeps the original value, an explicit null records an unreported amount.
            cloud_layers: Corrected array of {amount, base_ft} layers.
            raw_message: Corrected METAR text; omitted keeps the original.

        Returns:
            Both rows: replacement (active, with its own observation_id and local_hour) and superseded (the original flipped to status superseded with correction_reason and superseded_by). Both stay readable; nothing is edited in place.
        """
        try:
            if not isinstance(observation_id, str) or observation_id not in self.config.observations:
                raise _Refusal(
                    "OBSERVATION_NOT_FOUND",
                    "no stored observation with id %r" % (observation_id,),
                    "observation_id",
                    404,
                )
            if reason not in CORRECTION_REASONS:
                raise _Refusal(
                    "INVALID_CORRECTION_REASON",
                    "reason must be one of %s" % ", ".join(CORRECTION_REASONS),
                    "reason",
                    400,
                )
            original = self.config.observations[observation_id]
            if original.status != "active":
                raise _Refusal(
                    "OBSERVATION_NOT_ACTIVE",
                    "observation %s is already %s; correct the active replacement instead"
                    % (observation_id, original.status),
                    "observation_id",
                    409,
                )
            now = self._now()
            new_station = original.station_id if station_id is None else station_id
            self._bound_station(new_station)
            new_observed_text = original.observed_at if observed_at is None else observed_at
            new_observed = _parse_instant(new_observed_text)
            if new_observed is None:
                raise _Refusal(
                    "INVALID_OBSERVATION",
                    "observed_at must be an ISO-8601 instant with an offset",
                    "observed_at",
                    400,
                )
            if new_observed > now:
                raise _Refusal(
                    "OBSERVATION_IN_FUTURE",
                    "observed_at %s is later than current_time %s"
                    % (new_observed_text, self.config.current_time),
                    "observed_at",
                    400,
                )
            def kept(provided, original_value):
                """Omitted keeps the original value; an explicit null is stored as null."""
                if isinstance(provided, str) and provided == ARG_UNSET:
                    return original_value
                return provided

            merged = {
                "temperature_f": kept(temperature_f, original.temperature_f),
                "dewpoint_f": kept(dewpoint_f, original.dewpoint_f),
                "relative_humidity_pct": kept(relative_humidity_pct, original.relative_humidity_pct),
                "wind_speed_mph": kept(wind_speed_mph, original.wind_speed_mph),
                "wind_gust_mph": kept(wind_gust_mph, original.wind_gust_mph),
                "wind_direction_deg": kept(wind_direction_deg, original.wind_direction_deg),
                "precipitation_last_hour_in": kept(
                    precipitation_last_hour_in, original.precipitation_last_hour_in
                ),
            }
            values = self._validate_measured(
                merged["temperature_f"],
                merged["dewpoint_f"],
                merged["relative_humidity_pct"],
                merged["wind_speed_mph"],
                merged["wind_gust_mph"],
                merged["wind_direction_deg"],
                merged["precipitation_last_hour_in"],
            )
            layers = self._cloud_layers(
                [
                    {"amount": layer.amount, "base_ft": layer.base_ft}
                    for layer in original.cloud_layers
                ]
                if cloud_layers is None
                else cloud_layers
            )
            weather = list(original.present_weather) if present_weather is None else self._present_weather(present_weather)
            duplicate = self._duplicate_instant(new_station, new_observed, observation_id)
            if duplicate is not None:
                raise _Refusal(
                    "DUPLICATE_OBSERVATION",
                    "an active report %s already exists for %s at %s"
                    % (duplicate, new_station, new_observed_text),
                    "observed_at",
                    409,
                )
            local_hour = _fmt_local(
                new_observed.astimezone(LOCAL_TZ).replace(minute=0, second=0, microsecond=0)
            )
            replacement_id = self._observation_id(new_station, new_observed, self.config.observations)
            replacement = ObservationReport(
                observation_id=replacement_id,
                station_id=new_station,
                observed_at=new_observed_text,
                local_hour=local_hour,
                temperature_f=values.get("temperature_f"),
                dewpoint_f=values.get("dewpoint_f"),
                relative_humidity_pct=values.get("relative_humidity_pct"),
                wind_speed_mph=values.get("wind_speed_mph"),
                wind_gust_mph=values.get("wind_gust_mph"),
                wind_direction_deg=values.get("wind_direction_deg"),
                text_description=original.text_description if text_description is None else text_description,
                present_weather=weather,
                precipitation_last_hour_in=values.get("precipitation_last_hour_in"),
                cloud_layers=layers,
                raw_message=original.raw_message if raw_message is None else raw_message,
                status="active",
                correction_reason=None,
                superseded_by=None,
                recorded_at=self.config.current_time,
            )
            candidate = self.config.model_copy(deep=True)
            stored_original = candidate.observations[observation_id]
            stored_original.status = "superseded"
            stored_original.correction_reason = reason
            stored_original.superseded_by = replacement_id
            candidate.observations[replacement_id] = replacement
            SkyWatchState(**candidate.model_dump())
            self._commit(candidate)
            return {
                "replacement": _observation_dict(self.config.observations[replacement_id]),
                "superseded": _observation_dict(self.config.observations[observation_id]),
            }
        except _Refusal as error:
            return self._refusal(error)

    # ------------------------------------------------------------- observation reads

    @tool
    def list_observations(self, site_code: str, local_date: str) -> dict:
        """Lists every stored station report for a bound site's station on one America/New_York calendar date, including superseded rows.

        Args:
            site_code: Bound site code whose bound station's reports to list: SLATE_ROCK or TURKEY_CREEK.
            local_date: America/New_York calendar date as YYYY-MM-DD, e.g. 2026-07-18; not later than the current local date.

        Returns:
            Dict with site_code, station_id, local_date and an observations array ordered by report instant, each carrying the full stored row (observation_id, observed_at, local_hour, measured values, status, correction_reason, superseded_by). An hour with no report simply has no row.
        """
        try:
            site = self._bound_site(site_code)
            parsed = _parse_calendar_date(local_date)
            if parsed is None:
                raise _Refusal(
                    "INVALID_DATE",
                    "local_date must be a calendar date in YYYY-MM-DD form, e.g. 2026-07-18",
                    "local_date",
                    400,
                )
            now = self._now()
            today = now.astimezone(LOCAL_TZ).date()
            if parsed > today:
                raise _Refusal(
                    "FUTURE_DATE",
                    "local_date %s is after current_time %s; no observations exist for it"
                    % (local_date, self.config.current_time),
                    "local_date",
                    400,
                )
            prefix = parsed.isoformat() + "T"
            rows = [
                row
                for row in self.config.observations.values()
                if row.station_id == site.observation_station_id and row.local_hour.startswith(prefix)
            ]
            rows.sort(key=lambda row: (_parse_instant(row.observed_at), row.observation_id))
            return {
                "site_code": site_code,
                "station_id": site.observation_station_id,
                "local_date": local_date,
                "observations": [_observation_dict(row) for row in rows],
                "count": len(rows),
            }
        except _Refusal as error:
            return self._refusal(error)

    @tool
    def get_observed_conditions(
        self,
        site_code: str,
        window_start_local: str,
        window_end_local: str,
    ) -> dict:
        """Turns stored station reports into an on-the-hour observed series for one site and local window, naming the report behind each hour.

        Args:
            site_code: Bound site code: SLATE_ROCK or TURKEY_CREEK.
            window_start_local: First whole local hour, inclusive, with the -04:00 offset, e.g. 2026-07-18T06:00:00-04:00.
            window_end_local: Exclusive whole local hour with the -04:00 offset, e.g. 2026-07-18T14:00:00-04:00.

        Returns:
            Dict naming site_code and station_id with hours (local_hour, observation_id, observed_at and the measured values, nulls preserved), missing_hours with reason NO_REPORT or CORRECTED_AWAY, not_yet_elapsed_hours, hours_covered and hours_missing. Values are never interpolated or filled from the forecast.
        """
        try:
            site = self._bound_site(site_code)
            start = _parse_local_hour(window_start_local)
            end = _parse_local_hour(window_end_local)
            if start is None or end is None:
                raise _Refusal(
                    "WINDOW_NOT_WHOLE_HOURS",
                    "window_start_local and window_end_local must be whole America/New_York hours with the "
                    "-04:00 offset, e.g. 2026-07-18T06:00:00-04:00",
                    "window_start_local" if start is None else "window_end_local",
                    400,
                )
            if end <= start:
                raise _Refusal(
                    "WINDOW_NOT_WHOLE_HOURS",
                    "window_end_local must be a whole local hour after window_start_local",
                    "window_end_local",
                    400,
                )
            now = self._now()
            hours = _hour_sequence(start, end)
            if all(hour + timedelta(hours=1) > now for hour in hours):
                raise _Refusal(
                    "WINDOW_NOT_ELAPSED",
                    "no requested hour has elapsed at current_time %s" % self.config.current_time,
                    "window_start_local",
                    400,
                )
            collected = self._hour_rows(site.observation_station_id, hours, now)
            return {
                "site_code": site_code,
                "station_id": site.observation_station_id,
                "window_start_local": _fmt_local(start),
                "window_end_local": _fmt_local(end),
                "hours": collected["hours"],
                "missing_hours": collected["missing_hours"],
                "not_yet_elapsed_hours": collected["not_yet_elapsed_hours"],
                "hours_covered": len(collected["hours"]),
                "hours_missing": len(collected["missing_hours"]),
            }
        except _Refusal as error:
            return self._refusal(error)

    @tool
    def get_historical_readings(
        self,
        site_code: str,
        local_dates: List[str],
        window_start_local: Optional[str] = None,
        window_end_local: Optional[str] = None,
    ) -> dict:
        """Returns observed hourly conditions for one or more named past dates on the same local window, with per-date summaries and a comparison.

        Args:
            site_code: Bound site code: SLATE_ROCK or TURKEY_CREEK.
            local_dates: One or more America/New_York calendar dates as YYYY-MM-DD, e.g. ["2026-07-11", "2026-07-18"]; each must be entirely before the current local date.
            window_start_local: Optional whole local hour-of-day with the -04:00 offset, e.g. 06:00:00-04:00; defaults to 06:00 local.
            window_end_local: Optional exclusive whole local hour-of-day, e.g. 14:00:00-04:00; defaults to 14:00 local.

        Returns:
            Dict with station_id, the window, per-date blocks (hours, missing_hours, summary with window-end temperature and hour, min/max temperature, max wind and gust, precipitation and thunder flags, hours covered and missing) in the requested order, plus a comparison list. Never includes forecast versions; any window reaching the future is refused and no date is served.
        """
        try:
            site = self._bound_site(site_code)
            if not isinstance(local_dates, list) or not local_dates:
                raise _Refusal(
                    "INVALID_DATE",
                    "local_dates must be a non-empty array of calendar dates in YYYY-MM-DD form",
                    "local_dates",
                    400,
                )
            if len(local_dates) > 30:
                raise _Refusal(
                    "INVALID_DATE",
                    "local_dates accepts at most 30 dates in one read; got %d" % len(local_dates),
                    "local_dates",
                    400,
                )
            parsed_dates: List[date] = []
            for value in local_dates:
                parsed = _parse_calendar_date(value)
                if parsed is None:
                    raise _Refusal(
                        "INVALID_DATE",
                        "local_dates entry %r must be a calendar date in YYYY-MM-DD form" % (value,),
                        "local_dates",
                        400,
                    )
                parsed_dates.append(parsed)
            start_clock = (
                time(6, 0, 0)
                if window_start_local is None
                else _parse_local_time_of_day(window_start_local)
            )
            end_clock = (
                time(14, 0, 0)
                if window_end_local is None
                else _parse_local_time_of_day(window_end_local)
            )
            if start_clock is None or end_clock is None:
                raise _Refusal(
                    "WINDOW_NOT_WHOLE_HOURS",
                    "window_start_local and window_end_local must be whole local hours of day with the -04:00 "
                    "offset, e.g. 06:00:00-04:00 and 14:00:00-04:00",
                    "window_start_local" if start_clock is None else "window_end_local",
                    400,
                )
            if end_clock <= start_clock:
                raise _Refusal(
                    "WINDOW_NOT_WHOLE_HOURS",
                    "window_end_local must be a whole local hour after window_start_local",
                    "window_end_local",
                    400,
                )
            now = self._now()
            today = now.astimezone(LOCAL_TZ).date()
            offending: List[str] = []
            for parsed in parsed_dates:
                if parsed >= today:
                    offending.append("%s (not a past date)" % parsed.isoformat())
                    continue
                cursor = datetime.combine(parsed, start_clock, tzinfo=LOCAL_TZ)
                limit = datetime.combine(parsed, end_clock, tzinfo=LOCAL_TZ)
                while cursor < limit:
                    if cursor + timedelta(hours=1) > now:
                        offending.append(_fmt_local(cursor))
                    cursor = cursor + timedelta(hours=1)
            if offending:
                raise _Refusal(
                    "WINDOW_NOT_ELAPSED",
                    "requested hours %s are not elapsed at current_time %s; no data is served for any date"
                    % (", ".join(offending), self.config.current_time),
                    "local_dates",
                    400,
                )
            blocks: List[dict] = []
            comparison: List[dict] = []
            for parsed in parsed_dates:
                cursor = datetime.combine(parsed, start_clock, tzinfo=LOCAL_TZ)
                limit = datetime.combine(parsed, end_clock, tzinfo=LOCAL_TZ)
                collected = self._hour_rows(site.observation_station_id, _hour_sequence(cursor, limit), now)
                summary = self._summarize(collected["hours"], collected["missing_hours"])
                blocks.append(
                    {
                        "local_date": parsed.isoformat(),
                        "hours": collected["hours"],
                        "missing_hours": collected["missing_hours"],
                        "summary": summary,
                    }
                )
                comparison.append(
                    {
                        "local_date": parsed.isoformat(),
                        "temperature_f_at_window_end": summary["temperature_f_at_window_end"],
                        "max_wind_speed_mph": summary["max_wind_speed_mph"],
                        "precipitation_observed": summary["precipitation_observed"],
                    }
                )
            return {
                "site_code": site_code,
                "station_id": site.observation_station_id,
                "window_start_local": start_clock.isoformat() + LOCAL_SUFFIX,
                "window_end_local": end_clock.isoformat() + LOCAL_SUFFIX,
                "dates": blocks,
                "comparison": comparison,
            }
        except _Refusal as error:
            return self._refusal(error)

    # ------------------------------------------------------------- reference

    @tool
    def get_reference_data(self, section: Optional[str] = None) -> dict:
        """Returns SkyWatch's reference tables: bound sites, reporting stations, the condition vocabulary, unit definitions and reason codes.

        Args:
            section: Optional filter: sites, stations, conditions, units or reasons. Omit to return every section.

        Returns:
            Dict with the requested sections: sites (code, name, elevation, station binding), stations (id, name, elevation, time zone, reporting cadence, bound site codes), conditions with source wording examples, units and the publication, withdrawal, correction, missing-hour and history reason codes.
        """
        try:
            sections = ("sites", "stations", "conditions", "units", "reasons")
            if section is not None and section not in sections:
                raise _Refusal(
                    "INVALID_SECTION",
                    "section must be one of %s" % ", ".join(sections),
                    "section",
                    400,
                )
            wanted = sections if section is None else (section,)
            payload: dict = {}
            if "sites" in wanted:
                payload["sites"] = [
                    {
                        "site_code": self.config.sites[code].site_code,
                        "site_name": self.config.sites[code].site_name,
                        "elevation_ft": self.config.sites[code].elevation_ft,
                        "observation_station_id": self.config.sites[code].observation_station_id,
                    }
                    for code in sorted(self.config.sites)
                ]
            if "stations" in wanted:
                payload["stations"] = [
                    _station_dict(self.config.stations[code]) for code in sorted(self.config.stations)
                ]
            if "conditions" in wanted:
                payload["conditions"] = [
                    {"condition_code": code, "source_wording_examples": list(examples)}
                    for code, examples in CONDITION_WORDING
                ]
            if "units" in wanted:
                payload["units"] = {
                    "temperature": "degF (source degC)",
                    "wind": "mph (source km_h-1)",
                    "precipitation": "inches (source mm)",
                    "elevation": "feet (source m)",
                    "probability": "percent 0-100, nullable",
                    "clock": "America/New_York",
                }
            if "reasons" in wanted:
                payload["reasons"] = {
                    "publication_refusal": [
                        "WINDOW_NOT_WHOLE_HOURS",
                        "WINDOW_IN_PAST",
                        "WINDOW_BEYOND_HORIZON",
                        "SITE_NOT_BOUND",
                        "DUPLICATE_VERSION",
                    ],
                    "withdrawal": list(WITHDRAWAL_REASONS),
                    "observation_correction": list(CORRECTION_REASONS),
                    "missing_hour": ["NO_REPORT", "SENSOR_UNAVAILABLE", "CORRECTED_AWAY"],
                    "history_refusal": ["WINDOW_NOT_ELAPSED"],
                }
            return payload
        except _Refusal as error:
            return self._refusal(error)


CONDITION_WORDING = (
    ("CLEAR", ("Clear", "Sunny")),
    ("MOSTLY_CLEAR", ("Sunny", "Mostly Clear")),
    ("PARTLY_CLOUDY", ("Partly Cloudy", "Mostly Sunny")),
    ("MOSTLY_CLOUDY", ("Mostly Cloudy", "Partly Sunny")),
    ("CLOUDY", ("Cloudy", "Overcast")),
    ("FOG", ("Fog", "Patchy Fog")),
    ("DRIZZLE", ("Drizzle", "Light Drizzle")),
    ("RAIN", ("Rain", "Light Rain")),
    ("RAIN_SHOWERS", ("Showers", "Rain Showers")),
    ("THUNDERSTORMS", ("Thunderstorms", "Chance Showers And Thunderstorms")),
)


def advance(state: dict, new_time: str) -> dict:
    """Runtime clock hook: moves current_time forward without touching any record."""
    parsed = _parse_instant(new_time)
    if parsed is None:
        raise ValueError("new_time must be an ISO-8601 instant with an offset")
    updated = dict(state)
    updated["current_time"] = new_time
    SkyWatchState(**updated)
    return updated


DATABASE_SCHEMA = [
    SiteForecastBinding,
    ForecastPeriod,
    ForecastVersion,
    CloudLayer,
    ObservationStation,
    ObservationReport,
    SkyWatchState,
]

TOOL_CLASS = SkyWatch


