"""ViewingDesk - Kestrel Property Management's viewing coordinator console (Madison, WI)."""

from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

TIMEZONE = "America/Chicago"
SLOT_DURATION_MINUTES = 30
DESK_OPENS = "08:30"
DESK_CLOSES = "17:30"
WEEKDAYS = ["mon", "tue", "wed", "thu", "fri"]

SLOT_STATUSES = ["open", "booked", "closed", "withdrawn"]
OUTCOME_CODES = ["attended", "no_show", "cancelled", "declined"]
CANCELLATION_REASON_CODES = [
    "household_withdrew",
    "listing_withdrawn",
    "listing_terms_changed",
    "schedule_conflict",
    "access_unavailable",
    "duplicate_request",
]
DECLINE_REASON_CODES = [
    "no_matching_slot",
    "listing_not_available",
    "access_restricted",
    "duplicate_request",
]
RESCHEDULE_REASON_CODES = [
    "requester_unavailable",
    "listing_terms_changed",
    "access_unavailable",
    "coordinator_conflict",
]
SLOT_WITHDRAWAL_REASON_CODES = [
    "slot_no_longer_offered",
    "unit_unavailable",
    "access_unavailable",
    "coordinator_unavailable",
]
ACTOR_ROLES = ["household", "adviser", "coordinator"]
CITATION_STATUSES = ["current", "superseded", "withdrawn"]
VIEWING_STATUSES = ["requested", "booked", "declined", "cancelled", "completed"]

_ID_SPECS = {
    "citation": ("LC-2026-", "citation_seq"),
    "slot": ("VS-2026-", "slot_seq"),
    "viewing": ("VW-2026-", "viewing_seq"),
    "outcome": ("VO-2026-", "outcome_seq"),
}


# ---------------------------------------------------------------------------
# local-time helpers (America/Chicago, US DST rules; July-August 2026 is CDT)
# ---------------------------------------------------------------------------
def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _chi_offset_hours(d: date) -> int:
    if _nth_sunday(d.year, 3, 2) <= d < _nth_sunday(d.year, 11, 1):
        return -5
    return -6


def _local_utc(d: date, hour: int, minute: int) -> datetime:
    off = _chi_offset_hours(d)
    return datetime(
        d.year, d.month, d.day, hour, minute, tzinfo=timezone(timedelta(hours=off))
    ).astimezone(timezone.utc)


def _to_local(dt: datetime) -> datetime:
    return dt.astimezone(timezone(timedelta(hours=_chi_offset_hours(dt.date()))))


def _fmt_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _parse_ymd(text: object) -> Optional[date]:
    if not isinstance(text, str) or len(text) != 10 or text[4] != "-" or text[7] != "-":
        return None
    try:
        d = date(int(text[0:4]), int(text[5:7]), int(text[8:10]))
    except ValueError:
        return None
    return d if d.isoformat() == text else None


def _parse_hhmm(text: object) -> Optional[Tuple[int, int]]:
    if not isinstance(text, str) or len(text) != 5 or text[2] != ":":
        return None
    if not (text[0:2].isdigit() and text[3:5].isdigit()):
        return None
    h, m = int(text[0:2]), int(text[3:5])
    if h > 23 or m > 59:
        return None
    if f"{h:02d}:{m:02d}" != text:
        return None
    return (h, m)


def _parse_local_minute(text: object) -> Optional[datetime]:
    if not isinstance(text, str) or len(text) != 16 or text[10] != "T":
        return None
    d = _parse_ymd(text[:10])
    hm = _parse_hhmm(text[11:])
    if d is None or hm is None:
        return None
    return _local_utc(d, hm[0], hm[1])


def _parse_instant(text: object) -> Optional[datetime]:
    if not isinstance(text, str) or not text:
        return None
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------
class StandingReport(BaseModel):
    citation_status: Literal["current", "superseded", "withdrawn"] = Field(
        description="Standing the listing agent reported for the cited version."
    )
    note: Optional[str] = Field(default=None, description="Short note that came with the report.")
    reported_at: str = Field(description="Timestamp the standing was recorded.")


class ListingCitation(BaseModel):
    citation_reference: str = Field(description="Identity minted here, e.g. LC-2026-0001.")
    listing_reference: str = Field(description="Opaque listing reference owned by the listing agent.")
    version_number: int = Field(ge=1, description="Published listing version, positive integer.")
    property_name: str = Field(description="Published building name.")
    unit_code: str = Field(description="Published unit label.")
    neighborhood_name: str = Field(description="Neighborhood spelled exactly as the listing agent spells it.")
    available_date: str = Field(description="Available date YYYY-MM-DD as published.")
    citation_status: Literal["current", "superseded", "withdrawn"] = Field(
        description="Latest reported standing of the cited version."
    )
    reported_at: str = Field(description="Timestamp of the most recent standing report.")
    standing_reports: List[StandingReport] = Field(description="Append-only standing history, oldest first.")
    created_at: str = Field(description="Timestamp the citation was recorded on this desk.")


class ViewingSlot(BaseModel):
    slot_reference: str = Field(description="Slot identity minted here, e.g. VS-2026-0001.")
    listing_reference: str = Field(description="Listing the slot belongs to.")
    listing_version_number: int = Field(ge=1, description="Listing version the slot is pinned to.")
    slot_date_local: str = Field(description="Local America/Chicago date, YYYY-MM-DD.")
    start_time_local: str = Field(description="Local 24-hour start HH:MM.")
    end_time_local: str = Field(description="Local 24-hour end HH:MM.")
    duration_minutes: int = Field(default=30, ge=1, description="Slot length in whole minutes.")
    timezone: str = Field(default=TIMEZONE, description="Always America/Chicago.")
    starts_at_utc: str = Field(description="Derived UTC instant of the local start.")
    ends_at_utc: str = Field(description="Derived UTC instant of the local end.")
    slot_status: Literal["open", "booked", "closed", "withdrawn"] = Field(description="Bookability of the window.")
    access_note: str = Field(description="Building or lockbox instruction for the window.")
    viewing_reference: Optional[str] = Field(default=None, description="Viewing occupying the slot, or null.")
    withdrawal_reason_code: Optional[
        Literal["slot_no_longer_offered", "unit_unavailable", "access_unavailable", "coordinator_unavailable"]
    ] = Field(default=None, description="Coded reason when the slot was withdrawn.")
    withdrawn_at: Optional[str] = Field(default=None, description="Timestamp the slot was withdrawn.")
    created_at: str = Field(description="Timestamp the slot was published.")


class PreferredWindow(BaseModel):
    start_local: str = Field(description="Requested local start, YYYY-MM-DDTHH:MM.")
    end_local: str = Field(description="Requested local end, YYYY-MM-DDTHH:MM.")


class Cancellation(BaseModel):
    cancelled_by: Literal["household", "adviser", "coordinator"] = Field(description="Who cancelled.")
    cancellation_reason_code: str = Field(description="Coded cancellation reason.")
    note: Optional[str] = Field(default=None, description="Short note retained with the cancellation.")
    cancelled_at: str = Field(description="Timestamp of the cancellation.")


class Decline(BaseModel):
    decline_reason_code: str = Field(description="Coded decline reason.")
    note: Optional[str] = Field(default=None, description="Short note retained with the decline.")
    declined_at: str = Field(description="Timestamp of the decline.")


class ViewingVersion(BaseModel):
    viewing_reference: str = Field(description="The viewing this snapshot belongs to.")
    viewing_version_number: int = Field(ge=1, description="Version number this snapshot records.")
    slot_reference: Optional[str] = Field(default=None, description="Slot named by this version, or null.")
    slot_date_local: Optional[str] = Field(default=None, description="Local slot date snapshot.")
    start_time_local: Optional[str] = Field(default=None, description="Local start snapshot.")
    end_time_local: Optional[str] = Field(default=None, description="Local end snapshot.")
    starts_at_utc: Optional[str] = Field(default=None, description="UTC start instant snapshot.")
    ends_at_utc: Optional[str] = Field(default=None, description="UTC end instant snapshot.")
    change_reason_code: Optional[str] = Field(default=None, description="Reschedule reason that produced this version.")
    recorded_at: str = Field(description="Timestamp the version was created or its slot snapshot written.")


class ViewingOutcome(BaseModel):
    outcome_reference: str = Field(description="Outcome identity minted here, e.g. VO-2026-0001.")
    viewing_reference: str = Field(description="The viewing this outcome belongs to.")
    outcome_code: Literal["attended", "no_show"] = Field(description="Attendance evidence.")
    note: Optional[str] = Field(default=None, description="Short note supplied with the record.")
    recorded_at: str = Field(description="Timestamp the outcome was recorded.")
    supersedes_outcome_reference: Optional[str] = Field(default=None, description="Outcome this record replaces.")
    is_current: bool = Field(description="True only for the latest outcome of the viewing.")


class Viewing(BaseModel):
    viewing_reference: str = Field(description="Stable viewing identity minted here, e.g. VW-2026-0001.")
    viewing_version_number: int = Field(ge=1, description="Starts at 1 and increases on each reschedule.")
    viewing_status: Literal["requested", "booked", "declined", "cancelled", "completed"] = Field(
        description="Current appointment state."
    )
    listing_reference: str = Field(description="Listing cited at request; never changed afterwards.")
    listing_version_number: int = Field(ge=1, description="Listing version cited at request; never changed.")
    property_name: str = Field(description="Building name copied from the citation.")
    unit_code: str = Field(description="Unit label copied from the citation.")
    neighborhood_name: str = Field(description="Neighborhood copied from the citation, verbatim.")
    requester_role: Literal["household", "adviser", "coordinator"] = Field(description="Who relayed the request.")
    client_reference: Optional[str] = Field(default=None, description="Opaque adviser client-file reference.")
    contact_name: str = Field(description="Name the coordinator may use for access coordination.")
    contact_channel: Optional[str] = Field(default=None, description="Phone or email for access coordination.")
    attendee_count: int = Field(default=1, ge=1, description="Number of people attending.")
    preferred_window: PreferredWindow = Field(description="Window the requester asked for.")
    cancellation: Optional[Cancellation] = Field(default=None, description="Cancellation sub-record, retained.")
    decline: Optional[Decline] = Field(default=None, description="Decline sub-record.")
    review_reason_code: Optional[Literal["listing_superseded", "listing_withdrawn"]] = Field(
        default=None, description="Set when the cited version lost current standing while live."
    )
    created_at: str = Field(description="Timestamp the request was recorded.")
    updated_at: str = Field(description="Timestamp of the latest change to the viewing.")


# ---------------------------------------------------------------------------
# opening fixtures
# ---------------------------------------------------------------------------
OPENING_NOW = "2026-07-20T14:00:00+00:00"


def _seed_citations() -> Dict[str, ListingCitation]:
    rows = [
        ListingCitation(
            citation_reference="LC-2026-0001",
            listing_reference="L-2026-0142",
            version_number=1,
            property_name="Marquette Lofts",
            unit_code="4C",
            neighborhood_name="Marquette",
            available_date="2026-08-15",
            citation_status="current",
            reported_at=OPENING_NOW,
            standing_reports=[
                StandingReport(
                    citation_status="current",
                    note="read from the published listing",
                    reported_at=OPENING_NOW,
                )
            ],
            created_at=OPENING_NOW,
        ),
        ListingCitation(
            citation_reference="LC-2026-0002",
            listing_reference="L-2026-0149",
            version_number=1,
            property_name="Wingra Terrace",
            unit_code="2A",
            neighborhood_name="Wingra",
            available_date="2026-08-01",
            citation_status="current",
            reported_at=OPENING_NOW,
            standing_reports=[
                StandingReport(
                    citation_status="current",
                    note="read from the published listing",
                    reported_at=OPENING_NOW,
                )
            ],
            created_at=OPENING_NOW,
        ),
    ]
    return {row.citation_reference: row for row in rows}


