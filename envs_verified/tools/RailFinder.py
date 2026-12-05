"""RailFinder environment: the rail operator's timetable-and-fares service for the
Buffalo-Toronto corridor. It owns stations, versioned timetables, scheduled runs, fare
rules, priced CAD fare offers, seat availability and published schedule change notices.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # tzdata may be unavailable in some sandboxes
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None

INITIAL_TIME = "2026-07-20T14:00:00+00:00"
OFFER_WINDOW_MINUTES = 30

FareClass = Literal["ECONOMY", "FLEX", "BUSINESS"]
CountryCode = Literal["US", "CA"]
VersionStatus = Literal["current", "superseded", "withdrawn"]
Direction = Literal["northbound", "southbound"]
AvailabilityStatus = Literal["available", "insufficient", "sold out", "not available"]
OfferStatus = Literal["issued", "expired", "withdrawn"]
NoticeStatus = Literal["published", "corrected", "retracted"]
ScheduleRelationship = Literal[
    "SCHEDULED", "ADDED", "UNSCHEDULED", "CANCELED", "DUPLICATED", "DELETED"
]
AlertEffect = Literal[
    "NO_SERVICE", "REDUCED_SERVICE", "SIGNIFICANT_DELAYS", "DETOUR", "ADDITIONAL_SERVICE",
    "MODIFIED_SERVICE", "OTHER_EFFECT", "UNKNOWN_EFFECT", "STOP_MOVED", "NO_EFFECT",
    "ACCESSIBILITY_ISSUE",
]
AlertCause = Literal[
    "UNKNOWN_CAUSE", "OTHER_CAUSE", "TECHNICAL_PROBLEM", "STRIKE", "DEMONSTRATION", "ACCIDENT",
    "HOLIDAY", "WEATHER", "MAINTENANCE", "CONSTRUCTION", "POLICE_ACTIVITY", "MEDICAL_EMERGENCY",
]
SeverityLevel = Literal["UNKNOWN_SEVERITY", "INFO", "WARNING", "SEVERE"]


class Station(BaseModel):
    """Operator reference record for one corridor station."""

    station_code: str = Field(description="Operator station code, e.g. BFX or TRTO.")
    name: str = Field(description="Human station name.")
    country: CountryCode = Field(description="ISO 3166-1 alpha-2 country: US or CA.")
    timezone: str = Field(description="IANA zone of the station's scheduled times.")
    border_crossing: bool = Field(description="True for the Niagara Falls stops where customs is cleared.")


class StopTime(BaseModel):
    """One ordered stop of a scheduled run with local scheduled times."""

    stop_sequence: int = Field(description="Order of the stop on the run, starting at 1.")
    station_code: str = Field(description="Station code of the stop.")
    arrival_local: Optional[str] = Field(default=None, description="Local HH:MM:SS arrival, null at the origin.")
    departure_local: Optional[str] = Field(default=None, description="Local HH:MM:SS departure, null at the destination.")


class Fare(BaseModel):
    """Per-traveller CAD fare of one fare class on a run."""

    fare_class: FareClass = Field(description="ECONOMY, FLEX or BUSINESS.")
    amount_cad: float = Field(ge=0, description="Per-traveller fare in CAD, 2dp.")


class RailService(BaseModel):
    """One scheduled corridor run (GTFS trip)."""

    trip_id: str = Field(description="Operator trip identifier, e.g. RF-720.")
    route_id: str = Field(description="BUF-TRTO northbound or TRTO-BUF southbound.")
    direction: Direction = Field(description="northbound or southbound.")
    origin_station_code: str = Field(description="First station of the run.")
    destination_station_code: str = Field(description="Last station of the run.")
    cross_border: bool = Field(description="True for corridor runs clearing customs at Niagara Falls.")
    reservation_required: bool = Field(description="True: seats are sold against a priced offer.")
    service_calendar: Literal["DAILY"] = Field(description="Operating days of the run.")
    timetable_version: str = Field(description="Base timetable version the run belongs to.")
    fares: List[Fare] = Field(default_factory=list, description="Per-traveller fare table by class.")
    stop_times: List[StopTime] = Field(default_factory=list, description="Ordered stop times of the run.")


class TimetableVersion(BaseModel):
    """Immutable published timetable snapshot (GTFS feed_info)."""

    version: str = Field(description="GTFS feed_version string, e.g. 2026-SUMMER-v7.")
    feed_start_date: str = Field(description="First service date covered, YYYYMMDD.")
    feed_end_date: str = Field(description="Last service date covered, YYYYMMDD.")
    published_at: str = Field(description="ISO 8601 instant the version was published.")
    status: VersionStatus = Field(description="current, superseded or withdrawn.")
    supersedes: Optional[str] = Field(default=None, description="Version this one replaced, or null.")
    superseded_by: Optional[str] = Field(default=None, description="Version that replaced this one, or null.")
    superseded_on: Optional[str] = Field(default=None, description="YYYYMMDD from which the successor takes effect.")
    notes: str = Field(default="", description="Free-text publication note.")
    withdrawn_at: Optional[str] = Field(default=None, description="ISO 8601 instant of withdrawal, or null.")
    withdrawal_reason: Optional[str] = Field(default=None, description="Why the version was withdrawn, or null.")


class FareRule(BaseModel):
    """Published cancellation and change terms attached to offers by code."""

    fare_rule_code: str = Field(description="Rule identifier: FLEX-FULL or ECON-50.")
    refundable: bool = Field(description="Whether any refund can be due under the rule.")
    changeable: bool = Field(description="Whether the ticket may be changed.")
    free_cancellation_hours_before_departure: int = Field(
        ge=0, description="Hours before scheduled departure at which the full-refund window closes."
    )
    refund_percent_before_window: int = Field(ge=0, le=100, description="Percent refundable before the window closes.")
    refund_percent_inside_window: int = Field(ge=0, le=100, description="Percent refundable inside the window.")
    change_fee_cad: float = Field(ge=0, description="Change fee in CAD applied by the peer.")
    description: str = Field(description="Plain-language terms shown to the coordinator.")


class Price(BaseModel):
    """Quoted total price of an offer."""

    currency: Literal["CAD"] = Field(default="CAD", description="ISO 4217 currency, always CAD.")
    amount: float = Field(ge=0, description="Quoted total amount for the quoted party, 2dp.")


class FareOffer(BaseModel):
    """Priced, time-limited quote for one trip, service date, fare class and party."""

    offer_id: str = Field(description="Quote identifier carried by peers as provider_offer_id.")
    trip_id: str = Field(description="RailService.trip_id the quote prices.")
    service_date: str = Field(description="Service date the quote is valid for, YYYYMMDD.")
    fare_class: FareClass = Field(description="ECONOMY, FLEX or BUSINESS.")
    travellers: int = Field(ge=1, description="Party size the price was quoted for.")
    price: Price = Field(description="Quoted total for the party in CAD.")
    timetable_version: str = Field(description="Timetable version the quote was priced against.")
    fare_rule_code: str = Field(description="FareRule attached to the quote.")
    free_cancellation_deadline: str = Field(description="ISO 8601 instant the free-cancellation window closes.")
    offer_expires_at: str = Field(description="ISO 8601 instant the quote stops revalidating.")
    availability_status: AvailabilityStatus = Field(description="Availability at issue.")
    places_remaining: int = Field(ge=0, description="Places left when the quote was issued.")
    status: OfferStatus = Field(default="issued", description="Computed at read: issued, expired or withdrawn.")
    withdrawal_reason: Optional[str] = Field(default=None, description="Why the quote reads withdrawn, or null.")


class SeatAvailability(BaseModel):
    """Places remaining per trip, service date and fare class."""

    trip_id: str = Field(description="RailService.trip_id the inventory row covers.")
    service_date: str = Field(description="Service date of the row, YYYYMMDD.")
    fare_class: FareClass = Field(description="ECONOMY, FLEX or BUSINESS.")
    places_remaining: int = Field(ge=0, description="Seats still sellable in this class.")
    status: AvailabilityStatus = Field(default="available", description="Derived for the requested party size.")
    as_of: str = Field(description="ISO 8601 instant the count was last observed or set.")
    reason: str = Field(default="initial_loading", description="Operator note supplied with the last update.")


class ScheduleChangeNotice(BaseModel):
    """Published GTFS-Realtime-style alert and trip update against one trip and date."""

    notice_id: str = Field(description="Notice identifier and GTFS Realtime entity id.")
    trip_id: str = Field(description="Affected RailService.trip_id.")
    service_date: str = Field(description="Affected service date, YYYYMMDD.")
    previous_timetable_version: str = Field(description="Version the notice supersedes for this trip and date.")
    new_timetable_version: str = Field(description="Version governing the trip and date once the notice is active.")
    schedule_relationship: ScheduleRelationship = Field(description="GTFS Realtime TripDescriptor value.")
    effect: AlertEffect = Field(description="GTFS Realtime Alert effect.")
    cause: AlertCause = Field(description="GTFS Realtime Alert cause.")
    severity_level: SeverityLevel = Field(description="GTFS Realtime Alert severity.")
    header_text: str = Field(description="Short headline shown to travelers.")
    description_text: str = Field(description="Longer explanation naming the version transition.")
    active_period_start: str = Field(description="ISO 8601 instant the notice takes effect.")
    active_period_end: Optional[str] = Field(default=None, description="ISO 8601 instant the notice stops applying, or null.")
    published_at: str = Field(description="ISO 8601 instant of publication.")
    status: NoticeStatus = Field(default="published", description="published, corrected or retracted.")
    supersedes: Optional[str] = Field(default=None, description="Notice this one replaced, or null.")
    superseded_by: Optional[str] = Field(default=None, description="Notice that replaced this one, or null.")
    correction_reason: Optional[str] = Field(default=None, description="Why the notice was corrected or retracted.")
    retracted_at: Optional[str] = Field(default=None, description="ISO 8601 instant of retraction, or null.")


# --------------------------------------------------------------------------------------
# Opening fixtures
# --------------------------------------------------------------------------------------

_STATION_ROWS = [
    ("BFX", "Buffalo Exchange Street", "US", "America/New_York", False),
    ("BUF", "Buffalo-Depew", "US", "America/New_York", False),
    ("NFL", "Niagara Falls NY", "US", "America/New_York", True),
    ("NFS", "Niagara Falls ON", "CA", "America/Toronto", True),
    ("SCA", "St. Catharines", "CA", "America/Toronto", False),
    ("TRTO", "Toronto Union", "CA", "America/Toronto", False),
]

_SERVICE_SPECS = [
    (
        "RF-720", "BUF-TRTO", "northbound",
        [("BFX", None, "06:45:00"), ("NFL", "07:20:00", "07:25:00"), ("NFS", "07:50:00", "08:20:00"),
         ("SCA", "10:00:00", "10:04:00"), ("TRTO", "11:35:00", None)],
        [("ECONOMY", 96.0), ("FLEX", 132.0), ("BUSINESS", 189.0)],
    ),
    (
        "RF-722", "BUF-TRTO", "northbound",
        [("BFX", None, "10:20:00"), ("NFL", "10:55:00", "11:00:00"), ("NFS", "11:25:00", "11:55:00"),
         ("SCA", "13:35:00", "13:39:00"), ("TRTO", "15:12:00", None)],
        [("ECONOMY", 104.0), ("FLEX", 132.0), ("BUSINESS", 195.0)],
    ),
    (
        "RF-724", "BUF-TRTO", "northbound",
        [("BFX", None, "14:05:00"), ("NFL", "14:40:00", "14:45:00"), ("NFS", "15:10:00", "15:40:00"),
         ("SCA", "17:20:00", "17:24:00"), ("TRTO", "19:20:00", None)],
        [("ECONOMY", 88.0), ("FLEX", 124.0), ("BUSINESS", 181.0)],
    ),
    (
        "RF-721", "TRTO-BUF", "southbound",
        [("TRTO", None, "08:10:00"), ("SCA", "09:40:00", "09:44:00"), ("NFS", "11:20:00", "11:50:00"),
         ("NFL", "12:15:00", "12:20:00"), ("BFX", "13:05:00", None)],
        [("ECONOMY", 96.0), ("FLEX", 132.0), ("BUSINESS", 189.0)],
    ),
    (
        "RF-723", "TRTO-BUF", "southbound",
        [("TRTO", None, "16:40:00"), ("SCA", "18:10:00", "18:14:00"), ("NFS", "19:50:00", "20:20:00"),
         ("NFL", "20:45:00", "20:50:00"), ("BFX", "21:35:00", None)],
        [("ECONOMY", 88.0), ("FLEX", 124.0), ("BUSINESS", 181.0)],
    ),
]

_AVAILABILITY_ROWS = [
    ("RF-720", "20260918", "ECONOMY", 24), ("RF-720", "20260918", "FLEX", 12),
    ("RF-720", "20260918", "BUSINESS", 8), ("RF-722", "20260918", "ECONOMY", 31),
    ("RF-722", "20260918", "FLEX", 18), ("RF-722", "20260918", "BUSINESS", 6),
    ("RF-724", "20260918", "ECONOMY", 40), ("RF-724", "20260918", "FLEX", 20),
    ("RF-724", "20260918", "BUSINESS", 10), ("RF-721", "20260920", "ECONOMY", 26),
    ("RF-721", "20260920", "FLEX", 14), ("RF-721", "20260920", "BUSINESS", 9),
    ("RF-723", "20260920", "ECONOMY", 35), ("RF-723", "20260920", "FLEX", 16),
    ("RF-723", "20260920", "BUSINESS", 7),
]


def _default_stations() -> Dict[str, Station]:
    return {
        code: Station(station_code=code, name=name, country=country, timezone=tz, border_crossing=border)
        for code, name, country, tz, border in _STATION_ROWS
    }


def _default_fare_rules() -> Dict[str, FareRule]:
    rows = [
        FareRule(
            fare_rule_code="ECON-50", refundable=True, changeable=True,
            free_cancellation_hours_before_departure=48, refund_percent_before_window=50,
            refund_percent_inside_window=0, change_fee_cad=25.0,
            description=("50% refund when cancelled at least 48 hours before scheduled departure; "
                         "CAD 25 change fee applies; no refund inside 48 hours."),
        ),
        FareRule(
            fare_rule_code="FLEX-FULL", refundable=True, changeable=True,
            free_cancellation_hours_before_departure=24, refund_percent_before_window=100,
            refund_percent_inside_window=0, change_fee_cad=0.0,
            description=("Full refund when cancelled at least 24 hours before scheduled departure; "
                         "changes free of charge; no refund inside 24 hours."),
        ),
    ]
    return {rule.fare_rule_code: rule for rule in rows}


def _default_versions() -> Dict[str, TimetableVersion]:
    rows = [
        TimetableVersion(
            version="2026-SUMMER-v6", feed_start_date="20260401", feed_end_date="20260531",
            published_at="2026-05-15T13:00:00+00:00", status="superseded", supersedes=None,
            superseded_by="2026-SUMMER-v7", superseded_on="20260601", notes="Spring corridor snapshot",
        ),
        TimetableVersion(
            version="2026-SUMMER-v7", feed_start_date="20260601", feed_end_date="20261031",
            published_at="2026-06-01T13:00:00+00:00", status="current", supersedes="2026-SUMMER-v6",
            superseded_by=None, superseded_on=None, notes="Summer corridor snapshot",
        ),
    ]
    return {row.version: row for row in rows}


def _default_services() -> Dict[str, RailService]:
    services: Dict[str, RailService] = {}
    for trip_id, route_id, direction, stops, fares in _SERVICE_SPECS:
        stop_times = [
            StopTime(stop_sequence=index + 1, station_code=code, arrival_local=arrival, departure_local=departure)
            for index, (code, arrival, departure) in enumerate(stops)
        ]
        services[trip_id] = RailService(
            trip_id=trip_id, route_id=route_id, direction=direction,
            origin_station_code=stops[0][0], destination_station_code=stops[-1][0],
            cross_border=True, reservation_required=True, service_calendar="DAILY",
            timetable_version="2026-SUMMER-v7",
            fares=[Fare(fare_class=cls, amount_cad=amount) for cls, amount in fares],
            stop_times=stop_times,
        )
    return services


def _default_availability() -> Dict[str, SeatAvailability]:
    return {
        f"{trip_id}|{service_date}|{fare_class}": SeatAvailability(
            trip_id=trip_id, service_date=service_date, fare_class=fare_class,
            places_remaining=places, status="available", as_of=INITIAL_TIME, reason="initial_loading",
        )
        for trip_id, service_date, fare_class, places in _AVAILABILITY_ROWS
    }


class RailFinderState(BaseModel):
    """Complete RailFinder state: reference data, timetable versions, runs, offers and notices."""

    current_time: str = Field(default=INITIAL_TIME, description="Environment clock, ISO 8601 instant.")
    stations: Dict[str, Station] = Field(default_factory=_default_stations, description="Stations by station_code.")
    fare_rules: Dict[str, FareRule] = Field(default_factory=_default_fare_rules, description="Fare rules by code.")
    timetable_versions: Dict[str, TimetableVersion] = Field(
        default_factory=_default_versions, description="Published timetable versions by version string."
    )
    rail_services: Dict[str, RailService] = Field(default_factory=_default_services, description="Runs by trip_id.")
    seat_availability: Dict[str, SeatAvailability] = Field(
        default_factory=_default_availability,
        description="Inventory rows keyed by trip_id|service_date|fare_class.",
    )
    fare_offers: Dict[str, FareOffer] = Field(default_factory=dict, description="Issued fare offers by offer_id.")
    schedule_changes: Dict[str, ScheduleChangeNotice] = Field(
        default_factory=dict, description="Schedule change notices by notice_id."
    )


AUTHORING_POLICY = {
    "seed": ["/stations", "/fare_rules", "/rail_services", "/timetable_versions", "/seat_availability"],
    "advance": ["/seat_availability"],
    "protected": [
        "/stations/*/station_code",
        "/fare_rules/*/fare_rule_code",
        "/rail_services/*/trip_id",
        "/timetable_versions/*/version",
        "/fare_offers/*/offer_id",
        "/seat_availability/*/trip_id",
        "/schedule_changes/*/notice_id",
    ],
    "collections": {
        "/stations": {"key": "station_code"},
        "/fare_rules": {"key": "fare_rule_code"},
        "/rail_services": {"key": "trip_id"},
        "/timetable_versions": {"key": "version"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants of an authored Seed/Advance state."""
    if not isinstance(after, dict):
        raise ValueError("RailFinder state must be a JSON object")
    try:
        state = RailFinderState(**after)
    except Exception as exc:  # ValidationError is a ValueError
        raise ValueError(f"RailFinder state is not loadable: {exc}")

    stations = state.stations
    rules = state.fare_rules
    versions = state.timetable_versions

    for trip in state.rail_services.values():
        if trip.origin_station_code not in stations:
            raise ValueError(
                f"RailService {trip.trip_id} field origin_station_code={trip.origin_station_code!r} must be a known "
                f"station code: {sorted(stations)}"
            )
        if trip.destination_station_code not in stations:
            raise ValueError(
                f"RailService {trip.trip_id} field destination_station_code={trip.destination_station_code!r} must be a "
                f"known station code: {sorted(stations)}"
            )
        if trip.timetable_version not in versions:
            raise ValueError(
                f"RailService {trip.trip_id} field timetable_version={trip.timetable_version!r} must be a published "
                f"version: {sorted(versions)}"
            )
        for stop in trip.stop_times:
            if stop.station_code not in stations:
                raise ValueError(
                    f"RailService {trip.trip_id} stop_times station_code={stop.station_code!r} must be a known station "
                    f"code: {sorted(stations)}"
                )

    for version in versions.values():
        for field_name in ("supersedes", "superseded_by"):
            ref = getattr(version, field_name)
            if ref is not None and ref not in versions:
                raise ValueError(
                    f"TimetableVersion {version.version} field {field_name}={ref!r} must name a published version: "
                    f"{sorted(versions)}"
                )

    for offer in state.fare_offers.values():
        trip = state.rail_services.get(offer.trip_id)
        if trip is None:
            raise ValueError(f"FareOffer {offer.offer_id} field trip_id={offer.trip_id!r} must name a rail service")
        if offer.fare_rule_code not in rules:
            raise ValueError(
                f"FareOffer {offer.offer_id} field fare_rule_code={offer.fare_rule_code!r} must be a known rule: "
                f"{sorted(rules)}"
            )
        if offer.timetable_version not in versions:
            raise ValueError(
                f"FareOffer {offer.offer_id} field timetable_version={offer.timetable_version!r} must be a published "
                f"version"
            )
        fare = next((f for f in trip.fares if f.fare_class == offer.fare_class), None)
        if fare is None:
            raise ValueError(
                f"FareOffer {offer.offer_id} field fare_class={offer.fare_class!r} has no fare on {trip.trip_id}"
            )
        expected = (Decimal(str(fare.amount_cad)) * offer.travellers).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if Decimal(str(offer.price.amount)) != expected or offer.price.currency != "CAD":
            raise ValueError(
                f"FareOffer {offer.offer_id} field price must be CAD {expected} (fare x travellers), "
                f"got {offer.price.currency} {offer.price.amount}"
            )

    for row in state.seat_availability.values():
        if row.trip_id not in state.rail_services:
            raise ValueError(
                f"SeatAvailability {row.trip_id}|{row.service_date}|{row.fare_class} field trip_id={row.trip_id!r} "
                f"must name a rail service"
            )

    for notice in state.schedule_changes.values():
        if notice.trip_id not in state.rail_services:
            raise ValueError(
                f"ScheduleChangeNotice {notice.notice_id} field trip_id={notice.trip_id!r} must name a rail service"
            )
        for field_name in ("previous_timetable_version", "new_timetable_version"):
            ref = getattr(notice, field_name)
            if ref not in versions:
                raise ValueError(
                    f"ScheduleChangeNotice {notice.notice_id} field {field_name}={ref!r} must name a published version"
                )


