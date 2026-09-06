import math
from datetime import datetime, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

class MemberPhoto(BaseModel):
    """Profile or event photo URL object."""
    base_url: Optional[str] = Field(default=None, description="Base URL of the photo.")


class Member(BaseModel):
    """A Meetup member (identity of the phone owner or another hiker)."""
    id: str = Field(..., description="Unique member id, e.g. 'm-103'.")
    name: str = Field(..., description="Display name.")
    email: Optional[str] = Field(default=None, description="Email; present only on the self member.")
    bio: str = Field(default="", description="Profile bio, empty string when unset.")
    member_url: Optional[str] = Field(default=None, description="Profile URL (memberUrl).")
    member_photo: Optional[MemberPhoto] = Field(default=None, description="Profile photo {base_url} or null.")
    organized_group_count: int = Field(default=0, ge=0, description="Number of groups the member organizes.")
    is_organizer: bool = Field(default=False, description="Self-only; true if the member organizes any group.")
    is_leader: bool = Field(default=False, description="Self-only; true if the member is a group leader.")
    is_member_plus_subscriber: bool = Field(default=False, description="Self-only Meetup membership subscription flag.")
    is_pro_organizer: bool = Field(default=False, description="Self-only Meetup Pro organizer flag.")
    city: Optional[str] = Field(default=None, description="Self-only city, nullable.")
    country: Optional[str] = Field(default=None, description="Self-only country code, nullable.")
    state: Optional[str] = Field(default=None, description="Self-only state or province, nullable.")
    lat: Optional[float] = Field(default=None, description="Self-only latitude, nullable.")
    lon: Optional[float] = Field(default=None, description="Self-only longitude, nullable.")
    start_date: Optional[str] = Field(default=None, description="Self-only member start date (ISO-8601).")
    preferred_locale: Optional[str] = Field(default=None, description="Self-only preferred locale, e.g. 'en-US'.")


class Organizer(BaseModel):
    """Lead organizer object embedded in a Group."""
    id: str = Field(..., description="Member id of the organizer.")
    name: str = Field(..., description="Display name of the organizer.")


class GroupMemberCount(BaseModel):
    """Total member count inside Group stats."""
    all: int = Field(default=0, ge=0, description="Total member count.")


class GroupStats(BaseModel):
    """Group membership statistics."""
    member_count: GroupMemberCount = Field(default_factory=GroupMemberCount, description="Member count breakdown.")


class TopicCategory(BaseModel):
    """Meetup topic category embedded in a Group."""
    id: str = Field(..., description="Category id.")
    name: str = Field(..., description="Category name, e.g. Outdoors & Adventure.")


class GroupPhoto(BaseModel):
    """Group key photo URL object."""
    base_url: Optional[str] = Field(default=None, description="Photo base URL.")


class Group(BaseModel):
    """The Hill Country Trailblazers club and canonical URL-name-keyed container."""
    id: str = Field(..., description="Unique group id.")
    name: str = Field(..., description="Club name.")
    description: str = Field(default="", description="Markdown club description.")
    urlname: str = Field(..., description="Unique URL slug and canonical lookup key.")
    link: str = Field(default="", description="Group URL.")
    city: str = Field(default="", description="Group city.")
    state: str = Field(default="", description="Group state or province code.")
    country: str = Field(default="", description="Group country code.")
    timezone: str = Field(default="", description="Group timezone, e.g. 'America/Chicago'.")
    founded_date: str = Field(default="", description="ISO-8601 founding datetime.")
    stats: GroupStats = Field(default_factory=GroupStats, description="Group statistics.")
    organizer: Organizer = Field(default_factory=lambda: Organizer(id="", name=""), description="Lead organizer.")
    key_group_photo: Optional[GroupPhoto] = Field(default=None, description="Key group photo {base_url} or null.")
    topic_category: TopicCategory = Field(default_factory=lambda: TopicCategory(id="", name=""), description="Topic category.")
    events_total_count: int = Field(default=0, ge=0, description="All events ever published (events.totalCount).")
    lat: float = Field(default=0.0, description="Group latitude anchor used by group search.")
    lon: float = Field(default=0.0, description="Group longitude anchor used by group search.")


class Venue(BaseModel):
    """Physical meeting location of a hike (state park or trailhead)."""
    id: str = Field(..., description="Venue id, e.g. 'v1'.")
    name: str = Field(..., description="Venue name.")
    address: str = Field(default="", description="Street address.")
    city: str = Field(default="", description="City.")
    state: str = Field(default="", description="State or province code.")
    postal_code: str = Field(default="", description="Postal code.")
    country: str = Field(default="", description="Country code.")
    lat: float = Field(default=0.0, description="Latitude.")
    lon: float = Field(default=0.0, description="Longitude.")
    venue_type: str = Field(default="", description="Venue type, e.g. park, trailhead, or preserve.")


class EventGroupRef(BaseModel):
    """Hosting group reference embedded in an Event."""
    id: str = Field(..., description="Group id.")
    name: str = Field(..., description="Group name.")
    urlname: str = Field(..., description="Group urlname.")


class FeeRefundPolicy(BaseModel):
    """Refund policy inside fee settings."""
    notes: str = Field(default="", description="Refund policy notes.")
    days: int = Field(default=0, ge=0, description="Refund window in days.")


class FeeSettings(BaseModel):
    """Event fee settings (free hikes have required=false)."""
    required: bool = Field(default=False, description="Whether a fee is required.")
    amount: str = Field(default="0", description="Fee amount as a string.")
    currency: str = Field(default="USD", description="Fee currency.")
    accepts: str = Field(default="none", description="Accepted payment type.")
    refund_policy: FeeRefundPolicy = Field(default_factory=FeeRefundPolicy, description="Refund policy.")


class EventPhoto(BaseModel):
    """Featured event photo URL object."""
    base_url: Optional[str] = Field(default=None, description="Event photo base URL.")


class RsvpAggregate(BaseModel):
    """RSVP aggregation shown on event nodes."""
    total_count: int = Field(default=0, ge=0, description="Total number of RSVP records for the event.")


class MemberSummary(BaseModel):
    """Compact member object embedded in an RSVP record."""
    id: str = Field(..., description="Member id.")
    name: str = Field(..., description="Display name.")
    bio: str = Field(default="", description="Profile bio.")
    member_url: Optional[str] = Field(default=None, description="Profile URL.")
    member_photo: Optional[MemberPhoto] = Field(default=None, description="Profile photo.")
    organized_group_count: int = Field(default=0, ge=0, description="Number of groups the member organizes.")


