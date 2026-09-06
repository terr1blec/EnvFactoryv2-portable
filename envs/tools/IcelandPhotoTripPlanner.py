"""Iceland Photo Trip Planner workspace.

Deterministic offline simulation of five public APIs (sunrise-sunset.org v2,
NOAA SWPC, Icelandic Met Office, Vegagerdin, Google Calendar) plus
workspace-level planning state (TripWindow + ItineraryEntry) and scoring.
"""

import math
import random
from datetime import date, datetime, time, timedelta, timezone

_Date = date  # alias so the get_sun_times 'date' parameter does not shadow the class
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

REGIONS = [
    "Capital Area",
    "Reykjanes",
    "South Coast",
    "Snæfellsnes",
    "Westfjords",
    "East Iceland",
    "North Iceland",
    "Highlands",
]

TAGS = [
    "volcanic", "black_sand_beach", "waterfall", "glacier_lagoon",
    "basalt_cliffs", "seabird_colony", "mountain", "geothermal",
    "aurora_view", "road_accessible", "f_road",
]

PURPOSES = ("aurora", "golden_hour", "seabirds", "volcanic")

DEFAULT_PRIORITIES = {
    "aurora": 0.3,
    "seabirds": 0.2,
    "golden_hour": 0.25,
    "weather": 0.15,
    "calendar": 0.1,
}

TZ_OFFSETS = {
    "UTC": 0, "Etc/UTC": 0, "GMT": 0, "Atlantic/Reykjavik": 0,
    "Europe/London": 0, "Europe/Dublin": 0, "Europe/Lisbon": 0,
    "Europe/Madrid": 1, "Europe/Paris": 1, "Europe/Berlin": 1,
    "Europe/Rome": 1, "Europe/Amsterdam": 1, "Europe/Brussels": 1,
    "Europe/Oslo": 1, "Europe/Stockholm": 1, "Europe/Copenhagen": 1,
    "Europe/Helsinki": 2, "Europe/Athens": 2,
    "America/New_York": -5, "America/Chicago": -6, "America/Denver": -7,
    "America/Los_Angeles": -8, "Asia/Tokyo": 9, "Asia/Shanghai": 8,
    "Australia/Sydney": 10, "Pacific/Auckland": 12,
}

ROAD_BLOCKING = {"LOKAD", "OFAERT_VEDUR"}
ROAD_CAUTION = {"THUNGFAERT", "HALKA", "HALKUBLETTIR", "SNJOTHEKJA", "KRAP"}
# Vegagerdin publishes segment conditions only during refresh hours and the
# export timestamp (generated_at) is normally at most this many minutes old.
ROAD_FRESHNESS_MINUTES = 10


# ---------------------------------------------------------------------------
# Generic datetime helpers
# ---------------------------------------------------------------------------

def _parse_dt(s):
    s = s.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    s = s.replace(" ", "T", 1)
    try:
        val = datetime.fromisoformat(s)
    except ValueError:
        val = date.fromisoformat(s)
    if isinstance(val, datetime):
        if val.tzinfo is None:
            val = val.replace(tzinfo=timezone.utc)
        return val.astimezone(timezone.utc)
    return datetime.combine(val, time(0, 0), tzinfo=timezone.utc)


def _fmt_dt(dt):
    dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S") + "+00:00"


def _offset_str(offset_minutes):
    sign = "+" if offset_minutes >= 0 else "-"
    return f"{sign}{abs(offset_minutes) // 60:02d}:{abs(offset_minutes) % 60:02d}"


def _fmt_local(date_str, minutes, offset_minutes, time_format="iso8601"):
    day = date.fromisoformat(date_str)
    total_seconds = int(round(minutes * 60))
    base = datetime(day.year, day.month, day.day) + timedelta(seconds=total_seconds)
    if time_format == "24hour":
        return base.strftime("%H:%M:%S")
    sign = "+" if offset_minutes >= 0 else "-"
    off = f"{sign}{abs(offset_minutes) // 60:02d}:{abs(offset_minutes) % 60:02d}"
    return base.strftime("%Y-%m-%dT%H:%M:%S") + off


# ---------------------------------------------------------------------------
# Solar / lunar calculation helpers (NOAA-style, deterministic)
# ---------------------------------------------------------------------------

def _julian_day(y, m, d):
    if m <= 2:
        y -= 1
        m += 12
    a = y // 100
    b = 2 - a + a // 4
    return int(365.25 * (y + 4716)) + int(30.6001 * (m + 1)) + d + b - 1524.5


def _sun_position(jd):
    """Return (declination degrees, equation of time minutes)."""
    t = (jd - 2451545.0) / 36525.0
    l0 = (280.46646 + t * (36000.76983 + t * 0.0003032)) % 360.0
    m = math.radians(357.52911 + t * (35999.05029 - 0.0001537 * t))
    e = 0.016708634 - t * (0.000042037 + 0.0000001267 * t)
    c = (
        math.sin(m) * (1.914602 - t * (0.004817 + 0.000014 * t))
        + math.sin(2 * m) * (0.019993 - 0.000101 * t)
        + math.sin(3 * m) * 0.000289
    )
    l = l0 + c
    omega = math.radians(125.04 - 1934.136 * t)
    lam_app = math.radians(l - 0.00569 - 0.00478 * math.sin(omega))
    eps0 = 23.43929111 - 0.0130042 * t
    eps = math.radians(eps0 + 0.00256 * math.cos(omega))
    decl = math.degrees(math.asin(math.sin(eps) * math.sin(lam_app)))
    y = math.tan(eps / 2.0) ** 2
    eot = 4.0 * math.degrees(
        y * math.sin(math.radians(2 * l0))
        - 2 * e * math.sin(m)
        + 4 * e * y * math.sin(m) * math.cos(math.radians(2 * l0))
        - 0.5 * y * y * math.sin(math.radians(4 * l0))
        - 1.25 * e * e * math.sin(math.radians(2 * m))
    )
    return decl, eot


def _azimuth(ha_deg, lat_rad, decl_rad):
    sin_alt = (
        math.sin(lat_rad) * math.sin(decl_rad)
        + math.cos(lat_rad) * math.cos(decl_rad) * math.cos(math.radians(ha_deg))
    )
    alt = math.asin(max(-1.0, min(1.0, sin_alt)))
    cos_alt = math.cos(alt)
    if abs(cos_alt) < 1e-12:
        return 180.0
    cos_az = (
        math.sin(decl_rad) * math.cos(lat_rad)
        - math.cos(decl_rad) * math.sin(lat_rad) * math.cos(math.radians(ha_deg))
    ) / cos_alt
    cos_az = max(-1.0, min(1.0, cos_az))
    az = math.degrees(math.acos(cos_az))
    if ha_deg > 0:
        az = 360.0 - az
    return round(az, 2)


def _phase_label(frac):
    if frac < 0.02 or frac >= 0.98:
        return "New Moon"
    if frac < 0.23:
        return "Waxing Crescent"
    if frac < 0.27:
        return "First Quarter"
    if frac < 0.48:
        return "Waxing Gibbous"
    if frac < 0.52:
        return "Full Moon"
    if frac < 0.73:
        return "Waning Gibbous"
    if frac < 0.77:
        return "Last Quarter"
    return "Waning Crescent"


def _moon_data(date_str, offset_minutes, solar_noon_local):
    d = date.fromisoformat(date_str)
    dt_utc = datetime.combine(d, time(12, 0)) - timedelta(minutes=offset_minutes)
    dt_utc = dt_utc.replace(tzinfo=timezone.utc)
    ref = datetime(2000, 1, 6, 18, 14, tzinfo=timezone.utc)
    days = (dt_utc - ref).total_seconds() / 86400.0
    synodic = 29.530588853
    frac = (days % synodic) / synodic
    illum = round((1 - math.cos(2 * math.pi * frac)) / 2 * 100, 2)
    phase = _phase_label(frac)
    moonrise = solar_noon_local + (frac - 0.5) * 720.0
    moonset = moonrise + 745.0
    return illum, phase, moonrise, moonset


def _golden_hour(lo, hi, solar_noon):
    """Golden hour = sun elevation between -4 and +6 degrees."""
    if lo is None or hi is None:
        return (None, None, None, None)
    if lo == "below" or hi == "above":
        return (None, None, None, None)
    if lo == "above" and hi == "below":
        return (0.0, solar_noon, solar_noon, 1440.0)
    if lo == "above":
        hb, he = hi
        return (0.0, hb, he, 1440.0)
    if hi == "below":
        lb, le = lo
        return (lb, solar_noon, solar_noon, le)
    lb, le = lo
    hb, he = hi
    return (lb, hb, he, le)


def _blue_hour(lo, hi, solar_noon):
    """Blue hour = sun elevation between -6 and -4 degrees."""
    if lo is None or hi is None:
        return (None, None, None, None)
    if hi == "below" or lo == "above":
        return (None, None, None, None)
    if hi == "above" and lo == "below":
        return (0.0, solar_noon, solar_noon, 1440.0)
    if hi == "above":
        lb, le = lo
        return (0.0, lb, le, 1440.0)
    if lo == "below":
        hb, he = hi
        return (hb, solar_noon, solar_noon, he)
    lb, le = lo
    hb, he = hi
    return (hb, lb, le, he)


