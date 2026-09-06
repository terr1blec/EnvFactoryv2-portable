"""IcelandFlightResearch — Research-only Amadeus Self-Service flight workspace.

This module implements a Pydantic v2 state model and a tool class for comparing
West Michigan -> Keflavik (KEF) routings for a September 8-16, 2026 Iceland photo
trip, layered with FAA/TSA photo-gear and airline baggage-allowance lookups and
evaluated against the saved trip plan from IcelandPhotoTripPlanner.
"""

import re
from copy import deepcopy
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------- #
# Error envelope helper
# --------------------------------------------------------------------------- #
def _error(status, code, title, detail) -> dict:
    """Build an unambiguous rejection envelope.

    The response carries several redundant markers (a top-level ``status``,
    ``success``, ``error``, and the Amadeus-style ``errors`` array) so that any
    caller or probe can recognize the call as rejected, and rejected calls are
    never mistaken for successful domain results.
    """
    return {
        "success": False,
        "status": status,
        "error": {"status": status, "code": code, "title": title, "detail": detail},
        "errors": [{"status": status, "code": code, "title": title, "detail": detail}],
    }


def _parse_dt(value: str) -> datetime:
    """Parse an ISO-ish datetime string, tolerating an optional +hh:mm offset suffix."""
    return datetime.strptime(value[:19], "%Y-%m-%dT%H:%M:%S")


def _fmt_dt(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S")


def _add_days(date_str: str, days: int) -> str:
    d = datetime.strptime(date_str, "%Y-%m-%d").date()
    return (d + timedelta(days=days)).isoformat()


def _valid_date(date_str: Optional[str]) -> bool:
    if not date_str:
        return False
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_str):
        return False
    try:
        datetime.strptime(date_str, "%Y-%m-%d")
        return True
    except ValueError:
        return False


# --------------------------------------------------------------------------- #
# Airport models
# --------------------------------------------------------------------------- #
class GeoCode(BaseModel):
    latitude: float = Field(..., description="Latitude")
    longitude: float = Field(..., description="Longitude")


class AirportAddress(BaseModel):
    city_name: str = Field(default="", description="City name")
    city_code: str = Field(default="", description="City IATA code")
    country_name: str = Field(default="", description="Country name")
    country_code: str = Field(default="", description="ISO country code")
    state_code: str = Field(default="", description="State/region code")
    region_code: str = Field(default="", description="Amadeus region code")


class LocationSelf(BaseModel):
    href: str = Field(default="", description="Self link href")
    methods: List[str] = Field(default_factory=lambda: ["GET"], description="Allowed HTTP methods")


class AirportAnalytics(BaseModel):
    travelers: Dict[str, int] = Field(default_factory=lambda: {"score": 0}, description="Traveler scores")
    searches: Dict[str, int] = Field(default_factory=lambda: {"score": 0}, description="Search scores")


class Airport(BaseModel):
    """Amadeus Airport & City Search location record."""
    type: str = Field(default="location", description="Amadeus record type")
    id: str = Field(..., description="Amadeus location id, A+IATA for airports, C+code for cities")
    sub_type: str = Field(..., description="AIRPORT or CITY")
    name: str = Field(..., description="Display name")
    detailed_name: str = Field(..., description="Long display name")
    self_link: LocationSelf = Field(default_factory=LocationSelf, description="Self link")
    time_zone_offset: str = Field(..., description="Standard offset from UTC")
    iata_code: str = Field(..., description="Three-letter IATA code")
    geo_code: GeoCode = Field(..., description="Latitude/longitude")
    address: AirportAddress = Field(..., description="Address")
    analytics: AirportAnalytics = Field(default_factory=AirportAnalytics, description="Analytics scores")


class OriginAirport(BaseModel):
    """West Michigan origin airport option."""
    iata_code: str = Field(..., description="IATA code")
    name: str = Field(..., description="Display name")
    drive_minutes: int = Field(..., ge=0, description="Drive time from Grand Rapids (minutes)")
    note: str = Field(default="", description="Service note")


# --------------------------------------------------------------------------- #
# Flight offer models (entity layer is snake_case; wire layer is camelCase)
# --------------------------------------------------------------------------- #
class DepartureArrival(BaseModel):
    iata_code: str = Field(..., description="IATA code")
    terminal: Optional[str] = Field(default=None, description="Terminal")
    at: str = Field(..., description="Local date-time string")


class SegmentAircraft(BaseModel):
    code: str = Field(..., description="Aircraft code")


class SegmentOperating(BaseModel):
    carrier_code: str = Field(..., description="Operating carrier IATA code")


class Segment(BaseModel):
    departure: DepartureArrival = Field(..., description="Departure point")
    arrival: DepartureArrival = Field(..., description="Arrival point")
    carrier_code: str = Field(..., description="Marketing carrier IATA code")
    number: str = Field(..., description="Flight number")
    aircraft: SegmentAircraft = Field(..., description="Aircraft")
    operating: SegmentOperating = Field(..., description="Operating carrier")
    duration: str = Field(..., description="ISO-8601 duration")
    id: str = Field(..., description="Segment id")
    number_of_stops: int = Field(default=0, ge=0, description="Number of stops on this segment")
    blacklisted_in_eu: bool = Field(default=False, description="Blacklisted in EU flag")


class Itinerary(BaseModel):
    duration: str = Field(..., description="ISO-8601 total duration")
    segments: List[Segment] = Field(default_factory=list, description="Segments")


class Fee(BaseModel):
    amount: str = Field(..., description="Fee amount as string")
    type: str = Field(..., description="Fee type")


class OfferPrice(BaseModel):
    currency: str = Field(..., description="Currency code")
    total: str = Field(..., description="Total as string")
    base: str = Field(..., description="Base fare as string")
    fees: List[Fee] = Field(default_factory=list, description="Fees")
    grand_total: str = Field(..., description="Grand total as string")


class PricingOptions(BaseModel):
    fare_type: List[str] = Field(default_factory=lambda: ["PUBLISHED"], description="Fare types")
    included_checked_bags_only: bool = Field(default=True, description="Checked bags only flag")


class IncludedCheckedBags(BaseModel):
    quantity: int = Field(default=0, ge=0, description="Number of checked bags included")
    weight: Optional[int] = Field(default=None, description="Weight")
    weight_unit: Optional[str] = Field(default=None, description="Weight unit")


class FareDetailsBySegment(BaseModel):
    segment_id: str = Field(..., description="Segment id")
    cabin: str = Field(..., description="Cabin")
    fare_basis: str = Field(..., description="Fare basis code")
    class_code: str = Field(..., description="Booking class (wire key: class)")
    included_checked_bags: IncludedCheckedBags = Field(default_factory=IncludedCheckedBags, description="Checked bags")


class TravelerPrice(BaseModel):
    currency: str = Field(..., description="Currency code")
    total: str = Field(..., description="Total as string")
    base: str = Field(..., description="Base fare as string")
    fees: List[Fee] = Field(default_factory=list, description="Fees")


class TravelerPricing(BaseModel):
    traveler_id: str = Field(..., description="Traveler id")
    fare_option: str = Field(..., description="Fare option")
    traveler_type: str = Field(..., description="Traveler type")
    price: TravelerPrice = Field(..., description="Traveler price")
    fare_details_by_segment: List[FareDetailsBySegment] = Field(default_factory=list, description="Fare details")


class FlightOffer(BaseModel):
    """One priced round-trip flight candidate (entity layer, snake_case)."""
    type: str = Field(default="flight-offer", description="Record type")
    id: str = Field(..., description="Positional offer id within the latest search")
    source: str = Field(default="GDS", description="Source")
    instant_ticketing_required: bool = Field(default=False, description="Instant ticketing required")
    non_homogeneous: bool = Field(default=False, description="Non-homogeneous flag")
    one_way: bool = Field(default=False, description="One-way flag")
    last_ticketing_date: str = Field(..., description="Fare validity date YYYY-MM-DD")
    number_of_bookable_seats: int = Field(default=9, ge=0, description="Bookable seats")
    itineraries: List[Itinerary] = Field(default_factory=list, description="Outbound and return itineraries")
    price: OfferPrice = Field(..., description="Price breakdown")
    pricing_options: PricingOptions = Field(default_factory=PricingOptions, description="Pricing options")
    validating_airline_codes: List[str] = Field(default_factory=list, description="Validating airlines")
    traveler_pricings: List[TravelerPricing] = Field(default_factory=list, description="Traveler pricings")


class PriceMetricAmount(BaseModel):
    min: str = Field(..., description="Minimum historical fare as string")
    max: str = Field(..., description="Maximum historical fare as string")


class PriceMetric(BaseModel):
    type: str = Field(default="price-metrics", description="Record type")
    amount: PriceMetricAmount = Field(..., description="Min/max fare")
    quartile_ranking: str = Field(..., description="FIRST, SECOND, THIRD, or FOURTH")
    departure_date: str = Field(..., description="YYYY-MM-DD departure date")


class SearchAnalyticsScores(BaseModel):
    score: int = Field(..., ge=0, le=100, description="Search score 0-100")
    quantile: str = Field(..., description="FIRST..FOURTH")


class FareSearchAnalytics(BaseModel):
    searches: SearchAnalyticsScores = Field(..., description="Searches score/quantile")


class FareSearchStat(BaseModel):
    type: str = Field(default="fare-search", description="Record type")
    origin: str = Field(..., description="Origin IATA code")
    destination: str = Field(..., description="Destination IATA code")
    departure_date: str = Field(..., description="YYYY-MM-DD flight date researched")
    analytics: FareSearchAnalytics = Field(..., description="Search analytics")
    date: str = Field(..., description="YYYY-MM-DD day searches occurred")


class SavedFlightOption(BaseModel):
    """Workspace compare-list row holding a stable FlightOffer snapshot."""
    id: str = Field(..., description="Workspace option id, e.g. opt-1")
    offer_id: str = Field(..., description="Originating FlightOffer id")
    label: str = Field(default="", description="User label")
    status: str = Field(default="candidate", description="candidate, alternate, or rejected")
    notes: str = Field(default="", description="Free-form notes")
    saved_at: str = Field(..., description="ISO timestamp when saved")
    snapshot: FlightOffer = Field(..., description="Full FlightOffer snapshot taken at save time")


class TripPlanEntry(BaseModel):
    id: str = Field(..., description="Entry id")
    window_id: str = Field(..., description="TripWindow id")
    site_id: str = Field(..., description="PhotoSite id")
    purpose: str = Field(..., description="aurora, golden_hour, seabirds, or volcanic")
    start_time: str = Field(..., description="Local +00:00 start time")
    end_time: str = Field(..., description="Local +00:00 end time")
    sun_event: str = Field(default="", description="Sun event label")
    notes: str = Field(default="", description="Entry notes")


class TripPlan(BaseModel):
    id: str = Field(..., description="Plan id")
    title: str = Field(..., description="Plan title")
    start_date: str = Field(..., description="Start date")
    end_date: str = Field(..., description="End date")
    status: str = Field(default="planned", description="Plan status")
    score: int = Field(..., ge=0, le=100, description="Plan score")
    score_components: Dict[str, int] = Field(default_factory=dict, description="Component scores")
    conflicts: List[str] = Field(default_factory=list, description="Plan conflicts")
    site_ids: List[str] = Field(default_factory=list, description="PhotoSite ids")
    notes: str = Field(default="", description="Plan notes")
    created_at: str = Field(..., description="Plan creation timestamp")
    entries: List[TripPlanEntry] = Field(default_factory=list, description="Itinerary entries")