class RsvpRecord(BaseModel):
    """A member's signup record for one event."""
    id: str = Field(..., description="Compound RSVP id, e.g. 'rsvp-7001-m103!chp'.")
    member: MemberSummary = Field(..., description="The member who RSVPed.")
    guests_count: int = Field(default=0, ge=0, description="Number of guests; non-zero only for status yes.")
    status: str = Field(..., description="RSVP response: yes, no, or waitlist.")


class Event(BaseModel):
    """A scheduled hike on the club calendar."""
    id: str = Field(..., description="Unique event id.")
    title: str = Field(..., description="Hike title.")
    description: str = Field(default="", description="Markdown hike description.")
    event_url: str = Field(default="", description="Event URL.")
    created_time: str = Field(default="", description="ISO-8601 creation datetime.")
    status: str = Field(..., description="Lifecycle status: ACTIVE, PAST, CANCELLED, or DRAFT.")
    date_time: str = Field(..., description="ISO-8601 start time with UTC offset.")
    duration: str = Field(default="", description="ISO-8601 duration.")
    group: EventGroupRef = Field(..., description="Hosting group.")
    venues: List[Venue] = Field(default_factory=list, description="Meeting locations.")
    featured_event_photo: Optional[EventPhoto] = Field(default=None, description="Featured event photo {base_url} or null.")
    rsvps: RsvpAggregate = Field(default_factory=RsvpAggregate, description="RSVP aggregation (total count).")
    fee_settings: Optional[FeeSettings] = Field(default=None, description="Fee settings or null for free hikes.")
    capacity: int = Field(default=0, ge=0, description="Maximum number of going RSVPs.")
    waitlisting_enabled: bool = Field(default=False, description="Whether waitlisting is enabled at capacity.")
    rsvp_close_time: str = Field(default="", description="ISO-8601 instant after which RSVPs are closed.")
    rsvp_edges: List[RsvpRecord] = Field(default_factory=list, description="RSVP records for this event.")


class Membership(BaseModel):
    """A member's association and role within the club."""
    id: str = Field(..., description="Member id, equal to Member.id.")
    name: str = Field(..., description="Display name.")
    member_url: Optional[str] = Field(default=None, description="Profile URL.")
    member_photo_base_url: Optional[str] = Field(default=None, description="Profile photo base URL, nullable.")
    status: str = Field(..., description="Membership status: ACTIVE or LEADER.")
    role: str = Field(..., description="Group role: ORGANIZER, COORGANIZER, or MEMBER.")
    join_time: str = Field(default="", description="ISO-8601 join datetime.")
    last_access_time: str = Field(default="", description="ISO-8601 last access datetime.")


# ---------------------------------------------------------------------------
# Default seed data
# ---------------------------------------------------------------------------

def _default_member() -> Member:
    """The authenticated phone owner (self)."""
    return Member(
        id="m-103",
        name="Priya Nair",
        email="priya.nair@example.com",
        bio="Weekend hiker, loves Hill Country canyons.",
        member_url="https://www.meetup.com/members/103",
        member_photo=MemberPhoto(base_url="https://secure-content.meetupstatic.com/images/classic-events/"),
        organized_group_count=1,
        is_organizer=False,
        is_leader=False,
        is_member_plus_subscriber=False,
        is_pro_organizer=False,
        city="Austin",
        country="us",
        state="TX",
        lat=30.2672,
        lon=-97.7431,
        start_date="2019-04-02T15:00:00.000Z",
        preferred_locale="en-US",
    )


def _default_venues() -> Dict[str, Venue]:
    """Real Texas Hill Country park and trailhead venues, keyed by venue id."""
    return {
        "v1": Venue(
            id="v1", name="Pedernales Falls State Park", address="2585 Park Road 6026",
            city="Johnson City", state="TX", postal_code="78636", country="us",
            lat=30.308054, lon=-98.257649, venue_type="park",
        ),
        "v2": Venue(
            id="v2", name="Pedernales Falls Trailhead (Twin Falls)", address="2585 Park Road 6026",
            city="Johnson City", state="TX", postal_code="78636", country="us",
            lat=30.3080, lon=-98.2481, venue_type="trailhead",
        ),
        "v3": Venue(
            id="v3", name="Enchanted Rock State Natural Area", address="16710 Ranch Rd 965",
            city="Fredericksburg", state="TX", postal_code="78624", country="us",
            lat=30.5066, lon=-98.8189, venue_type="park",
        ),
        "v4": Venue(
            id="v4", name="McKinney Falls State Park", address="5808 McKinney Falls Pkwy",
            city="Austin", state="TX", postal_code="78744", country="us",
            lat=30.1794, lon=-97.7205, venue_type="park",
        ),
        "v5": Venue(
            id="v5", name="Hamilton Pool Preserve", address="24300 Hamilton Pool Rd",
            city="Dripping Springs", state="TX", postal_code="78620", country="us",
            lat=30.3424, lon=-98.1269, venue_type="preserve",
        ),
    }


def _default_groups() -> Dict[str, Group]:
    """The single Hill Country Trailblazers club, keyed by urlname."""
    group = Group(
        id="g-1001",
        name="Hill Country Trailblazers",
        description=(
            "Hill Country hiking club. We lead weekly hikes through Texas Hill Country "
            "state parks and natural areas. All skill levels welcome."
        ),
        urlname="hill-country-trailblazers",
        link="https://www.meetup.com/hill-country-trailblazers/",
        city="Austin",
        state="TX",
        country="us",
        timezone="America/Chicago",
        founded_date="2016-03-12T00:00:00.000Z",
        stats=GroupStats(member_count=GroupMemberCount(all=214)),
        organizer=Organizer(id="m-101", name="Dana Whitfield"),
        key_group_photo=GroupPhoto(base_url="https://secure-content.meetupstatic.com/images/classic-groups/"),
        topic_category=TopicCategory(id="tc-1", name="Outdoors & Adventure"),
        events_total_count=156,
        lat=30.2672,
        lon=-97.7431,
    )
    return {group.urlname: group}


