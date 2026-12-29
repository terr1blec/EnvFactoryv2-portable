"""FamilyHistory: the dated event archive kept by the trip historian at
Marigold & Vine Personal Concierge (fictional, Ann Arbor, Michigan; America/Detroit; USD).

The archive holds one household's durable restrictions, amendments, revocations and one-trip
exceptions. Entries are appended and never edited or deleted; status (ACTIVE / SUPERSEDED /
EXPIRED) is derived on every read at the requested instant. History records what was true and
when. It never resolves member identity, never edits a preference book and never verifies or
publishes an itinerary.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

HOUSEHOLD_REF = "ELL-HH-014"
HOUSEHOLD_NAME = "Ellison family"
DESK_TZ_LABEL = "America/Detroit"
# America/Detroit is EDT (UTC-4) at the shared opening instant and EST (UTC-5) in winter;
# ZoneInfo resolves the right offset for each instant instead of pinning a fixed -04:00.
DESK_TZ = ZoneInfo(DESK_TZ_LABEL)
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"
TRIP_BOOKING_REF = "CHL-2026-0822"

Category = Literal["ROOM", "DIET", "SCHEDULE", "ACTIVITY", "TRANSFER"]
EventStatus = Literal["ACTIVE", "SUPERSEDED", "EXPIRED"]
EventType = Literal["RESTRICTION", "AMENDMENT", "REVOCATION", "EXCEPTION"]

CATEGORIES: Tuple[str, ...] = ("ROOM", "DIET", "SCHEDULE", "ACTIVITY", "TRANSFER")
STATUSES: Tuple[str, ...] = ("ACTIVE", "SUPERSEDED", "EXPIRED")
EVENT_TYPES: Tuple[str, ...] = ("RESTRICTION", "AMENDMENT", "REVOCATION", "EXCEPTION")

MEMBER_KEY_RE = re.compile(r"^MBR-ELL-[0-9]{4}$")
EVENT_REF_RE = re.compile(r"^EVT-ELL-[0-9]{4}$")
INSTANT_RE = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt ][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?"
    r"(?:[Zz]|[+-][0-9]{2}:[0-9]{2})$"
)

Timestamp = Annotated[str, Field(json_schema_extra={"format": "date-time"})]


# --------------------------------------------------------------------------------------
# helpers (pure)
# --------------------------------------------------------------------------------------
def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    error: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


def _parse_instant(text: str) -> datetime:
    """Parse an RFC 3339 instant that carries an offset; raise ValueError otherwise."""
    if not isinstance(text, str):
        raise ValueError("a recorded instant must be an RFC 3339 string with an offset")
    raw = text.strip()
    if not INSTANT_RE.match(raw):
        raise ValueError(
            f"{text!r} is not an RFC 3339 instant with an offset, e.g. 2026-07-20T14:00:00+00:00"
        )
    normalised = raw.replace(" ", "T")
    if normalised.endswith("Z") or normalised.endswith("z"):
        normalised = normalised[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(normalised)
    except ValueError as exc:
        raise ValueError(f"{text!r} is not a valid date-time: {exc}") from None
    if parsed.tzinfo is None:
        raise ValueError(f"{text!r} must carry a UTC offset")
    return parsed


def _parse_service_date(text: str) -> str:
    """Return the exact YYYY-MM-DD text after a strict calendar round-trip check."""
    if not isinstance(text, str):
        raise ValueError("a service date must be a YYYY-MM-DD string")
    raw = text.strip()
    try:
        parsed = datetime.strptime(raw, "%Y-%m-%d").date()
    except ValueError:
        raise ValueError(f"{text!r} is not a calendar date in YYYY-MM-DD form") from None
    if parsed.isoformat() != raw:
        raise ValueError(f"{text!r} must be zero-padded YYYY-MM-DD; use {parsed.isoformat()}")
    return raw


def _local_date(instant_text: str) -> date:
    return _parse_instant(instant_text).astimezone(DESK_TZ).date()


def _service_date(rec: "EventRecord") -> date:
    """The date a record speaks on: an EXCEPTION speaks on its occurrence date."""
    if rec.event_type == "EXCEPTION" and rec.occurrence_start:
        return _local_date(rec.occurrence_start)
    return date.fromisoformat(str(rec.effective_from))


def _span(rec: "EventRecord") -> Tuple[date, Optional[date]]:
    if rec.event_type == "EXCEPTION" and rec.occurrence_start and rec.occurrence_end:
        return _local_date(rec.occurrence_start), _local_date(rec.occurrence_end)
    start = date.fromisoformat(str(rec.effective_from))
    end = date.fromisoformat(str(rec.effective_until)) if rec.effective_until else None
    return start, end


def _overlaps(rec: "EventRecord", window_start: Optional[date], window_end: Optional[date]) -> bool:
    start, end = _span(rec)
    if window_end is not None and start > window_end:
        return False
    if window_start is not None and end is not None and end < window_start:
        return False
    return True


def _effective_superseded_by(
    rec: "EventRecord", as_of_dt: datetime, events: Dict[str, "EventRecord"]
) -> Optional[str]:
    """The supersession back-link as it stood at as_of.

    A retirement counts only once the retiring record was committed, so a historical view before
    that recorded_at reads the entry as not yet retired.
    """
    ref = rec.superseded_by_event_ref
    if not ref:
        return None
    retiring = events.get(ref)
    if retiring is None:
        return ref
    try:
        if _parse_instant(retiring.recorded_at) > as_of_dt:
            return None
    except ValueError:
        return ref
    return ref


def _derive_status(
    rec: "EventRecord", as_of_dt: datetime, events: Dict[str, "EventRecord"]
) -> str:
    """Status at as_of: SUPERSEDED once retired by a committed record, then EXPIRED, else ACTIVE."""
    if _effective_superseded_by(rec, as_of_dt, events):
        return "SUPERSEDED"
    if rec.expires_at:
        try:
            if as_of_dt >= _parse_instant(rec.expires_at):
                return "EXPIRED"
        except ValueError:
            return "ACTIVE"
    return "ACTIVE"


def _recorded_by(rec: "EventRecord", as_of_dt: datetime) -> bool:
    """An entry cannot speak before it was committed: every projection is gated by recorded_at."""
    try:
        return _parse_instant(rec.recorded_at) <= as_of_dt
    except ValueError:
        return True


def _sort_key(rec: "EventRecord") -> Tuple[date, datetime, str]:
    try:
        recorded = _parse_instant(rec.recorded_at)
    except ValueError:
        recorded = datetime(1970, 1, 1, tzinfo=timezone.utc)
    return (_service_date(rec), recorded, rec.event_ref)


# --------------------------------------------------------------------------------------
# state models
# --------------------------------------------------------------------------------------
class EventRecord(BaseModel):
    """One immutable dated archive entry; retirement is a later record, never an edit."""

    event_ref: str = Field(description="Business reference EVT-ELL-NNNN allocated monotonically.")
    household_ref: str = Field(default=HOUSEHOLD_REF, description="Household the entry belongs to.")
    event_type: EventType = Field(description="RESTRICTION, AMENDMENT, REVOCATION or EXCEPTION.")
    category: Category = Field(description="Shared category code of the entry.")
    member_keys: List[str] = Field(
        default_factory=list, description="Member keys mirrored verbatim; empty means household-wide."
    )
    member_label_snapshot: Optional[str] = Field(
        default=None, description="Display-only names as typed; never used to match identity."
    )
    statement: str = Field(description="What was recorded as true, in the desk's words.")
    effective_from: str = Field(description="First America/Detroit service date the entry speaks on.")
    effective_until: Optional[str] = Field(
        default=None, description="Last service date the entry speaks on; null means open-ended."
    )
    occurrence_start: Optional[str] = Field(
        default=None, description="RFC 3339 start of a one-trip EXCEPTION occurrence."
    )
    occurrence_end: Optional[str] = Field(
        default=None, description="RFC 3339 end of that single occurrence."
    )
    expires_at: Optional[str] = Field(
        default=None, description="Instant the entry lapses; required for EXCEPTION."
    )
    trip_scope_booking_ref: Optional[str] = Field(
        default=None, description="Booking the entry is scoped to; null for durable facts."
    )
    amends_event_ref: Optional[str] = Field(
        default=None, description="Predecessor an extend amendment adds to; it stays ACTIVE."
    )
    supersedes_event_ref: Optional[str] = Field(
        default=None, description="Predecessor this record retires."
    )
    superseded_by_event_ref: Optional[str] = Field(
        default=None, description="Back-link maintained by the archive when this entry is retired."
    )
    recorded_at: str = Field(description="Instant the entry was committed, from the archive clock.")


def _seed_events() -> Dict[str, EventRecord]:
    """The opening archive of the Ellison household at 2026-07-20T14:00:00Z."""
    rows: List[EventRecord] = [
        EventRecord(
            event_ref="EVT-ELL-0001",
            event_type="RESTRICTION",
            category="ROOM",
            member_keys=["MBR-ELL-0003"],
            member_label_snapshot="Kathleen Ellison",
            statement="First-floor sleeping room only, no stairs after 20:00.",
            effective_from="2023-06-14",
            recorded_at="2023-06-14T16:05:00-04:00",
        ),
        EventRecord(
            event_ref="EVT-ELL-0002",
            event_type="RESTRICTION",
            category="ROOM",
            member_keys=[],
            member_label_snapshot="Ellison household",
            statement="Prefer the Sandpiper Cottage on Lake Michigan for the family's late-summer week.",
            effective_from="2023-09-05",
            recorded_at="2023-09-05T13:20:00-04:00",
            superseded_by_event_ref="EVT-ELL-0007",
        ),
        EventRecord(
            event_ref="EVT-ELL-0003",
            event_type="RESTRICTION",
            category="ROOM",
            member_keys=["MBR-ELL-0002", "MBR-ELL-0004"],
            member_label_snapshot="Robert 'Rob' Ellison Jr.; Katherine 'Kate' Ellison",
            statement="Rob Jr. and Kate share the twin-bed room on family trips.",
            effective_from="2024-05-18",
            recorded_at="2024-05-18T11:40:00-04:00",
            superseded_by_event_ref="EVT-ELL-0006",
        ),
        EventRecord(
            event_ref="EVT-ELL-0004",
            event_type="EXCEPTION",
            category="SCHEDULE",
            member_keys=["MBR-ELL-0002", "MBR-ELL-0004"],
            member_label_snapshot="Robert 'Rob' Ellison Jr.; Katherine 'Kate' Ellison",
            statement=(
                "One-trip curfew exception: children may stay out until 22:30 "
                "for the 2025 fireworks night."
            ),
            effective_from="2025-07-04",
            occurrence_start="2025-07-04T20:00:00-04:00",
            occurrence_end="2025-07-04T23:30:00-04:00",
            expires_at="2025-09-01T00:00:00-04:00",
            trip_scope_booking_ref="LAK-2025-0704",
            recorded_at="2025-06-28T15:02:00-04:00",
        ),
        EventRecord(
            event_ref="EVT-ELL-0005",
            event_type="AMENDMENT",
            category="ROOM",
            member_keys=["MBR-ELL-0003"],
            member_label_snapshot="Kathleen Ellison",
            statement=(
                "The first-floor sleeping room and the no-stairs-after-20:00 rule apply to the "
                "whole Cedar Hollow Lake House stay."
            ),
            effective_from="2026-04-12",
            trip_scope_booking_ref=TRIP_BOOKING_REF,
            amends_event_ref="EVT-ELL-0001",
            recorded_at="2026-04-12T10:15:00-04:00",
        ),
        EventRecord(
            event_ref="EVT-ELL-0006",
            event_type="AMENDMENT",
            category="ROOM",
            member_keys=["MBR-ELL-0002"],
            member_label_snapshot="Robert 'Rob' Ellison Jr.",
            statement="Rob Jr. has his own bed instead of sharing with Kate.",
            effective_from="2026-05-30",
            supersedes_event_ref="EVT-ELL-0003",
            recorded_at="2026-05-30T09:12:00-04:00",
        ),
        EventRecord(
            event_ref="EVT-ELL-0007",
            event_type="REVOCATION",
            category="ROOM",
            member_keys=[],
            member_label_snapshot="Ellison household",
            statement=(
                "Withdraw the Sandpiper Cottage preference; "
                "the family no longer wants it considered."
            ),
            effective_from="2026-06-02",
            supersedes_event_ref="EVT-ELL-0002",
            recorded_at="2026-06-02T09:45:00-04:00",
        ),
        EventRecord(
            event_ref="EVT-ELL-0008",
            event_type="RESTRICTION",
            category="SCHEDULE",
            member_keys=[],
            member_label_snapshot="Ellison household",
            statement=(
                "Family commitment: anniversary dinner with the Okonkwo family, "
                "2026-08-25 17:30-20:00; no other bookings that evening."
            ),
            effective_from="2026-08-25",
            effective_until="2026-08-25",
            trip_scope_booking_ref=TRIP_BOOKING_REF,
            recorded_at="2026-06-18T09:30:00-04:00",
        ),
    ]
    return {row.event_ref: row for row in rows}


class FamilyHistoryConfig(BaseModel):
    """Complete archive state; an empty dict yields the opening world."""

    current_time: str = Field(default=OPENING_INSTANT, description="Archive clock, ISO-8601 instant.")
    household_ref: str = Field(default=HOUSEHOLD_REF, description="The one household served.")
    household_name: str = Field(default=HOUSEHOLD_NAME, description="Household display name.")
    time_zone: str = Field(default=DESK_TZ_LABEL, description="Desk time zone of every service date.")
    event_sequence: int = Field(default=8, ge=0, description="Highest EVT-ELL-NNNN sequence issued.")
    events: Dict[str, EventRecord] = Field(
        default_factory=_seed_events, description="Archive entries keyed by event_ref."
    )


DATABASE_SCHEMA = [EventRecord, FamilyHistoryConfig]

AUTHORING_POLICY = {
    "seed": ["/events"],
    "advance": [],
    "protected": ["/household_ref", "/household_name", "/time_zone"],
    "collections": {
        "/events": {
            "key": "event_ref",
            "counter": "/event_sequence",
            "counter_prefix": "EVT-ELL-",
            "counter_offset": 0,
        }
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed / Advance authors of the archive (paths are host-owned)."""
    records = after.get("events") or {}
    if not isinstance(records, dict):
        raise ValueError("events must be an object keyed by event_ref")
    for ref, row in records.items():
        where = f"events[{ref}]"
        if row.get("event_ref") != ref:
            raise ValueError(
                f"{where}.event_ref is {row.get('event_ref')!r}; store each entry under its own "
                f"event_ref, e.g. {ref!r} -> event_ref {ref!r}"
            )
        if not EVENT_REF_RE.match(str(row.get("event_ref") or "")):
            raise ValueError(
                f"{where}.event_ref must look like EVT-ELL-0001, not {row.get('event_ref')!r}"
            )
        if row.get("household_ref") != HOUSEHOLD_REF:
            raise ValueError(
                f"{where}.household_ref must be {HOUSEHOLD_REF!r}; this archive serves one household"
            )
        keys = row.get("member_keys") or []
        for key in keys:
            if not MEMBER_KEY_RE.match(str(key)):
                raise ValueError(
                    f"{where}.member_keys contains {key!r}; accepted member keys look like "
                    f"MBR-ELL-0002"
                )
        if list(keys) != sorted(set(keys)):
            raise ValueError(
                f"{where}.member_keys must be deduplicated and ascending, e.g. "
                f"{sorted(set(keys))}"
            )
        event_type = row.get("event_type")
        if event_type not in EVENT_TYPES:
            raise ValueError(f"{where}.event_type must be one of {list(EVENT_TYPES)}")
        if event_type == "EXCEPTION":
            for field in ("occurrence_start", "occurrence_end", "expires_at", "trip_scope_booking_ref"):
                if not row.get(field):
                    raise ValueError(
                        f"{where} is an EXCEPTION, so {field} is required; add {field} or record a "
                        f"RESTRICTION instead"
                    )
        for field in ("amends_event_ref", "supersedes_event_ref"):
            target_ref = row.get(field)
            if not target_ref:
                continue
            target = records.get(target_ref)
            if target is None:
                raise ValueError(
                    f"{where}.{field} names {target_ref!r}, which is not in the archive; cite an "
                    f"existing event_ref or leave {field} null"
                )
            if target.get("category") != row.get("category"):
                raise ValueError(
                    f"{where}.category is {row.get('category')!r} but {target_ref} is "
                    f"{target.get('category')!r}; an amendment or revocation inherits its "
                    f"predecessor's category"
                )
            if str(target.get("effective_from")) > str(row.get("effective_from")):
                raise ValueError(
                    f"{where}.effective_from {row.get('effective_from')!r} is earlier than "
                    f"{target_ref}.effective_from {target.get('effective_from')!r}; history is "
                    f"never back-dated before the entry it names"
                )
            try:
                if _parse_instant(row.get("recorded_at")) < _parse_instant(target.get("recorded_at")):
                    raise ValueError(
                        f"{where}.recorded_at {row.get('recorded_at')!r} is earlier than "
                        f"{target_ref}.recorded_at {target.get('recorded_at')!r}; cite a recording "
                        f"instant at or after the entry it names"
                    )
            except ValueError as exc:
                if "recorded_at" in str(exc):
                    raise
                raise ValueError(f"{where}.recorded_at is not a valid instant: {exc}") from None
            if field == "supersedes_event_ref" and target.get("superseded_by_event_ref") != ref:
                raise ValueError(
                    f"{where}.supersedes_event_ref is {target_ref!r}, so "
                    f"{target_ref}.superseded_by_event_ref must be {ref!r} in the same state"
                )
        back = row.get("superseded_by_event_ref")
        if back:
            retiring = records.get(back)
            if retiring is None:
                raise ValueError(
                    f"{where}.superseded_by_event_ref names {back!r}, which is not in the archive; "
                    f"leave it null unless a recorded entry retires this one"
                )
            if retiring.get("supersedes_event_ref") != ref:
                raise ValueError(
                    f"{where}.superseded_by_event_ref is {back!r}, so "
                    f"{back}.supersedes_event_ref must be {ref!r} in the same state"
                )