class GearItem(BaseModel):
    id: str = Field(..., description="Gear item id")
    name: str = Field(..., description="Display name")
    category: str = Field(..., description="camera_body, lens, battery, powerbank, tripod, monopod, storage, filter, or accessory")
    weight_kg: float = Field(default=0.0, ge=0, description="Weight per item in kg")
    dimensions_cm: Optional[List[float]] = Field(default=None, description="Longest three axes in cm")
    battery_wh: Optional[float] = Field(default=None, ge=0, description="Watt-hours for lithium items")
    battery_installed: Optional[bool] = Field(default=None, description="True when battery is installed in a device")
    quantity: int = Field(default=1, ge=1, description="Quantity")
    notes: str = Field(default="", description="Free-form notes")


class TsaItemRule(BaseModel):
    item_name: str = Field(..., description="TSA item name")
    carry_on: str = Field(..., description="allowed, prohibited, or restricted")
    checked: str = Field(..., description="allowed, prohibited, or restricted")
    restriction_text: str = Field(default="", description="Special rule text")
    source: str = Field(default="https://www.tsa.gov/travel/security-screening/whatcanibring", description="Source URL")


class BaggageInclusion(BaseModel):
    included: bool = Field(..., description="Included flag")
    size_cm: Optional[str] = Field(default=None, description="Size string")
    weight_kg: Optional[float] = Field(default=None, description="Weight limit kg")


class CheckedBaggageAllowance(BaseModel):
    included: bool = Field(..., description="Included flag")
    pieces_max: Optional[int] = Field(default=None, ge=0, description="Max pieces")
    weight_kg: Optional[float] = Field(default=None, ge=0, description="Weight limit kg")
    size_cm_max_linear: Optional[float] = Field(default=None, ge=0, description="Max linear size cm")
    fee_usd: float = Field(default=0.0, ge=0, description="Fee in USD")


class AirlineBaggagePolicy(BaseModel):
    airline_code: str = Field(..., description="IATA airline code")
    airline_name: str = Field(..., description="Airline display name")
    fare_class: str = Field(..., description="Fare class label")
    route_type: str = Field(default="international", description="Route type")
    personal_item: BaggageInclusion = Field(..., description="Personal item allowance")
    carry_on: BaggageInclusion = Field(..., description="Carry-on allowance")
    checked: CheckedBaggageAllowance = Field(..., description="Checked allowance")
    source: str = Field(..., description="Baggage policy URL")


class PackingListItem(BaseModel):
    gear_item_id: str = Field(..., description="Gear item id")
    name: str = Field(..., description="Gear item display name")
    quantity: int = Field(..., ge=1, description="Quantity included")
    weight_kg: float = Field(..., ge=0, description="Total weight for quantity")
    status: str = Field(..., description="ok, exceeds_allowance, needs_airline_approval, or prohibited")
    rule_note: str = Field(default="", description="Human-readable rule note")


class PackingListBag(BaseModel):
    bag: str = Field(..., description="personal_item, carry_on, or checked")
    weight_kg: float = Field(default=0.0, ge=0, description="Bag weight")
    limit_kg: Optional[float] = Field(default=None, description="Weight limit")
    items: List[PackingListItem] = Field(default_factory=list, description="Items in the bag")


class PackingList(BaseModel):
    offer_id: str = Field(..., description="Offer id")
    bags: List[PackingListBag] = Field(default_factory=list, description="Bags")
    flags: List[str] = Field(default_factory=list, description="Flagged items")


class BatteryRule(BaseModel):
    rule: str = Field(..., description="Rule key")
    text: str = Field(..., description="Rule text")


class FaaPackSafeRules(BaseModel):
    source: str = Field(default="FAA Pack Safe: Batteries Carried by Airline Passengers", description="Source")
    rules: List[BatteryRule] = Field(default_factory=list, description="Battery rules")


class SearchDictionaries(BaseModel):
    locations: Dict[str, Dict[str, str]] = Field(default_factory=dict, description="Location dictionary")
    aircraft: Dict[str, str] = Field(default_factory=dict, description="Aircraft dictionary")
    currencies: Dict[str, str] = Field(default_factory=dict, description="Currency dictionary")
    carriers: Dict[str, str] = Field(default_factory=dict, description="Carrier dictionary")


class SearchMeta(BaseModel):
    count: int = Field(default=0, ge=0, description="Result count")
    links: Dict[str, str] = Field(default_factory=dict, description="Links")


class FlightOfferEnvelope(BaseModel):
    meta: SearchMeta = Field(default_factory=SearchMeta, description="Search meta")
    data: List[FlightOffer] = Field(default_factory=list, description="Flight offers")
    dictionaries: SearchDictionaries = Field(default_factory=SearchDictionaries, description="Dictionaries")


# --------------------------------------------------------------------------- #
# Seed data builders
# --------------------------------------------------------------------------- #
def _seed_airports() -> List[Airport]:
    rows = [
        # id, sub_type, name, city, state, country, tz, iata, lat, lng, travelers, searches
        ("AGRR", "AIRPORT", "GERALD R FORD INTL", "GRAND RAPIDS", "MI", "US", "-05:00", "GRR", 42.88083, -85.52278, 62, 73),
        ("AMKG", "AIRPORT", "MUSKEGON COUNTY", "MUSKEGON", "MI", "US", "-05:00", "MKG", 43.16948, -86.23820, 38, 41),
        ("AAZO", "AIRPORT", "KALAMAZOO/BATTLE CREEK INTL", "KALAMAZOO", "MI", "US", "-05:00", "AZO", 42.23488, -85.55207, 45, 39),
        ("ALAN", "AIRPORT", "CAPITAL REGION INTL", "LANSING", "MI", "US", "-05:00", "LAN", 42.77870, -84.58740, 33, 30),
        ("AORD", "AIRPORT", "CHICAGO O'HARE INTL", "CHICAGO", "IL", "US", "-06:00", "ORD", 41.97420, -87.90730, 88, 92),
        ("ADTW", "AIRPORT", "DETROIT METRO WAYNE COUNTY", "DETROIT", "MI", "US", "-05:00", "DTW", 42.21620, -83.35540, 79, 84),
        ("AMSP", "AIRPORT", "MINNEAPOLIS-ST PAUL INTL", "MINNEAPOLIS", "MN", "US", "-06:00", "MSP", 44.88480, -93.22230, 76, 71),
        ("AEWR", "AIRPORT", "NEWARK LIBERTY INTL", "NEWARK", "NJ", "US", "-05:00", "EWR", 40.68950, -74.17450, 82, 88),
        ("AJFK", "AIRPORT", "JOHN F KENNEDY INTL", "NEW YORK", "NY", "US", "-05:00", "JFK", 40.64130, -73.77810, 90, 94),
        ("ABOS", "AIRPORT", "BOSTON LOGAN INTL", "BOSTON", "MA", "US", "-05:00", "BOS", 42.36560, -71.00960, 74, 77),
        ("AKEF", "AIRPORT", "KEFLAVIK INTL", "KEFLAVIK", "", "IS", "+00:00", "KEF", 63.98500, -22.60560, 66, 80),
        ("ACPH", "AIRPORT", "COPENHAGEN KASTRUP", "COPENHAGEN", "", "DK", "+01:00", "CPH", 55.61800, 12.65600, 70, 68),
    ]
    airports = []
    for rid, sub_type, name, city, state, country, tz, iata, lat, lng, trav, search in rows:
        airports.append(Airport(
            id=rid,
            sub_type=sub_type,
            name=name,
            detailed_name=name,
            self_link=LocationSelf(href=f"https://test.api.amadeus.com/v1/reference-data/locations/{rid}", methods=["GET"]),
            time_zone_offset=tz,
            iata_code=iata,
            geo_code=GeoCode(latitude=lat, longitude=lng),
            address=AirportAddress(
                city_name=city,
                city_code=iata,
                country_name="UNITED STATES OF AMERICA" if country == "US" else ("ICELAND" if country == "IS" else "DENMARK"),
                country_code=country,
                state_code=state,
                region_code="NAMER" if country == "US" else "EUR",
            ),
            analytics=AirportAnalytics(travelers={"score": trav}, searches={"score": search}),
        ))
    # City record for Reykjavik
    airports.append(Airport(
        id="CREK",
        sub_type="CITY",
        name="REYKJAVIK",
        detailed_name="REYKJAVIK",
        self_link=LocationSelf(href="https://test.api.amadeus.com/v1/reference-data/locations/CREK", methods=["GET"]),
        time_zone_offset="+00:00",
        iata_code="REK",
        geo_code=GeoCode(latitude=64.14660, longitude=-21.94260),
        address=AirportAddress(
            city_name="REYKJAVIK",
            city_code="REK",
            country_name="ICELAND",
            country_code="IS",
            state_code="",
            region_code="EUR",
        ),
        analytics=AirportAnalytics(travelers={"score": 64}, searches={"score": 70}),
    ))
    return airports


def _seed_origin_airports() -> List[OriginAirport]:
    return [
        OriginAirport(iata_code="GRR", name="Gerald R. Ford International", drive_minutes=25, note="primary; daily ORD/DTW/EWR feed"),
        OriginAirport(iata_code="MKG", name="Muskegon County", drive_minutes=50, note="limited service"),
        OriginAirport(iata_code="AZO", name="Kalamazoo/Battle Creek Intl", drive_minutes=55, note="limited service"),
        OriginAirport(iata_code="LAN", name="Capital Region Intl (Lansing)", drive_minutes=70, note="limited service"),
    ]


def _seed_trip_plan() -> TripPlan:
    entries = [
        ("entry-1", "grotta", "golden_hour", "2026-09-09T19:30:00+00:00", "2026-09-09T21:00:00+00:00", "golden_hour_evening"),
        ("entry-2", "grotta", "aurora", "2026-09-09T22:30:00+00:00", "2026-09-10T00:00:00+00:00", "astronomical_twilight_begin"),
        ("entry-3", "gullfoss", "golden_hour", "2026-09-10T18:30:00+00:00", "2026-09-10T20:00:00+00:00", "golden_hour_evening"),
        ("entry-4", "seljalandsfoss", "golden_hour", "2026-09-11T07:00:00+00:00", "2026-09-11T08:30:00+00:00", "golden_hour_morning"),
        ("entry-5", "reynisfjara", "aurora", "2026-09-11T22:00:00+00:00", "2026-09-11T23:30:00+00:00", "astronomical_twilight_begin"),
        ("entry-6", "jokulsarlon", "golden_hour", "2026-09-12T18:00:00+00:00", "2026-09-12T20:00:00+00:00", "golden_hour_evening"),
        ("entry-7", "kirkjufell", "golden_hour", "2026-09-13T19:00:00+00:00", "2026-09-13T20:30:00+00:00", "golden_hour_evening"),
        ("entry-8", "arnarstapi", "golden_hour", "2026-09-14T18:00:00+00:00", "2026-09-14T19:30:00+00:00", "golden_hour_evening"),
        ("entry-9", "skogafoss", "golden_hour", "2026-09-15T18:30:00+00:00", "2026-09-15T20:00:00+00:00", "golden_hour_evening"),
        ("entry-10", "hallgrimskirkja", "golden_hour", "2026-09-16T07:00:00+00:00", "2026-09-16T08:30:00+00:00", "golden_hour_morning"),
    ]
    plan_entries = [
        TripPlanEntry(
            id=eid, window_id="w-20260908", site_id=site, purpose=purpose,
            start_time=start, end_time=end, sun_event=sun, notes="",
        )
        for eid, site, purpose, start, end, sun in entries
    ]
    return TripPlan(
        id="w-20260908",
        title="Iceland in September",
        start_date="2026-09-08",
        end_date="2026-09-16",
        status="planned",
        score=74,
        score_components={"aurora": 68, "seabirds": 12, "golden_hour": 84, "weather": 60, "calendar": 100},
        conflicts=[],
        site_ids=[
            "grotta", "thingvellir", "gullfoss", "seljalandsfoss", "skogafoss",
            "reynisfjara", "jokulsarlon", "kirkjufell", "arnarstapi", "hallgrimskirkja",
        ],
        notes="",
        created_at="2026-07-01T00:00:00Z",
        entries=plan_entries,
    )


