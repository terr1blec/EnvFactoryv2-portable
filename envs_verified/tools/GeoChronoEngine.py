"""GeoChronoEngine — mobility-GIS and spatiotemporal constraint analyst for VitaConcierge.

Owns the coordinate gazetteer, Haversine distance and ETA models, the weather and
statutory/lunar holiday calendars, and the multi-leg transfer buffer rules. It never
sells or holds inventory, reserves dining, stages deliveries, sets preferences or
commits calendars.
"""

import math
import re
from datetime import date as _date
from datetime import datetime, time, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

EARTH_RADIUS_KM = 6371.0088
RULE_SET_VERSION = "BR-2026.09"
DEFAULT_TIMEZONE = "Asia/Shanghai"
DEFAULT_CURRENT_TIME = "2026-09-24T01:00:00+00:00"

CATEGORIES = (
    "rail_station",
    "airport",
    "venue",
    "hotel",
    "restaurant",
    "pharmacy",
    "convenience",
    "landmark",
    "transit_stop",
)
MODES = ("rail", "road", "walk", "metro", "transit", "delivery")
EVENTS = ("RAINSTORM", "THUNDERSTORM", "TYPHOON", "HEAT", "FOG")
LEVEL_RANK = {"BLUE": 1, "YELLOW": 2, "ORANGE": 3, "RED": 4}

Category = Literal[
    "rail_station",
    "airport",
    "venue",
    "hotel",
    "restaurant",
    "pharmacy",
    "convenience",
    "landmark",
    "transit_stop",
]
TravelMode = Literal["rail", "road", "walk", "metro", "transit", "delivery"]
AlertLevel = Literal["BLUE", "YELLOW", "ORANGE", "RED"]
AlertEvent = Literal["RAINSTORM", "THUNDERSTORM", "TYPHOON", "HEAT", "FOG"]
AlertStatus = Literal["active", "cancelled"]
HolidayCode = Literal["PEAK_EVE", "MID_AUTUMN", "NATIONAL_DAY"]

BUFFER_RULES: List[dict] = [
    {
        "rule_code": "RAINSTORM_ROAD_BUFFER",
        "trigger": (
            "Non-cancelled RAINSTORM of level YELLOW or higher overlaps the road or "
            "delivery leg window and the destination area."
        ),
        "modes": ["road", "delivery"],
        "minutes": 15,
        "description": "Desk rainstorm road and delivery buffer.",
    },
    {
        "rule_code": "RAIL_STATION_EXIT",
        "trigger": "Rail arrival at a rail_station followed by a road handoff.",
        "modes": ["road"],
        "minutes": 15,
        "description": "Station exit and handoff buffer.",
    },
    {
        "rule_code": "RAIL_BOARDING",
        "trigger": "Rail departure from an origin rail_station.",
        "modes": ["rail"],
        "minutes": 15,
        "description": "Station presence and boarding buffer.",
    },
]


