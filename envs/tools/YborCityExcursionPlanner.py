"""Ybor City Excursion Planner — vertically-integrated parking, directions, and reservation environment."""

import base64
import datetime
import hashlib
import json
import math
import random
import re
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class ParkingFacility(BaseModel):
    """Static parking facility inventory (City of Tampa Garages and Lots)."""

    facility_id: str = Field(..., max_length=20, description="Unique ArcGIS space identifier (FACILITYID); used as the key by availability queries.")
    name: str = Field(..., max_length=100, description="Display name (SPACENAME), e.g. 'Centro Ybor Garage'.")
    address: Optional[str] = Field(default=None, max_length=250, description="Full street address (FULLADDR); null when unpublished.")
    location_type: str = Field(default="Garage", description="Location type (LOCDESC): Garage | Lot | On Street.")
    access_type: str = Field(default="Public", description="Access type (ACCESSTYPE); default Public. The Columbia restaurant lot is effectively customers-only.")
    total_spots: Optional[int] = Field(default=None, ge=0, description="Total spots (TOTALSPOT); null when unpublished.")
    daily_spots: Optional[int] = Field(default=None, ge=0, description="Daily spots (DAILY); nullable.")
    monthly_spots: Optional[int] = Field(default=None, ge=0, description="Monthly spots (MONTHLY); nullable.")
    full_rate: Optional[str] = Field(default=None, max_length=150, description="Full rate text (FULLRATE) from a coded domain, e.g. '$2/HR, Daily Max $14'.")
    per_hour: Optional[str] = Field(default=None, max_length=50, description="Per-hour rate text (PERHOUR); nullable.")
    max_rate: Optional[str] = Field(default=None, max_length=50, description="Max rate text (MAXRATE); nullable.")
    event_rate: Optional[str] = Field(default=None, max_length=50, description="Event rate text (EVENTRATE); nullable.")
    height: Optional[str] = Field(default=None, max_length=50, description="Garage height (HEIGHT), e.g. \"7'6\"\"; null for lots.")
    entrance: Optional[str] = Field(default=None, max_length=300, description="Entrance/access description (ENTRANCE).")
    operational_days: str = Field(default="Sun-Sat", description="Operational days (OPERDAYS): Sun-Sat | Mon-Fri | Sat-Sun | Other.")
    operational_hours: str = Field(default="24 Hours/Day", description="Operational hours (OPERHOURS): 24 Hours/Day | 6:00am-7:00pm | 8:30am-5:00pm | Daylight | Other.")
    ev_station: Optional[str] = Field(default=None, description="EV charging stations (EVSTATION): Yes | No | null.")
    disabled_spots: Optional[int] = Field(default=None, ge=0, description="Disabled spots (DISABLEDSPOTS); nullable.")
    pay_type: str = Field(default="Card/Mobile Pay/Cash", description="Payment type (PAYTYPE): Card/Cash | Card/Mobile Pay | Card/Mobile Pay/Cash | Mobile Pay | N/A.")
    status: str = Field(default="Active", description="Lifecycle status (STATUS): Active (default) | Inactive | Unknown.")
    latitude: float = Field(..., ge=-90, le=90, description="WGS84 latitude converted from the layer's Web Mercator geometry.")
    longitude: float = Field(..., ge=-180, le=180, description="WGS84 longitude converted from the layer's Web Mercator geometry.")
    last_update: Optional[str] = Field(default=None, description="LASTUPDATE timestamp of the facility record; nullable.")


class ParkingAvailabilityStatus(BaseModel):
    """Live per-facility availability (TomTom / ParkWhiz shaped)."""

    facility_id: str = Field(..., description="Identifier of the facility this availability record belongs to.")
    empty_spots: int = Field(..., ge=0, description="Current number of empty spots (TomTom statuses[].current.emptySpots).")
    updated_at: str = Field(..., description="ISO8601 UTC time the measurement was taken, e.g. '2021-12-12T11:29:00Z'.")
    available: bool = Field(..., description="Derived flag: available = (empty_spots > 0).")
    availability_trend: str = Field(..., description="Filling-rate trend: filling | steady | emptying | unknown.")
    spaces_available: int = Field(..., ge=0, description="ParkWhiz count of spots available in the upcoming hour.")
    last_updated: str = Field(..., description="ParkWhiz feed-level timestamp (ISO8601 with offset).")


class Place(BaseModel):
    """Named location used as a Directions origin/destination."""

    id: str = Field(..., description="Unique place key used as origin/destination in get_directions.")
    name: str = Field(..., description="Display name.")
    address: str = Field(..., description="Street address.")
    latitude: float = Field(..., ge=-90, le=90, description="WGS84 latitude.")
    longitude: float = Field(..., ge=-180, le=180, description="WGS84 longitude.")


class LatLng(BaseModel):
    """A WGS84 coordinate pair."""

    lat: float = Field(..., description="Latitude (WGS84).")
    lng: float = Field(..., description="Longitude (WGS84).")


class Polyline(BaseModel):
    """An encoded polyline."""

    points: str = Field(default="", description="Encoded polyline points.")


class DistanceValue(BaseModel):
    """A distance/duration value with display text and numeric value."""

    text: str = Field(..., description="Human-readable distance/duration text.")
    value: int = Field(..., description="Numeric value in meters (distance) or seconds (duration).")


class GeocodedWaypoint(BaseModel):
    """Geocoded waypoint object from a Directions response."""

    geocoder_status: str = Field(default="OK", description="Geocoding status.")
    place_id: str = Field(..., description="Google-style place id.")
    types: List[str] = Field(default=[], description="Place type tags.")
    partial_match: Optional[bool] = Field(default=None, description="True when the match was partial.")


class Bounds(BaseModel):
    """Bounding box of a route."""

    northeast: LatLng = Field(..., description="Northeast corner.")
    southwest: LatLng = Field(..., description="Southwest corner.")


class Step(BaseModel):
    """A single navigation step."""

    distance: DistanceValue = Field(..., description="Step distance.")
    duration: DistanceValue = Field(..., description="Step duration.")
    start_location: LatLng = Field(..., description="Step start location.")
    end_location: LatLng = Field(..., description="Step end location.")
    html_instructions: str = Field(..., description="HTML navigation instructions.")
    maneuver: str = Field(default="", description="Maneuver type.")
    polyline: Polyline = Field(..., description="Step geometry polyline.")
    travel_mode: str = Field(default="DRIVING", description="Travel mode.")


class Leg(BaseModel):
    """A Directions leg."""

    distance: DistanceValue = Field(..., description="Leg distance.")
    duration: DistanceValue = Field(..., description="Leg duration.")
    duration_in_traffic: Optional[DistanceValue] = Field(default=None, description="Duration in traffic (driving + departure_time + no stopover waypoints).")
    start_address: str = Field(..., description="Leg start address.")
    end_address: str = Field(..., description="Leg end address.")
    start_location: LatLng = Field(..., description="Leg start location.")
    end_location: LatLng = Field(..., description="Leg end location.")
    steps: List[Step] = Field(default=[], description="Leg steps.")


class Route(BaseModel):
    """A Directions route."""

    bounds: Bounds = Field(..., description="Route bounding box.")
    copyrights: str = Field(default="Map data ©2025 Google", description="Copyright text.")
    legs: List[Leg] = Field(default=[], description="Route legs.")
    overview_polyline: Polyline = Field(..., description="Overview polyline.")
    summary: str = Field(..., description="Route summary.")
    warnings: List[str] = Field(default=[], description="Route warnings.")
    waypoint_order: List[int] = Field(default=[], description="Optimized waypoint order.")


class DirectionsResult(BaseModel):
    """Google Directions API (Legacy) response shape."""

    status: str = Field(default="OK", description="Top-level request status.")
    error_message: Optional[str] = Field(default=None, description="Human-readable error detail; present only when status is not OK.")
    geocoded_waypoints: List[GeocodedWaypoint] = Field(default=[], description="One object per waypoint.")
    routes: List[Route] = Field(default=[], description="Route objects, best first.")


class Restaurant(BaseModel):
    """OpenTable restaurant profile."""

    id: int = Field(..., ge=0, description="OpenTable rid; unique; Columbia = 40510.")
    name: str = Field(..., description="Restaurant name.")
    address: str = Field(..., description="Street address.")
    city: str = Field(default="Tampa", description="City.")
    state: str = Field(default="FL", description="State code.")
    area: str = Field(default="Tampa / Central Florida West", description="Directory area string.")
    postal_code: str = Field(default="33605", description="Postal code.")
    country: str = Field(default="US", description="Country code.")
    phone: str = Field(default="(813) 248-4961", description="Phone number.")
    lat: float = Field(default=27.960263, ge=-90, le=90, description="WGS84 latitude.")
    lng: float = Field(default=-82.437756, ge=-180, le=180, description="WGS84 longitude.")
    price: int = Field(default=3, ge=1, le=4, description="Price band id 1-4.")
    price_band_name: str = Field(default="$31 to $50", description="Price band label.")
    rating: float = Field(default=4.7, ge=0, le=5, description="Average rating 0-5.")
    review_count: int = Field(default=19011, ge=0, description="Number of reviews.")
    cuisines: List[str] = Field(default=["Spanish", "Cuban"], description="Cuisine tags.")
    dining_style: str = Field(default="Casual Dining", description="Dining style label.")
    hours_of_operation: str = Field(default="Lunch Daily 11:00 am–4:00 pm Dinner Mon–Thu, Sun 4:00 pm–9:00 pm Fri, Sat 4:00 pm–10:00 pm", description="Service hours text.")
    parking_details: str = Field(default="Free parking on the street or in one of our two private lots either directly across the street from the restaurant or directly behind the building.", description="Parking description published by the restaurant.")
    dress_code: str = Field(default="Casual Dress", description="Dress code text.")
    neighborhood: str = Field(default="Tampa", description="Neighborhood.")
    cross_street: str = Field(default="21st Street", description="Cross street.")
    url: str = Field(default="http://www.columbiarestaurant.com/", description="Restaurant website URL.")
    reserve_url: str = Field(default="http://www.opentable.com/single.aspx?rid=40510", description="OpenTable reserve URL.")
    mobile_reserve_url: str = Field(default="http://mobile.opentable.com/opentable/?restId=40510", description="OpenTable mobile reserve URL.")