def _seed_gear_items() -> List[GearItem]:
    rows = [
        ("camera-a7iv", "Sony \u03b17 IV body", "camera_body", 0.70, [13, 10, 8], 16.4, True, 1),
        ("lens-16-35", "Sony FE 16-35mm f/2.8 GM II", "lens", 0.55, [11, 11, 10], None, None, 1),
        ("lens-24-70", "Sony FE 24-70mm f/2.8 GM II", "lens", 0.70, [12, 12, 10], None, None, 1),
        ("lens-70-200", "Sony FE 70-200mm f/4 G II", "lens", 0.79, [15, 15, 15], None, None, 1),
        ("battery-spare", "Spare NP-FZ100 battery", "battery", 0.08, None, 16.4, False, 3),
        ("powerbank-20k", "Anker PowerCore 20000 mAh", "powerbank", 0.35, [15, 6, 3], 74.0, False, 1),
        ("tripod-carbon", "Carbon-fiber tripod (collapsed)", "tripod", 1.40, [55, 10, 10], None, None, 1),
        ("monopod", "Carbon monopod", "monopod", 0.50, [62, 5, 5], None, None, 1),
        ("cfexpress-160", "CFexpress Type A 160 GB", "storage", 0.01, [2, 2, 0.4], None, None, 1),
        ("sd-128", "SDXC 128 GB V90", "storage", 0.00, [3, 2, 0.2], None, None, 1),
        ("filter-cpl", "82 mm circular polarizer", "filter", 0.06, [8, 8, 0.5], None, None, 1),
        ("filter-nd", "82 mm 10-stop ND", "filter", 0.07, [8, 8, 0.5], None, None, 1),
        ("cleaning-kit", "Lens cleaning kit", "accessory", 0.09, None, None, None, 1),
        ("raincover", "Camera rain cover", "accessory", 0.06, None, None, None, 1),
        ("cube-insert", "Camera cube insert", "accessory", 0.25, [30, 20, 15], None, None, 1),
    ]
    return [
        GearItem(id=gid, name=name, category=cat, weight_kg=weight, dimensions_cm=dims,
                 battery_wh=wh, battery_installed=installed, quantity=qty, notes="")
        for gid, name, cat, weight, dims, wh, installed, qty in rows
    ]


def _seed_tsa_rules() -> List[TsaItemRule]:
    rows = [
        ("Camera", "allowed", "allowed", ""),
        ("Camera lens", "allowed", "allowed", ""),
        ("Camera batteries (spare, lithium)", "restricted", "prohibited", "Spare lithium batteries must be in carry-on; \u2264100 Wh typical limit"),
        ("Power bank / portable charger", "restricted", "prohibited", "Spare lithium-ion; carry-on only"),
        ("Tripod", "allowed", "allowed", "Carry-on only if it fits size limits; otherwise check"),
        ("Monopod", "allowed", "allowed", "Carry-on only if it fits size limits"),
        ("Memory cards", "allowed", "allowed", ""),
        ("Film (undeveloped)", "restricted", "allowed", "X-rays can damage high-ISO film; request hand inspection"),
        ("Drone", "restricted", "restricted", "Spare batteries carry-on only; device powered off if checked"),
        ("Camera light", "allowed", "allowed", ""),
        ("Lithium battery 101-160 Wh", "restricted", "prohibited", "Max 2 spares, airline approval, carry-on"),
        ("Lithium battery >160 Wh", "prohibited", "prohibited", "Forbidden in passenger baggage"),
    ]
    return [TsaItemRule(item_name=name, carry_on=co, checked=ck, restriction_text=text) for name, co, ck, text in rows]


def _seed_baggage_policies() -> List[AirlineBaggagePolicy]:
    def policy(code, name, fare, personal, carry, checked, source):
        return AirlineBaggagePolicy(
            airline_code=code,
            airline_name=name,
            fare_class=fare,
            route_type="international",
            personal_item=BaggageInclusion(included=personal[0], size_cm=personal[1], weight_kg=personal[2]),
            carry_on=BaggageInclusion(included=carry[0], size_cm=carry[1], weight_kg=carry[2]),
            checked=CheckedBaggageAllowance(
                included=checked[0], pieces_max=checked[1], weight_kg=checked[2],
                size_cm_max_linear=checked[3], fee_usd=checked[4],
            ),
            source=source,
        )

    fi = "https://www.icelandair.com/help/baggage/"
    dl = "https://www.delta.com/us/en/baggage/overview"
    ua = "https://www.united.com/en/us/baggage"
    aa = "https://www.aa.com/i18n/travel-info/baggage/baggage-allowances.jsp"
    og = "https://www.flyplay.com/en/baggage"
    under_seat = ("under seat", None)
    return [
        policy("FI", "Icelandair", "Economy Light", (True, "40 x 30 x 15", None), (False, "55 x 40 x 20", 10), (False, 1, 23, 158, 60), fi),
        policy("FI", "Icelandair", "Economy Standard", (True, "40 x 30 x 15", None), (True, "55 x 40 x 20", 10), (True, 1, 23, 158, 0), fi),
        policy("FI", "Icelandair", "Economy Flex", (True, "40 x 30 x 15", None), (True, "55 x 40 x 20", 10), (True, 1, 23, 158, 0), fi),
        policy("FI", "Icelandair", "Saga", (True, "40 x 30 x 15", None), (True, "55 x 40 x 20", 10), (True, 2, 23, 158, 0), fi),
        policy("DL", "Delta Air Lines", "Basic Economy (intl)", (True, "under seat", None), (True, "56 x 35 x 23", None), (False, 1, 23, 157, 75), dl),
        policy("DL", "Delta Air Lines", "Main Cabin (intl)", (True, "under seat", None), (True, "56 x 35 x 23", None), (True, 1, 23, 157, 0), dl),
        policy("UA", "United Airlines", "Basic Economy (intl)", (True, "under seat", None), (True, "56 x 35 x 23", None), (False, 1, 23, 157, 75), ua),
        policy("UA", "United Airlines", "Economy (intl)", (True, "under seat", None), (True, "56 x 35 x 23", None), (True, 1, 23, 157, 0), ua),
        policy("AA", "American Airlines", "Basic Economy (intl)", (True, "under seat", None), (True, "56 x 35 x 23", None), (False, 1, 23, 157, 75), aa),
        policy("AA", "American Airlines", "Main Cabin (intl)", (True, "under seat", None), (True, "56 x 35 x 23", None), (True, 1, 23, 157, 0), aa),
        policy("OG", "PLAY", "Play Basic", (True, "40 x 30 x 15", None), (False, "50 x 40 x 20", 10), (False, 1, 23, 158, 60), og),
        policy("OG", "PLAY", "Play Plus", (True, "40 x 30 x 15", None), (True, "50 x 40 x 20", 10), (True, 1, 23, 158, 0), og),
    ]


def _seed_faa_rules() -> FaaPackSafeRules:
    return FaaPackSafeRules(rules=[
        BatteryRule(rule="spare_batteries_carry_on_only", text="Spare (uninstalled) lithium-ion and lithium-metal batteries, including power banks, must be carried in carry-on baggage only."),
        BatteryRule(rule="wh_up_to_100", text="Lithium-ion batteries 100 Wh or less may be carried in carry-on in a quantity reasonable for personal use."),
        BatteryRule(rule="wh_101_to_160", text="Lithium-ion batteries 101-160 Wh: up to two spares per passenger in carry-on with airline approval; never in checked baggage."),
        BatteryRule(rule="wh_over_160", text="Lithium-ion batteries over 160 Wh are forbidden in passenger carry-on and checked baggage."),
        BatteryRule(rule="terminal_protection", text="Spare batteries must be protected from short circuit: keep in original packaging, tape terminals, or use separate bags."),
        BatteryRule(rule="installed_devices", text="Devices with installed batteries may go in checked baggage only if completely powered off and protected from accidental activation; damaged or recalled batteries are forbidden."),
    ])


def _build_offer(
    oid: str,
    outbound: List[tuple],
    outbound_duration: str,
    inbound: List[tuple],
    inbound_duration: str,
    total: str,
    base: str,
    fees: List[tuple],
    validating: List[str],
    checked_qty: int,
    last_ticketing: str = "2026-09-01",
    seats: int = 9,
) -> FlightOffer:
    """Build a FlightOffer from compact segment tuples.

    Segment tuple: (dep_iata, dep_term, dep_at, arr_iata, arr_term, arr_at,
                    carrier, number, aircraft, duration, stops, blacklisted).
    """

    def mk_seg(t, seg_id):
        dep_iata, dep_term, dep_at, arr_iata, arr_term, arr_at, carrier, number, aircraft, duration, stops, blacklisted = t
        return Segment(
            departure=DepartureArrival(iata_code=dep_iata, terminal=dep_term, at=dep_at),
            arrival=DepartureArrival(iata_code=arr_iata, terminal=arr_term, at=arr_at),
            carrier_code=carrier,
            number=number,
            aircraft=SegmentAircraft(code=aircraft),
            operating=SegmentOperating(carrier_code=carrier),
            duration=duration,
            id=seg_id,
            number_of_stops=stops,
            blacklisted_in_eu=blacklisted,
        )

    out_segs = [mk_seg(t, str(i + 1)) for i, t in enumerate(outbound)]
    in_segs = [mk_seg(t, str(len(outbound) + i + 1)) for i, t in enumerate(inbound)]
    fare_details = []
    for seg in out_segs + in_segs:
        fare_details.append(FareDetailsBySegment(
            segment_id=seg.id,
            cabin="ECONOMY",
            fare_basis="YUA0R6NA" if validating[0] != "FI" else "TLOW0NA",
            class_code="Y" if validating[0] != "FI" else "T",
            included_checked_bags=IncludedCheckedBags(
                quantity=checked_qty,
                weight=23 if checked_qty > 0 else None,
                weight_unit="KG" if checked_qty > 0 else None,
            ),
        ))
    fee_models = [Fee(amount=a, type=t) for a, t in fees]
    price = OfferPrice(currency="USD", total=total, base=base, fees=list(fee_models), grand_total=total)
    tp_price = TravelerPrice(currency="USD", total=total, base=base, fees=list(fee_models))
    return FlightOffer(
        id=oid,
        last_ticketing_date=last_ticketing,
        number_of_bookable_seats=seats,
        itineraries=[
            Itinerary(duration=outbound_duration, segments=out_segs),
            Itinerary(duration=inbound_duration, segments=in_segs),
        ],
        price=price,
        validating_airline_codes=list(validating),
        traveler_pricings=[TravelerPricing(
            traveler_id="1", fare_option="STANDARD", traveler_type="ADULT",
            price=tp_price, fare_details_by_segment=fare_details,
        )],
    )