_ROSTER = (
    # (id, name, status, role, join_time, last_access_time, photo_base_url)
    ("m-101", "Dana Whitfield", "LEADER", "ORGANIZER", "2016-03-12T00:00:00.000Z", "2025-06-01T10:00:00.000Z", None),
    ("m-102", "Marco Reyes", "LEADER", "COORGANIZER", "2017-05-20T00:00:00.000Z", "2025-06-01T10:00:00.000Z", None),
    ("m-103", "Priya Nair", "ACTIVE", "MEMBER", "2019-04-02T15:00:00.000Z", "2025-06-05T08:30:00.000Z", "https://secure-content.meetupstatic.com/images/classic-events/"),
    ("m-104", "Josh Brantley", "ACTIVE", "MEMBER", "2019-06-15T00:00:00.000Z", "2025-05-30T12:00:00.000Z", None),
    ("m-105", "Elena Vasquez", "ACTIVE", "MEMBER", "2019-08-01T00:00:00.000Z", "2025-05-28T09:00:00.000Z", None),
    ("m-106", "Sam Okafor", "ACTIVE", "MEMBER", "2020-01-20T00:00:00.000Z", "2025-05-27T18:00:00.000Z", None),
    ("m-107", "Rachel Kim", "ACTIVE", "MEMBER", "2020-03-10T00:00:00.000Z", "2025-06-02T11:00:00.000Z", None),
    ("m-108", "Tom Lindqvist", "ACTIVE", "MEMBER", "2020-06-05T00:00:00.000Z", "2025-05-31T14:00:00.000Z", None),
    ("m-109", "Ana Delgado", "ACTIVE", "MEMBER", "2020-09-12T00:00:00.000Z", "2025-06-03T16:00:00.000Z", None),
    ("m-110", "Chris Porter", "ACTIVE", "MEMBER", "2021-02-02T00:00:00.000Z", "2025-05-29T10:00:00.000Z", None),
    ("m-111", "Ling Zhou", "ACTIVE", "MEMBER", "2021-05-18T00:00:00.000Z", "2025-06-01T09:00:00.000Z", None),
    ("m-112", "Ben Hartman", "ACTIVE", "MEMBER", "2021-08-25T00:00:00.000Z", "2025-05-26T15:00:00.000Z", None),
    ("m-113", "Carlos Mendez", "ACTIVE", "MEMBER", "2021-11-09T00:00:00.000Z", "2025-05-25T12:00:00.000Z", None),
    ("m-114", "Aisha Patel", "ACTIVE", "MEMBER", "2022-01-14T00:00:00.000Z", "2025-06-04T08:00:00.000Z", None),
    ("m-115", "Daniel O'Connell", "ACTIVE", "MEMBER", "2022-04-06T00:00:00.000Z", "2025-05-24T10:00:00.000Z", None),
    ("m-116", "Grace Liu", "ACTIVE", "MEMBER", "2022-07-19T00:00:00.000Z", "2025-06-02T13:00:00.000Z", None),
    ("m-117", "Marcus Webb", "ACTIVE", "MEMBER", "2022-10-11T00:00:00.000Z", "2025-05-30T09:00:00.000Z", None),
    ("m-118", "Nina Petrova", "ACTIVE", "MEMBER", "2023-01-27T00:00:00.000Z", "2025-05-28T17:00:00.000Z", None),
    ("m-119", "Owen Gallagher", "ACTIVE", "MEMBER", "2023-03-15T00:00:00.000Z", "2025-05-27T12:00:00.000Z", None),
    ("m-120", "Sofia Ramirez", "ACTIVE", "MEMBER", "2023-06-02T00:00:00.000Z", "2025-06-03T10:00:00.000Z", None),
    ("m-121", "Theo Nguyen", "ACTIVE", "MEMBER", "2023-09-08T00:00:00.000Z", "2025-05-26T09:00:00.000Z", None),
    ("m-122", "Uma Krishnan", "ACTIVE", "MEMBER", "2023-12-20T00:00:00.000Z", "2025-06-01T15:00:00.000Z", None),
    ("m-123", "Victor Hale", "ACTIVE", "MEMBER", "2024-02-14T00:00:00.000Z", "2025-05-31T11:00:00.000Z", None),
    ("m-124", "Wendy Chu", "ACTIVE", "MEMBER", "2024-05-30T00:00:00.000Z", "2025-06-04T14:00:00.000Z", None),
    ("m-125", "Xavier Brooks", "ACTIVE", "MEMBER", "2024-08-21T00:00:00.000Z", "2025-05-29T16:00:00.000Z", None),
    ("m-126", "Yuki Tanaka", "ACTIVE", "MEMBER", "2024-11-05T00:00:00.000Z", "2025-06-02T10:00:00.000Z", None),
    ("m-127", "Zoe Bennett", "ACTIVE", "MEMBER", "2025-01-10T00:00:00.000Z", "2025-06-05T07:30:00.000Z", None),
    ("m-128", "Adam Foster", "ACTIVE", "MEMBER", "2025-02-17T00:00:00.000Z", "2025-05-30T13:00:00.000Z", None),
    ("m-129", "Bethany Cole", "ACTIVE", "MEMBER", "2025-03-08T00:00:00.000Z", "2025-06-01T12:00:00.000Z", None),
    ("m-130", "Colin Price", "ACTIVE", "MEMBER", "2025-04-19T00:00:00.000Z", "2025-05-31T09:00:00.000Z", None),
)


def _default_memberships() -> Dict[str, Membership]:
    """Club roster memberships, keyed by member id."""
    result: Dict[str, Membership] = {}
    for mid, name, status, role, join_time, last_access, photo in _ROSTER:
        num = mid.split("-")[1]
        result[mid] = Membership(
            id=mid,
            name=name,
            member_url=f"https://www.meetup.com/members/{num}",
            member_photo_base_url=photo,
            status=status,
            role=role,
            join_time=join_time,
            last_access_time=last_access,
        )
    return result


def _roster_summaries() -> Dict[str, MemberSummary]:
    """Compact member summaries for RSVP edges; self carries full profile fields."""
    result: Dict[str, MemberSummary] = {}
    for mid, name, *_rest in _ROSTER:
        result[mid] = MemberSummary(id=mid, name=name)
    self_member = _default_member()
    result[self_member.id] = MemberSummary(
        id=self_member.id,
        name=self_member.name,
        bio=self_member.bio,
        member_url=self_member.member_url,
        member_photo=self_member.member_photo,
        organized_group_count=self_member.organized_group_count,
    )
    return result