def compute_sun_times(date_str, lat, lng, tzid, offset_minutes, time_format="iso8601"):
    """Compute a full SunTimes payload for a single date (deterministic)."""
    d = date.fromisoformat(date_str)
    jd = _julian_day(d.year, d.month, d.day) + 0.5 - offset_minutes / 1440.0
    decl, eot = _sun_position(jd)
    lat_rad = math.radians(lat)
    decl_rad = math.radians(decl)
    sin_phi = math.sin(lat_rad)
    cos_phi = math.cos(lat_rad)
    sin_delta = math.sin(decl_rad)
    cos_delta = math.cos(decl_rad)
    denom = cos_phi * cos_delta
    solar_noon = 720 - 4 * lng - eot + offset_minutes

    def cross(h):
        if abs(denom) < 1e-12:
            return None
        ratio = (math.sin(math.radians(h)) - sin_phi * sin_delta) / denom
        if ratio > 1.0:
            return "below"
        if ratio < -1.0:
            return "above"
        w = math.degrees(math.acos(max(-1.0, min(1.0, ratio))))
        return (solar_noon - w * 4.0, solar_noon + w * 4.0)

    def fmt(mins):
        if mins is None:
            return None
        return _fmt_local(date_str, mins, offset_minutes, time_format)

    sun = cross(-0.833)
    if sun is None:
        sun_status = "polar_night" if decl < 0 else "midnight_sun"
        day_length = 0 if decl < 0 else 86400
        sunrise = sunset = None
        sunrise_ha = sunset_ha = None
    elif sun == "below":
        sun_status = "polar_night"
        day_length = 0
        sunrise = sunset = None
        sunrise_ha = sunset_ha = None
    elif sun == "above":
        sun_status = "midnight_sun"
        day_length = 86400
        sunrise = sunset = None
        sunrise_ha = sunset_ha = None
    else:
        sun_status = "normal"
        sunrise, sunset = sun
        day_length = int(round((sunset - sunrise) * 60))
        w0 = (solar_noon - sunrise) / 4.0
        sunrise_ha = -w0
        sunset_ha = w0

    civil = cross(-6.0)
    nautical = cross(-12.0)
    astronomical = cross(-18.0)
    civil_begin = fmt(civil[0]) if isinstance(civil, tuple) else None
    civil_end = fmt(civil[1]) if isinstance(civil, tuple) else None
    nautical_begin = fmt(nautical[0]) if isinstance(nautical, tuple) else None
    nautical_end = fmt(nautical[1]) if isinstance(nautical, tuple) else None
    astro_begin = fmt(astronomical[0]) if isinstance(astronomical, tuple) else None
    astro_end = fmt(astronomical[1]) if isinstance(astronomical, tuple) else None

    gh = _golden_hour(cross(-4.0), cross(6.0), solar_noon)
    bh = _blue_hour(cross(-4.0), cross(-6.0), solar_noon)

    if sunrise_ha is not None:
        sunrise_az = _azimuth(sunrise_ha, lat_rad, decl_rad)
        sunset_az = _azimuth(sunset_ha, lat_rad, decl_rad)
    else:
        sunrise_az = sunset_az = None
    solar_noon_az = _azimuth(0.0, lat_rad, decl_rad)
    solar_noon_alt = round(90.0 - abs(lat - decl), 2)

    illum, phase, mr, ms = _moon_data(date_str, offset_minutes, solar_noon)

    return {
        "date": date_str,
        "tzid": tzid,
        "utc_offset": _offset_str(offset_minutes),
        "lat": lat,
        "lng": lng,
        "sunrise": fmt(sunrise),
        "sunset": fmt(sunset),
        "solar_noon": fmt(solar_noon),
        "day_length": day_length,
        "sun_status": sun_status,
        "civil_twilight_begin": civil_begin,
        "civil_twilight_end": civil_end,
        "nautical_twilight_begin": nautical_begin,
        "nautical_twilight_end": nautical_end,
        "astronomical_twilight_begin": astro_begin,
        "astronomical_twilight_end": astro_end,
        "dawn": civil_begin,
        "dusk": civil_end,
        "first_light": nautical_begin,
        "last_light": nautical_end,
        "golden_hour": {
            "morning": {"begin": fmt(gh[0]), "end": fmt(gh[1])},
            "evening": {"begin": fmt(gh[2]), "end": fmt(gh[3])},
        },
        "blue_hour": {
            "morning": {"begin": fmt(bh[0]), "end": fmt(bh[1])},
            "evening": {"begin": fmt(bh[2]), "end": fmt(bh[3])},
        },
        "solar_position": {
            "sunrise_azimuth": sunrise_az,
            "sunset_azimuth": sunset_az,
            "solar_noon_azimuth": round(solar_noon_az, 2),
            "solar_noon_altitude": solar_noon_alt,
        },
        "moonrise": fmt(mr),
        "moonset": fmt(ms),
        "moon_phase": phase,
        "moon_illumination": illum,
    }


def daily_golden_minutes(lat, lng, date_str):
    d = compute_sun_times(date_str, lat, lng, "Atlantic/Reykjavik", 0)
    total = 0.0
    for slot in (d["golden_hour"]["morning"], d["golden_hour"]["evening"]):
        if slot["begin"] and slot["end"]:
            total += (_parse_dt(slot["end"]) - _parse_dt(slot["begin"])).total_seconds() / 60.0
    return total


def total_golden_minutes(lat, lng, sd, ed):
    total = 0.0
    for i in range((ed - sd).days + 1):
        total += daily_golden_minutes(lat, lng, (sd + timedelta(days=i)).isoformat())
    return total


def seasonal_max_golden_minutes(lat, lng):
    best = 0.0
    d = date(2026, 1, 1)
    while d.year == 2026:
        best = max(best, daily_golden_minutes(lat, lng, d.isoformat()))
        d += timedelta(days=1)
    return best


def _kp_factor(kp):
    if kp >= 5:
        return 1.0
    if kp >= 4:
        return 0.8
    if kp >= 3:
        return 0.5
    if kp >= 2:
        return 0.3
    return 0.2


def _noaa_scale(kp):
    if kp >= 9:
        return "G5"
    if kp >= 8:
        return "G4"
    if kp >= 7:
        return "G3"
    if kp >= 6:
        return "G2"
    if kp >= 5:
        return "G1"
    return None


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

class PhotoSite(BaseModel):
    """Seeded Iceland photography location."""

    id: str = Field(..., description="Unique slug, e.g. kirkjufell, latrabjarg.")
    name: str = Field(..., description="Display name.")
    region: str = Field(..., description="One of the Iceland travel regions.")
    lat: float = Field(..., ge=-90, le=90, description="Latitude in decimal degrees.")
    lng: float = Field(..., ge=-180, le=180, description="Longitude in decimal degrees.")
    tags: List[str] = Field(default_factory=list, description="Photography subject tags.")
    imo_station_id: Optional[int] = Field(default=None, description="Nearest IMO weather station id, or null.")
    seabird_colony: bool = Field(default=False, description="Whether the site is a documented seabird colony.")
    best_season: str = Field(default="", description="Human-readable seasonal guidance.")
    notes: str = Field(default="", description="Travel-guide notes for the site.")


class IMOStation(BaseModel):
    """An Icelandic Met Office automatic weather station."""

    id: int = Field(..., ge=0, description="Station id, e.g. 1 = Reykjavik.")
    name: str = Field(..., description="Station display name.")
    lat: float = Field(..., ge=-90, le=90, description="Station latitude.")
    lng: float = Field(..., ge=-180, le=180, description="Station longitude.")
    station_type: str = Field(default="sj", description="Station type, e.g. sj for automatic stations.")
    active: bool = Field(default=True, description="Whether the station is active.")


class SeabirdSpecies(BaseModel):
    """Species-level seabird breeding window."""

    species: str = Field(..., description="Species name.")
    arrival_start: str = Field(..., description="Arrival start, MM-DD.")
    departure_end: str = Field(..., description="Departure end, MM-DD.")
    peak_start: str = Field(..., description="Peak start, MM-DD.")
    peak_end: str = Field(..., description="Peak end, MM-DD.")
    best_time_of_day: str = Field(default="", description="Best time of day to visit.")
    source: str = Field(default="", description="Source reference.")


class HourInterval(BaseModel):
    """A begin/end timestamp pair, either may be null."""

    begin: Optional[str] = Field(default=None, description="Interval begin timestamp.")
    end: Optional[str] = Field(default=None, description="Interval end timestamp.")


class GoldenHour(BaseModel):
    """Golden hour morning/evening intervals."""

    morning: HourInterval = Field(default_factory=HourInterval, description="Morning golden hour.")
    evening: HourInterval = Field(default_factory=HourInterval, description="Evening golden hour.")


class BlueHour(BaseModel):
    """Blue hour morning/evening intervals."""

    morning: HourInterval = Field(default_factory=HourInterval, description="Morning blue hour.")
    evening: HourInterval = Field(default_factory=HourInterval, description="Evening blue hour.")


class SolarPosition(BaseModel):
    """Solar azimuth/altitude values."""

    sunrise_azimuth: Optional[float] = Field(default=None, description="Sunrise azimuth in degrees.")
    sunset_azimuth: Optional[float] = Field(default=None, description="Sunset azimuth in degrees.")
    solar_noon_azimuth: Optional[float] = Field(default=None, description="Solar noon azimuth in degrees.")
    solar_noon_altitude: Optional[float] = Field(default=None, description="Solar noon altitude in degrees.")


class SunTimes(BaseModel):
    """Per-site, per-date solar and lunar timing from sunrise-sunset.org v2."""

    date: str = Field(..., description="Requested date, YYYY-MM-DD.")
    tzid: str = Field(default="Atlantic/Reykjavik", description="IANA timezone used by the source.")
    utc_offset: str = Field(default="+00:00", description="Offset at the returned timestamps.")
    lat: float = Field(..., ge=-90, le=90, description="Latitude of the requested point.")
    lng: float = Field(..., ge=-180, le=180, description="Longitude of the requested point.")
    sunrise: Optional[str] = Field(default=None, description="Sunrise time with offset, or null.")
    sunset: Optional[str] = Field(default=None, description="Sunset time with offset, or null.")
    solar_noon: Optional[str] = Field(default=None, description="Solar noon with offset, or null.")
    day_length: Optional[int] = Field(default=None, description="Seconds of daylight.")
    sun_status: str = Field(default="normal", description="normal, midnight_sun, or polar_night.")
    civil_twilight_begin: Optional[str] = Field(default=None, description="Civil twilight begin, or null.")
    civil_twilight_end: Optional[str] = Field(default=None, description="Civil twilight end, or null.")
    nautical_twilight_begin: Optional[str] = Field(default=None, description="Nautical twilight begin, or null.")
    nautical_twilight_end: Optional[str] = Field(default=None, description="Nautical twilight end, or null.")
    astronomical_twilight_begin: Optional[str] = Field(default=None, description="Astronomical twilight begin, or null.")
    astronomical_twilight_end: Optional[str] = Field(default=None, description="Astronomical twilight end, or null.")
    dawn: Optional[str] = Field(default=None, description="Dawn alias for civil twilight begin, or null.")
    dusk: Optional[str] = Field(default=None, description="Dusk alias for civil twilight end, or null.")
    first_light: Optional[str] = Field(default=None, description="First light alias for nautical twilight begin, or null.")
    last_light: Optional[str] = Field(default=None, description="Last light alias for nautical twilight end, or null.")
    golden_hour: GoldenHour = Field(default_factory=GoldenHour, description="Golden hour intervals.")
    blue_hour: BlueHour = Field(default_factory=BlueHour, description="Blue hour intervals.")
    solar_position: SolarPosition = Field(default_factory=SolarPosition, description="Solar position values.")
    moonrise: Optional[str] = Field(default=None, description="Moonrise with offset, or null.")
    moonset: Optional[str] = Field(default=None, description="Moonset with offset, or null.")
    moon_phase: Optional[str] = Field(default=None, description="Moon phase label, or null.")
    moon_illumination: Optional[float] = Field(default=None, description="Percentage of moon illuminated, or null.")