def _canonical_offers() -> List[FlightOffer]:
    """The seeded realistic GRR->KEF routings for the fixed Sept 8-16 pair."""
    # 1. Delta via DTW
    o1 = _build_offer(
        "1",
        [
            ("GRR", "1", "2026-09-08T15:40:00", "DTW", "2", "2026-09-08T16:35:00", "DL", "3947", "CR9", "PT0H55M", 0, False),
            ("DTW", "2", "2026-09-08T18:40:00", "KEF", None, "2026-09-09T07:05:00", "DL", "202", "752", "PT6H25M", 0, False),
        ],
        "PT13H55M",
        [
            ("KEF", None, "2026-09-16T16:35:00", "DTW", "2", "2026-09-16T19:20:00", "DL", "203", "752", "PT6H45M", 0, False),
            ("DTW", "2", "2026-09-16T21:00:00", "GRR", "1", "2026-09-16T21:55:00", "DL", "3948", "CR9", "PT0H55M", 0, False),
        ],
        "PT14H10M",
        "1048.20", "698.00", [("49.20", "SUPPLIER"), ("301.00", "TICKETING")],
        ["DL"], 1,
    )
    # 2. United via EWR
    o2 = _build_offer(
        "2",
        [
            ("GRR", "1", "2026-09-08T12:10:00", "EWR", "A", "2026-09-08T13:45:00", "UA", "4760", "E75", "PT1H35M", 0, False),
            ("EWR", "B", "2026-09-08T17:00:00", "KEF", None, "2026-09-09T06:05:00", "UA", "686", "752", "PT6H05M", 0, False),
        ],
        "PT17H55M",
        [
            ("KEF", None, "2026-09-16T15:30:00", "EWR", "B", "2026-09-16T18:40:00", "UA", "687", "752", "PT7H10M", 0, False),
            ("EWR", "A", "2026-09-16T20:15:00", "GRR", "1", "2026-09-16T22:20:00", "UA", "4761", "E75", "PT2H05M", 0, False),
        ],
        "PT10H50M",
        "1126.65", "760.00", [("52.65", "SUPPLIER"), ("314.00", "TICKETING")],
        ["UA"], 1,
    )
    # 3. Icelandair via ORD (cheaper, no checked bag)
    o3 = _build_offer(
        "3",
        [
            ("GRR", "1", "2026-09-08T10:20:00", "ORD", "3", "2026-09-08T11:35:00", "AA", "6132", "CR7", "PT1H15M", 0, False),
            ("ORD", "5", "2026-09-08T16:05:00", "KEF", None, "2026-09-09T06:40:00", "FI", "865", "752", "PT6H35M", 0, False),
        ],
        "PT20H20M",
        [
            ("KEF", None, "2026-09-16T14:20:00", "ORD", "5", "2026-09-16T16:35:00", "FI", "866", "752", "PT6H15M", 0, False),
            ("ORD", "3", "2026-09-16T19:00:00", "GRR", "1", "2026-09-16T20:05:00", "AA", "6133", "CR7", "PT1H05M", 0, False),
        ],
        "PT9H45M",
        "949.00", "615.00", [("34.00", "SUPPLIER"), ("300.00", "TICKETING")],
        ["FI"], 0,
    )
    # 4. Delta via JFK
    o4 = _build_offer(
        "4",
        [
            ("GRR", "1", "2026-09-08T13:20:00", "JFK", "4", "2026-09-08T15:05:00", "DL", "5151", "CR9", "PT1H45M", 0, False),
            ("JFK", "4", "2026-09-08T19:30:00", "KEF", None, "2026-09-09T07:45:00", "DL", "240", "763", "PT6H15M", 0, False),
        ],
        "PT18H25M",
        [
            ("KEF", None, "2026-09-16T15:30:00", "JFK", "4", "2026-09-16T18:05:00", "DL", "241", "763", "PT6H35M", 0, False),
            ("JFK", "4", "2026-09-16T20:10:00", "GRR", "1", "2026-09-16T22:15:00", "DL", "5152", "CR9", "PT2H05M", 0, False),
        ],
        "PT10H45M",
        "1105.40", "745.00", [("50.40", "SUPPLIER"), ("310.00", "TICKETING")],
        ["DL"], 1,
    )
    # 5. Icelandair via ORD low-fare late-arrival (conflicts with plan on outbound)
    o5 = _build_offer(
        "5",
        [
            ("GRR", "1", "2026-09-08T09:30:00", "ORD", "3", "2026-09-08T10:45:00", "AA", "6134", "CR7", "PT1H15M", 0, False),
            ("ORD", "5", "2026-09-08T15:10:00", "KEF", None, "2026-09-09T18:05:00", "FI", "864", "752", "PT6H55M", 0, False),
        ],
        "PT20H35M",
        [
            ("KEF", None, "2026-09-16T17:50:00", "ORD", "5", "2026-09-16T20:05:00", "FI", "867", "752", "PT6H15M", 0, False),
            ("ORD", "3", "2026-09-16T22:00:00", "GRR", "1", "2026-09-16T23:59:00", "AA", "6135", "CR7", "PT1H59M", 0, False),
        ],
        "PT10H09M",
        "879.00", "565.00", [("29.00", "SUPPLIER"), ("285.00", "TICKETING")],
        ["FI"], 0,
    )
    return [o1, o2, o3, o4, o5]


def _canonical_dictionaries() -> SearchDictionaries:
    return SearchDictionaries(
        locations={
            "GRR": {"cityCode": "GRR", "countryCode": "US"},
            "DTW": {"cityCode": "DTW", "countryCode": "US"},
            "KEF": {"cityCode": "REK", "countryCode": "IS"},
            "EWR": {"cityCode": "EWR", "countryCode": "US"},
            "ORD": {"cityCode": "ORD", "countryCode": "US"},
            "JFK": {"cityCode": "NYC", "countryCode": "US"},
        },
        aircraft={
            "CR9": "CANADAIR REGIONAL JET 900",
            "752": "BOEING 757-200",
            "E75": "EMBRAER E175",
            "CR7": "CANADAIR REGIONAL JET 700",
            "763": "BOEING 767-300",
        },
        currencies={"USD": "US DOLLAR"},
        carriers={
            "DL": "DELTA AIR LINES",
            "UA": "UNITED AIRLINES",
            "AA": "AMERICAN AIRLINES",
            "FI": "ICELANDAIR",
        },
    )


DEFAULT_FARE_CLASS = {
    "FI": "Economy Standard",
    "DL": "Main Cabin (intl)",
    "UA": "Economy (intl)",
    "AA": "Main Cabin (intl)",
    "OG": "Play Plus",
}

VALID_STATUSES = ("candidate", "alternate", "rejected")
VALID_TRAVEL_CLASSES = ("ECONOMY", "PREMIUM_ECONOMY", "BUSINESS", "FIRST")
VALID_SUB_TYPES = ("AIRPORT", "CITY")
VALID_GEAR_CATEGORIES = (
    "camera_body", "lens", "battery", "powerbank", "tripod", "monopod",
    "storage", "filter", "accessory",
)


# --------------------------------------------------------------------------- #
# Main state model
# --------------------------------------------------------------------------- #
class IcelandFlightResearchState(BaseModel):
    """Top-level state for the Iceland flight research workspace."""
    current_time: str = Field(default="2026-07-15T00:00:00Z", description="Fixed workspace clock")
    workspace_date: str = Field(default="2026-07-15", description="Workspace date YYYY-MM-DD")
    airports: List[Airport] = Field(default_factory=_seed_airports, description="Airport/city reference data")
    origin_airports: List[OriginAirport] = Field(default_factory=_seed_origin_airports, description="West Michigan origins")
    latest_search: FlightOfferEnvelope = Field(default_factory=FlightOfferEnvelope, description="Latest flight-offer envelope")
    saved_flight_options: List[SavedFlightOption] = Field(default_factory=list, description="Saved compare-list options")
    next_option_id: int = Field(default=1, ge=1, description="Counter for deterministic option ids")
    trip_plan: TripPlan = Field(default_factory=_seed_trip_plan, description="Seeded read-only trip plan")
    gear_items: List[GearItem] = Field(default_factory=_seed_gear_items, description="Photo-gear catalog")
    tsa_rules: List[TsaItemRule] = Field(default_factory=_seed_tsa_rules, description="TSA What Can I Bring rows")
    airline_baggage_policies: List[AirlineBaggagePolicy] = Field(default_factory=_seed_baggage_policies, description="Airline baggage policies")
    faa_battery_rules: FaaPackSafeRules = Field(default_factory=_seed_faa_rules, description="FAA Pack Safe battery rules")


DATABASE_SCHEMA = [
    GeoCode, AirportAddress, LocationSelf, AirportAnalytics, Airport, OriginAirport,
    DepartureArrival, SegmentAircraft, SegmentOperating, Segment, Itinerary, Fee,
    OfferPrice, PricingOptions, IncludedCheckedBags, FareDetailsBySegment, TravelerPrice,
    TravelerPricing, FlightOffer, PriceMetricAmount, PriceMetric, SearchAnalyticsScores,
    FareSearchAnalytics, FareSearchStat, SavedFlightOption, TripPlanEntry, TripPlan,
    GearItem, TsaItemRule, BaggageInclusion, CheckedBaggageAllowance, AirlineBaggagePolicy,
    PackingListItem, PackingListBag, PackingList, BatteryRule, FaaPackSafeRules,
    SearchDictionaries, SearchMeta, FlightOfferEnvelope, IcelandFlightResearchState,
]