_RSVP_SEEDS = {
    "e-7001": {
        "yes": ["m-101", "m-102", "m-104", "m-105", "m-106", "m-107", "m-108", "m-109",
                "m-110", "m-111", "m-112", "m-113", "m-114", "m-115", "m-116", "m-117", "m-118"],
        "waitlist": ["m-119", "m-120"],
    },
    "e-7002": {
        "yes": ["m-101", "m-104", "m-106", "m-108", "m-110", "m-112", "m-114", "m-116"],
    },
    "e-7003": {
        "yes": ["m-102", "m-103", "m-105", "m-107", "m-109", "m-111", "m-113", "m-115",
                "m-117", "m-119", "m-121", "m-123"],
        "waitlist": ["m-120", "m-124"],
    },
    "e-7004": {
        "yes": ["m-101", "m-104", "m-107", "m-110", "m-113", "m-116"],
    },
    "e-7005": {
        "yes": ["m-101", "m-102", "m-105", "m-108", "m-110", "m-111", "m-113", "m-117", "m-120"],
    },
    "e-7006": {
        "yes": ["m-101", "m-102", "m-104", "m-105", "m-106", "m-108", "m-109", "m-111",
                "m-112", "m-114", "m-116", "m-118", "m-120"],
    },
    "e-7007": {
        "yes": ["m-101", "m-104", "m-106", "m-108"],
    },
}


def _free_fee_settings() -> FeeSettings:
    return FeeSettings(
        required=False,
        amount="0",
        currency="USD",
        accepts="none",
        refund_policy=FeeRefundPolicy(notes="", days=0),
    )


def _build_event_edges(event_id: str, summaries: Dict[str, MemberSummary]) -> List[RsvpRecord]:
    edges: List[RsvpRecord] = []
    for status, member_ids in _RSVP_SEEDS[event_id].items():
        for mid in member_ids:
            edges.append(
                RsvpRecord(
                    id=f"rsvp-{event_id}-{mid}!chp",
                    member=summaries[mid],
                    guests_count=0,
                    status=status,
                )
            )
    return edges


def _default_events() -> Dict[str, Event]:
    """Seven seeded hikes: 4 ACTIVE, 2 PAST, 1 CANCELLED, keyed by event id."""
    venues = _default_venues()
    summaries = _roster_summaries()
    v1 = venues["v1"]
    v2 = venues["v2"]
    photo = EventPhoto(base_url="https://secure-content.meetupstatic.com/images/classic-events/")
    group_ref = EventGroupRef(id="g-1001", name="Hill Country Trailblazers", urlname="hill-country-trailblazers")
    fee = _free_fee_settings()

    events: Dict[str, Event] = {}

    e7001 = Event(
        id="e-7001",
        title="Saturday Trailblazers Hill Country hike at Pedernales Falls",
        description=(
            "Follow the Pedernales River over layered limestone steps at Pedernales Falls State Park. "
            "We'll hike the Pedernales Falls Trail System and Twin Falls Nature Trail with an optional "
            "extension up Wolf Mountain Loop. Day-use fee is $6 for ages 13 and up; park gates close "
            "10 p.m. - 8 a.m.; trails close in wet weather - call ahead to confirm conditions."
        ),
        event_url="https://www.meetup.com/hill-country-trailblazers/events/e-7001/",
        created_time="2025-05-01T14:30:00.000Z",
        status="ACTIVE",
        date_time="2025-06-07T08:00:00-05:00",
        duration="PT4H",
        group=group_ref,
        venues=[v1],
        featured_event_photo=photo,
        fee_settings=fee,
        capacity=20,
        waitlisting_enabled=True,
        rsvp_close_time="2025-06-06T20:00:00-05:00",
        rsvp_edges=_build_event_edges("e-7001", summaries),
    )
    e7001.rsvps.total_count = len(e7001.rsvp_edges)
    events["e-7001"] = e7001

    e7002 = Event(
        id="e-7002",
        title="Wednesday Evening Wolf Mountain Loop",
        description=(
            "Sunset hike up the 3.2-mile Wolf Mountain Loop (5.5 miles round trip) from the "
            "Pedernales Falls trailhead. Moderate pace, 3 hours. Bring a headlamp."
        ),
        event_url="https://www.meetup.com/hill-country-trailblazers/events/e-7002/",
        created_time="2025-05-10T10:00:00.000Z",
        status="ACTIVE",
        date_time="2025-06-08T17:30:00-05:00",
        duration="PT3H",
        group=group_ref,
        venues=[v1],
        featured_event_photo=photo,
        fee_settings=fee,
        capacity=15,
        waitlisting_enabled=True,
        rsvp_close_time="2025-06-08T12:00:00-05:00",
        rsvp_edges=_build_event_edges("e-7002", summaries),
    )
    e7002.rsvps.total_count = len(e7002.rsvp_edges)
    events["e-7002"] = e7002

    e7003 = Event(
        id="e-7003",
        title="Twin Falls Nature Trail & Falls Overlook",
        description=(
            "Easy-moderate 0.5-mile Twin Falls Nature Trail plus the Pedernales Falls overlook. "
            "Great for photographers. Meet at the Twin Falls trailhead."
        ),
        event_url="https://www.meetup.com/hill-country-trailblazers/events/e-7003/",
        created_time="2025-05-15T09:00:00.000Z",
        status="ACTIVE",
        date_time="2025-06-15T09:00:00-05:00",
        duration="PT1H30M",
        group=group_ref,
        venues=[v2],
        featured_event_photo=photo,
        fee_settings=fee,
        capacity=12,
        waitlisting_enabled=True,
        rsvp_close_time="2025-06-15T07:00:00-05:00",
        rsvp_edges=_build_event_edges("e-7003", summaries),
    )
    e7003.rsvps.total_count = len(e7003.rsvp_edges)
    events["e-7003"] = e7003

    e7004 = Event(
        id="e-7004",
        title="Cypress Mill Loop River Crossing",
        description=(
            "Moderate 4.1-mile Cypress Mill Loop with a shallow Pedernales river crossing. "
            "Water shoes recommended; dogs on leash welcome."
        ),
        event_url="https://www.meetup.com/hill-country-trailblazers/events/e-7004/",
        created_time="2025-05-20T11:00:00.000Z",
        status="ACTIVE",
        date_time="2025-06-22T08:30:00-05:00",
        duration="PT3H30M",
        group=group_ref,
        venues=[v1],
        featured_event_photo=photo,
        fee_settings=fee,
        capacity=6,
        waitlisting_enabled=False,
        rsvp_close_time="2025-06-22T06:00:00-05:00",
        rsvp_edges=_build_event_edges("e-7004", summaries),
    )
    e7004.rsvps.total_count = len(e7004.rsvp_edges)
    events["e-7004"] = e7004

    e7005 = Event(
        id="e-7005",
        title="Juniper Ridge Challenge Ride/Hike",
        description=(
            "Challenging 9.7-mile Juniper Ridge Trail on the east side of Pedernales Falls. "
            "Six hours, 1,200 feet of elevation gain; experienced hikers only."
        ),
        event_url="https://www.meetup.com/hill-country-trailblazers/events/e-7005/",
        created_time="2025-04-20T08:00:00.000Z",
        status="PAST",
        date_time="2025-05-29T07:00:00-05:00",
        duration="PT6H",
        group=group_ref,
        venues=[v1],
        featured_event_photo=photo,
        fee_settings=fee,
        capacity=15,
        waitlisting_enabled=False,
        rsvp_close_time="2025-05-29T05:00:00-05:00",
        rsvp_edges=_build_event_edges("e-7005", summaries),
    )
    e7005.rsvps.total_count = len(e7005.rsvp_edges)
    events["e-7005"] = e7005

    e7006 = Event(
        id="e-7006",
        title="Jones Spring History Hike",
        description=(
            "Relaxed 2.6-mile Jones Spring Trail with stops at historic homestead sites and "
            "spring overlooks. 1.5 hours at a moderate pace."
        ),
        event_url="https://www.meetup.com/hill-country-trailblazers/events/e-7006/",
        created_time="2025-04-10T08:00:00.000Z",
        status="PAST",
        date_time="2025-05-22T09:00:00-05:00",
        duration="PT1H30M",
        group=group_ref,
        venues=[v1],
        featured_event_photo=photo,
        fee_settings=fee,
        capacity=15,
        waitlisting_enabled=False,
        rsvp_close_time="2025-05-22T07:00:00-05:00",
        rsvp_edges=_build_event_edges("e-7006", summaries),
    )
    e7006.rsvps.total_count = len(e7006.rsvp_edges)
    events["e-7006"] = e7006

    e7007 = Event(
        id="e-7007",
        title="(cancelled) Madrone Trail Scout",
        description=(
            "Scouting walk of the 4.3-mile Madrone Trail. Cancelled - rescheduled after trail "
            "conditions improve."
        ),
        event_url="https://www.meetup.com/hill-country-trailblazers/events/e-7007/",
        created_time="2025-06-01T12:00:00.000Z",
        status="CANCELLED",
        date_time="2025-06-07T08:00:00-05:00",
        duration="PT2H30M",
        group=group_ref,
        venues=[v1],
        featured_event_photo=None,
        fee_settings=fee,
        capacity=10,
        waitlisting_enabled=False,
        rsvp_close_time="2025-06-07T06:00:00-05:00",
        rsvp_edges=_build_event_edges("e-7007", summaries),
    )
    e7007.rsvps.total_count = len(e7007.rsvp_edges)
    events["e-7007"] = e7007

    return events


