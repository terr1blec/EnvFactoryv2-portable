"""FamilyItinerary: itinerary verification-and-publication ledger for Marigold & Vine."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

CATEGORIES = ("ROOM", "DIET", "SCHEDULE", "ACTIVITY", "TRANSFER")
EVENT_STATUSES = ("ACTIVE", "SUPERSEDED", "EXPIRED")

_CHANGEABLE_FIELDS = (
    "participants",
    "service_date",
    "starts_at",
    "ends_at",
    "room_id",
    "floor_level",
    "title",
    "description",
    "venue",
    "minimum_age",
    "max_participants",
    "dietary_constraint",
    "meal",
    "pickup_location",
    "dropoff_location",
)

_OPTIONAL_TEXT_FIELDS = (
    "room_id",
    "venue",
    "description",
    "dietary_constraint",
    "meal",
    "pickup_location",
    "dropoff_location",
)

EDT = timezone(timedelta(hours=-4))


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _parse_date(value: str) -> date:
    """Parse a strict YYYY-MM-DD date, refusing unpadded or non-round-tripping input."""
    if not isinstance(value, str):
        raise ValueError("date must be a YYYY-MM-DD string")
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("date must be a zero-padded YYYY-MM-DD string")
    return parsed


def _parse_dt(value: str) -> datetime:
    """Parse an ISO-8601 datetime that must carry a UTC offset."""
    if not isinstance(value, str):
        raise ValueError("datetime must be an ISO-8601 string with offset")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("datetime must carry a UTC offset")
    return parsed


def _local(dt: datetime) -> datetime:
    return dt.astimezone(EDT)


def _local_stamp(dt: datetime) -> str:
    return _local(dt).isoformat()


def _age_on(birth_date: str, on: date) -> int:
    born = _parse_date(birth_date)
    years = on.year - born.year
    if (on.month, on.day) < (born.month, born.day):
        years -= 1
    return years


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


class _Refuse(Exception):
    """Internal control-flow refusal carrying a native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.payload = _err(code, message, field)


def _uniq(values: List[str]) -> List[str]:
    out: List[str] = []
    for v in values:
        if v not in out:
            out.append(v)
    return out


def _uniq_dicts(values: List[dict]) -> List[dict]:
    out: List[dict] = []
    for v in values:
        if v not in out:
            out.append(v)
    return out


_RuleInput = Dict[str, Union[str, int, float, bool, None]]
_ObjInput = Dict[str, Union[str, int, float, bool, None, List[str], List[_RuleInput]]]


class _Base(BaseModel):
    pass


# --------------------------------------------------------------------------
# entities
# --------------------------------------------------------------------------
class PartyMember(_Base):
    member_key: str = Field(description="Stable member key from FamilyProfiles.")
    label: str = Field(description="Self-disambiguating display name.")
    birth_date: str = Field(description="Birth date YYYY-MM-DD.")


class RoomSharingGroup(_Base):
    group_index: int = Field(description="Position of the group in the partition.")
    member_keys: List[str] = Field(description="Member keys sharing one sleeping room.")


class ItineraryItem(_Base):
    item_id: str = Field(description="Stable item identity across revisions.")
    item_revision: int = Field(ge=1, description="Item-level revision, incremented on change.")
    category: Literal["ROOM", "DIET", "SCHEDULE", "ACTIVITY", "TRANSFER"]
    service_date: str = Field(description="Local service date YYYY-MM-DD.")
    starts_at: str = Field(description="Local start datetime with offset.")
    ends_at: str = Field(description="Local end datetime with offset.")
    title: str = Field(description="Human title of the service element.")
    description: str = Field(default="", description="Free-text description.")
    participants: List[str] = Field(default_factory=list, description="Member keys.")
    venue: Optional[str] = Field(default=None, description="Venue or supplier.")
    room_id: Optional[str] = Field(default=None, description="ROOM: assigned room identifier.")
    floor_level: Optional[int] = Field(default=None, ge=1, description="ROOM: floor level.")
    minimum_age: Optional[int] = Field(default=None, ge=0, description="ACTIVITY: supplier minimum age.")
    max_participants: Optional[int] = Field(default=None, ge=1, description="Capacity of the element.")
    dietary_constraint: Optional[str] = Field(default=None, description="DIET: stated dietary constraint.")
    meal: Optional[str] = Field(default=None, description="DIET: meal name.")
    pickup_location: Optional[str] = Field(default=None, description="TRANSFER: pickup location.")
    dropoff_location: Optional[str] = Field(default=None, description="TRANSFER: drop-off location.")


class ItineraryRevision(_Base):
    revision_number: int = Field(ge=1)
    status: Literal["CURRENT", "SUPERSEDED"] = "CURRENT"
    created_at: str = Field(description="ISO-8601 instant the revision was created.")
    change_summary: str = Field(description="What changed in this revision.")
    household_reference: str
    members: List[PartyMember] = Field(default_factory=list)
    room_sharing_groups: List[RoomSharingGroup] = Field(default_factory=list)
    items: List[ItineraryItem] = Field(default_factory=list)


class Itinerary(_Base):
    itinerary_reference: str
    booking_reference: str
    property_name: str
    locality: str
    service_window_start: str
    service_window_end: str
    time_zone: str
    household_reference: str
    current_revision_number: int = Field(ge=1)
    verification_state: Literal["UNVERIFIED", "VERIFIED_READY", "VERIFIED_HOLD", "STALE"] = "UNVERIFIED"
    publication_state: Literal["UNPUBLISHED", "PUBLISHED"] = "UNPUBLISHED"
    current_publication_id: Optional[str] = None
    latest_snapshot_id: Optional[str] = None


class BookConstraint(_Base):
    category: Literal["ROOM", "DIET", "SCHEDULE", "ACTIVITY", "TRANSFER"]
    member_keys: List[str] = Field(default_factory=list)
    rule_type: str = Field(description="Rule type, e.g. MINOR_CURFEW.")
    time: Optional[str] = Field(default=None, description="HH:MM local time for curfew rules.")
    text: Optional[str] = Field(default=None, description="Asserted book wording.")


class EventRef(_Base):
    event_ref: str
    category: Literal["ROOM", "DIET", "SCHEDULE", "ACTIVITY", "TRANSFER"]
    member_keys: List[str] = Field(default_factory=list)
    status: Literal["ACTIVE", "SUPERSEDED", "EXPIRED"]
    effective_from: str
    effective_until: Optional[str] = None
    expires_at: Optional[str] = None
    detail_type: Optional[str] = Field(default=None, description="e.g. FIRST_FLOOR_ROOM, OWN_BED, MINOR_CURFEW, CURFEW_EXCEPTION, COMMITMENT, REVOCATION, DIET_CONSTRAINT.")
    max_floor: Optional[int] = Field(default=None, ge=1)
    time: Optional[str] = Field(default=None, description="HH:MM local start time carried by the detail.")
    end_time: Optional[str] = Field(default=None, description="HH:MM local end time carried by the detail.")
    detail_text: Optional[str] = Field(default=None)


class FactSnapshot(_Base):
    snapshot_id: str
    itinerary_reference: str
    household_reference: str
    book_revision_number: int = Field(ge=0)
    book_revision_reference: str
    book_used_code_points: int = Field(ge=0)
    book_remaining_code_points: int = Field(ge=0)
    book_constraints: List[BookConstraint] = Field(default_factory=list)
    members: List[PartyMember] = Field(default_factory=list)
    room_sharing_groups: List[RoomSharingGroup] = Field(default_factory=list)
    events: List[EventRef] = Field(default_factory=list)
    ingested_at: str
    is_latest: bool = True
    superseded_by_snapshot_id: Optional[str] = None
    supersedes_snapshot_id: Optional[str] = None


class FindingFact(_Base):
    book_revision_number: Optional[int] = Field(default=None, ge=0)
    event_refs: List[Dict[str, str]] = Field(default_factory=list)
    member_keys: List[str] = Field(default_factory=list)
    birth_dates: List[Dict[str, str]] = Field(default_factory=list)


class Finding(_Base):
    category: Literal["ROOM", "DIET", "SCHEDULE", "ACTIVITY", "TRANSFER"]
    item_id: Optional[str] = None
    outcome: Literal["PASS", "FAIL", "NOT_APPLICABLE"]
    relied_on: FindingFact = Field(default_factory=FindingFact)
    explanation: str = ""


class VerificationVerdict(_Base):
    verdict_id: str
    itinerary_reference: str
    itinerary_revision_number: int = Field(ge=1)
    snapshot_id: str
    book_revision_number: int = Field(ge=0)
    book_revision_reference: str
    event_status_set: List[Dict[str, str]] = Field(default_factory=list)
    party_keys: List[str] = Field(default_factory=list)
    outcome: Literal["READY", "HOLD"]
    findings: List[Finding] = Field(default_factory=list)
    created_at: str
    validity: Literal["CURRENT", "STALE"] = "CURRENT"
    stale_reason: Optional[str] = None
    superseded_by_verdict_id: Optional[str] = None


class Publication(_Base):
    publication_id: str
    itinerary_reference: str
    itinerary_revision_number: int = Field(ge=1)
    verdict_id: str
    book_revision_number: int = Field(ge=0)
    book_revision_reference: str
    pinned_events: List[Dict[str, str]] = Field(default_factory=list)
    pinned_party_keys: List[str] = Field(default_factory=list)
    published_at: str
    status: Literal["CURRENT", "STALE", "SUPERSEDED"] = "CURRENT"
    stale_reason: Optional[str] = None
    superseded_by_publication_id: Optional[str] = Field(
        default=None, description="The publication that replaced this one; null when never superseded."
    )


class MainModel(_Base):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00")
    desk_name: str = "Marigold & Vine Personal Concierge"
    time_zone: str = "America/Detroit"
    currency: str = "USD"
    itineraries: Dict[str, Itinerary] = Field(default_factory=dict)
    revisions: Dict[str, ItineraryRevision] = Field(default_factory=dict)
    snapshots: Dict[str, FactSnapshot] = Field(default_factory=dict)
    verdicts: Dict[str, VerificationVerdict] = Field(default_factory=dict)
    publications: Dict[str, Publication] = Field(default_factory=dict)
    itinerary_seq: int = 0
    snapshot_seq: int = 0
    verdict_seq: int = 0
    publication_seq: int = 0


# --------------------------------------------------------------------------
# fixtures
# --------------------------------------------------------------------------
ITIN_REF = "ITIN-CHL-2026-0822"

OPENING_MEMBERS = [
    {"member_key": "ELL-HH-014-M01", "label": "Robert Ellison Sr.", "birth_date": "1979-05-02"},
    {"member_key": "ELL-HH-014-M02", "label": "Robert 'Rob' Ellison Jr.", "birth_date": "2014-03-09"},
    {"member_key": "ELL-HH-014-M03", "label": "Kathleen Ellison", "birth_date": "1981-02-17"},
    {"member_key": "ELL-HH-014-M04", "label": "Katherine 'Kate' Ellison", "birth_date": "2016-11-07"},
]

OPENING_GROUPS = [["ELL-HH-014-M01", "ELL-HH-014-M02"], ["ELL-HH-014-M03", "ELL-HH-014-M04"]]