class KpEntry(BaseModel):
    """A 3-hourly NOAA SWPC Kp index entry."""

    time_tag: str = Field(..., description="Timestamp of the Kp value.")
    kp: float = Field(..., ge=0, description="Kp index value.")
    observed: str = Field(default="predicted", description="observed, estimated, or predicted.")
    noaa_scale: Optional[str] = Field(default=None, description="G1..G5 storm scale label, or null.")


class AuroraForecast(BaseModel):
    """NOAA SWPC Kp forecast plus OVATION site sampling."""

    generated: str = Field(default="", description="ISO timestamp of the underlying forecast source.")
    kp_series: List[KpEntry] = Field(default_factory=list, description="3-hourly Kp entries.")
    site_probability: Optional[float] = Field(default=None, description="OVATION aurora probability percentage, or null.")
    darkness_hours: Optional[float] = Field(default=None, description="Computed astronomical darkness hours, or null.")


class WeatherForecast(BaseModel):
    """IMO weather forecast or observation data in Iceweather field codes."""

    station_id: int = Field(..., ge=0, description="IMO station id, e.g. 1 = Reykjavik.")
    station_name: str = Field(default="", description="Station display name.")
    published: str = Field(default="", description="Source publication or observation time.")
    entries: List[Dict[str, str]] = Field(default_factory=list, description="IMO entries using Iceweather field codes.")


class RoadCondition(BaseModel):
    """Vegagerdin road segment or point condition record."""

    id_butur: Optional[int] = Field(default=None, description="Segment id (IdButur), populated in segment scope.")
    short_name: Optional[str] = Field(default=None, description="Segment short name.")
    full_name: Optional[str] = Field(default=None, description="Segment full name.")
    surface: Optional[str] = Field(default=None, description="AstandYfirbord surface enum.")
    additional: Optional[str] = Field(default=None, description="AstandVidbotaruppl additional condition enum.")
    description_en: Optional[str] = Field(default=None, description="English surface description.")
    works: Optional[str] = Field(default=None, description="FrkvAudkenni works identifier, or null.")
    axle_limit: Optional[str] = Field(default=None, description="AsthungiAudkenni axle limit, or null.")
    plow_rule: Optional[str] = Field(default=None, description="Snjomokstursregla plow rule, or null.")
    recorded_at: Optional[str] = Field(default=None, description="DagsSkrad timestamp.")
    generated_at: Optional[str] = Field(default=None, description="DagsKeyrtUt timestamp.")
    id_punktur: Optional[int] = Field(default=None, description="Point id, populated in point scope.")
    lat: Optional[float] = Field(default=None, description="Point latitude, populated in point scope.")
    lng: Optional[float] = Field(default=None, description="Point longitude, populated in point scope.")
    condition: Optional[str] = Field(default=None, description="Point condition enum, populated in point scope.")
    note_en: Optional[str] = Field(default=None, description="English point note, or null.")
    valid_until: Optional[str] = Field(default=None, description="Point condition validity end time, or null.")


class CalendarEvent(BaseModel):
    """Google Calendar event mapped to calendar blocking semantics."""

    id: str = Field(..., description="Google Calendar event id.")
    summary: str = Field(default="", description="Event title.")
    description: Optional[str] = Field(default=None, description="Event description, or null.")
    location: Optional[str] = Field(default=None, description="Event location, or null.")
    start: str = Field(..., description="RFC3339 datetime with offset, or YYYY-MM-DD for all-day events.")
    end: str = Field(..., description="RFC3339 datetime with offset, or YYYY-MM-DD for all-day events.")
    all_day: bool = Field(default=False, description="True when the source start/end used date-only values.")
    transparency: str = Field(default="opaque", description="opaque or transparent.")
    status: str = Field(default="confirmed", description="confirmed, tentative, or cancelled.")
    event_type: str = Field(default="default", description="default, focusTime, outOfOffice, workingLocation, birthday, or fromGmail.")
    i_cal_uid: str = Field(default="", description="iCalendar UID.")
    html_link: str = Field(default="", description="Link to the event in Google Calendar.")


class TripWindow(BaseModel):
    """Workspace plan state for an evaluated or planned trip window."""

    id: str = Field(..., description="Unique window id.")
    title: str = Field(default="", description="Title set by save_plan; empty before planning.")
    start_date: str = Field(..., description="Trip start date, YYYY-MM-DD.")
    end_date: str = Field(..., description="Trip end date, YYYY-MM-DD.")
    status: str = Field(default="draft", description="draft, evaluated, or planned.")
    score: Optional[int] = Field(default=None, ge=0, le=100, description="0-100 weighted suitability score.")
    score_components: Dict[str, int] = Field(default_factory=dict, description="Component scores by name.")
    conflicts: List[CalendarEvent] = Field(default_factory=list, description="Opaque CalendarEvents overlapping the window.")
    site_ids: List[str] = Field(default_factory=list, description="PhotoSite ids included in the window.")
    notes: List[str] = Field(default_factory=list, description="Audit/explanation notes.")
    created_at: str = Field(default="", description="ISO creation timestamp.")


class ItineraryEntry(BaseModel):
    """A planned photo session attached to a TripWindow."""

    id: str = Field(..., description="Unique entry id.")
    window_id: str = Field(..., description="Owning TripWindow id.")
    site_id: str = Field(..., description="PhotoSite id for the session.")
    purpose: str = Field(..., description="aurora, golden_hour, seabirds, or volcanic.")
    start_time: str = Field(..., description="Session start as ISO timestamp with offset.")
    end_time: str = Field(..., description="Session end as ISO timestamp with offset.")
    sun_event: Optional[str] = Field(default=None, description="Optional sun event label.")
    notes: str = Field(default="", description="Free-form notes; defaults to empty string.")


# ---------------------------------------------------------------------------
# Seed data builders
# ---------------------------------------------------------------------------

def _default_photo_sites():
    rows = [
        ("grotta", "Grótta lighthouse, Seltjarnarnes", "Capital Area", 64.1644, -22.0213,
         ["aurora_view", "geothermal"], 1, False, "Year-round; aurora Aug-Apr",
         "Low lava peninsula near Reykjavík."),
        ("lundey", "Lundey island, Faxaflói", "Capital Area", 64.1818, -21.9198,
         ["seabird_colony"], 1, True, "Puffins May-Aug",
         "Puffin island reached by boat from Reykjavík old harbour."),
        ("thingvellir", "Þingvellir", "South Coast", 64.2555, -21.1302,
         ["volcanic", "aurora_view"], 1, False, "Year-round; aurora Aug-Apr",
         "Tectonic rift valley; UNESCO World Heritage site."),
        ("gullfoss", "Gullfoss", "South Coast", 64.3275, -20.1198,
         ["waterfall", "volcanic"], 1, False, "Year-round",
         "Two-tier waterfall on the Golden Circle."),
        ("skogafoss", "Skógafoss", "South Coast", 63.5320, -19.5113,
         ["waterfall"], 3, False, "Year-round",
         "Powerful waterfall famous for rainbows."),
        ("seljalandsfoss", "Seljalandsfoss", "South Coast", 63.6155, -19.9893,
         ["waterfall"], 3, False, "Year-round",
         "Waterfall you can walk behind."),
        ("reynisfjara", "Reynisfjara black beach", "South Coast", 63.4078, -19.0450,
         ["black_sand_beach", "basalt_cliffs"], 3, False, "Year-round; winter storms",
         "Black sand and basalt sea stacks; dangerous waves."),
        ("dyrholaey", "Dyrhólaey", "South Coast", 63.3999, -19.1267,
         ["basalt_cliffs", "seabird_colony"], 3, True, "Puffins May-Aug",
         "Sea arch and puffin cliffs."),
        ("jokulsarlon", "Jökulsárlón & Diamond Beach", "South Coast", 64.0784, -16.2306,
         ["glacier_lagoon", "aurora_view"], 4, False, "Year-round; aurora Aug-Apr",
         "Glacier lagoon with icebergs and diamond beach."),
        ("vestrahorn", "Vestrahorn/Stokksnes", "East Iceland", 64.2847, -15.0289,
         ["mountain", "black_sand_beach"], 4, False, "Year-round",
         "Dramatic mountain ridge on Stokksnes."),
        ("hafnarholmi", "Hafnarhólmi, Borgarfjörður eystri", "East Iceland", 65.5403, -13.8102,
         ["seabird_colony"], 9, True, "Puffins May-Aug",
         "Puffin colony with boardwalk and viewpoints."),
        ("latrabjarg", "Látrabjarg cliffs", "Westfjords", 65.5020, -24.5314,
         ["seabird_colony", "basalt_cliffs"], 10, True, "Puffins May-Aug",
         "Europe's largest seabird cliffs."),
        ("heimaey", "Vestmannaeyjar (Heimaey)", "South Coast", 63.4381, -20.2670,
         ["seabird_colony", "volcanic"], 11, True, "Puffins May-Aug",
         "World's largest puffin colony."),
        ("kirkjufell", "Kirkjufell", "Snæfellsnes", 64.9253, -23.3101,
         ["mountain", "aurora_view"], 6, False, "Year-round; aurora Aug-Apr",
         "Iconic mountain near Grundarfjörður."),
        ("landmannalaugar", "Landmannalaugar", "Highlands", 63.9892, -19.0625,
         ["volcanic", "geothermal", "f_road"], 12, False, "Jun-Sep (F-road)",
         "Colorful rhyolite mountains; F208 access."),
        ("fagradalsfjall", "Fagradalsfjall lava field", "Reykjanes", 63.9034, -22.2711,
         ["volcanic"], 2, False, "Year-round",
         "Recent eruption site; lava field viewing."),
    ]
    return {
        r[0]: PhotoSite(
            id=r[0], name=r[1], region=r[2], lat=r[3], lng=r[4], tags=r[5],
            imo_station_id=r[6], seabird_colony=r[7], best_season=r[8], notes=r[9],
        )
        for r in rows
    }