class HillCountryTrailblazersState(BaseModel):
    """Complete state of the Hill Country Trailblazers Meetup environment."""
    current_time: str = Field(default="2025-06-05T09:00:00-05:00", description="Current simulated time (ISO-8601 with offset).")
    auth_token: str = Field(default="meetup-oauth-token-priya-103", description="OAuth Bearer token; empty or missing means AUTH_REQUIRED.")
    rate_limit_remaining: int = Field(default=500, ge=0, description="Points left in the 60-second rate-limit window.")
    rate_limit_reset_at: str = Field(default="2025-06-05T10:00:00-05:00", description="ISO-8601 instant when the rate-limit window resets.")
    self_member: Member = Field(default_factory=_default_member, description="Authenticated phone owner (self).")
    groups: Dict[str, Group] = Field(default_factory=_default_groups, description="Groups keyed by urlname.")
    venues: Dict[str, Venue] = Field(default_factory=_default_venues, description="Venues keyed by venue id.")
    events: Dict[str, Event] = Field(default_factory=_default_events, description="Events keyed by event id.")
    memberships: Dict[str, Membership] = Field(default_factory=_default_memberships, description="Group memberships keyed by member id.")


DATABASE_SCHEMA = [
    MemberPhoto,
    Member,
    Organizer,
    GroupMemberCount,
    GroupStats,
    TopicCategory,
    GroupPhoto,
    Group,
    Venue,
    EventGroupRef,
    FeeRefundPolicy,
    FeeSettings,
    EventPhoto,
    RsvpAggregate,
    MemberSummary,
    RsvpRecord,
    Membership,
    Event,
    HillCountryTrailblazersState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class HillCountryTrailblazersMeetup:
    """A smartphone acting as an OAuth-authenticated Meetup GraphQL API client for the
    Hill Country Trailblazers hiking club."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = HillCountryTrailblazersState(**config)

    # ---------- internal helpers ----------

    @staticmethod
    def _parse_iso(value: object) -> datetime:
        if not isinstance(value, str):
            raise ValueError("Invalid ISO-8601 string")
        s = value.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        return datetime.fromisoformat(s)

    def _now_utc(self) -> datetime:
        return self._parse_iso(self.config.current_time).astimezone(timezone.utc)

    @staticmethod
    def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        radius_km = 6371.0
        phi1 = math.radians(lat1)
        phi2 = math.radians(lat2)
        dphi = math.radians(lat2 - lat1)
        dlambda = math.radians(lon2 - lon1)
        a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
        return radius_km * 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))

    def _self_id(self) -> str:
        return self.config.self_member.id

    def _self_summary(self) -> MemberSummary:
        m = self.config.self_member
        return MemberSummary(
            id=m.id,
            name=m.name,
            bio=m.bio,
            member_url=m.member_url,
            member_photo=m.member_photo,
            organized_group_count=m.organized_group_count,
        )

    def _find_rsvp(self, event: Event, member_id: str) -> Optional[RsvpRecord]:
        for r in event.rsvp_edges:
            if r.member.id == member_id:
                return r
        return None

    @staticmethod
    def _going_count(event: Event) -> int:
        return sum(1 for r in event.rsvp_edges if r.status == "yes")

    @staticmethod
    def _waitlist_count(event: Event) -> int:
        return sum(1 for r in event.rsvp_edges if r.status == "waitlist")

    @staticmethod
    def _promote_waitlist(event: Event) -> None:
        for r in event.rsvp_edges:
            if r.status == "waitlist":
                r.status = "yes"
                r.guests_count = 0
                return

    def _preflight(self, path: str) -> Optional[dict]:
        """Return an auth/rate-limit error dict or None when the request may proceed."""
        if not self.config.auth_token:
            return {
                "errors": [{"message": "Authorization required", "extensions": {"code": "AUTH_REQUIRED"}}],
                "data": None,
            }
        if self.config.rate_limit_remaining <= 0:
            return {
                "errors": [{
                    "message": "Too many requests, please try again shortly.",
                    "locations": [{"line": 2, "column": 3}],
                    "path": [path],
                    "extensions": {
                        "code": "RATE_LIMITED",
                        "consumedPoints": 500,
                        "resetAt": self.config.rate_limit_reset_at,
                    },
                }],
                "data": None,
            }
        return None

    @staticmethod
    def _refusal(message: str, code: str = "INVALID_INPUT") -> dict:
        """Return a structured GraphQL-style refusal with an extension error code."""
        return {
            "errors": [{"message": message, "extensions": {"code": code}}],
            "data": None,
        }

    # ---------- serializers ----------

    @staticmethod
    def _venue_node(v: Venue) -> dict:
        return {
            "id": v.id,
            "name": v.name,
            "address": v.address,
            "city": v.city,
            "state": v.state,
            "postalCode": v.postal_code,
            "country": v.country,
            "lat": v.lat,
            "lon": v.lon,
            "venueType": v.venue_type,
        }

    @staticmethod
    def _fee_node(f: FeeSettings) -> dict:
        return {
            "required": f.required,
            "amount": f.amount,
            "currency": f.currency,
            "accepts": f.accepts,
            "refundPolicy": {"notes": f.refund_policy.notes, "days": f.refund_policy.days},
        }

    def _event_node(self, e: Event) -> dict:
        return {
            "id": e.id,
            "title": e.title,
            "eventUrl": e.event_url,
            "createdTime": e.created_time,
            "status": e.status,
            "description": e.description,
            "dateTime": e.date_time,
            "duration": e.duration,
            "group": {"id": e.group.id, "name": e.group.name, "urlname": e.group.urlname},
            "venues": [self._venue_node(v) for v in e.venues],
            "rsvps": {"totalCount": len(e.rsvp_edges)},
            "featuredEventPhoto": {"baseUrl": e.featured_event_photo.base_url} if e.featured_event_photo else None,
            "feeSettings": self._fee_node(e.fee_settings) if e.fee_settings else None,
        }

    @staticmethod
    def _my_event_node(e: Event) -> dict:
        return {
            "id": e.id,
            "title": e.title,
            "status": e.status,
            "dateTime": e.date_time,
            "eventUrl": e.event_url,
            "group": {"id": e.group.id, "name": e.group.name, "urlname": e.group.urlname},
        }

    def _rsvp_node(self, r: RsvpRecord) -> dict:
        node = {"id": r.id, "guestsCount": r.guests_count, "status": r.status}
        member = {"id": r.member.id, "name": r.member.name}
        if r.member.id == self._self_id():
            member["bio"] = r.member.bio
            member["memberUrl"] = r.member.member_url
            member["memberPhoto"] = {"baseUrl": r.member.member_photo.base_url} if r.member.member_photo else None
            member["organizedGroupCount"] = r.member.organized_group_count
        node["member"] = member
        return node

    @staticmethod
    def _membership_node(m: Membership) -> dict:
        return {
            "id": m.id,
            "name": m.name,
            "memberUrl": m.member_url,
            "memberPhotoBaseUrl": m.member_photo_base_url,
            "status": m.status,
            "role": m.role,
            "joinTime": m.join_time,
            "lastAccessTime": m.last_access_time,
        }

    def _group_node(self, g: Group) -> dict:
        return {
            "id": g.id,
            "name": g.name,
            "description": g.description,
            "urlname": g.urlname,
            "link": g.link,
            "city": g.city,
            "country": g.country,
            "timezone": g.timezone,
            "foundedDate": g.founded_date,
            "stats": {"memberCount": {"all": g.stats.member_count.all}},
            "organizer": {"id": g.organizer.id, "name": g.organizer.name},
            "keyGroupPhoto": {"baseUrl": g.key_group_photo.base_url} if g.key_group_photo else None,
            "topicCategory": {"id": g.topic_category.id, "name": g.topic_category.name},
            "events": {"totalCount": g.events_total_count},
        }

    def _group_search_node(self, g: Group) -> dict:
        return {
            "id": g.id,
            "name": g.name,
            "urlname": g.urlname,
            "city": g.city,
            "state": g.state,
            "country": g.country,
            "lat": g.lat,
            "lon": g.lon,
            "membershipsCount": g.stats.member_count.all,
            "foundedDate": g.founded_date,
            "timezone": g.timezone,
            "joinMode": "open",
            "isPrivate": False,
            "membershipStatus": "ACTIVE",
        }

    def _self_node(self, m: Member) -> dict:
        return {
            "id": m.id,
            "name": m.name,
            "email": m.email,
            "isOrganizer": m.is_organizer,
            "isLeader": m.is_leader,
            "isMemberPlusSubscriber": m.is_member_plus_subscriber,
            "isProOrganizer": m.is_pro_organizer,
            "bio": m.bio,
            "city": m.city,
            "country": m.country,
            "state": m.state,
            "lat": m.lat,
            "lon": m.lon,
            "startDate": m.start_date,
            "preferredLocale": m.preferred_locale,
            "memberUrl": m.member_url,
        }

    @staticmethod
    def _valid_non_negative_int(value: object) -> bool:
        return isinstance(value, int) and not isinstance(value, bool) and value >= 0

    @staticmethod
    def _valid_number(value: object) -> bool:
        return (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(float(value))
        )

    @staticmethod
    def _require_string(value: object, name: str) -> Optional[str]:
        """Return an error message when value is not a string, else None."""
        if not isinstance(value, str):
            return f"{name} must be a string."
        return None

    # ---------- tools ----------

    @tool
    def get_self(self) -> dict:
        """Return the authenticated phone owner (self) with self-only profile fields.

        Args:
            None.

        Returns:
            The GraphQL `self` Member object, or an auth/rate-limit error.
        """
        err = self._preflight("self")
        if err:
            return err
        return {"data": {"self": self._self_node(self.config.self_member)}}

    @tool
    def find_groups(self, query: str = "", lat: float = 0.0, lon: float = 0.0,
                    radius: float = 1e8, max_results: int = 1000) -> dict:
        """Search for Meetup groups by keyword and location.

        Args:
            query: Keyword search text, e.g. "hill country hiking".
            lat: Search latitude anchor.
            lon: Search longitude anchor.
            radius: Search radius in kilometers from the anchor.
            max_results: Maximum number of group summary edges to return.

        Returns:
            A groupSearch edges list, or an auth/rate-limit error.
        """
        err = self._preflight("groupSearch")
        if err:
            return err
        if not isinstance(query, str):
            return self._refusal("query must be a string.")
        if not self._valid_number(lat) or not self._valid_number(lon):
            return self._refusal("lat and lon must be numeric values.")
        if lat < -90 or lat > 90 or lon < -180 or lon > 180:
            return self._refusal("lat must be in [-90, 90] and lon in [-180, 180].")
        if not self._valid_number(radius) or radius < 0:
            return self._refusal("radius must be a non-negative number.")
        if not self._valid_non_negative_int(max_results):
            return self._refusal("max_results must be a non-negative integer.")
        haystack_keywords = (query or "").strip().lower().split()
        groups = list(self.config.groups.values())
        matched: List[Group] = []
        for g in groups:
            if lat != 0.0 or lon != 0.0:
                if self._haversine_km(lat, lon, g.lat, g.lon) > radius:
                    continue
            haystack = " ".join([
                g.name, g.urlname, g.city, g.state, g.country, g.description,
                g.topic_category.name,
            ]).lower()
            if not haystack_keywords:
                matched.append(g)
            elif all(token in haystack for token in haystack_keywords):
                matched.append(g)
        matched.sort(key=lambda g: g.urlname)
        edges = [{"node": self._group_search_node(g)} for g in matched[:max_results]]
        return {"data": {"groupSearch": {"edges": edges}}}

    @tool
    def get_group(self, urlname: str) -> dict:
        """Fetch full club information by its unique URL slug.

        Args:
            urlname: Unique group URL slug, e.g. "hill-country-trailblazers".

        Returns:
            The groupByUrlname Group object, 'Group not found', or an auth/rate-limit error.
        """
        err = self._preflight("groupByUrlname")
        if err:
            return err
        err_msg = self._require_string(urlname, "urlname")
        if err_msg:
            return self._refusal(err_msg)
        group = self.config.groups.get(urlname)
        if group is None:
            return self._refusal("Group not found", "NOT_FOUND")
        return {"data": {"groupByUrlname": self._group_node(group)}}

    @tool
    def get_group_events(self, urlname: str, status: Optional[List[str]] = None,
                         date_after: Optional[str] = None, date_before: Optional[str] = None,
                         max_results: int = 1000) -> dict:
        """List the club's hike calendar with status and date filters.

        Args:
            urlname: Unique group URL slug.
            status: Event statuses to include: ACTIVE, PAST, CANCELLED, DRAFT.
            date_after: ISO-8601 UTC instant (YYYY-MM-DDTHH:MM:SSZ); events at/after are kept.
            date_before: ISO-8601 UTC instant (YYYY-MM-DDTHH:MM:SSZ); events before are kept.
            max_results: Maximum number of event edges to return.

        Returns:
            A groupByUrlname.events edge list sorted ascending by date_time, or a refusal/error.
        """
        err = self._preflight("groupByUrlname")
        if err:
            return err
        err_msg = self._require_string(urlname, "urlname")
        if err_msg:
            return self._refusal(err_msg)
        if status is None:
            status = ["ACTIVE"]
        if not isinstance(status, list):
            return self._refusal("status must be a list of status strings.")
        if not status:
            return self._refusal("status must contain at least one status value.")
        allowed_statuses = {"ACTIVE", "PAST", "CANCELLED", "DRAFT"}
        for s in status:
            if s not in allowed_statuses:
                return self._refusal(f"Invalid status value: {s}")
        if not self._valid_non_negative_int(max_results):
            return self._refusal("max_results must be a non-negative integer.")

        after_utc = None
        if date_after is not None:
            try:
                after_utc = self._parse_iso(date_after).astimezone(timezone.utc)
            except ValueError:
                return self._refusal("Invalid date_after; expected ISO-8601 UTC (YYYY-MM-DDTHH:MM:SSZ).")
        before_utc = None
        if date_before is not None:
            try:
                before_utc = self._parse_iso(date_before).astimezone(timezone.utc)
            except ValueError:
                return self._refusal("Invalid date_before; expected ISO-8601 UTC (YYYY-MM-DDTHH:MM:SSZ).")
        if after_utc is not None and before_utc is not None and after_utc >= before_utc:
            return self._refusal("date_after must be earlier than date_before.")

        group = self.config.groups.get(urlname)
        if group is None:
            return self._refusal("Group not found", "NOT_FOUND")

        matched: List[Event] = []
        for e in self.config.events.values():
            if e.group.urlname != urlname:
                continue
            if e.status not in status:
                continue
            e_utc = self._parse_iso(e.date_time).astimezone(timezone.utc)
            if after_utc is not None and e_utc < after_utc:
                continue
            if before_utc is not None and e_utc >= before_utc:
                continue
            matched.append(e)

        matched.sort(key=lambda e: (self._parse_iso(e.date_time).astimezone(timezone.utc), e.id))
        total = len(matched)
        edges = [{"node": self._event_node(e)} for e in matched[:max_results]]
        return {
            "data": {
                "groupByUrlname": {
                    "id": group.id,
                    "name": group.name,
                    "events": {"totalCount": total, "edges": edges},
                }
            }
        }

    @tool
    def get_event(self, event_id: str) -> dict:
        """Open a hike detail page including venue, RSVP total, fees, and hosting group.

        Args:
            event_id: Event id, e.g. "e-7001".

        Returns:
            The event object, 'Event not found', or an auth/rate-limit error.
        """
        err = self._preflight("event")
        if err:
            return err
        err_msg = self._require_string(event_id, "event_id")
        if err_msg:
            return self._refusal(err_msg)
        event = self.config.events.get(event_id)
        if event is None:
            return self._refusal("Event not found", "NOT_FOUND")
        return {"data": {"event": self._event_node(event)}}

    @tool
    def get_event_rsvps(self, event_id: str, response: Optional[str] = None,
                        max_results: int = 1000) -> dict:
        """Return the RSVP list for a hike, optionally filtered by response.

        Args:
            event_id: Event id, e.g. "e-7001".
            response: Optional status filter: yes, no, or waitlist.
            max_results: Maximum number of RSVP edges to return.

        Returns:
            An event.rsvps object whose totalCount reflects all RSVPs (unfiltered) and whose
            edges are the matching (optionally filtered) RSVP nodes.
        """
        err = self._preflight("event")
        if err:
            return err
        err_msg = self._require_string(event_id, "event_id")
        if err_msg:
            return self._refusal(err_msg)
        event = self.config.events.get(event_id)
        if event is None:
            return self._refusal("Event not found", "NOT_FOUND")
        if response is not None and response not in ("yes", "no", "waitlist"):
            return self._refusal(f"Invalid response filter: {response}")
        if not self._valid_non_negative_int(max_results):
            return self._refusal("max_results must be a non-negative integer.")

        records = list(event.rsvp_edges)
        records.sort(key=lambda r: r.member.id)
        total = len(records)
        if response is not None:
            records = [r for r in records if r.status == response]
        edges = [{"node": self._rsvp_node(r)} for r in records[:max_results]]
        return {
            "data": {
                "event": {
                    "id": event.id,
                    "title": event.title,
                    "dateTime": event.date_time,
                    "rsvps": {"totalCount": total, "edges": edges},
                }
            }
        }

    @tool
    def get_group_members(self, urlname: str, max_results: int = 1000) -> dict:
        """Read the club roster with membership status and role.

        Args:
            urlname: Unique group URL slug.
            max_results: Maximum number of membership edges to return.

        Returns:
            A groupByUrlname.memberships edge list, 'Group not found', or an auth/rate-limit error.
        """
        err = self._preflight("groupByUrlname")
        if err:
            return err
        err_msg = self._require_string(urlname, "urlname")
        if err_msg:
            return self._refusal(err_msg)
        group = self.config.groups.get(urlname)
        if group is None:
            return self._refusal("Group not found", "NOT_FOUND")
        if not self._valid_non_negative_int(max_results):
            return self._refusal("max_results must be a non-negative integer.")
        members = sorted(self.config.memberships.values(), key=lambda m: m.id)
        edges = [{"node": self._membership_node(m)} for m in members[:max_results]]
        return {"data": {"groupByUrlname": {"memberships": {"edges": edges}}}}

    @tool
    def get_my_events(self, status: Optional[List[str]] = None, max_results: int = 1000) -> dict:
        """Show the authenticated member's personal calendar.

        Args:
            status: Calendar statuses to include: UPCOMING, PAST, CANCELLED, DRAFT.
            max_results: Maximum number of event edges to return.

        Returns:
            A self.memberEvents edge list for events the self member is involved in.
        """
        err = self._preflight("self")
        if err:
            return err
        if status is None:
            status = ["UPCOMING"]
        if not isinstance(status, list):
            return self._refusal("status must be a list of status strings.")
        if not status:
            return self._refusal("status must contain at least one status value.")
        allowed_statuses = {"UPCOMING", "PAST", "CANCELLED", "DRAFT"}
        for s in status:
            if s not in allowed_statuses:
                return self._refusal(f"Invalid status value: {s}")
        if not self._valid_non_negative_int(max_results):
            return self._refusal("max_results must be a non-negative integer.")

        status_map = {"UPCOMING": "ACTIVE", "PAST": "PAST", "CANCELLED": "CANCELLED", "DRAFT": "DRAFT"}
        wanted_statuses = {status_map[s] for s in status}
        self_id = self._self_id()

        matched: List[Event] = []
        for e in self.config.events.values():
            if e.status not in wanted_statuses:
                continue
            if self._find_rsvp(e, self_id) is None:
                continue
            matched.append(e)

        matched.sort(key=lambda e: (self._parse_iso(e.date_time).astimezone(timezone.utc), e.id))
        total = len(matched)
        edges = [{"node": self._my_event_node(e)} for e in matched[:max_results]]
        return {"data": {"self": {"memberEvents": {"totalCount": total, "edges": edges}}}}

    @tool
    def set_rsvp(self, event_id: str, response: str = "yes", guests: int = 0) -> dict:
        """Sign up for, update, or cancel the authenticated member's RSVP for a hike.

        Args:
            event_id: Event id, e.g. "e-7001".
            response: RSVP response: yes or no. Waitlist is assigned automatically, never as input.
            guests: Number of guests; valid only with response yes, default 0.

        Returns:
            The resulting RSVP object, or a refusal such as Event not found, RSVP closed,
            or Event is full.
        """
        err = self._preflight("rsvp")
        if err:
            return err
        if response not in ("yes", "no"):
            return self._refusal("Invalid response; response must be 'yes' or 'no'.")
        if not self._valid_non_negative_int(guests):
            return self._refusal("guests must be a non-negative integer.")
        if response == "no" and guests != 0:
            return self._refusal("guests is only valid when response is 'yes'.")

        err_msg = self._require_string(event_id, "event_id")
        if err_msg:
            return self._refusal(err_msg)
        event = self.config.events.get(event_id)
        if event is None:
            return self._refusal("Event not found", "NOT_FOUND")
        group = self.config.groups.get(event.group.urlname)
        if group is None:
            return self._refusal("Group not found", "NOT_FOUND")

        self_id = self._self_id()
        membership = self.config.memberships.get(self_id)
        if membership is None or membership.status not in ("ACTIVE", "LEADER"):
            return self._refusal("Membership required", "MEMBERSHIP_REQUIRED")

        if event.status != "ACTIVE":
            return self._refusal("RSVP closed", "RSVP_CLOSED")
        if self._now_utc() >= self._parse_iso(event.rsvp_close_time).astimezone(timezone.utc):
            return self._refusal("RSVP closed", "RSVP_CLOSED")

        record = self._find_rsvp(event, self_id)
        going = self._going_count(event)
        capacity = event.capacity
        waitlisting = event.waitlisting_enabled

        if response == "yes":
            if record is None:
                if going >= capacity:
                    if not waitlisting:
                        return self._refusal("Event is full", "EVENT_FULL")
                    record = RsvpRecord(
                        id=f"rsvp-{event_id}-{self_id}!chp",
                        member=self._self_summary(),
                        guests_count=0,
                        status="waitlist",
                    )
                else:
                    record = RsvpRecord(
                        id=f"rsvp-{event_id}-{self_id}!chp",
                        member=self._self_summary(),
                        guests_count=guests,
                        status="yes",
                    )
                event.rsvp_edges.append(record)
            elif record.status == "yes":
                record.guests_count = guests
            else:
                # Record is no or waitlist; try to move to yes.
                if going >= capacity:
                    if not waitlisting:
                        return self._refusal("Event is full", "EVENT_FULL")
                    record.status = "waitlist"
                    record.guests_count = 0
                else:
                    record.status = "yes"
                    record.guests_count = guests
        else:  # response == "no"
            if record is None:
                record = RsvpRecord(
                    id=f"rsvp-{event_id}-{self_id}!chp",
                    member=self._self_summary(),
                    guests_count=0,
                    status="no",
                )
                event.rsvp_edges.append(record)
            else:
                was_yes = record.status == "yes"
                record.status = "no"
                record.guests_count = 0
                if was_yes and waitlisting and going >= capacity:
                    self._promote_waitlist(event)

        event.rsvps.total_count = len(event.rsvp_edges)
        return {
            "data": {
                "rsvp": {
                    "id": record.id,
                    "member": {"id": self_id, "name": self.config.self_member.name},
                    "status": record.status,
                    "guestsCount": record.guests_count,
                }
            }
        }


TOOL_CLASS = HillCountryTrailblazersMeetup