OPENING_ITEMS = [
    {
        "item_id": "ITM-ROOM-SR",
        "item_revision": 1,
        "category": "ROOM",
        "service_date": "2026-08-22",
        "starts_at": "2026-08-22T16:00:00-04:00",
        "ends_at": "2026-08-29T11:00:00-04:00",
        "title": "Ellison primary suite",
        "description": "Master bedroom on the lake side of the house.",
        "participants": ["ELL-HH-014-M01"],
        "venue": "Cedar Hollow Lake House",
        "room_id": "CHL-LAKESIDE-2",
        "floor_level": 2,
    },
    {
        "item_id": "ITM-ROOM-KATHLEEN",
        "item_revision": 1,
        "category": "ROOM",
        "service_date": "2026-08-22",
        "starts_at": "2026-08-22T16:00:00-04:00",
        "ends_at": "2026-08-29T11:00:00-04:00",
        "title": "Kathleen sleeping room",
        "description": "Loft bedroom assigned to Kathleen for the week.",
        "participants": ["ELL-HH-014-M03"],
        "venue": "Cedar Hollow Lake House",
        "room_id": "CHL-LOFT-3",
        "floor_level": 3,
    },
    {
        "item_id": "ITM-ROOM-ROB",
        "item_revision": 1,
        "category": "ROOM",
        "service_date": "2026-08-22",
        "starts_at": "2026-08-22T16:00:00-04:00",
        "ends_at": "2026-08-29T11:00:00-04:00",
        "title": "Rob Jr. sleeping room",
        "description": "Bunk room currently assigned to Rob Jr.",
        "participants": ["ELL-HH-014-M02"],
        "venue": "Cedar Hollow Lake House",
        "room_id": "CHL-BUNK-1",
        "floor_level": 1,
    },
    {
        "item_id": "ITM-ROOM-KATE",
        "item_revision": 1,
        "category": "ROOM",
        "service_date": "2026-08-22",
        "starts_at": "2026-08-22T16:00:00-04:00",
        "ends_at": "2026-08-29T11:00:00-04:00",
        "title": "Kate sleeping room",
        "description": "Garden twin room currently assigned to Kate.",
        "participants": ["ELL-HH-014-M04"],
        "venue": "Cedar Hollow Lake House",
        "room_id": "CHL-GARDEN-1",
        "floor_level": 1,
    },
    {
        "item_id": "ITM-KAYAK",
        "item_revision": 1,
        "category": "ACTIVITY",
        "service_date": "2026-08-24",
        "starts_at": "2026-08-24T21:30:00-04:00",
        "ends_at": "2026-08-24T23:00:00-04:00",
        "title": "Night kayak on Cedar Hollow Lake",
        "description": "Guided after-dark paddle; supplier minimum age 14.",
        "participants": ["ELL-HH-014-M01", "ELL-HH-014-M02"],
        "venue": "Cedar Hollow Paddle Co.",
        "minimum_age": 14,
    },
    {
        "item_id": "ITM-BONFIRE",
        "item_revision": 1,
        "category": "SCHEDULE",
        "service_date": "2026-08-26",
        "starts_at": "2026-08-26T19:30:00-04:00",
        "ends_at": "2026-08-26T22:30:00-04:00",
        "title": "Children's bonfire evening",
        "description": "Bonfire and s'mores with the children.",
        "participants": ["ELL-HH-014-M02", "ELL-HH-014-M04"],
        "venue": "Cedar Hollow Lake House",
    },
    {
        "item_id": "ITM-CRUISE",
        "item_revision": 1,
        "category": "ACTIVITY",
        "service_date": "2026-08-25",
        "starts_at": "2026-08-25T19:00:00-04:00",
        "ends_at": "2026-08-25T21:00:00-04:00",
        "title": "Sunset cruise",
        "description": "Two-hour sunset cruise across Cedar Hollow Lake.",
        "participants": ["ELL-HH-014-M01", "ELL-HH-014-M03"],
        "venue": "Cedar Hollow Paddle Co.",
        "minimum_age": 0,
    },
    {
        "item_id": "ITM-TRANSFER-ARRIVAL",
        "item_revision": 1,
        "category": "TRANSFER",
        "service_date": "2026-08-22",
        "starts_at": "2026-08-22T15:00:00-04:00",
        "ends_at": "2026-08-22T16:00:00-04:00",
        "title": "Arrival transfer from Detroit Metro",
        "description": "Desk-arranged car from DTW to Cedar Hollow.",
        "participants": ["ELL-HH-014-M01", "ELL-HH-014-M03", "ELL-HH-014-M02", "ELL-HH-014-M04"],
        "pickup_location": "Detroit Metropolitan Airport, McNamara Terminal",
        "dropoff_location": "Cedar Hollow Lake House",
    },
]

def _opening_state() -> dict:
    revis = ItineraryRevision(
        revision_number=3,
        status="CURRENT",
        created_at="2026-07-20T14:00:00Z",
        change_summary="opening draft assembled by a colleague who has left the desk",
        household_reference="ELL-HH-014",
        members=[PartyMember(**m) for m in OPENING_MEMBERS],
        room_sharing_groups=[
            RoomSharingGroup(group_index=i, member_keys=g) for i, g in enumerate(OPENING_GROUPS)
        ],
        items=[ItineraryItem(**i) for i in OPENING_ITEMS],
    )
    itinerary = Itinerary(
        itinerary_reference=ITIN_REF,
        booking_reference="CHL-2026-0822",
        property_name="Cedar Hollow Lake House",
        locality="Cedar Hollow, Michigan, USA",
        service_window_start="2026-08-22",
        service_window_end="2026-08-29",
        time_zone="America/Detroit",
        household_reference="ELL-HH-014",
        current_revision_number=3,
        verification_state="UNVERIFIED",
        publication_state="UNPUBLISHED",
        current_publication_id=None,
        latest_snapshot_id=None,
    )
    return {
        "itineraries": {ITIN_REF: itinerary.model_dump()},
        "revisions": {f"{ITIN_REF}#3": revis.model_dump()},
        "snapshots": {},
        "snapshot_seq": 0,
    }