def _seed_slots() -> Dict[str, ViewingSlot]:
    rows = [
        ("VS-2026-0001", "L-2026-0142", 1, "2026-07-23", "10:00", "Meet at the lobby buzzer, unit 4C."),
        ("VS-2026-0002", "L-2026-0149", 1, "2026-07-22", "14:00", "Lockbox 2214 at the Wingra Terrace entry."),
        ("VS-2026-0003", "L-2026-0142", 1, "2026-07-24", "11:00", "Meet at the lobby buzzer, unit 4C."),
        ("VS-2026-0004", "L-2026-0149", 1, "2026-07-21", "13:00", "Lockbox 2214 at the Wingra Terrace entry."),
    ]
    out: Dict[str, ViewingSlot] = {}
    for ref, listing, version, day, start, note in rows:
        d = _parse_ymd(day)
        hm = _parse_hhmm(start)
        start_utc = _local_utc(d, hm[0], hm[1])
        end_utc = start_utc + timedelta(minutes=SLOT_DURATION_MINUTES)
        out[ref] = ViewingSlot(
            slot_reference=ref,
            listing_reference=listing,
            listing_version_number=version,
            slot_date_local=day,
            start_time_local=start,
            end_time_local=_to_local(end_utc).strftime("%H:%M"),
            duration_minutes=SLOT_DURATION_MINUTES,
            timezone=TIMEZONE,
            starts_at_utc=_fmt_utc(start_utc),
            ends_at_utc=_fmt_utc(end_utc),
            slot_status="open",
            access_note=note,
            viewing_reference=None,
            withdrawal_reason_code=None,
            withdrawn_at=None,
            created_at=OPENING_NOW,
        )
    return out


class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_NOW, description="Desk clock, ISO-8601 instant.")
    citation_seq: int = Field(default=2, ge=0, description="Last issued listing-citation number.")
    slot_seq: int = Field(default=4, ge=0, description="Last issued viewing-slot number.")
    viewing_seq: int = Field(default=0, ge=0, description="Last issued viewing number.")
    outcome_seq: int = Field(default=0, ge=0, description="Last issued viewing-outcome number.")
    citations: Dict[str, ListingCitation] = Field(
        default_factory=_seed_citations, description="Cited listing versions, keyed by citation_reference."
    )
    slots: Dict[str, ViewingSlot] = Field(
        default_factory=_seed_slots, description="Viewing-slot inventory, keyed by slot_reference."
    )
    viewings: Dict[str, Viewing] = Field(
        default_factory=dict, description="Viewing appointments, keyed by viewing_reference."
    )
    viewing_versions: Dict[str, List[ViewingVersion]] = Field(
        default_factory=dict, description="Append-only version snapshots per viewing_reference."
    )
    outcomes: Dict[str, ViewingOutcome] = Field(
        default_factory=dict, description="Append-only viewing outcomes, keyed by outcome_reference."
    )


