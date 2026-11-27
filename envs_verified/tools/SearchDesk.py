"""SearchDesk — Meridian Relocation's relocation-adviser desk for the MovingDay ecosystem."""

from __future__ import annotations

import calendar
import math
from datetime import date, datetime, time as dtime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo is present on the target runtime
    from zoneinfo import ZoneInfo

    CHICAGO = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover
    CHICAGO = timezone(timedelta(hours=-5), "CDT")

# --------------------------------------------------------------------------- #
# Constants fixed by the shared facts
# --------------------------------------------------------------------------- #
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"
CURRENCY = "USD"
TIMEZONE_NAME = "America/Chicago"
OFFICE_NAME = "Meridian Relocation"
ADVISER_NAME = "Tessa Brandt"
WORKPLACE_ANCHOR = "Capitol Square, 22 E. Mifflin Street"
NEIGHBORHOODS = ("Marquette", "Wingra")
MODE_CODES = ("walk", "bus", "bike", "drive")
VIEWING_OUTCOMES = ("attended", "no-show", "cancelled", "declined")
OFFER_STANDINGS = ("issued", "accepted", "declined", "withdrawn", "superseded")
KEY_RELEASE_STATUSES = ("scheduled", "confirmed", "delayed", "revised", "withdrawn")
LISTING_STATUSES = ("draft", "published", "withdrawn")
SAVED_LISTING_WITHDRAWAL_REASONS = (
    "household_chose_other_listing",
    "terms_no_longer_fit",
    "listing_withdrawn",
    "duplicate_snapshot",
)
VIEWING_CANCEL_REASONS = (
    "schedule_conflict",
    "household_chose_other_listing",
    "listing_unavailable",
    "duplicate_request",
    "other",
)
DESK_OPEN = dtime(8, 30)
DESK_CLOSE = dtime(17, 30)
MAX_PREFERRED_WINDOWS = 3

Money = Union[int, float]


# --------------------------------------------------------------------------- #
# Refusal envelope
# --------------------------------------------------------------------------- #
class _Refusal(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)

    def as_response(self) -> dict:
        return {"error": {"code": self.code, "message": self.message}}