class RailFinder:
    """Rail operator's timetable-and-fares service for the Buffalo-Toronto corridor."""

    def __init__(self, config: dict):
        self.config = RailFinderState(**config)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _err(code: str, message: str, field: Optional[str] = None) -> dict:
        error = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"error": error}

    @staticmethod
    def _parse_instant(value):
        if not isinstance(value, str):
            return None
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed

    def _now(self) -> datetime:
        parsed = self._parse_instant(self.config.current_time)
        if parsed is None:
            return datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)
        return parsed

    @staticmethod
    def _parse_service_date(value):
        if not isinstance(value, str) or len(value) != 8 or not value.isdigit():
            return None
        try:
            parsed = date(int(value[0:4]), int(value[4:6]), int(value[6:8]))
        except ValueError:
            return None
        if parsed.strftime("%Y%m%d") != value:
            return None
        return parsed

    @staticmethod
    def _zone(tz_name: str):
        if ZoneInfo is not None:
            try:
                return ZoneInfo(tz_name)
            except Exception:
                pass
        return timezone(timedelta(hours=-4))

    def _local_dt(self, service_date: str, hhmmss: Optional[str], tz_name: str):
        if hhmmss is None:
            return None
        parsed = self._parse_service_date(service_date)
        if parsed is None:
            return None
        try:
            hour, minute, second = [int(part) for part in hhmmss.split(":")]
        except Exception:
            return None
        naive = datetime(parsed.year, parsed.month, parsed.day, hour, minute, second)
        return naive.replace(tzinfo=self._zone(tz_name))

    def _local_iso(self, service_date: str, hhmmss: Optional[str], tz_name: str):
        moment = self._local_dt(service_date, hhmmss, tz_name)
        return moment.isoformat() if moment is not None else None

    @staticmethod
    def _money(value) -> Decimal:
        return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    @staticmethod
    def _rule_code_for(fare_class: str) -> str:
        return "ECON-50" if fare_class == "ECONOMY" else "FLEX-FULL"

    def _current_version(self):
        current = [v for v in self.config.timetable_versions.values() if v.status == "current"]
        if not current:
            return None
        current.sort(key=lambda v: (v.published_at, v.version))
        return current[-1]

    def _check_service_date(self, service_date):
        if self._parse_service_date(service_date) is None:
            return self._err("invalid_service_date", "service_date must be a calendar date in YYYYMMDD form", "service_date")
        current = self._current_version()
        if current is None:
            return self._err("no_current_timetable", "No timetable version is currently published", "service_date")
        if not (current.feed_start_date <= service_date <= current.feed_end_date):
            return self._err(
                "service_date_out_of_coverage",
                f"service_date {service_date} is outside the current timetable coverage "
                f"{current.feed_start_date}-{current.feed_end_date}",
                "service_date",
            )
        return None

    def _notice_active(self, notice: ScheduleChangeNotice, now: Optional[datetime] = None) -> bool:
        moment = now or self._now()
        start = self._parse_instant(notice.active_period_start)
        if start is None or moment < start:
            return False
        if notice.active_period_end is None:
            return True
        end = self._parse_instant(notice.active_period_end)
        if end is None:
            return True
        return moment <= end

    def _governing_notice(self, trip_id: str, service_date: str, exclude: Optional[str] = None):
        now = self._now()
        candidates = [
            notice
            for notice in self.config.schedule_changes.values()
            if notice.trip_id == trip_id
            and notice.service_date == service_date
            and notice.status == "published"
            and notice.notice_id != exclude
            and self._notice_active(notice, now)
        ]
        if not candidates:
            return None
        candidates.sort(key=lambda n: (n.published_at, n.notice_id))
        return candidates[-1]

    def _version_in_force(self, trip_id: str, service_date: str, exclude: Optional[str] = None):
        trip = self.config.rail_services.get(trip_id)
        if trip is None:
            return None, None
        notice = self._governing_notice(trip_id, service_date, exclude)
        if notice is not None:
            return notice.new_timetable_version, notice.notice_id
        return trip.timetable_version, None

    def _operating(self, notice) -> bool:
        if notice is None:
            return True
        return notice.schedule_relationship not in ("CANCELED", "DELETED")

    def _availability_row(self, trip_id: str, service_date: str, fare_class: str):
        return self.config.seat_availability.get(f"{trip_id}|{service_date}|{fare_class}")

    def _places(self, trip_id: str, service_date: str, fare_class: str):
        row = self._availability_row(trip_id, service_date, fare_class)
        return (row.places_remaining if row is not None else 0), row

    @staticmethod
    def _availability_status(places: int, travellers: int, has_row: bool) -> str:
        if not has_row:
            return "not available"
        if places <= 0:
            return "sold out"
        if places < travellers:
            return "insufficient"
        return "available"

    def _offer_state(self, offer: FareOffer):
        now = self._now()
        expires = self._parse_instant(offer.offer_expires_at)
        if expires is not None and now > expires:
            return "expired", None
        notice = self._governing_notice(offer.trip_id, offer.service_date)
        if notice is not None and notice.schedule_relationship in ("CANCELED", "DELETED"):
            kind = "service_deleted" if notice.schedule_relationship == "DELETED" else "service_canceled"
            return "withdrawn", f"{kind}: {notice.notice_id}"
        return "issued", None

    def _trip_endpoints(self, trip: RailService, service_date: str) -> dict:
        stops = sorted(trip.stop_times, key=lambda s: s.stop_sequence)
        origin_station = self.config.stations.get(stops[0].station_code)
        destination_station = self.config.stations.get(stops[-1].station_code)
        origin_tz = origin_station.timezone if origin_station else "America/New_York"
        destination_tz = destination_station.timezone if destination_station else "America/Toronto"
        return {
            "departure_local": stops[0].departure_local,
            "arrival_local": stops[-1].arrival_local,
            "departure_at": self._local_iso(service_date, stops[0].departure_local, origin_tz),
            "arrival_at": self._local_iso(service_date, stops[-1].arrival_local, destination_tz),
            "origin_tz": origin_tz,
        }

    def _fare_rule_out(self, code: str) -> Optional[dict]:
        rule = self.config.fare_rules.get(code)
        if rule is None:
            return None
        return {
            "fare_rule_code": rule.fare_rule_code,
            "refundable": rule.refundable,
            "changeable": rule.changeable,
            "free_cancellation_hours_before_departure": rule.free_cancellation_hours_before_departure,
            "refund_percent_before_window": rule.refund_percent_before_window,
            "refund_percent_inside_window": rule.refund_percent_inside_window,
            "change_fee_cad": float(rule.change_fee_cad),
            "description": rule.description,
        }

    def _notice_out(self, notice: ScheduleChangeNotice, extra: Optional[dict] = None) -> dict:
        payload = {
            "notice_id": notice.notice_id,
            "trip_id": notice.trip_id,
            "service_date": notice.service_date,
            "previous_timetable_version": notice.previous_timetable_version,
            "new_timetable_version": notice.new_timetable_version,
            "schedule_relationship": notice.schedule_relationship,
            "effect": notice.effect,
            "cause": notice.cause,
            "severity_level": notice.severity_level,
            "header_text": notice.header_text,
            "description_text": notice.description_text,
            "active_period_start": notice.active_period_start,
            "active_period_end": notice.active_period_end,
            "published_at": notice.published_at,
            "status": notice.status,
            "supersedes": notice.supersedes,
            "superseded_by": notice.superseded_by,
            "correction_reason": notice.correction_reason,
            "retracted_at": notice.retracted_at,
        }
        if extra:
            payload.update(extra)
        return payload

    def _version_out(self, version: TimetableVersion) -> dict:
        return {
            "version": version.version,
            "feed_start_date": version.feed_start_date,
            "feed_end_date": version.feed_end_date,
            "published_at": version.published_at,
            "status": version.status,
            "supersedes": version.supersedes,
            "superseded_by": version.superseded_by,
            "superseded_on": version.superseded_on,
            "notes": version.notes,
            "withdrawn_at": version.withdrawn_at,
            "withdrawal_reason": version.withdrawal_reason,
        }

    def _new_offer_id(self, trip_id: str, service_date: str, fare_class: str, travellers: int) -> str:
        base = f"OFR-{trip_id.replace('-', '')}-{service_date}-{fare_class}-{travellers}"
        if base not in self.config.fare_offers:
            return base
        counter = 2
        while f"{base}-{counter}" in self.config.fare_offers:
            counter += 1
        return f"{base}-{counter}"

    def _new_notice_id(self, trip_id: str, service_date: str) -> str:
        base = f"notice-{trip_id}-{service_date}"
        if base not in self.config.schedule_changes:
            return base
        counter = 1
        while f"{base}-c{counter}" in self.config.schedule_changes:
            counter += 1
        return f"{base}-c{counter}"

    def _offer_out(self, offer: FareOffer) -> dict:
        trip = self.config.rail_services.get(offer.trip_id)
        endpoints = self._trip_endpoints(trip, offer.service_date) if trip else {}
        status, reason = self._offer_state(offer)
        places, row = self._places(offer.trip_id, offer.service_date, offer.fare_class)
        return {
            "offer_id": offer.offer_id,
            "trip_id": offer.trip_id,
            "service_date": offer.service_date,
            "fare_class": offer.fare_class,
            "travellers": offer.travellers,
            "price": {"currency": offer.price.currency, "amount": float(offer.price.amount)},
            "timetable_version": offer.timetable_version,
            "timetable_version_current": self._version_in_force(offer.trip_id, offer.service_date)[0],
            "fare_rule_code": offer.fare_rule_code,
            "fare_rule": self._fare_rule_out(offer.fare_rule_code),
            "departure_at": endpoints.get("departure_at"),
            "arrival_at": endpoints.get("arrival_at"),
            "free_cancellation_deadline": offer.free_cancellation_deadline,
            "offer_expires_at": offer.offer_expires_at,
            "status": status,
            "withdrawal_reason": reason,
            "availability_status": self._availability_status(places, offer.travellers, row is not None),
            "places_remaining": places,
        }

    # ------------------------------------------------------------------ reference reads
    @tool
    def list_stations(self, country: Optional[str] = None) -> dict:
        """List the corridor stations the operator serves, ordered by station code.

        Args:
            country: Optional ISO 3166-1 alpha-2 filter, US or CA; omit to list all six
                corridor stations.

        Returns:
            {"count": int, "stations": [{station_code, name, country, timezone, border_crossing}]}.
            Use station_code values as origin_station_code and destination_station_code in
            search_rail_offers.
        """
        if country is not None:
            if not isinstance(country, str) or country not in ("US", "CA"):
                return self._err("invalid_country", "country must be US or CA", "country")
        rows = sorted(self.config.stations.values(), key=lambda s: s.station_code)
        if country is not None:
            rows = [s for s in rows if s.country == country]
        return {
            "count": len(rows),
            "stations": [
                {
                    "station_code": s.station_code,
                    "name": s.name,
                    "country": s.country,
                    "timezone": s.timezone,
                    "border_crossing": s.border_crossing,
                }
                for s in rows
            ],
        }

    @tool
    def list_fare_rules(self) -> dict:
        """List the operator's published cancellation and change terms.

        Args:
            None.

        Returns:
            {"count": int, "fare_rules": [...]} where each rule carries fare_rule_code,
            refund window hours, refund percentages, change_fee_cad and description. Every
            offer names one of these rules by fare_rule_code.
        """
        codes = sorted(self.config.fare_rules)
        return {
            "count": len(codes),
            "fare_rules": [self._fare_rule_out(code) for code in codes],
        }

    @tool
    def list_timetable_versions(self, status: Optional[str] = None) -> dict:
        """List published timetable snapshots with coverage dates and supersession links.

        Args:
            status: Optional filter: current, superseded or withdrawn.

        Returns:
            {"count": int, "timetable_versions": [...]} newest published first, each with
            feed_start_date, feed_end_date, published_at, status, supersedes, superseded_by
            and superseded_on.
        """
        if status is not None:
            if not isinstance(status, str) or status not in ("current", "superseded", "withdrawn"):
                return self._err(
                    "invalid_status", "status must be current, superseded or withdrawn", "status"
                )
        rows = sorted(
            self.config.timetable_versions.values(),
            key=lambda v: (v.published_at, v.version),
            reverse=True,
        )
        if status is not None:
            rows = [v for v in rows if v.status == status]
        return {"count": len(rows), "timetable_versions": [self._version_out(v) for v in rows]}

    @tool
    def get_rail_service(self, trip_id: str, service_date: str) -> dict:
        """Return one scheduled run with stop times, fares and the version in force on a date.

        Args:
            trip_id: Operator trip identifier from search_rail_offers, e.g. RF-720.
            service_date: Service date in YYYYMMDD, e.g. 20260918; must fall inside the
                current timetable version's coverage.

        Returns:
            The run with local and UTC-offset stop times, its fare table,
            base_timetable_version, timetable_version_in_force, governing_notice_id and
            operating (false when a governing notice cancels or deletes the run).
        """
        trip = self.config.rail_services.get(trip_id) if isinstance(trip_id, str) else None
        if trip is None:
            return self._err("trip_not_found", f"No rail service exists with trip_id {trip_id}", "trip_id")
        problem = self._check_service_date(service_date)
        if problem is not None:
            return problem
        notice = self._governing_notice(trip_id, service_date)
        version_in_force = notice.new_timetable_version if notice is not None else trip.timetable_version
        stops = sorted(trip.stop_times, key=lambda s: s.stop_sequence)
        stop_payload = []
        for stop in stops:
            station = self.config.stations.get(stop.station_code)
            tz_name = station.timezone if station else "America/New_York"
            stop_payload.append(
                {
                    "stop_sequence": stop.stop_sequence,
                    "station_code": stop.station_code,
                    "arrival_local": stop.arrival_local,
                    "departure_local": stop.departure_local,
                    "arrival_at": self._local_iso(service_date, stop.arrival_local, tz_name),
                    "departure_at": self._local_iso(service_date, stop.departure_local, tz_name),
                }
            )
        return {
            "trip_id": trip.trip_id,
            "route_id": trip.route_id,
            "direction": trip.direction,
            "origin_station_code": trip.origin_station_code,
            "destination_station_code": trip.destination_station_code,
            "cross_border": trip.cross_border,
            "reservation_required": trip.reservation_required,
            "service_calendar": trip.service_calendar,
            "service_date": service_date,
            "base_timetable_version": trip.timetable_version,
            "timetable_version_in_force": version_in_force,
            "governing_notice_id": notice.notice_id if notice is not None else None,
            "operating": self._operating(notice),
            "fares": [{"fare_class": f.fare_class, "amount_cad": float(f.amount_cad)} for f in trip.fares],
            "stop_times": stop_payload,
        }

    # ------------------------------------------------------------------ quoting
    @staticmethod
    def _parse_hhmm(value):
        if not isinstance(value, str):
            return None
        parts = value.strip().split(":")
        if len(parts) not in (2, 3):
            return None
        try:
            numbers = [int(p) for p in parts]
        except ValueError:
            return None
        if any(n < 0 for n in numbers):
            return None
        hour, minute = numbers[0], numbers[1]
        second = numbers[2] if len(numbers) == 3 else 0
        if hour > 47 or minute > 59 or second > 59:
            return None
        return hour * 3600 + minute * 60 + second

    def _stop_window(self, trip: RailService, origin: str, destination: str):
        stops = sorted(trip.stop_times, key=lambda s: s.stop_sequence)
        origin_index = next((i for i, s in enumerate(stops) if s.station_code == origin), None)
        destination_index = next((i for i, s in enumerate(stops) if s.station_code == destination), None)
        if origin_index is None or destination_index is None:
            return None
        if origin_index >= destination_index:
            return None
        return stops[origin_index], stops[destination_index]

    def _deadline_iso(self, service_date: str, departure_local: str, tz_name: str, hours: int) -> Optional[str]:
        departure = self._local_dt(service_date, departure_local, tz_name)
        if departure is None:
            return None
        return (departure - timedelta(hours=hours)).isoformat()

    @tool
    def search_rail_offers(
        self,
        origin_station_code: str,
        destination_station_code: str,
        service_date: str,
        travellers: int,
        fare_class: Optional[str] = None,
        earliest_departure_local: Optional[str] = None,
    ) -> dict:
        """Quote every operating corridor run between two stations on a service date.

        Args:
            origin_station_code: Departure station code from list_stations, e.g. BFX.
            destination_station_code: Arrival station code from list_stations, e.g. TRTO.
            service_date: Travel date in YYYYMMDD, e.g. 20260918; must fall inside the
                current timetable version's coverage.
            travellers: Party size being priced, 1 or more; multiplies the per-traveller
                fare and decides the availability status.
            fare_class: Optional class filter: ECONOMY, FLEX or BUSINESS; omit for all.
            earliest_departure_local: Optional HH:MM local departure threshold at the origin
                station's time zone; earlier runs are omitted.

        Returns:
            {"count", "offers": [...]} ordered by departure, each with offer_id (null when the
            run is cancelled), CAD price, departure_at/arrival_at, timetable_version,
            fare_rule_code, free_cancellation_deadline, offer_expires_at, availability_status
            and places_remaining. Quotes expire 30 minutes after issue.
        """
        if not isinstance(origin_station_code, str) or origin_station_code not in self.config.stations:
            return self._err(
                "unknown_station", f"No station exists with station_code {origin_station_code}",
                "origin_station_code",
            )
        if not isinstance(destination_station_code, str) or destination_station_code not in self.config.stations:
            return self._err(
                "unknown_station", f"No station exists with station_code {destination_station_code}",
                "destination_station_code",
            )
        if origin_station_code == destination_station_code:
            return self._err(
                "invalid_route", "origin_station_code and destination_station_code must differ",
                "destination_station_code",
            )
        problem = self._check_service_date(service_date)
        if problem is not None:
            return problem
        if isinstance(travellers, bool) or not isinstance(travellers, int) or travellers < 1:
            return self._err("invalid_travellers", "travellers must be an integer of 1 or more", "travellers")
        if fare_class is not None and (not isinstance(fare_class, str) or fare_class not in ("ECONOMY", "FLEX", "BUSINESS")):
            return self._err("invalid_fare_class", "fare_class must be ECONOMY, FLEX or BUSINESS", "fare_class")
        threshold = None
        if earliest_departure_local is not None:
            threshold = self._parse_hhmm(earliest_departure_local)
            if threshold is None:
                return self._err(
                    "invalid_earliest_departure",
                    "earliest_departure_local must be a local HH:MM departure time",
                    "earliest_departure_local",
                )

        current = self._current_version()
        now = self._now()
        expires_at = (now + timedelta(minutes=OFFER_WINDOW_MINUTES)).isoformat()

        candidates = []
        for trip in self.config.rail_services.values():
            window = self._stop_window(trip, origin_station_code, destination_station_code)
            if window is None:
                continue
            origin_stop, destination_stop = window
            if threshold is not None:
                departure_seconds = self._parse_hhmm(origin_stop.departure_local or "00:00:00")
                if departure_seconds is None or departure_seconds < threshold:
                    continue
            candidates.append((trip, origin_stop, destination_stop))

        def departure_key(item):
            trip, origin_stop, _ = item
            return (self._parse_hhmm(origin_stop.departure_local or "00:00:00") or 0, trip.trip_id)

        candidates.sort(key=departure_key)

        origin_station = self.config.stations[origin_station_code]
        destination_station = self.config.stations[destination_station_code]
        offer_payload = []
        new_offers: List[FareOffer] = []
        for trip, origin_stop, destination_stop in candidates:
            notice = self._governing_notice(trip.trip_id, service_date)
            operating = self._operating(notice)
            version = notice.new_timetable_version if notice is not None else trip.timetable_version
            departure_at = self._local_iso(service_date, origin_stop.departure_local, origin_station.timezone)
            arrival_at = self._local_iso(service_date, destination_stop.arrival_local, destination_station.timezone)
            fares = sorted(trip.fares, key=lambda f: f.fare_class)
            for fare in fares:
                if fare_class is not None and fare.fare_class != fare_class:
                    continue
                if not operating:
                    offer_payload.append(
                        {
                            "offer_id": None,
                            "trip_id": trip.trip_id,
                            "fare_class": fare.fare_class,
                            "travellers": travellers,
                            "price": {
                                "currency": "CAD",
                                "amount": float(self._money(Decimal(str(fare.amount_cad)) * travellers)),
                            },
                            "departure_at": departure_at,
                            "arrival_at": arrival_at,
                            "departure_local": origin_stop.departure_local,
                            "arrival_local": destination_stop.arrival_local,
                            "timetable_version": version,
                            "fare_rule_code": self._rule_code_for(fare.fare_class),
                            "free_cancellation_deadline": None,
                            "offer_expires_at": None,
                            "availability_status": "not available",
                            "places_remaining": 0,
                            "operating": False,
                            "governing_notice_id": notice.notice_id if notice is not None else None,
                        }
                    )
                    continue
                rule_code = self._rule_code_for(fare.fare_class)
                rule = self.config.fare_rules[rule_code]
                places, row = self._places(trip.trip_id, service_date, fare.fare_class)
                availability = self._availability_status(places, travellers, row is not None)
                amount = self._money(Decimal(str(fare.amount_cad)) * travellers)
                offer_id = self._new_offer_id(trip.trip_id, service_date, fare.fare_class, travellers)
                offer = FareOffer(
                    offer_id=offer_id,
                    trip_id=trip.trip_id,
                    service_date=service_date,
                    fare_class=fare.fare_class,
                    travellers=travellers,
                    price=Price(currency="CAD", amount=float(amount)),
                    timetable_version=version,
                    fare_rule_code=rule_code,
                    free_cancellation_deadline=self._deadline_iso(
                        service_date, origin_stop.departure_local or "00:00:00", origin_station.timezone,
                        rule.free_cancellation_hours_before_departure,
                    ),
                    offer_expires_at=expires_at,
                    availability_status=availability,
                    places_remaining=places,
                )
                new_offers.append(offer)
                offer_payload.append(
                    {
                        "offer_id": offer_id,
                        "trip_id": trip.trip_id,
                        "fare_class": fare.fare_class,
                        "travellers": travellers,
                        "price": {"currency": "CAD", "amount": float(amount)},
                        "departure_at": departure_at,
                        "arrival_at": arrival_at,
                        "departure_local": origin_stop.departure_local,
                        "arrival_local": destination_stop.arrival_local,
                        "timetable_version": version,
                        "fare_rule_code": rule_code,
                        "free_cancellation_deadline": offer.free_cancellation_deadline,
                        "offer_expires_at": offer.offer_expires_at,
                        "availability_status": availability,
                        "places_remaining": places,
                        "operating": True,
                        "governing_notice_id": notice.notice_id if notice is not None else None,
                    }
                )

        for offer in new_offers:
            self.config.fare_offers[offer.offer_id] = offer

        return {
            "origin_station_code": origin_station_code,
            "destination_station_code": destination_station_code,
            "service_date": service_date,
            "timetable_version_current": current.version if current is not None else None,
            "count": len(offer_payload),
            "offers": offer_payload,
        }

    @tool
    def get_fare_offer(self, offer_id: str) -> dict:
        """Read one issued quote with its terms, fare rule and live availability.

        Args:
            offer_id: Quote identifier from search_rail_offers, e.g.
                OFR-RF720-20260918-ECONOMY-2.

        Returns:
            The quote with price, travellers, fare_rule_code and the full fare_rule,
            departure_at/arrival_at, free_cancellation_deadline, offer_expires_at, the status
            computed now (issued, expired or withdrawn with withdrawal_reason),
            availability_status recomputed now, and timetable_version alongside
            timetable_version_current.
        """
        offer = self.config.fare_offers.get(offer_id) if isinstance(offer_id, str) else None
        if offer is None:
            return self._err("offer_not_found", f"No fare offer exists with offer_id {offer_id}", "offer_id")
        return self._offer_out(offer)

    @tool
    def check_seat_availability(
        self, trip_id: str, service_date: str, fare_class: str, travellers: int
    ) -> dict:
        """Report places remaining on a run for a fare class against a party size.

        Args:
            trip_id: Operator trip identifier, e.g. RF-722.
            service_date: Service date in YYYYMMDD, e.g. 20260918; must fall inside the
                current timetable version's coverage.
            fare_class: ECONOMY, FLEX or BUSINESS.
            travellers: Party size the status is judged against, 1 or more.

        Returns:
            {"trip_id", "service_date", "fare_class", "travellers", "places_remaining",
            "status", "as_of", "reason", "operating", "governing_notice_id",
            "timetable_version_in_force"}. A class with no inventory row returns 0 places and
            status not available.
        """
        trip = self.config.rail_services.get(trip_id) if isinstance(trip_id, str) else None
        if trip is None:
            return self._err("trip_not_found", f"No rail service exists with trip_id {trip_id}", "trip_id")
        problem = self._check_service_date(service_date)
        if problem is not None:
            return problem
        if not isinstance(fare_class, str) or fare_class not in ("ECONOMY", "FLEX", "BUSINESS"):
            return self._err("invalid_fare_class", "fare_class must be ECONOMY, FLEX or BUSINESS", "fare_class")
        if isinstance(travellers, bool) or not isinstance(travellers, int) or travellers < 1:
            return self._err("invalid_travellers", "travellers must be an integer of 1 or more", "travellers")
        places, row = self._places(trip_id, service_date, fare_class)
        notice = self._governing_notice(trip_id, service_date)
        operating = self._operating(notice)
        status = self._availability_status(places, travellers, row is not None)
        if not operating:
            status = "not available"
        return {
            "trip_id": trip_id,
            "service_date": service_date,
            "fare_class": fare_class,
            "travellers": travellers,
            "places_remaining": places,
            "status": status,
            "as_of": row.as_of if row is not None else None,
            "reason": row.reason if row is not None else "no_inventory_row",
            "operating": operating,
            "governing_notice_id": notice.notice_id if notice is not None else None,
            "timetable_version_in_force": (
                notice.new_timetable_version if notice is not None else trip.timetable_version
            ),
        }

    @tool
    def revalidate_offer(self, offer_id: str, timetable_version: str, travellers: int) -> dict:
        """Revalidate a held quote before purchase; reserves nothing and writes nothing.

        Args:
            offer_id: Quote identifier the caller holds as provider_offer_id, e.g.
                OFR-RF722-20260918-FLEX-2.
            timetable_version: The version the caller recorded with the offer, e.g.
                2026-SUMMER-v7; compared with the version in force for the trip and date.
            travellers: Party size being purchased; must equal the party the offer priced.

        Returns:
            {"valid": bool, "reason": null or one of expired, party_size_mismatch,
            trip_canceled, stale_version, sold_out, insufficient_places} plus
            recorded/current timetable version, places_remaining, quoted_travellers,
            governing_notice_id, replacement_offer_id, price, fare_rule_code, departure_at and
            free_cancellation_deadline.
        """
        offer = self.config.fare_offers.get(offer_id) if isinstance(offer_id, str) else None
        if offer is None:
            return self._err("offer_not_found", f"No fare offer exists with offer_id {offer_id}", "offer_id")
        if isinstance(travellers, bool) or not isinstance(travellers, int) or travellers < 1:
            return self._err("invalid_travellers", "travellers must be an integer of 1 or more", "travellers")
        if not isinstance(timetable_version, str) or not timetable_version.strip():
            return self._err(
                "invalid_timetable_version", "timetable_version must be the recorded version string",
                "timetable_version",
            )

        now = self._now()
        expires = self._parse_instant(offer.offer_expires_at)
        expired = expires is not None and now > expires
        notice = self._governing_notice(offer.trip_id, offer.service_date)
        current_version = notice.new_timetable_version if notice is not None else (
            self.config.rail_services[offer.trip_id].timetable_version
        )
        cancelled = notice is not None and notice.schedule_relationship in ("CANCELED", "DELETED")
        places, row = self._places(offer.trip_id, offer.service_date, offer.fare_class)

        reason = None
        if expired:
            reason = "expired"
        elif travellers != offer.travellers:
            reason = "party_size_mismatch"
        elif cancelled:
            reason = "trip_canceled"
        elif timetable_version != current_version or offer.timetable_version != current_version:
            reason = "stale_version"
        elif row is None or places <= 0:
            reason = "sold_out"
        elif places < travellers:
            reason = "insufficient_places"

        replacement = None
        if reason is not None:
            matches = []
            for other in self.config.fare_offers.values():
                if other.offer_id == offer.offer_id:
                    continue
                if (
                    other.trip_id == offer.trip_id
                    and other.service_date == offer.service_date
                    and other.fare_class == offer.fare_class
                    and other.travellers == travellers
                    and other.timetable_version == current_version
                ):
                    state, _ = self._offer_state(other)
                    other_expires = self._parse_instant(other.offer_expires_at)
                    if state == "issued" and other_expires is not None and now <= other_expires:
                        other_places, other_row = self._places(other.trip_id, other.service_date, other.fare_class)
                        if other_row is not None and other_places >= travellers:
                            matches.append(other.offer_id)
            matches.sort()
            replacement = matches[0] if matches else None

        trip = self.config.rail_services.get(offer.trip_id)
        endpoints = self._trip_endpoints(trip, offer.service_date) if trip else {}
        return {
            "valid": reason is None,
            "reason": reason,
            "offer_id": offer.offer_id,
            "trip_id": offer.trip_id,
            "service_date": offer.service_date,
            "fare_class": offer.fare_class,
            "recorded_timetable_version": offer.timetable_version,
            "caller_timetable_version": timetable_version,
            "current_timetable_version": current_version,
            "quoted_travellers": offer.travellers,
            "travellers": travellers,
            "places_remaining": places,
            "governing_notice_id": notice.notice_id if notice is not None else None,
            "replacement_offer_id": replacement,
            "price": {"currency": offer.price.currency, "amount": float(offer.price.amount)},
            "fare_rule_code": offer.fare_rule_code,
            "departure_at": endpoints.get("departure_at"),
            "arrival_at": endpoints.get("arrival_at"),
            "free_cancellation_deadline": offer.free_cancellation_deadline,
            "offer_expires_at": offer.offer_expires_at,
        }

    # ------------------------------------------------------------------ timetable maintenance
    @tool
    def publish_timetable_version(
        self, version: str, feed_start_date: str, feed_end_date: str, notes: str
    ) -> dict:
        """Publish a new immutable timetable snapshot and make it the current version.

        Args:
            version: New GTFS feed_version string, unique among published versions, e.g.
                2026-SUMMER-v8.
            feed_start_date: First service date covered, YYYYMMDD, e.g. 20260601.
            feed_end_date: Last service date covered, YYYYMMDD, on or after feed_start_date.
            notes: Publication note retained on the version.

        Returns:
            {"published": {...version record...}, "superseded": {...} or null}. Publishing a
            version alone changes no trip's version in force; only a published change notice
            makes offers for its trip and date stale.
        """
        if not isinstance(version, str) or not version.strip():
            return self._err("invalid_version", "version must be a non-blank version string", "version")
        if version in self.config.timetable_versions:
            return self._err(
                "duplicate_version", f"Timetable version {version} already exists", "version"
            )
        for field_name, value in (("feed_start_date", feed_start_date), ("feed_end_date", feed_end_date)):
            if self._parse_service_date(value) is None:
                return self._err(
                    "invalid_feed_date", f"{field_name} must be a calendar date in YYYYMMDD form", field_name
                )
        if feed_end_date < feed_start_date:
            return self._err(
                "invalid_coverage",
                f"feed_end_date {feed_end_date} must not precede feed_start_date {feed_start_date}",
                "feed_end_date",
            )
        if not isinstance(notes, str):
            return self._err("invalid_notes", "notes must be a string", "notes")

        previous = self._current_version()
        record = TimetableVersion(
            version=version,
            feed_start_date=feed_start_date,
            feed_end_date=feed_end_date,
            published_at=self.config.current_time,
            status="current",
            supersedes=previous.version if previous is not None else None,
            superseded_by=None,
            superseded_on=None,
            notes=notes,
        )
        self.config.timetable_versions[version] = record
        superseded_payload = None
        if previous is not None:
            previous.status = "superseded"
            previous.superseded_by = version
            previous.superseded_on = feed_start_date
            superseded_payload = {
                "version": previous.version,
                "status": previous.status,
                "superseded_by": previous.superseded_by,
                "superseded_on": previous.superseded_on,
            }
        return {"published": self._version_out(record), "superseded": superseded_payload}

    @tool
    def withdraw_timetable_version(self, version: str, reason: str) -> dict:
        """Withdraw a current timetable version published in error, restoring its predecessor.

        Args:
            version: Timetable version to withdraw, e.g. 2026-SUMMER-v8; must be current,
                unused by any schedule change notice and not a run's base version.
            reason: Why the version is withdrawn, retained with the withdrawal.

        Returns:
            {"withdrawn_version", "reason", "withdrawn_at", "restored"} where restored is the
            version returned to current status, or null when nothing preceded it. Refuses when
            the version is in use; correct or supersede it instead.
        """
        record = self.config.timetable_versions.get(version) if isinstance(version, str) else None
        if record is None:
            return self._err(
                "version_not_found", f"No timetable version exists with version {version}", "version"
            )
        if record.status != "current":
            return self._err(
                "version_not_current",
                f"Timetable version {version} is {record.status} and cannot be withdrawn",
                "version",
            )
        for trip in self.config.rail_services.values():
            if trip.timetable_version == version:
                return self._err(
                    "version_in_use",
                    f"Timetable version {version} is the base version of rail service {trip.trip_id} "
                    f"and cannot be withdrawn",
                    "version",
                )
        for notice in self.config.schedule_changes.values():
            if version in (notice.previous_timetable_version, notice.new_timetable_version):
                return self._err(
                    "version_in_use",
                    f"Timetable version {version} is named by schedule change notice {notice.notice_id} "
                    f"({notice.status}) and cannot be withdrawn; correct or supersede it instead",
                    "version",
                )
        if not isinstance(reason, str) or not reason.strip():
            return self._err("invalid_reason", "reason must be a non-blank string", "reason")

        record.status = "withdrawn"
        record.withdrawn_at = self.config.current_time
        record.withdrawal_reason = reason
        restored = None
        if record.supersedes is not None:
            prior = self.config.timetable_versions.get(record.supersedes)
            if prior is not None and prior.status == "superseded":
                prior.status = "current"
                prior.superseded_by = None
                prior.superseded_on = None
                restored = self._version_out(prior)
        return {
            "withdrawn_version": record.version,
            "reason": reason,
            "withdrawn_at": record.withdrawn_at,
            "restored": restored,
        }

    @tool
    def update_seat_availability(
        self, trip_id: str, service_date: str, fare_class: str, places_remaining: int, reason: str
    ) -> dict:
        """Set the sellable places for one run, service date and fare class.

        Args:
            trip_id: Operator trip identifier, e.g. RF-720.
            service_date: Service date in YYYYMMDD, e.g. 20260918; must fall inside the
                current timetable version's coverage.
            fare_class: ECONOMY, FLEX or BUSINESS.
            places_remaining: New sellable place count for this class, 0 or more; 0 marks the
                class sold out.
            reason: Inventory note retained on the row and returned by check_seat_availability.

        Returns:
            The stored row {trip_id, service_date, fare_class, places_remaining, status, as_of,
            reason}. Issued quotes keep their recorded facts; later checks recompute availability
            from this row. No seat is held for any caller.
        """
        trip = self.config.rail_services.get(trip_id) if isinstance(trip_id, str) else None
        if trip is None:
            return self._err("trip_not_found", f"No rail service exists with trip_id {trip_id}", "trip_id")
        problem = self._check_service_date(service_date)
        if problem is not None:
            return problem
        if not isinstance(fare_class, str) or fare_class not in ("ECONOMY", "FLEX", "BUSINESS"):
            return self._err("invalid_fare_class", "fare_class must be ECONOMY, FLEX or BUSINESS", "fare_class")
        if isinstance(places_remaining, bool) or not isinstance(places_remaining, int) or places_remaining < 0:
            return self._err(
                "invalid_places_remaining", "places_remaining must be an integer of 0 or more",
                "places_remaining",
            )
        if not isinstance(reason, str) or not reason.strip():
            return self._err("invalid_reason", "reason must be a non-blank string", "reason")
        key = f"{trip_id}|{service_date}|{fare_class}"
        row = self.config.seat_availability.get(key)
        status = "sold out" if places_remaining == 0 else "available"
        if row is None:
            row = SeatAvailability(
                trip_id=trip_id, service_date=service_date, fare_class=fare_class,
                places_remaining=places_remaining, status=status,
                as_of=self.config.current_time, reason=reason,
            )
            self.config.seat_availability[key] = row
        else:
            row.places_remaining = places_remaining
            row.status = status
            row.as_of = self.config.current_time
            row.reason = reason
        return {
            "trip_id": row.trip_id,
            "service_date": row.service_date,
            "fare_class": row.fare_class,
            "places_remaining": row.places_remaining,
            "status": row.status,
            "as_of": row.as_of,
            "reason": row.reason,
        }

    # ------------------------------------------------------------------ change publication
    def _validate_notice_inputs(
        self,
        trip_id: str,
        service_date: str,
        new_timetable_version: str,
        schedule_relationship: str,
        effect: str,
        cause: str,
        severity_level: str,
        header_text: str,
        description_text: str,
        active_period_start: str,
        active_period_end: Optional[str],
    ):
        if not isinstance(trip_id, str) or trip_id not in self.config.rail_services:
            return self._err("trip_not_found", f"No rail service exists with trip_id {trip_id}", "trip_id")
        problem = self._check_service_date(service_date)
        if problem is not None:
            return problem
        version = self.config.timetable_versions.get(new_timetable_version) if isinstance(
            new_timetable_version, str
        ) else None
        if version is None:
            return self._err(
                "version_not_found",
                f"No timetable version exists with version {new_timetable_version}",
                "new_timetable_version",
            )
        if version.status != "current":
            return self._err(
                "version_not_current",
                f"Timetable version {new_timetable_version} is {version.status}; a change must name the "
                f"current version",
                "new_timetable_version",
            )
        if not (version.feed_start_date <= service_date <= version.feed_end_date):
            return self._err(
                "version_coverage_mismatch",
                f"Timetable version {new_timetable_version} covers {version.feed_start_date}-{version.feed_end_date} "
                f"and not service_date {service_date}",
                "new_timetable_version",
            )
        if schedule_relationship not in (
            "SCHEDULED", "ADDED", "UNSCHEDULED", "CANCELED", "DUPLICATED", "DELETED"
        ):
            return self._err(
                "invalid_schedule_relationship",
                "schedule_relationship must be SCHEDULED, ADDED, UNSCHEDULED, CANCELED, DUPLICATED or DELETED",
                "schedule_relationship",
            )
        if effect not in (
            "NO_SERVICE", "REDUCED_SERVICE", "SIGNIFICANT_DELAYS", "DETOUR", "ADDITIONAL_SERVICE",
            "MODIFIED_SERVICE", "OTHER_EFFECT", "UNKNOWN_EFFECT", "STOP_MOVED", "NO_EFFECT",
            "ACCESSIBILITY_ISSUE",
        ):
            return self._err("invalid_effect", "effect is not a documented GTFS Realtime alert effect", "effect")
        if cause not in (
            "UNKNOWN_CAUSE", "OTHER_CAUSE", "TECHNICAL_PROBLEM", "STRIKE", "DEMONSTRATION", "ACCIDENT",
            "HOLIDAY", "WEATHER", "MAINTENANCE", "CONSTRUCTION", "POLICE_ACTIVITY", "MEDICAL_EMERGENCY",
        ):
            return self._err("invalid_cause", "cause is not a documented GTFS Realtime alert cause", "cause")
        if severity_level not in ("UNKNOWN_SEVERITY", "INFO", "WARNING", "SEVERE"):
            return self._err(
                "invalid_severity_level",
                "severity_level must be UNKNOWN_SEVERITY, INFO, WARNING or SEVERE",
                "severity_level",
            )
        for field_name, value in (("header_text", header_text), ("description_text", description_text)):
            if not isinstance(value, str) or not value.strip():
                return self._err("invalid_text", f"{field_name} must be a non-blank string", field_name)
        start = self._parse_instant(active_period_start)
        if start is None:
            return self._err(
                "invalid_active_period", "active_period_start must be an ISO 8601 instant", "active_period_start"
            )
        if active_period_end is not None:
            end = self._parse_instant(active_period_end)
            if end is None:
                return self._err(
                    "invalid_active_period", "active_period_end must be an ISO 8601 instant", "active_period_end"
                )
            if end < start:
                return self._err(
                    "invalid_active_period",
                    "active_period_end must not precede active_period_start",
                    "active_period_end",
                )
        return None

    @tool
    def publish_schedule_change(
        self,
        trip_id: str,
        service_date: str,
        previous_timetable_version: str,
        new_timetable_version: str,
        schedule_relationship: Literal[
            "SCHEDULED", "ADDED", "UNSCHEDULED", "CANCELED", "DUPLICATED", "DELETED"
        ],
        effect: Literal[
            "NO_SERVICE", "REDUCED_SERVICE", "SIGNIFICANT_DELAYS", "DETOUR", "ADDITIONAL_SERVICE",
            "MODIFIED_SERVICE", "OTHER_EFFECT", "UNKNOWN_EFFECT", "STOP_MOVED", "NO_EFFECT",
            "ACCESSIBILITY_ISSUE",
        ],
        cause: Literal[
            "UNKNOWN_CAUSE", "OTHER_CAUSE", "TECHNICAL_PROBLEM", "STRIKE", "DEMONSTRATION", "ACCIDENT",
            "HOLIDAY", "WEATHER", "MAINTENANCE", "CONSTRUCTION", "POLICE_ACTIVITY", "MEDICAL_EMERGENCY",
        ],
        severity_level: Literal["UNKNOWN_SEVERITY", "INFO", "WARNING", "SEVERE"],
        header_text: str,
        description_text: str,
        active_period_start: str,
        active_period_end: Optional[str] = None,
    ) -> dict:
        """Publish a GTFS-Realtime-style alert and trip update for one trip and service date.

        Args:
            trip_id: Affected trip, e.g. RF-720.
            service_date: Affected service date in YYYYMMDD, e.g. 20260918; must fall inside
                the current timetable version's coverage.
            previous_timetable_version: Version the notice supersedes for this trip and date;
                must equal the version currently in force there, e.g. 2026-SUMMER-v7.
            new_timetable_version: Version governing the trip and date once the notice is
                active; must exist, be current and cover the service date.
            schedule_relationship: SCHEDULED, ADDED, UNSCHEDULED, CANCELED, DUPLICATED or DELETED.
            effect: GTFS Realtime alert effect, e.g. NO_SERVICE.
            cause: GTFS Realtime alert cause, e.g. MAINTENANCE.
            severity_level: UNKNOWN_SEVERITY, INFO, WARNING or SEVERE.
            header_text: Short traveler-facing headline.
            description_text: Longer explanation naming the version transition and alternative.
            active_period_start: ISO 8601 instant the notice takes effect; the notice governs
                nothing before it.
            active_period_end: Optional ISO 8601 instant the notice stops applying.

        Returns:
            The published notice with notice_id, version transition, enums, active period,
            published_at, status, supersedes and superseded_by. Quotes priced against the
            previous version stop revalidating as stale_version.
        """
        problem = self._validate_notice_inputs(
            trip_id, service_date, new_timetable_version, schedule_relationship, effect, cause,
            severity_level, header_text, description_text, active_period_start, active_period_end,
        )
        if problem is not None:
            return problem
        in_force, _ = self._version_in_force(trip_id, service_date)
        if previous_timetable_version != in_force:
            return self._err(
                "previous_version_not_current",
                f"previous_timetable_version {previous_timetable_version} is not the version in force for "
                f"{trip_id} on {service_date}; the version in force is {in_force}",
                "previous_timetable_version",
            )
        if new_timetable_version == previous_timetable_version:
            return self._err(
                "no_version_transition",
                "new_timetable_version must differ from previous_timetable_version",
                "new_timetable_version",
            )
        live = self._governing_notice(trip_id, service_date)
        if live is not None:
            return self._err(
                "live_notice_exists",
                f"Notice {live.notice_id} already governs {trip_id} on {service_date}; correct or retract it "
                f"instead of publishing another",
                "trip_id",
            )
        notice = ScheduleChangeNotice(
            notice_id=self._new_notice_id(trip_id, service_date),
            trip_id=trip_id,
            service_date=service_date,
            previous_timetable_version=previous_timetable_version,
            new_timetable_version=new_timetable_version,
            schedule_relationship=schedule_relationship,
            effect=effect,
            cause=cause,
            severity_level=severity_level,
            header_text=header_text,
            description_text=description_text,
            active_period_start=active_period_start,
            active_period_end=active_period_end,
            published_at=self.config.current_time,
            status="published",
        )
        self.config.schedule_changes[notice.notice_id] = notice
        return self._notice_out(notice)

    @tool
    def correct_schedule_change(
        self,
        notice_id: str,
        correction_reason: str,
        trip_id: str,
        service_date: str,
        new_timetable_version: str,
        schedule_relationship: Literal[
            "SCHEDULED", "ADDED", "UNSCHEDULED", "CANCELED", "DUPLICATED", "DELETED"
        ],
        effect: Literal[
            "NO_SERVICE", "REDUCED_SERVICE", "SIGNIFICANT_DELAYS", "DETOUR", "ADDITIONAL_SERVICE",
            "MODIFIED_SERVICE", "OTHER_EFFECT", "UNKNOWN_EFFECT", "STOP_MOVED", "NO_EFFECT",
            "ACCESSIBILITY_ISSUE",
        ],
        cause: Literal[
            "UNKNOWN_CAUSE", "OTHER_CAUSE", "TECHNICAL_PROBLEM", "STRIKE", "DEMONSTRATION", "ACCIDENT",
            "HOLIDAY", "WEATHER", "MAINTENANCE", "CONSTRUCTION", "POLICE_ACTIVITY", "MEDICAL_EMERGENCY",
        ],
        severity_level: Literal["UNKNOWN_SEVERITY", "INFO", "WARNING", "SEVERE"],
        header_text: str,
        description_text: str,
        active_period_start: str,
        active_period_end: Optional[str] = None,
    ) -> dict:
        """Republish a notice published in error as a successor, keeping the original readable.

        Args:
            notice_id: Notice being corrected; must still be published.
            correction_reason: Why the original was wrong, retained on the corrected record.
            trip_id: Corrected affected trip.
            service_date: Corrected service date in YYYYMMDD.
            new_timetable_version: Version governing the corrected trip and date; must exist,
                be current and cover the date.
            schedule_relationship: SCHEDULED, ADDED, UNSCHEDULED, CANCELED, DUPLICATED or DELETED.
            effect: GTFS Realtime alert effect for the corrected notice.
            cause: GTFS Realtime alert cause for the corrected notice.
            severity_level: UNKNOWN_SEVERITY, INFO, WARNING or SEVERE.
            header_text: Corrected traveler-facing headline.
            description_text: Corrected explanation, including any replacement run.
            active_period_start: ISO 8601 instant the corrected notice takes effect.
            active_period_end: Optional ISO 8601 instant it stops applying.

        Returns:
            {"corrected_notice": {notice_id, status, correction_reason, superseded_by},
            "notice": {...the successor notice...}}. The successor alone governs its trip and
            date; previous_timetable_version is derived from the version in force.
        """
        original = self.config.schedule_changes.get(notice_id) if isinstance(notice_id, str) else None
        if original is None:
            return self._err(
                "notice_not_found", f"No schedule change notice exists with notice_id {notice_id}", "notice_id"
            )
        if original.status != "published":
            return self._err(
                "notice_not_correctable",
                f"Notice {notice_id} is {original.status} and cannot be corrected",
                "notice_id",
            )
        if not isinstance(correction_reason, str) or not correction_reason.strip():
            return self._err(
                "invalid_correction_reason", "correction_reason must be a non-blank string", "correction_reason"
            )
        problem = self._validate_notice_inputs(
            trip_id, service_date, new_timetable_version, schedule_relationship, effect, cause,
            severity_level, header_text, description_text, active_period_start, active_period_end,
        )
        if problem is not None:
            return problem
        in_force, _ = self._version_in_force(trip_id, service_date, exclude=original.notice_id)
        if in_force is None:
            return self._err("trip_not_found", f"No rail service exists with trip_id {trip_id}", "trip_id")
        live = self._governing_notice(trip_id, service_date, exclude=original.notice_id)
        if live is not None:
            return self._err(
                "live_notice_exists",
                f"Notice {live.notice_id} already governs {trip_id} on {service_date}; correct that notice "
                f"instead",
                "trip_id",
            )
        successor = ScheduleChangeNotice(
            notice_id=self._new_notice_id(trip_id, service_date),
            trip_id=trip_id,
            service_date=service_date,
            previous_timetable_version=in_force,
            new_timetable_version=new_timetable_version,
            schedule_relationship=schedule_relationship,
            effect=effect,
            cause=cause,
            severity_level=severity_level,
            header_text=header_text,
            description_text=description_text,
            active_period_start=active_period_start,
            active_period_end=active_period_end,
            published_at=self.config.current_time,
            status="published",
            supersedes=original.notice_id,
        )
        original.status = "corrected"
        original.correction_reason = correction_reason
        original.superseded_by = successor.notice_id
        self.config.schedule_changes[successor.notice_id] = successor
        return {
            "corrected_notice": {
                "notice_id": original.notice_id,
                "status": original.status,
                "correction_reason": original.correction_reason,
                "superseded_by": original.superseded_by,
            },
            "notice": self._notice_out(successor),
        }

    @tool
    def retract_schedule_change(self, notice_id: str, correction_reason: str) -> dict:
        """Retract a published notice that has no successor, restoring the prior version in force.

        Args:
            notice_id: Notice to retract; must be published with no successor notice.
            correction_reason: Why the notice is withdrawn, retained on the retracted record.

        Returns:
            {"notice_id", "status", "correction_reason", "retracted_at", "trip_id",
            "service_date", "timetable_version_restored", "operating"}. Quotes priced against
            the restored version revalidate again; offer expiry and inventory are untouched.
        """
        notice = self.config.schedule_changes.get(notice_id) if isinstance(notice_id, str) else None
        if notice is None:
            return self._err(
                "notice_not_found", f"No schedule change notice exists with notice_id {notice_id}", "notice_id"
            )
        if notice.status == "retracted":
            return self._err(
                "notice_not_retractable", f"Notice {notice_id} is already retracted", "notice_id"
            )
        if notice.status == "corrected":
            return self._err(
                "notice_not_retractable",
                f"Notice {notice_id} was corrected by {notice.superseded_by}; retract the successor instead",
                "notice_id",
            )
        successor = next(
            (
                other.notice_id
                for other in self.config.schedule_changes.values()
                if other.supersedes == notice.notice_id
            ),
            None,
        )
        if successor is not None:
            return self._err(
                "notice_has_successor",
                f"Notice {notice_id} was superseded by {successor} and cannot be retracted",
                "notice_id",
            )
        if not isinstance(correction_reason, str) or not correction_reason.strip():
            return self._err(
                "invalid_correction_reason", "correction_reason must be a non-blank string", "correction_reason"
            )
        notice.status = "retracted"
        notice.correction_reason = correction_reason
        notice.retracted_at = self.config.current_time
        in_force, governing = self._version_in_force(notice.trip_id, notice.service_date)
        return {
            "notice_id": notice.notice_id,
            "status": notice.status,
            "correction_reason": notice.correction_reason,
            "retracted_at": notice.retracted_at,
            "trip_id": notice.trip_id,
            "service_date": notice.service_date,
            "timetable_version_restored": in_force,
            "operating": self._operating(self._governing_notice(notice.trip_id, notice.service_date)),
        }

    # ------------------------------------------------------------------ change readback
    @tool
    def list_schedule_changes(
        self,
        trip_id: Optional[str] = None,
        service_date: Optional[str] = None,
        status: Optional[str] = None,
        published_from: Optional[str] = None,
        published_until: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List published, corrected and retracted schedule change notices, newest first.

        Args:
            trip_id: Optional trip filter, e.g. RF-720.
            service_date: Optional service date filter in YYYYMMDD, e.g. 20260918.
            status: Optional status filter: published, corrected or retracted.
            published_from: Optional ISO 8601 instant lower bound on published_at, inclusive.
            published_until: Optional ISO 8601 instant upper bound on published_at, inclusive;
                must not precede published_from.
            limit: Maximum notices to return, 1 to 100; defaults to 20.
            offset: Number of notices to skip for paging; defaults to 0.

        Returns:
            {"count", "total", "next_offset", "notices": [...]} where each notice carries every
            published field plus effective (true only when published and inside its active
            period now). next_offset is null on the last page.
        """
        if status is not None:
            if not isinstance(status, str) or status not in ("published", "corrected", "retracted"):
                return self._err(
                    "invalid_status", "status must be published, corrected or retracted", "status"
                )
        if trip_id is not None and not isinstance(trip_id, str):
            return self._err("invalid_trip_id", "trip_id must be a string", "trip_id")
        if service_date is not None:
            if self._parse_service_date(service_date) is None:
                return self._err(
                    "invalid_service_date", "service_date must be a calendar date in YYYYMMDD form",
                    "service_date",
                )
        lower = upper = None
        if published_from is not None:
            lower = self._parse_instant(published_from)
            if lower is None:
                return self._err(
                    "invalid_window", "published_from must be an ISO 8601 instant", "published_from"
                )
        if published_until is not None:
            upper = self._parse_instant(published_until)
            if upper is None:
                return self._err(
                    "invalid_window", "published_until must be an ISO 8601 instant", "published_until"
                )
        if lower is not None and upper is not None and upper < lower:
            return self._err(
                "invalid_window", "published_until must not precede published_from", "published_until"
            )
        if limit is None:
            limit = 20
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 100:
            return self._err("invalid_limit", "limit must be an integer from 1 to 100", "limit")
        if offset is None:
            offset = 0
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return self._err("invalid_offset", "offset must be an integer of 0 or more", "offset")

        rows = sorted(
            self.config.schedule_changes.values(),
            key=lambda n: (n.published_at, n.notice_id),
            reverse=True,
        )
        if trip_id is not None:
            rows = [n for n in rows if n.trip_id == trip_id]
        if service_date is not None:
            rows = [n for n in rows if n.service_date == service_date]
        if status is not None:
            rows = [n for n in rows if n.status == status]
        if lower is not None or upper is not None:
            filtered = []
            for notice in rows:
                moment = self._parse_instant(notice.published_at)
                if moment is None:
                    continue
                if lower is not None and moment < lower:
                    continue
                if upper is not None and moment > upper:
                    continue
                filtered.append(notice)
            rows = filtered
        total = len(rows)
        page = rows[offset:offset + limit]
        next_offset = offset + limit if offset + limit < total else None
        return {
            "count": len(page),
            "total": total,
            "next_offset": next_offset,
            "notices": [
                self._notice_out(
                    notice,
                    {
                        "effective": notice.status == "published"
                        and self._notice_active(notice, self._now())
                    },
                )
                for notice in page
            ],
        }

    @tool
    def get_schedule_change(self, notice_id: str) -> dict:
        """Return one schedule change notice in full, with the version governing its trip now.

        Args:
            notice_id: Notice identifier from list_schedule_changes or a publish call, e.g.
                notice-RF-720-20260918.

        Returns:
            Every notice field plus effective, base_timetable_version and
            timetable_version_in_force for the notice's trip and date now. Corrected and
            retracted notices stay readable with their correction_reason and superseded_by.
        """
        notice = self.config.schedule_changes.get(notice_id) if isinstance(notice_id, str) else None
        if notice is None:
            return self._err(
                "notice_not_found", f"No schedule change notice exists with notice_id {notice_id}", "notice_id"
            )
        trip = self.config.rail_services.get(notice.trip_id)
        in_force, _ = self._version_in_force(notice.trip_id, notice.service_date)
        return self._notice_out(
            notice,
            {
                "effective": notice.status == "published" and self._notice_active(notice, self._now()),
                "base_timetable_version": trip.timetable_version if trip is not None else None,
                "timetable_version_in_force": in_force,
            },
        )


DATABASE_SCHEMA = [
    Station,
    StopTime,
    Fare,
    RailService,
    TimetableVersion,
    FareRule,
    Price,
    FareOffer,
    SeatAvailability,
    ScheduleChangeNotice,
    RailFinderState,
]

TOOL_CLASS = RailFinder