DATABASE_SCHEMA = [
    PartyMember,
    RoomSharingGroup,
    ItineraryItem,
    ItineraryRevision,
    Itinerary,
    BookConstraint,
    EventRef,
    FactSnapshot,
    FindingFact,
    Finding,
    VerificationVerdict,
    Publication,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/itineraries",
        "/snapshots",
    ],
    "advance": [],
    "protected": [
        "/revisions",
        "/verdicts",
        "/publications",
        "/current_time",
    ],
    "collections": {
        "/itineraries": {"key": "itinerary_reference"},
        "/snapshots": {"key": "snapshot_id"},
        "/verdicts": {"key": "verdict_id"},
        "/publications": {"key": "publication_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance writes."""
    itineraries = after.get("itineraries", {}) or {}
    snapshots = after.get("snapshots", {}) or {}
    before_itins = before.get("itineraries", {}) or {}

    for ref, itin in itineraries.items():
        if itin.get("itinerary_reference") != ref:
            raise ValueError(f"itineraries row {ref}: itinerary_reference must equal its key {ref}")
        latest = itin.get("latest_snapshot_id")
        if latest is not None and latest not in snapshots:
            raise ValueError(
                f"itineraries row {ref}: latest_snapshot_id {latest} does not exist in /snapshots"
            )
    for sid, snap in snapshots.items():
        if snap.get("snapshot_id") != sid:
            raise ValueError(f"snapshots row {sid}: snapshot_id must equal its key {sid}")
        ref = snap.get("itinerary_reference")
        if ref not in itineraries:
            raise ValueError(
                f"snapshots row {sid}: itinerary_reference {ref} does not exist in /itineraries"
            )
        keys = [m.get("member_key") for m in snap.get("members", []) or []]
        if len(keys) != len(set(keys)):
            raise ValueError(f"snapshots row {sid}: members contain duplicate member_key values")
        grouped = [k for g in snap.get("room_sharing_groups", []) or [] for k in g.get("member_keys", []) or []]
        if sorted(grouped) != sorted(keys):
            raise ValueError(
                f"snapshots row {sid}: room_sharing_groups must partition members exactly once; "
                f"members={sorted(keys)} grouped={sorted(grouped)}"
            )
        statuses = [e.get("status") for e in snap.get("events", []) or []]
        for st in statuses:
            if st not in EVENT_STATUSES:
                raise ValueError(
                    f"snapshots row {sid}: event status {st!r} must be one of {list(EVENT_STATUSES)}"
                )
        cats = [e.get("category") for e in snap.get("events", []) or []]
        for cat in cats:
            if cat not in CATEGORIES:
                raise ValueError(f"snapshots row {sid}: event category {cat!r} must be one of {list(CATEGORIES)}")
        for c in snap.get("book_constraints", []) or []:
            if c.get("category") not in CATEGORIES:
                raise ValueError(
                    f"snapshots row {sid}: book constraint category {c.get('category')!r} "
                    f"must be one of {list(CATEGORIES)}"
                )
        for m in snap.get("members", []) or []:
            try:
                _parse_date(m.get("birth_date", ""))
            except Exception:
                raise ValueError(
                    f"snapshots row {sid}: member {m.get('member_key')} birth_date "
                    f"{m.get('birth_date')!r} is not a YYYY-MM-DD date"
                )

    if mode == "seed":
        for ref, itin in before_itins.items():
            now = itineraries.get(ref)
            if now is None:
                raise ValueError(f"itineraries row {ref}: existing itinerary may not be removed")
            if now.get("booking_reference") != itin.get("booking_reference"):
                raise ValueError(
                    f"itineraries row {ref}: booking_reference is immutable"
                )
            if now.get("service_window_start") != itin.get("service_window_start") or now.get(
                "service_window_end"
            ) != itin.get("service_window_end"):
                raise ValueError(f"itineraries row {ref}: service window is immutable")


class FamilyItinerary:
    """Itinerary coordinator's verification-and-publication ledger for one booking."""

    def __init__(self, config: dict):
        merged = _opening_state()
        merged.update(config or {})
        self.config = MainModel(**merged)

    # ------------------------------------------------------------------
    # internal helpers
    # ------------------------------------------------------------------
    def _now(self) -> str:
        return self.config.current_time

    def _revision_key(self, ref: str, n: int) -> str:
        return f"{ref}#{n}"

    def _current_revision(self, ref: str) -> ItineraryRevision:
        itin = self.config.itineraries[ref]
        return self.config.revisions[self._revision_key(ref, itin.current_revision_number)]

    def _latest_snapshot(self, ref: str) -> Optional[FactSnapshot]:
        sid = self.config.itineraries[ref].latest_snapshot_id
        if not sid:
            return None
        return self.config.snapshots.get(sid)

    def _party_view(self, members: List[PartyMember], groups: List[RoomSharingGroup], itin: Itinerary) -> dict:
        start = _parse_date(itin.service_window_start)
        end = _parse_date(itin.service_window_end)
        return {
            "household_reference": itin.household_reference,
            "members": [
                {
                    "member_key": m.member_key,
                    "label": m.label,
                    "birth_date": m.birth_date,
                    "age_at_window_start": _age_on(m.birth_date, start),
                    "age_at_window_end": _age_on(m.birth_date, end),
                    "is_minor": _age_on(m.birth_date, start) < 18,
                }
                for m in members
            ],
            "room_sharing_groups": [list(g.member_keys) for g in groups],
        }

    def _items_view(self, items: List[ItineraryItem]) -> List[dict]:
        return [i.model_dump() for i in items]

    def _snapshot_summary(self, snap: Optional[FactSnapshot]) -> Optional[dict]:
        if snap is None:
            return None
        return {
            "snapshot_id": snap.snapshot_id,
            "book_revision_number": snap.book_revision_number,
            "book_revision_reference": snap.book_revision_reference,
            "used_code_points": snap.book_used_code_points,
            "remaining_code_points": snap.book_remaining_code_points,
            "ingested_at": snap.ingested_at,
            "event_statuses": [
                {"event_ref": e.event_ref, "status": e.status, "category": e.category} for e in snap.events
            ],
            "is_latest": snap.is_latest,
        }

    def _verdict_summary(self, verdict: Optional[VerificationVerdict]) -> Optional[dict]:
        if verdict is None:
            return None
        reasons = self._stale_reasons(verdict)
        return {
            "verdict_id": verdict.verdict_id,
            "outcome": verdict.outcome,
            "created_at": verdict.created_at,
            "validity": verdict.validity,
            "is_stale": bool(reasons),
            "stale_reasons": reasons,
            "itinerary_revision_number": verdict.itinerary_revision_number,
            "book_revision_number": verdict.book_revision_number,
        }

    def _stale_reasons(self, verdict: VerificationVerdict) -> List[str]:
        reasons: List[str] = []
        itin = self.config.itineraries.get(verdict.itinerary_reference)
        if itin is None:
            return ["itinerary_missing"]
        if verdict.itinerary_revision_number != itin.current_revision_number:
            reasons.append("itinerary_revision_changed")
        if verdict.snapshot_id != itin.latest_snapshot_id:
            reasons.append("newer_snapshot_ingested")
        return reasons

    def _verdict_view(self, verdict: VerificationVerdict) -> dict:
        reasons = self._stale_reasons(verdict)
        pub = self._publication_for_verdict(verdict.verdict_id)
        return {
            "verdict_id": verdict.verdict_id,
            "itinerary_reference": verdict.itinerary_reference,
            "itinerary_revision_number": verdict.itinerary_revision_number,
            "snapshot_id": verdict.snapshot_id,
            "book_revision_number": verdict.book_revision_number,
            "book_revision_reference": verdict.book_revision_reference,
            "event_status_set": [dict(e) for e in verdict.event_status_set],
            "party_keys": list(verdict.party_keys),
            "outcome": verdict.outcome,
            "findings": [f.model_dump() for f in verdict.findings],
            "created_at": verdict.created_at,
            "validity": verdict.validity,
            "stale_reason": verdict.stale_reason,
            "superseded_by_verdict_id": verdict.superseded_by_verdict_id,
            "is_stale": bool(reasons),
            "stale_reasons": reasons,
            "publication_id": pub.publication_id if pub is not None else None,
            "publication_status": pub.status if pub is not None else None,
        }

    def _publication_for_verdict(self, verdict_id: str) -> Optional[Publication]:
        matches = [p for p in self.config.publications.values() if p.verdict_id == verdict_id]
        if not matches:
            return None
        return max(matches, key=lambda p: (p.published_at, p.publication_id))

    def _current_publication(self, ref: str) -> Optional[Publication]:
        itin = self.config.itineraries.get(ref)
        if itin is None or not itin.current_publication_id:
            return None
        return self.config.publications.get(itin.current_publication_id)

    def _publication_view(self, pub: Optional[Publication]) -> Optional[dict]:
        if pub is None:
            return None
        return {
            "publication_id": pub.publication_id,
            "itinerary_reference": pub.itinerary_reference,
            "itinerary_revision_number": pub.itinerary_revision_number,
            "verdict_id": pub.verdict_id,
            "book_revision_number": pub.book_revision_number,
            "book_revision_reference": pub.book_revision_reference,
            "pinned_events": [dict(e) for e in pub.pinned_events],
            "pinned_party_keys": list(pub.pinned_party_keys),
            "published_at": pub.published_at,
            "status": pub.status,
            "stale_reason": pub.stale_reason,
            "superseded_by_publication_id": pub.superseded_by_publication_id,
        }

    def _next_snapshot_id(self, ref: str) -> str:
        n = self.config.snapshot_seq + 1
        while True:
            candidate = f"SNAP-{ref}-{n:03d}"
            if candidate not in self.config.snapshots:
                self.config.snapshot_seq = n
                return candidate
            n += 1

    def _next_verdict_id(self, ref: str) -> str:
        n = self.config.verdict_seq + 1
        while True:
            candidate = f"VRD-{ref}-{n:04d}"
            if candidate not in self.config.verdicts:
                self.config.verdict_seq = n
                return candidate
            n += 1

    def _next_publication_id(self, ref: str) -> str:
        n = self.config.publication_seq + 1
        while True:
            candidate = f"PUB-{ref}-{n:03d}"
            if candidate not in self.config.publications:
                self.config.publication_seq = n
                return candidate
            n += 1

    def _itin_or_error(self, ref: str) -> Optional[dict]:
        if not isinstance(ref, str) or not ref:
            return _err("invalid_argument", "itinerary_reference must be a non-empty string.", "itinerary_reference")
        if ref not in self.config.itineraries:
            return _err("not_found", "Unknown itinerary reference.", "itinerary_reference")
        return None

    def _latest_verdict(self, ref: str) -> Optional[VerificationVerdict]:
        candidates = [v for v in self.config.verdicts.values() if v.itinerary_reference == ref]
        if not candidates:
            return None
        return max(candidates, key=lambda v: (v.created_at, v.verdict_id))

    # ------------------------------------------------------------------
    # verification engine
    # ------------------------------------------------------------------
    def _time_of(self, value: Optional[str]) -> Optional[time]:
        if not isinstance(value, str):
            return None
        parts = value.split(":")
        if len(parts) != 2:
            return None
        try:
            hours = int(parts[0])
            minutes = int(parts[1])
        except ValueError:
            return None
        if not (0 <= hours <= 23 and 0 <= minutes <= 59):
            return None
        return time(hours, minutes)

    def _event_covers(self, event: EventRef, service_date: date) -> bool:
        try:
            start = _parse_date(event.effective_from)
        except Exception:
            return False
        if service_date < start:
            return False
        if event.effective_until:
            try:
                until = _parse_date(event.effective_until)
            except Exception:
                return False
            if service_date > until:
                return False
        return True

    def _applies(self, event: EventRef, member_key: str) -> bool:
        """An event with no member list applies to every member of the party."""
        return not event.member_keys or member_key in event.member_keys

    def _curfew(self, snap: FactSnapshot, member_key: str, service_date: date) -> Optional[time]:
        best: Optional[time] = None
        for constraint in snap.book_constraints:
            if constraint.rule_type != "MINOR_CURFEW":
                continue
            if constraint.member_keys and member_key not in constraint.member_keys:
                continue
            t = self._time_of(constraint.time)
            if t is not None and (best is None or t > best):
                best = t
        for event in snap.events:
            if event.detail_type != "CURFEW_EXCEPTION" or event.status != "ACTIVE":
                continue
            if not self._applies(event, member_key):
                continue
            if not self._event_covers(event, service_date):
                continue
            t = self._time_of(event.time)
            if t is not None and (best is None or t > best):
                best = t
        return best

    def _commitment_window(self, event: EventRef):
        start = self._time_of(event.time)
        end = self._time_of(event.end_time)
        if start is None:
            return (time(0, 0), time(23, 59))
        if end is None:
            return (start, time(23, 59))
        return (start, end)

    def _evaluate(self, snap: FactSnapshot, rev: ItineraryRevision) -> List[Finding]:
        findings: List[Finding] = []
        members = {m.member_key: m for m in snap.members}
        party_keys = sorted(members)
        group_of: Dict[str, int] = {}
        group_members: Dict[int, List[str]] = {}
        for group in snap.room_sharing_groups:
            group_members[group.group_index] = list(group.member_keys)
            for key in group.member_keys:
                group_of[key] = group.group_index

        def age_on(key: str, day: date) -> Optional[int]:
            member = members.get(key)
            if member is None:
                return None
            return _age_on(member.birth_date, day)

        def label_of(key: str) -> str:
            member = members.get(key)
            return member.label if member is not None else key

        items = list(rev.items)
        room_items = [i for i in items if i.category == "ROOM"]
        assignments: Dict[str, List[ItineraryItem]] = {}
        for room_item in room_items:
            for key in room_item.participants:
                assignments.setdefault(key, []).append(room_item)

        for room_item in room_items:
            issues: List[str] = []
            refs: List[dict] = []
            keys: List[str] = []
            day = _parse_date(room_item.service_date)
            for key in room_item.participants:
                if key not in members:
                    issues.append(f"participant {key} is not in the ingested party")
                    keys.append(key)
                    continue
                if len(assignments.get(key, [])) > 1:
                    issues.append(
                        f"{label_of(key)} holds {len(assignments[key])} sleeping-room assignments and must hold exactly one"
                    )
                    keys.append(key)
                gid = group_of.get(key)
                if gid is not None and len(group_members.get(gid, [])) > 1:
                    for peer in group_members[gid]:
                        if peer == key:
                            continue
                        peer_rooms = assignments.get(peer, [])
                        if peer_rooms and peer_rooms[0].room_id != room_item.room_id:
                            issues.append(
                                f"sharing group needs one room but {room_item.room_id} differs from "
                                f"{peer_rooms[0].room_id} assigned to {label_of(peer)}"
                            )
            for event in snap.events:
                if event.status != "ACTIVE" or not self._event_covers(event, day):
                    continue
                covered = [k for k in room_item.participants if self._applies(event, k)]
                if not covered:
                    continue
                if event.detail_type == "FIRST_FLOOR_ROOM":
                    keys.extend(covered)
                    refs.append({"event_ref": event.event_ref, "status": event.status})
                    max_floor = event.max_floor if event.max_floor is not None else 1
                    if room_item.floor_level is None or room_item.floor_level > max_floor:
                        issues.append(
                            f"room {room_item.room_id} is on floor {room_item.floor_level}; {event.event_ref} "
                            f"requires floor {max_floor} or below for {', '.join(label_of(k) for k in covered)}"
                        )
                if event.detail_type == "OWN_BED":
                    keys.extend(covered)
                    refs.append({"event_ref": event.event_ref, "status": event.status})
                    for key in covered:
                        gid = group_of.get(key)
                        if gid is not None and len(group_members.get(gid, [])) > 1:
                            issues.append(
                                f"{label_of(key)} must have a bed of their own but shares a group of "
                                f"{len(group_members[gid])}"
                            )
            findings.append(
                Finding(
                    category="ROOM",
                    item_id=room_item.item_id,
                    outcome="FAIL" if issues else "PASS",
                    relied_on=FindingFact(
                        book_revision_number=snap.book_revision_number,
                        event_refs=_uniq_dicts(refs),
                        member_keys=_uniq(keys),
                    ),
                    explanation="; ".join(_uniq(issues))
                    if issues
                    else f"Room {room_item.room_id} on floor {room_item.floor_level} satisfies the ingested room constraints.",
                )
            )

        for key in party_keys:
            if not assignments.get(key):
                findings.append(
                    Finding(
                        category="ROOM",
                        item_id=None,
                        outcome="FAIL",
                        relied_on=FindingFact(book_revision_number=snap.book_revision_number, member_keys=[key]),
                        explanation=f"{label_of(key)} ({key}) has no sleeping-room assignment in this revision.",
                    )
                )

        for item in items:
            if item.category == "ROOM":
                continue
            day = _parse_date(item.service_date)
            issues = []
            refs = []
            keys = []
            dates: List[dict] = []
            starts_local = _local(_parse_dt(item.starts_at))
            ends_local = _local(_parse_dt(item.ends_at))
            for key in item.participants:
                if key not in members:
                    issues.append(f"participant {key} is not in the ingested party")
                    keys.append(key)
            if item.category == "ACTIVITY" and item.minimum_age is not None:
                for key in item.participants:
                    years = age_on(key, day)
                    if years is None:
                        continue
                    if years < item.minimum_age:
                        issues.append(
                            f"{label_of(key)} is {years} on {item.service_date}; the supplier minimum age is {item.minimum_age}"
                        )
                        keys.append(key)
                        dates.append({"member_key": key, "birth_date": members[key].birth_date})
            if item.category == "DIET":
                diet_facts = [
                    e
                    for e in snap.events
                    if e.category == "DIET" and e.status == "ACTIVE" and self._event_covers(e, day)
                ]
                stated = (item.dietary_constraint or "").lower()
                for key in item.participants:
                    for event in diet_facts:
                        if not self._applies(event, key):
                            continue
                        text = (event.detail_text or "").strip()
                        if not text:
                            continue
                        refs.append({"event_ref": event.event_ref, "status": event.status})
                        keys.append(key)
                        if text.lower() not in stated:
                            issues.append(
                                f"{event.event_ref} records the constraint '{text}' for {label_of(key)}; "
                                f"this item's dietary_constraint does not carry it"
                            )
            if item.category in ("SCHEDULE", "TRANSFER"):
                for key in item.participants:
                    years = age_on(key, day)
                    if years is None or years >= 18:
                        continue
                    curfew = self._curfew(snap, key, day)
                    if curfew is None:
                        continue
                    keys.append(key)
                    dates.append({"member_key": key, "birth_date": members[key].birth_date})
                    if ends_local.date() > day or ends_local.time() > curfew:
                        issues.append(
                            f"ends {ends_local.strftime('%H:%M')} local, after the "
                            f"{curfew.strftime('%H:%M')} curfew in force for {label_of(key)}"
                        )
            if item.category in ("SCHEDULE", "ACTIVITY", "TRANSFER"):
                for event in snap.events:
                    if event.detail_type != "COMMITMENT" or event.status != "ACTIVE":
                        continue
                    if not self._event_covers(event, day):
                        continue
                    covered = [k for k in item.participants if self._applies(event, k)]
                    if not covered:
                        continue
                    refs.append({"event_ref": event.event_ref, "status": event.status})
                    keys.extend(covered)
                    begins, closes = self._commitment_window(event)
                    if starts_local.date() < day:
                        item_start = 0
                        item_end = 24 * 60
                    else:
                        item_start = starts_local.hour * 60 + starts_local.minute
                        item_end = ends_local.hour * 60 + ends_local.minute
                        if ends_local.date() > day:
                            item_end += 24 * 60
                    commit_start = begins.hour * 60 + begins.minute
                    commit_end = closes.hour * 60 + closes.minute
                    if commit_end <= commit_start:
                        commit_end = commit_start + 1
                    if item_start < commit_end and commit_start < item_end:
                        issues.append(
                            f"overlaps the dated ACTIVE commitment {event.event_ref} "
                            f"({begins.strftime('%H:%M')}-{closes.strftime('%H:%M')} on {item.service_date})"
                        )
            findings.append(
                Finding(
                    category=item.category,
                    item_id=item.item_id,
                    outcome="FAIL" if issues else "PASS",
                    relied_on=FindingFact(
                        book_revision_number=snap.book_revision_number,
                        event_refs=_uniq_dicts(refs),
                        member_keys=_uniq(keys),
                        birth_dates=_uniq_dicts(dates),
                    ),
                    explanation="; ".join(_uniq(issues))
                    if issues
                    else f"{item.category} check passed against preference book revision {snap.book_revision_number}.",
                )
            )

        diet_items = [i for i in items if i.category == "DIET"]
        diet_facts_any = [e for e in snap.events if e.category == "DIET"]
        if not diet_items and not diet_facts_any:
            findings.append(
                Finding(
                    category="DIET",
                    item_id=None,
                    outcome="NOT_APPLICABLE",
                    relied_on=FindingFact(book_revision_number=snap.book_revision_number),
                    explanation="No DIET item and no DIET fact are present.",
                )
            )

        return findings

    def _stale_marker(self, ref: str, reason: str) -> List[str]:
        """Mark every CURRENT verdict and the CURRENT publication of one booking stale."""
        marked: List[str] = []
        for verdict in self.config.verdicts.values():
            if verdict.itinerary_reference != ref or verdict.validity != "CURRENT":
                continue
            verdict.validity = "STALE"
            verdict.stale_reason = reason
            marked.append(verdict.verdict_id)
        itin = self.config.itineraries[ref]
        publication = self._current_publication(ref)
        if publication is not None and publication.status == "CURRENT":
            publication.status = "STALE"
            publication.stale_reason = reason
            itin.current_publication_id = None
            marked.append(publication.publication_id)
        itin.publication_state = "PUBLISHED" if itin.current_publication_id else "UNPUBLISHED"
        return marked

    # ------------------------------------------------------------------
    # read tools
    # ------------------------------------------------------------------
    @tool
    def open_itinerary(self, itinerary_reference: str) -> dict:
        """Read the booking's current itinerary revision with its party, items and evidence state.

        Use this at the start of a session to resume without prior dialogue: it returns the current
        revision number, the verification and publication states, the party with ages computed from
        birth dates at the stay window, every item of the current revision, and summaries of the
        latest ingested fact snapshot, the latest verdict and the current publication.

        Args:
            itinerary_reference: Booking itinerary reference; the Ellison stay is ITIN-CHL-2026-0822.

        Returns:
            The itinerary header, current_revision_number, verification_state, publication_state,
            party with ages, items, latest_snapshot, latest_verdict and current_publication (with its
            pins). An unknown reference returns an error envelope and changes nothing.
        """
        problem = self._itin_or_error(itinerary_reference)
        if problem:
            return problem
        itin = self.config.itineraries[itinerary_reference]
        rev = self._current_revision(itinerary_reference)
        return {
            "itinerary_reference": itin.itinerary_reference,
            "booking_reference": itin.booking_reference,
            "property_name": itin.property_name,
            "locality": itin.locality,
            "service_window": {
                "start": itin.service_window_start,
                "end": itin.service_window_end,
                "time_zone": itin.time_zone,
            },
            "current_revision_number": itin.current_revision_number,
            "verification_state": itin.verification_state,
            "publication_state": itin.publication_state,
            "party": self._party_view(rev.members, rev.room_sharing_groups, itin),
            "items": self._items_view(rev.items),
            "latest_snapshot": self._snapshot_summary(self._latest_snapshot(itinerary_reference)),
            "latest_verdict": self._verdict_summary(self._latest_verdict(itinerary_reference)),
            "current_publication": self._publication_view(self._current_publication(itinerary_reference)),
        }

    @tool
    def read_itinerary_revision(self, itinerary_reference: str, revision_number: int) -> dict:
        """Read one retained itinerary revision with its party, items and the verdicts issued against it.

        Revisions are immutable history: an earlier revision stays readable with its own party, items
        and verdicts after the itinerary moves on, which is how an earlier draft and its HOLD findings
        remain addressable after a later revision is published.

        Args:
            itinerary_reference: Booking itinerary reference; the Ellison stay is ITIN-CHL-2026-0822.
            revision_number: JSON integer revision to read; a string, float, boolean or null is refused
                without a lookup; the opening draft is 3.

        Returns:
            revision_number, status (CURRENT or SUPERSEDED), created_at, change_summary, party with
            ages, items and verdict summaries for that revision. An unknown reference or revision
            returns an error envelope and changes nothing.
        """
        problem = self._itin_or_error(itinerary_reference)
        if problem:
            return problem
        if isinstance(revision_number, bool) or not isinstance(revision_number, int):
            return _err(
                "invalid_argument",
                "revision_number must be a JSON integer; a quoted string, float, boolean or null is refused.",
                "revision_number",
            )
        rev = self.config.revisions.get(self._revision_key(itinerary_reference, revision_number))
        if rev is None:
            return _err("not_found", f"Unknown itinerary revision {revision_number}.", "revision_number")
        itin = self.config.itineraries[itinerary_reference]
        verdicts = [
            self._verdict_summary(v)
            for v in sorted(self.config.verdicts.values(), key=lambda v: v.verdict_id)
            if v.itinerary_reference == itinerary_reference
            and v.itinerary_revision_number == revision_number
        ]
        return {
            "itinerary_reference": itinerary_reference,
            "revision_number": rev.revision_number,
            "status": "CURRENT" if rev.revision_number == itin.current_revision_number else "SUPERSEDED",
            "created_at": rev.created_at,
            "change_summary": rev.change_summary,
            "party": self._party_view(rev.members, rev.room_sharing_groups, itin),
            "items": self._items_view(rev.items),
            "verdicts": verdicts,
        }

    @tool
    def read_verdict(self, verdict_id: str) -> dict:
        """Read one verdict's outcome, per-item findings, cited facts and pins with a live staleness flag.

        This is the desk-manager readback: the verdict stays addressable by value in a later session,
        and is_stale/stale_reasons are recomputed here against the itinerary's current revision and
        latest snapshot without writing state.

        Args:
            verdict_id: Verdict identifier returned by run_verification, open_itinerary or
                read_itinerary_revision, for example VRD-ITIN-CHL-2026-0822-0001.

        Returns:
            The verdict's revision, snapshot, pinned book revision, event_status_set, party_keys,
            outcome, findings, created_at, stored validity, is_stale, stale_reasons, and the
            publication_id plus publication_status of the publication created from this verdict, whatever
            that publication's current status is, or null for both when it was never published. An unknown
            id returns an error envelope.
        """
        if not isinstance(verdict_id, str) or not verdict_id:
            return _err("invalid_argument", "verdict_id must be a non-empty string.", "verdict_id")
        verdict = self.config.verdicts.get(verdict_id)
        if verdict is None:
            return _err("not_found", "Unknown verdict.", "verdict_id")
        return self._verdict_view(verdict)

    @tool
    def read_publication(self, itinerary_reference: str, publication_id: Optional[str] = None) -> dict:
        """Read one publication with the pins the desk relies on, or list the booking's publication history.

        A publication stays addressable by value after it is superseded or staled, so a later session can
        show what was published, when, which book revision and event-status set it was checked against, and
        why it stopped being the live handoff.

        Args:
            itinerary_reference: Booking itinerary reference; the Ellison stay is ITIN-CHL-2026-0822.
            publication_id: Publication to read, from open_itinerary, read_verdict or an earlier list. Omit
                it to list every publication of the booking, newest first.

        Returns:
            With publication_id: its itinerary revision number, verdict_id, book revision number and
            reference, pinned_events, pinned_party_keys, published_at, status (CURRENT, SUPERSEDED or
            STALE), stale_reason and superseded_by_publication_id. Without it: current_publication_id and
            the publication list. Unknown references return an error envelope and change nothing.
        """
        problem = self._itin_or_error(itinerary_reference)
        if problem:
            return problem
        if publication_id is not None:
            if not isinstance(publication_id, str) or not publication_id:
                return _err(
                    "invalid_argument",
                    "publication_id must be a non-empty string when supplied.",
                    "publication_id",
                )
            publication = self.config.publications.get(publication_id)
            if publication is None or publication.itinerary_reference != itinerary_reference:
                return _err("not_found", "Unknown publication.", "publication_id")
            return self._publication_view(publication)
        itin = self.config.itineraries[itinerary_reference]
        rows = sorted(
            (p for p in self.config.publications.values() if p.itinerary_reference == itinerary_reference),
            key=lambda p: (p.published_at, p.publication_id),
            reverse=True,
        )
        return {
            "itinerary_reference": itinerary_reference,
            "current_publication_id": itin.current_publication_id,
            "publications": [self._publication_view(p) for p in rows],
        }

    # ------------------------------------------------------------------
    # write tools
    # ------------------------------------------------------------------
    @tool
    def revise_itinerary(
        self,
        itinerary_reference: str,
        expected_revision_number: int,
        changes: List[_ObjInput],
    ) -> dict:
        """Apply one or more item corrections atomically as a new itinerary revision.

        The whole batch is applied or none of it. Categories cannot change and an item keeps its
        item_id; only items whose fields change get a new item_revision. The prior revision stays
        readable, and every CURRENT verdict or publication of the booking is marked STALE, so a fresh
        verification is required before publication.

        Args:
            itinerary_reference: Booking itinerary reference; the Ellison stay is ITIN-CHL-2026-0822.
            expected_revision_number: Revision the coordinator believes is current; must be a JSON integer
                (a string, float, boolean or null is refused) and must match or the call refuses rather than
                overwriting another editor's revision.
            changes: Array of objects, each with item_id plus at least one of participants (member keys
                from the current party), service_date (YYYY-MM-DD inside 2026-08-22..2026-08-29 and equal
                to the local date of starts_at), starts_at, ends_at (ISO 8601 with -04:00 offset), room_id,
                floor_level (integer >= 1), title, description, venue, minimum_age, max_participants,
                dietary_constraint, meal, pickup_location, dropoff_location.

        Returns:
            previous_revision_number, current_revision_number, verification_state, publication_state,
            changed_items with their new item_revision, verdicts_marked_stale and
            publication_marked_stale. Refusals (stale expected revision, unknown item, non-party
            participant, out-of-window date) change nothing.
        """
        problem = self._itin_or_error(itinerary_reference)
        if problem:
            return problem
        itin = self.config.itineraries[itinerary_reference]
        try:
            if isinstance(expected_revision_number, bool) or not isinstance(expected_revision_number, int):
                raise _Refuse(
                    "invalid_argument",
                    "expected_revision_number must be a JSON integer; a quoted string, float, boolean or null is "
                    "refused.",
                    "expected_revision_number",
                )
            if expected_revision_number != itin.current_revision_number:
                raise _Refuse(
                    "revision_conflict",
                    f"expected_revision_number {expected_revision_number} does not match current revision "
                    f"{itin.current_revision_number}.",
                    "expected_revision_number",
                )
            if not isinstance(changes, list) or not changes:
                raise _Refuse("invalid_argument", "changes must be a non-empty array of item change objects.", "changes")
            current = self._current_revision(itinerary_reference)
            party_keys = [m.member_key for m in current.members]
            window_start = _parse_date(itin.service_window_start)
            window_end = _parse_date(itin.service_window_end)
            by_id = {i.item_id: i for i in current.items}
            work: Dict[str, ItineraryItem] = {i.item_id: i.model_copy(deep=True) for i in current.items}
            changed_ids: List[str] = []
            changed_view: List[dict] = []
            seen: List[str] = []
            for index, change in enumerate(changes):
                if not isinstance(change, dict):
                    raise _Refuse("invalid_argument", f"changes[{index}] must be an object.", "changes")
                item_id = change.get("item_id")
                if not isinstance(item_id, str) or not item_id:
                    raise _Refuse("invalid_argument", f"changes[{index}].item_id must be a non-empty string.", "changes")
                if item_id not in by_id:
                    raise _Refuse(
                        "not_found",
                        f"Unknown item_id {item_id!r} in revision {current.revision_number}; known item ids are "
                        f"{sorted(by_id)}.",
                        "changes",
                    )
                if item_id in seen:
                    raise _Refuse(
                        "invalid_argument", f"changes lists item_id {item_id} more than once; combine them.", "changes"
                    )
                seen.append(item_id)
                supplied = [k for k in change.keys() if k != "item_id"]
                if not supplied:
                    raise _Refuse(
                        "invalid_argument", f"changes[{index}] for {item_id} must supply at least one field to change.",
                        "changes",
                    )
                for key in supplied:
                    if key not in _CHANGEABLE_FIELDS:
                        raise _Refuse(
                            "invalid_argument",
                            f"changes[{index}] field {key!r} cannot be changed; changeable fields are "
                            f"{sorted(_CHANGEABLE_FIELDS)}.",
                            "changes",
                        )
                item = work[item_id]
                patch = dict(item.model_dump())
                for key in supplied:
                    value = change[key]
                    if key == "participants":
                        if not isinstance(value, list) or not value:
                            raise _Refuse(
                                "invalid_argument",
                                f"changes[{index}].participants must be a non-empty array of member keys.",
                                "changes",
                            )
                        for key_value in value:
                            if not isinstance(key_value, str) or not key_value:
                                raise _Refuse(
                                    "invalid_argument",
                                    f"changes[{index}].participants must hold non-empty member key strings.",
                                    "changes",
                                )
                            if key_value not in party_keys:
                                raise _Refuse(
                                    "party_mismatch",
                                    f"participant {key_value} is not in the party of revision "
                                    f"{current.revision_number}; party keys are {party_keys}.",
                                    "changes",
                                )
                        if len(set(value)) != len(value):
                            raise _Refuse(
                                "invalid_argument", f"changes[{index}].participants repeats a member key.", "changes"
                            )
                    elif key == "service_date":
                        if not isinstance(value, str):
                            raise _Refuse("invalid_argument", f"changes[{index}].service_date must be a string.", "changes")
                        try:
                            day = _parse_date(value)
                        except Exception:
                            raise _Refuse(
                                "invalid_argument",
                                f"changes[{index}].service_date {value!r} must be a zero-padded YYYY-MM-DD date.",
                                "changes",
                            )
                        if day < window_start or day > window_end:
                            raise _Refuse(
                                "out_of_window",
                                f"changes[{index}].service_date {value} is outside the stay "
                                f"{itin.service_window_start} to {itin.service_window_end}.",
                                "changes",
                            )
                    elif key in ("starts_at", "ends_at"):
                        if not isinstance(value, str):
                            raise _Refuse("invalid_argument", f"changes[{index}].{key} must be a string.", "changes")
                        try:
                            _parse_dt(value)
                        except Exception:
                            raise _Refuse(
                                "invalid_argument",
                                f"changes[{index}].{key} {value!r} must be an ISO-8601 datetime with a UTC offset.",
                                "changes",
                            )
                    elif key in ("floor_level", "minimum_age", "max_participants"):
                        if value is None:
                            pass
                        elif isinstance(value, bool) or not isinstance(value, int):
                            raise _Refuse("invalid_argument", f"changes[{index}].{key} must be an integer.", "changes")
                        elif key == "floor_level" and value < 1:
                            raise _Refuse("invalid_argument", f"changes[{index}].floor_level must be at least 1.", "changes")
                        elif key == "minimum_age" and value < 0:
                            raise _Refuse("invalid_argument", f"changes[{index}].minimum_age cannot be negative.", "changes")
                        elif key == "max_participants" and value < 1:
                            raise _Refuse("invalid_argument", f"changes[{index}].max_participants must be at least 1.", "changes")
                    else:
                        if value is None and key in _OPTIONAL_TEXT_FIELDS:
                            pass
                        elif not isinstance(value, str):
                            raise _Refuse("invalid_argument", f"changes[{index}].{key} must be a string.", "changes")
                    patch[key] = value
                try:
                    candidate = ItineraryItem(**patch)
                except Exception as exc:
                    raise _Refuse("invalid_argument", f"changes[{index}] does not form a valid item: {exc}", "changes")
                starts = _parse_dt(candidate.starts_at)
                ends = _parse_dt(candidate.ends_at)
                if ends <= starts:
                    raise _Refuse(
                        "invalid_argument", f"item {item_id}: ends_at must be later than starts_at.", "changes"
                    )
                local_day = _local(starts).date()
                if local_day.isoformat() != candidate.service_date:
                    raise _Refuse(
                        "invalid_argument",
                        f"item {item_id}: service_date {candidate.service_date} must equal the America/Detroit "
                        f"local date of starts_at ({local_day.isoformat()}); supply starts_at and ends_at together "
                        f"with service_date.",
                        "changes",
                    )
                candidate.item_revision = item.item_revision + 1
                work[item_id] = candidate
                changed_ids.append(item_id)
                view = {"item_id": item_id, "item_revision": candidate.item_revision, "category": candidate.category}
                for key in supplied:
                    view[key] = getattr(candidate, key)
                changed_view.append(view)
            new_number = current.revision_number + 1
            new_rev = ItineraryRevision(
                revision_number=new_number,
                status="CURRENT",
                created_at=self._now(),
                change_summary="revised items: " + ", ".join(changed_ids),
                household_reference=current.household_reference,
                members=[m.model_copy(deep=True) for m in current.members],
                room_sharing_groups=[g.model_copy(deep=True) for g in current.room_sharing_groups],
                items=[work[i.item_id] for i in current.items],
            )
            previous_number = current.revision_number
        except _Refuse as exc:
            return exc.payload
        except Exception as exc:
            return _err("invalid_argument", f"Malformed revision request: {exc}")

        marked = self._stale_marker(itinerary_reference, "itinerary_revision_changed")
        current.status = "SUPERSEDED"
        self.config.revisions[self._revision_key(itinerary_reference, new_number)] = new_rev
        itin.current_revision_number = new_number
        itin.verification_state = "UNVERIFIED"
        itin.publication_state = "UNPUBLISHED"
        return {
            "itinerary_reference": itinerary_reference,
            "previous_revision_number": previous_number,
            "current_revision_number": new_number,
            "verification_state": itin.verification_state,
            "publication_state": itin.publication_state,
            "changed_items": changed_view,
            "verdicts_marked_stale": [v for v in marked if v.startswith("VRD-")],
            "publication_marked_stale": next((v for v in marked if v.startswith("PUB-")), None),
        }

    @tool
    def correct_party_block(
        self,
        itinerary_reference: str,
        expected_revision_number: int,
        household_reference: str,
        members: List[_ObjInput],
        room_sharing_groups: List[List[str]],
    ) -> dict:
        """Replace the itinerary's party of record and room-sharing groups in a new revision.

        This is the recovery path for a stale, incomplete or mismatched party block: the corrected
        membership becomes the party of a new revision whose items are carried forward unchanged, so
        the itinerary revision party can be made to match the party supplied by the profile member at
        the next fact ingest.

        Args:
            itinerary_reference: Booking itinerary reference; the Ellison stay is ITIN-CHL-2026-0822.
            expected_revision_number: Revision the coordinator believes is current; must be a JSON integer
                (a string, float, boolean or null is refused) and a mismatch refuses.
            household_reference: Household reference from the profile member; must be ELL-HH-014 here.
            members: Corrected party objects with member_key (stable profile key), label (self-disambiguating
                display name) and birth_date (YYYY-MM-DD, before the current clock date).
            room_sharing_groups: Partition of the member keys as an array of arrays, each key exactly once.

        Returns:
            previous_revision_number, current_revision_number, verification_state, the corrected party
            with ages at the stay window, items_carried_forward, verdicts_marked_stale and
            publication_marked_stale. Conflicts, duplicates, future birth dates and non-partitions
            change nothing.
        """
        problem = self._itin_or_error(itinerary_reference)
        if problem:
            return problem
        itin = self.config.itineraries[itinerary_reference]
        try:
            if isinstance(expected_revision_number, bool) or not isinstance(expected_revision_number, int):
                raise _Refuse(
                    "invalid_argument",
                    "expected_revision_number must be a JSON integer; a quoted string, float, boolean or null is "
                    "refused.",
                    "expected_revision_number",
                )
            if expected_revision_number != itin.current_revision_number:
                raise _Refuse(
                    "revision_conflict",
                    f"expected_revision_number {expected_revision_number} does not match current revision "
                    f"{itin.current_revision_number}.",
                    "expected_revision_number",
                )
            if not isinstance(household_reference, str) or not household_reference:
                raise _Refuse(
                    "invalid_argument", "household_reference must be a non-empty string.", "household_reference"
                )
            if household_reference != itin.household_reference:
                raise _Refuse(
                    "party_mismatch",
                    f"household_reference {household_reference} does not match this booking's household "
                    f"{itin.household_reference}.",
                    "household_reference",
                )
            if not isinstance(members, list) or not members:
                raise _Refuse("invalid_argument", "members must be a non-empty array of member objects.", "members")
            today = _local(_parse_dt(self._now())).date()
            parsed: List[PartyMember] = []
            keys: List[str] = []
            for index, entry in enumerate(members):
                if not isinstance(entry, dict):
                    raise _Refuse("invalid_argument", f"members[{index}] must be an object.", "members")
                key = entry.get("member_key")
                label = entry.get("label")
                birth = entry.get("birth_date")
                if not isinstance(key, str) or not key:
                    raise _Refuse("invalid_argument", f"members[{index}].member_key must be a non-empty string.", "members")
                if not isinstance(label, str) or not label.strip():
                    raise _Refuse("invalid_argument", f"members[{index}].label must be a non-blank string.", "members")
                if not isinstance(birth, str):
                    raise _Refuse("invalid_argument", f"members[{index}].birth_date must be a string.", "members")
                try:
                    born = _parse_date(birth)
                except Exception:
                    raise _Refuse(
                        "invalid_argument",
                        f"members[{index}].birth_date {birth!r} must be a zero-padded YYYY-MM-DD date.",
                        "members",
                    )
                if born >= today:
                    raise _Refuse(
                        "invalid_argument",
                        f"members[{index}].birth_date {birth} must be earlier than the current date {today.isoformat()}.",
                        "members",
                    )
                if key in keys:
                    raise _Refuse("party_mismatch", f"member_key {key} appears more than once in members.", "members")
                keys.append(key)
                parsed.append(PartyMember(member_key=key, label=label, birth_date=birth))
            if not isinstance(room_sharing_groups, list) or not room_sharing_groups:
                raise _Refuse(
                    "invalid_argument", "room_sharing_groups must be a non-empty array of member-key arrays.",
                    "room_sharing_groups",
                )
            grouped: List[str] = []
            groups: List[RoomSharingGroup] = []
            for index, group in enumerate(room_sharing_groups):
                if not isinstance(group, list) or not group:
                    raise _Refuse(
                        "invalid_argument", f"room_sharing_groups[{index}] must be a non-empty array of member keys.",
                        "room_sharing_groups",
                    )
                for member_key in group:
                    if not isinstance(member_key, str) or not member_key:
                        raise _Refuse(
                            "invalid_argument",
                            f"room_sharing_groups[{index}] must hold non-empty member key strings.",
                            "room_sharing_groups",
                        )
                    if member_key not in keys:
                        raise _Refuse(
                            "party_mismatch",
                            f"room_sharing_groups references unknown member key {member_key}; members are {keys}.",
                            "room_sharing_groups",
                        )
                    if member_key in grouped:
                        raise _Refuse(
                            "party_mismatch",
                            f"room_sharing_groups must contain each member key exactly once; {member_key} repeats.",
                            "room_sharing_groups",
                        )
                    grouped.append(member_key)
                groups.append(RoomSharingGroup(group_index=index, member_keys=list(group)))
            if sorted(grouped) != sorted(keys):
                missing = [k for k in keys if k not in grouped]
                raise _Refuse(
                    "party_mismatch",
                    f"room_sharing_groups must contain each member key exactly once; missing {missing}.",
                    "room_sharing_groups",
                )
            current = self._current_revision(itinerary_reference)
            orphaned = sorted({p for i in current.items for p in i.participants if p not in keys})
            if orphaned:
                raise _Refuse(
                    "party_mismatch",
                    f"items in revision {current.revision_number} still name participant keys {orphaned} that the "
                    f"corrected party omits; revise those items to the corrected keys first, then correct the party.",
                    "members",
                )
            new_number = current.revision_number + 1
            new_rev = ItineraryRevision(
                revision_number=new_number,
                status="CURRENT",
                created_at=self._now(),
                change_summary="corrected party block for " + household_reference,
                household_reference=household_reference,
                members=[m.model_copy(deep=True) for m in parsed],
                room_sharing_groups=[g.model_copy(deep=True) for g in groups],
                items=[i.model_copy(deep=True) for i in current.items],
            )
            previous_number = current.revision_number
            party_view = self._party_view(parsed, groups, itin)
            carried = len(current.items)
        except _Refuse as exc:
            return exc.payload
        except Exception as exc:
            return _err("invalid_argument", f"Malformed party correction: {exc}")

        marked = self._stale_marker(itinerary_reference, "itinerary_revision_changed")
        current.status = "SUPERSEDED"
        self.config.revisions[self._revision_key(itinerary_reference, new_number)] = new_rev
        itin.current_revision_number = new_number
        itin.verification_state = "UNVERIFIED"
        itin.publication_state = "UNPUBLISHED"
        return {
            "itinerary_reference": itinerary_reference,
            "previous_revision_number": previous_number,
            "current_revision_number": new_number,
            "verification_state": itin.verification_state,
            "party": party_view,
            "items_carried_forward": carried,
            "verdicts_marked_stale": [v for v in marked if v.startswith("VRD-")],
            "publication_marked_stale": next((v for v in marked if v.startswith("PUB-")), None),
        }

    def _event_view(self, event: EventRef) -> dict:
        detail: Dict[str, Union[str, int]] = {"type": str(event.detail_type or "")}
        if event.max_floor is not None:
            detail["max_floor"] = event.max_floor
        if event.time is not None:
            detail["time"] = event.time
        if event.end_time is not None:
            detail["end_time"] = event.end_time
        if event.detail_text is not None:
            detail["text"] = event.detail_text
        return {
            "event_ref": event.event_ref,
            "category": event.category,
            "member_keys": list(event.member_keys),
            "status": event.status,
            "effective_from": event.effective_from,
            "effective_until": event.effective_until,
            "expires_at": event.expires_at,
            "detail": detail,
        }

    def _snapshot_view(self, snap: FactSnapshot) -> dict:
        return {
            "snapshot_id": snap.snapshot_id,
            "itinerary_reference": snap.itinerary_reference,
            "household_reference": snap.household_reference,
            "book": {
                "revision_number": snap.book_revision_number,
                "revision_reference": snap.book_revision_reference,
                "used_code_points": snap.book_used_code_points,
                "remaining_code_points": snap.book_remaining_code_points,
                "constraints": [
                    {
                        "category": c.category,
                        "member_keys": list(c.member_keys),
                        "rule": {"type": c.rule_type, "time": c.time, "text": c.text},
                    }
                    for c in snap.book_constraints
                ],
            },
            "party": {
                "household_reference": snap.household_reference,
                "members": [
                    {"member_key": m.member_key, "label": m.label, "birth_date": m.birth_date}
                    for m in snap.members
                ],
                "room_sharing_groups": [list(g.member_keys) for g in snap.room_sharing_groups],
            },
            "events": [self._event_view(e) for e in snap.events],
            "ingested_at": snap.ingested_at,
            "is_latest": snap.is_latest,
            "supersedes_snapshot_id": snap.supersedes_snapshot_id,
            "superseded_by_snapshot_id": snap.superseded_by_snapshot_id,
        }

    @tool
    def ingest_current_facts(
        self,
        itinerary_reference: str,
        book: _ObjInput,
        party: _ObjInput,
        events: List[_ObjInput],
    ) -> dict:
        """Record a new immutable fact snapshot that verification will read instead of memory.

        The snapshot pins the preference-book revision assertion (revision number, revision reference and
        the used/remaining code points exactly as the book member reported them - the itinerary never
        computes, truncates or rejects book text), the party copy from the profile member, and the dated
        event references with the statuses the history member asserted. Ingesting a newer snapshot
        supersedes the prior one and marks existing CURRENT verdicts STALE, so publication is blocked
        until the booking is verified again.

        Args:
            itinerary_reference: Booking itinerary reference; the Ellison stay is ITIN-CHL-2026-0822.
            book: Preference-book assertion with revision_number (integer), revision_reference (non-empty,
                e.g. FN-ELL-HH-014-R8), used_code_points, remaining_code_points and optional constraints,
                each {category, member_keys, rule:{type, time, text}}; a MINOR_CURFEW rule needs time HH:MM.
            party: Profile party copy with household_reference (ELL-HH-014), members
                [{member_key, label, birth_date}] and room_sharing_groups (partition of the keys).
                Member keys must match the current itinerary revision party key for key.
            events: History event references, at least one: event_ref, category, member_keys,
                status (ACTIVE, SUPERSEDED or EXPIRED), effective_from (YYYY-MM-DD), effective_until
                (YYYY-MM-DD or null), expires_at (ISO 8601 or null) and detail {type, ...} where type is
                one of FIRST_FLOOR_ROOM (max_floor, time), OWN_BED, MINOR_CURFEW, CURFEW_EXCEPTION (time),
                COMMITMENT (time, end_time), REVOCATION or DIET_CONSTRAINT (text).

        Returns:
            The stored snapshot with snapshot_id, its pinned book assertion, party, events with asserted
            statuses, ingested_at, supersedes_snapshot_id, verdicts_marked_stale and
            publication_marked_stale. Refusals leave all state unchanged.
        """
        problem = self._itin_or_error(itinerary_reference)
        if problem:
            return problem
        itin = self.config.itineraries[itinerary_reference]
        try:
            if not isinstance(book, dict):
                raise _Refuse("invalid_argument", "book must be an object.", "book")
            if not isinstance(party, dict):
                raise _Refuse("invalid_argument", "party must be an object.", "party")
            revision_number = book.get("revision_number")
            if isinstance(revision_number, bool) or not isinstance(revision_number, int) or revision_number < 0:
                raise _Refuse(
                    "invalid_argument", "book.revision_number must be a non-negative integer.", "book"
                )
            revision_reference = book.get("revision_reference")
            if not isinstance(revision_reference, str) or not revision_reference.strip():
                raise _Refuse(
                    "invalid_argument",
                    "book.revision_reference must be a non-empty preference-book revision reference such as "
                    "FN-ELL-HH-014-R7.",
                    "book.revision_reference",
                )
            counts: List[int] = []
            for field_name in ("used_code_points", "remaining_code_points"):
                value = book.get(field_name)
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    raise _Refuse(
                        "invalid_argument",
                        f"book.{field_name} must be a non-negative integer as asserted by the preference book.",
                        "book",
                    )
                counts.append(value)
            household = party.get("household_reference")
            if not isinstance(household, str) or not household:
                raise _Refuse(
                    "invalid_argument", "party.household_reference must be a non-empty string.",
                    "party.household_reference",
                )
            if household != itin.household_reference:
                raise _Refuse(
                    "party_mismatch",
                    f"party.household_reference {household} does not match this booking's household "
                    f"{itin.household_reference}.",
                    "party.household_reference",
                )
            raw_members = party.get("members")
            if not isinstance(raw_members, list) or not raw_members:
                raise _Refuse("invalid_argument", "party.members must be a non-empty array.", "party.members")
            members: List[PartyMember] = []
            member_keys: List[str] = []
            for index, entry in enumerate(raw_members):
                if not isinstance(entry, dict):
                    raise _Refuse("invalid_argument", f"party.members[{index}] must be an object.", "party.members")
                key = entry.get("member_key")
                label = entry.get("label")
                birth = entry.get("birth_date")
                if not isinstance(key, str) or not key:
                    raise _Refuse(
                        "invalid_argument", f"party.members[{index}].member_key must be a non-empty string.",
                        "party.members",
                    )
                if not isinstance(label, str) or not label.strip():
                    raise _Refuse(
                        "invalid_argument", f"party.members[{index}].label must be a non-blank string.",
                        "party.members",
                    )
                if not isinstance(birth, str):
                    raise _Refuse(
                        "invalid_argument", f"party.members[{index}].birth_date must be a string.",
                        "party.members",
                    )
                try:
                    _parse_date(birth)
                except Exception:
                    raise _Refuse(
                        "invalid_argument",
                        f"party.members[{index}].birth_date {birth!r} must be a zero-padded YYYY-MM-DD date.",
                        "party.members",
                    )
                if key in member_keys:
                    raise _Refuse(
                        "party_mismatch", f"party.members repeats member_key {key}.", "party.members"
                    )
                member_keys.append(key)
                members.append(PartyMember(member_key=key, label=label, birth_date=birth))
            raw_groups = party.get("room_sharing_groups")
            if not isinstance(raw_groups, list) or not raw_groups:
                raise _Refuse(
                    "invalid_argument", "party.room_sharing_groups must be a non-empty array of member-key arrays.",
                    "party.room_sharing_groups",
                )
            groups: List[RoomSharingGroup] = []
            grouped: List[str] = []
            for index, group in enumerate(raw_groups):
                if not isinstance(group, list) or not group:
                    raise _Refuse(
                        "invalid_argument",
                        f"party.room_sharing_groups[{index}] must be a non-empty array of member keys.",
                        "party.room_sharing_groups",
                    )
                for member_key in group:
                    if not isinstance(member_key, str) or not member_key:
                        raise _Refuse(
                            "invalid_argument",
                            f"party.room_sharing_groups[{index}] must hold non-empty member key strings.",
                            "party.room_sharing_groups",
                        )
                    if member_key not in member_keys:
                        raise _Refuse(
                            "party_mismatch",
                            f"party.room_sharing_groups references unknown member key {member_key}.",
                            "party.room_sharing_groups",
                        )
                    if member_key in grouped:
                        raise _Refuse(
                            "party_mismatch",
                            f"party.room_sharing_groups must contain each member key exactly once; {member_key} repeats.",
                            "party.room_sharing_groups",
                        )
                    grouped.append(member_key)
                groups.append(RoomSharingGroup(group_index=index, member_keys=list(group)))
            if sorted(grouped) != sorted(member_keys):
                missing = [k for k in member_keys if k not in grouped]
                raise _Refuse(
                    "party_mismatch",
                    f"party.room_sharing_groups must contain each member key exactly once; missing {missing}.",
                    "party.room_sharing_groups",
                )
            current = self._current_revision(itinerary_reference)
            revision_keys = [m.member_key for m in current.members]
            if sorted(member_keys) != sorted(revision_keys):
                raise _Refuse(
                    "party_mismatch",
                    f"party member keys {sorted(member_keys)} do not match the party of itinerary revision "
                    f"{current.revision_number} {sorted(revision_keys)}; correct the party block or ingest the "
                    f"party the revision actually holds.",
                    "party.members",
                )
            raw_constraints = book.get("constraints")
            if raw_constraints is None:
                raw_constraints = []
            if not isinstance(raw_constraints, list):
                raise _Refuse("invalid_argument", "book.constraints must be an array.", "book.constraints")
            constraints: List[BookConstraint] = []
            for index, raw in enumerate(raw_constraints):
                if not isinstance(raw, dict):
                    raise _Refuse(
                        "invalid_argument", f"book.constraints[{index}] must be an object.", "book.constraints"
                    )
                category = raw.get("category")
                if category not in CATEGORIES:
                    raise _Refuse(
                        "invalid_argument",
                        f"book.constraints[{index}].category {category!r} must be one of {list(CATEGORIES)}.",
                        "book.constraints",
                    )
                raw_keys = raw.get("member_keys")
                if raw_keys is None:
                    raw_keys = []
                if not isinstance(raw_keys, list):
                    raise _Refuse(
                        "invalid_argument",
                        f"book.constraints[{index}].member_keys must be an array.",
                        "book.constraints",
                    )
                constraint_keys: List[str] = []
                for member_key in raw_keys:
                    if not isinstance(member_key, str) or member_key not in member_keys:
                        raise _Refuse(
                            "party_mismatch",
                            f"book.constraints[{index}] names {member_key!r}, which is not a member key of the "
                            f"ingested party {sorted(member_keys)}.",
                            "book.constraints",
                        )
                    constraint_keys.append(member_key)
                rule = raw.get("rule")
                if rule is not None and not isinstance(rule, dict):
                    raise _Refuse(
                        "invalid_argument", f"book.constraints[{index}].rule must be an object.", "book.constraints"
                    )
                rule = rule or {}
                rule_type = rule.get("type", rule.get("rule_type", raw.get("rule_type")))
                rule_time = rule.get("time", raw.get("time"))
                rule_text = rule.get("text", raw.get("text"))
                if not isinstance(rule_type, str) or not rule_type:
                    raise _Refuse(
                        "invalid_argument",
                        f"book.constraints[{index}] needs a rule type such as MINOR_CURFEW.",
                        "book.constraints",
                    )
                if rule_time is not None and self._time_of(rule_time) is None:
                    raise _Refuse(
                        "invalid_argument",
                        f"book.constraints[{index}].rule.time {rule_time!r} must be HH:MM.",
                        "book.constraints",
                    )
                if rule_type == "MINOR_CURFEW" and self._time_of(rule_time) is None:
                    raise _Refuse(
                        "invalid_argument",
                        f"book.constraints[{index}] MINOR_CURFEW needs a rule.time in HH:MM.",
                        "book.constraints",
                    )
                if rule_text is not None and not isinstance(rule_text, str):
                    raise _Refuse(
                        "invalid_argument",
                        f"book.constraints[{index}].rule.text must be a string.",
                        "book.constraints",
                    )
                constraints.append(
                    BookConstraint(
                        category=category,
                        member_keys=constraint_keys,
                        rule_type=rule_type,
                        time=rule_time,
                        text=rule_text,
                    )
                )
            if not isinstance(events, list) or not events:
                raise _Refuse(
                    "invalid_argument", "events must be a non-empty array of history event references.", "events"
                )
            parsed_events: List[EventRef] = []
            seen_refs: List[str] = []
            for index, raw in enumerate(events):
                if not isinstance(raw, dict):
                    raise _Refuse("invalid_argument", f"events[{index}] must be an object.", "events")
                event_ref = raw.get("event_ref")
                if not isinstance(event_ref, str) or not event_ref:
                    raise _Refuse(
                        "invalid_argument", f"events[{index}].event_ref must be a non-empty string.", "events"
                    )
                if event_ref in seen_refs:
                    raise _Refuse("invalid_argument", f"events repeats event_ref {event_ref}.", "events")
                seen_refs.append(event_ref)
                category = raw.get("category")
                if category not in CATEGORIES:
                    raise _Refuse(
                        "invalid_argument",
                        f"events[{index}].category {category!r} must be one of {list(CATEGORIES)}.",
                        "events",
                    )
                status = raw.get("status")
                if status not in EVENT_STATUSES:
                    raise _Refuse(
                        "invalid_argument",
                        f"events[{index}].status {status!r} must be one of {list(EVENT_STATUSES)}.",
                        "events",
                    )
                raw_keys = raw.get("member_keys")
                if raw_keys is None:
                    raw_keys = []
                if not isinstance(raw_keys, list):
                    raise _Refuse("invalid_argument", f"events[{index}].member_keys must be an array.", "events")
                event_keys: List[str] = []
                for member_key in raw_keys:
                    if not isinstance(member_key, str) or member_key not in member_keys:
                        raise _Refuse(
                            "party_mismatch",
                            f"events[{index}] ({event_ref}) names {member_key!r}, which is not a member key of the "
                            f"ingested party {sorted(member_keys)}.",
                            "events",
                        )
                    event_keys.append(member_key)
                effective_from = raw.get("effective_from")
                if not isinstance(effective_from, str):
                    raise _Refuse(
                        "invalid_argument", f"events[{index}].effective_from must be a YYYY-MM-DD string.", "events"
                    )
                try:
                    start_day = _parse_date(effective_from)
                except Exception:
                    raise _Refuse(
                        "invalid_argument",
                        f"events[{index}].effective_from {effective_from!r} must be a zero-padded YYYY-MM-DD date.",
                        "events",
                    )
                effective_until = raw.get("effective_until")
                if effective_until is not None:
                    if not isinstance(effective_until, str):
                        raise _Refuse(
                            "invalid_argument",
                            f"events[{index}].effective_until must be null or a YYYY-MM-DD string.",
                            "events",
                        )
                    try:
                        until_day = _parse_date(effective_until)
                    except Exception:
                        raise _Refuse(
                            "invalid_argument",
                            f"events[{index}].effective_until {effective_until!r} must be a zero-padded YYYY-MM-DD date.",
                            "events",
                        )
                    if until_day < start_day:
                        raise _Refuse(
                            "invalid_argument",
                            f"events[{index}] ({event_ref}) effective_until {effective_until} is before "
                            f"effective_from {effective_from}.",
                            "events",
                        )
                expires_at = raw.get("expires_at")
                if expires_at is not None:
                    if not isinstance(expires_at, str) or not expires_at:
                        raise _Refuse(
                            "invalid_argument",
                            f"events[{index}].expires_at must be null or an ISO 8601 date or datetime string.",
                            "events",
                        )
                    try:
                        if "T" in expires_at:
                            _parse_dt(expires_at)
                        else:
                            _parse_date(expires_at)
                    except Exception:
                        raise _Refuse(
                            "invalid_argument",
                            f"events[{index}].expires_at {expires_at!r} must be an ISO 8601 date or datetime.",
                            "events",
                        )
                detail = raw.get("detail")
                if detail is None:
                    detail = {}
                if not isinstance(detail, dict):
                    raise _Refuse("invalid_argument", f"events[{index}].detail must be an object.", "events")
                detail_type = detail.get("type", raw.get("detail_type"))
                if detail_type is not None and not isinstance(detail_type, str):
                    raise _Refuse(
                        "invalid_argument", f"events[{index}].detail.type must be a string.", "events"
                    )
                max_floor = detail.get("max_floor", raw.get("max_floor"))
                if max_floor is not None:
                    if isinstance(max_floor, bool) or not isinstance(max_floor, int) or max_floor < 1:
                        raise _Refuse(
                            "invalid_argument",
                            f"events[{index}].detail.max_floor must be an integer >= 1.",
                            "events",
                        )
                detail_time = detail.get("time", raw.get("time"))
                if detail_time is not None and self._time_of(detail_time) is None:
                    raise _Refuse(
                        "invalid_argument",
                        f"events[{index}].detail.time {detail_time!r} must be HH:MM.",
                        "events",
                    )
                detail_end = detail.get("end_time", raw.get("end_time"))
                if detail_end is not None and self._time_of(detail_end) is None:
                    raise _Refuse(
                        "invalid_argument",
                        f"events[{index}].detail.end_time {detail_end!r} must be HH:MM.",
                        "events",
                    )
                detail_text = detail.get("text", raw.get("detail_text"))
                if detail_text is not None and not isinstance(detail_text, str):
                    raise _Refuse("invalid_argument", f"events[{index}].detail.text must be a string.", "events")
                parsed_events.append(
                    EventRef(
                        event_ref=event_ref,
                        category=category,
                        member_keys=event_keys,
                        status=status,
                        effective_from=effective_from,
                        effective_until=effective_until,
                        expires_at=expires_at,
                        detail_type=detail_type,
                        max_floor=max_floor,
                        time=detail_time,
                        end_time=detail_end,
                        detail_text=detail_text,
                    )
                )
            snapshot_id = self._next_snapshot_id(itinerary_reference)
            previous = self._latest_snapshot(itinerary_reference)
            snapshot = FactSnapshot(
                snapshot_id=snapshot_id,
                itinerary_reference=itinerary_reference,
                household_reference=household,
                book_revision_number=revision_number,
                book_revision_reference=revision_reference,
                book_used_code_points=counts[0],
                book_remaining_code_points=counts[1],
                book_constraints=constraints,
                members=members,
                room_sharing_groups=groups,
                events=parsed_events,
                ingested_at=self._now(),
                is_latest=True,
                supersedes_snapshot_id=previous.snapshot_id if previous is not None else None,
            )
            was_verifying = any(
                v.itinerary_reference == itinerary_reference
                and v.itinerary_revision_number == itin.current_revision_number
                for v in self.config.verdicts.values()
            )
        except _Refuse as exc:
            return exc.payload
        except Exception as exc:
            return _err("invalid_argument", f"Malformed fact snapshot: {exc}")

        marked = self._stale_marker(itinerary_reference, "newer_snapshot_ingested")
        if previous is not None:
            previous.is_latest = False
            previous.superseded_by_snapshot_id = snapshot_id
        self.config.snapshots[snapshot_id] = snapshot
        itin.latest_snapshot_id = snapshot_id
        if was_verifying:
            itin.verification_state = "STALE"
        itin.publication_state = (
            "PUBLISHED" if self._current_publication(itinerary_reference) is not None else "UNPUBLISHED"
        )
        view = self._snapshot_view(snapshot)
        view["verdicts_marked_stale"] = [v for v in marked if v.startswith("VRD-")]
        view["publication_marked_stale"] = next((v for v in marked if v.startswith("PUB-")), None)
        return view

    @tool
    def run_verification(
        self,
        itinerary_reference: str,
        revision_number: int,
        snapshot_id: str,
    ) -> dict:
        """Check the current itinerary revision cleanly against one latest fact snapshot.

        Every run is computed from the named revision and snapshot alone - no carry-over from an earlier
        verdict - and ages come from the snapshot birth dates at each item's service date. Findings are
        issued in the shared category codes ROOM, DIET, SCHEDULE, ACTIVITY and TRANSFER; a finding fails
        only on facts the snapshot asserts, so an EXPIRED exception supplied as ACTIVE is trusted for that
        run and the repair is a corrected snapshot plus a fresh verdict. The verdict pins the book revision
        and every event status it was given, and it marks earlier CURRENT verdicts STALE.

        Args:
            itinerary_reference: Booking itinerary reference; the Ellison stay is ITIN-CHL-2026-0822.
            revision_number: Revision to verify as a JSON integer (a string, float, boolean or null is
                refused); it must equal the itinerary's current revision.
            snapshot_id: Fact snapshot to verify against; must be the latest snapshot for the booking, as
                returned by ingest_current_facts or open_itinerary.

        Returns:
            verdict_id, outcome (READY or HOLD), the pinned book revision, book_revision_reference,
            event_status_set, party_keys, findings per item with the facts relied on, created_at and
            validity. A non-current revision, stale snapshot or party mismatch returns an error envelope
            with no verdict and no state change.
        """
        problem = self._itin_or_error(itinerary_reference)
        if problem:
            return problem
        itin = self.config.itineraries[itinerary_reference]
        if isinstance(revision_number, bool) or not isinstance(revision_number, int):
            return _err(
                "invalid_argument",
                "revision_number must be a JSON integer; a quoted string, float, boolean or null is refused.",
                "revision_number",
            )
        if not isinstance(snapshot_id, str) or not snapshot_id:
            return _err("invalid_argument", "snapshot_id must be a non-empty string.", "snapshot_id")
        if revision_number != itin.current_revision_number:
            return _err(
                "revision_not_current",
                f"Revision {revision_number} is not the current itinerary revision "
                f"({itin.current_revision_number}); a superseded revision cannot be certified.",
                "revision_number",
            )
        snapshot = self.config.snapshots.get(snapshot_id)
        if snapshot is None:
            return _err("not_found", "Unknown fact snapshot.", "snapshot_id")
        if snapshot.itinerary_reference != itinerary_reference:
            return _err(
                "not_found",
                f"Snapshot {snapshot_id} belongs to itinerary {snapshot.itinerary_reference}.",
                "snapshot_id",
            )
        if not snapshot.is_latest or snapshot_id != itin.latest_snapshot_id:
            return _err(
                "stale_snapshot",
                f"Snapshot {snapshot_id} is not the latest snapshot for this booking "
                f"({itin.latest_snapshot_id}); ingest the current facts before verifying.",
                "snapshot_id",
            )
        revision = self.config.revisions.get(self._revision_key(itinerary_reference, revision_number))
        if revision is None:
            return _err("not_found", f"Unknown itinerary revision {revision_number}.", "revision_number")
        revision_keys = [m.member_key for m in revision.members]
        snapshot_keys = [m.member_key for m in snapshot.members]
        if sorted(revision_keys) != sorted(snapshot_keys):
            return _err(
                "party_mismatch",
                f"Snapshot party keys {sorted(snapshot_keys)} do not match revision {revision_number} party "
                f"{sorted(revision_keys)}; correct the party block or ingest the matching party, then verify "
                f"again.",
                "party.members",
            )
        try:
            findings = self._evaluate(snapshot, revision)
        except Exception as exc:
            return _err("invalid_argument", f"The stored revision or snapshot cannot be checked: {exc}")
        verdict_id = self._next_verdict_id(itinerary_reference)
        outcome = "READY" if all(f.outcome != "FAIL" for f in findings) else "HOLD"
        verdict = VerificationVerdict(
            verdict_id=verdict_id,
            itinerary_reference=itinerary_reference,
            itinerary_revision_number=revision_number,
            snapshot_id=snapshot_id,
            book_revision_number=snapshot.book_revision_number,
            book_revision_reference=snapshot.book_revision_reference,
            event_status_set=[{"event_ref": e.event_ref, "status": e.status} for e in snapshot.events],
            party_keys=sorted(snapshot_keys),
            outcome=outcome,
            findings=findings,
            created_at=self._now(),
            validity="CURRENT",
            stale_reason=None,
        )
        for existing in self.config.verdicts.values():
            if existing.itinerary_reference == itinerary_reference and existing.validity == "CURRENT":
                existing.validity = "STALE"
                existing.stale_reason = "superseded_by_newer_verdict"
                existing.superseded_by_verdict_id = verdict_id
        self.config.verdicts[verdict_id] = verdict
        itin.verification_state = "VERIFIED_READY" if outcome == "READY" else "VERIFIED_HOLD"
        return self._verdict_view(verdict)

    @tool
    def publish_itinerary(self, itinerary_reference: str, verdict_id: str) -> dict:
        """Gate publication on a still-current READY verdict and lock the pins the desk manager reads.

        Publication is refused for a HOLD verdict, for a verdict whose itinerary revision is no longer
        current, and for a verdict whose snapshot is no longer the latest, so nothing is published against
        facts that have since moved. On success the publication copies the verdict's book revision, event
        status set and party keys, supersedes any earlier CURRENT publication rather than deleting it, and
        sets the itinerary publication_state to PUBLISHED.

        Args:
            itinerary_reference: Booking itinerary reference; the Ellison stay is ITIN-CHL-2026-0822.
            verdict_id: READY verdict to publish, as returned by run_verification.

        Returns:
            publication_id, itinerary_revision_number, verdict_id, book_revision_number,
            book_revision_reference, pinned_events, pinned_party_keys, published_at, status and
            idempotent_replay (true when the same verdict is already the current publication). Refusals
            change nothing.
        """
        problem = self._itin_or_error(itinerary_reference)
        if problem:
            return problem
        if not isinstance(verdict_id, str) or not verdict_id:
            return _err("invalid_argument", "verdict_id must be a non-empty string.", "verdict_id")
        itin = self.config.itineraries[itinerary_reference]
        verdict = self.config.verdicts.get(verdict_id)
        if verdict is None:
            return _err("not_found", "Unknown verdict.", "verdict_id")
        if verdict.itinerary_reference != itinerary_reference:
            return _err(
                "not_found",
                f"Verdict {verdict_id} belongs to itinerary {verdict.itinerary_reference}.",
                "verdict_id",
            )
        current_publication = self._current_publication(itinerary_reference)
        if (
            current_publication is not None
            and current_publication.verdict_id == verdict_id
            and current_publication.status == "CURRENT"
        ):
            view = self._publication_view(current_publication)
            view["idempotent_replay"] = True
            return view
        if verdict.outcome != "READY":
            return _err(
                "hold_verdict",
                f"A {verdict.outcome} verdict cannot be published; revise the failing items and re-verify so the "
                f"outcome is READY.",
                "verdict_id",
            )
        reasons = self._stale_reasons(verdict)
        if verdict.validity != "CURRENT" or reasons:
            detail = ", ".join(reasons) if reasons else (verdict.stale_reason or "superseded")
            return _err(
                "stale_verdict",
                f"Verdict {verdict_id} is stale ({detail}); ingest the current facts and re-run verification "
                f"before publishing.",
                "verdict_id",
            )
        if verdict.itinerary_revision_number != itin.current_revision_number:
            return _err(
                "revision_not_current",
                f"Verdict {verdict_id} certifies revision {verdict.itinerary_revision_number}, not the current "
                f"revision {itin.current_revision_number}.",
                "verdict_id",
            )
        publication_id = self._next_publication_id(itinerary_reference)
        publication = Publication(
            publication_id=publication_id,
            itinerary_reference=itinerary_reference,
            itinerary_revision_number=verdict.itinerary_revision_number,
            verdict_id=verdict_id,
            book_revision_number=verdict.book_revision_number,
            book_revision_reference=verdict.book_revision_reference,
            pinned_events=[dict(e) for e in verdict.event_status_set],
            pinned_party_keys=list(verdict.party_keys),
            published_at=self._now(),
            status="CURRENT",
            stale_reason=None,
        )
        if current_publication is not None:
            current_publication.status = "SUPERSEDED"
            current_publication.stale_reason = "superseded_by_newer_publication"
            current_publication.superseded_by_publication_id = publication_id
        self.config.publications[publication_id] = publication
        itin.current_publication_id = publication_id
        itin.publication_state = "PUBLISHED"
        view = self._publication_view(publication)
        view["idempotent_replay"] = False
        return view


TOOL_CLASS = FamilyItinerary