# --------------------------------------------------------------------------- #
# Small validation helpers
# --------------------------------------------------------------------------- #
def _instant(value: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", "An instant must be an ISO-8601 string.")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal("invalid_argument", f"{value!r} is not an ISO-8601 instant.")
    if parsed.tzinfo is None:
        raise _Refusal("invalid_argument", f"{value!r} must carry a UTC offset.")
    return parsed.astimezone(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _local(dt: datetime) -> datetime:
    return dt.astimezone(CHICAGO)


def _parse_date_strict(value: str, field: str) -> date:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be a YYYY-MM-DD date string.")
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise _Refusal("invalid_argument", f"{field} must be a YYYY-MM-DD date, got {value!r}.")
    if parsed.isoformat() != value:
        raise _Refusal("invalid_argument", f"{field} must be a YYYY-MM-DD date, got {value!r}.")
    return parsed


def _parse_hhmm(value: str, field: str) -> dtime:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be an HH:MM local time string.")
    try:
        parsed = datetime.strptime(value, "%H:%M").time()
    except ValueError:
        raise _Refusal("invalid_argument", f"{field} must be an HH:MM local time, got {value!r}.")
    if parsed.strftime("%H:%M") != value:
        raise _Refusal("invalid_argument", f"{field} must be an HH:MM local time, got {value!r}.")
    return parsed


def _require_text(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("invalid_argument", f"{field} must be a non-empty string.")
    return value


def _require_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_argument", f"{field} must be an integer.")
    if minimum is not None and value < minimum:
        raise _Refusal("invalid_argument", f"{field} must be at least {minimum}.")
    return value


def _require_money(value, field: str, allow_null: bool = False):
    if value is None and allow_null:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("invalid_argument", f"{field} must be a number of USD.")
    if isinstance(value, float) and not math.isfinite(value):
        raise _Refusal("invalid_argument", f"{field} must be a finite number of USD.")
    if Decimal(str(value)) < 0:
        raise _Refusal("invalid_argument", f"{field} must not be negative.")
    return value


def _outside_desk_hours(instant: datetime) -> bool:
    local = _local(instant)
    if local.weekday() >= 5:
        return True
    return not (DESK_OPEN <= local.time() <= DESK_CLOSE)


# --------------------------------------------------------------------------- #
# State models
# --------------------------------------------------------------------------- #
class HeaderAmendment(BaseModel):
    field: str = Field(description="Case header field that was corrected.")
    prior_value: str = Field(description="Value before the amendment.")
    new_value: str = Field(description="Value after the amendment.")
    reason_code: Literal["mis_keyed", "household_change", "window_extension"] = Field(
        description="Why the header changed."
    )
    note: Optional[str] = Field(default=None, description="Free-text detail.")
    amended_at: str = Field(description="UTC instant of the amendment.")


class RelocationCase(BaseModel):
    case_reference: str = Field(description="Local client-file id, CASE-<year>-<sequence>.")
    household_display_name: str = Field(description="Household label the adviser works under.")
    tenant_full_name: str = Field(description="Tenant the file is for.")
    workplace_anchor_name: str = Field(description="Exact workplace anchor spelling.")
    current_lease_end_date: str = Field(description="YYYY-MM-DD the household's current lease ends.")
    move_window_start: str = Field(description="YYYY-MM-DD first date of the move window.")
    move_window_end: str = Field(description="YYYY-MM-DD last date of the move window.")
    adviser_name: str = Field(default=ADVISER_NAME, description="Signed-in adviser.")
    office: str = Field(default=OFFICE_NAME, description="Constant 'Meridian Relocation'.")
    case_status: Literal["open", "closed", "withdrawn"] = Field(
        default="open", description="Lifecycle of the client file."
    )
    opened_at: str = Field(description="UTC instant the file was created.")
    updated_at: str = Field(description="UTC instant of the last write against the file.")
    record_version: int = Field(default=1, description="Increments on every header amendment.")
    header_amendments: List[HeaderAmendment] = Field(
        default_factory=list, description="Append-only header correction history."
    )


class SavedListing(BaseModel):
    saved_listing_reference: str = Field(description="Local snapshot id, SL-<sequence>.")
    case_reference: str = Field(description="Owning client file.")
    listing_reference: str = Field(description="Peer listing id copied verbatim.")
    listing_version: int = Field(description="Peer published version read.")
    saved_version: int = Field(description="Local snapshot sequence for this case and listing.")
    listing_status_observed: Literal["draft", "published", "withdrawn"] = Field(
        default="published", description="Listing status reported by the peer read."
    )
    property_name: str = Field(description="Property name copied from the peer read.")
    unit_label: str = Field(description="Unit label copied from the peer read.")
    neighborhood_name: Literal["Marquette", "Wingra"] = Field(
        description="Shared exact neighborhood spelling."
    )
    monthly_rent_usd: Money = Field(description="Copied monthly rent in USD.")
    deposit_usd: Money = Field(description="Copied USD deposit.")
    available_date: str = Field(description="YYYY-MM-DD availability as published.")
    term_months: int = Field(description="Lease term in months.")
    read_at: str = Field(description="UTC instant the peer version was read and saved.")
    state: Literal["shortlisted", "withdrawn"] = Field(default="shortlisted", description="Shortlist state.")
    withdrawn_at: Optional[str] = Field(default=None, description="UTC instant of withdrawal.")
    withdrawal_reason_code: Optional[
        Literal[
            "household_chose_other_listing",
            "terms_no_longer_fit",
            "listing_withdrawn",
            "duplicate_snapshot",
        ]
    ] = Field(default=None, description="Coded reason for the withdrawal.")
    supersedes_saved_version: Optional[int] = Field(
        default=None, description="The saved_version this snapshot replaced."
    )
    superseded_by_saved_version: Optional[int] = Field(
        default=None, description="The saved_version that replaced this snapshot."
    )
    is_current: bool = Field(default=True, description="True until a later peer version is saved.")


class CommuteRead(BaseModel):
    commute_read_reference: str = Field(description="Local id, CR-<sequence>.")
    case_reference: str = Field(description="Owning client file.")
    saved_listing_reference: str = Field(description="The saved snapshot this read belongs to.")
    saved_listing_version: int = Field(description="Local saved_version of that snapshot.")
    origin_neighborhood_name: Literal["Marquette", "Wingra"] = Field(
        description="Origin derived from the snapshot's neighborhood."
    )
    destination_anchor_name: str = Field(description="Destination derived from the case anchor.")
    departure_window_code: str = Field(description="Peer departure-window code stored verbatim.")
    day_type: Literal["weekday"] = Field(default="weekday", description="Only weekday profiles are recorded.")
    representative_departure_local: str = Field(description="HH:MM America/Chicago departure.")
    mode_minutes: Dict[str, Optional[int]] = Field(
        description="Exactly walk, bus, bike, drive: whole minutes >= 0, or null when not covered."
    )
    mode_coverage: Dict[str, Literal["covered", "not_covered"]] = Field(
        description="Coverage state per mode code, agreeing with mode_minutes."
    )
    coverage_note: str = Field(description="Coverage note copied from the profile read.")
    missing_window_note: Optional[str] = Field(default=None, description="Peer note when the window is uncovered.")
    profile_version_reference: str = Field(description="CommuteCheck profile version this read came from.")
    read_at: str = Field(description="UTC instant the read was recorded.")
    supersedes_commute_read_reference: Optional[str] = Field(
        default=None, description="The current read this one replaced for the same snapshot and window."
    )
    is_current: bool = Field(default=True, description="True for the live read of a snapshot and window.")


class RankingEntry(BaseModel):
    rank: int = Field(description="Rank, consecutive from 1.")
    saved_listing_reference: str = Field(description="Snapshot ranked.")
    saved_listing_version: int = Field(description="Local saved_version of that snapshot.")
    commute_read_reference: Optional[str] = Field(
        default=None, description="Current commute read cited, or null when comparison is incomplete."
    )
    note: Optional[str] = Field(default=None, description="Adviser's note for the entry.")


class ShortlistRanking(BaseModel):
    ranking_reference: str = Field(description="Local id, RK-<sequence>.")
    case_reference: str = Field(description="Owning client file.")
    version: int = Field(description="Ranking version, starting at 1 per case.")
    entries: List[RankingEntry] = Field(description="Ordered ranking entries.")
    comparison_incomplete: bool = Field(
        default=False, description="True when any entry lacks a current commute read."
    )
    basis_note: str = Field(description="Adviser's stated comparison basis.")
    created_at: str = Field(description="UTC instant the version was created.")
    supersedes_version: Optional[int] = Field(default=None, description="Ranking version replaced.")


class CaseNote(BaseModel):
    note_reference: str = Field(description="Local id, NOTE-<sequence>.")
    case_reference: str = Field(description="Owning client file.")
    occurred_at: str = Field(description="UTC instant the contact or instruction happened.")
    channel_code: Literal["in_person", "phone", "email", "portal", "viewing", "agent_contact"] = Field(
        description="Channel the contact happened through."
    )
    subject_code: Literal["comparison", "agent_contact", "household_instruction", "other"] = Field(
        description="What the note is about."
    )
    body: str = Field(description="What was said or decided.")
    saved_listing_reference: Optional[str] = Field(default=None, description="Snapshot the note is about.")
    viewing_request_reference: Optional[str] = Field(default=None, description="Viewing request the note is about.")
    recorded_at: str = Field(description="UTC instant the note was recorded.")
    voided_at: Optional[str] = Field(default=None, description="UTC instant the note was voided.")
    void_reason_code: Optional[Literal["mis_keyed", "superseded", "duplicate"]] = Field(
        default=None, description="Why the note was voided."
    )


class LocalWindow(BaseModel):
    local_date: str = Field(description="YYYY-MM-DD America/Chicago local date.")
    start_local: str = Field(description="HH:MM America/Chicago local start.")
    end_local: str = Field(description="HH:MM America/Chicago local end.")


class ViewingRequest(BaseModel):
    viewing_request_reference: str = Field(description="Local id, VR-<sequence>.")
    case_reference: str = Field(description="Owning client file.")
    saved_listing_reference: str = Field(description="Snapshot the viewing is requested against.")
    saved_listing_version: int = Field(description="That snapshot's saved_version.")
    preferred_windows: List[LocalWindow] = Field(description="One to three preferred future windows.")
    contact_note: Optional[str] = Field(default=None, description="Access or contact instruction.")
    requested_at: str = Field(description="UTC instant the request was recorded.")
    state: Literal["requested", "booked", "declined", "outcome_recorded", "cancelled"] = Field(
        default="requested", description="The desk's own lifecycle state."
    )
    viewing_desk_reference: Optional[str] = Field(default=None, description="Coordinator booking reference.")
    slot: Optional[LocalWindow] = Field(default=None, description="Coordinator's confirmed slot.")
    outcome: Optional[Literal["attended", "no-show", "cancelled", "declined"]] = Field(
        default=None, description="Coordinator's mirrored outcome."
    )
    outcome_reason_code: Optional[str] = Field(default=None, description="Coordinator's outcome reason code.")
    outcome_recorded_at: Optional[str] = Field(default=None, description="UTC instant the outcome was mirrored.")
    cancelled_at: Optional[str] = Field(default=None, description="UTC instant of the adviser's cancellation.")
    cancel_reason_code: Optional[
        Literal[
            "schedule_conflict",
            "household_chose_other_listing",
            "listing_unavailable",
            "duplicate_request",
            "other",
        ]
    ] = Field(default=None, description="Coded cancellation reason.")
    cancel_note: Optional[str] = Field(default=None, description="Free-text cancellation detail.")
    terms_changed: bool = Field(default=False, description="True when the cited snapshot has been superseded.")
    outside_desk_hours: bool = Field(default=False, description="True when recorded outside desk hours.")


class ApplicationInstruction(BaseModel):
    instruction_reference: str = Field(description="Local id, AI-<sequence>.")
    case_reference: str = Field(description="Owning client file.")
    saved_listing_reference: str = Field(description="The snapshot applied against.")
    saved_listing_version: int = Field(description="That snapshot's saved_version.")
    listing_reference: str = Field(description="Peer listing id carried to the negotiator.")
    listing_version: int = Field(description="Peer listing version carried to the negotiator.")
    attended_viewing_request_reference: str = Field(description="The attended viewing that gates the relay.")
    instructed_at: str = Field(description="UTC instant the household instructed.")
    instructed_by: Literal["household"] = Field(default="household", description="Constant 'household'.")
    note: Optional[str] = Field(default=None, description="Instruction detail relayed with the application.")
    relayed_at: str = Field(description="UTC instant the instruction was relayed.")
    terms_changed: bool = Field(default=False, description="True when the cited snapshot has been superseded.")
    superseded_by_instruction_reference: Optional[str] = Field(
        default=None, description="The re-relayed instruction that replaced this one."
    )


class OfferStandingMirror(BaseModel):
    offer_reference: str = Field(description="Peer offer id, stored verbatim.")
    offer_version: int = Field(description="Peer version number.")
    case_reference: str = Field(description="Owning client file.")
    listing_reference: str = Field(description="Listing the offer was issued against.")
    listing_version: int = Field(description="Peer listing version the offer was issued against.")
    standing: Literal["issued", "accepted", "declined", "withdrawn", "superseded"] = Field(
        description="Standing exactly as the negotiator reports it."
    )
    lease_start_date: str = Field(description="YYYY-MM-DD lease start from the negotiator.")
    lease_end_date: str = Field(description="YYYY-MM-DD lease end from the negotiator.")
    term_months: int = Field(description="Term in months.")
    monthly_rent_usd: Money = Field(description="Monthly rent as issued.")
    deposit_usd: Money = Field(description="USD deposit as issued.")
    prorated_first_month_usd: Optional[Money] = Field(default=None, description="Prorated first-month rent, or null.")
    proration_note: Optional[str] = Field(default=None, description="Negotiator's proration explanation.")
    tenancy_reference: Optional[str] = Field(default=None, description="Tenancy reference issued on acceptance.")
    issued_at: str = Field(description="UTC instant the negotiator issued the version.")
    accepted_at: Optional[str] = Field(default=None, description="UTC instant acceptance was recorded.")
    supersedes_offer_version: Optional[int] = Field(default=None, description="The version this one replaces.")
    change_reason_code: Optional[str] = Field(default=None, description="Negotiator's code for a superseding version.")
    recorded_at: str = Field(description="UTC instant the mirror was recorded.")
    is_current: bool = Field(default=True, description="True for the highest recorded version.")


class KeyReleaseMirror(BaseModel):
    key_release_reference: str = Field(description="Peer key-release id, stored verbatim.")
    case_reference: str = Field(description="Owning client file.")
    tenancy_reference: str = Field(description="Tenancy reference from the accepted offer version.")
    offer_version_cited: int = Field(description="Offer version the appointment names.")
    unit_label: str = Field(description="Unit the keys release.")
    status: Literal["scheduled", "confirmed", "delayed", "revised", "withdrawn"] = Field(
        description="Key-release status as reported by the building manager."
    )
    local_date: str = Field(description="YYYY-MM-DD America/Chicago local date of the window.")
    window_start_local: str = Field(description="HH:MM local window start.")
    window_end_local: str = Field(description="HH:MM local window end.")
    access_note: Optional[str] = Field(default=None, description="Building access instruction for the crew.")
    delay_reason_code: Optional[str] = Field(default=None, description="Building manager's delay code.")
    prior_window: Optional[LocalWindow] = Field(default=None, description="Window replaced by a delay or revision.")
    revised_at: Optional[str] = Field(default=None, description="UTC instant the manager revised the appointment.")
    supersedes_key_release_reference: Optional[str] = Field(
        default=None, description="The release this one replaces."
    )
    recorded_at: str = Field(description="UTC instant the mirror was recorded.")
    is_current: bool = Field(default=True, description="True for the latest mirrored release of the file.")


class StorageHold(BaseModel):
    nights: int = Field(description="Nights of storage the mover reserved.")
    reason: str = Field(description="Mover's reason for the storage hold.")


class MoveConfirmationMirror(BaseModel):
    booking_confirmation_reference: str = Field(description="Peer confirmation id, stored verbatim.")
    version: int = Field(description="Confirmation version.")
    case_reference: str = Field(description="Owning client file.")
    key_release_reference: str = Field(description="The key release the booking was made against.")
    crew_size: int = Field(description="Reserved crew members.")
    vehicle_class: str = Field(description="Reserved vehicle class.")
    move_date_local: str = Field(description="YYYY-MM-DD America/Chicago local move date.")
    booking_deposit_usd: Money = Field(description="USD booking deposit.")
    storage_hold: Optional[StorageHold] = Field(default=None, description="Storage hold added by the mover.")
    status: Literal["current", "superseded"] = Field(default="current", description="Current or superseded.")
    supersedes_version: Optional[int] = Field(default=None, description="The version this one replaces.")
    recorded_at: str = Field(description="UTC instant the mirror was recorded.")


# --------------------------------------------------------------------------- #
# Opening world
# --------------------------------------------------------------------------- #
def _opening_cases() -> Dict[str, RelocationCase]:
    case = RelocationCase(
        case_reference="CASE-2026-0001",
        household_display_name="Alvarado household",
        tenant_full_name="Marisol Alvarado",
        workplace_anchor_name=WORKPLACE_ANCHOR,
        current_lease_end_date="2026-08-14",
        move_window_start="2026-07-20",
        move_window_end="2026-08-14",
        opened_at=OPENING_INSTANT,
        updated_at=OPENING_INSTANT,
    )
    return {case.case_reference: case}


def _opening_saved_listings() -> Dict[str, SavedListing]:
    marquette = SavedListing(
        saved_listing_reference="SL-0001",
        case_reference="CASE-2026-0001",
        listing_reference="L-2026-0142",
        listing_version=1,
        saved_version=1,
        property_name="Marquette Lofts",
        unit_label="Unit 4C",
        neighborhood_name="Marquette",
        monthly_rent_usd=1845,
        deposit_usd=1845,
        available_date="2026-08-15",
        term_months=12,
        read_at=OPENING_INSTANT,
    )
    wingra = SavedListing(
        saved_listing_reference="SL-0002",
        case_reference="CASE-2026-0001",
        listing_reference="L-2026-0149",
        listing_version=1,
        saved_version=1,
        property_name="Wingra Terrace",
        unit_label="Unit 2A",
        neighborhood_name="Wingra",
        monthly_rent_usd=1720,
        deposit_usd=1720,
        available_date="2026-08-01",
        term_months=12,
        read_at=OPENING_INSTANT,
    )
    return {marquette.saved_listing_reference: marquette, wingra.saved_listing_reference: wingra}


class SearchDeskState(BaseModel):
    current_time: str = Field(default=OPENING_INSTANT, description="UTC instant the desk reads as now.")
    cases: Dict[str, RelocationCase] = Field(default_factory=_opening_cases, description="Client files.")
    saved_listings: Dict[str, SavedListing] = Field(
        default_factory=_opening_saved_listings, description="Listing snapshots pinned at a read version."
    )
    commute_reads: Dict[str, CommuteRead] = Field(default_factory=dict, description="CommuteCheck profile reads.")
    rankings: Dict[str, ShortlistRanking] = Field(default_factory=dict, description="Versioned shortlist rankings.")
    notes: Dict[str, CaseNote] = Field(default_factory=dict, description="Case notes.")
    viewing_requests: Dict[str, ViewingRequest] = Field(default_factory=dict, description="Viewing requests.")
    instructions: Dict[str, ApplicationInstruction] = Field(
        default_factory=dict, description="Relayed application instructions."
    )
    offers: Dict[str, OfferStandingMirror] = Field(default_factory=dict, description="Mirrored offer versions.")
    key_releases: Dict[str, KeyReleaseMirror] = Field(default_factory=dict, description="Mirrored key releases.")
    move_confirmations: Dict[str, MoveConfirmationMirror] = Field(
        default_factory=dict, description="Mirrored mover booking confirmations."
    )
    case_seq: int = Field(default=1, description="Last issued client-file sequence.")
    saved_listing_seq: int = Field(default=2, description="Last issued snapshot sequence.")
    commute_read_seq: int = Field(default=0, description="Last issued commute-read sequence.")
    ranking_seq: int = Field(default=0, description="Last issued ranking sequence.")
    note_seq: int = Field(default=0, description="Last issued note sequence.")
    viewing_request_seq: int = Field(default=0, description="Last issued viewing-request sequence.")
    instruction_seq: int = Field(default=0, description="Last issued instruction sequence.")


# --------------------------------------------------------------------------- #
# Authoring policy
# --------------------------------------------------------------------------- #
AUTHORING_POLICY = {
    "seed": ["/cases", "/saved_listings"],
    "advance": ["/commute_reads", "/offers", "/key_releases", "/move_confirmations"],
    "protected": [
        "/current_time",
        "/case_seq",
        "/saved_listing_seq",
        "/commute_read_seq",
        "/ranking_seq",
        "/note_seq",
        "/viewing_request_seq",
        "/instruction_seq",
        "/cases/*/case_reference",
        "/cases/*/opened_at",
        "/saved_listings/*/saved_listing_reference",
        "/saved_listings/*/read_at",
        "/commute_reads/*/commute_read_reference",
        "/commute_reads/*/read_at",
        "/rankings/*/ranking_reference",
        "/rankings/*/created_at",
        "/notes/*/note_reference",
        "/notes/*/recorded_at",
        "/viewing_requests/*/viewing_request_reference",
        "/viewing_requests/*/requested_at",
        "/instructions/*/instruction_reference",
        "/instructions/*/relayed_at",
    ],
    "collections": {
        "/cases": {"key": "case_reference", "counter": "/case_seq"},
        "/saved_listings": {"key": "saved_listing_reference", "counter": "/saved_listing_seq"},
        "/commute_reads": {"key": "commute_read_reference", "counter": "/commute_read_seq"},
        "/rankings": {"key": "ranking_reference", "counter": "/ranking_seq"},
        "/notes": {"key": "note_reference", "counter": "/note_seq"},
        "/viewing_requests": {"key": "viewing_request_reference", "counter": "/viewing_request_seq"},
        "/instructions": {"key": "instruction_reference", "counter": "/instruction_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits: links, current flags and no erasure."""
    try:
        state = SearchDeskState(**after)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"state does not load: {exc}")

    cases = state.cases
    for key, case in cases.items():
        if key != case.case_reference:
            raise ValueError(f"case row {key!r} must be keyed by its case_reference {case.case_reference!r}")
        if case.move_window_end < case.move_window_start:
            raise ValueError(
                f"case {key} move_window_end {case.move_window_end} is before move_window_start {case.move_window_start}"
            )

    current_snapshot: Dict[tuple, str] = {}
    for key, snap in state.saved_listings.items():
        if key != snap.saved_listing_reference:
            raise ValueError(f"saved listing row {key!r} must be keyed by saved_listing_reference")
        if snap.case_reference not in cases:
            raise ValueError(f"saved listing {key} cites unknown case {snap.case_reference}")
        if snap.is_current:
            token = (snap.case_reference, snap.listing_reference)
            if token in current_snapshot:
                raise ValueError(
                    f"saved listings {current_snapshot[token]} and {key} are both current for listing "
                    f"{snap.listing_reference}; only the highest listing_version may be current"
                )
            current_snapshot[token] = key

    for key, read in state.commute_reads.items():
        if key != read.commute_read_reference:
            raise ValueError(f"commute read row {key!r} must be keyed by commute_read_reference")
        snap = state.saved_listings.get(read.saved_listing_reference)
        if snap is None:
            raise ValueError(f"commute read {key} cites unknown snapshot {read.saved_listing_reference}")
        case = cases.get(read.case_reference)
        if case is None:
            raise ValueError(f"commute read {key} cites unknown case {read.case_reference}")
        if snap.case_reference != read.case_reference:
            raise ValueError(f"commute read {key} snapshot belongs to case {snap.case_reference}")
        if read.origin_neighborhood_name != snap.neighborhood_name:
            raise ValueError(
                f"commute read {key} origin {read.origin_neighborhood_name!r} must equal snapshot neighborhood "
                f"{snap.neighborhood_name!r}"
            )
        if read.destination_anchor_name != case.workplace_anchor_name:
            raise ValueError(
                f"commute read {key} destination must equal case anchor {case.workplace_anchor_name!r}"
            )

    for key, request in state.viewing_requests.items():
        if request.case_reference not in cases:
            raise ValueError(f"viewing request {key} cites unknown case {request.case_reference}")
        snap = state.saved_listings.get(request.saved_listing_reference)
        if snap is None:
            raise ValueError(f"viewing request {key} cites unknown snapshot {request.saved_listing_reference}")
        if snap.case_reference != request.case_reference:
            raise ValueError(f"viewing request {key} snapshot belongs to case {snap.case_reference}")

    for key, instruction in state.instructions.items():
        if instruction.case_reference not in cases:
            raise ValueError(f"instruction {key} cites unknown case {instruction.case_reference}")
        if instruction.saved_listing_reference not in state.saved_listings:
            raise ValueError(f"instruction {key} cites unknown snapshot {instruction.saved_listing_reference}")

    for key, release in state.key_releases.items():
        if key != release.key_release_reference:
            raise ValueError(f"key release row {key!r} must be keyed by key_release_reference")
        if release.case_reference not in cases:
            raise ValueError(f"key release {key} cites unknown case {release.case_reference}")
        replaced = release.supersedes_key_release_reference
        if replaced is not None and replaced not in state.key_releases:
            raise ValueError(f"key release {key} supersedes unknown release {replaced}")

    for key, booking in state.move_confirmations.items():
        if booking.case_reference not in cases:
            raise ValueError(f"move confirmation {key} cites unknown case {booking.case_reference}")
        if booking.key_release_reference not in state.key_releases:
            raise ValueError(f"move confirmation {key} cites unknown key release {booking.key_release_reference}")

    if before:
        for collection in (
            "cases",
            "saved_listings",
            "commute_reads",
            "rankings",
            "notes",
            "viewing_requests",
            "instructions",
            "offers",
            "key_releases",
            "move_confirmations",
        ):
            prior = before.get(collection) or {}
            current = getattr(state, collection)
            for key in prior:
                if key not in current:
                    raise ValueError(f"{collection} row {key} cannot be deleted; retire it with a reason instead")


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #
class SearchDesk:
    """Meridian Relocation's adviser desk for one household's move."""

    def __init__(self, config: dict):
        self.config = SearchDeskState(**config)

    # ----------------------------- helpers ------------------------------ #
    def _now(self) -> str:
        return self.config.current_time

    def _now_instant(self) -> datetime:
        return _instant(self.config.current_time)

    def _case(self, case_reference: str) -> RelocationCase:
        ref = _require_text(case_reference, "case_reference")
        case = self.config.cases.get(ref)
        if case is None:
            raise _Refusal("unknown_case", f"No client file {ref!r} at Meridian Relocation.")
        return case

    def _snapshot(self, case: RelocationCase, saved_listing_reference: str) -> SavedListing:
        ref = _require_text(saved_listing_reference, "saved_listing_reference")
        snap = self.config.saved_listings.get(ref)
        if snap is None or snap.case_reference != case.case_reference:
            raise _Refusal(
                "unknown_saved_listing",
                f"Client file {case.case_reference} has no saved listing {ref!r}; "
                f"use list_saved_listings to read the snapshots on file.",
            )
        return snap

    def _touch(self, case: RelocationCase) -> None:
        case.updated_at = self._now()

    def _mint(self, state: SearchDeskState, counter_attr: str, prefix: str, collection: dict) -> str:
        """Mints the next free local reference on a candidate state, never on the live state."""
        seq = getattr(state, counter_attr) + 1
        while f"{prefix}-{seq:04d}" in collection:
            seq += 1
        setattr(state, counter_attr, seq)
        return f"{prefix}-{seq:04d}"

    def _mint_case(self, state: SearchDeskState) -> str:
        year = _local(self._now_instant()).year
        seq = state.case_seq + 1
        while f"CASE-{year}-{seq:04d}" in state.cases:
            seq += 1
        state.case_seq = seq
        return f"CASE-{year}-{seq:04d}"

    def _parse_window(self, value, field: str):
        if not isinstance(value, dict):
            raise _Refusal(
                "invalid_argument",
                f"{field} must be an object with local_date, start_local and end_local.",
            )
        missing = [k for k in ("local_date", "start_local", "end_local") if k not in value]
        if missing:
            raise _Refusal("invalid_argument", f"{field} is missing {', '.join(missing)}.")
        day = _parse_date_strict(value["local_date"], f"{field}.local_date")
        start = _parse_hhmm(value["start_local"], f"{field}.start_local")
        end = _parse_hhmm(value["end_local"], f"{field}.end_local")
        return day, start, end

    def _current_commute_read(self, saved_listing_reference: str) -> Optional[CommuteRead]:
        found = None
        for read in self.config.commute_reads.values():
            if read.saved_listing_reference == saved_listing_reference and read.is_current:
                found = read
        return found

    def _current_ranking(self, case_reference: str) -> Optional[ShortlistRanking]:
        found = None
        for ranking in self.config.rankings.values():
            if ranking.case_reference != case_reference:
                continue
            if found is None or ranking.version > found.version:
                found = ranking
        return found

    def _current_offer(self, case_reference: str) -> Optional[OfferStandingMirror]:
        found = None
        for offer in self.config.offers.values():
            if offer.case_reference != case_reference or not offer.is_current:
                continue
            if found is None or (offer.recorded_at, offer.offer_version) >= (found.recorded_at, found.offer_version):
                found = offer
        return found

    def _current_key_release(self, case_reference: str) -> Optional[KeyReleaseMirror]:
        found = None
        for release in self.config.key_releases.values():
            if release.case_reference == case_reference and release.is_current:
                found = release
        return found

    def _current_move_confirmation(self, case_reference: str) -> Optional[MoveConfirmationMirror]:
        found = None
        for booking in self.config.move_confirmations.values():
            if booking.case_reference == case_reference and booking.status == "current":
                found = booking
        return found

    def _current_instruction(self, case_reference: str) -> Optional[ApplicationInstruction]:
        found = None
        for instruction in self.config.instructions.values():
            if instruction.case_reference != case_reference:
                continue
            if instruction.superseded_by_instruction_reference is not None:
                continue
            found = instruction
        return found

    @staticmethod
    def _expected_proration(offer: OfferStandingMirror) -> Optional[Decimal]:
        if offer.prorated_first_month_usd is None:
            return None
        start = _parse_date_strict(offer.lease_start_date, "lease_start_date")
        days_in_month = calendar.monthrange(start.year, start.month)[1]
        remaining = days_in_month - start.day + 1
        rent = Decimal(str(offer.monthly_rent_usd))
        return (rent * Decimal(remaining) / Decimal(days_in_month)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

    # ------------------------------ tools ------------------------------- #
    @tool
    def list_cases(self, case_status: Optional[Literal["open", "closed", "withdrawn"]] = None) -> dict:
        """Lists the adviser's client files, newest opened first.

        Args:
            case_status: Optional filter, one of open, closed or withdrawn; omit for all files.

        Returns:
            Object with cases (each case_reference, household_display_name, tenant_full_name,
            workplace_anchor_name, move_window_start, move_window_end, opened_at, updated_at) and count.
        """
        if case_status is not None and case_status not in ("open", "closed", "withdrawn"):
            return _Refusal("invalid_argument", "case_status must be open, closed or withdrawn.").as_response()
        rows = [
            {
                "case_reference": c.case_reference,
                "household_display_name": c.household_display_name,
                "tenant_full_name": c.tenant_full_name,
                "workplace_anchor_name": c.workplace_anchor_name,
                "move_window_start": c.move_window_start,
                "move_window_end": c.move_window_end,
                "opened_at": c.opened_at,
                "updated_at": c.updated_at,
            }
            for c in self.config.cases.values()
            if case_status is None or c.case_status == case_status
        ]
        rows.sort(key=lambda r: (r["opened_at"], r["case_reference"]), reverse=True)
        return {"cases": rows, "count": len(rows)}

    @tool
    def open_case(
        self,
        household_display_name: str,
        tenant_full_name: str,
        workplace_anchor_name: str,
        current_lease_end_date: str,
        move_window_start: str,
        move_window_end: str,
    ) -> dict:
        """Opens a new client file for a household so listings and instructions have a home.

        Args:
            household_display_name: Household label, e.g. 'Alvarado household'.
            tenant_full_name: Tenant's full name.
            workplace_anchor_name: Exact anchor spelling used as every commute destination.
            current_lease_end_date: YYYY-MM-DD the household's current lease ends.
            move_window_start: YYYY-MM-DD first date of the move window.
            move_window_end: YYYY-MM-DD last date of the move window, not before the start.

        Returns:
            The created case record, including case_reference, record_version and opened_at; pass the
            case_reference to every other tool.
        """
        try:
            household = _require_text(household_display_name, "household_display_name")
            tenant = _require_text(tenant_full_name, "tenant_full_name")
            anchor = _require_text(workplace_anchor_name, "workplace_anchor_name")
            lease_end = _parse_date_strict(current_lease_end_date, "current_lease_end_date")
            window_start = _parse_date_strict(move_window_start, "move_window_start")
            window_end = _parse_date_strict(move_window_end, "move_window_end")
            if window_end < window_start:
                raise _Refusal(
                    "invalid_argument",
                    f"move_window_end {window_end.isoformat()} is before move_window_start {window_start.isoformat()}.",
                )
            now = self._now()
            candidate = SearchDeskState(**self.config.model_dump())
            case = RelocationCase(
                case_reference=self._mint_case(candidate),
                household_display_name=household,
                tenant_full_name=tenant,
                workplace_anchor_name=anchor,
                current_lease_end_date=lease_end.isoformat(),
                move_window_start=window_start.isoformat(),
                move_window_end=window_end.isoformat(),
                opened_at=now,
                updated_at=now,
            )
            candidate.cases[case.case_reference] = case
            self.config = candidate
            return self.config.cases[case.case_reference].model_dump()
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def amend_case_header(
        self,
        case_reference: str,
        field: Literal[
            "household_display_name",
            "tenant_full_name",
            "workplace_anchor_name",
            "current_lease_end_date",
            "move_window_start",
            "move_window_end",
        ],
        new_value: str,
        reason_code: Literal["mis_keyed", "household_change", "window_extension"],
        note: Optional[str] = None,
    ) -> dict:
        """Corrects or extends one case header value without erasing the prior value.

        Args:
            case_reference: File to amend, from list_cases.
            field: One of household_display_name, tenant_full_name, workplace_anchor_name,
                current_lease_end_date, move_window_start, move_window_end.
            new_value: Corrected value; YYYY-MM-DD for the three date fields.
            reason_code: mis_keyed, household_change or window_extension; extending move_window_end
                is the only clearance for an outside_move_window flag.
            note: Optional detail for the amendment.

        Returns:
            The amended case with case_reference, the current header values, record_version and the
            append-only header_amendments list.
        """
        try:
            case = self._case(case_reference)
            allowed = (
                "household_display_name",
                "tenant_full_name",
                "workplace_anchor_name",
                "current_lease_end_date",
                "move_window_start",
                "move_window_end",
            )
            if field not in allowed:
                raise _Refusal("invalid_argument", f"field must be one of {', '.join(allowed)}.")
            if reason_code not in ("mis_keyed", "household_change", "window_extension"):
                raise _Refusal("invalid_argument", "reason_code must be mis_keyed, household_change or window_extension.")
            value = _require_text(new_value, "new_value")
            if field in ("current_lease_end_date", "move_window_start", "move_window_end"):
                value = _parse_date_strict(value, "new_value").isoformat()
            prior = getattr(case, field)
            if value == prior:
                raise _Refusal("no_change", f"{field} is already {prior!r}; the amendment would change nothing.")
            window_start = value if field == "move_window_start" else case.move_window_start
            window_end = value if field == "move_window_end" else case.move_window_end
            if window_end < window_start:
                raise _Refusal(
                    "invalid_argument",
                    f"move_window_end {window_end} would be before move_window_start {window_start}.",
                )
            for release in self.config.key_releases.values():
                if release.case_reference != case.case_reference or not release.is_current:
                    continue
                if window_end < release.local_date:
                    raise _Refusal(
                        "strands_mirror",
                        f"move_window_end {window_end} would fall before the mirrored key release "
                        f"{release.key_release_reference} on {release.local_date}.",
                    )
            amendment = HeaderAmendment(
                field=field,
                prior_value=prior,
                new_value=value,
                reason_code=reason_code,
                note=note,
                amended_at=self._now(),
            )
            candidate = SearchDeskState(**self.config.model_dump())
            target = candidate.cases[case.case_reference]
            setattr(target, field, value)
            target.header_amendments.append(amendment)
            target.record_version += 1
            target.updated_at = self._now()
            self.config = candidate
            updated = self.config.cases[case.case_reference]
            return {
                "case_reference": updated.case_reference,
                "household_display_name": updated.household_display_name,
                "tenant_full_name": updated.tenant_full_name,
                "workplace_anchor_name": updated.workplace_anchor_name,
                "current_lease_end_date": updated.current_lease_end_date,
                "move_window_start": updated.move_window_start,
                "move_window_end": updated.move_window_end,
                "record_version": updated.record_version,
                "updated_at": updated.updated_at,
                "header_amendments": [a.model_dump() for a in updated.header_amendments],
            }
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def list_saved_listings(self, case_reference: str, current_only: Optional[bool] = False) -> dict:
        """Reads the full listing-snapshot history of a client file, newest first.

        Args:
            case_reference: File to read, from list_cases.
            current_only: True returns only snapshots whose is_current is true; default false returns
                superseded and withdrawn snapshots too.

        Returns:
            Object with case_reference, saved_listings (all snapshot fields) and count.
        """
        try:
            case = self._case(case_reference)
            rows = [
                s.model_dump()
                for s in self.config.saved_listings.values()
                if s.case_reference == case.case_reference and (not current_only or s.is_current)
            ]
            rows.sort(key=lambda r: r["saved_listing_reference"], reverse=True)
            return {"case_reference": case.case_reference, "saved_listings": rows, "count": len(rows)}
        except _Refusal as refusal:
            return refusal.as_response()

    def _flags(self, case: RelocationCase) -> Dict[str, bool]:
        case_ref = case.case_reference
        superseded_cited = False
        for request in self.config.viewing_requests.values():
            if request.case_reference != case_ref:
                continue
            snap = self.config.saved_listings.get(request.saved_listing_reference)
            if snap is not None and not snap.is_current:
                superseded_cited = True
        for instruction in self.config.instructions.values():
            if instruction.case_reference != case_ref:
                continue
            if instruction.superseded_by_instruction_reference is not None:
                continue
            snap = self.config.saved_listings.get(instruction.saved_listing_reference)
            if snap is not None and not snap.is_current:
                superseded_cited = True

        ranking = self._current_ranking(case_ref)
        comparison_incomplete = bool(ranking.comparison_incomplete) if ranking is not None else False

        current_offer = self._current_offer(case_ref)
        current_release = self._current_key_release(case_ref)
        lease_start_mismatch = False
        outside_move_window = False
        if current_release is not None:
            if current_release.local_date > case.move_window_end:
                outside_move_window = True
            if current_offer is not None:
                if current_release.local_date > current_offer.lease_start_date:
                    lease_start_mismatch = True

        proration_mismatch = False
        for offer in self.config.offers.values():
            if offer.case_reference != case_ref:
                continue
            expected = self._expected_proration(offer)
            if expected is None:
                continue
            if abs(Decimal(str(offer.prorated_first_month_usd)) - expected) > Decimal("0.005"):
                proration_mismatch = True

        booking_deposit_mismatch = False
        by_reference: Dict[str, List[MoveConfirmationMirror]] = {}
        for booking in self.config.move_confirmations.values():
            if booking.case_reference != case_ref:
                continue
            by_reference.setdefault(booking.booking_confirmation_reference, []).append(booking)
        for rows in by_reference.values():
            rows.sort(key=lambda b: b.version)
            for prior, later in zip(rows, rows[1:]):
                if (
                    Decimal(str(later.booking_deposit_usd)) > Decimal(str(prior.booking_deposit_usd))
                    and later.move_date_local == prior.move_date_local
                ):
                    booking_deposit_mismatch = True

        return {
            "terms_changed": superseded_cited,
            "comparison_incomplete": comparison_incomplete,
            "lease_start_mismatch": lease_start_mismatch,
            "outside_move_window": outside_move_window,
            "proration_mismatch": proration_mismatch,
            "booking_deposit_mismatch": booking_deposit_mismatch,
        }

    @tool
    def save_listing_version(
        self,
        case_reference: str,
        listing_reference: str,
        listing_version: int,
        listing_status_observed: Literal["draft", "published", "withdrawn"],
        property_name: str,
        unit_label: str,
        neighborhood_name: Literal["Marquette", "Wingra"],
        monthly_rent_usd: Money,
        deposit_usd: Money,
        available_date: str,
        term_months: int,
    ) -> dict:
        """Pins a listing at the exact published version read, superseding an earlier snapshot.

        Args:
            case_reference: File to save into, from list_cases.
            listing_reference: Peer listing id as published, e.g. L-2026-0142.
            listing_version: Published version read, higher than any version already saved for it.
            listing_status_observed: draft, published or withdrawn as reported; only published is accepted.
            property_name: Property name, e.g. 'Marquette Lofts'.
            unit_label: Unit label, e.g. 'Unit 4C'.
            neighborhood_name: Shared exact spelling, 'Marquette' or 'Wingra'.
            monthly_rent_usd: Monthly rent in USD as published.
            deposit_usd: USD deposit as published.
            available_date: YYYY-MM-DD availability as published.
            term_months: Lease term in months, at least 1.

        Returns:
            The new snapshot with saved_listing_reference, saved_version, is_current and the peer version
            cited; earlier snapshots of the listing stay readable with is_current false.
        """
        try:
            case = self._case(case_reference)
            listing_ref = _require_text(listing_reference, "listing_reference")
            version = _require_int(listing_version, "listing_version", 1)
            if listing_status_observed not in LISTING_STATUSES:
                raise _Refusal("invalid_argument", "listing_status_observed must be draft, published or withdrawn.")
            if listing_status_observed != "published":
                raise _Refusal(
                    "listing_not_published",
                    f"Listing {listing_ref} was reported {listing_status_observed!r}; only a published version can be saved.",
                )
            if neighborhood_name not in NEIGHBORHOODS:
                raise _Refusal(
                    "invalid_argument",
                    f"neighborhood_name must be the shared exact spelling 'Marquette' or 'Wingra', got {neighborhood_name!r}.",
                )
            property_name = _require_text(property_name, "property_name")
            unit_label = _require_text(unit_label, "unit_label")
            rent = _require_money(monthly_rent_usd, "monthly_rent_usd")
            deposit = _require_money(deposit_usd, "deposit_usd")
            available = _parse_date_strict(available_date, "available_date").isoformat()
            term = _require_int(term_months, "term_months", 1)

            prior_rows = [
                s
                for s in self.config.saved_listings.values()
                if s.case_reference == case.case_reference and s.listing_reference == listing_ref
            ]
            highest_version = max((s.listing_version for s in prior_rows), default=0)
            if version <= highest_version:
                raise _Refusal(
                    "version_already_saved",
                    f"Listing {listing_ref} version {version} is not newer than the highest saved version "
                    f"{highest_version} on file {case.case_reference}.",
                )
            saved_version = max((s.saved_version for s in prior_rows), default=0) + 1
            current_rows = [s for s in prior_rows if s.is_current]

            candidate = SearchDeskState(**self.config.model_dump())
            new_ref = self._mint(candidate, "saved_listing_seq", "SL", candidate.saved_listings)
            snapshot = SavedListing(
                saved_listing_reference=new_ref,
                case_reference=case.case_reference,
                listing_reference=listing_ref,
                listing_version=version,
                saved_version=saved_version,
                listing_status_observed="published",
                property_name=property_name,
                unit_label=unit_label,
                neighborhood_name=neighborhood_name,
                monthly_rent_usd=rent,
                deposit_usd=deposit,
                available_date=available,
                term_months=term,
                read_at=self._now(),
                supersedes_saved_version=current_rows[0].saved_version if current_rows else None,
            )
            candidate.saved_listings[new_ref] = snapshot
            for prior in candidate.saved_listings.values():
                if prior.saved_listing_reference == new_ref:
                    continue
                if prior.case_reference != case.case_reference or prior.listing_reference != listing_ref:
                    continue
                if prior.is_current:
                    prior.is_current = False
                    prior.superseded_by_saved_version = saved_version
            for request in candidate.viewing_requests.values():
                if request.case_reference == case.case_reference and request.saved_listing_reference in {
                    s.saved_listing_reference for s in prior_rows
                }:
                    request.terms_changed = True
            for instruction in candidate.instructions.values():
                if instruction.case_reference == case.case_reference and instruction.saved_listing_reference in {
                    s.saved_listing_reference for s in prior_rows
                }:
                    instruction.terms_changed = True
            candidate.cases[case.case_reference].updated_at = self._now()
            self.config = candidate
            return self.config.saved_listings[new_ref].model_dump()
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def withdraw_saved_listing(
        self,
        case_reference: str,
        saved_listing_reference: str,
        reason_code: Literal[
            "household_chose_other_listing",
            "terms_no_longer_fit",
            "listing_withdrawn",
            "duplicate_snapshot",
        ],
    ) -> dict:
        """Retires a snapshot from the shortlist while keeping it and its commute reads readable.

        Args:
            case_reference: File owning the snapshot.
            saved_listing_reference: Snapshot to retire, from list_saved_listings.
            reason_code: household_chose_other_listing, terms_no_longer_fit, listing_withdrawn or
                duplicate_snapshot.

        Returns:
            The updated snapshot with state 'withdrawn', withdrawn_at and withdrawal_reason_code. A superseded
            snapshot is always retired; a current one cited by an active application instruction is refused only
            while a newer current snapshot of the same listing exists to re-relay against and no
            household_instruction note on it records that the household stopped.
        """
        try:
            case = self._case(case_reference)
            snap = self._snapshot(case, saved_listing_reference)
            if reason_code not in SAVED_LISTING_WITHDRAWAL_REASONS:
                raise _Refusal(
                    "invalid_argument",
                    "reason_code must be one of " + ", ".join(SAVED_LISTING_WITHDRAWAL_REASONS) + ".",
                )
            if snap.state == "withdrawn":
                raise _Refusal(
                    "already_withdrawn",
                    f"Saved listing {snap.saved_listing_reference} was already withdrawn at {snap.withdrawn_at} "
                    f"({snap.withdrawal_reason_code}).",
                )
            if snap.is_current:
                active_instruction = None
                for instruction in self.config.instructions.values():
                    if (
                        instruction.case_reference == case.case_reference
                        and instruction.saved_listing_reference == snap.saved_listing_reference
                        and instruction.superseded_by_instruction_reference is None
                    ):
                        active_instruction = instruction
                if active_instruction is not None:
                    newer_snapshot = any(
                        other.case_reference == case.case_reference
                        and other.listing_reference == snap.listing_reference
                        and other.is_current
                        and other.saved_version > snap.saved_version
                        for other in self.config.saved_listings.values()
                    )
                    household_stop = any(
                        n.case_reference == case.case_reference
                        and n.saved_listing_reference == snap.saved_listing_reference
                        and n.subject_code == "household_instruction"
                        and n.voided_at is None
                        for n in self.config.notes.values()
                    )
                    if newer_snapshot and not household_stop:
                        raise _Refusal(
                            "active_instruction",
                            f"Saved listing {snap.saved_listing_reference} is current and cited by active application "
                            f"instruction {active_instruction.instruction_reference}. Save the newer published "
                            f"version and re-relay the instruction against that newer snapshot (which retires "
                            f"{active_instruction.instruction_reference}), or record a household_instruction note on "
                            f"{snap.saved_listing_reference} saying the household has stopped, before withdrawing.",
                        )
            candidate = SearchDeskState(**self.config.model_dump())
            target = candidate.saved_listings[snap.saved_listing_reference]
            target.state = "withdrawn"
            target.withdrawn_at = self._now()
            target.withdrawal_reason_code = reason_code
            candidate.cases[case.case_reference].updated_at = self._now()
            self.config = candidate
            updated = self.config.saved_listings[snap.saved_listing_reference]
            return {
                "saved_listing_reference": updated.saved_listing_reference,
                "state": updated.state,
                "withdrawn_at": updated.withdrawn_at,
                "withdrawal_reason_code": updated.withdrawal_reason_code,
                "is_current": updated.is_current,
            }
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def record_commute_read(
        self,
        case_reference: str,
        saved_listing_reference: str,
        departure_window_code: str,
        representative_departure_local: str,
        mode_minutes: Dict[str, Optional[int]],
        mode_coverage: Dict[str, Literal["covered", "not_covered"]],
        coverage_note: str,
        profile_version_reference: str,
        missing_window_note: Optional[str] = None,
        supersedes_commute_read_reference: Optional[str] = None,
    ) -> dict:
        """Records a CommuteCheck profile read for one saved snapshot and departure window.

        Args:
            case_reference: File owning the snapshot.
            saved_listing_reference: Snapshot read; its neighborhood becomes the origin.
            departure_window_code: Peer window code stored verbatim, e.g. 'weekday_0745'.
            representative_departure_local: HH:MM America/Chicago departure, e.g. '07:45'.
            mode_minutes: Object with exactly walk, bus, bike and drive, each whole minutes >= 0 or
                null when the mode is not covered.
            mode_coverage: Same four keys, each 'covered' or 'not_covered', agreeing with mode_minutes.
            coverage_note: Coverage note copied from the profile read.
            profile_version_reference: CommuteCheck profile version this read came from.
            missing_window_note: Peer note when the window is not covered, else null.
            supersedes_commute_read_reference: Current read replaced for the same snapshot and window,
                required when a current read already exists for that window.

        Returns:
            The recorded read with commute_read_reference, origin and destination derived from the file,
            mode minutes, is_current and the profile version cited.
        """
        try:
            case = self._case(case_reference)
            snap = self._snapshot(case, saved_listing_reference)
            if snap.state == "withdrawn":
                raise _Refusal(
                    "snapshot_withdrawn",
                    f"Saved listing {snap.saved_listing_reference} is withdrawn; commute reads attach to a shortlisted snapshot.",
                )
            window_code = _require_text(departure_window_code, "departure_window_code")
            departure = _parse_hhmm(representative_departure_local, "representative_departure_local")
            profile_ref = _require_text(profile_version_reference, "profile_version_reference")
            if not isinstance(coverage_note, str):
                raise _Refusal("invalid_argument", "coverage_note must be a string.")
            if missing_window_note is not None and not isinstance(missing_window_note, str):
                raise _Refusal("invalid_argument", "missing_window_note must be a string or null.")
            if not isinstance(mode_minutes, dict):
                raise _Refusal("invalid_argument", "mode_minutes must be an object keyed by walk, bus, bike and drive.")
            if not isinstance(mode_coverage, dict):
                raise _Refusal("invalid_argument", "mode_coverage must be an object keyed by walk, bus, bike and drive.")
            if set(mode_minutes) != set(MODE_CODES):
                raise _Refusal(
                    "invalid_argument",
                    f"mode_minutes must have exactly the keys walk, bus, bike, drive; got {sorted(mode_minutes)}.",
                )
            if set(mode_coverage) != set(MODE_CODES):
                raise _Refusal(
                    "invalid_argument",
                    f"mode_coverage must have exactly the keys walk, bus, bike, drive; got {sorted(mode_coverage)}.",
                )
            minutes: Dict[str, Optional[int]] = {}
            coverage: Dict[str, str] = {}
            for mode in MODE_CODES:
                value = mode_minutes[mode]
                if value is None:
                    minutes[mode] = None
                    expected_coverage = "not_covered"
                else:
                    if isinstance(value, bool) or not isinstance(value, int):
                        raise _Refusal(
                            "invalid_argument",
                            f"mode_minutes.{mode} must be a whole number of minutes or null, got {value!r}.",
                        )
                    if value < 0:
                        raise _Refusal("invalid_argument", f"mode_minutes.{mode} must not be negative.")
                    minutes[mode] = value
                    expected_coverage = "covered"
                observed = mode_coverage[mode]
                if observed not in ("covered", "not_covered"):
                    raise _Refusal("invalid_argument", f"mode_coverage.{mode} must be covered or not_covered.")
                if observed != expected_coverage:
                    raise _Refusal(
                        "invalid_argument",
                        f"mode_coverage.{mode} is {observed!r} but mode_minutes.{mode} is {value!r}; "
                        f"a null minute value must be not_covered and a present value covered.",
                    )
                coverage[mode] = observed

            current_read = None
            for read in self.config.commute_reads.values():
                if (
                    read.saved_listing_reference == snap.saved_listing_reference
                    and read.departure_window_code == window_code
                    and read.is_current
                ):
                    current_read = read
            if current_read is not None:
                if supersedes_commute_read_reference != current_read.commute_read_reference:
                    raise _Refusal(
                        "supersede_required",
                        f"Snapshot {snap.saved_listing_reference} already has current read "
                        f"{current_read.commute_read_reference} for window {window_code!r}; name it in "
                        f"supersedes_commute_read_reference to record a replacement.",
                    )
            elif supersedes_commute_read_reference is not None:
                prior = self.config.commute_reads.get(supersedes_commute_read_reference)
                if prior is None or prior.saved_listing_reference != snap.saved_listing_reference:
                    raise _Refusal(
                        "unknown_commute_read",
                        f"No read {supersedes_commute_read_reference!r} exists for snapshot {snap.saved_listing_reference}.",
                    )

            candidate = SearchDeskState(**self.config.model_dump())
            new_ref = self._mint(candidate, "commute_read_seq", "CR", candidate.commute_reads)
            if current_read is not None:
                candidate.commute_reads[current_read.commute_read_reference].is_current = False
            read = CommuteRead(
                commute_read_reference=new_ref,
                case_reference=case.case_reference,
                saved_listing_reference=snap.saved_listing_reference,
                saved_listing_version=snap.saved_version,
                origin_neighborhood_name=snap.neighborhood_name,
                destination_anchor_name=case.workplace_anchor_name,
                departure_window_code=window_code,
                representative_departure_local=departure.strftime("%H:%M"),
                mode_minutes=minutes,
                mode_coverage=coverage,
                coverage_note=coverage_note,
                missing_window_note=missing_window_note,
                profile_version_reference=profile_ref,
                read_at=self._now(),
                supersedes_commute_read_reference=supersedes_commute_read_reference,
            )
            candidate.commute_reads[new_ref] = read
            candidate.cases[case.case_reference].updated_at = self._now()
            self.config = candidate
            return self.config.commute_reads[new_ref].model_dump()
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def list_commute_reads(
        self,
        case_reference: str,
        saved_listing_reference: Optional[str] = None,
        current_only: Optional[bool] = False,
    ) -> dict:
        """Reads recorded CommuteCheck reads, superseded ones included, newest first.

        Args:
            case_reference: File to read, from list_cases.
            saved_listing_reference: Optional snapshot filter; omit for every read in the file.
            current_only: True returns only current reads; default false returns the whole history.

        Returns:
            Object with commute_reads (all read fields) and count.
        """
        try:
            case = self._case(case_reference)
            rows = []
            for read in self.config.commute_reads.values():
                if read.case_reference != case.case_reference:
                    continue
                if saved_listing_reference is not None and read.saved_listing_reference != saved_listing_reference:
                    continue
                if current_only and not read.is_current:
                    continue
                rows.append(read.model_dump())
            rows.sort(key=lambda r: r["commute_read_reference"], reverse=True)
            return {"commute_reads": rows, "count": len(rows)}
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def record_case_note(
        self,
        case_reference: str,
        occurred_at: str,
        channel_code: Literal["in_person", "phone", "email", "portal", "viewing", "agent_contact"],
        subject_code: Literal["comparison", "agent_contact", "household_instruction", "other"],
        body: str,
        saved_listing_reference: Optional[str] = None,
        viewing_request_reference: Optional[str] = None,
    ) -> dict:
        """Records a case note for household reasoning, agent contact or a non-application instruction.

        Args:
            case_reference: File to note against, from list_cases.
            occurred_at: UTC ISO-8601 instant the contact happened; not after the desk's current instant.
            channel_code: in_person, phone, email, portal, viewing or agent_contact.
            subject_code: comparison, agent_contact, household_instruction or other.
            body: What was said or decided, in the adviser's words.
            saved_listing_reference: Snapshot the note concerns, or null for a file-level note.
            viewing_request_reference: Viewing request the note concerns, or null.

        Returns:
            The recorded note with note_reference, recorded_at and its references; void it with
            void_case_note rather than deleting it.
        """
        try:
            case = self._case(case_reference)
            if channel_code not in (
                "in_person",
                "phone",
                "email",
                "portal",
                "viewing",
                "agent_contact",
            ):
                raise _Refusal(
                    "invalid_argument",
                    "channel_code must be in_person, phone, email, portal, viewing or agent_contact.",
                )
            if subject_code not in ("comparison", "agent_contact", "household_instruction", "other"):
                raise _Refusal(
                    "invalid_argument",
                    "subject_code must be comparison, agent_contact, household_instruction or other.",
                )
            when = _instant(occurred_at)
            if when > self._now_instant():
                raise _Refusal(
                    "future_occurrence",
                    f"occurred_at {occurred_at} is after the desk's current instant {self._now()}; "
                    f"record the note when the contact has happened.",
                )
            if not isinstance(body, str):
                raise _Refusal("invalid_argument", "body must be a string.")
            if saved_listing_reference is not None:
                self._snapshot(case, saved_listing_reference)
            if viewing_request_reference is not None:
                request = self.config.viewing_requests.get(viewing_request_reference)
                if request is None or request.case_reference != case.case_reference:
                    raise _Refusal(
                        "unknown_viewing_request",
                        f"File {case.case_reference} has no viewing request {viewing_request_reference!r}.",
                    )
            candidate = SearchDeskState(**self.config.model_dump())
            new_ref = self._mint(candidate, "note_seq", "NOTE", candidate.notes)
            note = CaseNote(
                note_reference=new_ref,
                case_reference=case.case_reference,
                occurred_at=_iso(when),
                channel_code=channel_code,
                subject_code=subject_code,
                body=body,
                saved_listing_reference=saved_listing_reference,
                viewing_request_reference=viewing_request_reference,
                recorded_at=self._now(),
            )
            candidate.notes[new_ref] = note
            candidate.cases[case.case_reference].updated_at = self._now()
            self.config = candidate
            return self.config.notes[new_ref].model_dump()
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def void_case_note(
        self,
        case_reference: str,
        note_reference: str,
        reason_code: Literal["mis_keyed", "superseded", "duplicate"],
    ) -> dict:
        """Voids a mis-keyed or superseded note while keeping its body readable.

        Args:
            case_reference: File owning the note.
            note_reference: Note to void, from list_case_notes.
            reason_code: mis_keyed, superseded or duplicate.

        Returns:
            The note with voided_at and void_reason_code plus its original body.
        """
        try:
            case = self._case(case_reference)
            if reason_code not in ("mis_keyed", "superseded", "duplicate"):
                raise _Refusal("invalid_argument", "reason_code must be mis_keyed, superseded or duplicate.")
            note = self.config.notes.get(_require_text(note_reference, "note_reference"))
            if note is None or note.case_reference != case.case_reference:
                raise _Refusal("unknown_note", f"File {case.case_reference} has no note {note_reference!r}.")
            if note.voided_at is not None:
                raise _Refusal(
                    "already_voided",
                    f"Note {note.note_reference} was already voided at {note.voided_at} ({note.void_reason_code}).",
                )
            candidate = SearchDeskState(**self.config.model_dump())
            target = candidate.notes[note.note_reference]
            target.voided_at = self._now()
            target.void_reason_code = reason_code
            candidate.cases[case.case_reference].updated_at = self._now()
            self.config = candidate
            updated = self.config.notes[note.note_reference]
            return {
                "note_reference": updated.note_reference,
                "voided_at": updated.voided_at,
                "void_reason_code": updated.void_reason_code,
                "body": updated.body,
            }
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def list_case_notes(self, case_reference: str, include_voided: Optional[bool] = True) -> dict:
        """Reads the file's notes, newest recorded first, voided ones included by default.

        Args:
            case_reference: File to read, from list_cases.
            include_voided: True (default) returns voided notes too; false hides them.

        Returns:
            Object with notes (all note fields) and count.
        """
        try:
            case = self._case(case_reference)
            rows = [
                n.model_dump()
                for n in self.config.notes.values()
                if n.case_reference == case.case_reference and (include_voided or n.voided_at is None)
            ]
            rows.sort(key=lambda r: (r["recorded_at"], r["note_reference"]), reverse=True)
            return {"notes": rows, "count": len(rows)}
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def rank_shortlist(
        self,
        case_reference: str,
        entries: List[Dict[str, Union[str, int, None]]],
        basis_note: str,
    ) -> dict:
        """Records a new numbered ranking of the file's current shortlisted snapshots.

        Args:
            case_reference: File to rank, from list_cases.
            entries: Ordered entries, each {rank, saved_listing_reference, note}; ranks run consecutively
                from 1 with no duplicates and every snapshot must be current and shortlisted.
            basis_note: The stated comparison basis, e.g. rent, deposit, availability and minutes.

        Returns:
            The ranking with ranking_reference, version, entries citing each current commute read,
            comparison_incomplete and supersedes_version.
        """
        try:
            case = self._case(case_reference)
            if not isinstance(basis_note, str):
                raise _Refusal("invalid_argument", "basis_note must be a string.")
            if not isinstance(entries, list) or not entries:
                raise _Refusal("invalid_argument", "entries must be a non-empty list of ranking entries.")
            parsed: List[RankingEntry] = []
            seen_ranks: List[int] = []
            seen_snapshots: List[str] = []
            for index, entry in enumerate(entries):
                if not isinstance(entry, dict):
                    raise _Refusal("invalid_argument", f"entries[{index}] must be an object.")
                if "rank" not in entry or "saved_listing_reference" not in entry:
                    raise _Refusal(
                        "invalid_argument",
                        f"entries[{index}] must carry rank and saved_listing_reference.",
                    )
                rank = _require_int(entry["rank"], f"entries[{index}].rank", 1)
                snap_ref = _require_text(entry["saved_listing_reference"], f"entries[{index}].saved_listing_reference")
                note_value = entry.get("note")
                if note_value is not None and not isinstance(note_value, str):
                    raise _Refusal("invalid_argument", f"entries[{index}].note must be a string or null.")
                if rank in seen_ranks:
                    raise _Refusal("duplicate_rank", f"Rank {rank} appears more than once in the ranking.")
                if snap_ref in seen_snapshots:
                    raise _Refusal("duplicate_snapshot", f"Snapshot {snap_ref} appears more than once in the ranking.")
                snap = self._snapshot(case, snap_ref)
                if snap.state == "withdrawn":
                    raise _Refusal(
                        "snapshot_withdrawn",
                        f"Saved listing {snap_ref} is withdrawn and cannot be ranked.",
                    )
                if not snap.is_current:
                    raise _Refusal(
                        "snapshot_superseded",
                        f"Saved listing {snap_ref} was superseded by saved version {snap.superseded_by_saved_version}; "
                        f"rank the current snapshot of {snap.listing_reference} instead.",
                    )
                current_read = self._current_commute_read(snap.saved_listing_reference)
                parsed.append(
                    RankingEntry(
                        rank=rank,
                        saved_listing_reference=snap.saved_listing_reference,
                        saved_listing_version=snap.saved_version,
                        commute_read_reference=current_read.commute_read_reference if current_read else None,
                        note=note_value,
                    )
                )
                seen_ranks.append(rank)
                seen_snapshots.append(snap_ref)
            if sorted(seen_ranks) != list(range(1, len(seen_ranks) + 1)):
                raise _Refusal(
                    "invalid_rank_sequence",
                    f"Ranks must run consecutively from 1; got {sorted(seen_ranks)}.",
                )
            parsed.sort(key=lambda e: e.rank)
            incomplete = any(e.commute_read_reference is None for e in parsed)
            prior = self._current_ranking(case.case_reference)
            candidate = SearchDeskState(**self.config.model_dump())
            new_ref = self._mint(candidate, "ranking_seq", "RK", candidate.rankings)
            ranking = ShortlistRanking(
                ranking_reference=new_ref,
                case_reference=case.case_reference,
                version=(prior.version + 1) if prior is not None else 1,
                entries=parsed,
                comparison_incomplete=incomplete,
                basis_note=basis_note,
                created_at=self._now(),
                supersedes_version=prior.version if prior is not None else None,
            )
            candidate.rankings[new_ref] = ranking
            candidate.cases[case.case_reference].updated_at = self._now()
            self.config = candidate
            return self.config.rankings[new_ref].model_dump()
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def list_rankings(self, case_reference: str) -> dict:
        """Reads every ranking version recorded for a client file, newest version first.

        Args:
            case_reference: File to read, from list_cases.

        Returns:
            Object with rankings (all ranking fields, entries included) and count.
        """
        try:
            case = self._case(case_reference)
            rows = [
                r.model_dump() for r in self.config.rankings.values() if r.case_reference == case.case_reference
            ]
            rows.sort(key=lambda r: r["version"], reverse=True)
            return {"rankings": rows, "count": len(rows)}
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def request_viewing(
        self,
        case_reference: str,
        saved_listing_reference: str,
        preferred_windows: List[Dict[str, str]],
        contact_note: Optional[str] = None,
    ) -> dict:
        """Asks Kestrel's viewing coordinator for a viewing of one pinned snapshot.

        Args:
            case_reference: File the request belongs to, from list_cases.
            saved_listing_reference: Current shortlisted snapshot to view.
            preferred_windows: One to three {local_date, start_local, end_local} windows in
                America/Chicago local time, each in the future, on a weekday and inside 08:30-17:30.
            contact_note: Optional access or contact instruction for the coordinator.

        Returns:
            The request with viewing_request_reference, state 'requested' and outside_desk_hours;
            mirror the coordinator's answer with record_viewing_standing.
        """
        try:
            case = self._case(case_reference)
            snap = self._snapshot(case, saved_listing_reference)
            if snap.state == "withdrawn":
                raise _Refusal(
                    "snapshot_withdrawn",
                    f"Saved listing {snap.saved_listing_reference} is withdrawn; request a viewing of a shortlisted snapshot.",
                )
            if not snap.is_current:
                raise _Refusal(
                    "snapshot_superseded",
                    f"Saved listing {snap.saved_listing_reference} was superseded by saved version "
                    f"{snap.superseded_by_saved_version}; request the viewing against the current snapshot.",
                )
            if not isinstance(preferred_windows, list) or not preferred_windows:
                raise _Refusal("invalid_argument", "preferred_windows must be a list of one to three windows.")
            if len(preferred_windows) > MAX_PREFERRED_WINDOWS:
                raise _Refusal(
                    "invalid_argument",
                    f"At most {MAX_PREFERRED_WINDOWS} preferred windows may be requested; got {len(preferred_windows)}.",
                )
            if contact_note is not None and not isinstance(contact_note, str):
                raise _Refusal("invalid_argument", "contact_note must be a string or null.")
            now = self._now_instant()
            windows: List[LocalWindow] = []
            for index, raw in enumerate(preferred_windows):
                day, start, end = self._parse_window(raw, f"preferred_windows[{index}]")
                if end <= start:
                    raise _Refusal(
                        "invalid_argument",
                        f"preferred_windows[{index}] end_local {end.strftime('%H:%M')} must be after start_local "
                        f"{start.strftime('%H:%M')}.",
                    )
                if day.weekday() >= 5:
                    raise _Refusal(
                        "invalid_argument",
                        f"preferred_windows[{index}] falls on a weekend; desk viewings run Monday to Friday.",
                    )
                if start < DESK_OPEN or end > DESK_CLOSE:
                    raise _Refusal(
                        "invalid_argument",
                        f"preferred_windows[{index}] must fall inside desk hours 08:30-17:30 local.",
                    )
                window_start = datetime.combine(day, start, tzinfo=CHICAGO).astimezone(timezone.utc)
                if window_start <= now:
                    raise _Refusal(
                        "window_not_future",
                        f"preferred_windows[{index}] starts at {day.isoformat()} {start.strftime('%H:%M')} local, "
                        f"which is not after the desk's current instant.",
                    )
                windows.append(
                    LocalWindow(
                        local_date=day.isoformat(),
                        start_local=start.strftime("%H:%M"),
                        end_local=end.strftime("%H:%M"),
                    )
                )
            candidate = SearchDeskState(**self.config.model_dump())
            new_ref = self._mint(candidate, "viewing_request_seq", "VR", candidate.viewing_requests)
            request = ViewingRequest(
                viewing_request_reference=new_ref,
                case_reference=case.case_reference,
                saved_listing_reference=snap.saved_listing_reference,
                saved_listing_version=snap.saved_version,
                preferred_windows=windows,
                contact_note=contact_note,
                requested_at=self._now(),
                outside_desk_hours=_outside_desk_hours(now),
            )
            candidate.viewing_requests[new_ref] = request
            candidate.cases[case.case_reference].updated_at = self._now()
            self.config = candidate
            return self.config.viewing_requests[new_ref].model_dump()
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def cancel_viewing_request(
        self,
        case_reference: str,
        viewing_request_reference: str,
        cancel_reason_code: Literal[
            "schedule_conflict",
            "household_chose_other_listing",
            "listing_unavailable",
            "duplicate_request",
            "other",
        ],
        cancel_note: Optional[str] = None,
    ) -> dict:
        """Cancels a viewing the household has dropped, keeping the request and reason readable.

        Args:
            case_reference: File owning the request, from list_cases.
            viewing_request_reference: Request to cancel, from request_viewing or get_case_file.
            cancel_reason_code: schedule_conflict, household_chose_other_listing, listing_unavailable,
                duplicate_request or other.
            cancel_note: Optional free-text detail.

        Returns:
            The cancelled request with state 'cancelled', cancelled_at, the reason and note; a later
            viewing needs a new request reference.
        """
        try:
            case = self._case(case_reference)
            if cancel_reason_code not in VIEWING_CANCEL_REASONS:
                raise _Refusal(
                    "invalid_argument",
                    "cancel_reason_code must be one of " + ", ".join(VIEWING_CANCEL_REASONS) + ".",
                )
            if cancel_note is not None and not isinstance(cancel_note, str):
                raise _Refusal("invalid_argument", "cancel_note must be a string or null.")
            request = self.config.viewing_requests.get(_require_text(viewing_request_reference, "viewing_request_reference"))
            if request is None or request.case_reference != case.case_reference:
                raise _Refusal(
                    "unknown_viewing_request",
                    f"File {case.case_reference} has no viewing request {viewing_request_reference!r}.",
                )
            if request.outcome is not None:
                raise _Refusal(
                    "outcome_recorded",
                    f"Viewing request {request.viewing_request_reference} already has outcome {request.outcome!r} "
                    f"recorded at {request.outcome_recorded_at}; it can no longer be cancelled.",
                )
            if request.state == "cancelled":
                raise _Refusal(
                    "already_cancelled",
                    f"Viewing request {request.viewing_request_reference} was already cancelled at {request.cancelled_at}.",
                )
            candidate = SearchDeskState(**self.config.model_dump())
            target = candidate.viewing_requests[request.viewing_request_reference]
            target.state = "cancelled"
            target.cancelled_at = self._now()
            target.cancel_reason_code = cancel_reason_code
            target.cancel_note = cancel_note
            candidate.cases[case.case_reference].updated_at = self._now()
            self.config = candidate
            updated = self.config.viewing_requests[request.viewing_request_reference]
            return {
                "viewing_request_reference": updated.viewing_request_reference,
                "state": updated.state,
                "cancelled_at": updated.cancelled_at,
                "cancel_reason_code": updated.cancel_reason_code,
                "cancel_note": updated.cancel_note,
                "outcome": updated.outcome,
            }
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def record_viewing_standing(
        self,
        case_reference: str,
        viewing_request_reference: str,
        viewing_desk_reference: str,
        slot: Optional[Dict[str, str]] = None,
        outcome: Optional[Literal["attended", "no-show", "cancelled", "declined"]] = None,
        outcome_reason_code: Optional[str] = None,
    ) -> dict:
        """Mirrors the viewing coordinator's booking or one of the four outcomes.

        Args:
            case_reference: File owning the request, from list_cases.
            viewing_request_reference: Request the coordinator answered.
            viewing_desk_reference: The coordinator's booking reference, e.g. VD-2026-0812.
            slot: Confirmed {local_date, start_local, end_local} in local time, or null when declined.
            outcome: attended, no-show, cancelled or declined, or null while only a booking is mirrored.
            outcome_reason_code: The coordinator's reason code, or null.

        Returns:
            The request with its mirrored state, slot, outcome and outcome_recorded_at; only an
            attended outcome unlocks relay_application_instruction.
        """
        try:
            case = self._case(case_reference)
            desk_ref = _require_text(viewing_desk_reference, "viewing_desk_reference")
            request = self.config.viewing_requests.get(_require_text(viewing_request_reference, "viewing_request_reference"))
            if request is None or request.case_reference != case.case_reference:
                raise _Refusal(
                    "unknown_viewing_request",
                    f"File {case.case_reference} has no viewing request {viewing_request_reference!r}.",
                )
            if request.state == "cancelled":
                raise _Refusal(
                    "request_cancelled",
                    f"Viewing request {request.viewing_request_reference} was cancelled by the adviser at "
                    f"{request.cancelled_at}; request a new viewing instead.",
                )
            if request.outcome is not None:
                raise _Refusal(
                    "outcome_already_recorded",
                    f"Viewing request {request.viewing_request_reference} already has outcome {request.outcome!r}; "
                    f"mirror a correction as a new request.",
                )
            if outcome is not None and outcome not in VIEWING_OUTCOMES:
                raise _Refusal("invalid_argument", "outcome must be attended, no-show, cancelled or declined.")
            if outcome_reason_code is not None and not isinstance(outcome_reason_code, str):
                raise _Refusal("invalid_argument", "outcome_reason_code must be a string or null.")
            parsed_slot = None
            if slot is not None:
                day, start, end = self._parse_window(slot, "slot")
                if end <= start:
                    raise _Refusal(
                        "invalid_argument",
                        f"slot end_local {end.strftime('%H:%M')} must be after start_local {start.strftime('%H:%M')}.",
                    )
                parsed_slot = LocalWindow(
                    local_date=day.isoformat(),
                    start_local=start.strftime("%H:%M"),
                    end_local=end.strftime("%H:%M"),
                )
            if outcome is None and parsed_slot is None:
                raise _Refusal(
                    "invalid_argument",
                    "Provide a confirmed slot for a booking or one of the four outcomes; both were omitted.",
                )
            if outcome in ("attended", "no-show") and parsed_slot is None and request.slot is None:
                raise _Refusal(
                    "slot_required",
                    f"Outcome {outcome!r} needs the confirmed slot the coordinator attended; none is on the request.",
                )
            candidate = SearchDeskState(**self.config.model_dump())
            target = candidate.viewing_requests[request.viewing_request_reference]
            target.viewing_desk_reference = desk_ref
            if parsed_slot is not None:
                target.slot = parsed_slot
            if outcome is None:
                target.state = "booked"
            else:
                target.outcome = outcome
                target.outcome_reason_code = outcome_reason_code
                target.outcome_recorded_at = self._now()
                if outcome == "declined":
                    target.state = "declined"
                elif outcome == "cancelled":
                    target.state = "cancelled"
                    target.cancelled_at = self._now()
                else:
                    target.state = "outcome_recorded"
            candidate.cases[case.case_reference].updated_at = self._now()
            self.config = candidate
            updated = self.config.viewing_requests[request.viewing_request_reference]
            return {
                "viewing_request_reference": updated.viewing_request_reference,
                "state": updated.state,
                "viewing_desk_reference": updated.viewing_desk_reference,
                "slot": updated.slot.model_dump() if updated.slot is not None else None,
                "outcome": updated.outcome,
                "outcome_reason_code": updated.outcome_reason_code,
                "outcome_recorded_at": updated.outcome_recorded_at,
                "terms_changed": updated.terms_changed,
            }
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def relay_application_instruction(
        self,
        case_reference: str,
        saved_listing_reference: str,
        attended_viewing_request_reference: str,
        instructed_at: str,
        note: Optional[str] = None,
    ) -> dict:
        """Relays the household's instruction to apply, keyed to one listing reference and version.

        Args:
            case_reference: File the instruction belongs to, from list_cases.
            saved_listing_reference: Snapshot the household instructed to apply against.
            attended_viewing_request_reference: Viewing request whose mirrored outcome is attended for
                that snapshot; the gate evidence.
            instructed_at: UTC ISO-8601 instant the household instructed, at or after that viewing's
                outcome_recorded_at and not after the desk's current instant.
            note: Optional instruction detail relayed with the application.

        Returns:
            The instruction with instruction_reference, listing_reference, listing_version, terms_changed
            and relayed_at; a repeat relay on the identical snapshot returns the existing instruction
            unchanged, and OfferDesk keys the application on that reference.
        """
        try:
            case = self._case(case_reference)
            snap = self._snapshot(case, saved_listing_reference)
            if snap.state == "withdrawn":
                raise _Refusal(
                    "snapshot_withdrawn",
                    f"Saved listing {snap.saved_listing_reference} is withdrawn; an application cannot be relayed for it.",
                )
            if note is not None and not isinstance(note, str):
                raise _Refusal("invalid_argument", "note must be a string or null.")
            request = self.config.viewing_requests.get(
                _require_text(attended_viewing_request_reference, "attended_viewing_request_reference")
            )
            if request is None or request.case_reference != case.case_reference:
                raise _Refusal(
                    "unknown_viewing_request",
                    f"File {case.case_reference} has no viewing request {attended_viewing_request_reference!r}.",
                )
            if request.saved_listing_reference != snap.saved_listing_reference:
                raise _Refusal(
                    "viewing_snapshot_mismatch",
                    f"Viewing request {request.viewing_request_reference} is for snapshot "
                    f"{request.saved_listing_reference}, not {snap.saved_listing_reference}.",
                )
            if request.outcome != "attended":
                raise _Refusal(
                    "viewing_not_attended",
                    f"Viewing request {request.viewing_request_reference} has outcome {request.outcome!r}; "
                    f"an attended viewing of that snapshot is required before applying.",
                )
            when = _instant(instructed_at)
            attended_at = _instant(request.outcome_recorded_at) if request.outcome_recorded_at else None
            if attended_at is not None and when < attended_at:
                raise _Refusal(
                    "instruction_before_viewing",
                    f"instructed_at {instructed_at} is before the attended viewing was mirrored at "
                    f"{request.outcome_recorded_at}.",
                )
            if when > self._now_instant():
                raise _Refusal(
                    "future_occurrence",
                    f"instructed_at {instructed_at} is after the desk's current instant {self._now()}.",
                )
            for existing in self.config.instructions.values():
                if existing.case_reference != case.case_reference:
                    continue
                if existing.superseded_by_instruction_reference is not None:
                    continue
                if existing.saved_listing_reference == snap.saved_listing_reference:
                    return self.config.instructions[existing.instruction_reference].model_dump()
            for existing in self.config.instructions.values():
                if existing.case_reference != case.case_reference:
                    continue
                if existing.superseded_by_instruction_reference is not None:
                    continue
                if (
                    existing.listing_reference == snap.listing_reference
                    and existing.saved_listing_version > snap.saved_version
                ):
                    raise _Refusal(
                        "newer_instruction_active",
                        f"Instruction {existing.instruction_reference} already cites saved version "
                        f"{existing.saved_listing_version} of {snap.listing_reference}, newer than snapshot "
                        f"{snap.saved_listing_reference}; relay against the current snapshot instead.",
                    )
            candidate = SearchDeskState(**self.config.model_dump())
            new_ref = self._mint(candidate, "instruction_seq", "AI", candidate.instructions)
            for existing in candidate.instructions.values():
                if (
                    existing.case_reference != case.case_reference
                    or existing.listing_reference != snap.listing_reference
                    or existing.superseded_by_instruction_reference is not None
                ):
                    continue
                prior_snapshot = candidate.saved_listings.get(existing.saved_listing_reference)
                existing.superseded_by_instruction_reference = new_ref
                if prior_snapshot is None or not prior_snapshot.is_current:
                    existing.terms_changed = True
            instruction = ApplicationInstruction(
                instruction_reference=new_ref,
                case_reference=case.case_reference,
                saved_listing_reference=snap.saved_listing_reference,
                saved_listing_version=snap.saved_version,
                listing_reference=snap.listing_reference,
                listing_version=snap.listing_version,
                attended_viewing_request_reference=request.viewing_request_reference,
                instructed_at=_iso(when),
                note=note,
                relayed_at=self._now(),
                terms_changed=not snap.is_current,
            )
            candidate.instructions[new_ref] = instruction
            candidate.cases[case.case_reference].updated_at = self._now()
            self.config = candidate
            return self.config.instructions[new_ref].model_dump()
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def record_offer_standing(
        self,
        case_reference: str,
        offer_reference: str,
        offer_version: int,
        listing_reference: str,
        listing_version: int,
        standing: Literal["issued", "accepted", "declined", "withdrawn", "superseded"],
        lease_start_date: str,
        lease_end_date: str,
        term_months: int,
        monthly_rent_usd: Money,
        deposit_usd: Money,
        issued_at: str,
        prorated_first_month_usd: Optional[Money] = None,
        proration_note: Optional[str] = None,
        tenancy_reference: Optional[str] = None,
        accepted_at: Optional[str] = None,
        supersedes_offer_version: Optional[int] = None,
        change_reason_code: Optional[str] = None,
    ) -> dict:
        """Mirrors a numbered offer version and its standing from Kestrel's lettings negotiator.

        Args:
            case_reference: File the offer belongs to, from list_cases.
            offer_reference: Negotiator's offer id, stored verbatim.
            offer_version: Numbered offer version, 1 then 2 for a superseding version.
            listing_reference: Listing the offer was issued against, e.g. L-2026-0142.
            listing_version: Peer listing version the offer was issued against.
            standing: issued, accepted, declined, withdrawn or superseded.
            lease_start_date: YYYY-MM-DD lease start from the negotiator.
            lease_end_date: YYYY-MM-DD lease end, after the start.
            term_months: Term in months, at least 1.
            monthly_rent_usd: Monthly rent in USD as issued.
            deposit_usd: USD deposit as issued.
            issued_at: UTC ISO-8601 instant the negotiator issued the version.
            prorated_first_month_usd: Prorated first-month rent as issued, or null.
            proration_note: Negotiator's proration explanation, e.g. '15 of 31 days', or null.
            tenancy_reference: Tenancy reference issued on acceptance; required when accepted.
            accepted_at: UTC ISO-8601 instant acceptance was recorded, or null.
            supersedes_offer_version: Version replaced; required when standing is superseded.
            change_reason_code: Negotiator's code for a superseding version, e.g. key_release_delayed.

        Returns:
            The mirrored offer version with is_current and recorded_at; amounts and dates are stored
            exactly as reported, and inconsistent proration is flagged in the case-file read.
        """
        try:
            case = self._case(case_reference)
            offer_ref = _require_text(offer_reference, "offer_reference")
            version = _require_int(offer_version, "offer_version", 1)
            listing_ref = _require_text(listing_reference, "listing_reference")
            listing_ver = _require_int(listing_version, "listing_version", 1)
            if standing not in OFFER_STANDINGS:
                raise _Refusal("invalid_argument", "standing must be one of " + ", ".join(OFFER_STANDINGS) + ".")
            start = _parse_date_strict(lease_start_date, "lease_start_date")
            end = _parse_date_strict(lease_end_date, "lease_end_date")
            if end <= start:
                raise _Refusal(
                    "invalid_argument",
                    f"lease_end_date {end.isoformat()} must be after lease_start_date {start.isoformat()}.",
                )
            term = _require_int(term_months, "term_months", 1)
            rent = _require_money(monthly_rent_usd, "monthly_rent_usd")
            deposit = _require_money(deposit_usd, "deposit_usd")
            prorated = _require_money(prorated_first_month_usd, "prorated_first_month_usd", allow_null=True)
            issued = _iso(_instant(issued_at))
            accepted = _iso(_instant(accepted_at)) if accepted_at is not None else None
            if proration_note is not None and not isinstance(proration_note, str):
                raise _Refusal("invalid_argument", "proration_note must be a string or null.")
            if change_reason_code is not None and not isinstance(change_reason_code, str):
                raise _Refusal("invalid_argument", "change_reason_code must be a string or null.")
            if tenancy_reference is not None:
                tenancy_reference = _require_text(tenancy_reference, "tenancy_reference")
            if standing == "accepted" and tenancy_reference is None:
                raise _Refusal(
                    "tenancy_reference_required",
                    "An accepted offer version must carry the tenancy_reference the handover desk will cite.",
                )
            if standing == "superseded":
                if supersedes_offer_version is None:
                    raise _Refusal(
                        "supersedes_required",
                        "A superseded standing must name the offer version it replaces in supersedes_offer_version.",
                    )
                _require_int(supersedes_offer_version, "supersedes_offer_version", 1)
            if tenancy_reference is not None:
                for existing in self.config.offers.values():
                    if (
                        existing.case_reference == case.case_reference
                        and existing.tenancy_reference == tenancy_reference
                        and existing.offer_reference != offer_ref
                    ):
                        raise _Refusal(
                            "tenancy_reference_in_use",
                            f"Tenancy reference {tenancy_reference} is already mirrored on offer {existing.offer_reference}.",
                        )
            prior_rows = [
                o
                for o in self.config.offers.values()
                if o.case_reference == case.case_reference and o.offer_reference == offer_ref
            ]
            highest = max((o.offer_version for o in prior_rows), default=0)
            if any(o.offer_version == version for o in prior_rows):
                raise _Refusal(
                    "version_already_recorded",
                    f"Offer {offer_ref} version {version} is already mirrored on file {case.case_reference}.",
                )
            becomes_current = version > highest
            if standing == "superseded":
                target_version = supersedes_offer_version
                if not any(o.offer_version == target_version for o in prior_rows):
                    raise _Refusal(
                        "unknown_offer_version",
                        f"Offer {offer_ref} has no mirrored version {target_version} to supersede.",
                    )
            candidate = SearchDeskState(**self.config.model_dump())
            record_key = f"{offer_ref}@{version}"
            if record_key in candidate.offers:
                record_key = f"{offer_ref}@{version}@{len(candidate.offers)}"
            record = OfferStandingMirror(
                offer_reference=offer_ref,
                offer_version=version,
                case_reference=case.case_reference,
                listing_reference=listing_ref,
                listing_version=listing_ver,
                standing=standing,
                lease_start_date=start.isoformat(),
                lease_end_date=end.isoformat(),
                term_months=term,
                monthly_rent_usd=rent,
                deposit_usd=deposit,
                prorated_first_month_usd=prorated,
                proration_note=proration_note,
                tenancy_reference=tenancy_reference,
                issued_at=issued,
                accepted_at=accepted,
                supersedes_offer_version=supersedes_offer_version,
                change_reason_code=change_reason_code,
                recorded_at=self._now(),
                is_current=becomes_current,
            )
            candidate.offers[record_key] = record
            for existing in candidate.offers.values():
                if existing is record or existing.case_reference != case.case_reference:
                    continue
                if existing.offer_reference == offer_ref and becomes_current:
                    existing.is_current = False
                if (
                    standing == "superseded"
                    and existing.offer_reference == offer_ref
                    and existing.offer_version == supersedes_offer_version
                ):
                    existing.standing = "superseded"
                    existing.is_current = False
            candidate.cases[case.case_reference].updated_at = self._now()
            self.config = candidate
            return self.config.offers[record_key].model_dump()
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def record_key_release(
        self,
        case_reference: str,
        key_release_reference: str,
        status: Literal["scheduled", "confirmed", "delayed", "revised", "withdrawn"],
        tenancy_reference: str,
        offer_version_cited: int,
        unit_label: str,
        local_date: str,
        window_start_local: str,
        window_end_local: str,
        access_note: Optional[str] = None,
        delay_reason_code: Optional[str] = None,
        prior_window: Optional[Dict[str, str]] = None,
        revised_at: Optional[str] = None,
        supersedes_key_release_reference: Optional[str] = None,
    ) -> dict:
        """Mirrors the building manager's key-release appointment and any delay or revision.

        Args:
            case_reference: File the release belongs to, from list_cases.
            key_release_reference: Building manager's key-release id, stored verbatim.
            status: scheduled, confirmed, delayed, revised or withdrawn.
            tenancy_reference: Tenancy reference from the accepted offer version.
            offer_version_cited: Offer version the appointment names.
            unit_label: Unit the keys release, e.g. 'Unit 4C'.
            local_date: YYYY-MM-DD America/Chicago local date of the window.
            window_start_local: HH:MM local start, e.g. '10:00'.
            window_end_local: HH:MM local end exactly two hours after the start, e.g. '12:00'.
            access_note: Optional building access instruction for the crew.
            delay_reason_code: Building manager's delay code, required when status is delayed.
            prior_window: {local_date, start_local, end_local} replaced, required when delayed.
            revised_at: UTC ISO-8601 instant the manager revised the appointment, or null.
            supersedes_key_release_reference: Release replaced, required for revised and withdrawn.

        Returns:
            The mirrored release with is_current, recorded_at and the window; a window past the move
            window or the cited lease start shows as a flag in get_case_file, never a refusal.
        """
        try:
            case = self._case(case_reference)
            release_ref = _require_text(key_release_reference, "key_release_reference")
            if status not in KEY_RELEASE_STATUSES:
                raise _Refusal("invalid_argument", "status must be one of " + ", ".join(KEY_RELEASE_STATUSES) + ".")
            tenancy = _require_text(tenancy_reference, "tenancy_reference")
            cited = _require_int(offer_version_cited, "offer_version_cited", 1)
            unit = _require_text(unit_label, "unit_label")
            day, start, end = self._parse_window(
                {
                    "local_date": local_date,
                    "start_local": window_start_local,
                    "end_local": window_end_local,
                },
                "window",
            )
            if end <= start:
                raise _Refusal(
                    "invalid_argument",
                    f"window_end_local {end.strftime('%H:%M')} must be after window_start_local {start.strftime('%H:%M')}.",
                )
            start_minutes = start.hour * 60 + start.minute
            end_minutes = end.hour * 60 + end.minute
            if end_minutes - start_minutes != 120:
                raise _Refusal(
                    "invalid_argument",
                    f"The key-release window must be exactly two hours; {start.strftime('%H:%M')}-"
                    f"{end.strftime('%H:%M')} is {end_minutes - start_minutes} minutes.",
                )
            if access_note is not None and not isinstance(access_note, str):
                raise _Refusal("invalid_argument", "access_note must be a string or null.")
            if delay_reason_code is not None:
                delay_reason_code = _require_text(delay_reason_code, "delay_reason_code")
            revised = _iso(_instant(revised_at)) if revised_at is not None else None
            if supersedes_key_release_reference is not None:
                if not isinstance(supersedes_key_release_reference, str):
                    raise _Refusal(
                        "invalid_argument",
                        "supersedes_key_release_reference must be a release reference string or null.",
                    )
                if supersedes_key_release_reference.strip() == "":
                    supersedes_key_release_reference = None

            accepted_offer = None
            for offer in self.config.offers.values():
                if (
                    offer.case_reference == case.case_reference
                    and offer.tenancy_reference == tenancy
                    and offer.standing == "accepted"
                ):
                    accepted_offer = offer
            if status in ("scheduled", "confirmed") and accepted_offer is None:
                raise _Refusal(
                    "accepted_offer_required",
                    f"Key release {release_ref} cannot be {status} without a recorded accepted offer version "
                    f"carrying tenancy reference {tenancy!r}.",
                )
            parsed_prior = None
            if prior_window is not None:
                prior_day, prior_start, prior_end = self._parse_window(prior_window, "prior_window")
                parsed_prior = LocalWindow(
                    local_date=prior_day.isoformat(),
                    start_local=prior_start.strftime("%H:%M"),
                    end_local=prior_end.strftime("%H:%M"),
                )
            if status == "delayed":
                if delay_reason_code is None:
                    raise _Refusal(
                        "delay_reason_required",
                        f"A delayed key release {release_ref} needs the building manager's delay_reason_code.",
                    )
                if parsed_prior is None:
                    raise _Refusal(
                        "prior_window_required",
                        f"A delayed key release {release_ref} needs the prior_window it replaces.",
                    )
            if status in ("revised", "withdrawn") and supersedes_key_release_reference is None:
                raise _Refusal(
                    "supersedes_required",
                    f"A {status} key release must name the release it replaces in "
                    f"supersedes_key_release_reference.",
                )
            if supersedes_key_release_reference is not None:
                replaced = self.config.key_releases.get(supersedes_key_release_reference)
                if replaced is None or replaced.case_reference != case.case_reference:
                    raise _Refusal(
                        "unknown_key_release",
                        f"File {case.case_reference} has no mirrored release {supersedes_key_release_reference!r}.",
                    )
            if release_ref in self.config.key_releases:
                raise _Refusal(
                    "release_already_mirrored",
                    f"Key release {release_ref} is already mirrored on file {case.case_reference}; a delay or "
                    f"revision arrives as a new release reference that names the one it replaces.",
                )
            candidate = SearchDeskState(**self.config.model_dump())
            record_key = release_ref
            record = KeyReleaseMirror(
                key_release_reference=release_ref,
                case_reference=case.case_reference,
                tenancy_reference=tenancy,
                offer_version_cited=cited,
                unit_label=unit,
                status=status,
                local_date=day.isoformat(),
                window_start_local=start.strftime("%H:%M"),
                window_end_local=end.strftime("%H:%M"),
                access_note=access_note,
                delay_reason_code=delay_reason_code,
                prior_window=parsed_prior,
                revised_at=revised,
                supersedes_key_release_reference=supersedes_key_release_reference,
                recorded_at=self._now(),
                is_current=status != "withdrawn",
            )
            candidate.key_releases[record_key] = record
            if record.is_current:
                for existing in candidate.key_releases.values():
                    if existing is record or existing.case_reference != case.case_reference:
                        continue
                    existing.is_current = False
            else:
                for existing in candidate.key_releases.values():
                    if existing is record or existing.case_reference != case.case_reference:
                        continue
                    if existing.key_release_reference == supersedes_key_release_reference:
                        existing.is_current = False
            candidate.cases[case.case_reference].updated_at = self._now()
            self.config = candidate
            return self.config.key_releases[record_key].model_dump()
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def record_move_confirmation(
        self,
        case_reference: str,
        booking_confirmation_reference: str,
        version: int,
        key_release_reference: str,
        crew_size: int,
        vehicle_class: str,
        move_date_local: str,
        booking_deposit_usd: Money,
        storage_hold: Optional[Dict[str, Union[str, int]]] = None,
    ) -> dict:
        """Mirrors the mover's numbered booking confirmation against the confirmed key release.

        Args:
            case_reference: File the confirmation belongs to, from list_cases.
            booking_confirmation_reference: Mover's confirmation id, stored verbatim.
            version: Confirmation version, 1 then 2 after a reschedule; higher than any recorded.
            key_release_reference: Key release the booking cites; it must be currently confirmed or
                revised in this file.
            crew_size: Reserved crew members, at least 1.
            vehicle_class: Reserved vehicle class, e.g. '16-foot van'.
            move_date_local: YYYY-MM-DD America/Chicago local move date, not before the release date.
            booking_deposit_usd: USD booking deposit as quoted, e.g. 300.
            storage_hold: Optional {nights, reason} the mover added, or null.

        Returns:
            The mirrored confirmation with version, status, supersedes_version and recorded_at; earlier
            versions stay readable as superseded with their own crew, vehicle and deposit.
        """
        try:
            case = self._case(case_reference)
            booking_ref = _require_text(booking_confirmation_reference, "booking_confirmation_reference")
            conf_version = _require_int(version, "version", 1)
            release_ref = _require_text(key_release_reference, "key_release_reference")
            crew = _require_int(crew_size, "crew_size", 1)
            vehicle = _require_text(vehicle_class, "vehicle_class")
            move_date = _parse_date_strict(move_date_local, "move_date_local")
            deposit = _require_money(booking_deposit_usd, "booking_deposit_usd")
            hold = None
            if storage_hold is not None:
                if not isinstance(storage_hold, dict):
                    raise _Refusal("invalid_argument", "storage_hold must be an object with nights and reason, or null.")
                if "nights" not in storage_hold or "reason" not in storage_hold:
                    raise _Refusal("invalid_argument", "storage_hold must carry nights and reason.")
                nights = _require_int(storage_hold["nights"], "storage_hold.nights", 1)
                reason = _require_text(storage_hold["reason"], "storage_hold.reason")
                hold = StorageHold(nights=nights, reason=reason)

            release = None
            for candidate_release in self.config.key_releases.values():
                if (
                    candidate_release.case_reference == case.case_reference
                    and candidate_release.key_release_reference == release_ref
                    and candidate_release.is_current
                ):
                    release = candidate_release
            if release is None:
                raise _Refusal(
                    "unknown_key_release",
                    f"File {case.case_reference} has no current key release {release_ref!r}.",
                )
            if release.status not in ("confirmed", "revised"):
                raise _Refusal(
                    "key_release_not_confirmed",
                    f"Key release {release_ref} is currently {release.status!r}; a booking needs a confirmed or "
                    f"revised release.",
                )
            if move_date.isoformat() < release.local_date:
                raise _Refusal(
                    "move_before_release",
                    f"move_date_local {move_date.isoformat()} is before the key-release date {release.local_date}.",
                )
            prior_rows = [
                b
                for b in self.config.move_confirmations.values()
                if b.case_reference == case.case_reference and b.booking_confirmation_reference == booking_ref
            ]
            highest = max((b.version for b in prior_rows), default=0)
            if conf_version <= highest:
                raise _Refusal(
                    "version_not_higher",
                    f"Confirmation {booking_ref} version {conf_version} is not higher than the recorded version "
                    f"{highest}.",
                )
            candidate = SearchDeskState(**self.config.model_dump())
            record_key = f"{booking_ref}@{conf_version}"
            if record_key in candidate.move_confirmations:
                record_key = f"{booking_ref}@{conf_version}@{len(candidate.move_confirmations)}"
            booking = MoveConfirmationMirror(
                booking_confirmation_reference=booking_ref,
                version=conf_version,
                case_reference=case.case_reference,
                key_release_reference=release_ref,
                crew_size=crew,
                vehicle_class=vehicle,
                move_date_local=move_date.isoformat(),
                booking_deposit_usd=deposit,
                storage_hold=hold,
                status="current",
                supersedes_version=highest if highest else None,
                recorded_at=self._now(),
            )
            candidate.move_confirmations[record_key] = booking
            for existing in candidate.move_confirmations.values():
                if existing is booking or existing.case_reference != case.case_reference:
                    continue
                if existing.booking_confirmation_reference == booking_ref:
                    existing.status = "superseded"
            candidate.cases[case.case_reference].updated_at = self._now()
            self.config = candidate
            return self.config.move_confirmations[record_key].model_dump()
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def get_case_file(self, case_reference: str) -> dict:
        """Returns the whole current plan for a household in one read.

        Args:
            case_reference: File to read, from list_cases.

        Returns:
            Object with case, saved_listings, commute_reads_current, current_ranking, viewing_requests,
            application_instruction, offer_versions, key_releases, move_confirmations, recent_notes, flags
            and plan_status (on_track or at_risk); nothing is persisted by the read.
        """
        try:
            case = self._case(case_reference)
            case_ref = case.case_reference

            snapshots = [s for s in self.config.saved_listings.values() if s.case_reference == case_ref]
            snapshots.sort(key=lambda s: (not s.is_current, s.saved_listing_reference))

            reads = [
                r.model_dump()
                for r in self.config.commute_reads.values()
                if r.case_reference == case_ref and r.is_current
            ]
            reads.sort(key=lambda r: r["commute_read_reference"])

            ranking = self._current_ranking(case_ref)
            requests = [v for v in self.config.viewing_requests.values() if v.case_reference == case_ref]
            requests.sort(key=lambda v: v.viewing_request_reference)
            instruction = self._current_instruction(case_ref)
            offers = [o for o in self.config.offers.values() if o.case_reference == case_ref]
            offers.sort(key=lambda o: (o.offer_reference, o.offer_version))
            releases = [k for k in self.config.key_releases.values() if k.case_reference == case_ref]
            releases.sort(key=lambda k: k.recorded_at)
            bookings = [b for b in self.config.move_confirmations.values() if b.case_reference == case_ref]
            bookings.sort(key=lambda b: (b.booking_confirmation_reference, b.version))
            notes = [n for n in self.config.notes.values() if n.case_reference == case_ref]
            notes.sort(key=lambda n: (n.recorded_at, n.note_reference), reverse=True)

            flags = self._flags(case)
            at_risk = flags["lease_start_mismatch"] or flags["outside_move_window"]
            return {
                "case": case.model_dump(),
                "saved_listings": [s.model_dump() for s in snapshots],
                "commute_reads_current": reads,
                "current_ranking": ranking.model_dump() if ranking is not None else None,
                "viewing_requests": [v.model_dump() for v in requests],
                "application_instruction": instruction.model_dump() if instruction is not None else None,
                "offer_versions": [o.model_dump() for o in offers],
                "key_releases": [k.model_dump() for k in releases],
                "move_confirmations": [b.model_dump() for b in bookings],
                "recent_notes": [n.model_dump() for n in notes[:10]],
                "flags": flags,
                "plan_status": "at_risk" if at_risk else "on_track",
            }
        except _Refusal as refusal:
            return refusal.as_response()


DATABASE_SCHEMA = [
    HeaderAmendment,
    RelocationCase,
    SavedListing,
    CommuteRead,
    RankingEntry,
    ShortlistRanking,
    CaseNote,
    LocalWindow,
    ViewingRequest,
    ApplicationInstruction,
    OfferStandingMirror,
    KeyReleaseMirror,
    StorageHold,
    MoveConfirmationMirror,
    SearchDeskState,
]

TOOL_CLASS = SearchDesk