def _default_imo_stations():
    rows = [
        (1, "Reykjavík", 64.1282, -21.9404),
        (2, "Keflavík", 63.9986, -22.5557),
        (3, "Vík í Mýrdal", 63.4190, -19.0098),
        (4, "Höfn í Hornafirði", 64.2560, -15.2085),
        (5, "Akureyri", 65.6850, -18.1000),
        (6, "Grundarfjörður", 64.9253, -23.2630),
        (7, "Húsavík", 66.0448, -17.3410),
        (8, "Stykkishólmur", 65.0738, -22.7274),
        (9, "Egilsstaðir", 65.2660, -14.3940),
        (10, "Patreksfjörður", 65.5963, -24.1154),
        (11, "Vestmannaeyjar", 63.4430, -20.2670),
        (12, "Hveravellir", 64.8600, -19.5600),
    ]
    return {
        r[0]: IMOStation(id=r[0], name=r[1], lat=r[2], lng=r[3], station_type="sj", active=True)
        for r in rows
    }


def _default_seabird_calendar():
    return [
        SeabirdSpecies(species="Atlantic Puffin", arrival_start="04-15", departure_end="08-20",
                       peak_start="05-01", peak_end="08-15", best_time_of_day="early morning / evening",
                       source="inspiredbyiceland; Guide to Iceland"),
        SeabirdSpecies(species="Razorbill", arrival_start="05-01", departure_end="08-20",
                       peak_start="06-01", peak_end="07-31", best_time_of_day="morning / evening",
                       source="Guide to Iceland"),
        SeabirdSpecies(species="Common Guillemot", arrival_start="05-01", departure_end="08-20",
                       peak_start="06-01", peak_end="07-31", best_time_of_day="morning / evening",
                       source="Guide to Iceland"),
        SeabirdSpecies(species="Northern Gannet", arrival_start="05-01", departure_end="09-01",
                       peak_start="06-01", peak_end="08-15", best_time_of_day="morning / evening",
                       source="Guide to Iceland"),
        SeabirdSpecies(species="Kittiwake", arrival_start="05-01", departure_end="08-31",
                       peak_start="06-01", peak_end="08-01", best_time_of_day="morning / evening",
                       source="Guide to Iceland"),
        SeabirdSpecies(species="Arctic Tern", arrival_start="05-15", departure_end="08-31",
                       peak_start="06-15", peak_end="08-10", best_time_of_day="all day (defends nests)",
                       source="Guide to Iceland"),
    ]


def _default_kp_forecast():
    start = datetime(2026, 8, 18, 0, 0, tzinfo=timezone.utc)
    current = datetime(2026, 8, 25, 16, 53, 0, tzinfo=timezone.utc)
    pattern = [
        1.67, 5.00, 2.00, 1.33, 2.67, 3.00, 2.33, 1.67,
        2.00, 2.67, 3.33, 4.00, 3.67, 2.33, 1.67, 2.00,
        2.33, 1.33, 2.00, 3.00, 4.00, 4.00, 3.33, 2.67,
    ]
    entries = []
    for i in range(80):  # 7 days history + 3 days forecast, 3-hourly
        t = start + timedelta(hours=3 * i)
        kp = pattern[i % 24]
        observed = "observed" if t <= current else "predicted"
        entries.append(KpEntry(
            time_tag=t.strftime("%Y-%m-%dT%H:%M:%S"),
            kp=kp,
            observed=observed,
            noaa_scale=_noaa_scale(kp),
        ))
    return entries


def _default_ovation_grid():
    return [
        [65.5, -24.5, 12.4], [65.0, -22.0, 18.9], [64.0, -22.0, 15.3],
        [63.5, -19.5, 9.8], [64.5, -23.5, 21.2], [65.0, -16.0, 27.6],
        [64.0, -16.5, 22.4], [64.0, -13.0, 12.1], [65.5, -13.5, 19.8],
        [63.5, -21.0, 8.7], [64.5, -21.0, 14.6], [66.0, -19.0, 31.2],
        [64.5, -19.5, 17.0], [65.0, -18.0, 24.3], [64.0, -20.0, 11.5],
        [63.5, -24.0, 6.4], [65.0, -21.0, 20.1], [64.2, -22.0, 18.9],
    ]


def _default_calendar_events():
    return {
        "primary": [
            CalendarEvent(
                id="ev-dentist", summary="Dentist appointment", description=None,
                location="Reykjavík clinic", start="2026-08-20T10:00:00+00:00",
                end="2026-08-20T11:00:00+00:00", all_day=False, transparency="opaque",
                status="confirmed", event_type="default", i_cal_uid="ev-dentist@google.com",
                html_link="https://www.google.com/calendar/event?eid=ev-dentist",
            ),
            CalendarEvent(
                id="ev-client-call", summary="Client call", description="Weekly sync",
                location=None, start="2026-08-24T09:00:00+00:00",
                end="2026-08-24T10:30:00+00:00", all_day=False, transparency="opaque",
                status="confirmed", event_type="default", i_cal_uid="ev-client-call@google.com",
                html_link="https://www.google.com/calendar/event?eid=ev-client-call",
            ),
            CalendarEvent(
                id="ev-focus", summary="Deep work", description="Focus block",
                location=None, start="2026-08-26T14:00:00+00:00",
                end="2026-08-26T16:00:00+00:00", all_day=False, transparency="opaque",
                status="confirmed", event_type="focusTime", i_cal_uid="ev-focus@google.com",
                html_link="https://www.google.com/calendar/event?eid=ev-focus",
            ),
            CalendarEvent(
                id="ev-birthday", summary="Birthday brunch", description=None,
                location=None, start="2026-08-26T12:00:00+00:00",
                end="2026-08-26T13:30:00+00:00", all_day=False, transparency="opaque",
                status="confirmed", event_type="birthday", i_cal_uid="ev-birthday@google.com",
                html_link="https://www.google.com/calendar/event?eid=ev-birthday",
            ),
            CalendarEvent(
                id="ev-dinner", summary="Family dinner", description=None,
                location=None, start="2026-08-29T18:00:00+00:00",
                end="2026-08-29T20:00:00+00:00", all_day=False, transparency="opaque",
                status="confirmed", event_type="default", i_cal_uid="ev-dinner@google.com",
                html_link="https://www.google.com/calendar/event?eid=ev-dinner",
            ),
            CalendarEvent(
                id="ev-pto", summary="PTO - Fjord hike", description=None,
                location=None, start="2026-08-31", end="2026-09-01", all_day=True,
                transparency="opaque", status="confirmed", event_type="outOfOffice",
                i_cal_uid="ev-pto@google.com", html_link="https://www.google.com/calendar/event?eid=ev-pto",
            ),
        ]
    }


def _default_road_segments():
    return [
        RoadCondition(
            id_butur=904180010, short_name="Þingv.-Uxahryggir",
            full_name="Kaldadalsvegur: Þingvellir - Uxahryggir", surface="HALKUBLETTIR",
            additional="ELJAGANGUR", description_en="Spots of ice/snowshowers", works=None,
            axle_limit=None, plow_rule="6X", recorded_at="2019-02-18T12:10:59Z",
            generated_at="2019-02-18T12:30:31Z",
        ),
        RoadCondition(
            id_butur=904130010, short_name="F208 Landmannalaugar",
            full_name="Landmannalaugavegur: F208", surface="FAERT_FJALLABILUM",
            additional="OTHEKKT", description_en="Passable by mountain vehicles", works=None,
            axle_limit=None, plow_rule="VOR_HAUST", recorded_at="2026-08-25T09:00:00Z",
            generated_at="2026-08-25T09:05:00Z",
        ),
        RoadCondition(
            id_butur=904140010, short_name="Vík - Kirkjubæjarklaustur",
            full_name="Þykkvabæjarvegur: Vík - Kirkjubæjarklaustur", surface="GREIDFAERT",
            additional="", description_en="Passable", works=None, axle_limit=None,
            plow_rule=None, recorded_at="2026-08-25T08:30:00Z", generated_at="2026-08-25T08:40:00Z",
        ),
        RoadCondition(
            id_butur=904120010, short_name="Reykjavík - Þingvellir",
            full_name="Þingvallavegur: Reykjavík - Þingvellir", surface="GREIDFAERT",
            additional="", description_en="Passable", works=None, axle_limit=None,
            plow_rule=None, recorded_at="2026-08-25T08:35:00Z", generated_at="2026-08-25T08:45:00Z",
        ),
        RoadCondition(
            id_butur=904190010, short_name="Öræfavegur",
            full_name="Öræfavegur: Skaftafell - Höfn", surface="HALKA",
            additional="SKAFRENNINGUR", description_en="Slippery", works=None,
            axle_limit=None, plow_rule=None, recorded_at="2026-08-25T08:50:00Z",
            generated_at="2026-08-25T09:00:00Z",
        ),
    ]