# --------------------------------------------------------------------------- #
# Environment class
# --------------------------------------------------------------------------- #
class IcelandFlightResearch:
    """Research-only Amadeus flight workspace for the GRR-KEF Iceland photo trip."""

    def __init__(self, config: dict):
        self.config = IcelandFlightResearchState(**config)

    # ------------------------------------------------------------------ #
    # Internal helpers
    # ------------------------------------------------------------------ #
    def _airport_by_iata(self, code: str) -> Optional[Airport]:
        for a in self.config.airports:
            if a.iata_code == code:
                return a
        return None

    def _known_iata(self, code: str) -> bool:
        return self._airport_by_iata(code) is not None

    def _get_latest_offer(self, offer_id: str) -> Optional[FlightOffer]:
        for o in self.config.latest_search.data:
            if o.id == offer_id:
                return o
        return None

    def _local_offset(self, iata_code: str, at_str: str) -> str:
        a = self._airport_by_iata(iata_code)
        if a is None:
            return ""
        month = int(at_str[5:7])
        if a.address.country_code == "US":
            return "-04:00" if 4 <= month <= 10 else "-05:00"
        if a.address.country_code == "IS":
            return "+00:00"
        return a.time_zone_offset

    def _format_with_offset(self, at_str: str, iata_code: str) -> str:
        return f"{at_str}{self._local_offset(iata_code, at_str)}"

    def _offer_carriers(self, offer: FlightOffer) -> List[str]:
        carriers = []
        for it in offer.itineraries:
            for s in it.segments:
                if s.carrier_code not in carriers:
                    carriers.append(s.carrier_code)
        return carriers

    def _checked_bags_included(self, offer: FlightOffer) -> bool:
        for tp in offer.traveler_pricings:
            for fd in tp.fare_details_by_segment:
                if fd.included_checked_bags.quantity and fd.included_checked_bags.quantity > 0:
                    return True
        return False

    @staticmethod
    def _parse_size(size_str: Optional[str]) -> Optional[List[float]]:
        if not size_str:
            return None
        nums = re.findall(r"\d+\.?\d*", size_str)
        if len(nums) < 3:
            return None
        return [float(nums[0]), float(nums[1]), float(nums[2])]

    def _default_policy(self, airline_code: str) -> Optional[AirlineBaggagePolicy]:
        default_class = DEFAULT_FARE_CLASS.get(airline_code)
        for p in self.config.airline_baggage_policies:
            if p.airline_code == airline_code and (default_class is None or p.fare_class == default_class):
                return p
        for p in self.config.airline_baggage_policies:
            if p.airline_code == airline_code:
                return p
        return None

    def _binding_carry_on(self, offer: FlightOffer) -> Optional[AirlineBaggagePolicy]:
        """Strictest carry-on policy among the offer's carriers (min volume, tie-break weight)."""
        carriers = self._offer_carriers(offer)
        best = None
        best_key = None
        for c in carriers:
            p = self._default_policy(c)
            if p is None:
                return None
            size = self._parse_size(p.carry_on.size_cm)
            volume = (size[0] * size[1] * size[2]) if size else float("inf")
            weight = p.carry_on.weight_kg if p.carry_on.weight_kg is not None else float("inf")
            key = (volume, weight)
            if best_key is None or key < best_key:
                best = p
                best_key = key
        return best

    @staticmethod
    def _binding_dimension(policy: AirlineBaggagePolicy) -> Optional[float]:
        size = IcelandFlightResearch._parse_size(policy.carry_on.size_cm)
        if not size:
            return None
        return sorted(size)[1]

    def _price_metrics_rows(self, origin: str, destination: str, start_date: str) -> List[PriceMetric]:
        rows = []
        for i in range(30):
            d = _add_days(start_date, i)
            if origin == "GRR" and destination == "KEF":
                min_v = 896.40 + i * 8.70
                max_v = 1235.00 + i * 18.90
                quartiles = [
                    "THIRD", "SECOND", "FIRST", "FOURTH", "SECOND", "THIRD", "FIRST", "THIRD",
                    "SECOND", "FOURTH", "FIRST", "SECOND", "THIRD", "FIRST", "FOURTH", "SECOND",
                    "THIRD", "FIRST", "SECOND", "THIRD", "FOURTH", "FIRST", "SECOND", "THIRD",
                    "FOURTH", "SECOND", "FIRST", "THIRD", "SECOND", "FIRST",
                ]
                quartile = quartiles[i]
            else:
                seed = (sum(ord(c) for c in origin) + sum(ord(c) for c in destination) + i * 13) % 97
                min_v = 650 + seed * 2.4 + i * 11.2
                max_v = 820 + seed * 3.1 + i * 23.6
                quartile = ["FIRST", "SECOND", "THIRD", "FOURTH"][i % 4]
            rows.append(PriceMetric(
                amount=PriceMetricAmount(min=f"{min_v:.2f}", max=f"{max_v:.2f}"),
                quartile_ranking=quartile,
                departure_date=d,
            ))
        return rows

    def _fare_search_rows(self, origin: str, destination: str, target_date: str) -> List[FareSearchStat]:
        rows = []
        current = self.config.workspace_date
        for back in range(7, 0, -1):
            d = _add_days(current, -back)
            if origin == "GRR" and destination == "KEF":
                scores = {7: 49, 6: 55, 5: 72, 4: 66, 3: 58, 2: 63, 1: 71}
                quants = {7: "FIRST", 6: "FIRST", 5: "THIRD", 4: "THIRD", 3: "SECOND", 2: "SECOND", 1: "THIRD"}
                score = scores[back]
                quant = quants[back]
            else:
                seed = (sum(ord(c) for c in origin) + sum(ord(c) for c in destination) + back * 5) % 100
                score = 30 + (seed % 60)
                quant = ["FIRST", "SECOND", "THIRD", "FOURTH"][seed % 4]
            rows.append(FareSearchStat(
                origin=origin,
                destination=destination,
                departure_date=target_date,
                analytics=FareSearchAnalytics(searches=SearchAnalyticsScores(score=score, quantile=quant)),
                date=d,
            ))
        rows.sort(key=lambda r: r.date)
        return rows

    def _gear_disposition(self, gear: GearItem, binding: AirlineBaggagePolicy) -> dict:
        bd = self._binding_dimension(binding)
        wh = gear.battery_wh
        max_dim = max(gear.dimensions_cm) if gear.dimensions_cm else None
        if wh is not None and gear.battery_installed is False:
            # Spare lithium battery / power bank
            if wh > 160:
                return {
                    "disposition": "prohibited",
                    "reason": f"Spare lithium-ion battery at {wh:g} Wh exceeds 160 Wh; forbidden in passenger baggage.",
                    "rule_source": "FAA Pack Safe",
                }
            if wh > 100:
                return {
                    "disposition": "needs_airline_approval",
                    "reason": f"Spare lithium-ion battery at {wh:g} Wh is between 101-160 Wh; up to two spares allowed in carry-on only with airline approval.",
                    "rule_source": "FAA Pack Safe",
                }
            if gear.category == "powerbank" and max_dim is not None and bd is not None and max_dim > bd:
                return {
                    "disposition": "exceeds_allowance",
                    "reason": f"Power bank cannot be checked and its largest dimension {max_dim:g} cm exceeds the binding carry-on dimension of {bd:g} cm; it cannot be carried on this flight.",
                    "rule_source": "FAA Pack Safe / carrier carry-on size",
                }
            return {
                "disposition": "carry_on_ok",
                "reason": f"Spare lithium-ion battery at {wh:g} Wh is under 100 Wh; FAA requires spare batteries in carry-on and prohibits them in checked baggage.",
                "rule_source": "FAA Pack Safe / TSA What Can I Bring",
            }
        if wh is not None and gear.battery_installed is True:
            if max_dim is not None and bd is not None and max_dim > bd:
                return {
                    "disposition": "must_check",
                    "reason": f"Largest dimension {max_dim:g} cm exceeds the binding carry-on dimension of {bd:g} cm; devices with installed batteries may be checked only when powered off.",
                    "rule_source": "TSA What Can I Bring / carrier carry-on size / FAA Pack Safe",
                }
            return {
                "disposition": "carry_on_ok",
                "reason": f"Installed {wh:g} Wh battery; carry-on allowed.",
                "rule_source": "FAA Pack Safe / TSA What Can I Bring",
            }
        if max_dim is not None and bd is not None and max_dim > bd:
            return {
                "disposition": "must_check",
                "reason": f"Largest dimension {max_dim:g} cm exceeds the binding carry-on dimension of {bd:g} cm; item is permitted in checked baggage.",
                "rule_source": "TSA What Can I Bring / carrier carry-on size",
            }
        return {
            "disposition": "carry_on_ok",
            "reason": "Fits the binding carry-on size; TSA permits in carry-on.",
            "rule_source": "TSA What Can I Bring / carrier carry-on size",
        }

    def _offer_to_wire(self, offer: FlightOffer) -> dict:
        def loc(l: DepartureArrival) -> dict:
            d = {"iataCode": l.iata_code, "at": l.at}
            if l.terminal is not None:
                d["terminal"] = l.terminal
            return d

        def seg(s: Segment) -> dict:
            return {
                "departure": loc(s.departure),
                "arrival": loc(s.arrival),
                "carrierCode": s.carrier_code,
                "number": s.number,
                "aircraft": {"code": s.aircraft.code},
                "operating": {"carrierCode": s.operating.carrier_code},
                "duration": s.duration,
                "id": s.id,
                "numberOfStops": s.number_of_stops,
                "blacklistedInEU": s.blacklisted_in_eu,
            }

        def fee(f: Fee) -> dict:
            return {"amount": f.amount, "type": f.type}

        return {
            "type": offer.type,
            "id": offer.id,
            "source": offer.source,
            "instantTicketingRequired": offer.instant_ticketing_required,
            "nonHomogeneous": offer.non_homogeneous,
            "oneWay": offer.one_way,
            "lastTicketingDate": offer.last_ticketing_date,
            "numberOfBookableSeats": offer.number_of_bookable_seats,
            "itineraries": [
                {"duration": it.duration, "segments": [seg(s) for s in it.segments]}
                for it in offer.itineraries
            ],
            "price": {
                "currency": offer.price.currency,
                "total": offer.price.total,
                "base": offer.price.base,
                "fees": [fee(f) for f in offer.price.fees],
                "grandTotal": offer.price.grand_total,
            },
            "pricingOptions": {
                "fareType": list(offer.pricing_options.fare_type),
                "includedCheckedBagsOnly": offer.pricing_options.included_checked_bags_only,
            },
            "validatingAirlineCodes": list(offer.validating_airline_codes),
            "travelerPricings": [
                {
                    "travelerId": tp.traveler_id,
                    "fareOption": tp.fare_option,
                    "travelerType": tp.traveler_type,
                    "price": {
                        "currency": tp.price.currency,
                        "total": tp.price.total,
                        "base": tp.price.base,
                        "fees": [fee(f) for f in tp.price.fees],
                    },
                    "fareDetailsBySegment": [
                        {
                            "segmentId": fd.segment_id,
                            "cabin": fd.cabin,
                            "fareBasis": fd.fare_basis,
                            "class": fd.class_code,
                            "includedCheckedBags": {
                                "quantity": fd.included_checked_bags.quantity,
                                "weight": fd.included_checked_bags.weight,
                                "weightUnit": fd.included_checked_bags.weight_unit,
                            },
                        }
                        for fd in tp.fare_details_by_segment
                    ],
                }
                for tp in offer.traveler_pricings
            ],
        }

    def _airport_to_wire(self, a: Airport) -> dict:
        return {
            "type": a.type,
            "subType": a.sub_type,
            "name": a.name,
            "detailedName": a.detailed_name,
            "id": a.id,
            "self": {"href": a.self_link.href, "methods": list(a.self_link.methods)},
            "timeZoneOffset": a.time_zone_offset,
            "iataCode": a.iata_code,
            "geoCode": {"latitude": a.geo_code.latitude, "longitude": a.geo_code.longitude},
            "address": {
                "cityName": a.address.city_name,
                "cityCode": a.address.city_code,
                "countryName": a.address.country_name,
                "countryCode": a.address.country_code,
                "stateCode": a.address.state_code,
                "regionCode": a.address.region_code,
            },
            "analytics": {
                "travelers": {"score": a.analytics.travelers.get("score", 0)},
                "searches": {"score": a.analytics.searches.get("score", 0)},
            },
        }

    def _saved_option_to_output(self, option: SavedFlightOption) -> dict:
        return {
            "id": option.id,
            "offer_id": option.offer_id,
            "label": option.label,
            "status": option.status,
            "notes": option.notes,
            "saved_at": option.saved_at,
            "snapshot": self._offer_to_wire(option.snapshot),
        }

    def _plan_fit_for_offer(self, offer: FlightOffer) -> dict:
        outbound_it = offer.itineraries[0]
        inbound_it = offer.itineraries[1]
        first_seg = outbound_it.segments[0]
        last_out = outbound_it.segments[-1]
        dep_out = inbound_it.segments[0]

        departure_grr = self._format_with_offset(first_seg.departure.at, first_seg.departure.iata_code)
        arrival_kef = self._format_with_offset(last_out.arrival.at, last_out.arrival.iata_code)
        arrival_dt = _parse_dt(last_out.arrival.at)
        arrival_date = arrival_dt.date()

        entries = sorted(self.config.trip_plan.entries, key=lambda e: _parse_dt(e.start_time))
        first_entry = next((e for e in entries if _parse_dt(e.start_time).date() >= arrival_date), None)
        ready_dt = arrival_dt + timedelta(hours=2.0)
        ready_time = f"{_fmt_dt(ready_dt)}+00:00"

        if first_entry is None:
            outbound_fit = "conflict"
            first_entry_out = None
        else:
            entry_start = _parse_dt(first_entry.start_time)
            first_entry_out = {
                "id": first_entry.id,
                "site_id": first_entry.site_id,
                "purpose": first_entry.purpose,
                "start_time": first_entry.start_time,
            }
            if ready_dt <= entry_start:
                buffer_h = (entry_start - ready_dt).total_seconds() / 3600.0
                outbound_fit = "tight" if buffer_h < 1.0 else "ok"
            else:
                outbound_fit = "conflict"

        departure_kef = self._format_with_offset(dep_out.departure.at, dep_out.departure.iata_code)
        departure_dt = _parse_dt(dep_out.departure.at)
        entries_by_end = sorted(entries, key=lambda e: _parse_dt(e.end_time))
        last_entry = None
        for e in entries_by_end:
            if _parse_dt(e.end_time) <= departure_dt:
                last_entry = e
        if last_entry is None:
            last_entry = entries_by_end[-1]
        last_entry_out = {
            "id": last_entry.id,
            "site_id": last_entry.site_id,
            "purpose": last_entry.purpose,
            "end_time": last_entry.end_time,
        }
        entry_end = _parse_dt(last_entry.end_time)
        must_leave = entry_end + timedelta(hours=3.0)
        must_leave_by = f"{_fmt_dt(must_leave)}+00:00"
        if must_leave <= departure_dt:
            buffer_h = (departure_dt - must_leave).total_seconds() / 3600.0
            inbound_fit = "tight" if buffer_h < 1.0 else "ok"
        else:
            inbound_fit = "conflict"

        overall = "conflict" if (outbound_fit == "conflict" or inbound_fit == "conflict") else "ok"

        return {
            "outbound": {
                "departure_grr": departure_grr,
                "arrival_kef": arrival_kef,
                "first_plan_entry": first_entry_out,
                "arrival_buffer_hours": 2.0,
                "ready_time": ready_time,
                "fit": outbound_fit,
            },
            "inbound": {
                "departure_kef": departure_kef,
                "last_plan_entry": last_entry_out,
                "checkin_buffer_hours": 3.0,
                "must_leave_by": must_leave_by,
                "fit": inbound_fit,
            },
            "overall": overall,
        }

    # ------------------------------------------------------------------ #
    # Amadeus-backed tools
    # ------------------------------------------------------------------ #
    @tool
    def search_airports(self, keyword: Optional[str] = None, sub_type: str = "AIRPORT,CITY",
                        country_code: Optional[str] = None, page_limit: int = 10, page_offset: int = 0) -> dict:
        """Discover valid airport/city IATA codes.

        Args:
            keyword: Search keyword for airport or city name/code.
            sub_type: Comma-separated subTypes; AIRPORT,CITY by default.
            country_code: ISO country code filter, or null for all.
            page_limit: Maximum records per page.
            page_offset: Zero-based page offset.

        Returns:
            Amadeus meta/data envelope with Airport records.
        """
        if not keyword:
            return _error(400, 477, "INVALID DATA FORMAT", "keyword: This field must be filled")
        if page_limit < 1 or page_offset < 0:
            return _error(400, 477, "INVALID DATA FORMAT", "page[limit] must be >= 1 and page[offset] >= 0")
        if country_code and (len(country_code) != 2 or not country_code.isalpha()):
            return _error(400, 477, "INVALID DATA FORMAT", "countryCode must be a two-letter ISO country code")
        subtypes = []
        if sub_type:
            for part in sub_type.split(","):
                s = part.strip().upper()
                if not s:
                    continue
                if s not in VALID_SUB_TYPES:
                    return _error(400, 477, "INVALID DATA FORMAT",
                                  f"subType value {part.strip()} is not supported; allowed values are AIRPORT and CITY")
                if s not in subtypes:
                    subtypes.append(s)
        kw = keyword.lower()
        matches = []
        for a in self.config.airports:
            if subtypes and a.sub_type not in subtypes:
                continue
            if country_code and a.address.country_code != country_code:
                continue
            hay = " ".join([a.name, a.detailed_name, a.iata_code, a.id, a.address.city_name, a.address.country_name]).lower()
            if kw in hay:
                matches.append(a)
        count = len(matches)
        page = matches[page_offset: page_offset + page_limit]
        params = f"keyword={keyword}&subType={sub_type}&page%5Blimit%5D={page_limit}"
        if country_code:
            params += f"&countryCode={country_code}"
        if page_offset:
            params += f"&page%5Boffset%5D={page_offset}"
        return {
            "meta": {"count": count, "links": {"self": f"https://test.api.amadeus.com/v1/reference-data/locations?{params}"}},
            "data": [self._airport_to_wire(a) for a in page],
        }

    @tool
    def search_flight_offers(self, origin_location_code: str, destination_location_code: str,
                             departure_date: str, return_date: str, adults: int = 1,
                             travel_class: Optional[str] = None, non_stop: bool = False,
                             currency_code: str = "USD", max_price: Optional[float] = None,
                             max: int = 20) -> dict:
        """Search round-trip flight offers (Amadeus Flight Offers Search v2).

        Args:
            origin_location_code: Origin IATA code.
            destination_location_code: Destination IATA code.
            departure_date: YYYY-MM-DD departure date.
            return_date: YYYY-MM-DD return date.
            adults: Number of adult travelers.
            travel_class: ECONOMY, PREMIUM_ECONOMY, BUSINESS, FIRST, or null.
            non_stop: Filter to non-stop offers.
            currency_code: ISO currency code.
            max_price: Maximum total fare, or null.
            max: Maximum number of offers returned.

        Returns:
            Amadeus flight-offers envelope (meta, data, dictionaries).
        """
        max_offers = max
        if not origin_location_code or not destination_location_code:
            return _error(400, 477, "INVALID DATA FORMAT", "originLocationCode and destinationLocationCode must be filled")
        if not self._known_iata(origin_location_code):
            return _error(400, 477, "INVALID DATA FORMAT", f"originLocationCode {origin_location_code} is not a valid IATA code")
        if not self._known_iata(destination_location_code):
            return _error(400, 477, "INVALID DATA FORMAT", f"destinationLocationCode {destination_location_code} is not a valid IATA code")
        if origin_location_code == destination_location_code:
            return _error(400, 477, "INVALID DATA FORMAT", "originLocationCode and destinationLocationCode must be different")
        if not _valid_date(departure_date):
            return _error(400, 477, "INVALID DATA FORMAT", "departureDate: This field must be filled, in yyyy-MM-dd format")
        if not _valid_date(return_date):
            return _error(400, 477, "INVALID DATA FORMAT", "returnDate: This field must be filled, in yyyy-MM-dd format")
        if departure_date <= self.config.workspace_date:
            return _error(400, 477, "INVALID DATA FORMAT", "departureDate must be after the workspace date (in the future)")
        if return_date <= self.config.workspace_date:
            return _error(400, 477, "INVALID DATA FORMAT", "returnDate must be after the workspace date (in the future)")
        if return_date < departure_date:
            return _error(400, 477, "INVALID DATA FORMAT", "returnDate must be on or after departureDate")
        if travel_class is not None and travel_class not in VALID_TRAVEL_CLASSES:
            return _error(400, 477, "INVALID DATA FORMAT", "travelClass must be one of ECONOMY, PREMIUM_ECONOMY, BUSINESS, FIRST")
        if adults < 1:
            return _error(400, 477, "INVALID DATA FORMAT", "adults must be at least 1")
        if adults > 9:
            return _error(400, 477, "INVALID DATA FORMAT", "adults must be between 1 and 9")
        if currency_code is None or len(currency_code) != 3 or not currency_code.isalpha():
            return _error(400, 477, "INVALID DATA FORMAT", "currencyCode must be a 3-letter ISO code")
        if max_price is not None and max_price < 0:
            return _error(400, 477, "INVALID DATA FORMAT", "maxPrice must be non-negative")
        if max_offers < 1:
            return _error(400, 477, "INVALID DATA FORMAT", "max must be at least 1")
        if max_offers > 250:
            return _error(400, 477, "INVALID DATA FORMAT", "max must be between 1 and 250")

        offers: List[FlightOffer] = []
        dictionaries = SearchDictionaries()
        canonical = (
            origin_location_code == "GRR" and destination_location_code == "KEF"
            and departure_date == "2026-09-08" and return_date == "2026-09-16"
        )
        if canonical:
            offers = _canonical_offers()
            dictionaries = _canonical_dictionaries()
            if travel_class is not None and travel_class != "ECONOMY":
                offers = []
            if non_stop:
                offers = []
            if max_price is not None:
                offers = [o for o in offers if float(o.price.grand_total) <= max_price]
            offers = offers[:max_offers]

        params = (f"originLocationCode={origin_location_code}&destinationLocationCode={destination_location_code}"
                  f"&departureDate={departure_date}&returnDate={return_date}&adults={adults}")
        if travel_class:
            params += f"&travelClass={travel_class}"
        if non_stop:
            params += "&nonStop=true"
        params += f"&currencyCode={currency_code}"
        if max_price is not None:
            params += f"&maxPrice={max_price}"
        if max_offers != 20:
            params += f"&max={max_offers}"
        links = {"self": f"https://test.api.amadeus.com/v2/shopping/flight-offers?{params}"}

        self.config.latest_search = FlightOfferEnvelope(
            meta=SearchMeta(count=len(offers), links=links),
            data=offers,
            dictionaries=dictionaries,
        )
        return {
            "meta": {"count": len(offers), "links": links},
            "data": [self._offer_to_wire(o) for o in offers],
            "dictionaries": dictionaries.model_dump(),
        }

    @tool
    def get_flight_offer(self, offer_id: str) -> dict:
        """Read a FlightOffer from the latest-search envelope.

        Args:
            offer_id: Positional offer id from the latest search.

        Returns:
            The full FlightOffer record.
        """
        offer = self._get_latest_offer(offer_id)
        if offer is None:
            return _error(404, "NOT_FOUND", "Not Found", f"offer_id {offer_id} is not in the latest flight-offer search")
        return self._offer_to_wire(offer)

    @tool
    def price_flight_offer(self, offer_id: str) -> dict:
        """Confirm the current fare for a latest-search offer (no booking).

        Args:
            offer_id: Positional offer id from the latest search.

        Returns:
            Amadeus flight-offers-pricing envelope.
        """
        offer = self._get_latest_offer(offer_id)
        if offer is None:
            return _error(404, "NOT_FOUND", "Not Found", f"offer_id {offer_id} is not in the latest flight-offer search")
        if self.config.workspace_date > offer.last_ticketing_date:
            return _error(409, "FARE_EXPIRED", "Fare Expired", "This offer's last_ticketing_date has passed; it can no longer be priced")
        traveler_requirements = [
            {
                "travelerId": tp.traveler_id,
                "specialTravelerIds": [],
                "documentRequirements": {"identityDocuments": "SEEK_MANAGEMENT", "travelDocuments": "SEEK_MANAGEMENT"},
            }
            for tp in offer.traveler_pricings
        ]
        return {
            "data": {
                "type": "flight-offers-pricing",
                "flightOffers": [self._offer_to_wire(offer)],
                "bookingRequirements": {
                    "travelerRequirements": traveler_requirements,
                    "creditCardDetailsRequired": False,
                },
            },
            "dictionaries": {},
        }

    @tool
    def get_price_metrics(self, origin_iata_code: str, destination_iata_code: str,
                          departure_date: str, currency_code: str = "USD") -> dict:
        """Return historical price range rows for the route and departure date.

        Args:
            origin_iata_code: Origin IATA code.
            destination_iata_code: Destination IATA code.
            departure_date: YYYY-MM-DD starting departure date.
            currency_code: ISO currency code.

        Returns:
            Amadeus price-metrics envelope.
        """
        if not origin_iata_code or not destination_iata_code or not self._known_iata(origin_iata_code) or not self._known_iata(destination_iata_code):
            return _error(400, "INVALID_REQUEST", "Invalid Request", "origin and destination IATA codes are required")
        if origin_iata_code == destination_iata_code:
            return _error(400, "INVALID_REQUEST", "Invalid Request", "origin and destination IATA codes must be different")
        if not _valid_date(departure_date):
            return _error(400, "INVALID_DATE", "Invalid Date", "departureDate must be in yyyy-MM-dd format")
        if not currency_code or len(currency_code) != 3 or not currency_code.isalpha():
            return _error(400, "INVALID_CURRENCY", "Invalid Currency", "currencyCode must be a 3-letter ISO currency code")
        if departure_date <= self.config.workspace_date:
            return _error(400, "INVALID_DATE", "Invalid Date", "departureDate must be in the future")
        rows = self._price_metrics_rows(origin_iata_code, destination_iata_code, departure_date)
        links = {"self": (f"https://test.api.amadeus.com/v1/analytics/itinerary-price-metrics"
                          f"?originIataCode={origin_iata_code}&destinationIataCode={destination_iata_code}"
                          f"&departureDate={departure_date}&currencyCode={currency_code}")}
        return {
            "meta": {"currency": currency_code, "links": links},
            "data": [
                {
                    "type": "price-metrics",
                    "amount": {"min": r.amount.min, "max": r.amount.max},
                    "quartileRanking": r.quartile_ranking,
                    "departureDate": r.departure_date,
                }
                for r in rows
            ],
        }

    @tool
    def get_fare_search_stats(self, origin_iata_code: str, destination_iata_code: str, departure_date: str) -> dict:
        """Return daily search-demand statistics for the route and departure date.

        Args:
            origin_iata_code: Origin IATA code.
            destination_iata_code: Destination IATA code.
            departure_date: YYYY-MM-DD target flight departure date.

        Returns:
            Amadeus fare-searches envelope.
        """
        if not origin_iata_code or not destination_iata_code or not self._known_iata(origin_iata_code) or not self._known_iata(destination_iata_code):
            return _error(400, "INVALID_REQUEST", "Invalid Request", "origin and destination IATA codes are required")
        if origin_iata_code == destination_iata_code:
            return _error(400, "INVALID_REQUEST", "Invalid Request", "origin and destination IATA codes must be different")
        if not _valid_date(departure_date):
            return _error(400, "INVALID_DATE", "Invalid Date", "departureDate must be in yyyy-MM-dd format")
        if departure_date <= self.config.workspace_date:
            return _error(400, "INVALID_DATE", "Invalid Date", "departureDate must be on or after the workspace date")
        rows = self._fare_search_rows(origin_iata_code, destination_iata_code, departure_date)
        links = {"self": (f"https://test.api.amadeus.com/v1/analytics/fare-searches"
                          f"?originIataCode={origin_iata_code}&destinationIataCode={destination_iata_code}"
                          f"&departureDate={departure_date}")}
        return {
            "meta": {"links": links},
            "data": [
                {
                    "type": "fare-search",
                    "origin": r.origin,
                    "destination": r.destination,
                    "departureDate": r.departure_date,
                    "analytics": {"searches": {"score": r.analytics.searches.score, "quantile": r.analytics.searches.quantile}},
                    "date": r.date,
                }
                for r in rows
            ],
        }

    # ------------------------------------------------------------------ #
    # Saved options (workspace layer)
    # ------------------------------------------------------------------ #
    @tool
    def save_flight_option(self, offer_id: str, label: Optional[str] = None,
                           status: str = "candidate", notes: str = "") -> dict:
        """Persist a latest-search flight candidate as a stable saved option.

        Args:
            offer_id: Positional offer id from the latest search.
            label: User label for the saved option.
            status: candidate, alternate, or rejected.
            notes: Free-form notes.

        Returns:
            The new SavedFlightOption record.
        """
        offer = self._get_latest_offer(offer_id)
        if offer is None:
            return _error(404, "NOT_FOUND", "Not Found", f"offer_id {offer_id} is not in the latest flight-offer search")
        if status not in VALID_STATUSES:
            return _error(400, "INVALID_STATUS", "Invalid Status", "status must be candidate, alternate, or rejected")
        option_id = f"opt-{self.config.next_option_id}"
        self.config.next_option_id += 1
        option = SavedFlightOption(
            id=option_id,
            offer_id=offer_id,
            label=label or "",
            status=status,
            notes=notes or "",
            saved_at=self.config.current_time,
            snapshot=offer.model_copy(deep=True),
        )
        self.config.saved_flight_options.append(option)
        return self._saved_option_to_output(option)

    @tool
    def list_saved_flights(self) -> dict:
        """Read back all saved flight options with their stable snapshots.

        Returns:
            Dictionary with the options list in save order.
        """
        return {"options": [self._saved_option_to_output(o) for o in self.config.saved_flight_options]}

    @tool
    def get_saved_flight(self, option_id: str) -> dict:
        """Read one saved flight option by option id.

        Args:
            option_id: Saved option id, e.g. opt-1.

        Returns:
            The SavedFlightOption record.
        """
        for o in self.config.saved_flight_options:
            if o.id == option_id:
                return self._saved_option_to_output(o)
        return _error(404, "NOT_FOUND", "Not Found", f"No saved flight option {option_id}")

    @tool
    def update_saved_flight(self, option_id: str, label: Optional[str] = None,
                            status: Optional[str] = None, notes: Optional[str] = None) -> dict:
        """Update metadata on a saved flight option (snapshot stays immutable).

        Args:
            option_id: Saved option id, e.g. opt-1.
            label: New label, or null to leave unchanged.
            status: New status, or null to leave unchanged.
            notes: New notes, or null to leave unchanged.

        Returns:
            The updated SavedFlightOption record.
        """
        option = None
        for o in self.config.saved_flight_options:
            if o.id == option_id:
                option = o
                break
        if option is None:
            return _error(404, "NOT_FOUND", "Not Found", f"No saved flight option {option_id}")
        if status is not None and status not in VALID_STATUSES:
            return _error(400, "INVALID_STATUS", "Invalid Status", "status must be candidate, alternate, or rejected")
        if label is not None:
            option.label = label
        if status is not None:
            option.status = status
        if notes is not None:
            option.notes = notes
        return self._saved_option_to_output(option)

    @tool
    def remove_saved_flight(self, option_id: str) -> dict:
        """Delete a saved flight option from the compare list.

        Args:
            option_id: Saved option id, e.g. opt-1.

        Returns:
            Deletion confirmation.
        """
        for i, o in enumerate(self.config.saved_flight_options):
            if o.id == option_id:
                del self.config.saved_flight_options[i]
                return {"deleted": True, "option_id": option_id}
        return _error(404, "NOT_FOUND", "Not Found", f"No saved flight option {option_id}")

    @tool
    def compare_flight_options(self, option_ids: List[str]) -> dict:
        """Build a side-by-side decision table for at least two saved options.

        Args:
            option_ids: Saved option ids to compare, at least two.

        Returns:
            Comparison rows for each saved option.
        """
        if not option_ids or len(option_ids) < 2:
            return _error(400, "INVALID_OPTION_COUNT", "Invalid Option Count", "compare_flight_options requires at least two saved option ids")
        seen_ids = []
        for oid in option_ids:
            if oid in seen_ids:
                return _error(400, "INVALID_OPTION_COUNT", "Invalid Option Count", f"option_ids contains duplicate {oid}")
            seen_ids.append(oid)
        options = []
        for oid in option_ids:
            found = None
            for o in self.config.saved_flight_options:
                if o.id == oid:
                    found = o
                    break
            if found is None:
                return _error(404, "NOT_FOUND", "Not Found", f"No saved flight option {oid}")
            options.append(found)

        rows = []
        for o in options:
            snap = o.snapshot
            carriers = self._offer_carriers(snap)
            binding = self._binding_carry_on(snap)
            carry_on_allowance = binding.carry_on.size_cm if binding else None
            plan_fit = self._plan_fit_for_offer(snap)
            rows.append({
                "option_id": o.id,
                "offer_id": o.offer_id,
                "label": o.label,
                "price": {"currency": snap.price.currency, "grand_total": snap.price.grand_total},
                "airlines": carriers,
                "stops": max((s.number_of_stops for it in snap.itineraries for s in it.segments), default=0),
                "duration_outbound": snap.itineraries[0].duration,
                "duration_return": snap.itineraries[1].duration,
                "kef_arrival": self._format_with_offset(snap.itineraries[0].segments[-1].arrival.at, snap.itineraries[0].segments[-1].arrival.iata_code),
                "grr_departure": self._format_with_offset(snap.itineraries[0].segments[0].departure.at, snap.itineraries[0].segments[0].departure.iata_code),
                "checked_bag_included": self._checked_bags_included(snap),
                "carry_on_allowance": carry_on_allowance,
                "plan_fit": {
                    "outbound": plan_fit["outbound"]["fit"],
                    "inbound": plan_fit["inbound"]["fit"],
                    "overall": plan_fit["overall"],
                },
            })
        return {"rows": rows}

    # ------------------------------------------------------------------ #
    # Trip plan and flight-vs-plan evaluation
    # ------------------------------------------------------------------ #
    @tool
    def get_trip_plan(self) -> dict:
        """Read the seeded saved Iceland photo itinerary.

        Returns:
            The read-only TripPlan with its nested itinerary entries.
        """
        return self.config.trip_plan.model_dump()

    @tool
    def evaluate_flight_against_plan(self, offer_id: str) -> dict:
        """Decide whether a latest-search flight fits the saved itinerary on both legs.

        Args:
            offer_id: Positional offer id from the latest search.

        Returns:
            Per-leg fit and overall verdict.
        """
        offer = self._get_latest_offer(offer_id)
        if offer is None:
            return _error(404, "NOT_FOUND", "Not Found", f"offer_id {offer_id} is not in the latest flight-offer search")
        fit = self._plan_fit_for_offer(offer)
        return {"offer_id": offer_id, **fit}

    @tool
    def evaluate_fare_timing(self, offer_id: str) -> dict:
        """Produce a fare-timing verdict for a latest-search offer.

        Args:
            offer_id: Positional offer id from the latest search.

        Returns:
            Verdict with price metrics, demand signal, and recommendation.
        """
        offer = self._get_latest_offer(offer_id)
        if offer is None:
            return _error(404, "NOT_FOUND", "Not Found", f"offer_id {offer_id} is not in the latest flight-offer search")
        if self.config.workspace_date > offer.last_ticketing_date:
            return _error(409, "FARE_EXPIRED", "Fare Expired", "This offer's last_ticketing_date has passed and it can no longer be evaluated")

        origin = offer.itineraries[0].segments[0].departure.iata_code
        destination = offer.itineraries[0].segments[-1].arrival.iata_code
        departure_date = offer.itineraries[0].segments[0].departure.at[:10]
        grand_total = float(offer.price.grand_total)

        rows = self._price_metrics_rows(origin, destination, departure_date)
        row = next((r for r in rows if r.departure_date == departure_date), rows[0])
        min_v = float(row.amount.min)
        max_v = float(row.amount.max)
        if max_v > min_v:
            position_pct = round((grand_total - min_v) / (max_v - min_v) * 100)
        else:
            position_pct = 50
        position_pct = max(0, min(100, position_pct))

        stats = self._fare_search_rows(origin, destination, departure_date)
        latest = stats[-1] if stats else None
        if latest is not None:
            demand_score = latest.analytics.searches.score
            demand_quantile = latest.analytics.searches.quantile
        else:
            demand_score = 50
            demand_quantile = "SECOND"
        if demand_score >= 70 and demand_quantile in ("THIRD", "FOURTH"):
            signal = "high demand \u2014 prices likely rising"
        elif demand_score >= 70:
            signal = "high demand"
        elif demand_quantile in ("THIRD", "FOURTH"):
            signal = "moderate demand"
        else:
            signal = "low demand"

        quartile = row.quartile_ranking
        verdict_map = {"FIRST": "excellent", "SECOND": "good", "THIRD": "average", "FOURTH": "expensive"}
        verdict = verdict_map.get(quartile, "average")
        qword = {"FIRST": "first", "SECOND": "second", "THIRD": "third", "FOURTH": "fourth"}.get(quartile, "third")

        if verdict == "excellent":
            recommendation = (
                f"Current fare sits in the {qword} quartile of the historical range for this departure date "
                f"with {signal}. This is near the low end of the range, so it is a strong candidate to lock in "
                f"before prices rise."
            )
        elif verdict == "good":
            recommendation = (
                f"Current fare sits in the {qword} quartile of the historical range for this departure date "
                f"with {signal}. Pricing is favorable relative to historical norms; historical metrics for GRR-KEF "
                f"show the cheapest fares in the 6-8 weeks before departure, so locking in now is reasonable."
            )
        elif verdict == "average":
            recommendation = (
                f"Current fare sits in the {qword} quartile of the historical range for this departure date "
                f"with {signal}. Historical metrics for GRR-KEF show the cheapest fares in the 6-8 weeks before "
                f"departure; watch for a price drop or compare the Icelandair via-ORD option before committing."
            )
        else:
            recommendation = (
                f"Current fare sits in the {qword} quartile of the historical range for this departure date "
                f"with {signal}. The fare is near the high end of historical norms; consider waiting for a price "
                f"drop or comparing the Icelandair via-ORD option."
            )

        dep = datetime.strptime(departure_date, "%Y-%m-%d").date()
        today = datetime.strptime(self.config.workspace_date, "%Y-%m-%d").date()
        days_to_departure = (dep - today).days

        return {
            "offer_id": offer_id,
            "current_total": offer.price.grand_total,
            "departure_date": departure_date,
            "days_to_departure": days_to_departure,
            "price_metrics": {
                "min": row.amount.min,
                "max": row.amount.max,
                "quartile_ranking": quartile,
                "position_pct": position_pct,
            },
            "demand": {"score": demand_score, "quantile": demand_quantile, "signal": signal},
            "verdict": verdict,
            "recommendation": recommendation,
        }

    # ------------------------------------------------------------------ #
    # Photo-gear logistics
    # ------------------------------------------------------------------ #
    @tool
    def list_gear_items(self, category: Optional[str] = None) -> dict:
        """List the seeded photo-gear catalog, optionally filtered by category.

        Args:
            category: Filter by gear category; null returns all.

        Returns:
            Dictionary with the items list.
        """
        if category and category not in VALID_GEAR_CATEGORIES:
            return _error(400, "INVALID_CATEGORY", "Invalid Category",
                          f"Unknown gear category {category}; valid categories are {', '.join(VALID_GEAR_CATEGORIES)}")
        items = self.config.gear_items
        if category:
            items = [g for g in items if g.category == category]
        return {"items": [g.model_dump() for g in items]}

    @tool
    def get_gear_item(self, gear_item_id: str) -> dict:
        """Read a single gear catalog item by id.

        Args:
            gear_item_id: Gear item id, e.g. tripod-carbon.

        Returns:
            The GearItem record.
        """
        for g in self.config.gear_items:
            if g.id == gear_item_id:
                return g.model_dump()
        return _error(404, "NOT_FOUND", "Not Found", f"No gear item with id {gear_item_id}")

    @tool
    def get_tsa_item_rule(self, item_name: str) -> dict:
        """Look up the TSA What Can I Bring disposition for a camera item.

        Args:
            item_name: TSA item name, e.g. Camera, Tripod, Power bank / portable charger.

        Returns:
            The TSA rule row.
        """
        for r in self.config.tsa_rules:
            if r.item_name == item_name:
                return r.model_dump()
        return _error(404, "NOT_FOUND", "Not Found", f"No TSA rule for item {item_name}")

    @tool
    def get_lithium_battery_rules(self) -> dict:
        """Return the FAA Pack Safe lithium-battery rule set.

        Returns:
            Source and battery rule list.
        """
        return self.config.faa_battery_rules.model_dump()

    @tool
    def list_airline_baggage_policies(self, airline_codes: Optional[List[str]] = None) -> dict:
        """List seeded airline baggage policies, optionally filtered by airline.

        Args:
            airline_codes: Filter by airline IATA codes; null returns all.

        Returns:
            Dictionary with the policies list.
        """
        policies = self.config.airline_baggage_policies
        if airline_codes:
            known = []
            for p in policies:
                if p.airline_code not in known:
                    known.append(p.airline_code)
            for code in airline_codes:
                if code not in known:
                    return _error(404, "NOT_FOUND", "Not Found", f"No baggage policy exists for airline {code}")
            policies = [p for p in policies if p.airline_code in airline_codes]
        return {"policies": [p.model_dump() for p in policies]}

    @tool
    def get_airline_baggage_policy(self, airline_code: str, fare_class: Optional[str] = None) -> dict:
        """Return one airline baggage policy, optionally for a specific fare class.

        Args:
            airline_code: Airline IATA code, e.g. FI, DL.
            fare_class: Fare class label; null means the airline's default standard fare.

        Returns:
            The AirlineBaggagePolicy record.
        """
        if fare_class is None:
            policy = self._default_policy(airline_code)
        else:
            policy = None
            for p in self.config.airline_baggage_policies:
                if p.airline_code == airline_code and p.fare_class == fare_class:
                    policy = p
                    break
        if policy is None:
            return _error(404, "NOT_FOUND", "Not Found", f"No baggage policy for airline {airline_code} or fare_class {fare_class}")
        return policy.model_dump()

    @tool
    def check_gear_against_flight(self, offer_id: str, gear_item_ids: List[str]) -> dict:
        """Decide each gear item's disposition against the binding carry-on limit and battery rules.

        Args:
            offer_id: Positional offer id from the latest search.
            gear_item_ids: Gear item ids to check.

        Returns:
            Per-item disposition with reason and rule source.
        """
        if not gear_item_ids:
            return _error(400, "INVALID_GEAR_LIST", "Invalid Gear List", "gear_item_ids must contain at least one gear item id")
        seen = []
        for gid in gear_item_ids:
            if gid in seen:
                return _error(400, "INVALID_GEAR_LIST", "Invalid Gear List", f"gear_item_ids contains duplicate {gid}")
            seen.append(gid)
        offer = self._get_latest_offer(offer_id)
        if offer is None:
            return _error(404, "NOT_FOUND", "Not Found", f"offer_id {offer_id} or gear item was not found")
        gear_items = []
        for gid in gear_item_ids:
            gear = None
            for g in self.config.gear_items:
                if g.id == gid:
                    gear = g
                    break
            if gear is None:
                return _error(404, "NOT_FOUND", "Not Found", f"offer_id {offer_id} or gear item {gid} was not found")
            gear_items.append(gear)
        binding = self._binding_carry_on(offer)
        if binding is None:
            return _error(404, "NOT_FOUND", "Not Found", "No baggage policy found for one of the offer's carriers")
        items_out = []
        for gear in gear_items:
            d = self._gear_disposition(gear, binding)
            items_out.append({
                "gear_item_id": gear.id,
                "name": gear.name,
                "disposition": d["disposition"],
                "reason": d["reason"],
                "rule_source": d["rule_source"],
            })
        return {
            "offer_id": offer_id,
            "carriers": self._offer_carriers(offer),
            "binding_carry_on": {
                "airline_code": binding.airline_code,
                "size_cm": binding.carry_on.size_cm,
                "weight_kg": binding.carry_on.weight_kg,
            },
            "items": items_out,
        }

    @tool
    def build_packing_list(self, offer_id: str, gear_item_ids: List[str]) -> dict:
        """Distribute gear into bags honoring binding allowances and battery rules.

        Args:
            offer_id: Positional offer id from the latest search.
            gear_item_ids: Gear item ids to pack.

        Returns:
            Packing list with bag weights and flags.
        """
        if not gear_item_ids:
            return _error(400, "INVALID_GEAR_LIST", "Invalid Gear List", "gear_item_ids must contain at least one gear item id")
        seen = []
        for gid in gear_item_ids:
            if gid in seen:
                return _error(400, "INVALID_GEAR_LIST", "Invalid Gear List", f"gear_item_ids contains duplicate {gid}")
            seen.append(gid)
        offer = self._get_latest_offer(offer_id)
        if offer is None:
            return _error(404, "NOT_FOUND", "Not Found", f"offer_id {offer_id} or gear item was not found")
        gear_items = []
        for gid in gear_item_ids:
            gear = None
            for g in self.config.gear_items:
                if g.id == gid:
                    gear = g
                    break
            if gear is None:
                return _error(404, "NOT_FOUND", "Not Found", f"offer_id {offer_id} or gear item {gid} was not found")
            gear_items.append(gear)
        binding = self._binding_carry_on(offer)
        if binding is None:
            return _error(404, "NOT_FOUND", "Not Found", "No baggage policy found for one of the offer's carriers")

        bag_items = {"personal_item": [], "carry_on": [], "checked": []}
        flags = []
        for gear in gear_items:
            d = self._gear_disposition(gear, binding)
            disp = d["disposition"]
            if disp == "prohibited":
                flags.append(f"{gear.name}: prohibited \u2014 {d['reason']}")
                continue
            if disp == "exceeds_allowance":
                flags.append(f"{gear.name}: exceeds_allowance \u2014 {d['reason']}")
                continue
            if disp == "must_check":
                bag = "checked"
                status = "ok"
                rule_note = "Exceeds carry-on length; checked"
            else:
                if gear.category in ("storage", "filter", "accessory"):
                    bag = "personal_item"
                else:
                    bag = "carry_on"
                if disp == "needs_airline_approval":
                    status = "needs_airline_approval"
                    rule_note = "101-160 Wh; airline approval required, carry-on only"
                else:
                    status = "ok"
                    if gear.battery_wh is not None and gear.battery_installed is False:
                        if gear.category == "powerbank":
                            rule_note = f"{gear.battery_wh:g} Wh; carry-on only"
                        else:
                            rule_note = "FAA: spare lithium carry-on only"
                    elif gear.battery_wh is not None and gear.battery_installed is True:
                        rule_note = f"Installed {gear.battery_wh:g} Wh battery; carry-on"
                    else:
                        rule_note = ""
            bag_items[bag].append(PackingListItem(
                gear_item_id=gear.id,
                name=gear.name,
                quantity=gear.quantity,
                weight_kg=round(gear.weight_kg * gear.quantity, 2),
                status=status,
                rule_note=rule_note,
            ))

        bags_out = []
        for bag_name, items in (("personal_item", bag_items["personal_item"]),
                                ("carry_on", bag_items["carry_on"]),
                                ("checked", bag_items["checked"])):
            if not items:
                continue
            if bag_name == "carry_on":
                limit_kg = binding.carry_on.weight_kg
            elif bag_name == "checked":
                limit_kg = binding.checked.weight_kg
            else:
                limit_kg = None
            bags_out.append({
                "bag": bag_name,
                "weight_kg": round(sum(i.weight_kg for i in items), 2),
                "limit_kg": limit_kg,
                "items": [i.model_dump() for i in items],
            })
        return {"offer_id": offer_id, "bags": bags_out, "flags": flags}

    @tool
    def list_origin_airports(self) -> dict:
        """List the West Michigan airport options defining the origin surface.

        Returns:
            Dictionary with the origin airport list.
        """
        return {"airports": [a.model_dump() for a in self.config.origin_airports]}


TOOL_CLASS = IcelandFlightResearch