# --------------------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------------------
class FamilyHistory:
    """Dated event archive for household ELL-HH-014."""

    def __init__(self, config: dict):
        self.config = FamilyHistoryConfig(**config)

    # -------------------------------------------------- clock and validation helpers
    def _clock_dt(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _clock_text(self) -> str:
        return self._clock_dt().astimezone(DESK_TZ).isoformat()

    def _resolve_as_of(self, as_of: Optional[str]) -> Tuple[Optional[datetime], Optional[str], Optional[dict]]:
        if as_of is None:
            text = self.config.current_time
            try:
                return _parse_instant(text), text, None
            except ValueError as exc:
                return None, None, _err("INVALID_TIMESTAMP", str(exc), "as_of")
        try:
            return _parse_instant(as_of), as_of, None
        except ValueError as exc:
            return None, None, _err("INVALID_TIMESTAMP", str(exc), "as_of")

    def _resolve_window(
        self, window_start: Optional[str], window_end: Optional[str]
    ) -> Tuple[Optional[date], Optional[date], Optional[dict]]:
        start = end = None
        if window_start is not None:
            try:
                start = date.fromisoformat(_parse_service_date(window_start))
            except ValueError as exc:
                return None, None, _err("INVALID_DATE", str(exc), "window_start")
        if window_end is not None:
            try:
                end = date.fromisoformat(_parse_service_date(window_end))
            except ValueError as exc:
                return None, None, _err("INVALID_DATE", str(exc), "window_end")
        if start is not None and end is not None and start > end:
            return None, None, _err(
                "INVALID_WINDOW",
                f"window_start {start.isoformat()} is later than window_end {end.isoformat()}.",
                "window_start",
            )
        return start, end, None

    def _check_household(self, household_ref: str) -> Optional[dict]:
        if not isinstance(household_ref, str) or household_ref != HOUSEHOLD_REF:
            return _err(
                "UNKNOWN_HOUSEHOLD",
                f"The archive serves household {HOUSEHOLD_REF} only.",
                "household_ref",
            )
        return None

    @staticmethod
    def _check_category(category: Optional[str]) -> Optional[dict]:
        if category is not None and (not isinstance(category, str) or category not in CATEGORIES):
            return _err(
                "INVALID_CATEGORY",
                f"category must be one of {', '.join(CATEGORIES)}.",
                "category",
            )
        return None

    @staticmethod
    def _check_member_key(member_key: Optional[str], field: str = "member_key") -> Optional[dict]:
        if member_key is None:
            return None
        if not isinstance(member_key, str) or not MEMBER_KEY_RE.match(member_key):
            return _err(
                "INVALID_MEMBER_KEY",
                f"{field} {member_key!r} is not a FamilyProfiles member key; keys look like "
                f"MBR-ELL-0003.",
                field,
            )
        return None

    @staticmethod
    def _normalise_member_keys(member_keys: Optional[List[str]]) -> Tuple[Optional[List[str]], Optional[dict]]:
        if member_keys is None:
            return [], None
        if not isinstance(member_keys, list) or not all(isinstance(k, str) for k in member_keys):
            return None, _err(
                "INVALID_MEMBER_KEY",
                "member_keys must be an array of FamilyProfiles member keys such as MBR-ELL-0002.",
                "member_keys",
            )
        for key in member_keys:
            if not MEMBER_KEY_RE.match(key):
                return None, _err(
                    "INVALID_MEMBER_KEY",
                    f"member_keys contains {key!r}; member keys look like MBR-ELL-0002.",
                    "member_keys",
                )
        return sorted(set(member_keys)), None

    def _member_match(self, rec: EventRecord, member_key: Optional[str]) -> bool:
        if member_key is None:
            return True
        if not rec.member_keys:
            return True
        return member_key in rec.member_keys

    def _scope(self, member_key: Optional[str], category: Optional[str]) -> List[EventRecord]:
        return [
            rec
            for rec in self.config.events.values()
            if rec.household_ref == HOUSEHOLD_REF
            and self._member_match(rec, member_key)
            and (category is None or rec.category == category)
        ]

    # -------------------------------------------------- serialisers
    def _public_event(self, rec: EventRecord, as_of_dt: datetime) -> dict:
        return {
            "event_ref": rec.event_ref,
            "household_ref": rec.household_ref,
            "event_type": rec.event_type,
            "category": rec.category,
            "member_keys": list(rec.member_keys),
            "member_label_snapshot": rec.member_label_snapshot,
            "statement": rec.statement,
            "effective_from": rec.effective_from,
            "effective_until": rec.effective_until,
            "occurrence_start": rec.occurrence_start,
            "occurrence_end": rec.occurrence_end,
            "expires_at": rec.expires_at,
            "trip_scope_booking_ref": rec.trip_scope_booking_ref,
            "amends_event_ref": rec.amends_event_ref,
            "supersedes_event_ref": rec.supersedes_event_ref,
            "superseded_by_event_ref": _effective_superseded_by(
                rec, as_of_dt, self.config.events
            ),
            "recorded_at": rec.recorded_at,
            "status": _derive_status(rec, as_of_dt, self.config.events),
        }

    def _fact_row(self, rec: EventRecord, as_of_dt: datetime) -> dict:
        return {
            "event_ref": rec.event_ref,
            "event_type": rec.event_type,
            "category": rec.category,
            "member_keys": list(rec.member_keys),
            "member_label_snapshot": rec.member_label_snapshot,
            "statement": rec.statement,
            "effective_from": rec.effective_from,
            "effective_until": rec.effective_until,
            "occurrence_start": rec.occurrence_start,
            "occurrence_end": rec.occurrence_end,
            "expires_at": rec.expires_at,
            "trip_scope_booking_ref": rec.trip_scope_booking_ref,
            "status": _derive_status(rec, as_of_dt, self.config.events),
        }

    # -------------------------------------------------- commit helpers
    @staticmethod
    def _alloc_ref(candidate: FamilyHistoryConfig) -> str:
        highest = candidate.event_sequence
        for ref in candidate.events:
            match = re.match(r"^EVT-ELL-([0-9]+)$", ref)
            if match:
                highest = max(highest, int(match.group(1)))
        sequence = highest
        while True:
            sequence += 1
            ref = f"EVT-ELL-{sequence:04d}"
            if ref not in candidate.events:
                candidate.event_sequence = sequence
                return ref

    def _install(self, candidate: FamilyHistoryConfig) -> Optional[dict]:
        try:
            validated = FamilyHistoryConfig.model_validate(candidate.model_dump())
        except Exception as exc:  # pragma: no cover - defensive
            return _err("INVALID_STATE", f"The resulting archive state is not valid: {exc}")
        self.config = validated
        return None

    def _lineage(self, rec: EventRecord, as_of_dt: datetime) -> dict:
        amended_by = sorted(
            (
                row
                for row in self.config.events.values()
                if row.amends_event_ref == rec.event_ref
            ),
            key=lambda row: (row.recorded_at, row.event_ref),
        )
        chain = [rec.event_ref]
        seen = {rec.event_ref}
        current = rec
        while True:
            parent_ref = current.amends_event_ref or current.supersedes_event_ref
            if not parent_ref or parent_ref in seen:
                break
            parent = self.config.events.get(parent_ref)
            if parent is None:
                break
            chain.insert(0, parent_ref)
            seen.add(parent_ref)
            current = parent
        current = rec
        while True:
            child_ref = _effective_superseded_by(current, as_of_dt, self.config.events)
            if not child_ref or child_ref in seen:
                break
            child = self.config.events.get(child_ref)
            if child is None:
                break
            chain.append(child_ref)
            seen.add(child_ref)
            current = child
        return {
            "amended_by": [row.event_ref for row in amended_by],
            "superseded_by": _effective_superseded_by(rec, as_of_dt, self.config.events),
            "chain": chain,
        }

    # -------------------------------------------------- read tools
    @tool
    def search_events(
        self,
        household_ref: str,
        member_key: Optional[str] = None,
        category: Optional[Category] = None,
        window_start: Optional[str] = None,
        window_end: Optional[str] = None,
        include_statuses: Optional[List[EventStatus]] = None,
        as_of: Optional[Timestamp] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Search the household's dated event archive and return matching entries with status at as_of.

        A record matches a member filter when it names that member or is household-wide. A window
        is an overlap test on service dates (an EXCEPTION is tested by its occurrence dates), so a
        durable restriction never ending still matches a 2026 stay. Status and the supersession
        back-link are derived at as_of, so a retirement recorded after as_of is ignored and the
        entry still reads ACTIVE. Results are ordered by service date, then recorded_at, then
        event_ref. The call changes nothing.

        Args:
            household_ref: Household archive reference; exactly "ELL-HH-014" is served.
            member_key: FamilyProfiles member key, shape MBR-ELL-####; omit for the whole archive.
            category: One of ROOM, DIET, SCHEDULE, ACTIVITY, TRANSFER; omit for every category.
            window_start: First service date YYYY-MM-DD (America/Detroit); omit for no lower bound.
            window_end: Last service date YYYY-MM-DD; omit for no upper bound.
            include_statuses: Any of ACTIVE, SUPERSEDED, EXPIRED; defaults to all three.
            as_of: RFC 3339 instant statuses are derived at; defaults to the archive clock.
            limit: Page size 1-200; defaults to 50.
            offset: Number of ordered records to skip; defaults to 0.

        Returns:
            household_ref, as_of, total_count, offset, limit, has_more and items, each item a full
            archive entry with derived status. Refusals return {"error": {...}}.
        """
        refusal = self._check_household(household_ref)
        if refusal:
            return refusal
        refusal = self._check_member_key(member_key)
        if refusal:
            return refusal
        refusal = self._check_category(category)
        if refusal:
            return refusal
        statuses = list(STATUSES)
        if include_statuses is not None:
            if not isinstance(include_statuses, list) or not all(
                isinstance(item, str) and item in STATUSES for item in include_statuses
            ):
                return _err(
                    "INVALID_STATUS",
                    f"include_statuses must be an array drawn from {', '.join(STATUSES)}.",
                    "include_statuses",
                )
            statuses = [item for item in STATUSES if item in include_statuses]
        start, end, refusal = self._resolve_window(window_start, window_end)
        if refusal:
            return refusal
        as_of_dt, as_of_text, refusal = self._resolve_as_of(as_of)
        if refusal:
            return refusal
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
            return _err("INVALID_PAGE", "limit must be an integer from 1 to 200.", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return _err("INVALID_PAGE", "offset must be an integer of 0 or more.", "offset")

        windowed = start is not None or end is not None
        matches = [
            rec
            for rec in self._scope(member_key, category)
            if _derive_status(rec, as_of_dt, self.config.events) in statuses
            and (not windowed or _overlaps(rec, start, end))
        ]
        matches.sort(key=_sort_key)
        page = matches[offset : offset + limit]
        return {
            "household_ref": HOUSEHOLD_REF,
            "as_of": as_of_text,
            "total_count": len(matches),
            "offset": offset,
            "limit": limit,
            "has_more": offset + len(page) < len(matches),
            "items": [self._public_event(rec, as_of_dt) for rec in page],
        }

    @tool
    def get_event(self, event_ref: str, as_of: Optional[Timestamp] = None) -> dict:
        """Read one archive entry whole, with its lineage and its status derived at as_of.

        SUPERSEDED and EXPIRED entries read normally because history stays readable; only a
        reference that was never recorded is refused. Status and the superseded_by link are derived
        at the requested instant, so before the retiring record's recorded_at the entry still reads
        ACTIVE and superseded_by is null; chain orders the predecessors and successors along the
        retire links. The call changes nothing.

        Args:
            event_ref: Business reference EVT-ELL-NNNN from search_events, get_current_facts or a
                write result.
            as_of: RFC 3339 instant the status is derived at; defaults to the archive clock.

        Returns:
            as_of, the whole event (every stored field plus derived status) and a links block with
            amended_by refs, superseded_by and chain. Refusals return {"error": {...}}.
        """
        if not isinstance(event_ref, str) or not event_ref.strip():
            return _err(
                "UNKNOWN_EVENT_REF",
                "event_ref is required and looks like EVT-ELL-0001.",
                "event_ref",
            )
        as_of_dt, as_of_text, refusal = self._resolve_as_of(as_of)
        if refusal:
            return refusal
        rec = self.config.events.get(event_ref.strip())
        if rec is None:
            return _err(
                "UNKNOWN_EVENT_REF",
                f"No archive entry with event_ref {event_ref!r}.",
                "event_ref",
            )
        return {
            "as_of": as_of_text,
            "event": self._public_event(rec, as_of_dt),
            "links": self._lineage(rec, as_of_dt),
        }

    @tool
    def get_current_facts(
        self,
        household_ref: str,
        member_key: Optional[str] = None,
        category: Optional[Category] = None,
        window_start: Optional[str] = None,
        window_end: Optional[str] = None,
        as_of: Optional[Timestamp] = None,
    ) -> dict:
        """Return what is in force for a household, member, category and service-date window.

        This is the sanctioned in-force answer: active holds every ACTIVE entry whose span overlaps
        the window (an EXCEPTION by its occurrence dates), and withheld accounts for every other
        in-scope entry with reason SUPERSEDED (with cause_event_ref), EXPIRED (with its original
        expires_at) or OUTSIDE_WINDOW. With no window every ACTIVE entry in scope is returned.
        Only entries committed at or before as_of are considered, so an as_of before the first
        recorded_at returns empty lists and zero counts rather than records from the future, and a
        retirement counts only once its retiring record was committed at or before as_of, so a
        historical as_of still shows the retired entry as ACTIVE. Reads never persist an expiry.
        Use the returned refs and statuses as the current facts.

        Args:
            household_ref: Household archive reference; exactly "ELL-HH-014" is served.
            member_key: FamilyProfiles member key MBR-ELL-####; includes household-wide entries.
            category: One of ROOM, DIET, SCHEDULE, ACTIVITY, TRANSFER; omit for every category.
            window_start: First service date of the trip window, e.g. 2026-08-22.
            window_end: Last service date of the trip window, e.g. 2026-08-29.
            as_of: RFC 3339 instant the set is evaluated at; defaults to the archive clock.

        Returns:
            household_ref, as_of, the echoed member_key, category and window, the active list, the
            withheld list with reasons and cause refs, and counts for active, superseded, expired,
            outside_window and scanned. Refusals return {"error": {...}}.
        """
        refusal = self._check_household(household_ref)
        if refusal:
            return refusal
        refusal = self._check_member_key(member_key)
        if refusal:
            return refusal
        refusal = self._check_category(category)
        if refusal:
            return refusal
        start, end, refusal = self._resolve_window(window_start, window_end)
        if refusal:
            return refusal
        as_of_dt, as_of_text, refusal = self._resolve_as_of(as_of)
        if refusal:
            return refusal

        windowed = start is not None or end is not None
        active: List[dict] = []
        withheld: List[dict] = []
        counts = {"active": 0, "superseded": 0, "expired": 0, "outside_window": 0, "scanned": 0}
        scope = [
            rec
            for rec in self._scope(member_key, category)
            if _recorded_by(rec, as_of_dt)
        ]
        scope.sort(key=_sort_key)
        for rec in scope:
            status = _derive_status(rec, as_of_dt, self.config.events)
            if status == "ACTIVE" and not (windowed and not _overlaps(rec, start, end)):
                active.append(self._fact_row(rec, as_of_dt))
                counts["active"] += 1
                continue
            if status == "SUPERSEDED":
                reason = "SUPERSEDED"
                counts["superseded"] += 1
            elif status == "EXPIRED":
                reason = "EXPIRED"
                counts["expired"] += 1
            else:
                reason = "OUTSIDE_WINDOW"
                counts["outside_window"] += 1
            withheld.append(
                {
                    "event_ref": rec.event_ref,
                    "category": rec.category,
                    "event_type": rec.event_type,
                    "status": status,
                    "withheld_reason": reason,
                    "cause_event_ref": (
                        _effective_superseded_by(rec, as_of_dt, self.config.events)
                        if reason == "SUPERSEDED"
                        else None
                    ),
                    "expires_at": rec.expires_at,
                }
            )
        counts["scanned"] = len(scope)
        return {
            "household_ref": HOUSEHOLD_REF,
            "as_of": as_of_text,
            "member_key": member_key,
            "category": category,
            "window": {
                "start": start.isoformat() if start else None,
                "end": end.isoformat() if end else None,
            },
            "active": active,
            "withheld": withheld,
            "counts": counts,
        }

    # -------------------------------------------------- write tools
    @tool
    def record_event(
        self,
        household_ref: str,
        event_type: Literal["RESTRICTION", "EXCEPTION"],
        category: Category,
        statement: str,
        effective_from: str,
        effective_until: Optional[str] = None,
        member_keys: Optional[List[str]] = None,
        member_label_snapshot: Optional[str] = None,
        occurrence_start: Optional[Timestamp] = None,
        occurrence_end: Optional[Timestamp] = None,
        expires_at: Optional[Timestamp] = None,
        trip_scope_booking_ref: Optional[str] = None,
    ) -> dict:
        """Append a durable restriction or a one-trip exception to the household archive.

        The whole payload is validated before state changes, so a refusal writes nothing and does
        not consume a reference. A RESTRICTION is open-ended or bounded by effective_until and never
        expires; an EXCEPTION must carry an occurrence span, expires_at, trip scope and an
        effective_from equal to the America/Detroit date of occurrence_start, so a one-trip relief
        can never become a standing rule. Member keys come from FamilyProfiles and are stored
        verbatim; an omitted array records a household-wide entry.

        Args:
            household_ref: Household archive reference; exactly "ELL-HH-014" is served.
            event_type: RESTRICTION for a durable rule or EXCEPTION for a one-trip relief.
            category: One of ROOM, DIET, SCHEDULE, ACTIVITY, TRANSFER.
            statement: What is recorded as true, in the desk's words, including clock times.
            effective_from: Service date YYYY-MM-DD the entry starts speaking.
            effective_until: Last service date YYYY-MM-DD; omit for open-ended, refused for an
                EXCEPTION.
            member_keys: FamilyProfiles member keys such as ["MBR-ELL-0002"]; empty is household-wide.
            member_label_snapshot: Display-only names as typed; never used to match identity.
            occurrence_start: RFC 3339 start of the single occurrence; required for EXCEPTION.
            occurrence_end: RFC 3339 end of the occurrence; required for EXCEPTION.
            expires_at: RFC 3339 instant the entry lapses; required for EXCEPTION, at or after
                occurrence_end, and refused for a RESTRICTION.
            trip_scope_booking_ref: Booking the entry is scoped to, e.g. CHL-2026-0822; required
                for an EXCEPTION.

        Returns:
            The created event with its allocated event_ref, recorded_at and derived ACTIVE status;
            cite that ref in FamilyNotes and in an itinerary verification. Refusals return
            {"error": {...}} and change nothing.
        """
        refusal = self._check_household(household_ref)
        if refusal:
            return refusal
        if not isinstance(event_type, str) or event_type not in ("RESTRICTION", "EXCEPTION"):
            return _err(
                "UNSUPPORTED_EVENT_TYPE",
                "record_event appends RESTRICTION or EXCEPTION only; an AMENDMENT or REVOCATION must "
                "name a predecessor, so use amend_event or revoke_event.",
                "event_type",
            )
        refusal = self._check_category(category)
        if refusal:
            return refusal
        if not isinstance(statement, str) or not statement.strip():
            return _err(
                "INVALID_STATEMENT",
                "statement must say what is being recorded as true.",
                "statement",
            )
        keys, refusal = self._normalise_member_keys(member_keys)
        if refusal:
            return refusal
        if member_label_snapshot is not None and not isinstance(member_label_snapshot, str):
            return _err(
                "INVALID_MEMBER_LABEL",
                "member_label_snapshot is display-only text, e.g. \"Kathleen Ellison\".",
                "member_label_snapshot",
            )
        if trip_scope_booking_ref is not None and not isinstance(trip_scope_booking_ref, str):
            return _err(
                "INVALID_TRIP_SCOPE",
                "trip_scope_booking_ref is a booking reference such as CHL-2026-0822.",
                "trip_scope_booking_ref",
            )
        try:
            eff_from = _parse_service_date(effective_from)
        except ValueError as exc:
            return _err("INVALID_DATE", str(exc), "effective_from")
        eff_until: Optional[str] = None
        if effective_until is not None:
            try:
                eff_until = _parse_service_date(effective_until)
            except ValueError as exc:
                return _err("INVALID_DATE", str(exc), "effective_until")
        instants: Dict[str, Optional[datetime]] = {
            "occurrence_start": None,
            "occurrence_end": None,
            "expires_at": None,
        }
        for name, value in (
            ("occurrence_start", occurrence_start),
            ("occurrence_end", occurrence_end),
            ("expires_at", expires_at),
        ):
            if value is None:
                continue
            try:
                instants[name] = _parse_instant(value)
            except ValueError as exc:
                return _err("INVALID_TIMESTAMP", str(exc), name)

        if event_type == "RESTRICTION":
            if instants["expires_at"] is not None:
                return _err(
                    "INVALID_EXPIRY",
                    "A RESTRICTION does not lapse; omit expires_at or record a one-trip EXCEPTION.",
                    "expires_at",
                )
            if instants["occurrence_start"] is not None or instants["occurrence_end"] is not None:
                return _err(
                    "INVALID_OCCURRENCE_SPAN",
                    "A RESTRICTION carries no occurrence dates; record a one-trip EXCEPTION instead.",
                    "occurrence_start",
                )
            if eff_until is not None and eff_until < eff_from:
                return _err(
                    "INVALID_EFFECTIVE_SPAN",
                    f"effective_until {eff_until} is earlier than effective_from {eff_from}.",
                    "effective_until",
                )
        else:
            missing = [
                name
                for name, value in (
                    ("occurrence_start", occurrence_start),
                    ("occurrence_end", occurrence_end),
                    ("expires_at", expires_at),
                    ("trip_scope_booking_ref", trip_scope_booking_ref),
                )
                if not value
            ]
            if missing:
                return _err(
                    "INCOMPLETE_EXCEPTION",
                    "A one-trip exception requires " + ", ".join(missing) + ".",
                    missing[0],
                )
            if eff_until is not None:
                return _err(
                    "INVALID_EFFECTIVE_SPAN",
                    "An EXCEPTION speaks for its occurrence; effective_until must be omitted.",
                    "effective_until",
                )
            occ_start = instants["occurrence_start"]
            occ_end = instants["occurrence_end"]
            expiry = instants["expires_at"]
            assert occ_start is not None and occ_end is not None and expiry is not None
            if occ_end <= occ_start:
                return _err(
                    "INVALID_OCCURRENCE_SPAN",
                    "occurrence_end must be after occurrence_start.",
                    "occurrence_end",
                )
            if _local_date(occurrence_start) != date.fromisoformat(eff_from):
                return _err(
                    "INCONSISTENT_EFFECTIVE_DATE",
                    f"effective_from {eff_from} must equal the America/Detroit date of "
                    f"occurrence_start ({_local_date(occurrence_start).isoformat()}).",
                    "effective_from",
                )
            if expiry < occ_end:
                return _err(
                    "INVALID_EXPIRY",
                    f"expires_at must be at or after occurrence_end {occurrence_end} so the one-trip "
                    "relief lapses on its own.",
                    "expires_at",
                )

        candidate = self.config.model_copy(deep=True)
        ref = self._alloc_ref(candidate)
        candidate.events[ref] = EventRecord(
            event_ref=ref,
            household_ref=HOUSEHOLD_REF,
            event_type=event_type,
            category=category,
            member_keys=keys or [],
            member_label_snapshot=member_label_snapshot,
            statement=statement.strip(),
            effective_from=eff_from,
            effective_until=eff_until,
            occurrence_start=occurrence_start,
            occurrence_end=occurrence_end,
            expires_at=expires_at,
            trip_scope_booking_ref=trip_scope_booking_ref,
            recorded_at=self._clock_text(),
        )
        refusal = self._install(candidate)
        if refusal:
            return refusal
        return {"event": self._public_event(self.config.events[ref], self._clock_dt())}

    @tool
    def amend_event(
        self,
        household_ref: str,
        predecessor_event_ref: str,
        mode: Literal["extend", "replace"],
        statement: str,
        effective_from: str,
        effective_until: Optional[str] = None,
        member_keys: Optional[List[str]] = None,
        member_label_snapshot: Optional[str] = None,
        trip_scope_booking_ref: Optional[str] = None,
    ) -> dict:
        """Record an amendment to an ACTIVE entry in one atomic write, as extend or replace.

        extend adds a rule while the predecessor stays ACTIVE, so a durable restriction and a
        stay-scoped extension can both be in force. replace retires the predecessor immediately by
        setting its superseded_by_event_ref, which is also the correction path when an entry was
        filed against the wrong member or trip. The category is inherited and member keys are
        inherited when omitted. Refusals leave the predecessor, the reference sequence and the
        archive unchanged.

        Args:
            household_ref: Household archive reference; exactly "ELL-HH-014" is served.
            predecessor_event_ref: event_ref of the ACTIVE entry being extended or replaced.
            mode: extend to keep the predecessor in force, or replace to retire it.
            statement: What the amendment records as true, in the desk's words.
            effective_from: Service date YYYY-MM-DD; not earlier than the predecessor's.
            effective_until: Last service date YYYY-MM-DD; omit to stay open-ended.
            member_keys: Member keys for the amendment; omit to inherit the predecessor's scope.
            member_label_snapshot: Display-only names; inherited from the predecessor when omitted.
            trip_scope_booking_ref: Booking the amendment is scoped to, e.g. CHL-2026-0822.

        Returns:
            The new AMENDMENT event with amends_event_ref or supersedes_event_ref set, plus a
            predecessor block with the ref's resulting status and superseded_by_event_ref. Refusals
            return {"error": {...}} and change nothing.
        """
        refusal = self._check_household(household_ref)
        if refusal:
            return refusal
        if not isinstance(predecessor_event_ref, str) or not predecessor_event_ref.strip():
            return _err(
                "EVENT_NOT_FOUND",
                "predecessor_event_ref is required and looks like EVT-ELL-0001.",
                "predecessor_event_ref",
            )
        if not isinstance(mode, str) or mode not in ("extend", "replace"):
            return _err("INVALID_MODE", "mode must be extend or replace.", "mode")
        if not isinstance(statement, str) or not statement.strip():
            return _err(
                "INVALID_STATEMENT",
                "statement must say what the amendment records as true.",
                "statement",
            )
        predecessor = self.config.events.get(predecessor_event_ref.strip())
        if predecessor is None or predecessor.household_ref != HOUSEHOLD_REF:
            return _err(
                "EVENT_NOT_FOUND",
                f"No archive entry with event_ref {predecessor_event_ref!r} in household "
                f"{HOUSEHOLD_REF}.",
                "predecessor_event_ref",
            )
        clock = self._clock_dt()
        status = _derive_status(predecessor, clock, self.config.events)
        if status != "ACTIVE":
            return _err(
                "TARGET_NOT_ACTIVE",
                f"{predecessor.event_ref} is {status} at {self.config.current_time} and cannot be "
                "amended; record a new entry for the current wish instead.",
                "predecessor_event_ref",
            )
        keys, refusal = self._normalise_member_keys(member_keys)
        if refusal:
            return refusal
        inherited_keys = list(predecessor.member_keys)
        if member_keys is None:
            keys = inherited_keys
        elif mode == "extend" and keys != inherited_keys:
            return _err(
                "MEMBER_SCOPE_CHANGED",
                f"An extend amendment must keep the predecessor's member scope "
                f"{inherited_keys}; changing scope is a replacement.",
                "member_keys",
            )
        try:
            eff_from = _parse_service_date(effective_from)
        except ValueError as exc:
            return _err("INVALID_DATE", str(exc), "effective_from")
        if eff_from < predecessor.effective_from:
            return _err(
                "RETROACTIVE_EFFECTIVE_DATE",
                f"effective_from {eff_from} is earlier than {predecessor.event_ref}'s effective_from "
                f"{predecessor.effective_from}; history is never back-dated.",
                "effective_from",
            )
        eff_until: Optional[str] = None
        if effective_until is not None:
            try:
                eff_until = _parse_service_date(effective_until)
            except ValueError as exc:
                return _err("INVALID_DATE", str(exc), "effective_until")
            if eff_until < eff_from:
                return _err(
                    "INVALID_EFFECTIVE_SPAN",
                    f"effective_until {eff_until} is earlier than effective_from {eff_from}.",
                    "effective_until",
                )
        if (
            mode == "extend"
            and eff_from == predecessor.effective_from
            and eff_until == predecessor.effective_until
        ):
            return _err(
                "DUPLICATE_EXTENSION",
                f"An extension restating {predecessor.event_ref}'s own span "
                f"({predecessor.effective_from} to {predecessor.effective_until or 'open-ended'}) "
                "adds nothing; widen or narrow the span, or use replace.",
                "effective_until",
            )
        if predecessor.recorded_at and clock < _parse_instant(predecessor.recorded_at):
            return _err(
                "RETROACTIVE_RECORDED_AT",
                f"The archive clock {self.config.current_time} is earlier than "
                f"{predecessor.event_ref}'s recorded_at {predecessor.recorded_at}.",
                "predecessor_event_ref",
            )
        label = member_label_snapshot if member_label_snapshot is not None else predecessor.member_label_snapshot
        if not isinstance(label, str) and label is not None:
            return _err(
                "INVALID_MEMBER_LABEL",
                "member_label_snapshot is display-only text.",
                "member_label_snapshot",
            )

        candidate = self.config.model_copy(deep=True)
        ref = self._alloc_ref(candidate)
        target = candidate.events[predecessor.event_ref]
        candidate.events[ref] = EventRecord(
            event_ref=ref,
            household_ref=HOUSEHOLD_REF,
            event_type="AMENDMENT",
            category=predecessor.category,
            member_keys=keys or [],
            member_label_snapshot=label,
            statement=statement.strip(),
            effective_from=eff_from,
            effective_until=eff_until,
            trip_scope_booking_ref=trip_scope_booking_ref,
            amends_event_ref=predecessor.event_ref if mode == "extend" else None,
            supersedes_event_ref=predecessor.event_ref if mode == "replace" else None,
            recorded_at=self._clock_text(),
        )
        if mode == "replace":
            target.superseded_by_event_ref = ref
        refusal = self._install(candidate)
        if refusal:
            return refusal
        new_record = self.config.events[ref]
        retired = self.config.events[predecessor.event_ref]
        return {
            "event": self._public_event(new_record, self._clock_dt()),
            "predecessor": {
                "event_ref": retired.event_ref,
                "status": _derive_status(retired, self._clock_dt(), self.config.events),
                "superseded_by_event_ref": retired.superseded_by_event_ref,
            },
        }

    @tool
    def revoke_event(
        self,
        household_ref: str,
        target_event_ref: str,
        statement: str,
        effective_from: str,
    ) -> dict:
        """Withdraw an ACTIVE entry by appending a REVOCATION and retiring the target in one commit.

        The revocation inherits the target's category, member keys and label snapshot, and the
        target's superseded_by_event_ref is set in the same write so the withdrawn fact leaves
        get_current_facts at once while staying readable as history. A target that is already
        SUPERSEDED or EXPIRED is refused: a lapsed one-trip exception stays terminal, and a later
        trip needs a new EXCEPTION record with its own trip scope and expiry. Refusals write
        nothing and consume no reference.

        Args:
            household_ref: Household archive reference; exactly "ELL-HH-014" is served.
            target_event_ref: event_ref of the ACTIVE entry being withdrawn.
            statement: What is being withdrawn and why, in the desk's words.
            effective_from: Service date YYYY-MM-DD the withdrawal takes effect; not earlier than
                the target's effective_from.

        Returns:
            The new REVOCATION event with supersedes_event_ref set, plus a target block with the
            retired ref's status and superseded_by_event_ref. Refusals return {"error": {...}}.
        """
        refusal = self._check_household(household_ref)
        if refusal:
            return refusal
        if not isinstance(target_event_ref, str) or not target_event_ref.strip():
            return _err(
                "EVENT_NOT_FOUND",
                "target_event_ref is required and looks like EVT-ELL-0002.",
                "target_event_ref",
            )
        if not isinstance(statement, str) or not statement.strip():
            return _err(
                "INVALID_STATEMENT",
                "statement must say what is withdrawn and why.",
                "statement",
            )
        target = self.config.events.get(target_event_ref.strip())
        if target is None or target.household_ref != HOUSEHOLD_REF:
            return _err(
                "EVENT_NOT_FOUND",
                f"No archive entry with event_ref {target_event_ref!r} in household {HOUSEHOLD_REF}.",
                "target_event_ref",
            )
        clock = self._clock_dt()
        status = _derive_status(target, clock, self.config.events)
        if status != "ACTIVE":
            return _err(
                "TARGET_NOT_ACTIVE",
                f"{target.event_ref} is already {status} and cannot be revoked; a later trip needs a "
                "new EXCEPTION record rather than a renewal.",
                "target_event_ref",
            )
        try:
            eff_from = _parse_service_date(effective_from)
        except ValueError as exc:
            return _err("INVALID_DATE", str(exc), "effective_from")
        if eff_from < target.effective_from:
            return _err(
                "RETROACTIVE_EFFECTIVE_DATE",
                f"effective_from {eff_from} is earlier than {target.event_ref}'s effective_from "
                f"{target.effective_from}; a withdrawal is never back-dated.",
                "effective_from",
            )
        if target.recorded_at and clock < _parse_instant(target.recorded_at):
            return _err(
                "RETROACTIVE_RECORDED_AT",
                f"The archive clock {self.config.current_time} is earlier than "
                f"{target.event_ref}'s recorded_at {target.recorded_at}.",
                "target_event_ref",
            )

        candidate = self.config.model_copy(deep=True)
        ref = self._alloc_ref(candidate)
        retiring = candidate.events[target.event_ref]
        candidate.events[ref] = EventRecord(
            event_ref=ref,
            household_ref=HOUSEHOLD_REF,
            event_type="REVOCATION",
            category=target.category,
            member_keys=list(target.member_keys),
            member_label_snapshot=target.member_label_snapshot,
            statement=statement.strip(),
            effective_from=eff_from,
            supersedes_event_ref=target.event_ref,
            recorded_at=self._clock_text(),
        )
        retiring.superseded_by_event_ref = ref
        refusal = self._install(candidate)
        if refusal:
            return refusal
        new_record = self.config.events[ref]
        retired = self.config.events[target.event_ref]
        return {
            "event": self._public_event(new_record, self._clock_dt()),
            "target": {
                "event_ref": retired.event_ref,
                "status": _derive_status(retired, self._clock_dt(), self.config.events),
                "superseded_by_event_ref": retired.superseded_by_event_ref,
            },
        }


TOOL_CLASS = FamilyHistory