class DiningArea(BaseModel):
    """A dining area within a timeslot."""

    id: str = Field(..., description="Dining area id.")
    is_default_area: bool = Field(default=True, description="Whether this is the default area.")
    available_attributes: List[str] = Field(default=[], description="Available table attributes.")


class AvailabilitySlot(BaseModel):
    """OpenTable timeslot object."""

    date_time: str = Field(..., description="Slot start time 'yyyy-MM-ddTHH:mm'.")
    available: bool = Field(default=True, description="Whether the slot is bookable.")
    redemption_tier: Optional[str] = Field(default="GreatDeal", description="Reward/redemption tier label; null when none.")
    dining_areas: List[DiningArea] = Field(default=[], description="Dining areas.")
    token: str = Field(..., description="JWT-like per-slot flag token.")
    slot_hash: str = Field(..., description="Unique slot identifier used to lock the slot.")
    points: int = Field(default=100, ge=0, description="Loyalty points value.")
    type: str = Field(default="Standard", description="Slot type.")
    attributes: List[str] = Field(default=["default", "outdoor"], description="Slot attributes.")
    price_amount: float = Field(default=0, ge=0, description="Cover/premium amount charged at booking.")


class DinerLocation(BaseModel):
    """Diner GPS location."""

    latitude: float = Field(..., description="Latitude.")
    longitude: float = Field(..., description="Longitude.")


class Diner(BaseModel):
    """Diner details attached to a reservation."""

    diner_id: str = Field(default="", description="Diner identifier.")
    number: str = Field(default="", description="Diner phone number.")
    notes: str = Field(default="", description="Free-text notes for the restaurant.")
    country_id: str = Field(default="US", description="Country code.")
    gpid: Optional[str] = Field(default=None, description="Optional global profile id.")
    location: Optional[DinerLocation] = Field(default=None, description="Diner location.")


class CancellationPolicy(BaseModel):
    """Credit-card cancellation policy attached to a lock."""

    cancellable: bool = Field(default=True, description="Whether the reservation can be cancelled.")
    cancellationCutoffDate: str = Field(default="", description="ISO8601 cutoff date after which cancellation is unavailable.")


class Reservation(BaseModel):
    """OpenTable reservation created via the lock + confirm endpoints."""

    id: int = Field(..., ge=0, description="Numeric reservation id assigned at lock; unique.")
    rid: int = Field(..., ge=0, description="Restaurant id, always 40510 in this environment.")
    confirmation_number: str = Field(default="", description="Guest-facing confirmation, assigned at confirm; unique.")
    date_time: str = Field(..., description="Seating time 'yyyy-MM-ddTHH:mm'.")
    party_size: int = Field(..., ge=1, le=6, description="Number of diners, 1-6.")
    status: str = Field(default="locked", description="Lifecycle: locked -> confirmed -> cancelled.")
    offer_lock_id: str = Field(default="0", description="Lock offer id from the lock response.")
    credit_card_cancellation_policy: CancellationPolicy = Field(..., description="Cancellation policy.")
    occasions: List[str] = Field(default=[], description="Occasion tags.")
    lock_id: str = Field(..., description="Lock id obtained from lock_reservation; required by create_reservation.")
    slot_availability_token: str = Field(default="", description="Availability token from the chosen timeslot; required at confirm.")
    hash: str = Field(..., description="Slot hash from the chosen timeslot; required at lock and confirm.")
    diner: Diner = Field(default_factory=Diner, description="Diner record.")


# ---------------------------------------------------------------------------
# Reference data and deterministic helpers
# ---------------------------------------------------------------------------

DEFAULT_CURRENT_TIME = "2025-01-04T17:45:00Z"


def _parse_iso(s):
    """Parse an ISO8601 string into a timezone-aware datetime."""
    s = s.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt


def _as_utc_z(s):
    """Normalize a timestamp to a UTC string ending in Z."""
    s = s.strip()
    if s.endswith("Z"):
        return s
    try:
        return _parse_iso(s).strftime("%Y-%m-%dT%H:%M:%S") + "Z"
    except (ValueError, TypeError):
        return s + "Z"