def _default_road_points():
    return [
        RoadCondition(
            id_punktur=101, lat=64.1, lng=-21.3, condition="VEGAVINNA",
            description_en="Road works", note_en="Crew on site", valid_until="2019-02-18T16:00:00Z",
        ),
        RoadCondition(
            id_punktur=202, lat=63.9, lng=-19.0, condition="VATNASKEMMDIR",
            description_en="Flood damage", note_en="Damaged surface", valid_until="2026-08-28T12:00:00Z",
        ),
        RoadCondition(
            id_punktur=303, lat=64.9, lng=-23.3, condition="STEINKAST",
            description_en="Rockfall risk", note_en="Caution", valid_until="2026-08-27T18:00:00Z",
        ),
    ]


class IcelandTripPlannerState(BaseModel):
    """Top-level workspace state; every field defaults so {} is a valid config."""

    current_time: str = Field(default="2026-08-25T16:53:00Z", description="Simulated current time (ISO-8601).")
    photo_sites: Dict[str, PhotoSite] = Field(default_factory=_default_photo_sites, description="Seeded PhotoSites keyed by id.")
    imo_stations: Dict[int, IMOStation] = Field(default_factory=_default_imo_stations, description="IMO weather stations keyed by id.")
    seabird_calendar: List[SeabirdSpecies] = Field(default_factory=_default_seabird_calendar, description="Seabird species-season table.")
    kp_forecast: List[KpEntry] = Field(default_factory=_default_kp_forecast, description="NOAA SWPC 3-hourly Kp series.")
    ovation_grid: List[List[float]] = Field(default_factory=_default_ovation_grid, description="OVATION grid rows [lat, lng, probability].")
    calendar_events: Dict[str, List[CalendarEvent]] = Field(default_factory=_default_calendar_events, description="Calendar events keyed by calendar id.")
    road_segments: List[RoadCondition] = Field(default_factory=_default_road_segments, description="Vegagerdin road segment records.")
    road_points: List[RoadCondition] = Field(default_factory=_default_road_points, description="Vegagerdin road point records.")
    trip_windows: List[TripWindow] = Field(default_factory=list, description="TripWindows in creation order.")
    itinerary_entries: List[ItineraryEntry] = Field(default_factory=list, description="ItineraryEntries in creation order.")
    next_window_id: int = Field(default=1, ge=0, description="Counter for deterministic window id suffixes.")
    next_entry_id: int = Field(default=1, ge=0, description="Counter for deterministic itinerary entry ids.")