AUTHORING_POLICY = {
    "seed": ["/citations", "/slots", "/viewings", "/viewing_versions", "/outcomes"],
    "advance": [],
    "protected": [
        "/citations/*/citation_reference",
        "/citations/*/listing_reference",
        "/citations/*/version_number",
        "/slots/*/slot_reference",
        "/viewings/*/viewing_reference",
        "/viewings/*/listing_reference",
        "/viewings/*/listing_version_number",
        "/outcomes/*/outcome_reference",
        "/outcomes/*/viewing_reference",
    ],
    "collections": {
        "/citations": {"key": "citation_reference", "counter": "/citation_seq", "counter_prefix": "LC-2026-", "counter_offset": 0},
        "/slots": {"key": "slot_reference", "counter": "/slot_seq", "counter_prefix": "VS-2026-", "counter_offset": 0},
        "/viewings": {"key": "viewing_reference", "counter": "/viewing_seq", "counter_prefix": "VW-2026-", "counter_offset": 0},
        "/outcomes": {"key": "outcome_reference", "counter": "/outcome_seq", "counter_prefix": "VO-2026-", "counter_offset": 0},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of the ViewingDesk state."""
    try:
        state = MainModel(**after)
    except Exception as exc:  # noqa: BLE001 - surfaced as a ValueError to the host
        raise ValueError(f"authored state does not validate: {exc}")

    for key, citation in state.citations.items():
        if key != citation.citation_reference:
            raise ValueError(
                f"citation {key}: stored under key {key} but citation_reference is "
                f"{citation.citation_reference}; store each row under its citation_reference"
            )
        if not citation.standing_reports:
            raise ValueError(f"citation {key}: standing_reports is empty; at least one report is required")
        last = citation.standing_reports[-1]
        if last.citation_status != citation.citation_status or last.reported_at != citation.reported_at:
            raise ValueError(
                f"citation {key}: citation_status {citation.citation_status} / reported_at "
                f"{citation.reported_at} must equal the latest standing report "
                f"({last.citation_status} / {last.reported_at})"
            )
        if _parse_ymd(citation.available_date) is None:
            raise ValueError(f"citation {key}: available_date {citation.available_date!r} must be YYYY-MM-DD")

    citations_by_lv = {(c.listing_reference, c.version_number): c for c in state.citations.values()}
    for key, slot in state.slots.items():
        if key != slot.slot_reference:
            raise ValueError(
                f"slot {key}: stored under key {key} but slot_reference is {slot.slot_reference}"
            )
        if (slot.listing_reference, slot.listing_version_number) not in citations_by_lv:
            raise ValueError(
                f"slot {key}: no citation for listing {slot.listing_reference} version "
                f"{slot.listing_version_number}; record the citation first"
            )
        if slot.slot_status == "booked":
            if not slot.viewing_reference:
                raise ValueError(f"slot {key}: slot_status booked requires a viewing_reference, got null")
            occupied = state.viewings.get(slot.viewing_reference)
            if occupied is None:
                raise ValueError(
                    f"slot {key}: viewing_reference {slot.viewing_reference} does not exist; "
                    "accepted values are existing viewing references"
                )
            if (
                occupied.listing_reference != slot.listing_reference
                or occupied.listing_version_number != slot.listing_version_number
            ):
                raise ValueError(
                    f"slot {key}: pinned to {slot.listing_reference} version "
                    f"{slot.listing_version_number} but viewing {slot.viewing_reference} cites "
                    f"{occupied.listing_reference} version {occupied.listing_version_number}"
                )
        elif slot.viewing_reference is not None:
            raise ValueError(
                f"slot {key}: viewing_reference must be null unless slot_status is booked; "
                f"accepted value for {slot.slot_status} is null"
            )
        if slot.slot_status == "withdrawn" and not (slot.withdrawal_reason_code and slot.withdrawn_at):
            raise ValueError(
                f"slot {key}: withdrawn slots need withdrawal_reason_code and withdrawn_at; both are null"
            )

    for key, viewing in state.viewings.items():
        if key != viewing.viewing_reference:
            raise ValueError(
                f"viewing {key}: stored under key {key} but viewing_reference is {viewing.viewing_reference}"
            )
        if (viewing.listing_reference, viewing.listing_version_number) not in citations_by_lv:
            raise ValueError(
                f"viewing {key}: no citation for listing {viewing.listing_reference} version "
                f"{viewing.listing_version_number}"
            )
        versions = state.viewing_versions.get(key, [])
        if not versions:
            raise ValueError(f"viewing {key}: version history is empty; version 1 must exist")
        if versions[-1].viewing_version_number != viewing.viewing_version_number:
            raise ValueError(
                f"viewing {key}: viewing_version_number {viewing.viewing_version_number} but the latest "
                f"version snapshot is {versions[-1].viewing_version_number}"
            )
        occupied = [s for s in state.slots.values() if s.viewing_reference == key]
        if viewing.viewing_status == "booked":
            if len(occupied) != 1:
                raise ValueError(
                    f"viewing {key}: a booked viewing must occupy exactly one slot; found {len(occupied)}"
                )
            if versions[-1].slot_reference != occupied[0].slot_reference:
                raise ValueError(
                    f"viewing {key}: version {viewing.viewing_version_number} names slot "
                    f"{versions[-1].slot_reference} but the occupied slot is {occupied[0].slot_reference}"
                )
        elif viewing.viewing_status in ("requested", "declined") and occupied:
            raise ValueError(
                f"viewing {key}: status {viewing.viewing_status} must not occupy a slot; "
                f"slot {occupied[0].slot_reference} still names it"
            )
        if viewing.viewing_status == "cancelled" and viewing.cancellation is None:
            raise ValueError(f"viewing {key}: cancelled viewings require a cancellation record, got null")
        if viewing.viewing_status == "declined" and viewing.decline is None:
            raise ValueError(f"viewing {key}: declined viewings require a decline record, got null")
        if viewing.cancellation is not None and viewing.viewing_status != "cancelled":
            raise ValueError(
                f"viewing {key}: a cancellation record is only valid with viewing_status cancelled, "
                f"got {viewing.viewing_status}"
            )
        if viewing.decline is not None and viewing.viewing_status != "declined":
            raise ValueError(
                f"viewing {key}: a decline record is only valid with viewing_status declined, "
                f"got {viewing.viewing_status}"
            )
        if viewing.viewing_status == "completed":
            current = [
                o for o in state.outcomes.values() if o.viewing_reference == key and o.is_current
            ]
            if len(current) != 1:
                raise ValueError(
                    f"viewing {key}: completed viewings need exactly one current outcome; found {len(current)}"
                )

    for key, outcome in state.outcomes.items():
        if key != outcome.outcome_reference:
            raise ValueError(
                f"outcome {key}: stored under key {key} but outcome_reference is {outcome.outcome_reference}"
            )
        if outcome.viewing_reference not in state.viewings:
            raise ValueError(
                f"outcome {key}: viewing_reference {outcome.viewing_reference} does not exist"
            )

    if not before:
        return
    previous = MainModel(**before)
    for key, old in previous.citations.items():
        new = state.citations.get(key)
        if new is None:
            raise ValueError(f"citation {key}: citations are never deleted; restore the row")
        if (new.listing_reference, new.version_number) != (old.listing_reference, old.version_number):
            raise ValueError(
                f"citation {key}: listing_reference/version_number are immutable; "
                f"accepted values are {old.listing_reference} / {old.version_number}"
            )
        old_reports = [r.model_dump() for r in old.standing_reports]
        new_reports = [r.model_dump() for r in new.standing_reports[: len(old.standing_reports)]]
        if old_reports != new_reports:
            raise ValueError(
                f"citation {key}: standing_reports is append-only; earlier entries cannot be rewritten"
            )
    for key, old in previous.slots.items():
        if key not in state.slots:
            raise ValueError(f"slot {key}: slots stay readable; restore the row instead of deleting it")
    for key, old in previous.viewings.items():
        if key not in state.viewings:
            raise ValueError(f"viewing {key}: viewings stay readable; restore the row instead of deleting it")
        old_versions = previous.viewing_versions.get(key, [])
        new_versions = state.viewing_versions.get(key, [])
        if len(new_versions) < len(old_versions):
            raise ValueError(f"viewing {key}: version history is append-only; {len(old_versions)} existed before")
        for old_v, new_v in zip(old_versions, new_versions):
            if old_v.viewing_version_number != new_v.viewing_version_number:
                raise ValueError(
                    f"viewing {key}: version {old_v.viewing_version_number} was replaced by version "
                    f"{new_v.viewing_version_number}; earlier versions cannot be rewritten"
                )
            if old_v.slot_reference is None and new_v.slot_reference is not None:
                continue
            if old_v.model_dump() != new_v.model_dump():
                raise ValueError(
                    f"viewing {key}: version {old_v.viewing_version_number} snapshot changed; "
                    "earlier versions are immutable"
                )
    for key, old in previous.outcomes.items():
        new = state.outcomes.get(key)
        if new is None:
            raise ValueError(f"outcome {key}: outcomes are append-only; restore the row")
        if (
            new.outcome_code,
            new.note,
            new.recorded_at,
            new.supersedes_outcome_reference,
        ) != (old.outcome_code, old.note, old.recorded_at, old.supersedes_outcome_reference):
            raise ValueError(f"outcome {key}: outcome records are immutable; append a replacement instead")


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class ViewingDesk:
    """Kestrel Property Management's viewing coordinator console."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internals ---------------------------------------------------------
    @staticmethod
    def _err(code: str, message: str, field: Optional[str] = None) -> dict:
        error = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"error": error}

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _now_iso(self) -> str:
        return self.config.current_time

    def _taken_ids(self, kind: str) -> set:
        if kind == "citation":
            return set(self.config.citations.keys())
        if kind == "slot":
            return set(self.config.slots.keys())
        if kind == "viewing":
            return set(self.config.viewings.keys())
        taken = set(self.config.outcomes.keys())
        for versions in self.config.viewing_versions.values():
            for row in versions:
                if row.slot_reference:
                    taken.add(row.slot_reference)
        return taken

    def _alloc(self, kind: str) -> str:
        prefix, seq_attr = _ID_SPECS[kind]
        seq = getattr(self.config, seq_attr)
        taken = self._taken_ids(kind)
        while True:
            seq += 1
            ref = f"{prefix}{seq:04d}"
            if ref not in taken:
                setattr(self.config, seq_attr, seq)
                return ref

    def _find_citation(self, listing_reference: str, version_number: int) -> Optional[ListingCitation]:
        for citation in self.config.citations.values():
            if citation.listing_reference == listing_reference and citation.version_number == version_number:
                return citation
        return None

    def _citation_dict(self, citation: ListingCitation) -> dict:
        return {
            "citation_reference": citation.citation_reference,
            "listing_reference": citation.listing_reference,
            "version_number": citation.version_number,
            "property_name": citation.property_name,
            "unit_code": citation.unit_code,
            "neighborhood_name": citation.neighborhood_name,
            "available_date": citation.available_date,
            "citation_status": citation.citation_status,
            "reported_at": citation.reported_at,
            "standing_reports": [
                {
                    "citation_status": report.citation_status,
                    "note": report.note,
                    "reported_at": report.reported_at,
                }
                for report in citation.standing_reports
            ],
            "created_at": citation.created_at,
        }

    def _citation_row(self, citation: ListingCitation) -> dict:
        row = self._citation_dict(citation)
        row.pop("standing_reports", None)
        return row

    def _slot_dict(self, slot: ViewingSlot) -> dict:
        return {
            "slot_reference": slot.slot_reference,
            "listing_reference": slot.listing_reference,
            "listing_version_number": slot.listing_version_number,
            "slot_date_local": slot.slot_date_local,
            "start_time_local": slot.start_time_local,
            "end_time_local": slot.end_time_local,
            "duration_minutes": slot.duration_minutes,
            "timezone": slot.timezone,
            "starts_at_utc": slot.starts_at_utc,
            "ends_at_utc": slot.ends_at_utc,
            "slot_status": slot.slot_status,
            "access_note": slot.access_note,
            "viewing_reference": slot.viewing_reference,
            "withdrawal_reason_code": slot.withdrawal_reason_code,
            "withdrawn_at": slot.withdrawn_at,
            "created_at": slot.created_at,
        }

    def _slot_summary(self, slot: ViewingSlot) -> dict:
        return {
            "slot_reference": slot.slot_reference,
            "slot_date_local": slot.slot_date_local,
            "start_time_local": slot.start_time_local,
            "end_time_local": slot.end_time_local,
            "starts_at_utc": slot.starts_at_utc,
            "ends_at_utc": slot.ends_at_utc,
            "slot_status": slot.slot_status,
            "access_note": slot.access_note,
        }

    def _versions_of(self, viewing_reference: str) -> List[ViewingVersion]:
        return self.config.viewing_versions.get(viewing_reference, [])

    def _current_slot(self, viewing: Viewing) -> Optional[ViewingSlot]:
        versions = self._versions_of(viewing.viewing_reference)
        if not versions or not versions[-1].slot_reference:
            return None
        return self.config.slots.get(versions[-1].slot_reference)

    def _outcome_history(self, viewing_reference: str) -> List[ViewingOutcome]:
        rows = [o for o in self.config.outcomes.values() if o.viewing_reference == viewing_reference]
        rows.sort(key=lambda o: (o.recorded_at, o.outcome_reference))
        return rows

    def _current_outcome(self, viewing_reference: str) -> Optional[ViewingOutcome]:
        for outcome in self._outcome_history(viewing_reference):
            if outcome.is_current:
                return outcome
        return None

    @staticmethod
    def _outcome_dict(outcome: ViewingOutcome) -> dict:
        return {
            "outcome_reference": outcome.outcome_reference,
            "outcome_code": outcome.outcome_code,
            "note": outcome.note,
            "recorded_at": outcome.recorded_at,
            "supersedes_outcome_reference": outcome.supersedes_outcome_reference,
            "is_current": outcome.is_current,
        }

    @staticmethod
    def _version_dict(row: ViewingVersion) -> dict:
        return {
            "viewing_version_number": row.viewing_version_number,
            "slot_reference": row.slot_reference,
            "slot_date_local": row.slot_date_local,
            "start_time_local": row.start_time_local,
            "end_time_local": row.end_time_local,
            "starts_at_utc": row.starts_at_utc,
            "ends_at_utc": row.ends_at_utc,
            "change_reason_code": row.change_reason_code,
            "recorded_at": row.recorded_at,
        }

    def _viewing_dict(self, viewing: Viewing, versions: bool = False, outcomes: bool = False) -> dict:
        slot = self._current_slot(viewing)
        current = self._current_outcome(viewing.viewing_reference)
        out = {
            "viewing_reference": viewing.viewing_reference,
            "viewing_version_number": viewing.viewing_version_number,
            "viewing_status": viewing.viewing_status,
            "listing_reference": viewing.listing_reference,
            "listing_version_number": viewing.listing_version_number,
            "property_name": viewing.property_name,
            "unit_code": viewing.unit_code,
            "neighborhood_name": viewing.neighborhood_name,
            "requester_role": viewing.requester_role,
            "client_reference": viewing.client_reference,
            "contact_name": viewing.contact_name,
            "contact_channel": viewing.contact_channel,
            "attendee_count": viewing.attendee_count,
            "preferred_window": {
                "start_local": viewing.preferred_window.start_local,
                "end_local": viewing.preferred_window.end_local,
            },
            "current_slot": None if slot is None else self._slot_summary(slot),
            "cancellation": None
            if viewing.cancellation is None
            else {
                "cancelled_by": viewing.cancellation.cancelled_by,
                "cancellation_reason_code": viewing.cancellation.cancellation_reason_code,
                "note": viewing.cancellation.note,
                "cancelled_at": viewing.cancellation.cancelled_at,
            },
            "decline": None
            if viewing.decline is None
            else {
                "decline_reason_code": viewing.decline.decline_reason_code,
                "note": viewing.decline.note,
                "declined_at": viewing.decline.declined_at,
            },
            "review_reason_code": viewing.review_reason_code,
            "current_outcome": None if current is None else self._outcome_dict(current),
            "created_at": viewing.created_at,
            "updated_at": viewing.updated_at,
        }
        if versions:
            out["version_history"] = [self._version_dict(row) for row in self._versions_of(viewing.viewing_reference)]
        if outcomes:
            out["outcome_history"] = [
                self._outcome_dict(row) for row in self._outcome_history(viewing.viewing_reference)
            ]
        return out

    # -- reference data ----------------------------------------------------
    @tool
    def get_reference_data(self) -> dict:
        """Read the desk's closed catalogues and fixed scheduling rules.

        Returns the timezone, 30-minute slot length, weekday desk hours, slot capacity and every
        closed catalogue (slot status, shared outcome vocabulary, cancellation, decline,
        reschedule and slot-withdrawal reason codes, actor roles, citation standing and viewing
        status). Read it before any write so every later call uses an allowed value. Never fails.

        Returns:
            dict: timezone, slot_duration_minutes, desk_hours_local, slot_capacity and catalogs.
        """
        return {
            "timezone": TIMEZONE,
            "slot_duration_minutes": SLOT_DURATION_MINUTES,
            "desk_hours_local": {
                "opens": DESK_OPENS,
                "closes": DESK_CLOSES,
                "weekdays": list(WEEKDAYS),
            },
            "slot_capacity": 1,
            "catalogs": {
                "slot_status": list(SLOT_STATUSES),
                "outcome_code": list(OUTCOME_CODES),
                "cancellation_reason_code": list(CANCELLATION_REASON_CODES),
                "decline_reason_code": list(DECLINE_REASON_CODES),
                "reschedule_reason_code": list(RESCHEDULE_REASON_CODES),
                "slot_withdrawal_reason_code": list(SLOT_WITHDRAWAL_REASON_CODES),
                "actor_role": list(ACTOR_ROLES),
                "citation_status": list(CITATION_STATUSES),
                "viewing_status": list(VIEWING_STATUSES),
            },
        }

    @tool
    def record_listing_citation(
        self,
        listing_reference: str,
        version_number: int,
        property_name: str,
        unit_code: str,
        neighborhood_name: str,
        available_date: str,
    ) -> dict:
        """Mirror one numbered version of a Kestrel listing onto this desk.

        Slots and viewings are pinned to the exact listing reference and version cited here. The
        opening book already holds L-2026-0142 version 1 (Marquette Lofts unit 4C) and L-2026-0149
        version 1 (Wingra Terrace unit 2A), both current; record a citation for later versions or
        listings not yet on file. neighborhood_name is stored exactly as given.

        Args:
            listing_reference: Opaque listing identifier as the listing agent publishes it, e.g. L-2026-0142.
            version_number: Published listing version, a positive integer.
            property_name: Published building name, e.g. Marquette Lofts.
            unit_code: Published unit label, e.g. 4C.
            neighborhood_name: Neighborhood spelled exactly as the listing agent spells it.
            available_date: Available date the cited version states, YYYY-MM-DD.

        Returns:
            dict: the citation (citation_reference, listing_reference, version_number, standing reports,
            citation_status current). On refusal, {"error": {...}}.
        """
        if not isinstance(listing_reference, str) or listing_reference.strip() == "":
            return self._err("invalid_field", "listing_reference must be a non-empty string.", "listing_reference")
        if not _is_int(version_number) or version_number < 1:
            return self._err("invalid_field", "version_number must be an integer of at least 1.", "version_number")
        for name, value in (
            ("property_name", property_name),
            ("unit_code", unit_code),
            ("neighborhood_name", neighborhood_name),
        ):
            if not isinstance(value, str) or value.strip() == "":
                return self._err("invalid_field", f"{name} must be a non-empty string.", name)
        parsed_date = _parse_ymd(available_date)
        if parsed_date is None:
            return self._err(
                "invalid_field",
                "available_date must be a real calendar date written exactly YYYY-MM-DD.",
                "available_date",
            )
        existing = self._find_citation(listing_reference, version_number)
        if existing is not None:
            return self._err(
                "duplicate_citation",
                f"A citation for listing {listing_reference} version {version_number} is already on file "
                f"as {existing.citation_reference}.",
                "version_number",
            )
        now = self._now_iso()
        reference = self._alloc("citation")
        citation = ListingCitation(
            citation_reference=reference,
            listing_reference=listing_reference,
            version_number=version_number,
            property_name=property_name,
            unit_code=unit_code,
            neighborhood_name=neighborhood_name,
            available_date=parsed_date.isoformat(),
            citation_status="current",
            reported_at=now,
            standing_reports=[
                StandingReport(
                    citation_status="current",
                    note="read from the published listing",
                    reported_at=now,
                )
            ],
            created_at=now,
        )
        self.config.citations[reference] = citation
        return self._citation_dict(citation)

    @tool
    def correct_listing_citation(
        self,
        citation_reference: str,
        property_name: Optional[str] = None,
        unit_code: Optional[str] = None,
        neighborhood_name: Optional[str] = None,
        available_date: Optional[str] = None,
    ) -> dict:
        """Repair a citation the coordinator transcribed wrongly, before anything depends on it.

        Applies only the supplied fields and keeps citation_reference, listing_reference,
        version_number, citation_status and standing_reports unchanged. Once any slot or viewing
        cites that listing version the citation is frozen; the listing agent's next version,
        recorded with record_listing_citation, is then the only recovery.

        Args:
            citation_reference: Citation identity, e.g. LC-2026-0001.
            property_name: Corrected building name; omit when unchanged.
            unit_code: Corrected unit label; omit when unchanged.
            neighborhood_name: Corrected neighborhood spelling; omit when unchanged.
            available_date: Corrected available date YYYY-MM-DD; omit when unchanged.

        Returns:
            dict: the corrected citation. On refusal, {"error": {...}} with code citation_not_found,
            no_change_supplied, citation_in_use or invalid_field.
        """
        if not isinstance(citation_reference, str):
            return self._err("invalid_field", "citation_reference must be a string.", "citation_reference")
        citation = self.config.citations.get(citation_reference)
        if citation is None:
            return self._err(
                "citation_not_found",
                f"No citation with reference {citation_reference} exists.",
                "citation_reference",
            )
        if all(v is None for v in (property_name, unit_code, neighborhood_name, available_date)):
            return self._err(
                "no_change_supplied",
                "Supply at least one of property_name, unit_code, neighborhood_name or available_date.",
                "citation_reference",
            )
        updates: Dict[str, str] = {}
        for name, value in (
            ("property_name", property_name),
            ("unit_code", unit_code),
            ("neighborhood_name", neighborhood_name),
        ):
            if value is None:
                continue
            if not isinstance(value, str) or value.strip() == "":
                return self._err("invalid_field", f"{name} must be a non-empty string.", name)
            updates[name] = value
        if available_date is not None:
            parsed = _parse_ymd(available_date)
            if parsed is None:
                return self._err(
                    "invalid_field",
                    "available_date must be a real calendar date written exactly YYYY-MM-DD.",
                    "available_date",
                )
            updates["available_date"] = parsed.isoformat()
        in_use = any(
            slot.listing_reference == citation.listing_reference
            and slot.listing_version_number == citation.version_number
            for slot in self.config.slots.values()
        ) or any(
            viewing.listing_reference == citation.listing_reference
            and viewing.listing_version_number == citation.version_number
            for viewing in self.config.viewings.values()
        )
        if in_use:
            return self._err(
                "citation_in_use",
                f"Slots or viewings already cite {citation.listing_reference} version "
                f"{citation.version_number}; record the listing agent's next version instead.",
                "citation_reference",
            )
        for name, value in updates.items():
            setattr(citation, name, value)
        return self._citation_dict(citation)


    @tool
    def report_citation_standing(
        self,
        citation_reference: str,
        citation_status: str,
        note: Optional[str] = None,
    ) -> dict:
        """Record the standing the listing agent reports for a cited listing version.

        Appends the report to the citation's standing history and sets its latest standing. A
        reported superseded or withdrawn standing is terminal for that version: its open or closed
        slots are closed, and its requested or booked viewings are flagged for reschedule or
        cancellation while staying readable. Only a fresh citation of a later version reopens
        scheduling for the listing.

        Args:
            citation_reference: Citation identity, e.g. LC-2026-0001.
            citation_status: Reported standing: current, superseded or withdrawn.
            note: Optional short note that came with the report.

        Returns:
            dict: the citation plus affected.slots_closed and affected.viewings_flagged lists.
            On refusal, {"error": {...}} with code citation_not_found, invalid_field,
            duplicate_standing or standing_regression.
        """
        if not isinstance(citation_reference, str):
            return self._err("invalid_field", "citation_reference must be a string.", "citation_reference")
        citation = self.config.citations.get(citation_reference)
        if citation is None:
            return self._err(
                "citation_not_found",
                f"No citation with reference {citation_reference} exists.",
                "citation_reference",
            )
        if not isinstance(citation_status, str) or citation_status not in CITATION_STATUSES:
            return self._err(
                "invalid_field",
                "citation_status must be current, superseded or withdrawn.",
                "citation_status",
            )
        if note is not None and not isinstance(note, str):
            return self._err("invalid_field", "note must be a string when supplied.", "note")
        if citation_status == citation.citation_status:
            return self._err(
                "duplicate_standing",
                f"{citation.listing_reference} version {citation.version_number} is already reported "
                f"{citation.citation_status}.",
                "citation_status",
            )
        if citation_status == "current":
            return self._err(
                "standing_regression",
                f"{citation.listing_reference} version {citation.version_number} was already reported "
                f"{citation.citation_status} and cannot return to current.",
                "citation_status",
            )
        now = self._now_iso()
        citation.standing_reports.append(
            StandingReport(citation_status=citation_status, note=note, reported_at=now)
        )
        citation.citation_status = citation_status
        citation.reported_at = now
        slots_closed: List[str] = []
        viewings_flagged: List[str] = []
        review_code = "listing_superseded" if citation_status == "superseded" else "listing_withdrawn"
        for slot in self.config.slots.values():
            if (
                slot.listing_reference == citation.listing_reference
                and slot.listing_version_number == citation.version_number
                and slot.slot_status in ("open", "closed")
            ):
                slot.slot_status = "closed"
                slots_closed.append(slot.slot_reference)
        for viewing in self.config.viewings.values():
            if (
                viewing.listing_reference == citation.listing_reference
                and viewing.listing_version_number == citation.version_number
                and viewing.viewing_status in ("requested", "booked")
            ):
                viewing.review_reason_code = review_code
                viewings_flagged.append(viewing.viewing_reference)
        out = self._citation_dict(citation)
        out["affected"] = {
            "slots_closed": sorted(slots_closed),
            "viewings_flagged": sorted(viewings_flagged),
        }
        return out

    @tool
    def list_listing_citations(
        self,
        listing_reference: Optional[str] = None,
        version_number: Optional[int] = None,
        citation_status: Optional[str] = None,
    ) -> dict:
        """Discover which listing references and versions this desk holds and their standing.

        Pure read, newest citation first. Filters combine with AND; an unmatched filter returns an
        empty data array. Use it before publishing slots or to check which versions stay bookable.

        Args:
            listing_reference: Return only citations for this listing reference, e.g. L-2026-0149.
            version_number: Return only citations at this published listing version.
            citation_status: Return only citations at this standing: current, superseded or withdrawn.

        Returns:
            dict: data rows (citation_reference, listing_reference, version_number, property_name,
            unit_code, neighborhood_name, available_date, citation_status, reported_at) plus
            pagination count and total.
        """
        if listing_reference is not None and not isinstance(listing_reference, str):
            return self._err("invalid_field", "listing_reference must be a string.", "listing_reference")
        if version_number is not None and (not _is_int(version_number) or version_number < 1):
            return self._err("invalid_field", "version_number must be an integer of at least 1.", "version_number")
        if citation_status is not None and (
            not isinstance(citation_status, str) or citation_status not in CITATION_STATUSES
        ):
            return self._err(
                "invalid_field",
                "citation_status must be current, superseded or withdrawn.",
                "citation_status",
            )
        rows = list(self.config.citations.values())
        if listing_reference is not None:
            rows = [c for c in rows if c.listing_reference == listing_reference]
        if version_number is not None:
            rows = [c for c in rows if c.version_number == version_number]
        if citation_status is not None:
            rows = [c for c in rows if c.citation_status == citation_status]
        total = len(rows)
        rows.sort(key=lambda c: (c.created_at, c.citation_reference), reverse=True)
        return {
            "data": [self._citation_row(c) for c in rows],
            "pagination": {"count": len(rows), "total": total},
        }

    @tool
    def publish_viewing_slot(
        self,
        listing_reference: str,
        listing_version_number: int,
        slot_date_local: str,
        start_time_local: str,
        end_time_local: str,
        access_note: str,
    ) -> dict:
        """Open a bookable 30-minute showing window on a current listing version.

        The window must sit on a Monday-Friday on or after the desk's current local date, lie
        inside 08:30-17:30 America/Chicago, start in the future and not overlap another slot on the
        same listing reference and version. The new slot is created open with capacity one.

        Args:
            listing_reference: Listing the window belongs to, e.g. L-2026-0142.
            listing_version_number: Listing version the slot is pinned to; must match the citation.
            slot_date_local: Local date of the window, YYYY-MM-DD, a weekday.
            start_time_local: Local 24-hour start HH:MM inside desk hours.
            end_time_local: Local 24-hour end HH:MM, exactly 30 minutes after the start.
            access_note: Short building or lockbox instruction for the window.

        Returns:
            dict: the published slot with slot_reference, derived starts_at_utc/ends_at_utc and
            slot_status open. On refusal, {"error": {...}}.
        """
        if not isinstance(listing_reference, str) or listing_reference.strip() == "":
            return self._err("invalid_field", "listing_reference must be a non-empty string.", "listing_reference")
        if not _is_int(listing_version_number) or listing_version_number < 1:
            return self._err(
                "invalid_field",
                "listing_version_number must be an integer of at least 1.",
                "listing_version_number",
            )
        if not isinstance(access_note, str):
            return self._err("invalid_field", "access_note must be a string.", "access_note")
        day = _parse_ymd(slot_date_local)
        if day is None:
            return self._err(
                "invalid_field",
                "slot_date_local must be a real calendar date written exactly YYYY-MM-DD.",
                "slot_date_local",
            )
        start_hm = _parse_hhmm(start_time_local)
        if start_hm is None:
            return self._err("invalid_field", "start_time_local must be a 24-hour HH:MM time.", "start_time_local")
        end_hm = _parse_hhmm(end_time_local)
        if end_hm is None:
            return self._err("invalid_field", "end_time_local must be a 24-hour HH:MM time.", "end_time_local")
        citation = self._find_citation(listing_reference, listing_version_number)
        if citation is None:
            return self._err(
                "citation_not_found",
                f"No citation for listing {listing_reference} version {listing_version_number} exists; "
                "record it with record_listing_citation first.",
                "listing_version_number",
            )
        if citation.citation_status != "current":
            return self._err(
                "citation_not_bookable",
                f"{listing_reference} version {listing_version_number} is reported "
                f"{citation.citation_status} and cannot take new slots.",
                "listing_version_number",
            )
        start_minutes = start_hm[0] * 60 + start_hm[1]
        end_minutes = end_hm[0] * 60 + end_hm[1]
        opens = 8 * 60 + 30
        closes = 17 * 60 + 30
        if day.weekday() > 4 or start_minutes < opens or end_minutes > closes or end_minutes <= start_minutes:
            return self._err(
                "outside_desk_hours",
                "Slot times must lie within 08:30-17:30 local on a Monday-Friday.",
                "start_time_local",
            )
        if end_minutes - start_minutes != SLOT_DURATION_MINUTES:
            return self._err(
                "invalid_duration",
                f"A slot lasts exactly {SLOT_DURATION_MINUTES} minutes; end_time_local must be "
                "30 minutes after start_time_local.",
                "end_time_local",
            )
        start_utc = _local_utc(day, start_hm[0], start_hm[1])
        if start_utc <= self._now():
            return self._err(
                "slot_in_past",
                f"The window starts at {_fmt_utc(start_utc)}, which is not in the future.",
                "start_time_local",
            )
        for existing in self.config.slots.values():
            if (
                existing.listing_reference == listing_reference
                and existing.listing_version_number == listing_version_number
                and existing.slot_date_local == day.isoformat()
                and existing.slot_status in ("open", "booked", "closed")
            ):
                ex_start = _parse_hhmm(existing.start_time_local)
                ex_end = _parse_hhmm(existing.end_time_local)
                ex_start_minutes = ex_start[0] * 60 + ex_start[1]
                ex_end_minutes = ex_end[0] * 60 + ex_end[1]
                if start_minutes < ex_end_minutes and ex_start_minutes < end_minutes:
                    return self._err(
                        "slot_overlap",
                        f"Slot {existing.slot_reference} already covers "
                        f"{existing.start_time_local}-{existing.end_time_local} on {day.isoformat()} "
                        f"for {listing_reference} version {listing_version_number}.",
                        "start_time_local",
                    )
        reference = self._alloc("slot")
        slot = ViewingSlot(
            slot_reference=reference,
            listing_reference=listing_reference,
            listing_version_number=listing_version_number,
            slot_date_local=day.isoformat(),
            start_time_local=f"{start_hm[0]:02d}:{start_hm[1]:02d}",
            end_time_local=f"{end_hm[0]:02d}:{end_hm[1]:02d}",
            duration_minutes=SLOT_DURATION_MINUTES,
            timezone=TIMEZONE,
            starts_at_utc=_fmt_utc(start_utc),
            ends_at_utc=_fmt_utc(start_utc + timedelta(minutes=SLOT_DURATION_MINUTES)),
            slot_status="open",
            access_note=access_note,
            viewing_reference=None,
            withdrawal_reason_code=None,
            withdrawn_at=None,
            created_at=self._now_iso(),
        )
        self.config.slots[reference] = slot
        return self._slot_dict(slot)

    @tool
    def withdraw_viewing_slot(self, slot_reference: str, withdrawal_reason_code: str) -> dict:
        """Take a bookable window off the inventory with a coded reason, keeping its history.

        Only an open or closed slot can be withdrawn; a slot a viewing occupies must have that
        viewing cancelled or rescheduled first. The withdrawn slot stays readable through
        list_viewing_slots and in the snapshots get_viewing returns.

        Args:
            slot_reference: Slot identity from publish_viewing_slot or list_viewing_slots, e.g. VS-2026-0001.
            withdrawal_reason_code: slot_no_longer_offered, unit_unavailable, access_unavailable or
                coordinator_unavailable.

        Returns:
            dict: the withdrawn slot with slot_status withdrawn, withdrawal_reason_code and
            withdrawn_at. On refusal, {"error": {...}}.
        """
        if not isinstance(slot_reference, str):
            return self._err("invalid_field", "slot_reference must be a string.", "slot_reference")
        slot = self.config.slots.get(slot_reference)
        if slot is None:
            return self._err(
                "slot_not_found", f"No slot with reference {slot_reference} exists.", "slot_reference"
            )
        if not isinstance(withdrawal_reason_code, str) or (
            withdrawal_reason_code not in SLOT_WITHDRAWAL_REASON_CODES
        ):
            return self._err(
                "invalid_field",
                "withdrawal_reason_code must be slot_no_longer_offered, unit_unavailable, "
                "access_unavailable or coordinator_unavailable.",
                "withdrawal_reason_code",
            )
        if slot.slot_status == "booked":
            return self._err(
                "slot_occupied",
                f"Slot {slot_reference} holds viewing {slot.viewing_reference}; cancel or reschedule "
                "that viewing first.",
                "slot_reference",
            )
        if slot.slot_status == "withdrawn":
            return self._err(
                "slot_already_withdrawn",
                f"Slot {slot_reference} was already withdrawn at {slot.withdrawn_at}.",
                "slot_reference",
            )
        slot.slot_status = "withdrawn"
        slot.withdrawal_reason_code = withdrawal_reason_code
        slot.withdrawn_at = self._now_iso()
        return self._slot_dict(slot)
    @tool
    def list_viewing_slots(
        self,
        listing_reference: Optional[str] = None,
        listing_version_number: Optional[int] = None,
        slot_status: Optional[str] = None,
        from_date_local: Optional[str] = None,
        to_date_local: Optional[str] = None,
    ) -> dict:
        """Discover bookable, booked and past windows so a request can be confirmed or moved.

        Pure read, newest slot date first, then earliest start. Filters combine with AND and the
        date bounds are inclusive local dates. Each row carries the slot fields plus the cited
        building name and unit label for readability.

        Args:
            listing_reference: Return only slots for this listing reference, e.g. L-2026-0142.
            listing_version_number: Return only slots pinned to this listing version.
            slot_status: Return only slots at this status: open, booked, closed or withdrawn.
            from_date_local: Earliest local slot date to return, inclusive, YYYY-MM-DD.
            to_date_local: Latest local slot date to return, inclusive, YYYY-MM-DD.

        Returns:
            dict: data rows (slot_reference, listing_reference, listing_version_number,
            property_name, unit_code, local date and times, UTC instants, slot_status,
            viewing_reference, access_note) plus pagination count and total.
        """
        if listing_reference is not None and not isinstance(listing_reference, str):
            return self._err("invalid_field", "listing_reference must be a string.", "listing_reference")
        if listing_version_number is not None and (
            not _is_int(listing_version_number) or listing_version_number < 1
        ):
            return self._err(
                "invalid_field",
                "listing_version_number must be an integer of at least 1.",
                "listing_version_number",
            )
        if slot_status is not None and (not isinstance(slot_status, str) or slot_status not in SLOT_STATUSES):
            return self._err(
                "invalid_field",
                "slot_status must be open, booked, closed or withdrawn.",
                "slot_status",
            )
        from_day = None
        if from_date_local is not None:
            from_day = _parse_ymd(from_date_local)
            if from_day is None:
                return self._err(
                    "invalid_field",
                    "from_date_local must be a real calendar date written exactly YYYY-MM-DD.",
                    "from_date_local",
                )
        to_day = None
        if to_date_local is not None:
            to_day = _parse_ymd(to_date_local)
            if to_day is None:
                return self._err(
                    "invalid_field",
                    "to_date_local must be a real calendar date written exactly YYYY-MM-DD.",
                    "to_date_local",
                )
        rows = list(self.config.slots.values())
        if listing_reference is not None:
            rows = [s for s in rows if s.listing_reference == listing_reference]
        if listing_version_number is not None:
            rows = [s for s in rows if s.listing_version_number == listing_version_number]
        if slot_status is not None:
            rows = [s for s in rows if s.slot_status == slot_status]
        if from_day is not None:
            rows = [s for s in rows if (parse_day := _parse_ymd(s.slot_date_local)) and parse_day >= from_day]
        if to_day is not None:
            rows = [s for s in rows if (parse_day := _parse_ymd(s.slot_date_local)) and parse_day <= to_day]
        total = len(rows)
        rows.sort(key=lambda s: (s.slot_date_local, s.start_time_local, s.slot_reference), reverse=True)
        data = []
        for slot in rows:
            citation = self._find_citation(slot.listing_reference, slot.listing_version_number)
            data.append(
                {
                    "slot_reference": slot.slot_reference,
                    "listing_reference": slot.listing_reference,
                    "listing_version_number": slot.listing_version_number,
                    "property_name": None if citation is None else citation.property_name,
                    "unit_code": None if citation is None else citation.unit_code,
                    "slot_date_local": slot.slot_date_local,
                    "start_time_local": slot.start_time_local,
                    "end_time_local": slot.end_time_local,
                    "starts_at_utc": slot.starts_at_utc,
                    "ends_at_utc": slot.ends_at_utc,
                    "slot_status": slot.slot_status,
                    "viewing_reference": slot.viewing_reference,
                    "access_note": slot.access_note,
                }
            )
        return {"data": data, "pagination": {"count": len(data), "total": total}}

    @tool
    def request_viewing(
        self,
        listing_reference: str,
        listing_version_number: int,
        preferred_window: Dict[str, str],
        requester_role: str,
        contact_name: str,
        client_reference: Optional[str] = None,
        contact_channel: Optional[str] = None,
        attendee_count: Optional[int] = None,
    ) -> dict:
        """Record the adviser's showing request for a cited listing version and preferred window.

        The request is created at version 1 with status requested and occupies no slot; a later
        confirm_viewing fills it with a published window. The listing version must have a citation
        on file that is still current, and the preferred window must not start before the desk's
        current local time.

        Args:
            listing_reference: Listing the adviser cites, e.g. L-2026-0142; a current citation is required.
            listing_version_number: Exact listing version the adviser read; the request stays pinned to it.
            preferred_window: Dict with keys start_local and end_local, each "YYYY-MM-DDTHH:MM" in
                America/Chicago local time, end after start.
            requester_role: Who relayed the request: household, adviser or coordinator.
            contact_name: Name the coordinator may use for access coordination.
            client_reference: Opaque adviser client-file reference used to match the case, e.g. MD-ALV-2026.
            contact_channel: Optional phone or email for access coordination.
            attendee_count: Number of people attending, integer of at least 1; defaults to 1.

        Returns:
            dict: the viewing (viewing_reference, viewing_version_number 1, viewing_status requested,
            copied property/unit/neighborhood, preferred_window, current_slot null). On refusal,
            {"error": {...}}.
        """
        if not isinstance(listing_reference, str) or listing_reference.strip() == "":
            return self._err("invalid_field", "listing_reference must be a non-empty string.", "listing_reference")
        if not _is_int(listing_version_number) or listing_version_number < 1:
            return self._err(
                "invalid_field",
                "listing_version_number must be an integer of at least 1.",
                "listing_version_number",
            )
        if not isinstance(requester_role, str) or requester_role not in ACTOR_ROLES:
            return self._err(
                "invalid_field",
                "requester_role must be household, adviser or coordinator.",
                "requester_role",
            )
        if not isinstance(contact_name, str) or contact_name.strip() == "":
            return self._err("invalid_field", "contact_name must be a non-empty string.", "contact_name")
        if client_reference is not None and not isinstance(client_reference, str):
            return self._err("invalid_field", "client_reference must be a string when supplied.", "client_reference")
        if contact_channel is not None and not isinstance(contact_channel, str):
            return self._err("invalid_field", "contact_channel must be a string when supplied.", "contact_channel")
        if attendee_count is None:
            attendee_count = 1
        elif not _is_int(attendee_count) or attendee_count < 1:
            return self._err(
                "invalid_field", "attendee_count must be an integer of at least 1.", "attendee_count"
            )
        if not isinstance(preferred_window, dict):
            return self._err(
                "invalid_field",
                "preferred_window must be an object with keys start_local and end_local.",
                "preferred_window",
            )
        start_raw = preferred_window.get("start_local")
        end_raw = preferred_window.get("end_local")
        start_local = _parse_local_minute(start_raw)
        end_local = _parse_local_minute(end_raw)
        if start_local is None or end_local is None:
            return self._err(
                "invalid_field",
                "preferred_window.start_local and end_local must each be a local time "
                "written exactly YYYY-MM-DDTHH:MM.",
                "preferred_window",
            )
        if end_local <= start_local:
            return self._err(
                "invalid_field",
                "preferred_window.end_local must be after start_local.",
                "preferred_window",
            )
        citation = self._find_citation(listing_reference, listing_version_number)
        if citation is None:
            return self._err(
                "citation_not_found",
                f"No citation for listing {listing_reference} version {listing_version_number} exists; "
                "record it with record_listing_citation first.",
                "listing_version_number",
            )
        if citation.citation_status != "current":
            return self._err(
                "citation_not_bookable",
                f"{listing_reference} version {listing_version_number} is reported "
                f"{citation.citation_status} and cannot take new viewings.",
                "listing_version_number",
            )
        if start_local < self._now():
            return self._err(
                "window_in_past",
                f"The preferred window starts at {start_raw}, which is before the desk's current "
                f"local time.",
                "preferred_window",
            )
        now = self._now_iso()
        reference = self._alloc("viewing")
        viewing = Viewing(
            viewing_reference=reference,
            viewing_version_number=1,
            viewing_status="requested",
            listing_reference=listing_reference,
            listing_version_number=listing_version_number,
            property_name=citation.property_name,
            unit_code=citation.unit_code,
            neighborhood_name=citation.neighborhood_name,
            requester_role=requester_role,
            client_reference=client_reference,
            contact_name=contact_name,
            contact_channel=contact_channel,
            attendee_count=attendee_count,
            preferred_window=PreferredWindow(start_local=start_raw, end_local=end_raw),
            cancellation=None,
            decline=None,
            review_reason_code=None,
            created_at=now,
            updated_at=now,
        )
        self.config.viewings[reference] = viewing
        self.config.viewing_versions[reference] = [
            ViewingVersion(
                viewing_reference=reference,
                viewing_version_number=1,
                slot_reference=None,
                slot_date_local=None,
                start_time_local=None,
                end_time_local=None,
                starts_at_utc=None,
                ends_at_utc=None,
                change_reason_code=None,
                recorded_at=now,
            )
        ]
        return self._viewing_dict(viewing)

    @tool
    def confirm_viewing(self, viewing_reference: str, slot_reference: str) -> dict:
        """Fill a requested viewing with a published slot, which books that slot.

        The viewing must still be requested and its cited version still current; the slot must be
        open, pinned to the same listing reference and version, and start in the future. The slot
        snapshot is written onto viewing version 1 and both records report booked.

        Args:
            viewing_reference: Viewing identity from request_viewing or list_viewings, e.g. VW-2026-0001.
            slot_reference: Open slot on the same listing reference and version, e.g. VS-2026-0001.

        Returns:
            dict: the full viewing with viewing_status booked and current_slot holding the slot
            snapshot and access note. On refusal, {"error": {...}}.
        """
        if not isinstance(viewing_reference, str):
            return self._err("invalid_field", "viewing_reference must be a string.", "viewing_reference")
        if not isinstance(slot_reference, str):
            return self._err("invalid_field", "slot_reference must be a string.", "slot_reference")
        viewing = self.config.viewings.get(viewing_reference)
        if viewing is None:
            return self._err(
                "viewing_not_found",
                f"No viewing with reference {viewing_reference} exists.",
                "viewing_reference",
            )
        if viewing.viewing_status in ("declined", "cancelled", "completed"):
            return self._err(
                "viewing_terminal",
                f"Viewing {viewing_reference} is {viewing.viewing_status} and cannot be confirmed.",
                "viewing_reference",
            )
        if viewing.viewing_status == "booked":
            return self._err(
                "already_scheduled",
                f"Viewing {viewing_reference} is already booked; use reschedule_viewing to move it.",
                "viewing_reference",
            )
        slot = self.config.slots.get(slot_reference)
        if slot is None:
            return self._err(
                "slot_not_found", f"No slot with reference {slot_reference} exists.", "slot_reference"
            )
        if (
            slot.listing_reference != viewing.listing_reference
            or slot.listing_version_number != viewing.listing_version_number
        ):
            return self._err(
                "version_mismatch",
                f"Slot {slot_reference} is on {slot.listing_reference} version "
                f"{slot.listing_version_number}, not the version this viewing cites "
                f"({viewing.listing_reference} version {viewing.listing_version_number}).",
                "slot_reference",
            )
        if slot.slot_status != "open":
            return self._err(
                "slot_unavailable",
                f"Slot {slot_reference} is {slot.slot_status} and cannot be booked.",
                "slot_reference",
            )
        citation = self._find_citation(viewing.listing_reference, viewing.listing_version_number)
        if citation is not None and citation.citation_status != "current":
            return self._err(
                "citation_not_bookable",
                f"{viewing.listing_reference} version {viewing.listing_version_number} is reported "
                f"{citation.citation_status}; cancel with listing_terms_changed or listing_withdrawn.",
                "viewing_reference",
            )
        start_utc = _parse_instant(slot.starts_at_utc)
        if start_utc is None or start_utc <= self._now():
            return self._err(
                "slot_in_past",
                f"Slot {slot_reference} starts at {slot.starts_at_utc}, which is not in the future.",
                "slot_reference",
            )
        now = self._now_iso()
        slot.slot_status = "booked"
        slot.viewing_reference = viewing.viewing_reference
        viewing.viewing_status = "booked"
        viewing.updated_at = now
        versions = self._versions_of(viewing.viewing_reference)
        if versions:
            version = versions[-1]
            version.slot_reference = slot.slot_reference
            version.slot_date_local = slot.slot_date_local
            version.start_time_local = slot.start_time_local
            version.end_time_local = slot.end_time_local
            version.starts_at_utc = slot.starts_at_utc
            version.ends_at_utc = slot.ends_at_utc
            version.recorded_at = now
        return self._viewing_dict(viewing)

    @tool
    def decline_viewing(self, viewing_reference: str, decline_reason_code: str, note: Optional[str] = None) -> dict:
        """Decline a request the desk cannot serve, with a coded reason that stays readable.

        Only a requested viewing with no slot attached can be declined. No slot changes state and
        the declined viewing remains listable through get_viewing and list_viewings.

        Args:
            viewing_reference: Viewing identity from request_viewing or list_viewings.
            decline_reason_code: no_matching_slot, listing_not_available, access_restricted or duplicate_request.
            note: Optional short note explaining the decline.

        Returns:
            dict: the full viewing with viewing_status declined and the decline sub-record. On
            refusal, {"error": {...}}.
        """
        if not isinstance(viewing_reference, str):
            return self._err("invalid_field", "viewing_reference must be a string.", "viewing_reference")
        viewing = self.config.viewings.get(viewing_reference)
        if viewing is None:
            return self._err(
                "viewing_not_found",
                f"No viewing with reference {viewing_reference} exists.",
                "viewing_reference",
            )
        if not isinstance(decline_reason_code, str) or decline_reason_code not in DECLINE_REASON_CODES:
            return self._err(
                "invalid_field",
                "decline_reason_code must be no_matching_slot, listing_not_available, "
                "access_restricted or duplicate_request.",
                "decline_reason_code",
            )
        if note is not None and not isinstance(note, str):
            return self._err("invalid_field", "note must be a string when supplied.", "note")
        if viewing.viewing_status == "booked":
            return self._err(
                "already_scheduled",
                f"Viewing {viewing_reference} is booked; cancel or reschedule it instead of declining.",
                "viewing_reference",
            )
        if viewing.viewing_status != "requested":
            return self._err(
                "viewing_terminal",
                f"Viewing {viewing_reference} is {viewing.viewing_status} and cannot be declined.",
                "viewing_reference",
            )
        now = self._now_iso()
        viewing.viewing_status = "declined"
        viewing.decline = Decline(decline_reason_code=decline_reason_code, note=note, declined_at=now)
        viewing.updated_at = now
        return self._viewing_dict(viewing)
    @tool
    def reschedule_viewing(
        self,
        viewing_reference: str,
        slot_reference: str,
        reschedule_reason_code: str,
        release_slot_as_closed: Optional[bool] = None,
    ) -> dict:
        """Move a booked viewing to another open slot on the same listing version.

        The vacated window returns to open, or to closed when release_slot_as_closed is true; the
        replacement slot is booked and the viewing's version number increases by one with a new
        version snapshot carrying the reschedule reason. Earlier versions stay unchanged and
        readable. A viewing never moves to another listing version, and a booked window that has
        already started is refused: record the outcome instead.

        Args:
            viewing_reference: Booked viewing identity, e.g. VW-2026-0001.
            slot_reference: Open replacement slot on the same listing reference and version.
            reschedule_reason_code: requester_unavailable, listing_terms_changed, access_unavailable
                or coordinator_conflict.
            release_slot_as_closed: True closes the vacated slot instead of returning it to open;
                false or omitted releases it to open.

        Returns:
            dict: the full viewing at its new viewing_version_number with current_slot and
            version_history. On refusal, {"error": {...}} with code slot_already_started,
            viewing_terminal, not_scheduled, version_mismatch, slot_unavailable, slot_in_past,
            citation_not_bookable or a not-found code.
        """
        if not isinstance(viewing_reference, str):
            return self._err("invalid_field", "viewing_reference must be a string.", "viewing_reference")
        if not isinstance(slot_reference, str):
            return self._err("invalid_field", "slot_reference must be a string.", "slot_reference")
        if not isinstance(reschedule_reason_code, str) or (
            reschedule_reason_code not in RESCHEDULE_REASON_CODES
        ):
            return self._err(
                "invalid_field",
                "reschedule_reason_code must be requester_unavailable, listing_terms_changed, "
                "access_unavailable or coordinator_conflict.",
                "reschedule_reason_code",
            )
        if release_slot_as_closed is None:
            release_slot_as_closed = False
        elif not isinstance(release_slot_as_closed, bool):
            return self._err(
                "invalid_field",
                "release_slot_as_closed must be true or false when supplied.",
                "release_slot_as_closed",
            )
        viewing = self.config.viewings.get(viewing_reference)
        if viewing is None:
            return self._err(
                "viewing_not_found",
                f"No viewing with reference {viewing_reference} exists.",
                "viewing_reference",
            )
        if viewing.viewing_status in ("declined", "cancelled", "completed"):
            return self._err(
                "viewing_terminal",
                f"Viewing {viewing_reference} is {viewing.viewing_status} and cannot be rescheduled.",
                "viewing_reference",
            )
        if viewing.viewing_status != "booked":
            return self._err(
                "not_scheduled",
                f"Viewing {viewing_reference} is {viewing.viewing_status}; confirm it first, or cancel "
                "and request again.",
                "viewing_reference",
            )
        previous = self._current_slot(viewing)
        if previous is not None:
            previous_start = _parse_instant(previous.starts_at_utc)
            if previous_start is not None and previous_start <= self._now():
                return self._err(
                    "slot_already_started",
                    f"The booked window of {viewing_reference} started at {previous.starts_at_utc}; "
                    "record the outcome instead of rescheduling.",
                    "viewing_reference",
                )
        slot = self.config.slots.get(slot_reference)
        if slot is None:
            return self._err(
                "slot_not_found", f"No slot with reference {slot_reference} exists.", "slot_reference"
            )
        if (
            slot.listing_reference != viewing.listing_reference
            or slot.listing_version_number != viewing.listing_version_number
        ):
            return self._err(
                "version_mismatch",
                f"Slot {slot_reference} is on {slot.listing_reference} version "
                f"{slot.listing_version_number}; a viewing is rescheduled only within the version it "
                f"cites ({viewing.listing_reference} version {viewing.listing_version_number}).",
                "slot_reference",
            )
        if slot.slot_status != "open":
            return self._err(
                "slot_unavailable",
                f"Slot {slot_reference} is {slot.slot_status} and cannot be booked.",
                "slot_reference",
            )
        citation = self._find_citation(viewing.listing_reference, viewing.listing_version_number)
        if citation is not None and citation.citation_status != "current":
            return self._err(
                "citation_not_bookable",
                f"{viewing.listing_reference} version {viewing.listing_version_number} is reported "
                f"{citation.citation_status}; cancel with listing_terms_changed or listing_withdrawn "
                "instead.",
                "viewing_reference",
            )
        start_utc = _parse_instant(slot.starts_at_utc)
        if start_utc is None or start_utc <= self._now():
            return self._err(
                "slot_in_past",
                f"Slot {slot_reference} starts at {slot.starts_at_utc}, which is not in the future.",
                "slot_reference",
            )
        previous = self._current_slot(viewing)
        if previous is not None:
            previous_start = _parse_instant(previous.starts_at_utc)
            previous.viewing_reference = None
            if release_slot_as_closed or (previous_start is not None and previous_start <= self._now()):
                previous.slot_status = "closed"
            else:
                previous.slot_status = "open"
        now = self._now_iso()
        slot.slot_status = "booked"
        slot.viewing_reference = viewing.viewing_reference
        viewing.viewing_version_number += 1
        viewing.updated_at = now
        self.config.viewing_versions.setdefault(viewing.viewing_reference, []).append(
            ViewingVersion(
                viewing_reference=viewing.viewing_reference,
                viewing_version_number=viewing.viewing_version_number,
                slot_reference=slot.slot_reference,
                slot_date_local=slot.slot_date_local,
                start_time_local=slot.start_time_local,
                end_time_local=slot.end_time_local,
                starts_at_utc=slot.starts_at_utc,
                ends_at_utc=slot.ends_at_utc,
                change_reason_code=reschedule_reason_code,
                recorded_at=now,
            )
        )
        return self._viewing_dict(viewing, versions=True)

    @tool
    def cancel_viewing(
        self,
        viewing_reference: str,
        cancelled_by: str,
        cancellation_reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Cancel a requested or booked viewing, keeping the appointment and its reason readable.

        A booked window is released to open, except that a listing_withdrawn or listing_terms_changed
        cancellation closes it instead so it is not offered again. A booked window that has already
        started cannot be cancelled; record the outcome instead. The cancelled viewing stays listable
        with its actor, reason code and note.

        Args:
            viewing_reference: Requested or booked viewing identity, e.g. VW-2026-0002.
            cancelled_by: Who cancelled: household, adviser or coordinator.
            cancellation_reason_code: household_withdrew, listing_withdrawn, listing_terms_changed,
                schedule_conflict, access_unavailable or duplicate_request.
            note: Optional short note retained with the cancellation.

        Returns:
            dict: the full viewing with viewing_status cancelled, the cancellation sub-record and the
            current_slot state after release. On refusal, {"error": {...}}.
        """
        if not isinstance(viewing_reference, str):
            return self._err("invalid_field", "viewing_reference must be a string.", "viewing_reference")
        if not isinstance(cancelled_by, str) or cancelled_by not in ACTOR_ROLES:
            return self._err(
                "invalid_field",
                "cancelled_by must be household, adviser or coordinator.",
                "cancelled_by",
            )
        if not isinstance(cancellation_reason_code, str) or (
            cancellation_reason_code not in CANCELLATION_REASON_CODES
        ):
            return self._err(
                "invalid_field",
                "cancellation_reason_code must be household_withdrew, listing_withdrawn, "
                "listing_terms_changed, schedule_conflict, access_unavailable or duplicate_request.",
                "cancellation_reason_code",
            )
        if note is not None and not isinstance(note, str):
            return self._err("invalid_field", "note must be a string when supplied.", "note")
        viewing = self.config.viewings.get(viewing_reference)
        if viewing is None:
            return self._err(
                "viewing_not_found",
                f"No viewing with reference {viewing_reference} exists.",
                "viewing_reference",
            )
        if viewing.viewing_status in ("declined", "completed"):
            return self._err(
                "viewing_terminal",
                f"Viewing {viewing_reference} is {viewing.viewing_status} and cannot be cancelled.",
                "viewing_reference",
            )
        if viewing.viewing_status not in ("requested", "booked"):
            return self._err(
                "viewing_terminal",
                f"Viewing {viewing_reference} is {viewing.viewing_status} and cannot be cancelled.",
                "viewing_reference",
            )
        slot = self._current_slot(viewing) if viewing.viewing_status == "booked" else None
        if slot is not None:
            start_utc = _parse_instant(slot.starts_at_utc)
            if start_utc is not None and start_utc <= self._now():
                return self._err(
                    "slot_already_started",
                    f"The booked window of {viewing_reference} started at {slot.starts_at_utc}; record "
                    "the outcome instead of cancelling.",
                    "viewing_reference",
                )
        now = self._now_iso()
        if slot is not None:
            slot.viewing_reference = None
            slot.slot_status = (
                "closed"
                if cancellation_reason_code in ("listing_withdrawn", "listing_terms_changed")
                else "open"
            )
        viewing.viewing_status = "cancelled"
        viewing.cancellation = Cancellation(
            cancelled_by=cancelled_by,
            cancellation_reason_code=cancellation_reason_code,
            note=note,
            cancelled_at=now,
        )
        viewing.updated_at = now
        return self._viewing_dict(viewing)

    @tool
    def record_viewing_outcome(
        self, viewing_reference: str, outcome_code: str, note: Optional[str] = None
    ) -> dict:
        """Record whether the showing actually happened, once the booked window has ended.

        Only a booked viewing whose slot ends at or before the desk's current time accepts attended
        or no_show; the viewing becomes completed, the consumed slot stays booked, and the outcome is
        appended as the current attendance evidence. An outcome is never back-dated and never applied
        to a cancelled, declined or unconfirmed viewing.

        Args:
            viewing_reference: Booked viewing identity whose window has ended, e.g. VW-2026-0001.
            outcome_code: What happened: attended or no_show.
            note: Optional short note retained with the outcome.

        Returns:
            dict: the full viewing with viewing_status completed and current_outcome. On refusal,
            {"error": {...}}.
        """
        if not isinstance(viewing_reference, str):
            return self._err("invalid_field", "viewing_reference must be a string.", "viewing_reference")
        if not isinstance(outcome_code, str) or outcome_code not in ("attended", "no_show"):
            return self._err(
                "invalid_field",
                "outcome_code must be attended or no_show; cancelled and declined come from "
                "cancel_viewing and decline_viewing.",
                "outcome_code",
            )
        if note is not None and not isinstance(note, str):
            return self._err("invalid_field", "note must be a string when supplied.", "note")
        viewing = self.config.viewings.get(viewing_reference)
        if viewing is None:
            return self._err(
                "viewing_not_found",
                f"No viewing with reference {viewing_reference} exists.",
                "viewing_reference",
            )
        if viewing.viewing_status in ("declined", "cancelled", "completed"):
            return self._err(
                "viewing_terminal",
                f"Viewing {viewing_reference} is {viewing.viewing_status}; an outcome cannot be recorded.",
                "viewing_reference",
            )
        if viewing.viewing_status != "booked":
            return self._err(
                "not_scheduled",
                f"Viewing {viewing_reference} is only {viewing.viewing_status}; confirm a window before "
                "recording attendance.",
                "viewing_reference",
            )
        slot = self._current_slot(viewing)
        end_utc = _parse_instant(slot.ends_at_utc) if slot is not None else None
        if end_utc is None:
            return self._err(
                "not_scheduled",
                f"Viewing {viewing_reference} holds no window, so no outcome can be recorded.",
                "viewing_reference",
            )
        if end_utc > self._now():
            return self._err(
                "outcome_too_early",
                f"The window of {viewing_reference} ends at {slot.ends_at_utc}; an outcome can only be "
                "recorded after it has passed.",
                "viewing_reference",
            )
        now = self._now_iso()
        reference = self._alloc("outcome")
        self.config.outcomes[reference] = ViewingOutcome(
            outcome_reference=reference,
            viewing_reference=viewing.viewing_reference,
            outcome_code=outcome_code,
            note=note,
            recorded_at=now,
            supersedes_outcome_reference=None,
            is_current=True,
        )
        viewing.viewing_status = "completed"
        viewing.updated_at = now
        return self._viewing_dict(viewing, versions=True, outcomes=True)

    @tool
    def correct_viewing_outcome(self, viewing_reference: str, outcome_code: str, note: str) -> dict:
        """Replace a mis-recorded attended or no_show result, keeping the original readable.

        The earlier outcome keeps its content with is_current false and the replacement names it in
        supersedes_outcome_reference; the viewing stays completed at the same viewing version.

        Args:
            viewing_reference: Completed viewing whose outcome is being corrected.
            outcome_code: Corrected result: attended or no_show.
            note: Short explanation of the correction, retained with the replacement record.

        Returns:
            dict: the viewing with current_outcome and outcome_history in recorded order. On refusal,
            {"error": {...}}.
        """
        if not isinstance(viewing_reference, str):
            return self._err("invalid_field", "viewing_reference must be a string.", "viewing_reference")
        if not isinstance(outcome_code, str) or outcome_code not in ("attended", "no_show"):
            return self._err("invalid_field", "outcome_code must be attended or no_show.", "outcome_code")
        if not isinstance(note, str) or note.strip() == "":
            return self._err("invalid_field", "note must be a non-empty string.", "note")
        viewing = self.config.viewings.get(viewing_reference)
        if viewing is None:
            return self._err(
                "viewing_not_found",
                f"No viewing with reference {viewing_reference} exists.",
                "viewing_reference",
            )
        current = self._current_outcome(viewing.viewing_reference)
        if current is None:
            return self._err(
                "outcome_not_recorded",
                f"Viewing {viewing_reference} has no recorded outcome to correct.",
                "viewing_reference",
            )
        now = self._now_iso()
        current.is_current = False
        reference = self._alloc("outcome")
        self.config.outcomes[reference] = ViewingOutcome(
            outcome_reference=reference,
            viewing_reference=viewing.viewing_reference,
            outcome_code=outcome_code,
            note=note,
            recorded_at=now,
            supersedes_outcome_reference=current.outcome_reference,
            is_current=True,
        )
        viewing.updated_at = now
        return self._viewing_dict(viewing, versions=True, outcomes=True)

    @tool
    def correct_viewing_details(
        self,
        viewing_reference: str,
        contact_name: Optional[str] = None,
        contact_channel: Optional[str] = None,
        attendee_count: Optional[int] = None,
        access_note: Optional[str] = None,
    ) -> dict:
        """Repair a live viewing's contact details, attendee count or the access note of its window.

        Only a requested or booked viewing can be corrected. Supplied contact_name, contact_channel
        and attendee_count are written on the viewing; a supplied access_note is written on the slot
        the viewing currently holds, so it is refused while the viewing holds no slot. The cited
        listing, version, dates and times are never changed here - a different time is
        reschedule_viewing and a mistaken listing is cancel plus a new request.

        Args:
            viewing_reference: Requested or booked viewing being corrected.
            contact_name: Corrected name for access coordination; omit when unchanged.
            contact_channel: Corrected phone or email for access coordination; omit when unchanged.
            attendee_count: Corrected number of attendees, integer of at least 1; omit when unchanged.
            access_note: Corrected building or lockbox instruction for the window the viewing holds.

        Returns:
            dict: the full viewing with the corrected fields and its current_slot access note. On
            refusal, {"error": {...}}.
        """
        if not isinstance(viewing_reference, str):
            return self._err("invalid_field", "viewing_reference must be a string.", "viewing_reference")
        viewing = self.config.viewings.get(viewing_reference)
        if viewing is None:
            return self._err(
                "viewing_not_found",
                f"No viewing with reference {viewing_reference} exists.",
                "viewing_reference",
            )
        if all(v is None for v in (contact_name, contact_channel, attendee_count, access_note)):
            return self._err(
                "no_change_supplied",
                "Supply at least one of contact_name, contact_channel, attendee_count or access_note.",
                "viewing_reference",
            )
        if contact_name is not None and (not isinstance(contact_name, str) or contact_name.strip() == ""):
            return self._err("invalid_field", "contact_name must be a non-empty string.", "contact_name")
        if contact_channel is not None and not isinstance(contact_channel, str):
            return self._err("invalid_field", "contact_channel must be a string.", "contact_channel")
        if attendee_count is not None and (not _is_int(attendee_count) or attendee_count < 1):
            return self._err(
                "invalid_field", "attendee_count must be an integer of at least 1.", "attendee_count"
            )
        if access_note is not None and not isinstance(access_note, str):
            return self._err("invalid_field", "access_note must be a string.", "access_note")
        if viewing.viewing_status not in ("requested", "booked"):
            return self._err(
                "viewing_terminal",
                f"Viewing {viewing_reference} is {viewing.viewing_status} and its details are closed.",
                "viewing_reference",
            )
        slot = self._current_slot(viewing)
        if access_note is not None and slot is None:
            return self._err(
                "no_current_slot",
                f"Viewing {viewing_reference} holds no slot yet; the access note belongs to a "
                "confirmed window.",
                "access_note",
            )
        if contact_name is not None:
            viewing.contact_name = contact_name
        if contact_channel is not None:
            viewing.contact_channel = contact_channel
        if attendee_count is not None:
            viewing.attendee_count = attendee_count
        if access_note is not None and slot is not None:
            slot.access_note = access_note
        viewing.updated_at = self._now_iso()
        return self._viewing_dict(viewing)

    @tool
    def get_viewing(self, viewing_reference: str) -> dict:
        """Read one viewing in full by its reference.

        Pure read: returns the current status and version, the cited listing reference and version,
        the slot snapshot, cancellation or decline sub-record, the current outcome, the version
        history and the outcome history, so the adviser and the letting negotiator can confirm what
        happened. Lateness and expiry are computed from the desk clock on read, never stored.

        Args:
            viewing_reference: Viewing identity from request_viewing or list_viewings, e.g. VW-2026-0001.

        Returns:
            dict: the viewing with current_slot, cancellation, decline, review_reason_code,
            current_outcome, version_history and outcome_history. On refusal, {"error": {...}} with
            code viewing_not_found.
        """
        if not isinstance(viewing_reference, str):
            return self._err("invalid_field", "viewing_reference must be a string.", "viewing_reference")
        viewing = self.config.viewings.get(viewing_reference)
        if viewing is None:
            return self._err(
                "viewing_not_found",
                f"No viewing with reference {viewing_reference} exists.",
                "viewing_reference",
            )
        return self._viewing_dict(viewing, versions=True, outcomes=True)

    @tool
    def list_viewings(
        self,
        listing_reference: Optional[str] = None,
        listing_version_number: Optional[int] = None,
        viewing_status: Optional[str] = None,
        outcome_code: Optional[str] = None,
        client_reference: Optional[str] = None,
        from_date_local: Optional[str] = None,
        to_date_local: Optional[str] = None,
    ) -> dict:
        """Discover viewings by listing, version, status, outcome or client file.

        Pure read, newest scheduled window first, with requested, declined, cancelled and completed
        appointments all included. Filters combine with AND; the date bounds test the current slot's
        local date inclusively and exclude a viewing that holds no slot. outcome_code accepts the
        shared vocabulary: attended and no_show match the current outcome, cancelled and declined
        match the viewing status.

        Args:
            listing_reference: Return only viewings on this listing reference.
            listing_version_number: Return only viewings pinned to this listing version.
            viewing_status: requested, booked, declined, cancelled or completed.
            outcome_code: attended or no_show (current outcome), or cancelled or declined (status).
            client_reference: Return only viewings recorded against this adviser client-file reference.
            from_date_local: Earliest current slot local date to return, inclusive, YYYY-MM-DD.
            to_date_local: Latest current slot local date to return, inclusive, YYYY-MM-DD.

        Returns:
            dict: data rows (viewing_reference, viewing_version_number, viewing_status,
            listing_reference, listing_version_number, property_name, unit_code, neighborhood_name,
            client_reference, current_slot summary, reason codes, outcome_code, updated_at) plus
            pagination count and total.
        """
        if listing_reference is not None and not isinstance(listing_reference, str):
            return self._err("invalid_field", "listing_reference must be a string.", "listing_reference")
        if listing_version_number is not None and (
            not _is_int(listing_version_number) or listing_version_number < 1
        ):
            return self._err(
                "invalid_field",
                "listing_version_number must be an integer of at least 1.",
                "listing_version_number",
            )
        if viewing_status is not None and (
            not isinstance(viewing_status, str) or viewing_status not in VIEWING_STATUSES
        ):
            return self._err(
                "invalid_field",
                "viewing_status must be requested, booked, declined, cancelled or completed.",
                "viewing_status",
            )
        if outcome_code is not None and (not isinstance(outcome_code, str) or outcome_code not in OUTCOME_CODES):
            return self._err(
                "invalid_field",
                "outcome_code must be attended, no_show, cancelled or declined.",
                "outcome_code",
            )
        if client_reference is not None and not isinstance(client_reference, str):
            return self._err("invalid_field", "client_reference must be a string.", "client_reference")
        from_day = None
        if from_date_local is not None:
            from_day = _parse_ymd(from_date_local)
            if from_day is None:
                return self._err(
                    "invalid_field",
                    "from_date_local must be a real calendar date written exactly YYYY-MM-DD.",
                    "from_date_local",
                )
        to_day = None
        if to_date_local is not None:
            to_day = _parse_ymd(to_date_local)
            if to_day is None:
                return self._err(
                    "invalid_field",
                    "to_date_local must be a real calendar date written exactly YYYY-MM-DD.",
                    "to_date_local",
                )
        rows = list(self.config.viewings.values())
        if listing_reference is not None:
            rows = [v for v in rows if v.listing_reference == listing_reference]
        if listing_version_number is not None:
            rows = [v for v in rows if v.listing_version_number == listing_version_number]
        if viewing_status is not None:
            rows = [v for v in rows if v.viewing_status == viewing_status]
        if client_reference is not None:
            rows = [v for v in rows if v.client_reference == client_reference]
        if outcome_code is not None:
            if outcome_code in ("attended", "no_show"):
                rows = [
                    v
                    for v in rows
                    if (
                        (current := self._current_outcome(v.viewing_reference)) is not None
                        and current.outcome_code == outcome_code
                    )
                ]
            else:
                rows = [v for v in rows if v.viewing_status == outcome_code]
        if from_day is not None or to_day is not None:
            bounded = []
            for viewing in rows:
                slot = self._current_slot(viewing)
                if slot is None:
                    continue
                day = _parse_ymd(slot.slot_date_local)
                if day is None:
                    continue
                if from_day is not None and day < from_day:
                    continue
                if to_day is not None and day > to_day:
                    continue
                bounded.append(viewing)
            rows = bounded
        total = len(rows)

        def sort_key(viewing: Viewing):
            slot = self._current_slot(viewing)
            if slot is None:
                return (viewing.created_at, viewing.viewing_reference)
            return (
                f"{slot.slot_date_local}T{slot.start_time_local}",
                viewing.viewing_reference,
            )

        rows.sort(key=sort_key, reverse=True)
        data = []
        for viewing in rows:
            slot = self._current_slot(viewing)
            current = self._current_outcome(viewing.viewing_reference)
            data.append(
                {
                    "viewing_reference": viewing.viewing_reference,
                    "viewing_version_number": viewing.viewing_version_number,
                    "viewing_status": viewing.viewing_status,
                    "listing_reference": viewing.listing_reference,
                    "listing_version_number": viewing.listing_version_number,
                    "property_name": viewing.property_name,
                    "unit_code": viewing.unit_code,
                    "neighborhood_name": viewing.neighborhood_name,
                    "client_reference": viewing.client_reference,
                    "current_slot": None
                    if slot is None
                    else {
                        "slot_reference": slot.slot_reference,
                        "slot_date_local": slot.slot_date_local,
                        "start_time_local": slot.start_time_local,
                        "end_time_local": slot.end_time_local,
                        "slot_status": slot.slot_status,
                    },
                    "cancellation_reason_code": None
                    if viewing.cancellation is None
                    else viewing.cancellation.cancellation_reason_code,
                    "decline_reason_code": None
                    if viewing.decline is None
                    else viewing.decline.decline_reason_code,
                    "review_reason_code": viewing.review_reason_code,
                    "outcome_code": None if current is None else current.outcome_code,
                    "updated_at": viewing.updated_at,
                }
            )
        return {"data": data, "pagination": {"count": len(data), "total": total}}


DATABASE_SCHEMA = [
    StandingReport,
    ListingCitation,
    ViewingSlot,
    PreferredWindow,
    Cancellation,
    Decline,
    ViewingVersion,
    ViewingOutcome,
    Viewing,
    MainModel,
]

TOOL_CLASS = ViewingDesk