def _feed_timestamp(current_time):
    """ParkWhiz feed-level timestamp: current time floored to 15 minutes, UTC offset format."""
    dt = _parse_iso(current_time)
    floored = dt.replace(minute=(dt.minute // 15) * 15, second=0, microsecond=0)
    return floored.strftime("%Y-%m-%dT%H:%M:%S") + "+00:00"


def _haversine_m(lat1, lng1, lat2, lng2):
    """Great-circle distance in meters between two WGS84 points."""
    radius = 6371000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


def _bearing_deg(lat1, lng1, lat2, lng2):
    """Initial bearing in degrees from point 1 to point 2."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dlambda = math.radians(lng2 - lng1)
    y = math.sin(dlambda) * math.cos(phi2)
    x = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(dlambda)
    theta = math.atan2(y, x)
    return (math.degrees(theta) + 360.0) % 360.0


_DIRECTIONS = ["North", "Northeast", "East", "Southeast", "South", "Southwest", "West", "Northwest"]


def _direction_name(bearing):
    return _DIRECTIONS[int(round(bearing / 45)) % 8]


def _format_distance(meters, units):
    """Format a distance in meters following Google Directions text conventions."""
    if units == "metric":
        km = meters / 1000.0
        if km < 0.1:
            return f"{int(round(meters))} m"
        if km < 100:
            return f"{km:.1f} km"
        return f"{int(round(km))} km"
    miles = meters / 1609.344
    if miles < 0.1:
        return f"{int(round(meters * 3.28084))} ft"
    if miles < 100:
        return f"{miles:.1f} mi"
    return f"{int(round(miles))} mi"


def _format_duration(seconds):
    """Format a duration in seconds following Google Directions text conventions."""
    if seconds < 60:
        return "1 min"
    total_minutes = int(round(seconds / 60))
    if total_minutes < 60:
        return "1 min" if total_minutes == 1 else f"{total_minutes} mins"
    hours = total_minutes // 60
    rem = total_minutes % 60
    hour_label = "hour" if hours == 1 else "hours"
    if rem == 0:
        return f"{hours} {hour_label}"
    return f"{hours} {hour_label} {rem} mins"


def _encode_polyline(coords):
    """Encode a list of (lat, lng) tuples into a Google encoded polyline string."""
    out = []
    prev_lat = 0
    prev_lng = 0
    for lat, lng in coords:
        lat5 = int(round(lat * 1e5))
        lng5 = int(round(lng * 1e5))
        dlat = lat5 - prev_lat
        dlng = lng5 - prev_lng
        prev_lat = lat5
        prev_lng = lng5
        for delta in (dlat, dlng):
            value = delta << 1
            if delta < 0:
                value = ~value
            while value >= 0x20:
                out.append(chr((0x20 | (value & 0x1f)) + 63))
                value >>= 5
            out.append(chr(value + 63))
    return "".join(out)


def _interpolate(start, end, n=4):
    """Interpolate n points along the straight line between two (lat, lng) tuples."""
    pts = []
    for i in range(n):
        t = i / (n - 1) if n > 1 else 0.0
        lat = start[0] + (end[0] - start[0]) * t
        lng = start[1] + (end[1] - start[1]) * t
        pts.append((lat, lng))
    return pts


def _jwt_token(seed):
    """Deterministic JWT-like flag token {v,m,p,s,n}."""
    n = int(hashlib.sha256(seed.encode("utf-8")).hexdigest()[:8], 16) % 100000
    payload = {"v": 2, "m": 0, "p": 0, "s": 0, "n": n}
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _slot_hash(rid, date_time, party_size):
    """Deterministic unique slot identifier for a rid/date_time/party_size."""
    return hashlib.sha256(f"{rid}|{date_time}|{party_size}".encode("utf-8")).hexdigest()[:20]


def _availability_token(rid, date_time, party_size):
    """Deterministic availability token for an availability response."""
    return _jwt_token(f"avail|{rid}|{date_time}|{party_size}")


def _slot_token(rid, date_time, party_size):
    """Deterministic per-slot token."""
    return _jwt_token(f"slot|{rid}|{date_time}|{party_size}")


_CONF_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _confirmation_number(counter):
    """Derive a deterministic 9-character confirmation number from a counter."""
    n = counter + 271828
    chars = []
    for _ in range(9):
        chars.append(_CONF_ALPHABET[n % len(_CONF_ALPHABET)])
        n //= len(_CONF_ALPHABET)
    return "".join(reversed(chars))


def _to_web_mercator(lat, lng):
    """Convert WGS84 lat/lng to Web Mercator (wkid 102100/3857) x/y."""
    x = lng * 111319.49079327358
    y = math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)) * 6378137.0
    return x, y


def _compute_availability(facility, current_time):
    """Deterministically compute live availability for a facility at a simulated now."""
    if facility.access_type != "Public" or facility.status != "Active" or facility.total_spots is None:
        return None
    total = facility.total_spots
    now = _parse_iso(current_time)
    rng = random.Random(f"ybor-avail|{current_time}|{facility.facility_id}")
    if facility.facility_id == "y5":
        empty = 0
        spaces = 0
        trend = "unknown"
    elif now.weekday() == 5 and now.hour >= 17 and facility.facility_id == "c2":
        empty = 0
        spaces = 0
        trend = "emptying"
    else:
        base = rng.uniform(0.12, 0.55)
        if 17 <= now.hour <= 21:
            base *= 0.8
        empty = int(round(total * base))
        empty = max(0, min(total, empty))
        spaces = int(round(total * rng.uniform(0.05, 0.45)))
        spaces = max(0, min(total, spaces))
        trend = rng.choice(["filling", "steady", "emptying", "unknown"])
    if now.weekday() == 5 and now.hour >= 17 and facility.facility_id in ("c1", "c2", "c3"):
        trend = "emptying"
    return ParkingAvailabilityStatus(
        facility_id=facility.facility_id,
        empty_spots=empty,
        updated_at=_as_utc_z(current_time),
        available=empty > 0,
        availability_trend=trend,
        spaces_available=spaces,
        last_updated=_feed_timestamp(current_time),
    )


_DEFAULT_FACILITIES = {
    "c1": ParkingFacility(
        facility_id="c1", name="Centro Ybor Garage", address="1500 E 5th Ave",
        location_type="Garage", access_type="Public", total_spots=1149, daily_spots=1149, monthly_spots=0,
        full_rate="$2/HR, Daily Max $14", per_hour="$2/HR", max_rate="$14", event_rate=None,
        height="7'6\"", entrance="Access from N 15th St or N 16th St",
        operational_days="Sun-Sat", operational_hours="24 Hours/Day", ev_station="No",
        disabled_spots=45, pay_type="Card/Mobile Pay/Cash", status="Active",
        latitude=27.9618, longitude=-82.4426, last_update=None,
    ),
    "c2": ParkingFacility(
        facility_id="c2", name="Palm Fernando Garage", address="2010 N 13th St",
        location_type="Garage", access_type="Public", total_spots=667, daily_spots=667, monthly_spots=0,
        full_rate="$2/HR, Daily Max $14", per_hour="$2/HR", max_rate="$14", event_rate=None,
        height="8'2\"", entrance="Access from E 8th Ave or E 9th Ave",
        operational_days="Sun-Sat", operational_hours="24 Hours/Day", ev_station="No",
        disabled_spots=30, pay_type="Card/Mobile Pay/Cash", status="Active",
        latitude=27.9666, longitude=-82.4464, last_update=None,
    ),
    "c3": ParkingFacility(
        facility_id="c3", name="Twiggs Garage", address="901 E Twiggs St",
        location_type="Garage", access_type="Public", total_spots=829, daily_spots=829, monthly_spots=0,
        full_rate="$2/HR, Daily Max $14", per_hour="$2/HR", max_rate="$14", event_rate=None,
        height="6'7\"", entrance="Access from E Twiggs St or N Brush St",
        operational_days="Sun-Sat", operational_hours="24 Hours/Day", ev_station="No",
        disabled_spots=25, pay_type="Card/Mobile Pay/Cash", status="Active",
        latitude=27.9522, longitude=-82.4528, last_update=None,
    ),
    "c4": ParkingFacility(
        facility_id="c4", name="Fort Brooke Garage", address="107 N Franklin St",
        location_type="Garage", access_type="Public", total_spots=2512, daily_spots=2512, monthly_spots=0,
        full_rate="$3/HR, Daily Max $18", per_hour="$3/HR", max_rate="$18", event_rate=None,
        height="6'8\"", entrance="Access from E Whiting St, S Franklin St, or S Florida Ave",
        operational_days="Sun-Sat", operational_hours="24 Hours/Day", ev_station="Yes",
        disabled_spots=60, pay_type="Card/Mobile Pay/Cash", status="Active",
        latitude=27.9510, longitude=-82.4575, last_update=None,
    ),
    "c5": ParkingFacility(
        facility_id="c5", name="Pam Iorio Garage", address="301 Channelside Dr",
        location_type="Garage", access_type="Public", total_spots=1418, daily_spots=1418, monthly_spots=0,
        full_rate="$3/HR, Daily Max $18", per_hour="$3/HR", max_rate="$18", event_rate=None,
        height="8'2\"/7'0\"", entrance="Access from S Florida Ave or S Morgan St",
        operational_days="Sun-Sat", operational_hours="24 Hours/Day", ev_station="Yes",
        disabled_spots=40, pay_type="Card/Mobile Pay", status="Active",
        latitude=27.9441, longitude=-82.4469, last_update=None,
    ),
    "c6": ParkingFacility(
        facility_id="c6", name="William F Poe Garage", address="802 N Ashley Dr",
        location_type="Garage", access_type="Public", total_spots=905, daily_spots=905, monthly_spots=0,
        full_rate="$3/HR, Daily Max $18", per_hour="$3/HR", max_rate="$18", event_rate=None,
        height="7'0\"", entrance="Access from N Ashley Dr or W Cass St",
        operational_days="Sun-Sat", operational_hours="24 Hours/Day", ev_station="No",
        disabled_spots=30, pay_type="Card/Mobile Pay/Cash", status="Active",
        latitude=27.9515, longitude=-82.4622, last_update=None,
    ),
    "c7": ParkingFacility(
        facility_id="c7", name="Tampa Convention Center Garage", address="141 E Brorein St",
        location_type="Garage", access_type="Public", total_spots=443, daily_spots=443, monthly_spots=0,
        full_rate="$3/HR, Daily Max $18", per_hour="$3/HR", max_rate="$18", event_rate=None,
        height="6'6\"", entrance="Access from E Brorein St",
        operational_days="Sun-Sat", operational_hours="24 Hours/Day", ev_station="No",
        disabled_spots=15, pay_type="Card/Mobile Pay/Cash", status="Active",
        latitude=27.9406, longitude=-82.4571, last_update=None,
    ),
    "c8": ParkingFacility(
        facility_id="c8", name="Scott Street Lot", address="1301 N Morgan St",
        location_type="Lot", access_type="Public", total_spots=303, daily_spots=303, monthly_spots=0,
        full_rate="$2/HR, Daily Max $14", per_hour="$2/HR", max_rate="$14", event_rate=None,
        height=None, entrance="Access from N Jefferson St or N Morgan St",
        operational_days="Sun-Sat", operational_hours="24 Hours/Day", ev_station="No",
        disabled_spots=10, pay_type="Card/Mobile Pay/Cash", status="Active",
        latitude=27.9581, longitude=-82.4592, last_update=None,
    ),
    "y1": ParkingFacility(
        facility_id="y1", name="Historic Ybor City Lot #3", address="Ybor City",
        location_type="Lot", access_type="Public", total_spots=64, daily_spots=None, monthly_spots=None,
        full_rate="Free", per_hour=None, max_rate=None, event_rate=None,
        height=None, entrance=None,
        operational_days="Sun-Sat", operational_hours="Daylight", ev_station="No",
        disabled_spots=None, pay_type="N/A", status="Active",
        latitude=27.9600, longitude=-82.4430, last_update=None,
    ),
    "y2": ParkingFacility(
        facility_id="y2", name="Historic Ybor City Lot #5", address="Ybor City",
        location_type="Lot", access_type="Public", total_spots=68, daily_spots=None, monthly_spots=None,
        full_rate="Free", per_hour=None, max_rate=None, event_rate=None,
        height=None, entrance=None,
        operational_days="Sun-Sat", operational_hours="Daylight", ev_station="No",
        disabled_spots=None, pay_type="N/A", status="Active",
        latitude=27.9600, longitude=-82.4440, last_update=None,
    ),
    "y3": ParkingFacility(
        facility_id="y3", name="Historic Ybor City Lot #6", address="Ybor City",
        location_type="Lot", access_type="Public", total_spots=73, daily_spots=None, monthly_spots=None,
        full_rate="Free", per_hour=None, max_rate=None, event_rate=None,
        height=None, entrance=None,
        operational_days="Sun-Sat", operational_hours="Daylight", ev_station="No",
        disabled_spots=None, pay_type="N/A", status="Active",
        latitude=27.9600, longitude=-82.4420, last_update=None,
    ),
    "y4": ParkingFacility(
        facility_id="y4", name="Columbia Restaurant Lot", address="2117 E 7th Ave (across street/behind)",
        location_type="Lot", access_type="Customers only/Visitors only", total_spots=108, daily_spots=None, monthly_spots=None,
        full_rate="Free (2 hrs)", per_hour=None, max_rate=None, event_rate=None,
        height=None, entrance=None,
        operational_days="Sun-Sat", operational_hours="Other", ev_station="No",
        disabled_spots=None, pay_type="N/A", status="Active",
        latitude=27.9603, longitude=-82.4378, last_update=None,
    ),
    "y5": ParkingFacility(
        facility_id="y5", name="Tropicana Lot", address="Ybor City",
        location_type="Lot", access_type="Public", total_spots=21, daily_spots=None, monthly_spots=None,
        full_rate=None, per_hour=None, max_rate=None, event_rate=None,
        height=None, entrance=None,
        operational_days="Sun-Sat", operational_hours="Daylight", ev_station="No",
        disabled_spots=None, pay_type="N/A", status="Active",
        latitude=27.9610, longitude=-82.4410, last_update=None,
    ),
    "y6": ParkingFacility(
        facility_id="y6", name="1605 N 15th St Garage", address="1605 N 15th St",
        location_type="Garage", access_type="Public", total_spots=None, daily_spots=None, monthly_spots=None,
        full_rate=None, per_hour=None, max_rate=None, event_rate=None,
        height=None, entrance="Open 24/7, mobile pass",
        operational_days="Sun-Sat", operational_hours="24 Hours/Day", ev_station="No",
        disabled_spots=None, pay_type="Mobile Pay", status="Active",
        latitude=27.9610, longitude=-82.4430, last_update=None,
    ),
}

_DEFAULT_AVAILABILITY = {
    fid: status
    for fid, fac in _DEFAULT_FACILITIES.items()
    for status in [_compute_availability(fac, DEFAULT_CURRENT_TIME)]
    if status is not None
}

_DEFAULT_PLACES = {
    "tpa": Place(id="tpa", name="Tampa International Airport (TPA)", address="4100 George J Bean Pkwy, Tampa, FL 33607", latitude=27.9755, longitude=-82.5332),
    "curtis-hixon": Place(id="curtis-hixon", name="Curtis Hixon Waterfront Park", address="600 N Ashley Dr, Tampa, FL 33602", latitude=27.9511, longitude=-82.4612),
    "union-station": Place(id="union-station", name="Tampa Union Station", address="601 N Nebraska Ave, Tampa, FL 33602", latitude=27.9528, longitude=-82.4523),
    "channelside": Place(id="channelside", name="Florida Aquarium / Channelside", address="701 Channelside Dr, Tampa, FL 33602", latitude=27.9437, longitude=-82.4451),
    "hyde-park": Place(id="hyde-park", name="Hyde Park Village", address="1607 W Snow Ave, Tampa, FL 33606", latitude=27.9325, longitude=-82.4806),
    "centro-ybor": Place(id="centro-ybor", name="Centro Ybor Garage", address="1500 E 5th Ave, Tampa, FL 33605", latitude=27.9618, longitude=-82.4426),
    "columbia": Place(id="columbia", name="Columbia Restaurant - Ybor City", address="2117 E 7th Ave, Tampa, FL 33605", latitude=27.9603, longitude=-82.4378),
}

_DEFAULT_RESTAURANTS = {
    40510: Restaurant(
        id=40510,
        name="Columbia Restaurant - Ybor City",
        address="2117 East 7th Avenue",
        city="Tampa",
        state="FL",
        area="Tampa / Central Florida West",
        postal_code="33605",
        country="US",
        phone="(813) 248-4961",
        lat=27.960263,
        lng=-82.437756,
        price=3,
        price_band_name="$31 to $50",
        rating=4.7,
        review_count=19011,
        cuisines=["Spanish", "Cuban"],
        dining_style="Casual Dining",
        hours_of_operation="Lunch Daily 11:00 am–4:00 pm Dinner Mon–Thu, Sun 4:00 pm–9:00 pm Fri, Sat 4:00 pm–10:00 pm",
        parking_details="Free parking on the street or in one of our two private lots either directly across the street from the restaurant or directly behind the building.",
        dress_code="Casual Dress",
        neighborhood="Tampa",
        cross_street="21st Street",
        url="http://www.columbiarestaurant.com/",
        reserve_url="http://www.opentable.com/single.aspx?rid=40510",
        mobile_reserve_url="http://mobile.opentable.com/opentable/?restId=40510",
    )
}

# ArcGIS layer field metadata: (arcgis_name, model_field, alias, type, length)
_ARCGIS_FIELDS = [
    ("FACILITYID", "facility_id", "Space Identifier", "esriFieldTypeString", 20),
    ("SPACENAME", "name", "Name", "esriFieldTypeString", 100),
    ("FULLADDR", "address", "Full Address", "esriFieldTypeString", 250),
    ("LOCDESC", "location_type", "Location", "esriFieldTypeString", 50),
    ("ACCESSTYPE", "access_type", "Access Type", "esriFieldTypeString", 50),
    ("TOTALSPOT", "total_spots", "Total Spots", "esriFieldTypeSmallInteger", None),
    ("DAILY", "daily_spots", "Daily Spots", "esriFieldTypeInteger", None),
    ("MONTHLY", "monthly_spots", "Monthly Spots", "esriFieldTypeInteger", None),
    ("FULLRATE", "full_rate", "Full Rate", "esriFieldTypeString", 150),
    ("PERHOUR", "per_hour", "Per Hour", "esriFieldTypeString", 50),
    ("MAXRATE", "max_rate", "Max Rate", "esriFieldTypeString", 50),
    ("EVENTRATE", "event_rate", "Event Rate", "esriFieldTypeString", 50),
    ("HEIGHT", "height", "Garage Height", "esriFieldTypeString", 50),
    ("ENTRANCE", "entrance", "Entrance", "esriFieldTypeString", 300),
    ("OPERDAYS", "operational_days", "Operational Days", "esriFieldTypeString", 50),
    ("OPERHOURS", "operational_hours", "Operational Hours", "esriFieldTypeString", 50),
    ("EVSTATION", "ev_station", "EV Charging Stations", "esriFieldTypeString", 50),
    ("DISABLEDSPOTS", "disabled_spots", "Diabled Spots", "esriFieldTypeInteger", None),
    ("PAYTYPE", "pay_type", "Payment Type", "esriFieldTypeString", 50),
    ("STATUS", "status", "Status", "esriFieldTypeString", 50),
    ("LATITUDE", "latitude", "Latitude", "esriFieldTypeDouble", None),
    ("LONGITUDE", "longitude", "Longitude", "esriFieldTypeDouble", None),
    ("LASTUPDATE", "last_update", "Last Update", "esriFieldTypeDate", None),
]
_ARCGIS_BY_NAME = {name: (model_field, alias, ftype, length) for name, model_field, alias, ftype, length in _ARCGIS_FIELDS}
_MODEL_TO_ARCGIS = {model_field: name for name, model_field, _, _, _ in _ARCGIS_FIELDS}


def _compare_numeric(lhs, op, rhs):
    if op == "=":
        return lhs == rhs
    if op in ("<>", "!="):
        return lhs != rhs
    if op == "<":
        return lhs < rhs
    if op == "<=":
        return lhs <= rhs
    if op == ">":
        return lhs > rhs
    if op == ">=":
        return lhs >= rhs
    return False


def _compare_value(value, op, literal):
    if value is None:
        return False
    if op in ("LIKE", "NOT LIKE"):
        lhs = str(value)
        pattern = literal.replace("%", "")
        contains = pattern.lower() in lhs.lower()
        return contains if op == "LIKE" else not contains
    try:
        lhs = float(value)
        rhs = float(literal)
        return _compare_numeric(lhs, op, rhs)
    except (TypeError, ValueError):
        lhs = str(value)
        rhs = literal
        if op == "=":
            return lhs == rhs
        if op in ("<>", "!="):
            return lhs != rhs
        if op == "<":
            return lhs < rhs
        if op == "<=":
            return lhs <= rhs
        if op == ">":
            return lhs > rhs
        if op == ">=":
            return lhs >= rhs
        return False


# Directions helpers --------------------------------------------------------

_SPEEDS = {"driving": 7.15, "walking": 1.4, "bicycling": 4.0, "transit": 6.0}

_PLACE_TYPES = {
    "tpa": ["airport", "point_of_interest", "establishment"],
    "curtis-hixon": ["park", "point_of_interest", "establishment"],
    "union-station": ["train_station", "transit_station", "point_of_interest"],
    "channelside": ["aquarium", "tourist_attraction", "point_of_interest"],
    "hyde-park": ["shopping_mall", "point_of_interest", "establishment"],
    "centro-ybor": ["parking", "point_of_interest", "establishment"],
    "columbia": ["restaurant", "point_of_interest", "establishment"],
}

_STREETS = ["E 7th Ave", "N Nebraska Ave", "E Kennedy Blvd", "S Florida Ave", "N Ashley Dr", "E Twiggs St", "W Platt St", "N Tampa St"]

_ROUTE_SEEDS = {
    ("union-station", "columbia"): {
        "distance_m": 2253,
        "duration_s": 315,
        "traffic_s": 348,
        "summary": "E 7th Ave",
        "steps": [
            {
                "distance_m": 322,
                "duration_s": 45,
                "start": (27.9528, -82.4523),
                "end": (27.9540, -82.4510),
                "html": "Head <b>east</b> on <b>E Twiggs St</b> toward <b>N Nebraska Ave</b>",
                "maneuver": "depart",
            },
            {
                "distance_m": 1931,
                "duration_s": 270,
                "start": (27.9540, -82.4510),
                "end": (27.9603, -82.4378),
                "html": "Turn <b>left</b> onto <b>E 7th Ave</b>",
                "maneuver": "turn-left",
            },
        ],
    },
    ("curtis-hixon", "columbia"): {
        "distance_m": 2897,
        "duration_s": 360,
        "traffic_s": 420,
        "summary": "E 7th Ave",
        "steps": [
            {
                "distance_m": 1200,
                "duration_s": 150,
                "start": (27.9511, -82.4612),
                "end": (27.9540, -82.4510),
                "html": "Head <b>east</b> on <b>E Twiggs St</b> toward <b>N Nebraska Ave</b>",
                "maneuver": "depart",
            },
            {
                "distance_m": 1697,
                "duration_s": 210,
                "start": (27.9540, -82.4510),
                "end": (27.9603, -82.4378),
                "html": "Turn <b>left</b> onto <b>E 7th Ave</b>",
                "maneuver": "turn-left",
            },
        ],
    },
    ("tpa", "columbia"): {
        "distance_m": 15289,
        "duration_s": 1020,
        "traffic_s": 1140,
        "summary": "I-275 N and SR-618 E",
        "steps": [
            {
                "distance_m": 15289,
                "duration_s": 1020,
                "start": (27.9755, -82.5332),
                "end": (27.9603, -82.4378),
                "html": "Head <b>east</b> on <b>SR-618 E</b> toward <b>Tampa</b>",
                "maneuver": "depart",
            },
        ],
    },
}


def _street_for(a, b):
    if b.id == "columbia":
        return "E 7th Ave"
    return _STREETS[(len(a.id) + len(b.id)) % len(_STREETS)]


def _html_instruction(mode, direction, street, dest_name):
    if mode == "walking":
        verb = "Walk"
    elif mode == "bicycling":
        verb = "Bike"
    elif mode == "transit":
        verb = "Take transit"
    else:
        verb = "Head"
    return f"{verb} <b>{direction.lower()}</b> on <b>{street}</b> toward <b>{dest_name}</b>"


def _travel_mode(mode):
    return {"driving": "DRIVING", "walking": "WALKING", "bicycling": "BICYCLING", "transit": "TRANSIT"}[mode]


def _compute_segment(a, b, mode, units, traffic_model="best_guess"):
    """Compute a deterministic route segment between two places."""
    seed = _ROUTE_SEEDS.get((a.id, b.id))
    if seed and mode == "driving":
        dist = seed["distance_m"]
        dur = seed["duration_s"]
        traffic = seed["traffic_s"]
        if traffic_model == "pessimistic":
            traffic = max(dur, int(round(dur * 1.25)))
        elif traffic_model == "optimistic":
            traffic = max(dur, int(round(dur * 0.95)))
        summary = seed["summary"]
        steps = []
        for st in seed["steps"]:
            steps.append({
                "distance": {"text": _format_distance(st["distance_m"], units), "value": st["distance_m"]},
                "duration": {"text": _format_duration(st["duration_s"]), "value": st["duration_s"]},
                "start_location": {"lat": st["start"][0], "lng": st["start"][1]},
                "end_location": {"lat": st["end"][0], "lng": st["end"][1]},
                "html_instructions": st["html"],
                "maneuver": st["maneuver"],
                "polyline": {"points": _encode_polyline(_interpolate(st["start"], st["end"], 3))},
                "travel_mode": "DRIVING",
            })
        return {
            "start": (a.latitude, a.longitude),
            "end": (b.latitude, b.longitude),
            "distance_m": dist,
            "duration_s": dur,
            "traffic_s": traffic,
            "summary": summary,
            "steps": steps,
        }
    dist = _haversine_m(a.latitude, a.longitude, b.latitude, b.longitude)
    if dist < 1:
        dist = 1.0
    dur = max(60, int(round(dist / _SPEEDS[mode])))
    factors = {"best_guess": 1.1, "pessimistic": 1.25, "optimistic": 0.95}
    traffic = max(dur, int(round(dur * factors.get(traffic_model, 1.1))))
    direction = _direction_name(_bearing_deg(a.latitude, a.longitude, b.latitude, b.longitude))
    street = _street_for(a, b)
    step = {
        "distance": {"text": _format_distance(dist, units), "value": int(dist)},
        "duration": {"text": _format_duration(dur), "value": dur},
        "start_location": {"lat": a.latitude, "lng": a.longitude},
        "end_location": {"lat": b.latitude, "lng": b.longitude},
        "html_instructions": _html_instruction(mode, direction, street, b.name),
        "maneuver": "depart",
        "polyline": {"points": _encode_polyline(_interpolate((a.latitude, a.longitude), (b.latitude, b.longitude), 3))},
        "travel_mode": _travel_mode(mode),
    }
    return {
        "start": (a.latitude, a.longitude),
        "end": (b.latitude, b.longitude),
        "distance_m": dist,
        "duration_s": dur,
        "traffic_s": traffic,
        "summary": street,
        "steps": [step],
    }


def _overview_points(segments):
    pts = []
    for seg in segments:
        pts.extend(_interpolate(seg["start"], seg["end"], 4))
    return pts


def _place_address(place):
    addr = place.address
    if not addr.endswith(", USA"):
        addr = addr + ", USA"
    return addr


def _build_route(origin_place, dest_place, segments, include_traffic, units, mode, avoid=None, waypoint_order=None):
    total_distance = sum(s["distance_m"] for s in segments)
    total_duration = sum(s["duration_s"] for s in segments)
    total_traffic = sum(s["traffic_s"] for s in segments)
    if avoid:
        total_duration += 90
        total_traffic += 90
        summary = "local roads"
    else:
        summary = segments[-1]["summary"] if segments else "E 7th Ave"
    steps = []
    for s in segments:
        steps.extend(s["steps"])
    all_lats = [origin_place.latitude, dest_place.latitude]
    all_lngs = [origin_place.longitude, dest_place.longitude]
    for st in steps:
        all_lats.append(st["start_location"]["lat"])
        all_lats.append(st["end_location"]["lat"])
        all_lngs.append(st["start_location"]["lng"])
        all_lngs.append(st["end_location"]["lng"])
    leg = {
        "distance": {"text": _format_distance(total_distance, units), "value": int(total_distance)},
        "duration": {"text": _format_duration(total_duration), "value": int(total_duration)},
        "start_address": _place_address(origin_place),
        "end_address": _place_address(dest_place),
        "start_location": {"lat": origin_place.latitude, "lng": origin_place.longitude},
        "end_location": {"lat": dest_place.latitude, "lng": dest_place.longitude},
        "steps": steps,
    }
    if include_traffic:
        leg["duration_in_traffic"] = {"text": _format_duration(total_traffic), "value": int(total_traffic)}
    return {
        "bounds": {
            "northeast": {"lat": max(all_lats), "lng": max(all_lngs)},
            "southwest": {"lat": min(all_lats), "lng": min(all_lngs)},
        },
        "copyrights": "Map data ©2025 Google",
        "legs": [leg],
        "overview_polyline": {"points": _encode_polyline(_overview_points(segments))},
        "summary": summary,
        "warnings": [],
        "waypoint_order": list(waypoint_order) if waypoint_order is not None else [],
    }


def _directions_error(status, message):
    return {"geocoded_waypoints": [], "routes": [], "status": status, "error_message": message}


def _place_id(pid):
    digest = hashlib.sha1(pid.encode("utf-8")).digest()
    return "ChIJ" + base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def _place_types(pid):
    if pid.startswith("loc:"):
        return ["street_address"]
    return _PLACE_TYPES.get(pid, ["point_of_interest", "establishment"])


class YborCityExcursionScenario(BaseModel):
    """Top-level scenario model holding the complete Ybor City excursion state."""

    current_time: str = Field(default=DEFAULT_CURRENT_TIME, description="Simulated current time (ISO 8601 UTC).")
    parking_facilities: Dict[str, ParkingFacility] = Field(default=_DEFAULT_FACILITIES, description="Static City of Tampa parking facilities keyed by facility_id.")
    parking_availability: Dict[str, ParkingAvailabilityStatus] = Field(default=_DEFAULT_AVAILABILITY, description="Live per-facility availability seeded at the default simulated time.")
    places: Dict[str, Place] = Field(default=_DEFAULT_PLACES, description="Named places usable as Directions origins/destinations.")
    restaurants: Dict[int, Restaurant] = Field(default=_DEFAULT_RESTAURANTS, description="OpenTable restaurant profiles keyed by rid.")
    reservations: Dict[int, Reservation] = Field(default={}, description="Reservations created via the OpenTable booking flow, keyed by reservation id.")
    locked_slots: List[str] = Field(default=[], description="Slot hashes that have been locked by a reservation.")
    next_reservation_id: int = Field(default=1234567, description="Next numeric reservation id to assign at lock.")
    confirmation_counter: int = Field(default=0, description="Counter used to derive unique confirmation numbers.")


DATABASE_SCHEMA = [
    ParkingFacility,
    ParkingAvailabilityStatus,
    Place,
    LatLng,
    Polyline,
    DistanceValue,
    GeocodedWaypoint,
    Bounds,
    Step,
    Leg,
    Route,
    DirectionsResult,
    Restaurant,
    DiningArea,
    AvailabilitySlot,
    DinerLocation,
    Diner,
    CancellationPolicy,
    Reservation,
    YborCityExcursionScenario,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class YborCityExcursionPlanner:
    """Vertically-integrated excursion planning environment for Ybor City, Tampa."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = YborCityExcursionScenario(**config)

    # -- private helpers ----------------------------------------------------

    def _resolve_place(self, query):
        """Resolve a query string to a (Place, fuzzy_match) tuple or None."""
        if query is None:
            return None
        q = str(query).strip()
        if not q:
            return None
        if q.startswith("place_id:"):
            pid = q[len("place_id:"):].strip()
            place = self.config.places.get(pid)
            return (place, False) if place is not None else None
        if q in self.config.places:
            return (self.config.places[q], False)
        ql = q.lower()
        for place in self.config.places.values():
            if place.name.lower() == ql or place.address.lower() == ql:
                return (place, True)
        for place in self.config.places.values():
            if ql in place.name.lower() or ql in place.address.lower() or place.name.lower() in ql:
                return (place, True)
        if "," in q:
            parts = [p.strip() for p in q.split(",")]
            if len(parts) == 2:
                try:
                    lat = float(parts[0])
                    lng = float(parts[1])
                except ValueError:
                    return None
                if -90 <= lat <= 90 and -180 <= lng <= 180:
                    adhoc = Place(
                        id="loc:{0},{1}".format(lat, lng),
                        name="{0}, {1}".format(lat, lng),
                        address="{0}, {1}".format(lat, lng),
                        latitude=lat,
                        longitude=lng,
                    )
                    return (adhoc, False)
        return None

    def _arcgis_attributes(self, facility):
        attrs = {}
        for arcgis_name, (model_field, _, _, _) in _ARCGIS_BY_NAME.items():
            value = getattr(facility, model_field)
            attrs[arcgis_name] = value
            attrs[model_field] = value
        return attrs

    def _validate_out_fields(self, out_fields):
        if not out_fields or out_fields == "*":
            return [name for name, *_ in _ARCGIS_FIELDS]
        names = []
        for part in str(out_fields).split(","):
            part = part.strip()
            if not part:
                continue
            if part in _ARCGIS_BY_NAME:
                names.append(part)
            elif part in _MODEL_TO_ARCGIS:
                names.append(_MODEL_TO_ARCGIS[part])
            else:
                raise ValueError("InvalidQuery")
        if not names:
            raise ValueError("InvalidQuery")
        return names

    def _eval_condition(self, cond, attrs):
        cond = cond.strip()
        m = re.match(
            r"^([A-Za-z_][A-Za-z0-9_]*|\d+)\s*(=|<>|!=|<=|>=|<|>|LIKE|NOT LIKE)\s*(?:'([^']*)'|([^\s]+))\s*$",
            cond,
            re.IGNORECASE,
        )
        if not m:
            raise ValueError("InvalidQuery")
        field = m.group(1)
        op = m.group(2).upper()
        literal = m.group(3) if m.group(3) is not None else m.group(4)
        if literal is None:
            raise ValueError("InvalidQuery")
        if field.isdigit():
            try:
                lhs = float(field)
                rhs = float(literal)
            except ValueError:
                raise ValueError("InvalidQuery")
            return _compare_numeric(lhs, op, rhs)
        if field not in attrs:
            raise ValueError("InvalidQuery")
        return _compare_value(attrs[field], op, literal)

    def _facility_matches(self, where, attrs):
        if not where or not str(where).strip():
            where = "1=1"
        or_groups = re.split(r"\s+OR\s+", str(where), flags=re.IGNORECASE)
        for group in or_groups:
            ands = re.split(r"\s+AND\s+", group, flags=re.IGNORECASE)
            if all(self._eval_condition(cond, attrs) for cond in ands):
                return True
        return False

    def _directory_record(self, restaurant):
        return {
            "id": restaurant.id,
            "name": "Columbia Restaurant",
            "address": "2117 E 7th Ave",
            "city": restaurant.city,
            "state": restaurant.state,
            "area": restaurant.area,
            "postal_code": restaurant.postal_code,
            "country": restaurant.country,
            "phone": "8132484961",
            "lat": restaurant.lat,
            "lng": restaurant.lng,
            "price": restaurant.price,
            "reserve_url": restaurant.reserve_url,
            "mobile_reserve_url": restaurant.mobile_reserve_url,
            "image_url": "https://www.opentable.com/img/restimages/40510.jpg",
        }

    def _restaurant_matches(self, restaurant, rec, name, city, state, zip_code, price):
        if name is not None and str(name).strip():
            n = str(name).strip().lower()
            haystacks = [
                restaurant.name.lower(),
                rec["name"].lower(),
                restaurant.address.lower(),
                rec["address"].lower(),
                " ".join(restaurant.cuisines).lower(),
                restaurant.neighborhood.lower(),
                restaurant.area.lower(),
            ]
            if not any(n in h for h in haystacks):
                return False
        if city is not None and str(city).strip():
            if str(city).strip().lower() != restaurant.city.lower():
                return False
        if state is not None and str(state).strip():
            if str(state).strip().lower() != restaurant.state.lower():
                return False
        if zip_code is not None and str(zip_code).strip():
            if str(zip_code).strip() != restaurant.postal_code:
                return False
        if price is not None:
            if int(price) != restaurant.price:
                return False
        return True

    def _in_service_hours(self, dt):
        hour = dt.hour + dt.minute / 60.0
        if 11 <= hour < 16:
            return True
        if dt.weekday() in (4, 5):
            return 16 <= hour < 22
        return 16 <= hour < 21

    def _make_slot(self, day, minute, rid, party_size):
        slot_dt = day.replace(hour=minute // 60, minute=minute % 60, second=0, microsecond=0)
        dt_str = slot_dt.strftime("%Y-%m-%dT%H:%M")
        return {
            "dateTime": dt_str,
            "available": True,
            "redemptionTier": "GreatDeal",
            "diningAreas": [{"id": "1", "isDefaultArea": True, "availableAttributes": ["default", "outdoor"]}],
            "token": _slot_token(rid, dt_str, party_size),
            "slotHash": _slot_hash(rid, dt_str, party_size),
            "points": 100,
            "type": "Standard",
            "attributes": ["default", "outdoor"],
            "priceAmount": 0,
        }

    def _all_slots_for_day(self, day, rid, party_size):
        slots = []
        for minute in range(11 * 60, 16 * 60, 30):
            slots.append(self._make_slot(day, minute, rid, party_size))
        end_hour = 22 if day.weekday() in (4, 5) else 21
        for minute in range(16 * 60, end_hour * 60, 30):
            slots.append(self._make_slot(day, minute, rid, party_size))
        return slots

    def _availability_response(self, date_time, rid_str, slots, no_times_reasons, party_size):
        token = _availability_token(rid_str, date_time, party_size)
        return {
            "dateTime": date_time,
            "availability": {
                "dateTime": date_time,
                "noTimesReasons": no_times_reasons,
                "minPartySize": 1,
                "maxPartySize": 6,
                "maxDaysInAdvance": 42,
                "id": rid_str,
                "timeslots": slots,
                "dateMessages": [],
                "token": token,
                "hasPremiumTables": False,
                "availabilityToken": token,
            },
            "suggestedAvailability": [],
            "experienceList": {"results": []},
            "hasPremiumTables": False,
            "dayAvailability": {},
        }

    def _waypoint_json(self, place, fuzzy):
        wp = {
            "geocoder_status": "OK",
            "place_id": _place_id(place.id),
            "types": _place_types(place.id),
        }
        if fuzzy:
            wp["partial_match"] = True
        return wp

    def _build_alternative(self, origin_place, dest_place, segments, include_traffic, units, mode):
        route = _build_route(origin_place, dest_place, segments, include_traffic, units, mode)
        route["summary"] = "E 7th Ave via N Nebraska Ave"
        leg = route["legs"][0]
        leg["duration"]["value"] += 60
        leg["duration"]["text"] = _format_duration(leg["duration"]["value"])
        if "duration_in_traffic" in leg:
            leg["duration_in_traffic"]["value"] += 60
            leg["duration_in_traffic"]["text"] = _format_duration(leg["duration_in_traffic"]["value"])
        return route

    # -- tools --------------------------------------------------------------

    @tool
    def query_parking_facilities(self, where: str = "1=1", out_fields: str = "*", order_by_fields: str = None, result_record_count: int = 2000, return_geometry: bool = True) -> dict:
        """Query the City of Tampa 'Garages and Lots' FeatureServer layer 1.

        Args:
            where: ArcGIS SQL-ish where expression, e.g. "SPACENAME LIKE '%Ybor%'".
            out_fields: Comma-separated field names to return, or "*".
            order_by_fields: Optional "FIELD [ASC|DESC]" ordering.
            result_record_count: Maximum features to return (capped at 2000).
            return_geometry: Whether to include Web-Mercator point geometry.

        Returns:
            An ArcGIS FeatureSet JSON dict, or a 400 error dict for invalid queries.
        """
        try:
            count = max(0, min(int(result_record_count if result_record_count is not None else 2000), 2000))
            field_names = self._validate_out_fields(out_fields)
            matching = []
            for fac in sorted(self.config.parking_facilities.values(), key=lambda f: f.facility_id):
                attrs = self._arcgis_attributes(fac)
                if self._facility_matches(where, attrs):
                    matching.append(fac)
            if order_by_fields:
                m = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*(ASC|DESC)?\s*$", order_by_fields, re.IGNORECASE)
                if not m:
                    raise ValueError("InvalidQuery")
                sort_field = m.group(1)
                descending = (m.group(2) or "ASC").upper() == "DESC"
                if sort_field in _MODEL_TO_ARCGIS:
                    sort_field = _MODEL_TO_ARCGIS[sort_field]
                if sort_field not in _ARCGIS_BY_NAME:
                    raise ValueError("InvalidQuery")
                model_field = _ARCGIS_BY_NAME[sort_field][0]

                def _numkey(v):
                    try:
                        return (0, float(v))
                    except (TypeError, ValueError):
                        return (1, str(v))

                non_none = [f for f in matching if getattr(f, model_field) is not None]
                none_items = [f for f in matching if getattr(f, model_field) is None]
                non_none.sort(key=lambda f: _numkey(getattr(f, model_field)), reverse=descending)
                matching = non_none + none_items
        except (ValueError, TypeError):
            return {"error": {"code": 400, "message": "InvalidQuery"}}
        exceeded = len(matching) > count
        features = []
        for fac in matching[:count]:
            attrs = {}
            for name in field_names:
                model_field = _ARCGIS_BY_NAME[name][0]
                attrs[name] = getattr(fac, model_field)
            feature = {"attributes": attrs}
            if return_geometry:
                x, y = _to_web_mercator(fac.latitude, fac.longitude)
                feature["geometry"] = {"x": x, "y": y}
            features.append(feature)
        fields_out = []
        for name in field_names:
            _, alias, ftype, length = _ARCGIS_BY_NAME[name]
            field_spec = {"name": name, "alias": alias, "type": ftype}
            if length is not None:
                field_spec["length"] = length
            fields_out.append(field_spec)
        return {
            "objectIdFieldName": "OBJECTID",
            "globalIdFieldName": "GlobalID",
            "geometryType": "esriGeometryPoint",
            "spatialReference": {"wkid": 102100, "latestWkid": 3857},
            "fields": fields_out,
            "features": features,
            "exceededTransferLimit": exceeded,
        }

    @tool
    def check_parking_availability(self, facility_ids: list) -> dict:
        """Fetch live availability for one or more parking facilities (TomTom-style).

        Args:
            facility_ids: One or more ParkingFacility facility_ids to query.

        Returns:
            A per-facility TomTom availability object (or a list of them when
            multiple ids are requested), or a 400/403 error dict.
        """
        if facility_ids is None:
            return {"error": {"code": 400, "message": "parkingAvailability id unknown or access denied"}}
        if isinstance(facility_ids, str):
            facility_ids = [facility_ids]
        if not facility_ids:
            return {"error": {"code": 400, "message": "parkingAvailability id unknown or access denied"}}
        results = []
        for fid in facility_ids:
            facility = self.config.parking_facilities.get(fid)
            if facility is None:
                return {"error": {"code": 400, "message": "parkingAvailability id unknown or access denied"}}
            status = _compute_availability(facility, self.config.current_time)
            if status is None:
                return {"error": {"code": 403, "message": "parkingAvailability id unknown or access denied"}}
            results.append({
                "statuses": [{
                    "current": {
                        "emptySpots": status.empty_spots,
                        "updatedAt": status.updated_at,
                        "available": status.available,
                        "availabilityTrend": status.availability_trend,
                    }
                }],
                "parkingAvailability": fid,
            })
        if len(results) == 1:
            return results[0]
        return results

    @tool
    def get_parking_feed(self) -> dict:
        """Return the ParkWhiz-style availability feed.

        Returns:
            A dict with locations[] (public facilities and spots available in the
            upcoming hour) and a feed-level last_updated timestamp.
        """
        locations = []
        for fac in sorted(self.config.parking_facilities.values(), key=lambda f: f.facility_id):
            if fac.access_type != "Public":
                continue
            status = _compute_availability(fac, self.config.current_time)
            spaces = 0 if status is None else status.spaces_available
            locations.append({"id": fac.facility_id, "spaces_available": spaces})
        return {"locations": locations, "last_updated": _feed_timestamp(self.config.current_time)}

    @tool
    def get_directions(self, origin: str, destination: str, mode: str = "driving", departure_time: str = None, traffic_model: str = "best_guess", units: str = None, alternatives: bool = False, avoid: str = None, waypoints: str = None) -> dict:
        """Compute directions between an origin and destination (Google Directions style).

        Args:
            origin: Origin (place id, place_id: prefix, address, or lat,lng).
            destination: Destination in the same accepted forms.
            mode: Travel mode: driving (default), walking, bicycling, transit.
            departure_time: 'now' or a future epoch-seconds string; enables duration_in_traffic for driving.
            traffic_model: best_guess (default), pessimistic, or optimistic; only valid with departure_time.
            units: metric or imperial.
            alternatives: Whether to return an alternative route.
            avoid: Pipe-separated features to avoid (tolls, highways, ferries).
            waypoints: Pipe-separated locations; 'via:' prefix avoids stopover; 'optimize:true' allowed.

        Returns:
            A DirectionsResult dict, or a non-OK status dict with an empty routes array.
        """
        if mode not in ("driving", "walking", "bicycling", "transit"):
            return _directions_error("INVALID_REQUEST", "Invalid request")
        if units is not None and units not in ("metric", "imperial"):
            return _directions_error("INVALID_REQUEST", "Invalid request")
        if traffic_model not in ("best_guess", "pessimistic", "optimistic"):
            return _directions_error("INVALID_REQUEST", "Invalid request")
        if not origin or not destination:
            return _directions_error("INVALID_REQUEST", "Invalid request")

        has_departure = departure_time is not None and str(departure_time).strip() != ""
        if has_departure:
            dt_arg = str(departure_time).strip()
            if dt_arg.lower() == "now":
                departure_dt = _parse_iso(self.config.current_time)
            else:
                try:
                    ts = int(dt_arg)
                    departure_dt = datetime.datetime.fromtimestamp(ts, tz=datetime.timezone.utc)
                except (ValueError, OverflowError):
                    return _directions_error("INVALID_REQUEST", "Invalid request")
            now_dt = _parse_iso(self.config.current_time)
            if mode == "driving" and departure_dt < now_dt:
                return _directions_error("INVALID_REQUEST", "Invalid request")
        else:
            if traffic_model != "best_guess":
                return _directions_error("INVALID_REQUEST", "Invalid request")

        optimize = False
        waypoint_list = []
        if waypoints:
            parts = [p for p in str(waypoints).split("|") if p.strip()]
            if parts and parts[0].strip() == "optimize:true":
                optimize = True
                parts = parts[1:]
            if len(parts) > 25:
                return _directions_error("MAX_WAYPOINTS_EXCEEDED", "Too many waypoints")
            for wp in parts:
                wp = wp.strip()
                via = wp.startswith("via:")
                loc = wp[4:] if via else wp
                waypoint_list.append((via, loc))

        resolved_origin = self._resolve_place(origin)
        resolved_dest = self._resolve_place(destination)
        if resolved_origin is None or resolved_dest is None:
            return _directions_error("NOT_FOUND", "The provided origin or destination could not be found")
        origin_place, origin_fuzzy = resolved_origin
        dest_place, dest_fuzzy = resolved_dest

        resolved_waypoints = []
        for via, loc in waypoint_list:
            r = self._resolve_place(loc)
            if r is None:
                return _directions_error("NOT_FOUND", "The provided origin or destination could not be found")
            resolved_waypoints.append((via, r[0]))

        if (origin_place.latitude == dest_place.latitude and origin_place.longitude == dest_place.longitude) and not resolved_waypoints:
            return _directions_error("ZERO_RESULTS", "No route found")

        has_stopover = any(not via for via, _ in resolved_waypoints)
        include_traffic = mode == "driving" and has_departure and not has_stopover

        path = [origin_place] + [wp for _, wp in resolved_waypoints] + [dest_place]
        segments = []
        for i in range(len(path) - 1):
            segments.append(_compute_segment(path[i], path[i + 1], mode, units, traffic_model))

        waypoint_order = []
        if optimize and resolved_waypoints:
            ordered = sorted(
                range(len(resolved_waypoints)),
                key=lambda i: _haversine_m(
                    origin_place.latitude, origin_place.longitude,
                    resolved_waypoints[i][1].latitude, resolved_waypoints[i][1].longitude,
                ),
            )
            waypoint_order = list(ordered)

        routes = [_build_route(origin_place, dest_place, segments, include_traffic, units, mode, avoid, waypoint_order)]
        if alternatives:
            routes.append(self._build_alternative(origin_place, dest_place, segments, include_traffic, units, mode))

        geocoded = [self._waypoint_json(origin_place, origin_fuzzy)]
        for _, wp in resolved_waypoints:
            geocoded.append(self._waypoint_json(wp, False))
        geocoded.append(self._waypoint_json(dest_place, dest_fuzzy))

        return {
            "geocoded_waypoints": geocoded,
            "routes": routes,
            "status": "OK",
        }

    @tool
    def get_restaurant(self, rid: int) -> dict:
        """Return the OpenTable directory record for a restaurant id.

        Args:
            rid: OpenTable restaurant id; Columbia = 40510.

        Returns:
            The directory record dict, or a 404 error dict for an unknown rid.
        """
        restaurant = self.config.restaurants.get(rid)
        if restaurant is None:
            return {"error": {"code": 404, "message": "Restaurant not found"}}
        return self._directory_record(restaurant)

    @tool
    def search_restaurants(self, name: str = None, city: str = None, state: str = None, zip: str = None, price: int = None, page: int = 1, per_page: int = 25) -> dict:
        """Search the OpenTable restaurant directory by filters.

        Args:
            name: Restaurant name filter.
            city: City filter, e.g. 'Tampa'.
            state: State code filter, e.g. 'FL'.
            zip: Postal code filter, e.g. '33605'.
            price: Price band filter 1-4.
            page: Page number, 1-based.
            per_page: Results per page; one of 5,10,15,25,50,100.

        Returns:
            A paginated envelope {count, per_page, current_page, restaurants[]},
            or a 400 error dict when no filter is supplied or per_page is invalid.
        """
        if name is None and city is None and state is None and zip is None and price is None:
            return {"error": {"code": 400, "message": "at least one filter required"}}
        if per_page not in (5, 10, 15, 25, 50, 100):
            return {"error": {"code": 400, "message": "invalid per_page"}}
        if page is None or page < 1:
            return {"error": {"code": 400, "message": "invalid page"}}
        matches = []
        for restaurant in self.config.restaurants.values():
            rec = self._directory_record(restaurant)
            if self._restaurant_matches(restaurant, rec, name, city, state, zip, price):
                matches.append(rec)
        matches.sort(key=lambda r: r["id"])
        count = len(matches)
        start = (page - 1) * per_page
        end = start + per_page
        return {
            "count": count,
            "per_page": per_page,
            "current_page": page,
            "restaurants": matches[start:end],
        }

    @tool
    def get_restaurant_availability(self, rids: list = None, date_time: str = None, party_size: int = 2, force_next_available: str = "true", include_next_available: bool = True, availability_token: str = "", request_ticket: str = "true", allow_pop: bool = True, include_offers: bool = True, request_premium: str = "true", request_date_messages: bool = True, request_attribute_tables: str = "true") -> dict:
        """Query OpenTable availability for one or more restaurant ids.

        Args:
            rids: Restaurant ids to check, e.g. ['40510'].
            date_time: Requested seating time, 'yyyy-MM-ddTHH:mm'.
            party_size: Number of diners, 1-6.
            force_next_available: Whether to force next available result.
            include_next_available: Whether to include the next available suggestion.
            availability_token: Availability token from a previous response.
            request_ticket: Request ticket flag.
            allow_pop: Allow pop (premium/offers) flag.
            include_offers: Include offers flag.
            request_premium: Request premium tables flag.
            request_date_messages: Request date messages flag.
            request_attribute_tables: Request attribute tables flag.

        Returns:
            The OpenTable availability envelope dict, or a 404 error for an unknown rid.
        """
        if rids is None or date_time is None:
            return {"error": {"code": 400, "message": "rids and dateTime required"}}
        if isinstance(rids, str):
            rids = [rids]
        if not rids:
            return {"error": {"code": 400, "message": "rids and dateTime required"}}
        for rid_str in rids:
            try:
                rid_int = int(rid_str)
            except (TypeError, ValueError):
                return {"error": {"code": 404, "message": "Restaurant not found"}}
            if rid_int not in self.config.restaurants:
                return {"error": {"code": 404, "message": "Restaurant not found"}}
        rid = int(rids[0])
        rid_str = str(rids[0])
        try:
            dt = _parse_iso(date_time)
        except (ValueError, TypeError):
            return self._availability_response(date_time, rid_str, [], ["NoTimesExist"], party_size)
        now_dt = _parse_iso(self.config.current_time)
        days_ahead = (dt.date() - now_dt.date()).days
        if party_size < 1 or party_size > 6 or days_ahead > 42 or not self._in_service_hours(dt):
            return self._availability_response(date_time, rid_str, [], ["NoTimesExist"], party_size)
        slots = self._all_slots_for_day(dt, rid, party_size)
        return self._availability_response(date_time, rid_str, slots, [], party_size)

    @tool
    def lock_reservation(self, rid: int, date_time: str, party_size: int, hash: str, dining_area_id: str = "1", table_attribute: str = "default") -> dict:
        """Lock an availability slot so it is guaranteed for the party.

        Args:
            rid: Restaurant id; Columbia = 40510.
            date_time: Seating time to lock, 'yyyy-MM-ddTHH:mm'.
            party_size: Number of diners, 1-6.
            hash: slot_hash from the chosen AvailabilitySlot.
            dining_area_id: Dining area id from the slot's diningAreas.
            table_attribute: Table attribute, e.g. 'default'.

        Returns:
            The lock body dict, or a refusal dict for an invalid/already-locked slot.
        """
        if rid not in self.config.restaurants:
            return {"error": {"code": 404, "message": "Restaurant not found"}}
        try:
            dt = _parse_iso(date_time)
        except (ValueError, TypeError):
            return {"error": "invalid slot hash"}
        now_dt = _parse_iso(self.config.current_time)
        days_ahead = (dt.date() - now_dt.date()).days
        if party_size < 1 or party_size > 6 or days_ahead > 42 or not self._in_service_hours(dt):
            return {"error": "invalid slot hash"}
        expected = _slot_hash(rid, date_time, party_size)
        if hash != expected:
            return {"error": "invalid slot hash"}
        if hash in self.config.locked_slots:
            return {"error": "slot locked by another party"}
        reservation_id = self.config.next_reservation_id
        self.config.next_reservation_id += 1
        cutoff = (dt - datetime.timedelta(days=2)).replace(hour=17, minute=0, second=0, microsecond=0)
        cutoff_str = cutoff.strftime("%Y-%m-%dT%H:%M")
        reservation = Reservation(
            id=reservation_id,
            rid=rid,
            confirmation_number="",
            date_time=date_time,
            party_size=party_size,
            status="locked",
            offer_lock_id="0",
            credit_card_cancellation_policy=CancellationPolicy(cancellable=True, cancellationCutoffDate=cutoff_str),
            occasions=["birthday", "anniversary", "date", "special_occasion", "business_meal"],
            lock_id=str(reservation_id),
            slot_availability_token="",
            hash=hash,
            diner=Diner(),
        )
        self.config.reservations[reservation_id] = reservation
        self.config.locked_slots.append(hash)
        return {
            "id": reservation_id,
            "rid": "40510",
            "date": date_time,
            "partySize": party_size,
            "offerLockId": "0",
            "stripeKey": "pk_live_<STRIPEKEY>",
            "creditCardCancellationPolicy": {
                "cancellable": True,
                "cancellationCutoffDate": cutoff_str,
            },
            "occasions": ["birthday", "anniversary", "date", "special_occasion", "business_meal"],
        }

    @tool
    def create_reservation(self, rid: int, lock_id: str, slot_availability_token: str, hash: str, party_size: int, date_time: str, diner_id: str, number: str, notes: str = "", country_id: str = "US", gpid: str = None, location: dict = None, reward_tier: str = "GreatDeal", dining_area_id: str = "1", table_attribute: str = "default", occasions: list = None) -> dict:
        """Confirm a locked reservation into a booked reservation with diner details.

        Args:
            rid: Restaurant id; Columbia = 40510.
            lock_id: Lock id obtained from lock_reservation.
            slot_availability_token: availabilityToken from the chosen timeslot's availability response.
            hash: slot_hash from the chosen AvailabilitySlot.
            party_size: Number of diners, must match the locked reservation, 1-6.
            date_time: Seating time, must match the locked reservation.
            diner_id: Diner identifier.
            number: Diner phone number.
            notes: Free-text notes for the restaurant.
            country_id: Country code, 'US'.
            gpid: Optional global profile id.
            location: Diner location {latitude, longitude}.
            reward_tier: Reward tier, e.g. 'GreatDeal'.
            dining_area_id: Dining area id from the slot's diningAreas.
            table_attribute: Table attribute, e.g. 'default'.
            occasions: Optional occasion tags.

        Returns:
            The confirmed reservation dict, or a refusal dict leaving state unchanged.
        """
        try:
            lock_int = int(lock_id)
        except (TypeError, ValueError):
            return {"error": "invalid lockId or slotAvailabilityToken"}
        reservation = self.config.reservations.get(lock_int)
        if reservation is None:
            return {"error": "invalid lockId or slotAvailabilityToken"}
        if reservation.rid != rid or reservation.status != "locked":
            return {"error": "invalid lockId or slotAvailabilityToken"}
        if reservation.hash != hash or reservation.date_time != date_time or reservation.party_size != party_size:
            return {"error": "invalid lockId or slotAvailabilityToken"}
        expected_token = _availability_token(str(rid), date_time, party_size)
        if slot_availability_token != expected_token:
            return {"error": "invalid lockId or slotAvailabilityToken"}
        if not diner_id or not number:
            return {"error": "dinerId and number are required"}
        loc_model = None
        if location is not None and isinstance(location, dict):
            try:
                loc_model = DinerLocation(
                    latitude=float(location.get("latitude")),
                    longitude=float(location.get("longitude")),
                )
            except (TypeError, ValueError):
                loc_model = None
        reservation.diner = Diner(
            diner_id=str(diner_id),
            number=str(number),
            notes=notes or "",
            country_id=country_id or "US",
            gpid=gpid,
            location=loc_model,
        )
        reservation.slot_availability_token = slot_availability_token
        reservation.status = "confirmed"
        confirmation = _confirmation_number(self.config.confirmation_counter)
        self.config.confirmation_counter += 1
        reservation.confirmation_number = confirmation
        return {
            "id": reservation.id,
            "rid": str(reservation.rid),
            "confirmation_number": confirmation,
            "dateTime": reservation.date_time,
            "partySize": reservation.party_size,
            "status": "confirmed",
        }

    @tool
    def cancel_reservation(self, rid: int, confirmation_number: str) -> dict:
        """Cancel a confirmed reservation by confirmation number.

        Args:
            rid: Restaurant id; Columbia = 40510.
            confirmation_number: Guest-facing confirmation number from create_reservation.

        Returns:
            An empty success dict, or a 404 error dict for an unknown/non-confirmed reservation.
        """
        found = None
        for res_id in sorted(self.config.reservations.keys()):
            res = self.config.reservations[res_id]
            if res.rid == rid and res.confirmation_number == confirmation_number:
                found = res
                break
        if found is None or found.status != "confirmed":
            return {"error": {"code": 404, "message": "reservation not found"}}
        found.status = "cancelled"
        return {}

    @tool
    def plan_saturday_stroll(self, origin: str, reservation_date_time: str, party_size: int = 2) -> dict:
        """Compute the deterministic Saturday-stroll advisory tying the three surfaces together.

        Args:
            origin: Starting place id or address for the drive to the Columbia.
            reservation_date_time: Booked seating time at the Columbia, 'yyyy-MM-ddTHH:mm'.
            party_size: Party size used for the advisory.

        Returns:
            A suggestion dict with recommended departure time and parking, or a
            NOT_FOUND/INVALID_REQUEST refusal.
        """
        resolved = self._resolve_place(origin)
        if resolved is None:
            return {"status": "NOT_FOUND", "error_message": "origin not found"}
        origin_place, _ = resolved
        columbia_place = self.config.places.get("columbia")
        if columbia_place is None:
            return {"status": "NOT_FOUND", "error_message": "destination not found"}
        try:
            reservation_dt = _parse_iso(reservation_date_time)
        except (ValueError, TypeError):
            return {"status": "INVALID_REQUEST", "error_message": "invalid reservation date time"}
        segment = _compute_segment(origin_place, columbia_place, "driving", "imperial")
        duration = segment["duration_s"]
        departure_dt = reservation_dt - datetime.timedelta(seconds=duration + 900)
        c1 = self.config.parking_facilities.get("c1")
        return {
            "reservation_date_time": reservation_date_time,
            "origin": origin,
            "destination": "columbia",
            "drive_duration_seconds": duration,
            "drive_duration_text": _format_duration(duration),
            "parking_walk_buffer_minutes": 15,
            "recommended_departure_time": departure_dt.strftime("%Y-%m-%dT%H:%M:%S"),
            "recommended_parking": {
                "facility_id": "c1",
                "name": c1.name if c1 else "Centro Ybor Garage",
                "total_spots": c1.total_spots if c1 else 1149,
                "full_rate": c1.full_rate if c1 else "$2/HR, Daily Max $14",
            },
            "note": "suggestion",
        }


TOOL_CLASS = YborCityExcursionPlanner
