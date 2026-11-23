"""Playbill: the Wickham Theater's versioned public what's-on listing desk."""

from __future__ import annotations

import functools
from datetime import date, datetime
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


SEASON_CODE = "SUMMER-FALL-2026"
SEASON_START = "2026-07-24"
SEASON_END = "2026-11-15"
TIME_ZONE = "America/New_York"
CURRENCY = "USD"
VENUE = "The Wickham Theater, Fairhaven, Connecticut"
INITIAL_TIME = "2026-07-20T14:00:00+00:00"

SPACES: Dict[str, str] = {"MAIN": "Mainstage", "STUDIO": "Studio"}
ENTRY_STATUSES = ["draft", "live", "withdrawn"]
VERSION_STATES = ["draft", "published", "superseded", "withdrawn", "cancelled"]
EVENT_STATUSES = ["scheduled", "rescheduled", "cancelled"]
ON_SALE_STATES = ["on_sale", "off_sale"]
PERFORMANCE_TYPES = ["preview", "opening", "regular"]
CHANGE_TYPES = ["moved", "cancelled"]
SCHEDULE_STATUSES = ["scheduled", "moved", "cancelled"]
PUBLIC_SIGNALS = ["current", "changed", "cancelled", "none"]
MOVE_REASON_CODES = [
    "production_schedule_change",
    "space_conflict",
    "cast_availability",
    "technical_delay",
]
CANCELLATION_REASON_CODES = [
    "production_cancelled",
    "space_unavailable",
    "force_majeure",
]
CORRECTION_REASON_CODES = ["price_band_correction", "title_correction"]
WITHDRAWAL_REASON_CODES = [
    "wrong_performance_reference",
    "duplicate_entry",
    "premature_publication",
]


class _Refusal(Exception):
    """Internal control-flow exception carrying the public error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> "_Refusal":
        """Return this refusal so it can be raised and unwrapped by the tool guard."""
        return self

    def payload(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error}


def _refusal_guard(fn):
    """Turn an internal refusal into the public error envelope for one tool."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except _Refusal as exc:
            return exc.payload()

    return wrapper


def tool_guarded(fn):
    """Register a guarded method as an agent-facing tool."""
    return tool(_refusal_guard(fn))


_Wire = Union[str, int, float, bool, None]


def _as_str(value: _Wire, field: str, code: str = "invalid_type") -> str:
    if not isinstance(value, str):
        raise _Refusal(code, f"{field} must be a string.", field)
    if value == "":
        raise _Refusal(code, f"{field} must not be empty.", field)
    return value


def _as_int(value: _Wire, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_type", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("invalid_value", f"{field} must be at least {minimum}.", field)
    return value


def _choice(value: _Wire, field: str, allowed: List[str]) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            "invalid_value",
            f"{field} must be one of: {', '.join(allowed)}.",
            field,
        )
    return value


def _parse_date(value: _Wire, field: str) -> date:
    if not isinstance(value, str):
        raise _Refusal("invalid_date", f"{field} must be a YYYY-MM-DD string.", field)
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise _Refusal("invalid_date", f"{field} must be a valid YYYY-MM-DD date.", field)
    if parsed.isoformat() != value:
        raise _Refusal("invalid_date", f"{field} must be a zero-padded YYYY-MM-DD date.", field)
    return parsed