class _Refusal(Exception):
    """Internal control-flow exception turned into a public refusal envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _refusal_body(exc: "_Refusal") -> dict:
    error: Dict[str, str] = {"code": exc.code, "message": exc.message}
    if exc.field:
        error["field"] = exc.field
    return {"error": error}


def _norm(text: str) -> str:
    return " ".join(str(text).strip().casefold().split())


def _tokens(text: str) -> List[str]:
    cleaned = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", " ", str(text).casefold())
    return [tok for tok in cleaned.split() if tok]


def _score_place(q_norm: str, q_tokens: List[str], place: "Place") -> Tuple[float, str]:
    if q_norm == place.place_code.casefold():
        return 1.0, "exact_code"
    for text in (place.name, place.name_local, place.address_text):
        if q_norm == _norm(text):
            return 0.95, "exact_name"
    haystacks = [
        _norm(place.name),
        _norm(place.name_local),
        _norm(place.address_text),
        place.place_code.casefold(),
    ]
    matched = 0
    for tok in q_tokens:
        if any(tok in hay for hay in haystacks):
            matched += 1
    if matched == 0 or not q_tokens:
        return 0.0, "none"
    return min(0.9, matched / len(q_tokens)), "token_overlap"


# ---------------------------------------------------------------------------
# Entities
# ---------------------------------------------------------------------------


class Place(BaseModel):
    """Gazetteer coordinate authority for every distance, sweep, ETA and node."""

    place_code: str = Field(description="Stable gazetteer identifier such as SHA-HQ.")
    name: str = Field(description="Primary English place name.")
    name_local: str = Field(description="Local-language place name.")
    category: Category = Field(description="Closed Place category.")
    lat: float = Field(ge=-90.0, le=90.0, description="WGS-84 latitude in decimal degrees.")
    lon: float = Field(ge=-180.0, le=180.0, description="WGS-84 longitude in decimal degrees.")
    city: str = Field(description="City name used by area filters and weather matching.")
    admin_code: str = Field(description="Administrative code such as 330100 for Hangzhou.")
    address_text: str = Field(description="Human-readable address.")
    source: str = Field(description="Gazetteer provenance label.")
    coordinate_system: Literal["WGS84"] = Field(
        default="WGS84", description="Datum constant; no GCJ-02 or BD-09 conversion is offered."
    )
    updated_at: str = Field(description="ISO-8601 timestamp of the last gazetteer verification.")


class RouteLeg(BaseModel):
    """Mode-specific leg template and sole source of base durations and access buffers."""

    leg_code: str = Field(description="Stable leg identifier.")
    from_place_code: str = Field(description="Origin Place code.")
    to_place_code: str = Field(description="Destination Place code.")
    mode: TravelMode = Field(description="Closed travel mode.")
    base_duration_min: int = Field(ge=0, description="Base movement minutes before buffers.")
    access_buffer_min: int = Field(ge=0, description="Origin access or handoff minutes; 0 when none.")
    access_buffer_rule_code: Optional[str] = Field(
        default=None, description="Catalog rule code behind access_buffer_min, or null."
    )
    service_ref: Optional[str] = Field(
        default=None, description="Corridor or service-family label; dated services are supplied separately."
    )
    notes: str = Field(default="", description="Short operational note.")


class WeatherAlert(BaseModel):
    """CMA-style weather bulletin that can trigger the cataloged road and delivery buffer."""

    alert_id: str = Field(description="Stable bulletin identifier.")
    area_city: str = Field(description="City covered by the bulletin.")
    area_admin_code: str = Field(description="Administrative code matched to destination places.")
    event_code: AlertEvent = Field(description="Closed weather event.")
    level: AlertLevel = Field(description="CMA-style level ascending BLUE, YELLOW, ORANGE, RED.")
    valid_from: str = Field(description="ISO-8601 +08:00 start of validity.")
    valid_to: str = Field(description="ISO-8601 +08:00 end of validity.")
    headline: str = Field(description="One-line bulletin headline.")
    expected_effect: str = Field(description="Operational effect text.")
    issuer: str = Field(description="Bulletin source label.")
    status: AlertStatus = Field(description="Issuer state active or cancelled.")
    issued_at: str = Field(description="ISO-8601 timestamp when the bulletin was issued.")


class CalendarDayEntry(BaseModel):
    """Statutory or lunar holiday / peak-travel calendar row."""

    date: str = Field(description="Asia/Shanghai calendar date in YYYY-MM-DD form.")
    holiday_code: HolidayCode = Field(description="Holiday or peak code.")
    name: str = Field(description="Human-readable holiday or peak label.")
    is_statutory_holiday: bool = Field(description="True for a statutory public holiday.")
    is_peak_travel: bool = Field(description="True inside a seeded peak-travel window.")
    agency: str = Field(description="Calendar authority label.")
    note: str = Field(description="Caveat or advisory note.")


class ScheduleLeg(BaseModel):
    """One enriched leg of a backward schedule."""

    leg_code: str
    from_place_code: str
    to_place_code: str
    mode: TravelMode
    base_duration_min: int = Field(ge=0)
    access_buffer_min: int = Field(ge=0)
    total_duration_min: int = Field(ge=0)


class ScheduleNode(BaseModel):
    """Backward-pass time node at one place along the chain."""

    place_code: str
    latest_arrive_at: Optional[str] = None
    latest_process_start_at: Optional[str] = None
    latest_depart_at: Optional[str] = None
    outgoing_leg_code: Optional[str] = None
    access_buffer_min: int = Field(default=0, ge=0)


class ScheduleCandidate(BaseModel):
    """Dated service candidate evaluated against the derived bound."""

    service_ref: str
    depart_at: str
    arrive_at: str
    projected_deadline_arrival: str
    slack_min: int
    feasible: bool


class BackwardSchedule(BaseModel):
    """Versioned solved schedule proving the latest acceptable arrival."""

    schedule_id: str
    case_ref: str
    version: int = Field(ge=1)
    status: Literal["draft", "published", "superseded"]
    supersedes_schedule_id: Optional[str] = None
    anchor_place_code: str
    bound_place_code: str
    deadline_at: str
    leg_chain: List[ScheduleLeg] = Field(default_factory=list)
    nodes: List[ScheduleNode] = Field(default_factory=list)
    latest_arrival_at_bound: str
    candidates: List[ScheduleCandidate] = Field(default_factory=list)
    binding_leg_code: str
    feasible: bool
    alert_ids: List[str] = Field(default_factory=list)
    rule_set_version: str = RULE_SET_VERSION
    computed_at: str
    published_at: Optional[str] = None


class ArrivalBound(BaseModel):
    """Published, citable latest-arrival record consumed downstream."""

    bound_id: str
    case_ref: str
    place_code: str
    latest_arrive_at: str
    deadline_at: str
    buffer_total_min: int = Field(ge=0)
    schedule_id: str
    schedule_version: int = Field(ge=1)
    alert_ids: List[str] = Field(default_factory=list)
    status: Literal["published", "superseded"]
    supersedes_bound_id: Optional[str] = None
    superseded_by_bound_id: Optional[str] = None
    published_at: str


# ---------------------------------------------------------------------------
# Seed data (reference fixtures no public tool creates)
# ---------------------------------------------------------------------------


def _seed_places() -> Dict[str, Place]:
    rows = [
        (
            "SHA-HQ", "Shanghai Hongqiao Station", "上海虹桥站", "rail_station",
            31.1942, 121.3206, "Shanghai", "310000",
            "Hongqiao Railway Station, Minhang District, Shanghai",
        ),
        (
            "HGH-EAST", "Hangzhou East Station", "杭州东站", "rail_station",
            30.2908, 120.2127, "Hangzhou", "330100",
            "Hangzhou East Railway Station, Shangcheng District, Hangzhou",
        ),
        (
            "POI-HZ-SUMMIT", "West Lake Tech Summit Venue", "西湖科技峰会会场", "venue",
            30.2645, 120.1512, "Hangzhou", "330100",
            "West Lake Tech Summit, Xihu District, Hangzhou",
        ),
        (
            "HTL-WESTLAKE-12", "Westlake Twelve Hotel", "西子十二酒店", "hotel",
            30.2743925, 120.1512, "Hangzhou", "330100",
            "Westlake Twelve Hotel, Xihu District, Hangzhou",
        ),
        (
            "DIN-LAKESIDE-05", "Lakeside Jiangnan Restaurant", "湖畔江南餐厅", "restaurant",
            30.2645, 120.1595297, "Hangzhou", "330100",
            "Lakeside Jiangnan Restaurant, Xihu District, Hangzhou",
        ),
        (
            "PHM-HZ-03", "Hangzhou Third Pharmacy", "杭州第三药房", "pharmacy",
            30.254325, 120.162981, "Hangzhou", "330100",
            "Hangzhou Third Pharmacy, Xihu District, Hangzhou",
        ),
    ]
    places: Dict[str, Place] = {}
    for code, name, name_local, category, lat, lon, city, admin, address in rows:
        places[code] = Place(
            place_code=code,
            name=name,
            name_local=name_local,
            category=category,
            lat=lat,
            lon=lon,
            city=city,
            admin_code=admin,
            address_text=address,
            source="Horizon case seed",
            coordinate_system="WGS84",
            updated_at="2026-09-20T00:00:00+08:00",
        )
    return places


def _seed_route_legs() -> Dict[str, RouteLeg]:
    rows = [
        (
            "LEG-SHA-HQ-HGH-EAST-RAIL", "SHA-HQ", "HGH-EAST", "rail", 48, 15,
            "RAIL_BOARDING", "G-series Shanghai-Hangzhou corridor",
            "Base corridor run time; boarding buffer covers station presence before the dated departure.",
        ),
        (
            "LEG-HGH-EAST-POI-ROAD", "HGH-EAST", "POI-HZ-SUMMIT", "road", 38, 15,
            "RAIL_STATION_EXIT", None,
            "Base drive plus rail-station exit; rainstorm weather buffer is added by rule.",
        ),
        (
            "LEG-POI-HZ-SUMMIT-HTL-WALK", "POI-HZ-SUMMIT", "HTL-WESTLAKE-12", "walk", 14, 0,
            None, None, "Venue forecourt walk to the hotel entrance.",
        ),
        (
            "LEG-POI-HZ-SUMMIT-DIN-WALK", "POI-HZ-SUMMIT", "DIN-LAKESIDE-05", "walk", 10, 0,
            None, None, "Lakeside promenade walk to the restaurant.",
        ),
        (
            "LEG-PHM-HZ-03-HTL-DELIVERY", "PHM-HZ-03", "HTL-WESTLAKE-12", "delivery", 12, 0,
            None, None, "Courier dispatch from the pharmacy to the hotel desk.",
        ),
    ]
    legs: Dict[str, RouteLeg] = {}
    for code, origin, dest, mode, base, access, rule, service, notes in rows:
        legs[code] = RouteLeg(
            leg_code=code,
            from_place_code=origin,
            to_place_code=dest,
            mode=mode,
            base_duration_min=base,
            access_buffer_min=access,
            access_buffer_rule_code=rule,
            service_ref=service,
            notes=notes,
        )
    return legs


def _seed_weather_alerts() -> Dict[str, WeatherAlert]:
    rows = [
        WeatherAlert(
            alert_id="WX-HZ-20260925-01",
            area_city="Hangzhou",
            area_admin_code="330100",
            event_code="RAINSTORM",
            level="YELLOW",
            valid_from="2026-09-25T10:00:00+08:00",
            valid_to="2026-09-25T21:00:00+08:00",
            headline="Rainstorm YELLOW: Hangzhou, 25 Sep 10:00-21:00",
            expected_effect="Afternoon rainstorm; apply the desk road and delivery buffer.",
            issuer="Hangzhou Meteorological Observatory (simulated CMA signal)",
            status="active",
            issued_at="2026-09-24T08:40:00+08:00",
        ),
        WeatherAlert(
            alert_id="WX-SH-20260924-01",
            area_city="Shanghai",
            area_admin_code="310000",
            event_code="FOG",
            level="BLUE",
            valid_from="2026-09-24T05:00:00+08:00",
            valid_to="2026-09-24T09:00:00+08:00",
            headline="Fog BLUE: Shanghai, 24 Sep 05:00-09:00",
            expected_effect="Morning visibility reduction; no Geo buffer applies.",
            issuer="Shanghai Meteorological Service (simulated CMA signal)",
            status="cancelled",
            issued_at="2026-09-24T04:30:00+08:00",
        ),
    ]
    return {alert.alert_id: alert for alert in rows}


def _seed_calendar_entries() -> Dict[str, CalendarDayEntry]:
    rows = [
        CalendarDayEntry(
            date="2026-09-24",
            holiday_code="PEAK_EVE",
            name="Mid-Autumn Festival Eve",
            is_statutory_holiday=False,
            is_peak_travel=True,
            agency="State Council",
            note="Peak-travel eve; advisory only.",
        ),
        CalendarDayEntry(
            date="2026-09-25",
            holiday_code="MID_AUTUMN",
            name="Mid-Autumn Festival",
            is_statutory_holiday=True,
            is_peak_travel=True,
            agency="State Council",
            note="Mid-Autumn Festival day; 2026 arrangement not asserted.",
        ),
    ]
    for day in range(1, 8):
        rows.append(
            CalendarDayEntry(
                date=f"2026-10-0{day}",
                holiday_code="NATIONAL_DAY",
                name="National Day",
                is_statutory_holiday=True,
                is_peak_travel=True,
                agency="State Council",
                note="Statutory National Day holiday; 2026 arrangement and make-up workdays not asserted.",
            )
        )
    return {entry.date: entry for entry in rows}


class GeoChronoState(BaseModel):
    """Complete GeoChronoEngine state; an empty dict yields the full opening world."""

    current_time: str = Field(default=DEFAULT_CURRENT_TIME, description="ISO-8601 runtime clock.")
    timezone: str = Field(default=DEFAULT_TIMEZONE, description="Case time zone, Asia/Shanghai.")
    places: Dict[str, Place] = Field(default_factory=_seed_places)
    route_legs: Dict[str, RouteLeg] = Field(default_factory=_seed_route_legs)
    weather_alerts: Dict[str, WeatherAlert] = Field(default_factory=_seed_weather_alerts)
    calendar_entries: Dict[str, CalendarDayEntry] = Field(default_factory=_seed_calendar_entries)
    backward_schedules: Dict[str, BackwardSchedule] = Field(default_factory=dict)
    arrival_bounds: Dict[str, ArrivalBound] = Field(default_factory=dict)
    schedule_seq: int = Field(default=0, ge=0)
    bound_seq: int = Field(default=0, ge=0)


DATABASE_SCHEMA = [
    Place,
    RouteLeg,
    WeatherAlert,
    CalendarDayEntry,
    ScheduleLeg,
    ScheduleNode,
    ScheduleCandidate,
    BackwardSchedule,
    ArrivalBound,
    GeoChronoState,
]

AUTHORING_POLICY = {
    "seed": ["/places", "/route_legs", "/weather_alerts", "/calendar_entries"],
    "advance": ["/weather_alerts", "/calendar_entries"],
    "protected": [
        "/current_time",
        "/timezone",
        "/places/*/place_code",
        "/places/*/lat",
        "/places/*/lon",
        "/places/*/coordinate_system",
        "/route_legs/*/leg_code",
        "/route_legs/*/base_duration_min",
        "/route_legs/*/access_buffer_min",
        "/backward_schedules",
        "/arrival_bounds",
    ],
    "collections": {
        "/places": {"key": "place_code"},
        "/route_legs": {"key": "leg_code"},
        "/weather_alerts": {"key": "alert_id"},
        "/calendar_entries": {"key": "date"},
        "/backward_schedules": {
            "key": "schedule_id",
            "counter": "/schedule_seq",
            "counter_pattern": r"^SCH-\d{8}-(\d+)$",
        },
        "/arrival_bounds": {
            "key": "bound_id",
            "counter": "/bound_seq",
            "counter_pattern": r"^BND-\d{8}-(\d+)$",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authoring edits that would break GeoChronoEngine domain invariants."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"Unknown authoring mode: {mode}")
    try:
        GeoChronoState(**after)
    except Exception as exc:  # pydantic ValidationError and similar
        raise ValueError(f"Authoring would produce an invalid GeoChronoEngine state: {exc}") from exc

    places = after.get("places", {}) or {}
    known_places = sorted(places)
    for leg_key, leg in sorted((after.get("route_legs", {}) or {}).items()):
        origin = leg.get("from_place_code")
        dest = leg.get("to_place_code")
        for field, code in (("from_place_code", origin), ("to_place_code", dest)):
            if code not in places:
                raise ValueError(
                    f"Route leg {leg_key} field {field} references unknown place_code {code}; "
                    f"add the place or use one of {known_places}"
                )
        if origin == dest:
            raise ValueError(
                f"Route leg {leg_key} must connect two different places; both endpoints are {origin}"
            )

    for alert_key, alert in sorted((after.get("weather_alerts", {}) or {}).items()):
        try:
            start = datetime.fromisoformat(str(alert.get("valid_from")))
            end = datetime.fromisoformat(str(alert.get("valid_to")))
        except ValueError as exc:
            raise ValueError(
                f"Weather alert {alert_key} needs ISO-8601 valid_from and valid_to: {exc}"
            ) from exc
        if start >= end:
            raise ValueError(
                f"Weather alert {alert_key} field valid_to must be later than valid_from; "
                f"got {alert.get('valid_from')} and {alert.get('valid_to')}"
            )

    for entry_key, entry in sorted((after.get("calendar_entries", {}) or {}).items()):
        raw = str(entry.get("date"))
        try:
            parsed = datetime.strptime(raw, "%Y-%m-%d").date()
        except ValueError as exc:
            raise ValueError(
                f"Calendar entry {entry_key} field date must use YYYY-MM-DD form; got {raw}"
            ) from exc
        if parsed.isoformat() != raw:
            raise ValueError(
                f"Calendar entry {entry_key} field date must use YYYY-MM-DD form; got {raw}"
            )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class GeoChronoEngine:
    """Mobility-GIS and spatiotemporal constraint analyst for the VitaConcierge desk."""

    def __init__(self, config: dict) -> None:
        self.config = GeoChronoState(**config)

    # -- internal helpers ---------------------------------------------------

    def _zone(self) -> ZoneInfo:
        try:
            return ZoneInfo(self.config.timezone)
        except Exception:
            return ZoneInfo(DEFAULT_TIMEZONE)

    def _now(self) -> datetime:
        try:
            now = datetime.fromisoformat(self.config.current_time)
        except (TypeError, ValueError):
            now = datetime.fromisoformat(DEFAULT_CURRENT_TIME)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        return now

    def _local_now(self) -> datetime:
        return self._now().astimezone(self._zone())

    def _fmt(self, moment: datetime) -> str:
        return moment.astimezone(self._zone()).isoformat(timespec="seconds")

    def _parse_aware(self, value: object, field: str) -> datetime:
        if not isinstance(value, str) or not value.strip():
            raise _Refusal(
                "invalid_argument",
                f"{field} must be an ISO-8601 date-time string with a UTC offset",
                field,
            )
        try:
            moment = datetime.fromisoformat(value.strip())
        except ValueError:
            raise _Refusal(
                "invalid_argument", f"{field} is not a valid ISO-8601 date-time: {value}", field
            )
        if moment.tzinfo is None or moment.utcoffset() is None:
            raise _Refusal(
                "invalid_argument", f"{field} must include a UTC offset such as +08:00", field
            )
        return moment

    def _parse_date(self, value: object, field: str) -> _date:
        if not isinstance(value, str):
            raise _Refusal(
                "invalid_date", f"{field} must be a calendar date in YYYY-MM-DD form", field
            )
        raw = value.strip()
        try:
            parsed = datetime.strptime(raw, "%Y-%m-%d").date()
        except ValueError:
            raise _Refusal(
                "invalid_date", f"{field} must be a calendar date in YYYY-MM-DD form: {value}", field
            )
        if parsed.isoformat() != raw:
            raise _Refusal(
                "invalid_date", f"{field} must be a calendar date in YYYY-MM-DD form: {value}", field
            )
        return parsed

    def _require_number(self, value: object, field: str) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise _Refusal("invalid_argument", f"{field} must be a JSON number", field)
        number = float(value)
        if not math.isfinite(number):
            raise _Refusal("invalid_argument", f"{field} must be a finite number", field)
        return number

    def _require_int(self, value: object, field: str) -> int:
        if isinstance(value, bool):
            raise _Refusal("invalid_argument", f"{field} must be a JSON integer", field)
        if isinstance(value, int):
            return value
        if isinstance(value, float) and value.is_integer():
            return int(value)
        raise _Refusal("invalid_argument", f"{field} must be a JSON integer", field)

    def _require_text(self, value: object, field: str) -> str:
        if not isinstance(value, str):
            raise _Refusal("invalid_argument", f"{field} must be a string", field)
        return value.strip()

    def _page_args(self, page: object, page_size: object) -> Tuple[int, int]:
        current = 1 if page is None else self._require_int(page, "page")
        size = 20 if page_size is None else self._require_int(page_size, "page_size")
        if current < 1:
            raise _Refusal("out_of_range", "page must be at least 1", "page")
        if size < 1 or size > 50:
            raise _Refusal("out_of_range", "page_size must be between 1 and 50", "page_size")
        return current, size

    @staticmethod
    def _haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> Tuple[float, float]:
        phi1 = math.radians(lat1)
        phi2 = math.radians(lat2)
        dphi = phi2 - phi1
        dlambda = math.radians(lon2 - lon1)
        a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(
            dlambda / 2.0
        ) ** 2
        a = min(1.0, max(0.0, a))
        central = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
        return EARTH_RADIUS_KM * central, central

    @staticmethod
    def _bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        phi1 = math.radians(lat1)
        phi2 = math.radians(lat2)
        dlambda = math.radians(lon2 - lon1)
        x = math.sin(dlambda) * math.cos(phi2)
        y = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(dlambda)
        if abs(x) < 1e-15 and abs(y) < 1e-15:
            return 0.0
        return (math.degrees(math.atan2(x, y)) + 360.0) % 360.0

    def _weather_alerts_for_leg(
        self,
        leg: RouteLeg,
        destination: Place,
        window_start: datetime,
        window_end: datetime,
    ) -> List[WeatherAlert]:
        if leg.mode not in ("road", "delivery"):
            return []
        now = self._now()
        hits: List[WeatherAlert] = []
        for alert_id in sorted(self.config.weather_alerts):
            alert = self.config.weather_alerts[alert_id]
            if alert.status == "cancelled":
                continue
            if alert.event_code != "RAINSTORM":
                continue
            if LEVEL_RANK[alert.level] < LEVEL_RANK["YELLOW"]:
                continue
            if alert.area_admin_code != destination.admin_code:
                continue
            if _norm(alert.area_city) != _norm(destination.city):
                continue
            try:
                start = self._parse_aware(alert.valid_from, "valid_from")
                end = self._parse_aware(alert.valid_to, "valid_to")
            except _Refusal:
                continue
            if end < now:
                continue
            if start <= window_end and end >= window_start:
                hits.append(alert)
        return hits

    def _effective_status(self, alert: WeatherAlert) -> str:
        if alert.status == "cancelled":
            return "cancelled"
        now = self._now()
        try:
            start = self._parse_aware(alert.valid_from, "valid_from")
            end = self._parse_aware(alert.valid_to, "valid_to")
        except _Refusal:
            return "unknown"
        if now < start:
            return "scheduled"
        if now > end:
            return "expired"
        return "active"

    @staticmethod
    def _leg_distance(leg: RouteLeg, places: Dict[str, Place]) -> float:
        origin = places[leg.from_place_code]
        destination = places[leg.to_place_code]
        distance, _ = GeoChronoEngine._haversine(origin.lat, origin.lon, destination.lat, destination.lon)
        return round(distance, 3)

    def _place_brief(self, place: Place) -> dict:
        return {"place_code": place.place_code, "lat": place.lat, "lon": place.lon}

    @staticmethod
    def _schedule_body(schedule: BackwardSchedule) -> dict:
        return schedule.model_dump()

    # -- discovery ----------------------------------------------------------

    @tool
    def geocode_poi_address(
        self, query: str, city: Optional[str] = None, category: Optional[str] = None
    ) -> dict:
        """Resolve free-text place names or addresses to gazetteer matches.

        Args:
            query: Address, place name or place_code to resolve, such as
                "West Lake Tech Summit Venue" or "POI-HZ-SUMMIT".
            city: Optional exact city filter such as "Hangzhou" or "Shanghai".
            category: Optional Place category filter (rail_station, airport, venue, hotel,
                restaurant, pharmacy, convenience, landmark, transit_stop).

        Returns:
            {"query", "matches", "total"} with ranked matches carrying place_code, name,
            name_local, category, lat, lon, city, admin_code, address_text,
            coordinate_system, match_score and match_type; no match is an empty list.
        """
        try:
            if not isinstance(query, str):
                raise _Refusal("invalid_argument", "query must be a string", "query")
            q_norm = _norm(query)
            if not q_norm:
                raise _Refusal("invalid_argument", "Query must not be empty", "query")
            if category is not None:
                if not isinstance(category, str) or category.strip() not in CATEGORIES:
                    raise _Refusal(
                        "unknown_category", f"Unknown category: {category}", "category"
                    )
                category = category.strip()
            if city is not None and not isinstance(city, str):
                raise _Refusal("invalid_argument", "city must be a string", "city")
            q_tokens = _tokens(query)
            matches: List[dict] = []
            for code in sorted(self.config.places):
                place = self.config.places[code]
                if category and place.category != category:
                    continue
                if city and _norm(place.city) != _norm(city):
                    continue
                score, match_type = _score_place(q_norm, q_tokens, place)
                if score <= 0.0:
                    continue
                matches.append(
                    {
                        "place_code": place.place_code,
                        "name": place.name,
                        "name_local": place.name_local,
                        "category": place.category,
                        "lat": place.lat,
                        "lon": place.lon,
                        "city": place.city,
                        "admin_code": place.admin_code,
                        "address_text": place.address_text,
                        "coordinate_system": place.coordinate_system,
                        "match_score": round(score, 3),
                        "match_type": match_type,
                    }
                )
            matches.sort(key=lambda item: (-item["match_score"], item["place_code"]))
            return {"query": query, "matches": matches, "total": len(matches)}
        except _Refusal as exc:
            return _refusal_body(exc)

    @tool
    def list_places(
        self,
        city: Optional[str] = None,
        category: Optional[str] = None,
        name_prefix: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List gazetteer places and their codes by city, category or name prefix.

        Args:
            city: Optional exact city filter.
            category: Optional Place category filter from the closed vocabulary.
            name_prefix: Optional case-insensitive prefix matched against name or name_local.
            page: One-based page number, default 1.
            page_size: Rows per page, default 20, maximum 50.

        Returns:
            {"items", "page", "page_size", "total", "has_more"} with full Place records
            sorted by place_code ascending; no match is an empty page.
        """
        try:
            if category is not None:
                if not isinstance(category, str) or category.strip() not in CATEGORIES:
                    raise _Refusal(
                        "unknown_category", f"Unknown category: {category}", "category"
                    )
                category = category.strip()
            if city is not None and not isinstance(city, str):
                raise _Refusal("invalid_argument", "city must be a string", "city")
            if name_prefix is not None and not isinstance(name_prefix, str):
                raise _Refusal("invalid_argument", "name_prefix must be a string", "name_prefix")
            current, size = self._page_args(page, page_size)
            prefix = _norm(name_prefix) if name_prefix else ""
            rows = []
            for code in sorted(self.config.places):
                place = self.config.places[code]
                if city and _norm(place.city) != _norm(city):
                    continue
                if category and place.category != category:
                    continue
                if prefix and not (
                    _norm(place.name).startswith(prefix)
                    or _norm(place.name_local).startswith(prefix)
                ):
                    continue
                rows.append(place.model_dump())
            total = len(rows)
            start = (current - 1) * size
            sliced = rows[start : start + size]
            return {
                "items": sliced,
                "page": current,
                "page_size": size,
                "total": total,
                "has_more": start + len(sliced) < total,
            }
        except _Refusal as exc:
            return _refusal_body(exc)

    @tool
    def list_route_legs(
        self,
        from_place_code: Optional[str] = None,
        to_place_code: Optional[str] = None,
        mode: Optional[str] = None,
    ) -> dict:
        """List seeded route-leg templates with base durations and access buffers.

        Args:
            from_place_code: Optional origin Place code filter.
            to_place_code: Optional destination Place code filter.
            mode: Optional mode filter (rail, road, walk, metro, transit, delivery).

        Returns:
            {"items", "total"} with each leg carrying from/to place codes, mode,
            base_duration_min, access_buffer_min, access_buffer_rule_code, service_ref,
            notes and the derived Haversine distance_km, sorted by leg_code ascending.
        """
        try:
            for field, value in (
                ("from_place_code", from_place_code),
                ("to_place_code", to_place_code),
            ):
                if value is not None:
                    if not isinstance(value, str):
                        raise _Refusal("invalid_argument", f"{field} must be a string", field)
                    if value.strip() not in self.config.places:
                        raise _Refusal(
                            "unknown_place", f"Unknown place_code: {value.strip()}", field
                        )
            if mode is not None:
                if not isinstance(mode, str) or mode.strip() not in MODES:
                    raise _Refusal("unknown_mode", f"Unknown mode: {mode}", "mode")
                mode = mode.strip()
            origin = from_place_code.strip() if isinstance(from_place_code, str) else None
            destination = to_place_code.strip() if isinstance(to_place_code, str) else None
            items = []
            for code in sorted(self.config.route_legs):
                leg = self.config.route_legs[code]
                if origin and leg.from_place_code != origin:
                    continue
                if destination and leg.to_place_code != destination:
                    continue
                if mode and leg.mode != mode:
                    continue
                row = leg.model_dump()
                row["distance_km"] = self._leg_distance(leg, self.config.places)
                items.append(row)
            return {"items": items, "total": len(items)}
        except _Refusal as exc:
            return _refusal_body(exc)

    # -- geometry / sweep ---------------------------------------------------

    @tool
    def compute_haversine_distance(
        self,
        from_place_code: Optional[str] = None,
        to_place_code: Optional[str] = None,
        from_lat: Optional[float] = None,
        from_lon: Optional[float] = None,
        to_lat: Optional[float] = None,
        to_lon: Optional[float] = None,
    ) -> dict:
        """Compute the exact great-circle distance between two places or coordinate pairs.

        Args:
            from_place_code: Origin Place code; use with to_place_code instead of coordinates.
            to_place_code: Destination Place code; use with from_place_code.
            from_lat: Origin WGS-84 latitude for an explicit coordinate pair.
            from_lon: Origin WGS-84 longitude for an explicit coordinate pair.
            to_lat: Destination WGS-84 latitude for an explicit coordinate pair.
            to_lon: Destination WGS-84 longitude for an explicit coordinate pair.

        Returns:
            {"from", "to", "distance_km", "delta_lat_deg", "delta_lon_deg",
            "central_angle_rad", "earth_radius_km", "method"} using R = 6371.0088 km with
            distance to 3 decimal kilometres; mixing codes with coordinates is refused.
        """
        try:
            code_args = [from_place_code, to_place_code]
            coord_args = [from_lat, from_lon, to_lat, to_lon]
            has_code = [value is not None for value in code_args]
            has_coord = [value is not None for value in coord_args]
            if any(has_code) and any(has_coord):
                raise _Refusal(
                    "invalid_argument",
                    "Provide either two place codes or four coordinates, not a mix",
                    "from_place_code",
                )
            if all(has_code):
                for field, value in (
                    ("from_place_code", from_place_code),
                    ("to_place_code", to_place_code),
                ):
                    if not isinstance(value, str):
                        raise _Refusal("invalid_argument", f"{field} must be a string", field)
                    if value.strip() not in self.config.places:
                        raise _Refusal(
                            "unknown_place", f"Unknown place_code: {value.strip()}", field
                        )
                origin = self.config.places[from_place_code.strip()]
                destination = self.config.places[to_place_code.strip()]
                start = {"place_code": origin.place_code, "lat": origin.lat, "lon": origin.lon}
                end = {
                    "place_code": destination.place_code,
                    "lat": destination.lat,
                    "lon": destination.lon,
                }
                lat1, lon1, lat2, lon2 = origin.lat, origin.lon, destination.lat, destination.lon
            elif all(has_coord):
                lat1 = self._require_number(from_lat, "from_lat")
                lon1 = self._require_number(from_lon, "from_lon")
                lat2 = self._require_number(to_lat, "to_lat")
                lon2 = self._require_number(to_lon, "to_lon")
                for field, value, limit in (
                    ("from_lat", lat1, 90.0),
                    ("to_lat", lat2, 90.0),
                ):
                    if abs(value) > limit:
                        raise _Refusal(
                            "invalid_argument", f"{field} must be between -90 and 90", field
                        )
                for field, value in (("from_lon", lon1), ("to_lon", lon2)):
                    if abs(value) > 180.0:
                        raise _Refusal(
                            "invalid_argument", f"{field} must be between -180 and 180", field
                        )
                start = {"place_code": None, "lat": lat1, "lon": lon1}
                end = {"place_code": None, "lat": lat2, "lon": lon2}
            else:
                raise _Refusal(
                    "invalid_argument",
                    "Provide either two place codes or four coordinates, not a mix",
                    "from_place_code",
                )
            distance, central = self._haversine(lat1, lon1, lat2, lon2)
            return {
                "from": start,
                "to": end,
                "distance_km": round(distance, 3),
                "delta_lat_deg": round(lat2 - lat1, 6),
                "delta_lon_deg": round(lon2 - lon1, 6),
                "central_angle_rad": round(central, 6),
                "earth_radius_km": EARTH_RADIUS_KM,
                "method": "haversine",
            }
        except _Refusal as exc:
            return _refusal_body(exc)

    @tool
    def search_nearby_radius(
        self,
        center_place_code: str,
        radius_km: Optional[float] = 2.5,
        categories: Optional[List[str]] = None,
        max_results: Optional[int] = 20,
    ) -> dict:
        """Sweep an inclusive radius around a place across one or more categories.

        Args:
            center_place_code: Place code at the centre of the sweep, such as POI-HZ-SUMMIT.
            radius_km: Inclusive radius in kilometres, default 2.5, greater than 0 and at
                most 5.0.
            categories: Optional non-empty array of Place categories; omit for all nine
                categories.
            max_results: Maximum returned hits, default 20, between 1 and 50.

        Returns:
            {"center", "radius_km", "categories", "total_matches", "truncated", "results"}
            where each hit carries place_code, name, category, lat, lon, distance_km,
            bearing_deg and address_text, sorted by distance then place_code.
        """
        try:
            if not isinstance(center_place_code, str) or not center_place_code.strip():
                raise _Refusal(
                    "invalid_argument",
                    "center_place_code must be a non-empty string",
                    "center_place_code",
                )
            center_code = center_place_code.strip()
            if center_code not in self.config.places:
                raise _Refusal(
                    "unknown_place", f"Unknown place_code: {center_code}", "center_place_code"
                )
            radius = 2.5 if radius_km is None else self._require_number(radius_km, "radius_km")
            if radius <= 0.0 or radius > 5.0:
                raise _Refusal(
                    "out_of_range",
                    "radius_km must be greater than 0 and at most 5.0",
                    "radius_km",
                )
            limit = 20 if max_results is None else self._require_int(max_results, "max_results")
            if limit < 1 or limit > 50:
                raise _Refusal(
                    "out_of_range", "max_results must be between 1 and 50", "max_results"
                )
            if categories is None:
                category_list = list(CATEGORIES)
            else:
                if not isinstance(categories, list) or not categories:
                    raise _Refusal(
                        "invalid_argument",
                        "categories must be a non-empty array of Place categories when provided",
                        "categories",
                    )
                category_list = []
                for item in categories:
                    if not isinstance(item, str) or item.strip() not in CATEGORIES:
                        raise _Refusal(
                            "unknown_category", f"Unknown category: {item}", "categories"
                        )
                    if item.strip() not in category_list:
                        category_list.append(item.strip())
            center = self.config.places[center_code]
            hits = []
            for code in sorted(self.config.places):
                place = self.config.places[code]
                if place.category not in category_list:
                    continue
                distance, _ = self._haversine(center.lat, center.lon, place.lat, place.lon)
                rounded = round(distance, 3)
                if rounded > round(radius, 3):
                    continue
                hits.append(
                    {
                        "place_code": place.place_code,
                        "name": place.name,
                        "category": place.category,
                        "lat": place.lat,
                        "lon": place.lon,
                        "distance_km": rounded,
                        "bearing_deg": round(
                            self._bearing(center.lat, center.lon, place.lat, place.lon), 1
                        ),
                        "address_text": place.address_text,
                    }
                )
            hits.sort(key=lambda item: (item["distance_km"], item["place_code"]))
            total = len(hits)
            return {
                "center": {"place_code": center.place_code, "lat": center.lat, "lon": center.lon},
                "radius_km": radius,
                "categories": category_list,
                "total_matches": total,
                "truncated": total > limit,
                "results": hits[:limit],
            }
        except _Refusal as exc:
            return _refusal_body(exc)

    @tool
    def estimate_multimodal_eta(
        self,
        leg_code: str,
        depart_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Compose a weather-aware ETA for one seeded route leg.

        Args:
            leg_code: Seeded RouteLeg code, such as LEG-HGH-EAST-POI-ROAD.
            depart_at: Local ISO-8601 start time with a UTC offset such as +08:00; for rail
                or metro this is the start of the station process.

        Returns:
            {"leg_code", "mode", "from_place_code", "to_place_code", "depart_at",
            "arrive_at", "distance_km", "base_duration_min", "applied_buffers",
            "total_duration_min", "alert_ids", "rule_set_version", "computed_at"} with each
            applied buffer naming its catalog rule and minutes.
        """
        try:
            if not isinstance(leg_code, str) or not leg_code.strip():
                raise _Refusal("invalid_argument", "leg_code must be a non-empty string", "leg_code")
            leg = self.config.route_legs.get(leg_code.strip())
            if leg is None:
                raise _Refusal("unknown_leg", f"Unknown leg_code: {leg_code.strip()}", "leg_code")
            depart = self._parse_aware(depart_at, "depart_at")
            destination = self.config.places[leg.to_place_code]
            applied: List[dict] = []
            if leg.access_buffer_min > 0:
                applied.append(
                    {
                        "rule_code": leg.access_buffer_rule_code or "ACCESS_BUFFER",
                        "minutes": leg.access_buffer_min,
                        "reason_alert_id": None,
                    }
                )
            movement_end = depart + timedelta(
                minutes=leg.base_duration_min + leg.access_buffer_min
            )
            alerts = self._weather_alerts_for_leg(leg, destination, depart, movement_end)
            alert_ids: List[str] = []
            if alerts:
                applied.append(
                    {
                        "rule_code": "RAINSTORM_ROAD_BUFFER",
                        "minutes": 15,
                        "reason_alert_id": alerts[0].alert_id,
                    }
                )
                alert_ids = [alert.alert_id for alert in alerts]
            total = leg.base_duration_min + sum(item["minutes"] for item in applied)
            arrive = depart + timedelta(minutes=total)
            distance = self._leg_distance(leg, self.config.places)
            return {
                "leg_code": leg.leg_code,
                "mode": leg.mode,
                "from_place_code": leg.from_place_code,
                "to_place_code": leg.to_place_code,
                "depart_at": self._fmt(depart),
                "arrive_at": self._fmt(arrive),
                "distance_km": distance,
                "base_duration_min": leg.base_duration_min,
                "applied_buffers": applied,
                "total_duration_min": total,
                "alert_ids": alert_ids,
                "rule_set_version": RULE_SET_VERSION,
                "computed_at": self.config.current_time,
            }
        except _Refusal as exc:
            return _refusal_body(exc)

    # -- weather / holiday --------------------------------------------------

    @tool
    def check_weather_holiday_rules(
        self,
        date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        area_city: Optional[str] = "Hangzhou",
        modes: Optional[List[str]] = None,
    ) -> dict:
        """Return the weather alerts, calendar rows and buffer rules that apply to a date.

        Args:
            date: Asia/Shanghai date to inspect in YYYY-MM-DD form; it may not be in the past.
            area_city: City whose weather and calendar advisory is checked, default Hangzhou.
            modes: Optional non-empty array of modes (rail, road, walk, metro, transit,
                delivery) used when reporting triggered buffer rules; omit for all modes.

        Returns:
            {"date", "area_city", "timezone", "alerts", "calendar_entries", "buffer_rules",
            "derived", "advisory_text"} where derived carries road_buffer_min, peak_window
            and is_statutory_holiday for downstream citation.
        """
        try:
            day = self._parse_date(date, "date")
            if day < self._local_now().date():
                raise _Refusal(
                    "invalid_time_window", "The requested date is entirely in the past", "date"
                )
            city_raw = "Hangzhou" if area_city is None else area_city
            if not isinstance(city_raw, str) or not city_raw.strip():
                raise _Refusal("invalid_argument", "area_city must be a string", "area_city")
            city = city_raw.strip()
            city_places = [
                self.config.places[code]
                for code in sorted(self.config.places)
                if _norm(self.config.places[code].city) == _norm(city)
            ]
            if not city_places:
                raise _Refusal(
                    "unknown_area", f"Unknown area city absent from the gazetteer: {city}", "area_city"
                )
            admin_codes = {place.admin_code for place in city_places}
            if modes is None:
                mode_list = list(MODES)
            else:
                if not isinstance(modes, list) or not modes:
                    raise _Refusal(
                        "invalid_argument",
                        "modes must be a non-empty array of modes when provided",
                        "modes",
                    )
                mode_list = []
                for item in modes:
                    if not isinstance(item, str) or item.strip() not in MODES:
                        raise _Refusal("unknown_mode", f"Unknown mode: {item}", "modes")
                    if item.strip() not in mode_list:
                        mode_list.append(item.strip())
            zone = self._zone()
            day_start = datetime.combine(day, time(0, 0), tzinfo=zone)
            day_end = day_start + timedelta(days=1)
            alerts = []
            rainstorm_ids: List[str] = []
            for alert_id in sorted(self.config.weather_alerts):
                alert = self.config.weather_alerts[alert_id]
                if alert.status == "cancelled":
                    continue
                if alert.area_admin_code not in admin_codes:
                    continue
                if _norm(alert.area_city) != _norm(city):
                    continue
                start = self._parse_aware(alert.valid_from, "valid_from")
                end = self._parse_aware(alert.valid_to, "valid_to")
                if start >= day_end or end <= day_start:
                    continue
                alerts.append(
                    {
                        "alert_id": alert.alert_id,
                        "event_code": alert.event_code,
                        "level": alert.level,
                        "valid_from": self._fmt(start),
                        "valid_to": self._fmt(end),
                        "status": alert.status,
                        "effective_for_window": "active",
                        "headline": alert.headline,
                    }
                )
                if alert.event_code == "RAINSTORM" and LEVEL_RANK[alert.level] >= LEVEL_RANK["YELLOW"]:
                    rainstorm_ids.append(alert.alert_id)
            entry = self.config.calendar_entries.get(day.isoformat())
            calendar_entries = [entry.model_dump()] if entry is not None else []
            buffer_rules = []
            trigger_met = bool(rainstorm_ids) and bool(
                {"road", "delivery"} & set(mode_list)
            )
            buffer_rules.append(
                {
                    "rule_code": "RAINSTORM_ROAD_BUFFER",
                    "trigger_met": trigger_met,
                    "minutes": 15,
                    "modes": ["road", "delivery"],
                    "reason_alert_ids": list(rainstorm_ids) if trigger_met else [],
                }
            )
            peak_window = any(item["is_peak_travel"] for item in calendar_entries)
            statutory = any(item["is_statutory_holiday"] for item in calendar_entries)
            if trigger_met and alerts:
                lead = next(item for item in alerts if item["alert_id"] == rainstorm_ids[0])
                start_txt = self._parse_aware(lead["valid_from"], "valid_from").strftime("%H:%M")
                end_txt = self._parse_aware(lead["valid_to"], "valid_to").strftime("%H:%M")
                alert_text = (
                    f"{city} {lead['event_code']} {lead['level']} is effective "
                    f"{start_txt}-{end_txt}; apply the +15-minute road and delivery buffer."
                )
            else:
                alert_text = f"No active rainstorm buffer rule applies to {day.isoformat()} in {city}."
            if entry is not None:
                if statutory and peak_window:
                    holiday_text = f"{day.isoformat()} is a {entry.name} statutory peak-travel day."
                elif peak_window:
                    holiday_text = f"{day.isoformat()} is a {entry.name} peak-travel day."
                else:
                    holiday_text = f"{day.isoformat()} is a {entry.name} statutory holiday."
            else:
                holiday_text = f"No calendar row is seeded for {day.isoformat()}."
            return {
                "date": day.isoformat(),
                "area_city": city,
                "timezone": self.config.timezone,
                "alerts": alerts,
                "calendar_entries": calendar_entries,
                "buffer_rules": buffer_rules,
                "derived": {
                    "road_buffer_min": 15 if trigger_met else 0,
                    "peak_window": peak_window,
                    "is_statutory_holiday": statutory,
                },
                "advisory_text": f"{alert_text} {holiday_text}",
            }
        except _Refusal as exc:
            return _refusal_body(exc)

    @tool
    def list_weather_alerts(
        self,
        area_city: Optional[str] = None,
        event_code: Optional[str] = None,
        level_min: Optional[str] = None,
        status: Optional[str] = None,
        valid_from: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        valid_to: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """List weather bulletins with filters and computed effective status.

        Args:
            area_city: Optional exact city filter.
            event_code: Optional event filter (RAINSTORM, THUNDERSTORM, TYPHOON, HEAT, FOG).
            level_min: Optional minimum level (BLUE, YELLOW, ORANGE, RED).
            status: Optional issuer status filter (active or cancelled).
            valid_from: Optional ISO-8601 start used for validity overlap filtering.
            valid_to: Optional ISO-8601 end used for validity overlap filtering.

        Returns:
            {"items", "total"} sorted by issued_at descending then alert_id ascending, each
            carrying stored status plus effective_status of scheduled, active, expired or
            cancelled against the current clock.
        """
        try:
            if area_city is not None and not isinstance(area_city, str):
                raise _Refusal("invalid_argument", "area_city must be a string", "area_city")
            if event_code is not None:
                if not isinstance(event_code, str) or event_code.strip() not in EVENTS:
                    raise _Refusal("unknown_event", f"Unknown event_code: {event_code}", "event_code")
                event_code = event_code.strip()
            if level_min is not None:
                if not isinstance(level_min, str) or level_min.strip() not in LEVEL_RANK:
                    raise _Refusal("unknown_level", f"Unknown level_min: {level_min}", "level_min")
                level_min = level_min.strip()
            if status is not None:
                if not isinstance(status, str) or status.strip() not in ("active", "cancelled"):
                    raise _Refusal("unknown_status", f"Unknown status: {status}", "status")
                status = status.strip()
            window_start = None if valid_from is None else self._parse_aware(valid_from, "valid_from")
            window_end = None if valid_to is None else self._parse_aware(valid_to, "valid_to")
            if window_start is not None and window_end is not None and window_start > window_end:
                raise _Refusal(
                    "invalid_time_window",
                    "valid_from must not be later than valid_to",
                    "valid_from",
                )
            items = []
            for alert_id in sorted(self.config.weather_alerts):
                alert = self.config.weather_alerts[alert_id]
                if area_city is not None and _norm(alert.area_city) != _norm(area_city):
                    continue
                if event_code is not None and alert.event_code != event_code:
                    continue
                if level_min is not None and LEVEL_RANK[alert.level] < LEVEL_RANK[level_min]:
                    continue
                if status is not None and alert.status != status:
                    continue
                start = self._parse_aware(alert.valid_from, "valid_from")
                end = self._parse_aware(alert.valid_to, "valid_to")
                if window_start is not None and end < window_start:
                    continue
                if window_end is not None and start > window_end:
                    continue
                row = alert.model_dump()
                row["effective_status"] = self._effective_status(alert)
                items.append(row)
            items.sort(key=lambda item: item["alert_id"])
            items.sort(key=lambda item: item["issued_at"], reverse=True)
            return {"items": items, "total": len(items)}
        except _Refusal as exc:
            return _refusal_body(exc)

    @tool
    def get_holiday_calendar(
        self,
        from_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        to_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
    ) -> dict:
        """Read seeded statutory and peak-travel calendar rows over a bounded date range.

        Args:
            from_date: Inclusive start date in YYYY-MM-DD form.
            to_date: Inclusive end date in YYYY-MM-DD form, at most 31 days after from_date.

        Returns:
            {"items", "total"} with CalendarDayEntry rows sorted by date ascending; an
            unseeded date yields no row and the range result stays successful.
        """
        try:
            start_day = self._parse_date(from_date, "from_date")
            end_day = self._parse_date(to_date, "to_date")
            if start_day > end_day:
                raise _Refusal(
                    "invalid_time_window", "from_date must not be later than to_date", "from_date"
                )
            if (end_day - start_day).days + 1 > 31:
                raise _Refusal(
                    "invalid_time_window", "Date range exceeds 31 days", "to_date"
                )
            items = []
            for key in sorted(self.config.calendar_entries):
                entry = self.config.calendar_entries[key]
                entry_day = self._parse_date(entry.date, "date")
                if start_day <= entry_day <= end_day:
                    items.append(entry.model_dump())
            return {"items": items, "total": len(items)}
        except _Refusal as exc:
            return _refusal_body(exc)

    @tool
    def get_buffer_rules(self) -> dict:
        """Return the versioned buffer catalog behind every composed duration.

        Returns:
            {"rule_set_version", "rules"} with each rule carrying rule_code, trigger,
            applicable modes, minutes and a short description, so the 38 + 15 + 15 = 68
            minute transfer composition is auditable.
        """
        return {"rule_set_version": RULE_SET_VERSION, "rules": [dict(rule) for rule in BUFFER_RULES]}

    # -- solver / publication ----------------------------------------------

    @tool
    def solve_backward_schedule(
        self,
        case_ref: str,
        leg_chain: List[Dict[str, str]],
        deadline_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        anchor_place_code: str,
        candidates: Optional[List[Dict[str, str]]] = None,
        supersedes_schedule_id: Optional[str] = None,
    ) -> dict:
        """Solve a versioned backward schedule from a fixed inclusive anchor deadline.

        Args:
            case_ref: Principal case reference such as USR-2026-309.
            leg_chain: Ordered array of objects each carrying a leg_code string; the to_place
                of each leg must equal the from_place of the next.
            deadline_at: Inclusive anchor deadline as ISO-8601 with a UTC offset, later than
                the current clock.
            anchor_place_code: Place code of the deadline anchor; must equal the final leg
                to_place_code.
            candidates: Optional dated services, each with service_ref, depart_at and
                arrive_at ISO-8601 strings and arrive_at later than depart_at; arrivals are
                evaluated at the first leg destination.
            supersedes_schedule_id: Latest existing schedule for this case; required once any
                schedule exists for the case.

        Returns:
            The stored draft schedule with nodes, candidates (slack_min and feasible),
            latest_arrival_at_bound, binding_leg_code, alert_ids and version; publish it with
            publish_arrival_bound before downstream members may cite the bound.
        """
        try:
            if not isinstance(case_ref, str) or not case_ref.strip():
                raise _Refusal("invalid_argument", "case_ref must be a non-empty string", "case_ref")
            case = case_ref.strip()
            if not isinstance(leg_chain, list) or not leg_chain:
                raise _Refusal(
                    "invalid_argument", "leg_chain must be a non-empty array of leg objects", "leg_chain"
                )
            resolved: List[RouteLeg] = []
            for index, item in enumerate(leg_chain):
                if not isinstance(item, dict):
                    raise _Refusal(
                        "invalid_argument",
                        f"leg_chain[{index}] must be an object carrying leg_code",
                        "leg_chain",
                    )
                code = item.get("leg_code")
                if not isinstance(code, str) or not code.strip():
                    raise _Refusal(
                        "invalid_argument",
                        f"leg_chain[{index}].leg_code must be a non-empty string",
                        "leg_chain",
                    )
                leg = self.config.route_legs.get(code.strip())
                if leg is None:
                    raise _Refusal("unknown_leg", f"Unknown leg_code: {code.strip()}", "leg_chain")
                resolved.append(leg)
            for index in range(1, len(resolved)):
                previous = resolved[index - 1]
                current = resolved[index]
                if current.from_place_code != previous.to_place_code:
                    raise _Refusal(
                        "chain_discontinuity",
                        f"Leg {index + 1} from_place_code {current.from_place_code} does not match "
                        f"the prior to_place_code {previous.to_place_code}",
                        "leg_chain",
                    )
            if not isinstance(anchor_place_code, str) or not anchor_place_code.strip():
                raise _Refusal(
                    "invalid_argument",
                    "anchor_place_code must be a non-empty string",
                    "anchor_place_code",
                )
            anchor = anchor_place_code.strip()
            if anchor not in self.config.places:
                raise _Refusal(
                    "unknown_place", f"Unknown place_code: {anchor}", "anchor_place_code"
                )
            if anchor != resolved[-1].to_place_code:
                raise _Refusal(
                    "anchor_mismatch",
                    f"anchor_place_code {anchor} does not equal the final leg to_place_code "
                    f"{resolved[-1].to_place_code}",
                    "anchor_place_code",
                )
            deadline = self._parse_aware(deadline_at, "deadline_at")
            if deadline <= self._now():
                raise _Refusal(
                    "invalid_time_window", "deadline_at must be later than the current time", "deadline_at"
                )
            parsed_candidates: List[Tuple[str, datetime, datetime]] = []
            if candidates is not None:
                if not isinstance(candidates, list):
                    raise _Refusal(
                        "invalid_argument", "candidates must be an array of service objects", "candidates"
                    )
                for index, item in enumerate(candidates):
                    if not isinstance(item, dict):
                        raise _Refusal(
                            "invalid_argument",
                            f"candidates[{index}] must be an object with service_ref, depart_at and arrive_at",
                            "candidates",
                        )
                    service_ref = item.get("service_ref")
                    if not isinstance(service_ref, str) or not service_ref.strip():
                        raise _Refusal(
                            "invalid_argument",
                            f"candidates[{index}].service_ref must be a non-empty string",
                            "candidates",
                        )
                    depart = self._parse_aware(item.get("depart_at"), f"candidates[{index}].depart_at")
                    arrive = self._parse_aware(item.get("arrive_at"), f"candidates[{index}].arrive_at")
                    if arrive <= depart:
                        raise _Refusal(
                            "invalid_argument",
                            f"candidates[{index}].arrive_at must be later than depart_at",
                            "candidates",
                        )
                    parsed_candidates.append((service_ref.strip(), depart, arrive))
            existing = [
                schedule
                for schedule in self.config.backward_schedules.values()
                if schedule.case_ref == case
            ]
            supersede_id: Optional[str] = None
            if existing:
                latest = max(existing, key=lambda schedule: schedule.version)
                if not isinstance(supersedes_schedule_id, str) or not supersedes_schedule_id.strip():
                    raise _Refusal(
                        "supersede_required",
                        f"Schedule version {latest.version} already exists for {case}; pass "
                        f"supersedes_schedule_id={latest.schedule_id}",
                        "supersedes_schedule_id",
                    )
                supersede_id = supersedes_schedule_id.strip()
                ids = {schedule.schedule_id for schedule in existing}
                if supersede_id not in ids:
                    raise _Refusal(
                        "not_found",
                        f"No schedule {supersede_id} exists for case_ref {case}",
                        "supersedes_schedule_id",
                    )
                if supersede_id != latest.schedule_id:
                    raise _Refusal(
                        "supersede_required",
                        f"supersedes_schedule_id must name the latest schedule {latest.schedule_id} "
                        f"for {case}",
                        "supersedes_schedule_id",
                    )
            elif supersedes_schedule_id is not None and str(supersedes_schedule_id).strip():
                raise _Refusal(
                    "not_found",
                    f"No schedule {str(supersedes_schedule_id).strip()} exists for case_ref {case}",
                    "supersedes_schedule_id",
                )

            zone = self._zone()
            deadline_local = deadline.astimezone(zone)
            window_start = datetime.combine(deadline_local.date(), time(0, 0), tzinfo=zone)
            window_end = window_start + timedelta(days=1)
            leg_rows: List[ScheduleLeg] = []
            durations: List[int] = []
            alert_ids: List[str] = []
            for leg in resolved:
                destination = self.config.places[leg.to_place_code]
                buffer_minutes = 0
                if leg.access_buffer_min > 0:
                    buffer_minutes += leg.access_buffer_min
                weather_hits = self._weather_alerts_for_leg(leg, destination, window_start, window_end)
                if weather_hits:
                    buffer_minutes += 15
                    for alert in weather_hits:
                        if alert.alert_id not in alert_ids:
                            alert_ids.append(alert.alert_id)
                total = leg.base_duration_min + buffer_minutes
                durations.append(total)
                leg_rows.append(
                    ScheduleLeg(
                        leg_code=leg.leg_code,
                        from_place_code=leg.from_place_code,
                        to_place_code=leg.to_place_code,
                        mode=leg.mode,
                        base_duration_min=leg.base_duration_min,
                        access_buffer_min=leg.access_buffer_min,
                        total_duration_min=total,
                    )
                )

            count = len(resolved)
            suffix = [0] * (count + 1)
            for index in range(count - 1, -1, -1):
                suffix[index] = suffix[index + 1] + durations[index]

            nodes: List[ScheduleNode] = []
            for index, leg in enumerate(resolved):
                node_time = deadline_local - timedelta(minutes=suffix[index])
                process_start = self._fmt(node_time)
                depart_time = self._fmt(node_time + timedelta(minutes=leg.access_buffer_min))
                nodes.append(
                    ScheduleNode(
                        place_code=leg.from_place_code,
                        latest_arrive_at=None if index == 0 else process_start,
                        latest_process_start_at=process_start,
                        latest_depart_at=depart_time,
                        outgoing_leg_code=leg.leg_code,
                        access_buffer_min=leg.access_buffer_min,
                    )
                )
            nodes.append(
                ScheduleNode(
                    place_code=anchor,
                    latest_arrive_at=self._fmt(deadline_local),
                    latest_process_start_at=None,
                    latest_depart_at=None,
                    outgoing_leg_code=None,
                    access_buffer_min=0,
                )
            )

            binding_index = 0
            for index in range(1, count):
                if durations[index] >= durations[binding_index]:
                    binding_index = index
            binding_leg = resolved[binding_index]
            bound_place_code = binding_leg.from_place_code
            bound_time = deadline_local - timedelta(minutes=suffix[binding_index])

            candidate_rows: List[ScheduleCandidate] = []
            if parsed_candidates:
                downstream = suffix[1]
                node_one_time = deadline_local - timedelta(minutes=downstream)
                for service_ref, depart, arrive in parsed_candidates:
                    arrive_local = arrive.astimezone(zone)
                    projected = arrive_local + timedelta(minutes=downstream)
                    slack = int(round((deadline_local - projected).total_seconds() / 60.0))
                    candidate_rows.append(
                        ScheduleCandidate(
                            service_ref=service_ref,
                            depart_at=self._fmt(depart),
                            arrive_at=self._fmt(arrive_local),
                            projected_deadline_arrival=self._fmt(projected),
                            slack_min=slack,
                            feasible=arrive_local <= node_one_time,
                        )
                    )
            feasible = True if not candidate_rows else any(row.feasible for row in candidate_rows)

            version = max((schedule.version for schedule in existing), default=0) + 1
            next_seq = self.config.schedule_seq + 1
            schedule_id = f"SCH-{self._local_now().strftime('%Y%m%d')}-{next_seq:04d}"
            while schedule_id in self.config.backward_schedules:
                next_seq += 1
                schedule_id = f"SCH-{self._local_now().strftime('%Y%m%d')}-{next_seq:04d}"

            schedule = BackwardSchedule(
                schedule_id=schedule_id,
                case_ref=case,
                version=version,
                status="draft",
                supersedes_schedule_id=supersede_id,
                anchor_place_code=anchor,
                bound_place_code=bound_place_code,
                deadline_at=self._fmt(deadline_local),
                leg_chain=leg_rows,
                nodes=nodes,
                latest_arrival_at_bound=self._fmt(bound_time),
                candidates=candidate_rows,
                binding_leg_code=binding_leg.leg_code,
                feasible=feasible,
                alert_ids=list(alert_ids),
                rule_set_version=RULE_SET_VERSION,
                computed_at=self.config.current_time,
                published_at=None,
            )
            self.config.schedule_seq = next_seq
            self.config.backward_schedules[schedule_id] = schedule
            return schedule.model_dump()
        except _Refusal as exc:
            return _refusal_body(exc)

    @tool
    def get_backward_schedule(
        self, schedule_id: Optional[str] = None, case_ref: Optional[str] = None
    ) -> dict:
        """Read one schedule by id, or the latest version for a case.

        Args:
            schedule_id: Exact schedule id, including draft or superseded schedules.
            case_ref: Case reference used to read the highest-version schedule; use instead of
                schedule_id.

        Returns:
            The full schedule with status, supersedes_schedule_id, nodes, candidates,
            latest_arrival_at_bound, alert_ids and timestamps, or a refusal when the selector
            does not resolve.
        """
        try:
            provided = [value for value in (schedule_id, case_ref) if value is not None]
            if len(provided) != 1:
                raise _Refusal(
                    "invalid_argument",
                    "Provide exactly one of schedule_id or case_ref",
                    "schedule_id",
                )
            if schedule_id is not None:
                if not isinstance(schedule_id, str) or not schedule_id.strip():
                    raise _Refusal(
                        "invalid_argument", "schedule_id must be a non-empty string", "schedule_id"
                    )
                key = schedule_id.strip()
                schedule = self.config.backward_schedules.get(key)
                if schedule is None:
                    raise _Refusal("not_found", f"Unknown schedule_id: {key}", "schedule_id")
                return schedule.model_dump()
            if not isinstance(case_ref, str) or not case_ref.strip():
                raise _Refusal("invalid_argument", "case_ref must be a non-empty string", "case_ref")
            case = case_ref.strip()
            matches = [
                schedule
                for schedule in self.config.backward_schedules.values()
                if schedule.case_ref == case
            ]
            if not matches:
                raise _Refusal("not_found", f"No schedules exist for case_ref: {case}", "case_ref")
            latest = max(matches, key=lambda schedule: schedule.version)
            return latest.model_dump()
        except _Refusal as exc:
            return _refusal_body(exc)

    @tool
    def list_backward_schedules(self, case_ref: str, page: int = 1, page_size: int = 20) -> dict:
        """List the schedule version history for a case, newest version first.

        Args:
            case_ref: Case reference whose schedule versions are listed.
            page: One-based page number, default 1.
            page_size: Rows per page, default 20, maximum 50.

        Returns:
            {"items", "page", "page_size", "total", "has_more"} of compact rows carrying
            schedule_id, version, status, latest_arrival_at_bound, binding_leg_code,
            feasible, computed_at and published_at; read full nodes with
            get_backward_schedule.
        """
        try:
            if not isinstance(case_ref, str) or not case_ref.strip():
                raise _Refusal("invalid_argument", "case_ref must be a non-empty string", "case_ref")
            case = case_ref.strip()
            current, size = self._page_args(page, page_size)
            matches = [
                schedule
                for schedule in self.config.backward_schedules.values()
                if schedule.case_ref == case
            ]
            if not matches:
                raise _Refusal("not_found", f"No schedules exist for case_ref: {case}", "case_ref")
            matches.sort(key=lambda schedule: schedule.schedule_id)
            matches.sort(key=lambda schedule: schedule.version, reverse=True)
            rows = [
                {
                    "schedule_id": schedule.schedule_id,
                    "case_ref": schedule.case_ref,
                    "version": schedule.version,
                    "status": schedule.status,
                    "supersedes_schedule_id": schedule.supersedes_schedule_id,
                    "deadline_at": schedule.deadline_at,
                    "bound_place_code": schedule.bound_place_code,
                    "latest_arrival_at_bound": schedule.latest_arrival_at_bound,
                    "binding_leg_code": schedule.binding_leg_code,
                    "feasible": schedule.feasible,
                    "computed_at": schedule.computed_at,
                    "published_at": schedule.published_at,
                }
                for schedule in matches
            ]
            total = len(rows)
            start = (current - 1) * size
            sliced = rows[start : start + size]
            return {
                "items": sliced,
                "page": current,
                "page_size": size,
                "total": total,
                "has_more": start + len(sliced) < total,
            }
        except _Refusal as exc:
            return _refusal_body(exc)

    @tool
    def publish_arrival_bound(self, schedule_id: str, place_code: str) -> dict:
        """Publish a non-stale draft schedule as the citable ArrivalBound.

        Args:
            schedule_id: Draft schedule to publish.
            place_code: Place whose latest arrival is published; must equal the schedule
                bound_place_code, such as HGH-EAST.

        Returns:
            The immutable published bound with bound_id, latest_arrive_at, buffer_total_min,
            schedule_id, schedule_version and supersedes links; the prior bound for the same
            case and place and every lower-version published schedule become superseded.
        """
        try:
            if not isinstance(schedule_id, str) or not schedule_id.strip():
                raise _Refusal("invalid_argument", "schedule_id must be a non-empty string", "schedule_id")
            key = schedule_id.strip()
            schedule = self.config.backward_schedules.get(key)
            if schedule is None:
                raise _Refusal("not_found", f"Unknown schedule_id: {key}", "schedule_id")
            if schedule.status != "draft":
                raise _Refusal(
                    "schedule_not_draft",
                    f"Schedule {key} is {schedule.status}; only a draft schedule can be published",
                    "schedule_id",
                )
            if not isinstance(place_code, str) or not place_code.strip():
                raise _Refusal("invalid_argument", "place_code must be a non-empty string", "place_code")
            place = place_code.strip()
            if place not in self.config.places:
                raise _Refusal("unknown_place", f"Unknown place_code: {place}", "place_code")
            if place != schedule.bound_place_code:
                raise _Refusal(
                    "place_mismatch",
                    f"Schedule {key} bounds place {schedule.bound_place_code}, not {place}",
                    "place_code",
                )
            if schedule.rule_set_version != RULE_SET_VERSION:
                raise _Refusal(
                    "stale_schedule",
                    f"Schedule {key} was computed with rule set {schedule.rule_set_version}; "
                    f"recompute against {RULE_SET_VERSION}",
                    "schedule_id",
                )
            now = self._now()
            for alert_id in schedule.alert_ids:
                alert = self.config.weather_alerts.get(alert_id)
                if alert is None:
                    raise _Refusal(
                        "stale_schedule",
                        f"Schedule {key} references unknown alert {alert_id} and must be recomputed",
                        "schedule_id",
                    )
                if alert.status == "cancelled":
                    raise _Refusal(
                        "stale_schedule",
                        f"Schedule {key} references cancelled alert {alert_id} and must be recomputed",
                        "schedule_id",
                    )
                expires = self._parse_aware(alert.valid_to, "valid_to")
                if expires < now:
                    raise _Refusal(
                        "stale_schedule",
                        f"Schedule {key} references alert {alert_id} which expired at "
                        f"{self._fmt(expires)} and must be recomputed",
                        "schedule_id",
                    )
            bound_node = next(
                (node for node in schedule.nodes if node.place_code == schedule.bound_place_code),
                None,
            )
            if bound_node is None:
                raise _Refusal(
                    "stale_schedule",
                    f"Schedule {key} has no node for bound place {schedule.bound_place_code}",
                    "schedule_id",
                )
            bound_time_text = bound_node.latest_arrive_at or bound_node.latest_process_start_at
            deadline = self._parse_aware(schedule.deadline_at, "deadline_at")
            bound_time = self._parse_aware(bound_time_text, "latest_arrive_at")
            buffer_total = int(round((deadline - bound_time).total_seconds() / 60.0))

            prior = [
                bound
                for bound in self.config.arrival_bounds.values()
                if bound.case_ref == schedule.case_ref
                and bound.place_code == schedule.bound_place_code
                and bound.status == "published"
            ]
            prior.sort(key=lambda bound: (bound.published_at, bound.bound_id))
            prior_bound_id = prior[-1].bound_id if prior else None

            next_seq = self.config.bound_seq + 1
            bound_id = f"BND-{self._local_now().strftime('%Y%m%d')}-{next_seq:04d}"
            while bound_id in self.config.arrival_bounds:
                next_seq += 1
                bound_id = f"BND-{self._local_now().strftime('%Y%m%d')}-{next_seq:04d}"

            new_bound = ArrivalBound(
                bound_id=bound_id,
                case_ref=schedule.case_ref,
                place_code=schedule.bound_place_code,
                latest_arrive_at=self._fmt(bound_time),
                deadline_at=self._fmt(deadline),
                buffer_total_min=buffer_total,
                schedule_id=schedule.schedule_id,
                schedule_version=schedule.version,
                alert_ids=list(schedule.alert_ids),
                status="published",
                supersedes_bound_id=prior_bound_id,
                superseded_by_bound_id=None,
                published_at=self.config.current_time,
            )
            for old_bound in prior:
                old_bound.status = "superseded"
                old_bound.superseded_by_bound_id = bound_id
            for other in self.config.backward_schedules.values():
                if (
                    other.case_ref == schedule.case_ref
                    and other.schedule_id != schedule.schedule_id
                    and other.status == "published"
                    and other.version < schedule.version
                ):
                    other.status = "superseded"
            schedule.status = "published"
            schedule.published_at = self.config.current_time
            self.config.bound_seq = next_seq
            self.config.arrival_bounds[bound_id] = new_bound
            return new_bound.model_dump()
        except _Refusal as exc:
            return _refusal_body(exc)

    @tool
    def list_arrival_bounds(
        self,
        case_ref: str,
        place_code: str,
        status: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List published and superseded arrival bounds for a case and place.

        Args:
            case_ref: Case reference whose bounds are listed, such as USR-2026-309.
            place_code: Place code whose bound history is listed, such as HGH-EAST.
            status: Optional status filter, published or superseded; omit for both.
            page: One-based page number, default 1.
            page_size: Rows per page, default 20, maximum 50.

        Returns:
            {"items", "page", "page_size", "total", "has_more"} of full ArrivalBound records
            sorted by published_at descending then bound_id ascending, with supersedes and
            superseded_by links intact.
        """
        try:
            if not isinstance(case_ref, str) or not case_ref.strip():
                raise _Refusal("invalid_argument", "case_ref must be a non-empty string", "case_ref")
            if not isinstance(place_code, str) or not place_code.strip():
                raise _Refusal("invalid_argument", "place_code must be a non-empty string", "place_code")
            if status is not None:
                if not isinstance(status, str) or status.strip() not in ("published", "superseded"):
                    raise _Refusal("unknown_status", f"Unknown status: {status}", "status")
                status = status.strip()
            current, size = self._page_args(page, page_size)
            case = case_ref.strip()
            place = place_code.strip()
            rows = []
            for bound_id in sorted(self.config.arrival_bounds):
                bound = self.config.arrival_bounds[bound_id]
                if bound.case_ref != case or bound.place_code != place:
                    continue
                if status is not None and bound.status != status:
                    continue
                rows.append(bound.model_dump())
            rows.sort(key=lambda item: item["bound_id"])
            rows.sort(key=lambda item: item["published_at"], reverse=True)
            total = len(rows)
            start = (current - 1) * size
            sliced = rows[start : start + size]
            return {
                "items": sliced,
                "page": current,
                "page_size": size,
                "total": total,
                "has_more": start + len(sliced) < total,
            }
        except _Refusal as exc:
            return _refusal_body(exc)


TOOL_CLASS = GeoChronoEngine