DATABASE_SCHEMA = [
    PhotoSite,
    IMOStation,
    SeabirdSpecies,
    HourInterval,
    GoldenHour,
    BlueHour,
    SolarPosition,
    SunTimes,
    KpEntry,
    AuroraForecast,
    WeatherForecast,
    RoadCondition,
    CalendarEvent,
    TripWindow,
    ItineraryEntry,
    IcelandTripPlannerState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class IcelandPhotoTripPlanner:
    """Iceland photography trip-planning workspace."""

    def __init__(self, config: dict):
        self.config = IcelandTripPlannerState(**config)

    # ---- private helpers --------------------------------------------------

    def _site(self, site_id):
        return self.config.photo_sites.get(site_id)

    def _sample_ovation(self, lat, lng):
        best = None
        best_dist = None
        for row in self.config.ovation_grid:
            d = ((row[0] - lat) ** 2 + (row[1] - lng) ** 2) ** 0.5
            if best_dist is None or d < best_dist:
                best_dist = d
                best = row[2]
        if best is None or best_dist > 3.0:
            return None
        return round(best, 1)

    def _is_blocking(self, ce):
        if ce.status == "cancelled":
            return False
        if ce.event_type == "birthday":
            return False
        if ce.transparency == "transparent":
            return False
        return True

    def _event_interval(self, ce):
        if ce.all_day:
            s = datetime.combine(date.fromisoformat(ce.start), time(0, 0), tzinfo=timezone.utc)
            e = datetime.combine(date.fromisoformat(ce.end), time(0, 0), tzinfo=timezone.utc)
        else:
            s = _parse_dt(ce.start)
            e = _parse_dt(ce.end)
        return s, e

    def _calendar_conflicts(self, calendar_id, sd, ed):
        cal = self.config.calendar_events.get(calendar_id)
        if cal is None:
            return []
        trip_start = datetime.combine(sd, time(0, 0), tzinfo=timezone.utc)
        trip_end = datetime.combine(ed + timedelta(days=1), time(0, 0), tzinfo=timezone.utc)
        conflicts = []
        for ce in cal:
            if not self._is_blocking(ce):
                continue
            s, e = self._event_interval(ce)
            if e > trip_start and s < trip_end:
                conflicts.append(ce)
        return conflicts

    def _max_kp_in_range(self, sd, ed):
        start_dt = datetime.combine(sd, time(0, 0), tzinfo=timezone.utc)
        end_dt = datetime.combine(ed + timedelta(days=1), time(0, 0), tzinfo=timezone.utc)
        vals = []
        for entry in self.config.kp_forecast:
            try:
                t = _parse_dt(entry.time_tag)
            except ValueError:
                continue
            if start_dt <= t < end_dt:
                vals.append(entry.kp)
        return max(vals) if vals else None

    def _darkest_night(self, site, sd, ed):
        best = None
        for i in range((ed - sd).days + 1):
            d = sd + timedelta(days=i)
            cur = compute_sun_times(d.isoformat(), site.lat, site.lng, "Atlantic/Reykjavik", 0)
            nxt = compute_sun_times((d + timedelta(days=1)).isoformat(), site.lat, site.lng, "Atlantic/Reykjavik", 0)
            ae = cur["astronomical_twilight_end"]
            ab = nxt["astronomical_twilight_begin"]
            if ae and ab:
                try:
                    hours = (_parse_dt(ab) - _parse_dt(ae)).total_seconds() / 3600.0
                except ValueError:
                    hours = 0.0
                if hours >= 1.0:
                    illum = cur.get("moon_illumination")
                    if best is None or hours > best[0] or (
                        abs(hours - best[0]) < 1e-9
                        and illum is not None
                        and (best[1] is None or illum < best[1])
                    ):
                        best = (hours, illum, d.isoformat())
        return best

    def _darkness_hours_forecast(self, lat, lng):
        cur = _parse_dt(self.config.current_time)
        sd = cur.date()
        for i in range(4):
            d = sd + timedelta(days=i)
            cur_d = compute_sun_times(d.isoformat(), lat, lng, "Atlantic/Reykjavik", 0)
            nxt_d = compute_sun_times((d + timedelta(days=1)).isoformat(), lat, lng, "Atlantic/Reykjavik", 0)
            ae = cur_d["astronomical_twilight_end"]
            ab = nxt_d["astronomical_twilight_begin"]
            if ae and ab:
                try:
                    hours = (_parse_dt(ab) - _parse_dt(ae)).total_seconds() / 3600.0
                except ValueError:
                    continue
                if hours > 0:
                    return round(hours, 2)
        return None

    def _gen_forecast_entries(self, station_id):
        rng = random.Random(f"imo-forecast-{station_id}-{self.config.current_time}")
        cur = _parse_dt(self.config.current_time)
        start = datetime.combine(cur.date() - timedelta(days=2), time(0, 0), tzinfo=timezone.utc)
        end = datetime.combine(cur.date() + timedelta(days=4), time(0, 0), tzinfo=timezone.utc)
        dirs = ["N", "NNA", "NA", "ANA", "A", "ASA", "SA", "SSA", "S", "SSV", "SV", "VSV", "V", "VNV", "NV", "NNV"]
        descs = ["Clear", "Partly cloudy", "Cloudy", "Drizzle", "Rain", "Snow showers", "Fog"]
        entries = []
        t = start
        while t < end:
            temp = 8.0 + rng.uniform(-4, 7)
            cloud = int(rng.uniform(0, 100))
            pres = int(985 + rng.uniform(0, 30))
            rh = int(55 + rng.uniform(0, 40))
            fx = int(rng.uniform(2, 14))
            fg = int(fx + rng.uniform(1, 6))
            vis = int(rng.uniform(5, 60))
            rain = round(rng.uniform(0, 2.5), 1)
            td = round(temp - 4 + rng.uniform(-2, 2), 1)
            entries.append({
                "time": _fmt_dt(t),
                "T": f"{temp:.1f}",
                "W": rng.choice(descs),
                "N": f"{cloud}",
                "P": f"{pres}",
                "RH": f"{rh}",
                "FX": f"{fx}",
                "FG": f"{fg}",
                "D": rng.choice(dirs),
                "V": f"{vis}",
                "R": f"{rain}",
                "TD": f"{td}",
                "SED": "",
                "SND": "",
            })
            t += timedelta(hours=3)
        return entries

    def _gen_observation_entry(self, station):
        rng = random.Random(f"imo-obs-{station.id}-{self.config.current_time}")
        dirs = ["N", "NNA", "NA", "ANA", "A", "ASA", "SA", "SSA", "S", "SSV", "SV", "VSV", "V", "VNV", "NV", "NNV"]
        descs = ["Clear", "Partly cloudy", "Cloudy", "Drizzle", "Rain", "Snow showers", "Fog"]
        cur = _parse_dt(self.config.current_time)
        t = cur.replace(minute=0, second=0, microsecond=0)
        temp = round(8.0 + rng.uniform(-4, 7), 1)
        return {
            "time": t.strftime("%Y-%m-%d %H:%M:%S"),
            "D": rng.choice(dirs),
            "F": str(rng.randint(2, 6)),
            "FG": str(rng.randint(5, 12)),
            "FX": str(rng.randint(2, 10)),
            "N": str(int(rng.uniform(0, 100))),
            "P": str(int(985 + rng.uniform(0, 30))),
            "R": f"{rng.uniform(0, 2):.1f}",
            "RH": str(int(55 + rng.uniform(0, 40))),
            "RTE": "",
            "SED": "",
            "SNC": "",
            "SND": "",
            "T": f"{temp}",
            "TD": f"{round(temp - 4 + rng.uniform(-2, 2), 1)}",
            "V": str(int(rng.uniform(5, 60))),
            "W": rng.choice(descs),
            "err": "",
            "id": str(station.id),
            "link": f"http://www.vedur.is/vedur/athuganir/kort/hofudborgarsvaedid/#group=100&station={station.id}",
            "name": station.name,
            "valid": "1",
        }

    def _weather_mean_in_range(self, station_id, sd, ed):
        entries = self._gen_forecast_entries(station_id)
        start_dt = datetime.combine(sd, time(0, 0), tzinfo=timezone.utc)
        end_dt = datetime.combine(ed + timedelta(days=1), time(0, 0), tzinfo=timezone.utc)
        vals = []
        for e in entries:
            try:
                t = _parse_dt(e["time"])
            except ValueError:
                continue
            if start_dt <= t < end_dt:
                n = e.get("N")
                if n not in (None, ""):
                    try:
                        vals.append(float(n))
                    except ValueError:
                        pass
        if not vals:
            return None
        return round(sum(vals) / len(vals), 1)

    def _seabird_site_score(self, site, sd, ed):
        row = self.config.seabird_calendar[0]  # Atlantic Puffin
        year = sd.year
        arrival = date(year, int(row.arrival_start[:2]), int(row.arrival_start[3:]))
        departure = date(year, int(row.departure_end[:2]), int(row.departure_end[3:]))
        peak_start = date(year, int(row.peak_start[:2]), int(row.peak_start[3:]))
        peak_end = date(year, int(row.peak_end[:2]), int(row.peak_end[3:]))
        trip_days = (ed - sd).days + 1
        days_in_season = 0
        days_in_peak = 0
        for i in range(trip_days):
            d = sd + timedelta(days=i)
            if arrival <= d <= departure:
                days_in_season += 1
                if peak_start <= d <= peak_end:
                    days_in_peak += 1
        share = days_in_season / trip_days if trip_days else 0.0
        weighted = days_in_peak + 0.5 * (days_in_season - days_in_peak)
        score = round(100 * weighted / trip_days) if trip_days else 0
        return share, score

    def _road_condition_current(self, seg):
        """Return True when a Vegagerdin segment is fresh and published in refresh hours.

        Refresh hours are 07:00-22:00 (1 Oct-30 Apr) and 08:00-16:00 (1 May-30 Sep);
        generated_at must be within ROAD_FRESHNESS_MINUTES of current_time.
        """
        gen = seg.generated_at
        if not gen:
            return False
        try:
            gen_dt = _parse_dt(gen)
        except ValueError:
            return False
        cur = _parse_dt(self.config.current_time)
        age_minutes = (cur - gen_dt).total_seconds() / 60.0
        if age_minutes < 0 or age_minutes > ROAD_FRESHNESS_MINUTES:
            return False
        if 5 <= gen_dt.month <= 9:
            start_h, end_h = 8, 16
        else:
            start_h, end_h = 7, 22
        if gen_dt.hour < start_h or gen_dt.hour >= end_h:
            return False
        return True

    def _road_surface_for_site(self, site):
        name = site.name.lower()
        for seg in self.config.road_segments:
            if not self._road_condition_current(seg):
                continue
            hay = ((seg.full_name or "") + " " + (seg.short_name or "")).lower()
            if site.id.lower() in hay or name in hay:
                return seg.surface
        return None

    def _f_road_in_season(self, sd, ed):
        for i in range((ed - sd).days + 1):
            m = (sd + timedelta(days=i)).month
            if 6 <= m <= 9:
                return True
        return False

    def _event_to_google(self, ce):
        if ce.all_day:
            start = {"date": ce.start}
            end = {"date": ce.end}
        else:
            start = {"dateTime": ce.start}
            end = {"dateTime": ce.end}
        return {
            "id": ce.id,
            "status": ce.status,
            "summary": ce.summary,
            "description": ce.description,
            "location": ce.location,
            "iCalUID": ce.i_cal_uid,
            "htmlLink": ce.html_link,
            "transparency": ce.transparency,
            "start": start,
            "end": end,
            "eventType": ce.event_type,
        }

    # ---- discovery tools --------------------------------------------------

    @tool
    def list_photo_sites(self, region: Optional[str] = None, tag: Optional[str] = None,
                         seabird_colony: Optional[bool] = None) -> dict:
        """List seeded PhotoSites, optionally filtered by region/tag/colony.

        Args:
            region: Exact region name to filter by.
            tag: Tag that must be present on the site.
            seabird_colony: Filter to sites with this seabird_colony value.

        Returns:
            Dictionary with an items list of PhotoSite objects.
        """
        if region is not None and region not in REGIONS:
            return {"error": "invalid_region", "message": "Unknown region"}
        items = []
        for sid in sorted(self.config.photo_sites.keys()):
            site = self.config.photo_sites[sid]
            if region is not None and site.region != region:
                continue
            if tag is not None and tag not in site.tags:
                continue
            if seabird_colony is not None and site.seabird_colony != seabird_colony:
                continue
            items.append(site.model_dump())
        return {"items": items}

    @tool
    def get_photo_site(self, site_id: str) -> dict:
        """Return the full PhotoSite detail for a known id.

        Args:
            site_id: PhotoSite id, from list_photo_sites.

        Returns:
            The PhotoSite object, or a refusal when the id is unknown.
        """
        site = self._site(site_id)
        if site is None:
            return {"error": "not_found", "message": "Unknown PhotoSite id"}
        return site.model_dump()

    @tool
    def list_imo_stations(self, active: bool = True, station_type: str = "sj") -> dict:
        """List active IMO automatic weather stations.

        Args:
            active: Only return active stations.
            station_type: Station type filter, e.g. sj.

        Returns:
            Dictionary with an items list of station records.
        """
        items = []
        for sid in sorted(self.config.imo_stations.keys()):
            st = self.config.imo_stations[sid]
            if active and not st.active:
                continue
            if st.station_type != station_type:
                continue
            items.append({"id": st.id, "name": st.name, "lat": st.lat, "lng": st.lng, "station_type": st.station_type})
        return {"items": items}

    @tool
    def search_road_route(self, query: Optional[str] = None) -> dict:
        """Discover Vegagerdin segment IdButur values from a route name.

        Args:
            query: Text searched against short_name/full_name.

        Returns:
            Dictionary with a matches list of segment identifiers.
        """
        q = (query or "").strip().lower()
        matches = []
        for seg in self.config.road_segments:
            if not q:
                matches.append(seg)
            elif q in (seg.short_name or "").lower() or q in (seg.full_name or "").lower():
                matches.append(seg)
        matches.sort(key=lambda s: s.id_butur or 0)
        return {
            "matches": [
                {"id_butur": s.id_butur, "short_name": s.short_name, "full_name": s.full_name}
                for s in matches
            ]
        }

    @tool
    def list_calendar_events(self, calendar_id: str = "primary", time_min: Optional[str] = None,
                             time_max: Optional[str] = None, single_events: bool = True,
                             event_types: Optional[List[str]] = None, q: Optional[str] = None,
                             order_by: str = "startTime", max_results: int = 250) -> dict:
        """Read the user's Google Calendar events over a time range.

        Args:
            calendar_id: Calendar id; defaults to primary.
            time_min: RFC3339 lower bound for event start, or null.
            time_max: RFC3339 upper bound for event start, or null.
            single_events: Expand recurring events into instances.
            event_types: Filter by eventType values.
            q: Free-text search over summary/description/location.
            order_by: Sort order; startTime for instant events.
            max_results: Maximum number of events per page.

        Returns:
            The Google Calendar events.list envelope with mapped items.
        """
        cal = self.config.calendar_events.get(calendar_id)
        if cal is None:
            return {"error": "invalid_calendar", "message": "Calendar not found"}
        items = list(cal)
        if event_types:
            ets = set(event_types)
            items = [ce for ce in items if ce.event_type in ets]
        if q:
            ql = q.lower()
            items = [
                ce for ce in items
                if ql in (ce.summary or "").lower()
                or (ce.description and ql in ce.description.lower())
                or (ce.location and ql in ce.location.lower())
            ]
        if time_min is not None:
            tmin = _parse_dt(time_min)
            items = [ce for ce in items if self._event_interval(ce)[0] >= tmin]
        if time_max is not None:
            tmax = _parse_dt(time_max)
            items = [ce for ce in items if self._event_interval(ce)[0] < tmax]
        items.sort(key=lambda ce: self._event_interval(ce)[0])
        total = len(items)
        truncated = total > max_results
        items = items[:max_results]
        return {
            "kind": "calendar#events",
            "etag": '"mock-etag"',
            "summary": calendar_id,
            "timeZone": "Atlantic/Reykjavik",
            "accessRole": "owner",
            "defaultReminders": [{"method": "popup", "minutes": 10}],
            "nextPageToken": "CJKH-mock-page-token" if truncated else None,
            "nextSyncToken": '"mock-sync-token"',
            "items": [self._event_to_google(ce) for ce in items],
        }

    # ---- timing research tools --------------------------------------------

    @tool
    def get_sun_times(self, lat: float, lng: float, date: Optional[str] = None,
                      date_start: Optional[str] = None, date_end: Optional[str] = None,
                      tz: Optional[str] = None, time_format: str = "iso8601") -> dict:
        """Return authoritative sunrise/sunset/twilight/moon data for a point.

        Args:
            lat: Latitude, -90 to 90.
            lng: Longitude, -180 to 180.
            date: Single date YYYY-MM-DD.
            date_start: Range start YYYY-MM-DD.
            date_end: Range end YYYY-MM-DD.
            tz: IANA timezone override, or null for source default.
            time_format: Output time format; iso8601 by default.

        Returns:
            One SunTimes object, or a range object with days.
        """
        if lat < -90 or lat > 90:
            return {"error": "invalid_lat", "message": "lat must be between -90 and 90"}
        if lng < -180 or lng > 180:
            return {"error": "invalid_lng", "message": "lng must be between -180 and 180"}
        tzid = tz if tz else "Atlantic/Reykjavik"
        if tzid not in TZ_OFFSETS:
            return {"error": "invalid_tz", "message": "Unknown IANA timezone"}
        offset = TZ_OFFSETS[tzid]
        if time_format not in ("iso8601", "24hour"):
            time_format = "iso8601"
        if date is not None:
            try:
                _Date.fromisoformat(date)
            except ValueError:
                return {"error": "invalid_date", "message": "date must be YYYY-MM-DD"}
            return compute_sun_times(date, lat, lng, tzid, offset, time_format)
        if date_start is not None or date_end is not None:
            if date_start is None or date_end is None:
                return {"error": "invalid_date", "message": "date_start and date_end must both be provided"}
            try:
                ds = _Date.fromisoformat(date_start)
                de = _Date.fromisoformat(date_end)
            except ValueError:
                return {"error": "invalid_date", "message": "dates must be YYYY-MM-DD"}
            if ds > de:
                return {"error": "invalid_date", "message": "date_start must be before or equal date_end"}
            num_days = (de - ds).days + 1
            if num_days > 366:
                return {"error": "invalid_date", "message": "date range must be at most 366 days"}
            days = [
                compute_sun_times((ds + timedelta(days=i)).isoformat(), lat, lng, tzid, offset, time_format)
                for i in range(num_days)
            ]
            return {"tzid": tzid, "lat": lat, "lng": lng, "days": days}
        return {"error": "invalid_date", "message": "date or date_start/date_end is required"}

    @tool
    def get_aurora_forecast(self, site_id: str, lat: float, lng: float) -> dict:
        """Return NOAA SWPC Kp forecast, OVATION site probability, and darkness hours.

        Args:
            site_id: Known PhotoSite id, from list_photo_sites/get_photo_site.
            lat: Latitude for OVATION grid sampling.
            lng: Longitude for OVATION grid sampling.

        Returns:
            An AuroraForecast object.
        """
        site = self._site(site_id)
        if site is None:
            return {"error": "not_found", "message": "Unknown PhotoSite id"}
        prob = self._sample_ovation(lat, lng)
        darkness = self._darkness_hours_forecast(lat, lng)
        return {
            "generated": self.config.current_time,
            "kp_series": [e.model_dump() for e in self.config.kp_forecast],
            "site_probability": prob,
            "darkness_hours": darkness,
        }

    @tool
    def get_seabird_calendar(self, species: Optional[str] = None, site_id: Optional[str] = None) -> dict:
        """Return the seeded seabird species-season table.

        Args:
            species: Species name filter, e.g. Atlantic Puffin.
            site_id: Validates that the site is a seabird colony.

        Returns:
            Dictionary with a species list of season rows.
        """
        if site_id is not None:
            site = self._site(site_id)
            if site is None or not site.seabird_colony:
                return {"error": "not_a_colony", "message": "site_id does not reference a seabird colony"}
        rows = self.config.seabird_calendar
        if species is not None:
            rows = [r for r in rows if r.species == species]
        return {"species": [r.model_dump() for r in rows]}

    # ---- logistics tools ---------------------------------------------------

    @tool
    def get_weather_forecast(self, station_id: int, lang: str = "en") -> dict:
        """Return IMO forecast entries for a station.

        Args:
            station_id: IMO station id, from list_imo_stations or PhotoSite.imo_station_id.
            lang: Language for weather descriptions.

        Returns:
            A WeatherForecast object.
        """
        station = self.config.imo_stations.get(station_id)
        if station is None:
            return {"error": "station_not_found", "message": "Unknown IMO station_id"}
        entries = self._gen_forecast_entries(station_id)
        cur = _parse_dt(self.config.current_time)
        published = cur.replace(minute=0, second=0, microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
        return {
            "station_id": station_id,
            "station_name": station.name,
            "published": published,
            "entries": entries,
        }

    @tool
    def get_weather_observations(self, station_id: int, lang: str = "en") -> dict:
        """Return the latest IMO observation for a station.

        Args:
            station_id: IMO station id, from list_imo_stations or PhotoSite.imo_station_id.
            lang: Language for weather descriptions.

        Returns:
            A WeatherForecast object with a single current observation entry.
        """
        station = self.config.imo_stations.get(station_id)
        if station is None:
            return {"error": "station_not_found", "message": "Unknown IMO station_id"}
        entry = self._gen_observation_entry(station)
        return {
            "station_id": station_id,
            "station_name": station.name,
            "published": entry["time"],
            "entries": [entry],
        }

    @tool
    def get_road_conditions(self, scope: str = "segment", route_query: Optional[str] = None) -> dict:
        """Return Vegagerdin road segment or point conditions.

        Args:
            scope: segment or point.
            route_query: IdButur or route-name fragment; segment scope only.

        Returns:
            Dictionary with an items list of RoadCondition records.
        """
        if scope not in ("segment", "point"):
            return {"error": "invalid_scope", "message": "scope must be segment or point"}
        if scope == "point":
            return {"items": [p.model_dump() for p in self.config.road_points]}
        items = list(self.config.road_segments)
        if route_query is not None:
            rq = str(route_query).strip()
            ql = rq.lower()
            items = [
                seg for seg in items
                if (rq.isdigit() and seg.id_butur == int(rq))
                or (ql and (ql in (seg.short_name or "").lower() or ql in (seg.full_name or "").lower()))
            ]
        items.sort(key=lambda s: s.id_butur or 0)
        return {"items": [s.model_dump() for s in items]}

    @tool
    def find_free_windows(self, start_date: str, end_date: str, min_duration_hours: float,
                          calendar_id: str = "primary") -> dict:
        """Find contiguous unblocked time blocks long enough for a trip.

        Args:
            start_date: Range start YYYY-MM-DD.
            end_date: Range end YYYY-MM-DD.
            min_duration_hours: Minimum free-block duration in hours.
            calendar_id: Calendar id; defaults to primary.

        Returns:
            Dictionary with a windows list of free time blocks.
        """
        try:
            sd = date.fromisoformat(start_date)
            ed = date.fromisoformat(end_date)
        except ValueError:
            return {"error": "invalid_range", "message": "start_date must be before end_date and min_duration_hours must be positive"}
        if sd >= ed or min_duration_hours <= 0:
            return {"error": "invalid_range", "message": "start_date must be before end_date and min_duration_hours must be positive"}
        cal = self.config.calendar_events.get(calendar_id)
        if cal is None:
            return {"error": "invalid_calendar", "message": "Calendar not found"}
        trip_start = datetime.combine(sd, time(0, 0), tzinfo=timezone.utc)
        trip_end = datetime.combine(ed + timedelta(days=1), time(0, 0), tzinfo=timezone.utc)
        blocked = []
        for ce in cal:
            if not self._is_blocking(ce):
                continue
            s, e = self._event_interval(ce)
            if e <= trip_start or s >= trip_end:
                continue
            blocked.append((max(s, trip_start), min(e, trip_end)))
        blocked.sort()
        merged = []
        for s, e in blocked:
            if merged and s <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], e))
            else:
                merged.append((s, e))
        windows = []
        cursor = trip_start
        for s, e in merged:
            if s > cursor:
                dur = (s - cursor).total_seconds() / 3600.0
                if dur >= min_duration_hours - 1e-9:
                    windows.append({"start": _fmt_dt(cursor), "end": _fmt_dt(s), "duration_hours": round(dur, 2)})
            cursor = max(cursor, e)
        if trip_end > cursor:
            dur = (trip_end - cursor).total_seconds() / 3600.0
            if dur >= min_duration_hours - 1e-9:
                windows.append({"start": _fmt_dt(cursor), "end": _fmt_dt(trip_end), "duration_hours": round(dur, 2)})
        return {"start_date": start_date, "end_date": end_date, "min_duration_hours": min_duration_hours, "windows": windows}

    # ---- planning tools ----------------------------------------------------

    @tool
    def evaluate_window(self, start_date: str, end_date: str, site_ids: List[str],
                        priorities: Optional[Dict[str, float]] = None,
                        calendar_id: str = "primary") -> dict:
        """Score a candidate trip window and persist an evaluated TripWindow.

        Args:
            start_date: Trip start date YYYY-MM-DD.
            end_date: Trip end date YYYY-MM-DD.
            site_ids: PhotoSite ids to include.
            priorities: Weights for aurora, seabirds, golden_hour, weather, calendar.
            calendar_id: Calendar id for conflict detection.

        Returns:
            Evaluation body with score, components, notes, conflicts, and per_site raw inputs.
        """
        try:
            sd = date.fromisoformat(start_date)
            ed = date.fromisoformat(end_date)
        except ValueError:
            return {"error": "invalid_range", "message": "dates must be YYYY-MM-DD"}
        if sd > ed:
            return {"error": "invalid_range", "message": "start_date must be before or equal end_date"}
        if not site_ids:
            return {"error": "invalid_site", "message": "One or more site_ids are unknown"}
        for sid in site_ids:
            if sid not in self.config.photo_sites:
                return {"error": "invalid_site", "message": "One or more site_ids are unknown"}
        weights = dict(DEFAULT_PRIORITIES)
        if priorities:
            for k, v in priorities.items():
                if k in weights:
                    weights[k] = float(v)
        if any(v < 0 for v in weights.values()):
            return {"error": "invalid_priorities", "message": "priorities must be non-negative"}
        total_w = sum(weights.values())
        if total_w <= 0:
            return {"error": "invalid_priorities", "message": "priorities must sum to more than 0"}
        norm = {k: round(v / total_w, 6) for k, v in weights.items()}

        notes = []
        per_site = {}
        gated = set()
        site_aurora = {}
        site_golden = {}
        site_weather = {}
        colony_sites = []
        trip_days = (ed - sd).days + 1

        for sid in site_ids:
            site = self.config.photo_sites[sid]
            entry = {}

            road = self._road_surface_for_site(site)
            f_road = "f_road" in site.tags
            governing = road if road is not None else ("OTHEKKT" if f_road else None)
            if governing is not None:
                entry["road_surface"] = governing
            if f_road:
                if governing in ROAD_BLOCKING:
                    gated.add(sid)
                    notes.append(f"{site.name} F-road is {governing} - site gated")
                elif not self._f_road_in_season(sd, ed):
                    gated.add(sid)
                    notes.append(f"{site.name} F-road season closed (outside Jun-Sep) - site gated")
                elif governing in ROAD_CAUTION:
                    notes.append(f"{site.name} F-road requires caution ({governing})")

            darkest = self._darkest_night(site, sd, ed)
            if darkest is None:
                entry["darkest_night"] = None
                entry["night_hours"] = 0.0
                entry["moon_illumination"] = None
            else:
                entry["darkest_night"] = darkest[2]
                entry["night_hours"] = round(darkest[0], 2)
                entry["moon_illumination"] = None if darkest[1] is None else round(darkest[1], 2)
            ov = self._sample_ovation(site.lat, site.lng)
            entry["ovation_probability"] = ov
            mkp = self._max_kp_in_range(sd, ed)
            entry["max_kp_3day"] = mkp

            if darkest is not None:
                nh = darkest[0]
                illum = darkest[1]
                darkness_factor = min(1.0, nh / 4.0)
                moon_factor = 1.0 if illum is None or illum <= 30 else max(0.2, 1.0 - (illum - 30) / 70.0 * 0.8)
                if ov is not None:
                    activity_factor = min(1.0, ov / 30.0)
                elif mkp is not None:
                    activity_factor = _kp_factor(mkp)
                else:
                    activity_factor = 0.5
                aurora_score = round(100 * darkness_factor * moon_factor * activity_factor)
            else:
                aurora_score = 0
            entry["aurora_score"] = aurora_score
            site_aurora[sid] = aurora_score

            total_gh = total_golden_minutes(site.lat, site.lng, sd, ed)
            entry["golden_hour_minutes"] = round(total_gh, 2)
            site_golden[sid] = total_gh

            if site.imo_station_id is not None:
                wm = self._weather_mean_in_range(site.imo_station_id, sd, ed)
                entry["weather_cloud_mean"] = wm
                site_weather[sid] = wm

            if site.seabird_colony:
                share, sscore = self._seabird_site_score(site, sd, ed)
                entry["puffin_window_share"] = round(share, 2)
                entry["seabird_score"] = sscore
                colony_sites.append((sid, sscore, share))

            per_site[sid] = entry

        active_aurora = [site_aurora[s] for s in site_ids if s not in gated]
        aurora = max(active_aurora) if active_aurora else 0

        best_golden = None
        for s in site_ids:
            if s in gated:
                continue
            smax = seasonal_max_golden_minutes(self.config.photo_sites[s].lat, self.config.photo_sites[s].lng)
            denom = smax * trip_days
            gs = round(100 * site_golden[s] / denom) if denom else 0
            gs = min(100, gs)
            if best_golden is None or gs > best_golden[1]:
                best_golden = (s, gs)
        golden_hour = best_golden[1] if best_golden else 0

        colony_active = [(sid, sc, sh) for (sid, sc, sh) in colony_sites if sid not in gated]
        if colony_active:
            seabirds = round(sum(sc for _, sc, _ in colony_active) / len(colony_active))
        else:
            seabirds = 50
            notes.append("No seabird colony sites in window - seabirds neutral 50")

        known_weather = [(s, v) for s, v in site_weather.items() if s not in gated and v is not None]
        if known_weather:
            weather = round(sum(v for _, v in known_weather) / len(known_weather))
            stations = sorted({self.config.photo_sites[s].imo_station_id for s, _ in known_weather})
            notes.append(f"Weather from IMO forecast for station(s) {stations}: mean cloud {weather}%")
        else:
            weather = 50
            notes.append("Weather unknown outside forecast horizon (neutral 50)")

        conflicts = self._calendar_conflicts(calendar_id, sd, ed)
        calendar_score = max(0, 100 - 25 * len(conflicts))
        if conflicts:
            notes.append(f"{len(conflicts)} opaque calendar conflict(s) in window")
        else:
            notes.append("No calendar conflicts in window")

        dark_sites = [s for s in site_ids if per_site[s]["darkest_night"] is not None]
        if dark_sites:
            best_s = max(dark_sites, key=lambda s: per_site[s]["night_hours"])
            d = per_site[best_s]
            notes.append(
                f"Astronomical darkness at {self.config.photo_sites[best_s].name} on {d['darkest_night']} "
                f"(night_hours={d['night_hours']}h, moon_illumination={d['moon_illumination']}%)"
            )
        else:
            notes.append("No astronomical darkness in window - aurora component zero")
        mkp_all = max(
            (per_site[s]["max_kp_3day"] for s in site_ids if per_site[s]["max_kp_3day"] is not None),
            default=None,
        )
        if mkp_all is not None and mkp_all >= 4:
            notes.append(f"SWPC predicts Kp={mkp_all} in window (G1 possible)")
        for sid, sscore, share in colony_sites:
            site = self.config.photo_sites[sid]
            if share <= 0:
                notes.append(f"Puffin season ends Aug 20 - {site.name} colony outside season")
            elif share >= 1:
                notes.append(f"{site.name} colony inside puffin peak")
            else:
                notes.append(f"{site.name} colony partially in puffin season (share={share})")

        components = {
            "aurora": aurora,
            "seabirds": seabirds,
            "golden_hour": golden_hour,
            "weather": weather,
            "calendar": calendar_score,
        }
        score = round(sum(components[k] * norm[k] for k in components))

        base = "w-" + start_date.replace("-", "")
        existing = {w.id for w in self.config.trip_windows}
        wid = base if base not in existing else f"{base}-{self.config.next_window_id}"
        self.config.next_window_id += 1
        window = TripWindow(
            id=wid, title="", start_date=start_date, end_date=end_date, status="evaluated",
            score=score, score_components=components, conflicts=list(conflicts),
            site_ids=list(site_ids), notes=notes, created_at=self.config.current_time,
        )
        self.config.trip_windows.append(window)

        return {
            "window_id": wid,
            "start_date": start_date,
            "end_date": end_date,
            "score": score,
            "priorities": norm,
            "components": components,
            "notes": notes,
            "conflicts": [c.model_dump() for c in window.conflicts],
            "per_site": per_site,
        }

    @tool
    def save_plan(self, title: str, start_date: str, end_date: str, site_ids: List[str],
                  notes: Optional[List[str]] = None) -> dict:
        """Turn the most recent matching evaluated TripWindow into a planned window.

        Args:
            title: Title for the planned trip.
            start_date: Trip start date YYYY-MM-DD; must match an evaluated window.
            end_date: Trip end date YYYY-MM-DD; must match an evaluated window.
            site_ids: Trip site ids; must match an evaluated window as a set.
            notes: Optional user notes to store on the planned window.

        Returns:
            The promoted TripWindow object.
        """
        target = None
        for w in reversed(self.config.trip_windows):
            if (
                w.status == "evaluated"
                and w.start_date == start_date
                and w.end_date == end_date
                and set(w.site_ids) == set(site_ids)
            ):
                target = w
                break
        if target is None:
            return {"error": "no_evaluated_window", "message": "No evaluated TripWindow matches those dates and sites"}
        target.status = "planned"
        target.title = title
        if notes is not None:
            target.notes = notes
        return target.model_dump()

    @tool
    def add_itinerary_entry(self, window_id: str, site_id: str, purpose: str,
                            start_time: str, end_time: str,
                            sun_event: Optional[str] = None) -> dict:
        """Attach a planned photo session to an existing TripWindow.

        Args:
            window_id: TripWindow id, from evaluate_window or list_plan.
            site_id: PhotoSite id already in the window's site_ids.
            purpose: aurora, golden_hour, seabirds, or volcanic.
            start_time: Session start ISO timestamp with offset.
            end_time: Session end ISO timestamp with offset.
            sun_event: Optional sun event label.

        Returns:
            The created ItineraryEntry object.
        """
        window = next((w for w in self.config.trip_windows if w.id == window_id), None)
        if window is None or window.status not in ("evaluated", "planned"):
            return {"error": "invalid_entry", "message": "window_id, site_id, or time range is invalid"}
        if site_id not in window.site_ids:
            return {"error": "invalid_entry", "message": "window_id, site_id, or time range is invalid"}
        if purpose not in PURPOSES:
            return {"error": "invalid_entry", "message": "window_id, site_id, or time range is invalid"}
        try:
            st = _parse_dt(start_time)
            en = _parse_dt(end_time)
        except ValueError:
            return {"error": "invalid_entry", "message": "window_id, site_id, or time range is invalid"}
        if en <= st:
            return {"error": "invalid_entry", "message": "window_id, site_id, or time range is invalid"}
        entry = ItineraryEntry(
            id=f"entry-{self.config.next_entry_id}",
            window_id=window_id,
            site_id=site_id,
            purpose=purpose,
            start_time=start_time,
            end_time=end_time,
            sun_event=sun_event,
            notes="",
        )
        self.config.next_entry_id += 1
        self.config.itinerary_entries.append(entry)
        return entry.model_dump()

    @tool
    def list_plan(self) -> dict:
        """Read all TripWindows and their ItineraryEntries.

        Returns:
            Dictionary with a windows list in creation order.
        """
        windows = []
        for w in self.config.trip_windows:
            wd = w.model_dump()
            wd["itinerary_entries"] = [
                e.model_dump() for e in self.config.itinerary_entries if e.window_id == w.id
            ]
            windows.append(wd)
        return {"windows": windows}

    @tool
    def remove_itinerary_entry(self, entry_id: str) -> dict:
        """Remove an ItineraryEntry by id.

        Args:
            entry_id: ItineraryEntry id, from add_itinerary_entry or list_plan.

        Returns:
            Dictionary confirming removal.
        """
        for i, e in enumerate(self.config.itinerary_entries):
            if e.id == entry_id:
                self.config.itinerary_entries.pop(i)
                return {"removed": True, "entry_id": entry_id}
        return {"error": "not_found", "message": "Unknown itinerary entry id"}

    @tool
    def clear_plan(self) -> dict:
        """Remove all TripWindows and ItineraryEntries.

        Returns:
            Dictionary confirming the clear and the number of windows removed.
        """
        count = len(self.config.trip_windows)
        self.config.trip_windows = []
        self.config.itinerary_entries = []
        return {"cleared": True, "windows_removed": count}


TOOL_CLASS = IcelandPhotoTripPlanner