def _parse_time(value: _Wire, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_time", f"{field} must be an HH:MM string.", field)
    try:
        parsed = datetime.strptime(value, "%H:%M")
    except ValueError:
        raise _Refusal("invalid_time", f"{field} must be a valid 24-hour HH:MM time.", field)
    if parsed.strftime("%H:%M") != value:
        raise _Refusal("invalid_time", f"{field} must be a zero-padded 24-hour HH:MM time.", field)
    return value


def _parse_instant(value: _Wire, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal("invalid_timestamp", f"{field} must be an ISO-8601 timestamp.", field)
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise _Refusal("invalid_timestamp", f"{field} must be a valid ISO-8601 timestamp.", field)
    if parsed.tzinfo is None:
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must carry a UTC offset, for example 2026-07-20T14:00:00+00:00.",
            field,
        )
    return parsed


class Space(BaseModel):
    space_code: Literal["MAIN", "STUDIO"]
    space_name: str


class PriceBand(BaseModel):
    band_code: str
    label: str
    scope: Literal["production_code", "space_code"]
    scope_value: str
    currency: str = CURRENCY
    min_price: float = Field(ge=0)
    max_price: float = Field(ge=0)
    active: bool = True


class ScheduleEvidence(BaseModel):
    performance_reference: str
    stage_version: int = Field(ge=1)
    production_code: str
    production_title: str
    performance_type: Literal["preview", "opening", "regular"]
    space_code: Literal["MAIN", "STUDIO"]
    space_name: str
    local_date: str
    local_time: str
    time_zone: str = TIME_ZONE
    duration_minutes: Optional[int] = None
    schedule_status: Literal["scheduled", "moved", "cancelled"]
    on_sale_state: Literal["on_sale", "off_sale"]
    recorded_at: str


class ScheduleChangeNotice(BaseModel):
    change_notice_id: str
    performance_reference: str
    from_stage_version: int
    to_stage_version: int
    change_type: Literal["moved", "cancelled"]
    reason_code: str
    change_note: str
    recorded_at: str
    state: Literal["pending", "consumed"] = "pending"
    consumed_by_listing_version: Optional[int] = None


class BoxOfficeDisposition(BaseModel):
    disposition_id: str
    performance_reference: str
    stage_version: int
    revised_local_date: str
    revised_local_time: str
    on_sale_state: Literal["on_sale", "off_sale"]
    orders_total: int = Field(ge=0)
    orders_exchanged: int = Field(ge=0)
    orders_refunded: int = Field(ge=0)
    box_office_notice_reference: Optional[str] = None
    reported_at: str
    recorded_at: str
    consumed_by_listing_version: Optional[int] = None


class ListingEntry(BaseModel):
    listing_reference: str
    performance_reference: str
    production_code: str
    entry_status: Literal["draft", "live", "withdrawn"]
    current_version: int = Field(ge=0)
    public_signal: Literal["current", "changed", "cancelled", "none"] = "none"
    has_newer_evidence_than_published: bool = False
    pending_change_notice_id: Optional[str] = None
    created_at: str
    updated_at: str


class ListingVersion(BaseModel):
    listing_reference: str
    version: int = Field(ge=1)
    version_state: Literal["draft", "published", "superseded", "withdrawn", "cancelled"]
    public_title: str
    production_title: str
    performance_type: Literal["preview", "opening", "regular"]
    space_code: Literal["MAIN", "STUDIO"]
    space_name: str
    local_date: str
    local_time: str
    time_zone: str = TIME_ZONE
    price_band_code: str
    price_min_usd: float = Field(ge=0)
    price_max_usd: float = Field(ge=0)
    currency: str = CURRENCY
    on_sale_state: Literal["on_sale", "off_sale"]
    event_status: Literal["scheduled", "rescheduled", "cancelled"]
    previous_local_date: Optional[str] = None
    previous_local_time: Optional[str] = None
    change_reason_code: Optional[str] = None
    change_note: Optional[str] = None
    cited_stage_version: int = Field(ge=1)
    cited_disposition_id: Optional[str] = None
    supersedes_version: Optional[int] = None
    published_at: Optional[str] = None


class ListingEvent(BaseModel):
    event_id: str
    listing_reference: Optional[str] = None
    performance_reference: str
    action: str
    version: Optional[int] = None
    note: str
    at: str


def _default_spaces() -> List[Space]:
    return [
        Space(space_code="MAIN", space_name="Mainstage"),
        Space(space_code="STUDIO", space_name="Studio"),
    ]


def _default_price_bands() -> Dict[str, PriceBand]:
    return {
        "MAIN_PREVIEW": PriceBand(
            band_code="MAIN_PREVIEW",
            label="Preview",
            scope="space_code",
            scope_value="MAIN",
            min_price=30.0,
            max_price=45.0,
        ),
        "MAIN_OPEN": PriceBand(
            band_code="MAIN_OPEN",
            label="Opening night",
            scope="space_code",
            scope_value="MAIN",
            min_price=55.0,
            max_price=85.0,
        ),
        "MAIN_STANDARD": PriceBand(
            band_code="MAIN_STANDARD",
            label="Mainstage regular",
            scope="space_code",
            scope_value="MAIN",
            min_price=35.0,
            max_price=65.0,
        ),
        "STUDIO_STANDARD": PriceBand(
            band_code="STUDIO_STANDARD",
            label="Studio",
            scope="space_code",
            scope_value="STUDIO",
            min_price=20.0,
            max_price=35.0,
        ),
    }


def _default_schedule_evidence() -> List[ScheduleEvidence]:
    return [
        ScheduleEvidence(
            performance_reference="PRF-MAIN-20260807-PRV",
            stage_version=1,
            production_code="MAIN-AUG26",
            production_title="Wickham Mainstage August Production",
            performance_type="preview",
            space_code="MAIN",
            space_name="Mainstage",
            local_date="2026-08-07",
            local_time="19:30",
            duration_minutes=None,
            schedule_status="scheduled",
            on_sale_state="on_sale",
            recorded_at="2026-07-01T12:40:00+00:00",
        ),
        ScheduleEvidence(
            performance_reference="PRF-MAIN-20260808-OPN",
            stage_version=1,
            production_code="MAIN-AUG26",
            production_title="Wickham Mainstage August Production",
            performance_type="opening",
            space_code="MAIN",
            space_name="Mainstage",
            local_date="2026-08-08",
            local_time="19:30",
            duration_minutes=150,
            schedule_status="scheduled",
            on_sale_state="on_sale",
            recorded_at="2026-07-01T12:45:00+00:00",
        ),
    ]


def _default_listing_entries() -> Dict[str, ListingEntry]:
    return {
        "WIC-LST-0001": ListingEntry(
            listing_reference="WIC-LST-0001",
            performance_reference="PRF-MAIN-20260807-PRV",
            production_code="MAIN-AUG26",
            entry_status="live",
            current_version=1,
            public_signal="current",
            has_newer_evidence_than_published=False,
            pending_change_notice_id=None,
            created_at="2026-07-01T13:05:00+00:00",
            updated_at="2026-07-01T13:05:00+00:00",
        ),
        "WIC-LST-0002": ListingEntry(
            listing_reference="WIC-LST-0002",
            performance_reference="PRF-MAIN-20260808-OPN",
            production_code="MAIN-AUG26",
            entry_status="live",
            current_version=1,
            public_signal="current",
            has_newer_evidence_than_published=False,
            pending_change_notice_id=None,
            created_at="2026-07-01T13:06:00+00:00",
            updated_at="2026-07-01T13:06:00+00:00",
        ),
    }


def _default_listing_versions() -> List[ListingVersion]:
    return [
        ListingVersion(
            listing_reference="WIC-LST-0001",
            version=1,
            version_state="published",
            public_title="Wickham Mainstage August Production",
            production_title="Wickham Mainstage August Production",
            performance_type="preview",
            space_code="MAIN",
            space_name="Mainstage",
            local_date="2026-08-07",
            local_time="19:30",
            price_band_code="MAIN_PREVIEW",
            price_min_usd=30.0,
            price_max_usd=45.0,
            on_sale_state="on_sale",
            event_status="scheduled",
            cited_stage_version=1,
            published_at="2026-07-01T13:05:00+00:00",
        ),
        ListingVersion(
            listing_reference="WIC-LST-0002",
            version=1,
            version_state="published",
            public_title="Wickham Mainstage August Production",
            production_title="Wickham Mainstage August Production",
            performance_type="opening",
            space_code="MAIN",
            space_name="Mainstage",
            local_date="2026-08-08",
            local_time="19:30",
            price_band_code="MAIN_OPEN",
            price_min_usd=55.0,
            price_max_usd=85.0,
            on_sale_state="on_sale",
            event_status="scheduled",
            cited_stage_version=1,
            published_at="2026-07-01T13:06:00+00:00",
        ),
    ]


def _default_listing_events() -> Dict[str, ListingEvent]:
    return {
        "LEV-0001": ListingEvent(
            event_id="LEV-0001",
            listing_reference="WIC-LST-0001",
            performance_reference="PRF-MAIN-20260807-PRV",
            action="published",
            version=1,
            note="first publication citing stage version 1",
            at="2026-07-01T13:05:00+00:00",
        ),
        "LEV-0002": ListingEvent(
            event_id="LEV-0002",
            listing_reference="WIC-LST-0002",
            performance_reference="PRF-MAIN-20260808-OPN",
            action="published",
            version=1,
            note="first publication citing stage version 1",
            at="2026-07-01T13:06:00+00:00",
        ),
    }


class PlaybillState(BaseModel):
    current_time: str = INITIAL_TIME
    season_code: str = SEASON_CODE
    season_start: str = SEASON_START
    season_end: str = SEASON_END
    time_zone: str = TIME_ZONE
    currency: str = CURRENCY
    venue: str = VENUE
    spaces: List[Space] = Field(default_factory=_default_spaces)
    price_bands: Dict[str, PriceBand] = Field(default_factory=_default_price_bands)
    schedule_evidence: List[ScheduleEvidence] = Field(default_factory=_default_schedule_evidence)
    schedule_change_notices: Dict[str, ScheduleChangeNotice] = Field(default_factory=dict)
    box_office_dispositions: Dict[str, BoxOfficeDisposition] = Field(default_factory=dict)
    listing_entries: Dict[str, ListingEntry] = Field(default_factory=_default_listing_entries)
    listing_versions: List[ListingVersion] = Field(default_factory=_default_listing_versions)
    listing_events: Dict[str, ListingEvent] = Field(default_factory=_default_listing_events)
    listing_seq: int = 2
    change_notice_seq: int = 0
    disposition_seq: int = 0
    event_seq: int = 2


DATABASE_SCHEMA = [
    Space,
    PriceBand,
    ScheduleEvidence,
    ScheduleChangeNotice,
    BoxOfficeDisposition,
    ListingEntry,
    ListingVersion,
    ListingEvent,
    PlaybillState,
]


AUTHORING_POLICY = {
    "seed": [
        "/price_bands",
        "/schedule_evidence",
        "/schedule_change_notices",
        "/box_office_dispositions",
        "/listing_entries",
        "/listing_versions",
        "/listing_events",
    ],
    "advance": ["/schedule_evidence", "/box_office_dispositions"],
    "protected": [
        "/current_time",
        "/season_code",
        "/season_start",
        "/season_end",
        "/time_zone",
        "/currency",
        "/venue",
        "/spaces",
        "/listing_seq",
        "/change_notice_seq",
        "/disposition_seq",
        "/event_seq",
    ],
    "collections": {
        "/listing_entries": {
            "key": "listing_reference",
            "counter": "/listing_seq",
            "counter_prefix": "WIC-LST-",
            "counter_offset": 0,
        },
        "/schedule_change_notices": {
            "key": "change_notice_id",
            "counter": "/change_notice_seq",
            "counter_prefix": "CHG-",
            "counter_offset": 0,
        },
        "/box_office_dispositions": {
            "key": "disposition_id",
            "counter": "/disposition_seq",
            "counter_prefix": "DSP-",
            "counter_offset": 0,
        },
        "/listing_events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_prefix": "LEV-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits of the Playbill state."""
    season_start = after.get("season_start") or SEASON_START
    season_end = after.get("season_end") or SEASON_END
    evidence = after.get("schedule_evidence") or []
    entries = after.get("listing_entries") or {}
    versions = after.get("listing_versions") or []

    seen = {}
    for row in evidence:
        pref = row.get("performance_reference")
        version_no = row.get("stage_version")
        key = (pref, version_no)
        if key in seen:
            raise ValueError(
                f"schedule_evidence {pref} v{version_no}: duplicate evidence row; "
                f"each performance reference may hold one row per stage_version"
            )
        seen[key] = row
        local_date = row.get("local_date")
        if not isinstance(local_date, str) or not (season_start <= local_date <= season_end):
            raise ValueError(
                f"schedule_evidence {pref} v{version_no}: local_date {local_date!r} must fall "
                f"inside the season window {season_start}..{season_end}"
            )

    for row in before.get("schedule_evidence") or []:
        key = (row.get("performance_reference"), row.get("stage_version"))
        if key not in seen:
            raise ValueError(
                f"schedule_evidence {key[0]} v{key[1]}: recorded evidence may not be deleted"
            )
        if seen[key] != row:
            raise ValueError(
                f"schedule_evidence {key[0]} v{key[1]}: recorded evidence is immutable; "
                f"record a new stage_version instead"
            )

    perf_owner = {}
    for listing_reference, entry in entries.items():
        if entry.get("listing_reference") != listing_reference:
            raise ValueError(
                f"listing_entries {listing_reference}: field listing_reference "
                f"{entry.get('listing_reference')!r} does not match its key"
            )
        pref = entry.get("performance_reference")
        if pref in perf_owner:
            raise ValueError(
                f"listing_entries {listing_reference}: performance_reference {pref} is already "
                f"published by {perf_owner[pref]}; one entry per performance reference"
            )
        perf_owner[pref] = listing_reference

    version_keys = set()
    published = {}
    for row in versions:
        listing_reference = row.get("listing_reference")
        version_no = row.get("version")
        key = (listing_reference, version_no)
        if listing_reference not in entries:
            raise ValueError(
                f"listing_versions {listing_reference} v{version_no}: listing_reference does not "
                f"exist in listing_entries"
            )
        if key in version_keys:
            raise ValueError(
                f"listing_versions {listing_reference} v{version_no}: duplicate version number"
            )
        version_keys.add(key)
        state = row.get("version_state")
        if state in ("published", "cancelled"):
            if listing_reference in published:
                raise ValueError(
                    f"listing_versions {listing_reference} v{version_no}: at most one published or "
                    f"cancelled version may exist per entry"
                )
            published[listing_reference] = row
        cited = seen.get((entries[listing_reference].get("performance_reference"), row.get("cited_stage_version")))
        if cited is None:
            raise ValueError(
                f"listing_versions {listing_reference} v{version_no}: cited_stage_version "
                f"{row.get('cited_stage_version')} has no recorded schedule evidence for "
                f"{entries[listing_reference].get('performance_reference')}"
            )
        if state in ("published", "cancelled"):
            if (cited.get("local_date"), cited.get("local_time")) != (
                row.get("local_date"),
                row.get("local_time"),
            ):
                raise ValueError(
                    f"listing_versions {listing_reference} v{version_no}: published local_date and "
                    f"local_time must be copied from the cited stage version "
                    f"({cited.get('local_date')} {cited.get('local_time')}), not "
                    f"{row.get('local_date')} {row.get('local_time')}"
                )

    for listing_reference, entry in entries.items():
        current = entry.get("current_version")
        if not isinstance(current, int) or (listing_reference, current) not in version_keys:
            raise ValueError(
                f"listing_entries {listing_reference}: current_version {current} has no matching "
                f"listing version"
            )
        if entry.get("entry_status") == "live" and listing_reference not in published:
            raise ValueError(
                f"listing_entries {listing_reference}: a live entry must carry a published or "
                f"cancelled version"
            )

    before_entries = before.get("listing_entries") or {}
    before_states = {}
    for row in before.get("listing_versions") or []:
        before_states.setdefault(row.get("listing_reference"), []).append(
            row.get("version_state")
        )
    for listing_reference, old in before_entries.items():
        new = entries.get(listing_reference)
        if new is None:
            kept = [s for s in before_states.get(listing_reference, []) if s != "draft"]
            if kept:
                raise ValueError(
                    f"listing_entries {listing_reference}: an entry holding a published, "
                    f"superseded, cancelled or withdrawn version may not be deleted; only an "
                    f"unsent draft may be discarded"
                )
            continue
        for field in ("listing_reference", "performance_reference", "created_at"):
            if new.get(field) != old.get(field):
                raise ValueError(
                    f"listing_entries {listing_reference}: field {field} is immutable "
                    f"(was {old.get(field)!r}, would become {new.get(field)!r})"
                )

    before_versions = {
        (row.get("listing_reference"), row.get("version")): row
        for row in before.get("listing_versions") or []
    }
    after_versions = {(row.get("listing_reference"), row.get("version")): row for row in versions}
    for key, old in before_versions.items():
        if old.get("version_state") == "draft":
            continue
        new = after_versions.get(key)
        if new is None:
            raise ValueError(
                f"listing_versions {key[0]} v{key[1]}: a non-draft version may not be deleted"
            )
        for field, value in old.items():
            if field == "version_state":
                continue
            if new.get(field) != value:
                raise ValueError(
                    f"listing_versions {key[0]} v{key[1]}: field {field} of a non-draft version is "
                    f"immutable (was {value!r}, would become {new.get(field)!r})"
                )

    for name, mutable in (
        ("schedule_change_notices", ("state", "consumed_by_listing_version")),
        ("box_office_dispositions", ("consumed_by_listing_version",)),
    ):
        old_rows = before.get(name) or {}
        new_rows = after.get(name) or {}
        for key, old in old_rows.items():
            new = new_rows.get(key)
            if new is None:
                raise ValueError(f"{name} {key}: a recorded row may not be deleted")
            for field, value in old.items():
                if field in mutable:
                    continue
                if new.get(field) != value:
                    raise ValueError(
                        f"{name} {key}: field {field} is immutable "
                        f"(was {value!r}, would become {new.get(field)!r})"
                    )


class Playbill:
    """The Wickham Theater's versioned public what's-on listing desk."""

    def __init__(self, config: dict):
        self.config = PlaybillState(**config)

    # ------------------------------------------------------------------
    # internal helpers
    # ------------------------------------------------------------------
    def _now(self) -> str:
        return self.config.current_time

    def _evidence_rows(self, performance_reference: str) -> List[ScheduleEvidence]:
        rows = [
            row
            for row in self.config.schedule_evidence
            if row.performance_reference == performance_reference
        ]
        rows.sort(key=lambda row: row.stage_version)
        return rows

    def _current_evidence(self, performance_reference: str) -> Optional[ScheduleEvidence]:
        rows = self._evidence_rows(performance_reference)
        return rows[-1] if rows else None

    def _evidence_at(
        self, performance_reference: str, stage_version: int
    ) -> Optional[ScheduleEvidence]:
        for row in self.config.schedule_evidence:
            if (
                row.performance_reference == performance_reference
                and row.stage_version == stage_version
            ):
                return row
        return None

    def _entry_for(self, performance_reference: str) -> Optional[ListingEntry]:
        for entry in self.config.listing_entries.values():
            if entry.performance_reference == performance_reference:
                return entry
        return None

    def _require_entry(self, performance_reference: str) -> ListingEntry:
        entry = self._entry_for(performance_reference)
        if entry is None:
            raise _Refusal(
                "unknown_performance_reference",
                "No listing entry exists for that performance reference.",
                "performance_reference",
            )
        return entry

    def _versions_for(self, listing_reference: str) -> List[ListingVersion]:
        rows = [
            row for row in self.config.listing_versions if row.listing_reference == listing_reference
        ]
        rows.sort(key=lambda row: row.version)
        return rows

    def _version_at(self, listing_reference: str, version: int) -> Optional[ListingVersion]:
        for row in self.config.listing_versions:
            if row.listing_reference == listing_reference and row.version == version:
                return row
        return None

    def _current_version(self, entry: ListingEntry) -> Optional[ListingVersion]:
        return self._version_at(entry.listing_reference, entry.current_version)

    def _publication_version(self, entry: ListingEntry) -> Optional[ListingVersion]:
        rows = self._versions_for(entry.listing_reference)
        for row in reversed(rows):
            if row.version_state in ("published", "cancelled"):
                return row
        return None

    def _pending_notice(self, entry: ListingEntry) -> Optional[ScheduleChangeNotice]:
        if entry.pending_change_notice_id:
            notice = self.config.schedule_change_notices.get(entry.pending_change_notice_id)
            if notice is not None and notice.state == "pending":
                return notice
        for notice in self.config.schedule_change_notices.values():
            if notice.performance_reference == entry.performance_reference and notice.state == "pending":
                return notice
        return None

    def _latest_disposition(
        self, performance_reference: str, stage_version: int
    ) -> Optional[BoxOfficeDisposition]:
        found = None
        for disposition in self.config.box_office_dispositions.values():
            if (
                disposition.performance_reference == performance_reference
                and disposition.stage_version == stage_version
            ):
                found = disposition
        return found

    def _signal(self, entry: Optional[ListingEntry]) -> str:
        if entry is None or entry.entry_status != "live":
            return "none"
        published = self._publication_version(entry)
        if published is None:
            return "none"
        if published.version_state == "cancelled" or published.event_status == "cancelled":
            return "cancelled"
        if self._pending_notice(entry) is not None:
            return "changed"
        evidence = self._current_evidence(entry.performance_reference)
        if evidence is not None and evidence.stage_version > published.cited_stage_version:
            return "changed"
        return "current"

    def _has_newer(self, entry: Optional[ListingEntry]) -> bool:
        if entry is None:
            return False
        published = self._publication_version(entry)
        if published is None:
            return False
        evidence = self._current_evidence(entry.performance_reference)
        return evidence is not None and evidence.stage_version > published.cited_stage_version

    def _refresh_entry(self, entry: ListingEntry) -> None:
        entry.public_signal = self._signal(entry)
        entry.has_newer_evidence_than_published = self._has_newer(entry)

    def _allocate_id(self, prefix: str, existing: List[str], counter_attr: str) -> str:
        best = getattr(self.config, counter_attr)
        for identifier in existing:
            if identifier.startswith(prefix):
                suffix = identifier[len(prefix):]
                if suffix.isdigit():
                    best = max(best, int(suffix))
        candidate = best + 1
        while f"{prefix}{candidate:04d}" in existing:
            candidate += 1
        setattr(self.config, counter_attr, candidate)
        return f"{prefix}{candidate:04d}"

    def _log(
        self,
        listing_reference: Optional[str],
        performance_reference: str,
        action: str,
        version: Optional[int],
        note: str,
    ) -> ListingEvent:
        event_id = self._allocate_id(
            "LEV-", list(self.config.listing_events.keys()), "event_seq"
        )
        event = ListingEvent(
            event_id=event_id,
            listing_reference=listing_reference,
            performance_reference=performance_reference,
            action=action,
            version=version,
            note=note,
            at=self._now(),
        )
        self.config.listing_events[event_id] = event
        return event

    def _band(self, band_code: str) -> PriceBand:
        band = self.config.price_bands.get(band_code)
        if band is None:
            raise _Refusal(
                "unknown_price_band",
                "No price band with that code exists; read get_reference_data for the active bands.",
                "price_band_code",
            )
        return band

    def _check_band_applies(self, band: PriceBand, evidence: ScheduleEvidence) -> None:
        if not band.active:
            raise _Refusal(
                "inactive_price_band",
                f"Price band {band.band_code} is not active.",
                "price_band_code",
            )
        if band.scope == "production_code":
            matches = band.scope_value == evidence.production_code
        else:
            matches = band.scope_value == evidence.space_code
        if not matches:
            raise _Refusal(
                "band_scope_mismatch",
                f"Price band {band.band_code} is scoped to {band.scope} "
                f"{band.scope_value} and cannot be used for production "
                f"{evidence.production_code} in space {evidence.space_code}.",
                "price_band_code",
            )

    def _copy_evidence_into(
        self, version: ListingVersion, evidence: ScheduleEvidence
    ) -> None:
        version.production_title = evidence.production_title
        version.performance_type = evidence.performance_type
        version.space_code = evidence.space_code
        version.space_name = evidence.space_name
        version.local_date = evidence.local_date
        version.local_time = evidence.local_time
        version.time_zone = self.config.time_zone
        version.on_sale_state = evidence.on_sale_state
        version.cited_stage_version = evidence.stage_version

    def _entry_payload(self, entry: ListingEntry) -> dict:
        return {
            "listing_reference": entry.listing_reference,
            "performance_reference": entry.performance_reference,
            "production_code": entry.production_code,
            "entry_status": entry.entry_status,
            "current_version": entry.current_version,
            "public_signal": self._signal(entry),
            "has_newer_evidence_than_published": self._has_newer(entry),
            "pending_change_notice_id": entry.pending_change_notice_id,
            "created_at": entry.created_at,
            "updated_at": entry.updated_at,
        }

    def _evidence_payload(self, evidence: ScheduleEvidence) -> dict:
        current = self._current_evidence(evidence.performance_reference)
        return {
            "performance_reference": evidence.performance_reference,
            "stage_version": evidence.stage_version,
            "production_code": evidence.production_code,
            "production_title": evidence.production_title,
            "performance_type": evidence.performance_type,
            "space_code": evidence.space_code,
            "space_name": evidence.space_name,
            "local_date": evidence.local_date,
            "local_time": evidence.local_time,
            "time_zone": evidence.time_zone,
            "duration_minutes": evidence.duration_minutes,
            "schedule_status": evidence.schedule_status,
            "on_sale_state": evidence.on_sale_state,
            "recorded_at": evidence.recorded_at,
            "is_current": current is not None and current.stage_version == evidence.stage_version,
        }

    def _version_summary(self, listing_reference: str) -> List[dict]:
        return [
            {
                "version": row.version,
                "version_state": row.version_state,
                "event_status": row.event_status,
                "local_date": row.local_date,
                "local_time": row.local_time,
                "published_at": row.published_at,
            }
            for row in self._versions_for(listing_reference)
        ]

    # ------------------------------------------------------------------
    # reference data and reads
    # ------------------------------------------------------------------
    @tool_guarded
    def get_reference_data(self) -> dict:
        """Return Playbill's seeded reference data for publishing a listing.

        Gives the season window any published date must fall inside, the single time
        zone, the currency, the venue and the two spaces (names only, since Playbill
        holds no seats), every price band with its scope and USD min-max, and the
        closed catalogues of entry statuses, version states, event statuses, on-sale
        states, performance types, change types and the accepted move, cancellation
        and correction reason codes.

        Returns:
            A reference object with season_code, season_start, season_end, time_zone,
            currency, venue, spaces, price_bands and the closed catalogues including
            move_reason_codes, cancellation_reason_codes and correction_reason_codes.
        """
        bands = sorted(self.config.price_bands.values(), key=lambda band: band.band_code)
        return {
            "season_code": self.config.season_code,
            "season_start": self.config.season_start,
            "season_end": self.config.season_end,
            "time_zone": self.config.time_zone,
            "currency": self.config.currency,
            "venue": self.config.venue,
            "spaces": [
                {"space_code": space.space_code, "space_name": space.space_name}
                for space in self.config.spaces
            ],
            "price_bands": [
                {
                    "band_code": band.band_code,
                    "label": band.label,
                    "scope": band.scope,
                    "scope_value": band.scope_value,
                    "currency": band.currency,
                    "min_price": band.min_price,
                    "max_price": band.max_price,
                    "active": band.active,
                }
                for band in bands
            ],
            "entry_statuses": list(ENTRY_STATUSES),
            "version_states": list(VERSION_STATES),
            "event_statuses": list(EVENT_STATUSES),
            "on_sale_states": list(ON_SALE_STATES),
            "performance_types": list(PERFORMANCE_TYPES),
            "change_types": list(CHANGE_TYPES),
            "move_reason_codes": list(MOVE_REASON_CODES),
            "cancellation_reason_codes": list(CANCELLATION_REASON_CODES),
            "correction_reason_codes": list(CORRECTION_REASON_CODES),
        }

    @tool_guarded
    def search_listings(
        self,
        entry_status: Optional[str] = None,
        public_signal: Optional[str] = None,
        production_code: Optional[str] = None,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        on_sale_state: Optional[str] = None,
        page: Optional[int] = None,
        per_page: Optional[int] = None,
    ) -> dict:
        """Search listing entries, filtered by publication state and current version.

        Filters combine with AND. from_date and to_date are inclusive YYYY-MM-DD bounds
        on the current version's local date. Rows are ordered by local date then local
        time; an out-of-range page returns an empty listings array with the true total.

        Args:
            entry_status: draft, live or withdrawn.
            public_signal: current, changed, cancelled or none.
            production_code: StageCalendar production code copied onto the entry.
            from_date: Inclusive YYYY-MM-DD lower bound on the current version date.
            to_date: Inclusive YYYY-MM-DD upper bound on the current version date.
            on_sale_state: on_sale or off_sale on the current version.
            page: 1-based page number; defaults to 1.
            per_page: Rows per page; defaults to 20, maximum 100.

        Returns:
            An object with listings, page, per_page and the true total; each row carries
            listing_reference, performance_reference, entry_status, public_signal and the
            current version's date, space, band, on-sale state and event status.
        """
        if entry_status is not None:
            _choice(entry_status, "entry_status", ENTRY_STATUSES)
        if public_signal is not None:
            _choice(public_signal, "public_signal", PUBLIC_SIGNALS)
        if on_sale_state is not None:
            _choice(on_sale_state, "on_sale_state", ON_SALE_STATES)
        if production_code is not None:
            _as_str(production_code, "production_code")
        low = _parse_date(from_date, "from_date").isoformat() if from_date is not None else None
        high = _parse_date(to_date, "to_date").isoformat() if to_date is not None else None
        if low is not None and high is not None and low > high:
            raise _Refusal(
                "invalid_date_range",
                "from_date must not be later than to_date.",
                "from_date",
            ).envelope()
        page_no = 1 if page is None else _as_int(page, "page", 1)
        size = 20 if per_page is None else _as_int(per_page, "per_page", 1)
        if size > 100:
            raise _Refusal(
                "invalid_value", "per_page must not exceed 100.", "per_page"
            ).envelope()

        rows = []
        for entry in self.config.listing_entries.values():
            version = self._current_version(entry)
            if version is None:
                continue
            signal = self._signal(entry)
            if entry_status is not None and entry.entry_status != entry_status:
                continue
            if public_signal is not None and signal != public_signal:
                continue
            if production_code is not None and entry.production_code != production_code:
                continue
            if on_sale_state is not None and version.on_sale_state != on_sale_state:
                continue
            if low is not None and version.local_date < low:
                continue
            if high is not None and version.local_date > high:
                continue
            rows.append(
                {
                    "listing_reference": entry.listing_reference,
                    "performance_reference": entry.performance_reference,
                    "production_code": entry.production_code,
                    "entry_status": entry.entry_status,
                    "current_version": entry.current_version,
                    "public_signal": signal,
                    "public_title": version.public_title,
                    "local_date": version.local_date,
                    "local_time": version.local_time,
                    "space_name": version.space_name,
                    "on_sale_state": version.on_sale_state,
                    "event_status": version.event_status,
                    "price_band_code": version.price_band_code,
                }
            )
        rows.sort(
            key=lambda row: (
                row["local_date"],
                row["local_time"],
                row["listing_reference"],
            )
        )
        total = len(rows)
        start = (page_no - 1) * size
        return {
            "listings": rows[start:start + size],
            "page": page_no,
            "per_page": size,
            "total": total,
        }

    @tool_guarded
    def get_listing(self, performance_reference: str) -> dict:
        """Read one listing entry in full by its StageCalendar performance reference.

        Returns the entry state and derived public signal, the current version in full,
        the published or cancelled version, any pending schedule change notice, the
        latest box office disposition recorded for the current evidence version, the
        current schedule evidence the entry must follow, and a compact version summary.

        Args:
            performance_reference: StageCalendar reference already recorded by
                record_schedule_evidence, e.g. PRF-MAIN-20260808-OPN; never a title or date.

        Returns:
            The entry object with listing_reference, entry_status, current_version,
            public_signal, pending_change_notice_id, current_version_detail,
            published_version, pending_change_notice, latest_disposition,
            current_evidence and version_summary.
        """
        pref = _as_str(performance_reference, "performance_reference")
        entry = self._entry_for(pref)
        if entry is None:
            raise _Refusal(
                "unknown_performance_reference",
                "No listing entry or schedule evidence exists for that performance reference.",
                "performance_reference",
            ).envelope()
        current = self._current_version(entry)
        published = self._publication_version(entry)
        notice = self._pending_notice(entry)
        evidence = self._current_evidence(pref)
        disposition = None
        if evidence is not None:
            disposition = self._latest_disposition(pref, evidence.stage_version)
        payload = self._entry_payload(entry)
        payload["current_version_detail"] = (
            current.model_dump() if current is not None else None
        )
        payload["published_version"] = (
            {
                "version": published.version,
                "version_state": published.version_state,
                "event_status": published.event_status,
                "local_date": published.local_date,
                "local_time": published.local_time,
                "on_sale_state": published.on_sale_state,
            }
            if published is not None
            else None
        )
        payload["pending_change_notice"] = (
            notice.model_dump() if notice is not None else None
        )
        payload["latest_disposition"] = (
            disposition.model_dump() if disposition is not None else None
        )
        payload["current_evidence"] = (
            {
                "performance_reference": evidence.performance_reference,
                "stage_version": evidence.stage_version,
                "production_code": evidence.production_code,
                "production_title": evidence.production_title,
                "performance_type": evidence.performance_type,
                "local_date": evidence.local_date,
                "local_time": evidence.local_time,
                "space_code": evidence.space_code,
                "space_name": evidence.space_name,
                "duration_minutes": evidence.duration_minutes,
                "schedule_status": evidence.schedule_status,
                "on_sale_state": evidence.on_sale_state,
            }
            if evidence is not None
            else None
        )
        payload["version_summary"] = self._version_summary(entry.listing_reference)
        return payload

    @tool_guarded
    def get_listing_version(self, performance_reference: str, version: int) -> dict:
        """Read one frozen listing version so a superseded date stays inspectable.

        Every stored field of the snapshot is returned, including cited_stage_version,
        cited_disposition_id, supersedes_version and, on a rescheduled version,
        previous_local_date and previous_local_time.

        Args:
            performance_reference: StageCalendar reference of the performance.
            version: Version number on that entry, starting at 1.

        Returns:
            The version snapshot with its version_state, public and production title,
            local date and time with zone, space, USD band, on-sale state, event status,
            prior date and time, reason, citations and published_at.
        """
        pref = _as_str(performance_reference, "performance_reference")
        number = _as_int(version, "version", 1)
        entry = self._entry_for(pref)
        if entry is None:
            raise _Refusal(
                "unknown_performance_reference",
                "No listing entry exists for that performance reference.",
                "performance_reference",
            ).envelope()
        row = self._version_at(entry.listing_reference, number)
        if row is None:
            raise _Refusal(
                "unknown_version",
                "No version with that number exists for the performance reference.",
                "version",
            ).envelope()
        payload = row.model_dump()
        payload["performance_reference"] = entry.performance_reference
        return payload

    @tool_guarded
    def list_listing_versions(self, performance_reference: str) -> dict:
        """List the full version chain of one entry, oldest first, for audit.

        Every version is returned, including superseded, withdrawn and cancelled ones,
        so a moved performance's earlier date stays readable after republication.

        Args:
            performance_reference: StageCalendar reference of the performance whose
                chain is wanted.

        Returns:
            An object with performance_reference, listing_reference, entry_status,
            current_version, public_signal, versions and total; each version row carries
            its number, state, event status, local date and time, on-sale state, cited
            stage version, superseded version and published_at.
        """
        pref = _as_str(performance_reference, "performance_reference")
        entry = self._require_entry(pref)
        versions = [
            {
                "version": row.version,
                "version_state": row.version_state,
                "event_status": row.event_status,
                "local_date": row.local_date,
                "local_time": row.local_time,
                "on_sale_state": row.on_sale_state,
                "cited_stage_version": row.cited_stage_version,
                "supersedes_version": row.supersedes_version,
                "published_at": row.published_at,
            }
            for row in self._versions_for(entry.listing_reference)
        ]
        return {
            "performance_reference": entry.performance_reference,
            "listing_reference": entry.listing_reference,
            "entry_status": entry.entry_status,
            "current_version": entry.current_version,
            "public_signal": self._signal(entry),
            "versions": versions,
            "total": len(versions),
        }

    @tool_guarded
    def list_listing_events(self, performance_reference: str, limit: Optional[int] = None) -> dict:
        """List the append-only action trail for one entry, oldest first.

        Each row names the action (entry_created, draft_updated, draft_discarded,
        published, superseded, cancelled, corrected, withdrawn, evidence_recorded,
        change_noticed, disposition_recorded), the version it concerned and when it ran.

        Args:
            performance_reference: StageCalendar reference of the performance.
            limit: Maximum rows to return, most recent last; defaults to 50.

        Returns:
            An object with performance_reference, events and total; each event carries
            event_id, listing_reference, action, version, note and at.
        """
        pref = _as_str(performance_reference, "performance_reference")
        entry = self._require_entry(pref)
        cap = 50 if limit is None else _as_int(limit, "limit", 1)
        rows = [
            event.model_dump()
            for event in self.config.listing_events.values()
            if event.performance_reference == entry.performance_reference
        ]
        rows.sort(key=lambda row: row["event_id"])
        return {
            "performance_reference": entry.performance_reference,
            "events": rows[:cap],
            "total": len(rows),
        }

    @tool_guarded
    def get_public_listing(
        self, from_date: Optional[str] = None, to_date: Optional[str] = None
    ) -> dict:
        """Return the patron-facing what's-on listing for an inclusive date range.

        Only live entries with a published or cancelled version appear; drafts and
        withdrawn entries never appear. A moved but unpublished performance still shows
        its published date with public_signal changed and no new date. Internal
        identifiers, evidence versions and disposition ids are not returned.

        Args:
            from_date: Inclusive YYYY-MM-DD lower bound; defaults to the season start.
            to_date: Inclusive YYYY-MM-DD upper bound; defaults to the season end.

        Returns:
            An object with season_code, time_zone, currency, entries and total; each entry
            carries public_title, local date and time with zone, space, USD price_band,
            on_sale_state, event_status, public_signal, prior date and change note.
        """
        low = (
            _parse_date(from_date, "from_date").isoformat()
            if from_date is not None
            else self.config.season_start
        )
        high = (
            _parse_date(to_date, "to_date").isoformat()
            if to_date is not None
            else self.config.season_end
        )
        if low > high:
            raise _Refusal(
                "invalid_date_range",
                "from_date must not be later than to_date.",
                "from_date",
            ).envelope()
        entries = []
        for entry in self.config.listing_entries.values():
            if entry.entry_status != "live":
                continue
            published = self._publication_version(entry)
            if published is None:
                continue
            if published.local_date < low or published.local_date > high:
                continue
            entries.append(
                {
                    "public_title": published.public_title,
                    "performance_type": published.performance_type,
                    "local_date": published.local_date,
                    "local_time": published.local_time,
                    "time_zone": published.time_zone,
                    "space_name": published.space_name,
                    "price_band": {
                        "code": published.price_band_code,
                        "min": published.price_min_usd,
                        "max": published.price_max_usd,
                        "currency": published.currency,
                    },
                    "on_sale_state": published.on_sale_state,
                    "event_status": published.event_status,
                    "public_signal": self._signal(entry),
                    "previous_local_date": published.previous_local_date,
                    "previous_local_time": published.previous_local_time,
                    "change_note": published.change_note,
                }
            )
        entries.sort(key=lambda row: (row["local_date"], row["local_time"], row["public_title"]))
        return {
            "season_code": self.config.season_code,
            "time_zone": self.config.time_zone,
            "currency": self.config.currency,
            "entries": entries,
            "total": len(entries),
        }

    @tool_guarded
    def list_schedule_evidence(self, performance_reference: str) -> dict:
        """List every recorded StageCalendar version for one performance reference.

        Rows come oldest stage_version first with the current row flagged. A listing
        entry need not exist for the reference to be listed.

        Args:
            performance_reference: StageCalendar reference whose recorded versions are
                wanted.

        Returns:
            An object with performance_reference, current_stage_version, evidence and
            total; each row carries stage_version, production code and title, date, time,
            space, performance type, duration_minutes, schedule status, on-sale state,
            recorded_at and is_current.
        """
        pref = _as_str(performance_reference, "performance_reference")
        rows = self._evidence_rows(pref)
        if not rows:
            raise _Refusal(
                "unknown_performance_reference",
                "No schedule evidence has been recorded for that performance reference.",
                "performance_reference",
            ).envelope()
        payload = [self._evidence_payload(row) for row in rows]
        return {
            "performance_reference": pref,
            "current_stage_version": rows[-1].stage_version,
            "evidence": payload,
            "total": len(payload),
        }

    # ------------------------------------------------------------------
    # evidence intake
    # ------------------------------------------------------------------
    @tool_guarded
    def record_schedule_evidence(
        self,
        performance_reference: str,
        stage_version: int,
        production_code: str,
        production_title: str,
        performance_type: str,
        space_code: str,
        local_date: str,
        local_time: str,
        schedule_status: str,
        on_sale_state: str,
        duration_minutes: Optional[int] = None,
    ) -> dict:
        """Store the listings editor's read of one StageCalendar performance version.

        Appends an immutable evidence row; every later publication copies its date,
        time, space, performance type, title and on-sale state. stage_version must
        exceed every version already recorded for the reference, local_date must fall
        inside the season window, and a date, time or space change must arrive with
        schedule_status moved. Recording evidence never alters a published version; it
        only makes the entry report newer evidence than it published.

        Args:
            performance_reference: StageCalendar's stable reference for the performance,
                e.g. PRF-MAIN-20260808-OPN; the only join key.
            stage_version: StageCalendar version number read; must exceed every version
                already stored for this reference.
            production_code: StageCalendar production code, used to match
                production-scoped price bands.
            production_title: Production title exactly as issued by StageCalendar.
            performance_type: preview, opening or regular, copied from the peer catalogue.
            space_code: MAIN or STUDIO.
            local_date: YYYY-MM-DD America/New_York date inside the season window.
            local_time: HH:MM 24-hour America/New_York time.
            schedule_status: scheduled, moved or cancelled as stated by StageCalendar.
            on_sale_state: on_sale or off_sale as stated for that version.
            duration_minutes: Optional display-only running time; omitted when absent.

        Returns:
            The stored evidence row with stage_version, date, time, space, schedule
            status, on-sale state, recorded_at and is_current, plus the entry summary
            when an entry already exists for the reference.
        """
        pref = _as_str(performance_reference, "performance_reference")
        version_no = _as_int(stage_version, "stage_version", 1)
        code = _as_str(production_code, "production_code")
        title = _as_str(production_title, "production_title")
        kind = _choice(performance_type, "performance_type", PERFORMANCE_TYPES)
        space = _choice(space_code, "space_code", list(SPACES.keys()))
        day = _parse_date(local_date, "local_date").isoformat()
        if not (self.config.season_start <= day <= self.config.season_end):
            raise _Refusal(
                "date_outside_season",
                f"local_date must fall inside the season window "
                f"{self.config.season_start} to {self.config.season_end}.",
                "local_date",
            ).envelope()
        clock = _parse_time(local_time, "local_time")
        status = _choice(schedule_status, "schedule_status", SCHEDULE_STATUSES)
        sale = _choice(on_sale_state, "on_sale_state", ON_SALE_STATES)
        duration = (
            None
            if duration_minutes is None
            else _as_int(duration_minutes, "duration_minutes", 0)
        )

        rows = self._evidence_rows(pref)
        if rows and version_no <= rows[-1].stage_version:
            raise _Refusal(
                "stale_stage_version",
                "stage_version must be greater than the current recorded version for this "
                "performance reference.",
                "stage_version",
            ).envelope()
        if rows:
            previous = rows[-1]
            moved_shape = (
                previous.local_date != day
                or previous.local_time != clock
                or previous.space_code != space
            )
            if moved_shape and status != "moved":
                raise _Refusal(
                    "status_contradicts_change",
                    "A changed date, time or space must be recorded with schedule_status "
                    "moved; scheduled is only for an unchanged date, time and space.",
                    "schedule_status",
                ).envelope()

        row = ScheduleEvidence(
            performance_reference=pref,
            stage_version=version_no,
            production_code=code,
            production_title=title,
            performance_type=kind,
            space_code=space,
            space_name=SPACES[space],
            local_date=day,
            local_time=clock,
            time_zone=self.config.time_zone,
            duration_minutes=duration,
            schedule_status=status,
            on_sale_state=sale,
            recorded_at=self._now(),
        )
        self.config.schedule_evidence.append(row)
        entry = self._entry_for(pref)
        if entry is not None:
            self._refresh_entry(entry)
            entry.updated_at = self._now()
        self._log(
            entry.listing_reference if entry is not None else None,
            pref,
            "evidence_recorded",
            None,
            f"stage version {version_no} {status} {day} {clock} {space}",
        )
        payload = self._evidence_payload(row)
        payload["entry"] = self._entry_payload(entry) if entry is not None else None
        return payload

    @tool_guarded
    def record_schedule_change(
        self,
        performance_reference: str,
        to_stage_version: int,
        change_type: str,
        reason_code: str,
        change_note: str,
    ) -> dict:
        """Flag a live listing as changed after StageCalendar issues a new version.

        The entry keeps publishing its current version untouched, so the public listing
        still shows the previously published date with public_signal changed and no new
        date until the box office's dispositions allow republication. The evidence for
        to_stage_version must already be recorded and current, and its schedule_status
        must agree with change_type.

        Args:
            performance_reference: Reference of the live entry that must be flagged.
            to_stage_version: The newer StageCalendar version already recorded as
                current evidence; must equal it.
            change_type: moved or cancelled; must agree with the evidence status.
            reason_code: From the matching catalogue in get_reference_data: move codes
                production_schedule_change, space_conflict, cast_availability,
                technical_delay; cancellation codes production_cancelled,
                space_unavailable, force_majeure.
            change_note: StageCalendar's stated reason text, shown in the public listing.

        Returns:
            The pending notice with change_notice_id, from and to stage versions, reason,
            recorded_at and state, plus the entry summary now flagged as changed.
        """
        pref = _as_str(performance_reference, "performance_reference")
        version_no = _as_int(to_stage_version, "to_stage_version", 1)
        kind = _choice(change_type, "change_type", CHANGE_TYPES)
        note_text = _as_str(change_note, "change_note")
        catalogue = MOVE_REASON_CODES if kind == "moved" else CANCELLATION_REASON_CODES
        reason = _choice(reason_code, "reason_code", catalogue)
        entry = self._require_entry(pref)
        if entry.entry_status != "live":
            raise _Refusal(
                "entry_not_live",
                "Only a live entry with a published version can be flagged as changed.",
                "performance_reference",
            ).envelope()
        published = self._publication_version(entry)
        if published is None or published.version_state != "published":
            raise _Refusal(
                "no_published_version",
                "The entry has no current published version to flag as changed.",
                "performance_reference",
            ).envelope()
        existing = self._pending_notice(entry)
        if existing is not None:
            raise _Refusal(
                "duplicate_pending_notice",
                f"Notice {existing.change_notice_id} is already pending for this entry; publish "
                f"or cancel it before recording another change.",
                "performance_reference",
            ).envelope()
        evidence = self._current_evidence(pref)
        if evidence is None or evidence.stage_version != version_no:
            raise _Refusal(
                "stale_stage_version",
                "to_stage_version must equal the current recorded schedule evidence for this "
                "performance reference.",
                "to_stage_version",
            ).envelope()
        expected_status = "moved" if kind == "moved" else "cancelled"
        if evidence.schedule_status != expected_status:
            raise _Refusal(
                "change_type_mismatch",
                "The current schedule evidence does not carry the schedule status implied by "
                "this change type.",
                "change_type",
            ).envelope()

        notice_id = self._allocate_id(
            "CHG-", list(self.config.schedule_change_notices.keys()), "change_notice_seq"
        )
        notice = ScheduleChangeNotice(
            change_notice_id=notice_id,
            performance_reference=pref,
            from_stage_version=published.cited_stage_version,
            to_stage_version=version_no,
            change_type=kind,
            reason_code=reason,
            change_note=note_text,
            recorded_at=self._now(),
            state="pending",
            consumed_by_listing_version=None,
        )
        self.config.schedule_change_notices[notice_id] = notice
        entry.pending_change_notice_id = notice_id
        entry.updated_at = self._now()
        self._refresh_entry(entry)
        self._log(
            entry.listing_reference,
            pref,
            "change_noticed",
            None,
            f"{kind} stage version {version_no} reason {reason}",
        )
        payload = notice.model_dump()
        payload["entry"] = self._entry_payload(entry)
        return payload

    @tool_guarded
    def record_box_office_disposition(
        self,
        performance_reference: str,
        stage_version: int,
        revised_local_date: str,
        revised_local_time: str,
        on_sale_state: str,
        orders_total: int,
        orders_exchanged: int,
        orders_refunded: int,
        reported_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        box_office_notice_reference: Optional[str] = None,
    ) -> dict:
        """Store the box office report that every affected order is dispositioned.

        This report gates publishing the revised date or the cancellation. The reported
        date and time are verified against the current schedule evidence for that stage
        version; Playbill performs no date arithmetic. The most recently recorded report
        for the current evidence version governs publication.

        Args:
            performance_reference: Reference the box office reported on; must carry a
                pending change notice.
            stage_version: The StageCalendar version being dispositioned; must equal the
                current evidence version.
            revised_local_date: YYYY-MM-DD the box office reports; must equal the current
                evidence local date.
            revised_local_time: HH:MM the box office reports; must equal the current
                evidence local time.
            on_sale_state: on_sale or off_sale to publish on the rescheduled version;
                ignored for cancellations, which are always off_sale.
            orders_total: Affected orders the box office counted.
            orders_exchanged: Affected orders moved to another performance.
            orders_refunded: Affected orders refunded with a HouseAccounts confirmation.
            reported_at: ISO-8601 timestamp with offset; not later than the environment
                clock.
            box_office_notice_reference: Optional opaque box office reference, kept for
                display only.

        Returns:
            The stored disposition with disposition_id, stage_version, revised date and
            time, on-sale state, order counts, reported_at and consumed_by_listing_version,
            plus the entry summary still flagged as changed.
        """
        pref = _as_str(performance_reference, "performance_reference")
        version_no = _as_int(stage_version, "stage_version", 1)
        day = _parse_date(revised_local_date, "revised_local_date").isoformat()
        clock = _parse_time(revised_local_time, "revised_local_time")
        sale = _choice(on_sale_state, "on_sale_state", ON_SALE_STATES)
        total = _as_int(orders_total, "orders_total", 0)
        exchanged = _as_int(orders_exchanged, "orders_exchanged", 0)
        refunded = _as_int(orders_refunded, "orders_refunded", 0)
        reported = _parse_instant(reported_at, "reported_at")
        if reported > _parse_instant(self._now(), "current_time"):
            raise _Refusal(
                "reported_at_in_future",
                "reported_at must not be later than the current time.",
                "reported_at",
            ).envelope()
        notice_ref = (
            None
            if box_office_notice_reference is None
            else _as_str(box_office_notice_reference, "box_office_notice_reference")
        )
        entry = self._require_entry(pref)
        notice = self._pending_notice(entry)
        if notice is None:
            raise _Refusal(
                "no_pending_change_notice",
                "Record the schedule change before the box office disposition report.",
                "performance_reference",
            ).envelope()
        evidence = self._current_evidence(pref)
        if evidence is None or evidence.stage_version != version_no:
            raise _Refusal(
                "stale_stage_version",
                "stage_version must equal the current recorded schedule evidence for this "
                "performance reference.",
                "stage_version",
            ).envelope()
        if day != evidence.local_date or clock != evidence.local_time:
            raise _Refusal(
                "revised_date_mismatch",
                "The reported revised date and time do not match the current schedule evidence "
                "for this stage version.",
                "revised_local_date",
            ).envelope()
        if exchanged + refunded > total:
            raise _Refusal(
                "orders_unaccounted",
                "orders_exchanged plus orders_refunded must not exceed orders_total.",
                "orders_total",
            ).envelope()

        disposition_id = self._allocate_id(
            "DSP-", list(self.config.box_office_dispositions.keys()), "disposition_seq"
        )
        disposition = BoxOfficeDisposition(
            disposition_id=disposition_id,
            performance_reference=pref,
            stage_version=version_no,
            revised_local_date=day,
            revised_local_time=clock,
            on_sale_state=sale,
            orders_total=total,
            orders_exchanged=exchanged,
            orders_refunded=refunded,
            box_office_notice_reference=notice_ref,
            reported_at=reported_at,
            recorded_at=self._now(),
            consumed_by_listing_version=None,
        )
        self.config.box_office_dispositions[disposition_id] = disposition
        entry.updated_at = self._now()
        self._refresh_entry(entry)
        self._log(
            entry.listing_reference,
            pref,
            "disposition_recorded",
            None,
            f"stage version {version_no} total {total} exchanged {exchanged} refunded {refunded}",
        )
        payload = disposition.model_dump()
        payload["entry"] = self._entry_payload(entry)
        return payload

    # ------------------------------------------------------------------
    # draft lifecycle
    # ------------------------------------------------------------------
    def _new_version(
        self,
        entry: ListingEntry,
        evidence: ScheduleEvidence,
        band: PriceBand,
        public_title: str,
        number: int,
        state: str,
    ) -> ListingVersion:
        return ListingVersion(
            listing_reference=entry.listing_reference,
            version=number,
            version_state=state,
            public_title=public_title,
            production_title=evidence.production_title,
            performance_type=evidence.performance_type,
            space_code=evidence.space_code,
            space_name=evidence.space_name,
            local_date=evidence.local_date,
            local_time=evidence.local_time,
            time_zone=self.config.time_zone,
            price_band_code=band.band_code,
            price_min_usd=band.min_price,
            price_max_usd=band.max_price,
            currency=band.currency,
            on_sale_state=evidence.on_sale_state,
            event_status="scheduled",
            previous_local_date=None,
            previous_local_time=None,
            change_reason_code=None,
            change_note=None,
            cited_stage_version=evidence.stage_version,
            cited_disposition_id=None,
            supersedes_version=None,
            published_at=None,
        )

    @tool_guarded
    def create_listing_draft(
        self, performance_reference: str, price_band_code: str, public_title: Optional[str] = None
    ) -> dict:
        """Open the listings editor's draft for a performance reference.

        The draft copies production title, performance type, space, local date, local
        time, time zone and on-sale state from the current recorded StageCalendar
        evidence; none of those is typed in here. A new reference gets its own listing
        reference, while a withdrawn entry is reopened on the same listing reference and
        keeps its withdrawn version in the readable chain.

        Args:
            performance_reference: StageCalendar reference already recorded by
                record_schedule_evidence.
            price_band_code: Active band code from get_reference_data, e.g. MAIN_OPEN;
                its scope must match the performance's production or space.
            public_title: Optional patron-facing title; defaults to the production title
                in the cited schedule evidence.

        Returns:
            The entry with listing_reference, entry_status, current_version and
            public_signal, plus the draft version carrying the copied date, time, space,
            band and cited_stage_version.
        """
        pref = _as_str(performance_reference, "performance_reference")
        band = self._band(_as_str(price_band_code, "price_band_code"))
        title = None if public_title is None else _as_str(public_title, "public_title")
        evidence = self._current_evidence(pref)
        if evidence is None:
            raise _Refusal(
                "unknown_performance_reference",
                "No schedule evidence has been recorded for that performance reference; record "
                "the StageCalendar read first.",
                "performance_reference",
            ).envelope()
        self._check_band_applies(band, evidence)
        if evidence.schedule_status == "cancelled":
            raise _Refusal(
                "cancelled_performance",
                "The current schedule evidence cancels this performance; a cancelled "
                "performance cannot be drafted for sale.",
                "performance_reference",
            ).envelope()
        entry = self._entry_for(pref)
        if entry is not None:
            if entry.entry_status == "live":
                raise _Refusal(
                    "duplicate_entry",
                    "A live listing entry already exists for that performance reference.",
                    "performance_reference",
                ).envelope()
            current = self._current_version(entry)
            if entry.entry_status == "draft" or (
                current is not None and current.version_state == "draft"
            ):
                raise _Refusal(
                    "draft_already_open",
                    "A draft is already open for this entry; edit it with update_listing_draft.",
                    "performance_reference",
                ).envelope()

        now = self._now()
        if entry is None:
            listing_reference = self._allocate_id(
                "WIC-LST-", list(self.config.listing_entries.keys()), "listing_seq"
            )
            entry = ListingEntry(
                listing_reference=listing_reference,
                performance_reference=pref,
                production_code=evidence.production_code,
                entry_status="draft",
                current_version=1,
                public_signal="none",
                has_newer_evidence_than_published=False,
                pending_change_notice_id=None,
                created_at=now,
                updated_at=now,
            )
            self.config.listing_entries[listing_reference] = entry
            action = "entry_created"
        else:
            entry.entry_status = "draft"
            entry.current_version = entry.current_version + 1
            entry.pending_change_notice_id = None
            entry.updated_at = now
            action = "draft_updated"
        version = self._new_version(
            entry,
            evidence,
            band,
            title if title is not None else evidence.production_title,
            entry.current_version,
            "draft",
        )
        self.config.listing_versions.append(version)
        self._refresh_entry(entry)
        self._log(
            entry.listing_reference,
            pref,
            action,
            version.version,
            f"draft citing stage version {evidence.stage_version} band {band.band_code}",
        )
        payload = self._entry_payload(entry)
        payload["version"] = version.model_dump()
        return payload

    @tool_guarded
    def update_listing_draft(
        self,
        performance_reference: str,
        expected_version: int,
        price_band_code: Optional[str] = None,
        public_title: Optional[str] = None,
    ) -> dict:
        """Change the price band or public title of an unpublished draft.

        Only price_band_code and public_title may change; the date, time, space,
        performance type and on-sale state stay as copied from the recorded evidence.
        A published version is repaired with correct_listing instead.

        Args:
            performance_reference: Reference of the entry whose draft is being edited.
            expected_version: The entry's current_version as just read.
            price_band_code: Replacement active band code; omit to keep the band.
            public_title: Replacement patron-facing title; omit to keep the title.

        Returns:
            The entry with current_version and updated_at, plus the draft version showing
            the band, title, copied date and time, on-sale state and cited_stage_version.
        """
        pref = _as_str(performance_reference, "performance_reference")
        expected = _as_int(expected_version, "expected_version", 1)
        if price_band_code is None and public_title is None:
            raise _Refusal(
                "nothing_to_update",
                "Supply price_band_code or public_title to update the draft.",
                "price_band_code",
            ).envelope()
        entry = self._require_entry(pref)
        if entry.current_version != expected:
            raise _Refusal(
                "stale_version",
                f"expected_version {expected} does not match the entry's current_version "
                f"{entry.current_version}; read the entry again.",
                "expected_version",
            ).envelope()
        version = self._current_version(entry)
        if version is None or version.version_state != "draft":
            raise _Refusal(
                "not_a_draft",
                "Only an unpublished draft version can be updated; use correct_listing for a "
                "published version.",
                "expected_version",
            ).envelope()
        evidence = self._current_evidence(pref)
        if evidence is None:
            raise _Refusal(
                "unknown_performance_reference",
                "No schedule evidence has been recorded for that performance reference.",
                "performance_reference",
            ).envelope()
        new_band = None
        if price_band_code is not None:
            new_band = self._band(_as_str(price_band_code, "price_band_code"))
            self._check_band_applies(new_band, evidence)
        new_title = None if public_title is None else _as_str(public_title, "public_title")
        if new_band is not None:
            version.price_band_code = new_band.band_code
            version.price_min_usd = new_band.min_price
            version.price_max_usd = new_band.max_price
            version.currency = new_band.currency
        if new_title is not None:
            version.public_title = new_title
        entry.updated_at = self._now()
        self._refresh_entry(entry)
        self._log(
            entry.listing_reference,
            pref,
            "draft_updated",
            version.version,
            f"draft band {version.price_band_code} title {version.public_title}",
        )
        payload = self._entry_payload(entry)
        payload["version"] = version.model_dump()
        return payload

    @tool_guarded
    def discard_draft(self, performance_reference: str, expected_version: int) -> dict:
        """Throw away an unsent draft so a mistaken band or title never goes out.

        If the entry holds no other version it is removed entirely and the reference can
        be opened again; if a withdrawn entry's republication draft is discarded, the
        entry returns to withdrawn pointing at its last withdrawn version.

        Args:
            performance_reference: Reference of the entry whose draft is discarded.
            expected_version: The entry's current_version as just read.

        Returns:
            An object with performance_reference, listing_reference, discarded_version,
            entry_status (removed when the entry was deleted), current_version and
            public_signal.
        """
        pref = _as_str(performance_reference, "performance_reference")
        expected = _as_int(expected_version, "expected_version", 1)
        entry = self._require_entry(pref)
        if entry.current_version != expected:
            raise _Refusal(
                "stale_version",
                f"expected_version {expected} does not match the entry's current_version "
                f"{entry.current_version}; read the entry again.",
                "expected_version",
            ).envelope()
        version = self._current_version(entry)
        if version is None or version.version_state != "draft":
            raise _Refusal(
                "not_a_draft",
                "Only an unpublished draft version can be discarded.",
                "expected_version",
            ).envelope()
        listing_reference = entry.listing_reference
        discarded = version.version
        self.config.listing_versions = [
            row
            for row in self.config.listing_versions
            if not (row.listing_reference == listing_reference and row.version == discarded)
        ]
        remaining = self._versions_for(listing_reference)
        self._log(
            listing_reference,
            pref,
            "draft_discarded",
            discarded,
            f"discarded draft version {discarded}",
        )
        if not remaining:
            del self.config.listing_entries[listing_reference]
            return {
                "performance_reference": pref,
                "listing_reference": listing_reference,
                "discarded_version": discarded,
                "entry_status": "removed",
                "current_version": 0,
                "public_signal": "none",
            }
        last = remaining[-1]
        entry.current_version = last.version
        entry.entry_status = "withdrawn"
        entry.pending_change_notice_id = None
        entry.updated_at = self._now()
        self._refresh_entry(entry)
        payload = self._entry_payload(entry)
        payload["discarded_version"] = discarded
        return payload

    @tool_guarded
    def publish_listing(self, performance_reference: str, expected_version: int) -> dict:
        """Publish the first public version of an entry, or republish a withdrawn entry.

        The open draft must still cite the current schedule evidence, that evidence must
        not cancel the performance, and no change notice may be pending. The draft becomes
        the published version with event status scheduled and the entry becomes live.

        Args:
            performance_reference: Reference of the entry to publish.
            expected_version: The draft version number as just read from get_listing.

        Returns:
            The entry now live with current_version and public_signal, plus the published
            version with its date, time, space, band, on-sale state and published_at.
        """
        pref = _as_str(performance_reference, "performance_reference")
        expected = _as_int(expected_version, "expected_version", 1)
        entry = self._require_entry(pref)
        if entry.current_version != expected:
            raise _Refusal(
                "stale_version",
                f"expected_version {expected} does not match the entry's current_version "
                f"{entry.current_version}; read the entry again.",
                "expected_version",
            ).envelope()
        version = self._current_version(entry)
        if version is None or version.version_state != "draft":
            raise _Refusal(
                "not_a_draft",
                "Only an open draft version can be published as a first publication.",
                "expected_version",
            ).envelope()
        if self._pending_notice(entry) is not None:
            raise _Refusal(
                "pending_change_notice",
                "Resolve the pending move or cancellation notice before publishing this entry.",
                "performance_reference",
            ).envelope()
        if self._publication_version(entry) is not None:
            raise _Refusal(
                "already_published",
                "The entry already carries a published or cancelled version.",
                "performance_reference",
            ).envelope()
        evidence = self._current_evidence(pref)
        if evidence is None:
            raise _Refusal(
                "unknown_performance_reference",
                "No schedule evidence has been recorded for that performance reference.",
                "performance_reference",
            ).envelope()
        if evidence.schedule_status == "cancelled":
            raise _Refusal(
                "cancelled_performance",
                "The current schedule evidence cancels this performance.",
                "performance_reference",
            ).envelope()
        if version.cited_stage_version != evidence.stage_version:
            raise _Refusal(
                "stale_evidence",
                "The draft cites a schedule version that is no longer current; discard it and "
                "open a new draft.",
                "expected_version",
            ).envelope()
        band = self._band(version.price_band_code)
        self._check_band_applies(band, evidence)

        version.version_state = "published"
        version.event_status = "scheduled"
        version.published_at = self._now()
        entry.entry_status = "live"
        entry.updated_at = self._now()
        self._refresh_entry(entry)
        self._log(
            entry.listing_reference,
            pref,
            "published",
            version.version,
            f"publication citing stage version {evidence.stage_version}",
        )
        payload = self._entry_payload(entry)
        payload["version"] = version.model_dump()
        return payload

    # ------------------------------------------------------------------
    # republication lifecycle
    # ------------------------------------------------------------------
    def _live_published(self, pref: str, expected_version: int) -> tuple:
        entry = self._require_entry(pref)
        if entry.entry_status != "live":
            raise _Refusal(
                "entry_not_live",
                "Only a live entry can be republished, corrected or withdrawn.",
                "performance_reference",
            ).envelope()
        if entry.current_version != expected_version:
            raise _Refusal(
                "stale_version",
                f"expected_version {expected_version} does not match the entry's "
                f"current_version {entry.current_version}; read the entry again.",
                "expected_version",
            ).envelope()
        published = self._publication_version(entry)
        if published is None or published.version_state != "published":
            raise _Refusal(
                "no_published_version",
                "The entry carries no current published version.",
                "performance_reference",
            ).envelope()
        return entry, published

    def _disposition_for_publication(
        self, pref: str, evidence: ScheduleEvidence, cancellation: bool
    ) -> BoxOfficeDisposition:
        disposition = self._latest_disposition(pref, evidence.stage_version)
        if disposition is None:
            raise _Refusal(
                "missing_disposition",
                "Record the box office disposition for the current schedule version first.",
                "performance_reference",
            ).envelope()
        if disposition.revised_local_date != evidence.local_date or (
            disposition.revised_local_time != evidence.local_time
        ):
            raise _Refusal(
                "revised_date_mismatch",
                "The disposition's revised date and time do not match the current schedule "
                "evidence.",
                "performance_reference",
            ).envelope()
        if cancellation:
            if disposition.orders_exchanged != 0 or (
                disposition.orders_refunded != disposition.orders_total
            ):
                raise _Refusal(
                    "cancellation_not_refunded",
                    "A cancellation requires a disposition with zero exchanges and refunds "
                    "covering every affected order.",
                    "performance_reference",
                ).envelope()
        elif (
            disposition.orders_exchanged + disposition.orders_refunded
            != disposition.orders_total
        ):
            raise _Refusal(
                "orders_not_dispositioned",
                "The latest box office disposition does not account for every affected order.",
                "performance_reference",
            ).envelope()
        return disposition

    def _append_superseding(
        self,
        entry: ListingEntry,
        published: ListingVersion,
        evidence: ScheduleEvidence,
        notice: ScheduleChangeNotice,
        disposition: BoxOfficeDisposition,
        version_state: str,
        event_status: str,
        on_sale_state: str,
        keep_prior_dates: bool,
    ) -> ListingVersion:
        band = self._band(published.price_band_code)
        number = entry.current_version + 1
        version = ListingVersion(
            listing_reference=entry.listing_reference,
            version=number,
            version_state=version_state,
            public_title=published.public_title,
            production_title=evidence.production_title,
            performance_type=evidence.performance_type,
            space_code=evidence.space_code,
            space_name=evidence.space_name,
            local_date=evidence.local_date,
            local_time=evidence.local_time,
            time_zone=self.config.time_zone,
            price_band_code=band.band_code,
            price_min_usd=band.min_price,
            price_max_usd=band.max_price,
            currency=band.currency,
            on_sale_state=on_sale_state,
            event_status=event_status,
            previous_local_date=published.local_date if keep_prior_dates else None,
            previous_local_time=published.local_time if keep_prior_dates else None,
            change_reason_code=notice.reason_code,
            change_note=notice.change_note,
            cited_stage_version=evidence.stage_version,
            cited_disposition_id=disposition.disposition_id,
            supersedes_version=published.version,
            published_at=self._now(),
        )
        published.version_state = "superseded"
        self.config.listing_versions.append(version)
        notice.state = "consumed"
        notice.consumed_by_listing_version = number
        disposition.consumed_by_listing_version = number
        entry.current_version = number
        entry.pending_change_notice_id = None
        entry.updated_at = self._now()
        return version

    @tool_guarded
    def publish_superseding_version(self, performance_reference: str, expected_version: int) -> dict:
        """Publish the moved performance's new date as a superseding version.

        Requires a pending moved notice and a box office disposition for the current
        schedule version whose exchanges plus refunds equal the affected orders. The new
        version carries event status rescheduled, the prior date and time, the cited
        disposition and the notice's reason; the superseded version stays readable.

        Args:
            performance_reference: Reference of the moved live entry.
            expected_version: The currently published version number as just read.

        Returns:
            The entry with current_version and public_signal, the new rescheduled version,
            and the superseded_version summary with its former date and time.
        """
        pref = _as_str(performance_reference, "performance_reference")
        expected = _as_int(expected_version, "expected_version", 1)
        entry, published = self._live_published(pref, expected)
        notice = self._pending_notice(entry)
        if notice is None or notice.change_type != "moved":
            raise _Refusal(
                "missing_change_notice",
                "A pending moved schedule change is required before publishing a superseding "
                "version.",
                "performance_reference",
            ).envelope()
        evidence = self._current_evidence(pref)
        if evidence is None or evidence.stage_version != notice.to_stage_version:
            raise _Refusal(
                "stale_evidence",
                "The current schedule evidence is not the version the notice was recorded for.",
                "performance_reference",
            ).envelope()
        disposition = self._disposition_for_publication(pref, evidence, False)
        version = self._append_superseding(
            entry,
            published,
            evidence,
            notice,
            disposition,
            "published",
            "rescheduled",
            disposition.on_sale_state,
            True,
        )
        self._refresh_entry(entry)
        self._log(
            entry.listing_reference,
            pref,
            "superseded",
            published.version,
            f"version {published.version} superseded by {version.version}",
        )
        self._log(
            entry.listing_reference,
            pref,
            "published",
            version.version,
            f"rescheduled to {version.local_date} {version.local_time} citing disposition "
            f"{disposition.disposition_id}",
        )
        payload = self._entry_payload(entry)
        payload["version"] = version.model_dump()
        payload["superseded_version"] = {
            "version": published.version,
            "version_state": published.version_state,
            "local_date": published.local_date,
            "local_time": published.local_time,
        }
        return payload

    @tool_guarded
    def publish_cancellation(self, performance_reference: str, expected_version: int) -> dict:
        """Publish a cancelled version so patrons see the cancellation, not a disappearance.

        Requires a pending cancelled notice and a disposition reporting zero exchanges with
        refunds covering every affected order. The new version carries event status
        cancelled and is always off sale; the entry stays live with public_signal cancelled
        so the public listing keeps showing it. Withdrawal can never substitute here.

        Args:
            performance_reference: Reference of the cancelled live entry.
            expected_version: The currently published version number as just read.

        Returns:
            The entry with current_version and public_signal cancelled, the new cancelled
            version, and the superseded_version summary.
        """
        pref = _as_str(performance_reference, "performance_reference")
        expected = _as_int(expected_version, "expected_version", 1)
        entry, published = self._live_published(pref, expected)
        notice = self._pending_notice(entry)
        if notice is None or notice.change_type != "cancelled":
            raise _Refusal(
                "missing_change_notice",
                "A pending cancelled schedule change is required before publishing a "
                "cancellation.",
                "performance_reference",
            ).envelope()
        evidence = self._current_evidence(pref)
        if evidence is None or evidence.stage_version != notice.to_stage_version:
            raise _Refusal(
                "stale_evidence",
                "The current schedule evidence is not the version the notice was recorded for.",
                "performance_reference",
            ).envelope()
        disposition = self._disposition_for_publication(pref, evidence, True)
        version = self._append_superseding(
            entry,
            published,
            evidence,
            notice,
            disposition,
            "cancelled",
            "cancelled",
            "off_sale",
            False,
        )
        self._refresh_entry(entry)
        self._log(
            entry.listing_reference,
            pref,
            "superseded",
            published.version,
            f"version {published.version} superseded by {version.version}",
        )
        self._log(
            entry.listing_reference,
            pref,
            "cancelled",
            version.version,
            f"cancelled citing disposition {disposition.disposition_id} reason "
            f"{notice.reason_code}",
        )
        payload = self._entry_payload(entry)
        payload["version"] = version.model_dump()
        payload["superseded_version"] = {
            "version": published.version,
            "version_state": published.version_state,
            "event_status": published.event_status,
            "local_date": published.local_date,
            "local_time": published.local_time,
        }
        return payload

    @tool_guarded
    def publish_evidence_update(self, performance_reference: str, expected_version: int) -> dict:
        """Republish a live entry from newer schedule evidence without a move.

        For a space, performance type, title or on-sale state change only: the newer
        evidence must keep the published date and time. A changed date or time is a move
        and needs record_schedule_change plus a box office disposition instead. The price
        band and public title carry forward.

        Args:
            performance_reference: Reference of the live entry to republish.
            expected_version: The currently published version number as just read.

        Returns:
            The entry with current_version and public_signal, the new published version
            copied from the evidence, and the superseded_version summary.
        """
        pref = _as_str(performance_reference, "performance_reference")
        expected = _as_int(expected_version, "expected_version", 1)
        entry, published = self._live_published(pref, expected)
        if self._pending_notice(entry) is not None:
            raise _Refusal(
                "pending_change_notice",
                "Resolve the pending move or cancellation notice before republishing from "
                "newer evidence.",
                "performance_reference",
            ).envelope()
        evidence = self._current_evidence(pref)
        if evidence is None:
            raise _Refusal(
                "unknown_performance_reference",
                "No schedule evidence has been recorded for that performance reference.",
                "performance_reference",
            ).envelope()
        if evidence.stage_version <= published.cited_stage_version:
            raise _Refusal(
                "evidence_not_newer",
                "The current schedule evidence is already the version this listing cites.",
                "performance_reference",
            ).envelope()
        if evidence.schedule_status != "scheduled":
            raise _Refusal(
                "change_requires_notice",
                "The newer evidence carries a moved or cancelled status; record the schedule "
                "change and its box office disposition first.",
                "performance_reference",
            ).envelope()
        if (evidence.local_date, evidence.local_time) != (
            published.local_date,
            published.local_time,
        ):
            raise _Refusal(
                "date_change_requires_move",
                "The newer evidence changes the date or time; record a moved schedule change "
                "and its box office disposition first.",
                "performance_reference",
            ).envelope()
        number = entry.current_version + 1
        version = ListingVersion(
            listing_reference=entry.listing_reference,
            version=number,
            version_state="published",
            public_title=published.public_title,
            production_title=evidence.production_title,
            performance_type=evidence.performance_type,
            space_code=evidence.space_code,
            space_name=evidence.space_name,
            local_date=evidence.local_date,
            local_time=evidence.local_time,
            time_zone=self.config.time_zone,
            price_band_code=published.price_band_code,
            price_min_usd=published.price_min_usd,
            price_max_usd=published.price_max_usd,
            currency=published.currency,
            on_sale_state=evidence.on_sale_state,
            event_status="scheduled",
            previous_local_date=None,
            previous_local_time=None,
            change_reason_code=None,
            change_note=None,
            cited_stage_version=evidence.stage_version,
            cited_disposition_id=None,
            supersedes_version=published.version,
            published_at=self._now(),
        )
        published.version_state = "superseded"
        self.config.listing_versions.append(version)
        entry.current_version = number
        entry.updated_at = self._now()
        self._refresh_entry(entry)
        self._log(
            entry.listing_reference,
            pref,
            "superseded",
            published.version,
            f"version {published.version} superseded by {version.version}",
        )
        self._log(
            entry.listing_reference,
            pref,
            "published",
            number,
            f"evidence update citing stage version {evidence.stage_version}",
        )
        payload = self._entry_payload(entry)
        payload["version"] = version.model_dump()
        payload["superseded_version"] = {
            "version": published.version,
            "version_state": published.version_state,
            "on_sale_state": published.on_sale_state,
            "local_date": published.local_date,
            "local_time": published.local_time,
        }
        return payload

    @tool_guarded
    def correct_listing(
        self,
        performance_reference: str,
        expected_version: int,
        reason_code: str,
        price_band_code: Optional[str] = None,
        public_title: Optional[str] = None,
    ) -> dict:
        """Correct a live listing's price band or public title with a stated reason.

        A new version supersedes the published one and the old version stays readable.
        Date, time, space, performance type and on-sale state cannot be corrected here;
        they arrive from new schedule evidence.

        Args:
            performance_reference: Reference of the live entry to correct.
            expected_version: The currently published version number as just read.
            reason_code: price_band_correction or title_correction.
            price_band_code: Corrected active band code; omit to keep the current band.
            public_title: Corrected patron-facing title; omit to keep the current title.

        Returns:
            The entry with current_version, the corrected published version, and the
            superseded_version summary showing the replaced band and title.
        """
        pref = _as_str(performance_reference, "performance_reference")
        expected = _as_int(expected_version, "expected_version", 1)
        reason = _choice(reason_code, "reason_code", CORRECTION_REASON_CODES)
        if price_band_code is None and public_title is None:
            raise _Refusal(
                "nothing_to_correct",
                "Supply price_band_code or public_title to correct the listing.",
                "price_band_code",
            ).envelope()
        entry, published = self._live_published(pref, expected)
        if self._pending_notice(entry) is not None:
            raise _Refusal(
                "pending_change_notice",
                "Resolve the pending move or cancellation notice by publishing it before "
                "correcting this listing.",
                "performance_reference",
            ).envelope()
        evidence = self._current_evidence(pref)
        if evidence is None:
            raise _Refusal(
                "unknown_performance_reference",
                "No schedule evidence has been recorded for that performance reference.",
                "performance_reference",
            ).envelope()
        if published.cited_stage_version != evidence.stage_version:
            raise _Refusal(
                "stale_evidence",
                "The published version cites older schedule evidence; republish it with "
                "publish_evidence_update before correcting the listing.",
                "performance_reference",
            ).envelope()
        new_band = None
        if price_band_code is not None:
            new_band = self._band(_as_str(price_band_code, "price_band_code"))
            self._check_band_applies(new_band, evidence)
        new_title = None if public_title is None else _as_str(public_title, "public_title")
        number = entry.current_version + 1
        band_code = new_band.band_code if new_band is not None else published.price_band_code
        version = ListingVersion(
            listing_reference=entry.listing_reference,
            version=number,
            version_state="published",
            public_title=new_title if new_title is not None else published.public_title,
            production_title=published.production_title,
            performance_type=published.performance_type,
            space_code=published.space_code,
            space_name=published.space_name,
            local_date=published.local_date,
            local_time=published.local_time,
            time_zone=published.time_zone,
            price_band_code=band_code,
            price_min_usd=(new_band.min_price if new_band is not None else published.price_min_usd),
            price_max_usd=(new_band.max_price if new_band is not None else published.price_max_usd),
            currency=(new_band.currency if new_band is not None else published.currency),
            on_sale_state=published.on_sale_state,
            event_status=published.event_status,
            previous_local_date=None,
            previous_local_time=None,
            change_reason_code=reason,
            change_note=None,
            cited_stage_version=published.cited_stage_version,
            cited_disposition_id=None,
            supersedes_version=published.version,
            published_at=self._now(),
        )
        published.version_state = "superseded"
        self.config.listing_versions.append(version)
        entry.current_version = number
        entry.updated_at = self._now()
        self._refresh_entry(entry)
        self._log(
            entry.listing_reference,
            pref,
            "corrected",
            number,
            f"correction {reason} superseding version {published.version}",
        )
        payload = self._entry_payload(entry)
        payload["version"] = version.model_dump()
        payload["superseded_version"] = {
            "version": published.version,
            "version_state": published.version_state,
            "public_title": published.public_title,
            "price_band_code": published.price_band_code,
        }
        return payload

    @tool_guarded
    def withdraw_listing(
        self, performance_reference: str, expected_version: int, reason_code: str
    ) -> dict:
        """Withdraw an entry published in error, keeping its version chain readable.

        The new withdrawn version takes the entry off the public listing while
        list_listing_versions and get_listing_version keep the chain inspectable, and the
        entry may later be reopened on the same listing reference. Withdrawal is refused
        while a move or cancellation notice is pending and never substitutes for
        publishing a cancellation.

        Args:
            performance_reference: Reference of the live entry to withdraw.
            expected_version: The currently published version number as just read.
            reason_code: wrong_performance_reference, duplicate_entry or
                premature_publication.

        Returns:
            The entry now withdrawn with public_signal none, plus the new withdrawn version
            carrying the previous published fields and off-sale state.
        """
        pref = _as_str(performance_reference, "performance_reference")
        expected = _as_int(expected_version, "expected_version", 1)
        reason = _choice(reason_code, "reason_code", WITHDRAWAL_REASON_CODES)
        entry, published = self._live_published(pref, expected)
        if self._pending_notice(entry) is not None:
            raise _Refusal(
                "pending_change_notice",
                "A moved or cancelled performance must be published through its own path, not "
                "withdrawn.",
                "performance_reference",
            ).envelope()
        number = entry.current_version + 1
        version = ListingVersion(
            listing_reference=entry.listing_reference,
            version=number,
            version_state="withdrawn",
            public_title=published.public_title,
            production_title=published.production_title,
            performance_type=published.performance_type,
            space_code=published.space_code,
            space_name=published.space_name,
            local_date=published.local_date,
            local_time=published.local_time,
            time_zone=published.time_zone,
            price_band_code=published.price_band_code,
            price_min_usd=published.price_min_usd,
            price_max_usd=published.price_max_usd,
            currency=published.currency,
            on_sale_state="off_sale",
            event_status=published.event_status,
            previous_local_date=None,
            previous_local_time=None,
            change_reason_code=reason,
            change_note=None,
            cited_stage_version=published.cited_stage_version,
            cited_disposition_id=None,
            supersedes_version=published.version,
            published_at=self._now(),
        )
        published.version_state = "superseded"
        self.config.listing_versions.append(version)
        entry.current_version = number
        entry.entry_status = "withdrawn"
        entry.pending_change_notice_id = None
        entry.updated_at = self._now()
        self._refresh_entry(entry)
        self._log(
            entry.listing_reference,
            pref,
            "withdrawn",
            number,
            f"withdrawal {reason} superseding version {published.version}",
        )
        payload = self._entry_payload(entry)
        payload["version"] = version.model_dump()
        return payload

    # __TOOLS_END__


TOOL_CLASS = Playbill
