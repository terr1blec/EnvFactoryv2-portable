"""OfferDesk: Kestrel Property Management's lettings negotiator desk.

Records applications against a cited listing version, screens referencing,
issues numbered offer versions, records acceptance or decline, mints the
tenancy reference and issues superseding versions when a key-release delay
moves the lease start.
"""

from __future__ import annotations

import calendar
import functools
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data (closed vocabularies and fixed rules)
# ---------------------------------------------------------------------------

CHECK_TYPES = [
    "credit_report",
    "criminal_background",
    "eviction_history",
    "income_employment",
    "prior_landlord",
    "identity",
]
REQUIRED_CHECK_TYPES = [
    "credit_report",
    "criminal_background",
    "eviction_history",
    "income_employment",
    "prior_landlord",
]
OPTIONAL_CHECK_TYPES = ["identity"]
CHECK_OUTCOMES = ["pass", "conditional", "fail", "insufficient", "not_run"]
SATISFYING_OUTCOMES = ["pass", "conditional"]
VERSION_REASON_CODES = [
    "initial_offer",
    "building_key_release_delay",
    "listing_term_correction",
    "rent_or_deposit_correction",
    "term_length_change",
    "deadline_extension",
    "listing_version_repin",
]
DECLINE_REASONS: Dict[str, bool] = {
    "income_below_criteria": True,
    "adverse_credit_history": True,
    "adverse_rental_history": True,
    "incomplete_referencing": False,
    "unit_no_longer_available": False,
    "household_withdrew": False,
    "other_with_note": False,
}
WITHDRAWAL_REASON_CODES = [
    "terms_wrong",
    "unit_unavailable",
    "duplicate_offer",
    "household_no_longer_proceeding",
]
CITATION_STATUSES = ["current", "superseded", "withdrawn"]
APPLICATION_STATUSES = [
    "received",
    "referencing",
    "offer_issued",
    "offer_accepted",
    "declined",
    "withdrawn",
    "closed",
]
LIVE_APPLICATION_STATUSES = ["received", "referencing", "offer_issued", "offer_accepted"]
VERSION_STATUSES = ["issued", "accepted", "declined", "withdrawn", "superseded"]
ACCEPTANCE_METHODS = ["written", "electronic", "in_person"]
DRAFT_STATUSES = ["open", "discarded", "issued"]
CHECK_STATUSES = ["current", "superseded", "void"]
TENANCY_STATUSES = ["issued", "awaiting_acceptance", "withdrawn"]
EVENT_TYPES = [
    "citation_recorded",
    "citation_corrected",
    "citation_standing_reported",
    "application_recorded",
    "application_corrected",
    "application_withdrawn",
    "check_recorded",
    "check_voided",
    "draft_saved",
    "version_issued",
    "version_superseded",
    "version_withdrawn",
    "acceptance_recorded",
    "acceptance_corrected",
    "decline_recorded",
    "tenancy_bound",
]

DESK_TIMEZONE = "America/Chicago"
INCOME_MULTIPLE = Decimal("3.0")
DEFAULT_RESPONSE_WINDOW_DAYS = 5
DESK_CLOSE_HOUR = 17
DESK_CLOSE_MINUTE = 30
DESK_ACTOR = "Kestrel lettings negotiator"

# America/Chicago is UTC-5 (CDT) throughout this scenario.
CHICAGO_OFFSET = timedelta(hours=-5)
CHICAGO_LABEL = "-05:00"


# ---------------------------------------------------------------------------
# Time helpers
# ---------------------------------------------------------------------------

def _parse_instant(value: str) -> datetime:
    """Parse an ISO-8601 instant (or bare date) into an aware UTC datetime."""
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"'{value}' is not a valid ISO-8601 instant") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _format_utc(instant: datetime) -> str:
    return instant.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _local(instant: datetime) -> datetime:
    return instant.astimezone(timezone.utc) + CHICAGO_OFFSET


def _local_date(instant: datetime) -> date:
    return _local(instant).date()


def _format_local(instant: datetime) -> str:
    loc = _local(instant)
    return loc.strftime("%Y-%m-%dT%H:%M:%S") + CHICAGO_LABEL


def _parse_calendar_date(value: str, field: str) -> date:
    """Strictly require a YYYY-MM-DD calendar date that round-trips exactly."""
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a YYYY-MM-DD string")
    text = value.strip()
    try:
        parsed = date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{field} must be a calendar date in YYYY-MM-DD form") from exc
    if parsed.isoformat() != value:
        raise ValueError(f"{field} must be a calendar date in YYYY-MM-DD form")
    return parsed


def _money(value: float, field: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a number of USD")
    if value != value or value in (float("inf"), float("-inf")):
        raise ValueError(f"{field} must be a finite number of USD")
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _to_float(amount: Decimal) -> float:
    return float(amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _add_months(start: date, months: int) -> date:
    year = start.year + (start.month - 1 + months) // 12
    month = (start.month - 1 + months) % 12 + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _lease_end(start: date, term_months: int) -> date:
    return _add_months(start, term_months) - timedelta(days=1)


def _proration(rent: Decimal, start: date):
    """Return (amount, days_charged, days_in_month) or (None, None, None)."""
    days_in_month = calendar.monthrange(start.year, start.month)[1]
    if start.day == 1:
        return None, None, None
    days_charged = days_in_month - start.day + 1
    raw = rent * Decimal(days_charged) / Decimal(days_in_month)
    amount = raw.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return amount, days_charged, days_in_month


def _default_deadline(issued_at: datetime) -> str:
    local_day = _local_date(issued_at) + timedelta(days=DEFAULT_RESPONSE_WINDOW_DAYS)
    return f"{local_day.isoformat()}T{DESK_CLOSE_HOUR:02d}:{DESK_CLOSE_MINUTE:02d}:00{CHICAGO_LABEL}"


# ---------------------------------------------------------------------------
# Error envelope
# ---------------------------------------------------------------------------

class DeskRefusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.payload: Dict[str, object] = {"code": code, "message": message}
        if field is not None:
            self.payload["field"] = field


def _refusal_body(code: str, message: str, field: Optional[str] = None) -> Dict[str, object]:
    body: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return body


def _guarded(fn):
    """Return the desk's native error envelope instead of raising on refusal."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except DeskRefusal as exc:
            return {"error": exc.payload}
        except ValueError as exc:
            return {"error": {"code": "invalid_argument", "message": str(exc)}}

    return wrapper


def _require_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise DeskRefusal("invalid_argument", f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        raise DeskRefusal("invalid_argument", f"{field} must be at least {minimum}", field)
    return value


def _require_number(value, field: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise DeskRefusal("invalid_argument", f"{field} must be a number of USD", field)
    if value != value or value in (float("inf"), float("-inf")):
        raise DeskRefusal("invalid_argument", f"{field} must be a finite number of USD", field)
    return _money(float(value), field)


def _require_text(value, field: str, required: bool = True) -> Optional[str]:
    if value is None:
        if required:
            raise DeskRefusal("invalid_argument", f"{field} is required", field)
        return None
    if not isinstance(value, str):
        raise DeskRefusal("invalid_argument", f"{field} must be a string", field)
    if required and not value.strip():
        raise DeskRefusal("invalid_argument", f"{field} must not be blank", field)
    return value


def _require_date(value, field: str) -> date:
    try:
        return _parse_calendar_date(value, field)
    except ValueError as exc:
        raise DeskRefusal("invalid_argument", str(exc), field) from exc


def _require_instant(value, field: str) -> datetime:
    if not isinstance(value, str):
        raise DeskRefusal("invalid_argument", f"{field} must be an ISO-8601 instant string", field)
    try:
        return _parse_instant(value)
    except ValueError as exc:
        raise DeskRefusal("invalid_argument", str(exc), field) from exc


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------

class ListingCitation(BaseModel):
    citation_reference: str = Field(description="Desk-minted citation id, CIT-####.")
    listing_reference: str = Field(description="The listing agent's opaque listing reference.")
    version_number: int = Field(ge=1, description="The listing version read, 1 or greater.")
    property_name: str = Field(description="Building name as the listing spells it.")
    unit_code: str = Field(description="Unit as the listing spells it.")
    neighborhood_name: str = Field(description="Neighborhood spelled as ListingBoard spells it.")
    monthly_rent_usd: float = Field(description="Monthly rent in USD, two decimals.")
    deposit_usd: float = Field(description="Security deposit in USD, two decimals.")
    available_date: str = Field(description="Calendar date (yyyy-mm-dd) the unit is available.")
    lease_term_months: int = Field(ge=1, description="Advertised term length in months.")
    citation_status: str = Field(description="current, superseded or withdrawn.")
    reported_at_utc: str = Field(description="ISO-8601 UTC instant the listing agent reported this.")
    created_at_utc: str = Field(description="ISO-8601 UTC instant the citation was recorded.")
    correction_note: Optional[str] = Field(default=None, description="Transcription fix note.")


class Application(BaseModel):
    application_reference: str = Field(description="Desk-minted application id, APP-####.")
    client_reference: str = Field(description="The adviser's opaque household file reference.")
    household_display_name: str = Field(description="Household label as relayed.")
    citation_reference: str = Field(description="The citation this application pins.")
    listing_reference: str = Field(description="Listing reference copied from the citation.")
    listing_version_number: int = Field(ge=1, description="Listing version copied from the citation.")
    property_name: str = Field(description="Property snapshot copied from the citation.")
    unit_code: str = Field(description="Unit snapshot copied from the citation.")
    neighborhood_name: str = Field(description="Neighborhood snapshot copied from the citation.")
    requested_move_in_date: str = Field(description="Calendar date the household wants to move in.")
    primary_applicant_name: str = Field(description="Named lead applicant.")
    co_applicant_names: List[str] = Field(default_factory=list, description="Additional applicant names.")
    occupant_count: int = Field(ge=1, description="Number of occupants, 1 or greater.")
    contact_channel: str = Field(description="How the household is reached.")
    application_status: str = Field(description="Case status.")
    received_at_utc: str = Field(description="ISO-8601 UTC instant the application was recorded.")
    withdrawal_reason_code: Optional[str] = Field(default=None, description="Null unless withdrawn.")
    internal_notes: Optional[str] = Field(default=None, description="Desk notes.")


class ReferencingCheck(BaseModel):
    check_reference: str = Field(description="Desk-minted check id, CHK-####.")
    application_reference: str = Field(description="The application this result screens.")
    check_type: str = Field(description="Screening type code.")
    outcome: str = Field(description="pass, conditional, fail, insufficient or not_run.")
    source_name: str = Field(description="Who reported the result.")
    reported_at_utc: str = Field(description="ISO-8601 UTC instant the result was reported.")
    valid_through_date: Optional[str] = Field(default=None, description="Calendar date the evidence ages out.")
    verified_gross_monthly_income_usd: Optional[float] = Field(
        default=None, description="Verified gross monthly income on income_employment results."
    )
    notes: Optional[str] = Field(default=None, description="Condition text or screening remarks.")
    check_status: str = Field(description="current, superseded or void.")
    supersedes_check_reference: Optional[str] = Field(default=None, description="The check this result replaced.")
    void_reason: Optional[str] = Field(default=None, description="Why a current check was voided.")


class OfferDraft(BaseModel):
    draft_id: str = Field(description="Desk-minted draft id, DRF-####.")
    draft_status: str = Field(description="open, discarded or issued.")
    application_reference: str = Field(description="The application the draft belongs to.")
    base_version_number: Optional[int] = Field(default=None, description="The version this draft would supersede.")
    citation_reference: str = Field(description="The listing citation the new version will pin.")
    monthly_rent_usd: float = Field(description="Proposed monthly rent in USD.")
    deposit_usd: float = Field(description="Proposed deposit in USD.")
    lease_start_date: str = Field(description="Proposed lease start (yyyy-mm-dd).")
    lease_term_months: int = Field(ge=1, description="Proposed term in months.")
    version_reason_code: str = Field(description="Version reason code.")
    change_summary: str = Field(description="What changed against the base version.")
    change_basis_reference: Optional[str] = Field(default=None, description="Opaque external cause.")
    response_deadline_local: Optional[str] = Field(default=None, description="Proposed deadline.")
    internal_notes: Optional[str] = Field(default=None, description="Desk working note.")
    issued_offer_reference: Optional[str] = Field(default=None, description="Offer reference once numbered.")
    issued_version_number: Optional[int] = Field(default=None, description="Version number once numbered.")
    created_at_utc: str = Field(description="ISO-8601 UTC instant the draft was first saved.")
    updated_at_utc: str = Field(description="ISO-8601 UTC instant the draft was last overwritten.")


class OfferVersion(BaseModel):
    offer_reference: str = Field(description="Stable desk-minted offer id, OFF-####.")
    version_number: int = Field(ge=1, description="Dense numbering from 1.")
    application_reference: str = Field(description="The application the offer belongs to.")
    citation_reference: str = Field(description="The listing citation the version pins.")
    listing_reference: str = Field(description="Listing reference snapshot at issue.")
    listing_version_number: int = Field(ge=1, description="Listing version snapshot at issue.")
    property_name: str = Field(description="Property snapshot.")
    unit_code: str = Field(description="Unit snapshot.")
    neighborhood_name: str = Field(description="Neighborhood snapshot.")
    monthly_rent_usd: float = Field(description="Monthly rent in USD.")
    deposit_usd: float = Field(description="Security deposit in USD.")
    lease_start_date: str = Field(description="Inclusive calendar lease start.")
    lease_end_date: str = Field(description="Inclusive calendar lease end.")
    lease_term_months: int = Field(ge=1, description="Term length in months.")
    prorated_first_month_usd: Optional[float] = Field(default=None, description="First-month charge when prorated.")
    proration_days_charged: Optional[int] = Field(default=None, description="Days charged in the start month.")
    proration_days_in_month: Optional[int] = Field(default=None, description="Calendar length of the start month.")
    response_deadline_local: str = Field(description="America/Chicago deadline for acceptance.")
    issued_at_utc: str = Field(description="ISO-8601 UTC instant of issue.")
    issued_by: str = Field(description="Recording negotiator.")
    version_reason_code: str = Field(description="Version reason code.")
    change_summary: str = Field(description="What changed against the base version.")
    change_basis_reference: Optional[str] = Field(default=None, description="Opaque external cause cited.")
    supersedes_version_number: Optional[int] = Field(default=None, description="The immediately preceding version.")
    version_status: str = Field(description="issued, accepted, declined, withdrawn or superseded.")
    accepted_by_name: Optional[str] = Field(default=None, description="Who signed the acceptance.")
    acceptance_method: Optional[str] = Field(default=None, description="written, electronic or in_person.")
    accepted_at_utc: Optional[str] = Field(default=None, description="ISO-8601 UTC instant acceptance was recorded.")
    acceptance_basis_reference: Optional[str] = Field(default=None, description="Basis for a carried acceptance.")
    decline_reason_code: Optional[str] = Field(default=None, description="Coded decline reason.")
    adverse_action_notice_required: bool = Field(default=False, description="True when consumer-report based.")
    adverse_action_notice_sent_at_utc: Optional[str] = Field(default=None, description="When the notice was sent.")
    withdrawal_reason_code: Optional[str] = Field(default=None, description="Coded withdrawal reason.")


class TenancyReference(BaseModel):
    tenancy_reference: str = Field(description="Desk-minted stable tenancy id, TEN-####.")
    application_reference: str = Field(description="The application the tenancy arises from.")
    client_reference: str = Field(description="Adviser household file reference.")
    offer_reference: str = Field(description="The offer whose accepted version the tenancy rests on.")
    accepted_version_number: int = Field(ge=1, description="The offer version the tenancy currently rests on.")
    lease_start_date: str = Field(description="Lease start copied from the accepted version.")
    lease_end_date: str = Field(description="Lease end copied from the accepted version.")
    monthly_rent_usd: float = Field(description="Rent copied from the accepted version.")
    deposit_usd: float = Field(description="Deposit copied from the accepted version.")
    unit_code: str = Field(description="Unit copied from the accepted version.")
    tenancy_status: str = Field(description="issued, awaiting_acceptance or withdrawn.")
    issued_at_utc: str = Field(description="ISO-8601 UTC instant the reference was first issued.")
    last_bound_at_utc: str = Field(description="ISO-8601 UTC instant the reference was last bound.")


class OfferEvent(BaseModel):
    event_id: str = Field(description="Desk-minted sequence id, EVT-#####.")
    event_type: str = Field(description="Event type code.")
    subject_reference: str = Field(description="The record the event concerns.")
    detail: str = Field(description="One-line description.")
    occurred_at_utc: str = Field(description="ISO-8601 UTC instant the action was recorded.")


class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="ISO-8601 current instant.")
    citation_seq: int = Field(default=1000, description="Citation id counter.")
    application_seq: int = Field(default=2000, description="Application id counter.")
    offer_seq: int = Field(default=3000, description="Offer id counter.")
    check_seq: int = Field(default=4000, description="Referencing check id counter.")
    draft_seq: int = Field(default=5000, description="Offer draft id counter.")
    tenancy_seq: int = Field(default=6000, description="Tenancy id counter.")
    event_seq: int = Field(default=0, description="Offer event id counter.")
    citations: Dict[str, ListingCitation] = Field(default_factory=dict, description="Citations by reference.")
    applications: Dict[str, Application] = Field(default_factory=dict, description="Applications by reference.")
    checks: Dict[str, ReferencingCheck] = Field(default_factory=dict, description="Referencing checks by reference.")
    drafts: Dict[str, OfferDraft] = Field(default_factory=dict, description="Offer drafts by id.")
    offer_versions: Dict[str, OfferVersion] = Field(default_factory=dict, description="Offer versions keyed by OFF-x#vN.")
    tenancies: Dict[str, TenancyReference] = Field(default_factory=dict, description="Tenancy references by id.")
    events: List[OfferEvent] = Field(default_factory=list, description="Append-only desk audit.")


DATABASE_SCHEMA = [
    ListingCitation,
    Application,
    ReferencingCheck,
    OfferDraft,
    OfferVersion,
    TenancyReference,
    OfferEvent,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": ["/citations", "/applications", "/checks", "/drafts", "/offer_versions", "/tenancies"],
    "advance": ["/events"],
    "protected": [
        "/current_time",
        "/citation_seq",
        "/application_seq",
        "/offer_seq",
        "/check_seq",
        "/draft_seq",
        "/tenancy_seq",
        "/event_seq",
    ],
    "collections": {
        "/citations": {"key": "citation_reference", "counter": "/citation_seq"},
        "/applications": {"key": "application_reference", "counter": "/application_seq"},
        "/checks": {"key": "check_reference", "counter": "/check_seq"},
        "/drafts": {"key": "draft_id", "counter": "/draft_seq"},
        "/tenancies": {"key": "tenancy_reference", "counter": "/tenancy_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits."""
    b_apps = before.get("applications") or {}
    a_apps = after.get("applications") or {}
    b_cits = before.get("citations") or {}
    a_cits = after.get("citations") or {}
    a_checks = after.get("checks") or {}
    a_versions = after.get("offer_versions") or {}
    a_tenancies = after.get("tenancies") or {}

    for ref, cit in a_cits.items():
        if ref != cit.get("citation_reference"):
            raise ValueError(
                f"citation {ref}: citation_reference must equal its key; got {cit.get('citation_reference')!r}"
            )
        if cit.get("citation_status") not in CITATION_STATUSES:
            raise ValueError(
                f"citation {ref}: citation_status {cit.get('citation_status')!r} must be one of {CITATION_STATUSES}"
            )

    for ref, app in a_apps.items():
        if ref != app.get("application_reference"):
            raise ValueError(
                f"application {ref}: application_reference must equal its key; got {app.get('application_reference')!r}"
            )
        if app.get("application_status") not in APPLICATION_STATUSES:
            raise ValueError(
                f"application {ref}: application_status {app.get('application_status')!r} must be one of "
                f"{APPLICATION_STATUSES}"
            )
        cited = app.get("citation_reference")
        if cited not in a_cits:
            raise ValueError(
                f"application {ref}: citation_reference {cited!r} is not a recorded citation; "
                "record the citation before the application"
            )
        cit = a_cits[cited]
        if (app.get("listing_reference"), app.get("listing_version_number")) != (
            cit.get("listing_reference"),
            cit.get("version_number"),
        ):
            raise ValueError(
                f"application {ref}: listing_reference/listing_version_number must match cited {cited} "
                f"({cit.get('listing_reference')} v{cit.get('version_number')})"
            )
        if ref in b_apps:
            old = b_apps[ref]
            if old.get("citation_reference") != cited:
                raise ValueError(
                    f"application {ref}: citation_reference is pinned and cannot change from "
                    f"{old.get('citation_reference')!r} to {cited!r}"
                )

    for ref, chk in a_checks.items():
        if ref != chk.get("check_reference"):
            raise ValueError(f"check {ref}: check_reference must equal its key; got {chk.get('check_reference')!r}")
        if chk.get("check_type") not in CHECK_TYPES:
            raise ValueError(f"check {ref}: check_type {chk.get('check_type')!r} must be one of {CHECK_TYPES}")
        if chk.get("outcome") not in CHECK_OUTCOMES:
            raise ValueError(f"check {ref}: outcome {chk.get('outcome')!r} must be one of {CHECK_OUTCOMES}")
        if chk.get("check_status") not in CHECK_STATUSES:
            raise ValueError(f"check {ref}: check_status {chk.get('check_status')!r} must be one of {CHECK_STATUSES}")
        if chk.get("application_reference") not in a_apps:
            raise ValueError(
                f"check {ref}: application_reference {chk.get('application_reference')!r} is not a recorded "
                "application"
            )

    for key, ver in a_versions.items():
        if key != f"{ver.get('offer_reference')}#v{ver.get('version_number')}":
            raise ValueError(
                f"offer version {key}: key must be '<offer_reference>#v<version_number>'; got offer "
                f"{ver.get('offer_reference')!r} version {ver.get('version_number')!r}"
            )
        if ver.get("version_status") not in VERSION_STATUSES:
            raise ValueError(
                f"offer version {key}: version_status {ver.get('version_status')!r} must be one of {VERSION_STATUSES}"
            )
        if ver.get("version_reason_code") not in VERSION_REASON_CODES:
            raise ValueError(
                f"offer version {key}: version_reason_code {ver.get('version_reason_code')!r} must be one of "
                f"{VERSION_REASON_CODES}"
            )
        if ver.get("application_reference") not in a_apps:
            raise ValueError(
                f"offer version {key}: application_reference {ver.get('application_reference')!r} is not a "
                "recorded application"
            )
        if ver.get("citation_reference") not in a_cits:
            raise ValueError(
                f"offer version {key}: citation_reference {ver.get('citation_reference')!r} is not a recorded "
                "citation"
            )

    for ref, ten in a_tenancies.items():
        if ref != ten.get("tenancy_reference"):
            raise ValueError(
                f"tenancy {ref}: tenancy_reference must equal its key; got {ten.get('tenancy_reference')!r}"
            )
        if ten.get("tenancy_status") not in TENANCY_STATUSES:
            raise ValueError(
                f"tenancy {ref}: tenancy_status {ten.get('tenancy_status')!r} must be one of {TENANCY_STATUSES}"
            )
        key = f"{ten.get('offer_reference')}#v{ten.get('accepted_version_number')}"
        if key not in a_versions:
            raise ValueError(
                f"tenancy {ref}: accepted_version_number {ten.get('accepted_version_number')} is not a version of "
                f"offer {ten.get('offer_reference')!r}; record that offer version first"
            )
        if ten.get("application_reference") not in a_apps:
            raise ValueError(
                f"tenancy {ref}: application_reference {ten.get('application_reference')!r} is not a recorded "
                "application"
            )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

class OfferDesk:
    """Kestrel Property Management's lettings negotiator desk."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers --------------------------------------------------

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _now_utc(self) -> str:
        return _format_utc(self._now())

    def _event(self, event_type: str, subject_reference: str, detail: str) -> None:
        while True:
            self.config.event_seq += 1
            event_id = f"EVT-{self.config.event_seq:05d}"
            if not any(ev.event_id == event_id for ev in self.config.events):
                break
        self.config.events.append(
            OfferEvent(
                event_id=event_id,
                event_type=event_type,
                subject_reference=subject_reference,
                detail=detail,
                occurred_at_utc=self._now_utc(),
            )
        )

    def _next_citation(self) -> str:
        while True:
            self.config.citation_seq += 1
            ref = f"CIT-{self.config.citation_seq}"
            if ref not in self.config.citations:
                return ref

    def _next_application(self) -> str:
        while True:
            self.config.application_seq += 1
            ref = f"APP-{self.config.application_seq}"
            if ref not in self.config.applications:
                return ref

    def _next_offer(self) -> str:
        while True:
            self.config.offer_seq += 1
            ref = f"OFF-{self.config.offer_seq}"
            if any(v.offer_reference == ref for v in self.config.offer_versions.values()):
                continue
            if any(t.offer_reference == ref for t in self.config.tenancies.values()):
                continue
            return ref

    def _next_check(self) -> str:
        while True:
            self.config.check_seq += 1
            ref = f"CHK-{self.config.check_seq}"
            if ref not in self.config.checks:
                return ref

    def _next_draft(self) -> str:
        while True:
            self.config.draft_seq += 1
            ref = f"DRF-{self.config.draft_seq}"
            if ref not in self.config.drafts:
                return ref

    def _next_tenancy(self) -> str:
        while True:
            self.config.tenancy_seq += 1
            ref = f"TEN-{self.config.tenancy_seq}"
            if ref not in self.config.tenancies:
                return ref

    def _versions(self, offer_reference: str) -> List[OfferVersion]:
        rows = [v for v in self.config.offer_versions.values() if v.offer_reference == offer_reference]
        return sorted(rows, key=lambda v: v.version_number)

    def _current_version(self, offer_reference: str) -> Optional[OfferVersion]:
        """Highest-numbered version that is not terminal (issued or accepted)."""
        candidates = [
            v for v in self._versions(offer_reference) if v.version_status in ("issued", "accepted")
        ]
        return candidates[-1] if candidates else None

    def _accepted_version(self, offer_reference: str) -> Optional[OfferVersion]:
        """Highest version carrying a recorded acceptance (even if later superseded)."""
        accepted = [v for v in self._versions(offer_reference) if v.accepted_at_utc is not None]
        return accepted[-1] if accepted else None

    def _offer_for_application(self, application_reference: str) -> Optional[str]:
        refs = sorted(
            {v.offer_reference for v in self.config.offer_versions.values()
             if v.application_reference == application_reference}
        )
        return refs[0] if refs else None

    def _tenancy_for_application(self, application_reference: str) -> Optional[TenancyReference]:
        for ten in self.config.tenancies.values():
            if ten.application_reference == application_reference:
                return ten
        return None

    def _open_draft(self, application_reference: str) -> Optional[OfferDraft]:
        for draft in self.config.drafts.values():
            if draft.application_reference == application_reference and draft.draft_status == "open":
                return draft
        return None

    def _get_citation(self, citation_reference: str) -> ListingCitation:
        cit = self.config.citations.get(citation_reference)
        if cit is None:
            raise DeskRefusal(
                "unknown_citation",
                f"No citation {citation_reference!r} is recorded on this desk; read list_listing_citations.",
                "citation_reference",
            )
        return cit

    def _get_application(self, application_reference: str) -> Application:
        app = self.config.applications.get(application_reference)
        if app is None:
            raise DeskRefusal(
                "unknown_application",
                f"No application {application_reference!r} is recorded; read list_applications.",
                "application_reference",
            )
        return app

    def _get_offer(self, offer_reference: str) -> OfferVersion:
        versions = self._versions(offer_reference)
        if not versions:
            raise DeskRefusal(
                "unknown_offer",
                f"No offer {offer_reference!r} is recorded; read get_application or list_applications.",
                "offer_reference",
            )
        return versions[-1]

    def _get_version(self, offer_reference: str, version_number: int) -> OfferVersion:
        ver = self.config.offer_versions.get(f"{offer_reference}#v{version_number}")
        if ver is None:
            known = [v.version_number for v in self._versions(offer_reference)]
            raise DeskRefusal(
                "unknown_offer_version",
                f"Offer {offer_reference} has no version {version_number}; known versions: {known}.",
                "version_number",
            )
        return ver

    # -- serializers -------------------------------------------------------

    @staticmethod
    def _citation_dict(cit: ListingCitation) -> Dict[str, object]:
        return cit.model_dump()

    @staticmethod
    def _application_dict(app: Application) -> Dict[str, object]:
        return app.model_dump()

    @staticmethod
    def _check_dict(chk: ReferencingCheck) -> Dict[str, object]:
        return chk.model_dump()

    @staticmethod
    def _version_dict(ver: OfferVersion) -> Dict[str, object]:
        return ver.model_dump()

    @staticmethod
    def _tenancy_dict(ten: TenancyReference, current_version_number: Optional[int]) -> Dict[str, object]:
        body = ten.model_dump()
        body["current_version_number"] = current_version_number
        return body

    def _version_events(self, offer_reference: str) -> List[Dict[str, object]]:
        rows = []
        for ev in self.config.events:
            if ev.subject_reference == offer_reference or ev.subject_reference.startswith(
                offer_reference + "#v"
            ):
                rows.append(ev.model_dump())
        return rows

    def _stale_evidence(self, application_reference: str) -> bool:
        today = _local_date(self._now())
        for chk in self.config.checks.values():
            if chk.application_reference != application_reference or chk.check_status != "current":
                continue
            if chk.valid_through_date is None:
                continue
            if _parse_calendar_date(chk.valid_through_date, "valid_through_date") < today:
                return True
        return False


    # -- reference data ----------------------------------------------------

    @tool
    @_guarded
    def get_desk_reference(self) -> dict:
        """Read the desk's closed vocabularies and fixed rules before any write.

        Returns the check types and which are required, check outcomes, offer
        version reason codes, decline reason codes with their consumer-report
        flag, withdrawal reason codes, the proration method and rounding with a
        worked example, the income multiple, the default response window and the
        desk's timezone and current time.

        Returns:
            A reference-data object with those vocabularies plus timezone,
            current_time, income_multiple and default_response_window_days.
        """
        return {
            "timezone": DESK_TIMEZONE,
            "current_time": _format_local(self._now()),
            "required_check_types": list(REQUIRED_CHECK_TYPES),
            "optional_check_types": list(OPTIONAL_CHECK_TYPES),
            "check_outcomes": list(CHECK_OUTCOMES),
            "satisfying_outcomes": list(SATISFYING_OUTCOMES),
            "version_reason_codes": list(VERSION_REASON_CODES),
            "decline_reason_codes": [
                {"code": code, "consumer_report_based": flag}
                for code, flag in DECLINE_REASONS.items()
            ],
            "withdrawal_reason_codes": list(WITHDRAWAL_REASON_CODES),
            "acceptance_methods": list(ACCEPTANCE_METHODS),
            "proration": {
                "method": "days_in_month",
                "rounding": "half_up_2dp",
                "worked_example": "lease start 2026-08-17 at USD 1845.00 monthly rent "
                "-> 1845 x 15 / 31 = 892.74",
            },
            "income_multiple": float(INCOME_MULTIPLE),
            "default_response_window_days": DEFAULT_RESPONSE_WINDOW_DAYS,
        }

    # -- citations ---------------------------------------------------------

    @tool
    @_guarded
    def record_listing_citation(
        self,
        listing_reference: str,
        version_number: int,
        property_name: str,
        unit_code: str,
        neighborhood_name: str,
        monthly_rent_usd: float,
        deposit_usd: float,
        available_date: str,
        lease_term_months: int,
        reported_at_utc: Optional[str] = None,
    ) -> dict:
        """Mirror one listing version the adviser read so offers pin those terms.

        Records a citation with standing current. A listing correction arrives as
        a new version and a new citation; a duplicate (listing_reference,
        version_number) is refused.

        Args:
            listing_reference: The listing agent's reference, e.g. L-2026-0142.
            version_number: The listing version read, 1 or greater.
            property_name: Building name exactly as the listing spells it.
            unit_code: Unit as the listing spells it, e.g. 4C.
            neighborhood_name: Neighborhood spelled exactly as ListingBoard spells it.
            monthly_rent_usd: Monthly rent in USD with two decimals.
            deposit_usd: Security deposit in USD with two decimals.
            available_date: Calendar date yyyy-mm-dd the unit is available.
            lease_term_months: Advertised term length in months, 1 or greater.
            reported_at_utc: ISO-8601 instant the listing agent reported this
                version; defaults to the desk's current time and may not be later.

        Returns:
            The recorded citation, including its citation_reference, terms and
            citation_status, which applications and offers quote back.
        """
        listing_ref = _require_text(listing_reference, "listing_reference")
        version = _require_int(version_number, "version_number", 1)
        property_name = _require_text(property_name, "property_name")
        unit_code = _require_text(unit_code, "unit_code")
        neighborhood = _require_text(neighborhood_name, "neighborhood_name")
        rent = _require_number(monthly_rent_usd, "monthly_rent_usd")
        deposit = _require_number(deposit_usd, "deposit_usd")
        available = _require_date(available_date, "available_date")
        term = _require_int(lease_term_months, "lease_term_months", 1)
        now = self._now()
        if reported_at_utc is None:
            reported = now
        else:
            reported = _require_instant(reported_at_utc, "reported_at_utc")
            if reported > now:
                raise DeskRefusal(
                    "reported_in_future",
                    "reported_at_utc may not be later than the desk's current time "
                    f"({_format_utc(now)}).",
                    "reported_at_utc",
                )
        for existing in self.config.citations.values():
            if existing.listing_reference == listing_ref and existing.version_number == version:
                raise DeskRefusal(
                    "duplicate_citation",
                    f"A citation for {listing_ref} version {version} already exists as "
                    f"{existing.citation_reference}; use correct_listing_citation to fix a "
                    "transcription error.",
                    "version_number",
                )
        citation_reference = self._next_citation()
        citation = ListingCitation(
            citation_reference=citation_reference,
            listing_reference=listing_ref,
            version_number=version,
            property_name=property_name,
            unit_code=unit_code,
            neighborhood_name=neighborhood,
            monthly_rent_usd=_to_float(rent),
            deposit_usd=_to_float(deposit),
            available_date=available.isoformat(),
            lease_term_months=term,
            citation_status="current",
            reported_at_utc=_format_utc(reported),
            created_at_utc=_format_utc(now),
            correction_note=None,
        )
        self.config.citations[citation_reference] = citation
        self._event(
            "citation_recorded",
            citation_reference,
            f"Recorded {listing_ref} version {version} ({property_name} {unit_code}, "
            f"USD {_to_float(rent):.2f}/month, available {available.isoformat()})",
        )
        return self._citation_dict(citation)

    @tool
    @_guarded
    def correct_listing_citation(
        self,
        citation_reference: str,
        correction_note: str,
        property_name: Optional[str] = None,
        unit_code: Optional[str] = None,
        neighborhood_name: Optional[str] = None,
        monthly_rent_usd: Optional[float] = None,
        deposit_usd: Optional[float] = None,
        available_date: Optional[str] = None,
        lease_term_months: Optional[int] = None,
    ) -> dict:
        """Fix a citation the negotiator transcribed wrongly, before any application pins it.

        Once an application cites the citation the correction is refused; the fix
        is then a new citation for the corrected listing version.

        Args:
            citation_reference: The citation to correct, from list_listing_citations.
            correction_note: What was wrong and why, e.g. unit mistyped as 4B.
            property_name: Corrected building name; omit to leave unchanged.
            unit_code: Corrected unit; omit to leave unchanged.
            neighborhood_name: Corrected neighborhood spelling; omit to leave unchanged.
            monthly_rent_usd: Corrected monthly rent in USD; omit to leave unchanged.
            deposit_usd: Corrected deposit in USD; omit to leave unchanged.
            available_date: Corrected available date yyyy-mm-dd; omit to leave unchanged.
            lease_term_months: Corrected term in months; omit to leave unchanged.

        Returns:
            The corrected citation with its correction_note, or a refusal naming the
            application that already pins it.
        """
        cit = self._get_citation(citation_reference)
        note = _require_text(correction_note, "correction_note")
        for app in self.config.applications.values():
            if app.citation_reference == cit.citation_reference:
                raise DeskRefusal(
                    "citation_pinned",
                    f"Citation {cit.citation_reference} is pinned by application "
                    f"{app.application_reference}; record a new citation for the corrected "
                    f"{cit.listing_reference} version instead.",
                    "citation_reference",
                )
        updates: Dict[str, object] = {}
        if property_name is not None:
            updates["property_name"] = _require_text(property_name, "property_name")
        if unit_code is not None:
            updates["unit_code"] = _require_text(unit_code, "unit_code")
        if neighborhood_name is not None:
            updates["neighborhood_name"] = _require_text(neighborhood_name, "neighborhood_name")
        if monthly_rent_usd is not None:
            updates["monthly_rent_usd"] = _to_float(_require_number(monthly_rent_usd, "monthly_rent_usd"))
        if deposit_usd is not None:
            updates["deposit_usd"] = _to_float(_require_number(deposit_usd, "deposit_usd"))
        if available_date is not None:
            updates["available_date"] = _require_date(available_date, "available_date").isoformat()
        if lease_term_months is not None:
            updates["lease_term_months"] = _require_int(lease_term_months, "lease_term_months", 1)
        if not updates:
            raise DeskRefusal(
                "nothing_to_correct",
                "Supply at least one of property_name, unit_code, neighborhood_name, "
                "monthly_rent_usd, deposit_usd, available_date or lease_term_months to correct.",
                "correction_note",
            )
        for other in self.config.citations.values():
            if other.citation_reference == cit.citation_reference:
                continue
            if other.listing_reference != cit.listing_reference or other.version_number != cit.version_number:
                continue
            for field, value in updates.items():
                if getattr(other, field) != value:
                    raise DeskRefusal(
                        "conflicting_citation",
                        f"{cit.listing_reference} version {cit.version_number} is already recorded as "
                        f"{other.citation_reference} with {field}={getattr(other, field)!r}; the corrected "
                        f"value {value!r} contradicts it.",
                        field,
                    )
        corrected = cit.model_copy(update=dict(updates, correction_note=note))
        self.config.citations[cit.citation_reference] = corrected
        self._event(
            "citation_corrected",
            corrected.citation_reference,
            f"Corrected {corrected.listing_reference} version {corrected.version_number}: {note}",
        )
        return self._citation_dict(corrected)

    @tool
    @_guarded
    def list_listing_citations(
        self,
        listing_reference: Optional[str] = None,
        citation_status: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List the listing citations on the desk, newest first.

        Args:
            listing_reference: Restrict to one listing reference, e.g. L-2026-0142.
            citation_status: Restrict to current, superseded or withdrawn.
            limit: Page size, default 20, maximum 100.
            offset: Rows to skip, default 0.

        Returns:
            total, limit, offset and a citations array of citation summaries whose
            citation_reference feeds create_application; empty when nothing matches.
        """
        page_limit = 20 if limit is None else _require_int(limit, "limit", 1)
        if page_limit > 100:
            raise DeskRefusal("invalid_argument", "limit must not exceed 100", "limit")
        page_offset = 0 if offset is None else _require_int(offset, "offset", 0)
        status_filter = None
        if citation_status is not None:
            status_filter = _require_text(citation_status, "citation_status")
            if status_filter not in CITATION_STATUSES:
                raise DeskRefusal(
                    "invalid_argument",
                    f"citation_status must be one of {CITATION_STATUSES}",
                    "citation_status",
                )
        listing_filter = None
        if listing_reference is not None:
            listing_filter = _require_text(listing_reference, "listing_reference")
        rows = list(self.config.citations.values())
        if listing_filter is not None:
            rows = [c for c in rows if c.listing_reference == listing_filter]
        if status_filter is not None:
            rows = [c for c in rows if c.citation_status == status_filter]
        rows.sort(key=lambda c: (c.created_at_utc, c.citation_reference), reverse=True)
        total = len(rows)
        window = rows[page_offset: page_offset + page_limit]
        return {
            "total": total,
            "limit": page_limit,
            "offset": page_offset,
            "citations": [
                {
                    "citation_reference": c.citation_reference,
                    "listing_reference": c.listing_reference,
                    "version_number": c.version_number,
                    "property_name": c.property_name,
                    "unit_code": c.unit_code,
                    "neighborhood_name": c.neighborhood_name,
                    "monthly_rent_usd": c.monthly_rent_usd,
                    "deposit_usd": c.deposit_usd,
                    "available_date": c.available_date,
                    "lease_term_months": c.lease_term_months,
                    "citation_status": c.citation_status,
                    "reported_at_utc": c.reported_at_utc,
                }
                for c in window
            ],
        }

    @tool
    @_guarded
    def update_citation_standing(
        self,
        citation_reference: str,
        citation_status: str,
        reported_at_utc: Optional[str] = None,
    ) -> dict:
        """Record the listing agent's later standing report for a cited listing version.

        Superseded or withdrawn standing blocks new applications but never alters an
        offer version already issued against the citation.

        Args:
            citation_reference: The citation whose standing is reported.
            citation_status: The reported standing: current, superseded or withdrawn.
            reported_at_utc: ISO-8601 instant of the report; defaults to current time.

        Returns:
            The citation with its new citation_status and reported_at_utc; issued
            offers pinned to it are unchanged.
        """
        cit = self._get_citation(citation_reference)
        status = _require_text(citation_status, "citation_status")
        if status not in CITATION_STATUSES:
            raise DeskRefusal(
                "invalid_argument",
                f"citation_status must be one of {CITATION_STATUSES}",
                "citation_status",
            )
        now = self._now()
        if reported_at_utc is None:
            reported = now
        else:
            reported = _require_instant(reported_at_utc, "reported_at_utc")
            if reported > now:
                raise DeskRefusal(
                    "reported_in_future",
                    "reported_at_utc may not be later than the desk's current time.",
                    "reported_at_utc",
                )
        updated = cit.model_copy(
            update={"citation_status": status, "reported_at_utc": _format_utc(reported)}
        )
        self.config.citations[cit.citation_reference] = updated
        self._event(
            "citation_standing_reported",
            updated.citation_reference,
            f"Listing agent reported {updated.listing_reference} version "
            f"{updated.version_number} as {status}",
        )
        return {
            "citation_reference": updated.citation_reference,
            "listing_reference": updated.listing_reference,
            "version_number": updated.version_number,
            "citation_status": updated.citation_status,
            "reported_at_utc": updated.reported_at_utc,
        }

    # -- applications ------------------------------------------------------

    @tool
    @_guarded
    def create_application(
        self,
        citation_reference: str,
        client_reference: str,
        household_display_name: str,
        requested_move_in_date: str,
        primary_applicant_name: str,
        co_applicant_names: List[str],
        occupant_count: int,
        contact_channel: str,
        internal_notes: Optional[str] = None,
    ) -> dict:
        """Record the household's instruction to apply against one cited listing version.

        The citation must be current and the requested move-in date may not precede
        the citation's available date or the desk's local date. A client reference
        may hold only one live application per listing reference.

        Args:
            citation_reference: The citation applied against, from list_listing_citations.
            client_reference: The adviser's opaque household file reference.
            household_display_name: Household label as relayed, e.g. Alvarado household.
            requested_move_in_date: Calendar date yyyy-mm-dd the household wants.
            primary_applicant_name: Named lead applicant, e.g. Marisol Alvarado.
            co_applicant_names: Additional applicant names as strings; may be empty.
            occupant_count: Number of occupants, 1 or greater.
            contact_channel: How the household is reached, e.g. email or phone.
            internal_notes: Optional desk note.

        Returns:
            The recorded application with its application_reference, pinned listing
            reference and version, and status received; checks and drafts use that
            reference.
        """
        cit = self._get_citation(citation_reference)
        client_ref = _require_text(client_reference, "client_reference")
        display = _require_text(household_display_name, "household_display_name")
        move_in = _require_date(requested_move_in_date, "requested_move_in_date")
        primary = _require_text(primary_applicant_name, "primary_applicant_name")
        if not isinstance(co_applicant_names, list):
            raise DeskRefusal("invalid_argument", "co_applicant_names must be a list of strings", "co_applicant_names")
        co_applicants: List[str] = []
        for name in co_applicant_names:
            co_applicants.append(_require_text(name, "co_applicant_names"))
        occupants = _require_int(occupant_count, "occupant_count", 1)
        channel = _require_text(contact_channel, "contact_channel")
        notes = None if internal_notes is None else _require_text(internal_notes, "internal_notes", required=False)
        if cit.citation_status != "current":
            raise DeskRefusal(
                "citation_not_current",
                f"Citation {cit.citation_reference} ({cit.listing_reference} version "
                f"{cit.version_number}) is {cit.citation_status}; record a current citation "
                "before applying.",
                "citation_reference",
            )
        available = _require_date(cit.available_date, "available_date")
        if move_in < available:
            raise DeskRefusal(
                "move_in_before_availability",
                f"requested_move_in_date {move_in.isoformat()} precedes the cited availability "
                f"{available.isoformat()}.",
                "requested_move_in_date",
            )
        today = _local_date(self._now())
        if move_in < today:
            raise DeskRefusal(
                "move_in_in_past",
                f"requested_move_in_date {move_in.isoformat()} precedes the desk's local date "
                f"{today.isoformat()}.",
                "requested_move_in_date",
            )
        for existing in self.config.applications.values():
            if (
                existing.client_reference == client_ref
                and existing.listing_reference == cit.listing_reference
                and existing.application_status in LIVE_APPLICATION_STATUSES
            ):
                raise DeskRefusal(
                    "live_application_exists",
                    f"Client {client_ref} already has live application "
                    f"{existing.application_reference} ({existing.application_status}) for "
                    f"{cit.listing_reference}; withdraw or close it before re-applying.",
                    "client_reference",
                )
        now = self._now()
        application_reference = self._next_application()
        application = Application(
            application_reference=application_reference,
            client_reference=client_ref,
            household_display_name=display,
            citation_reference=cit.citation_reference,
            listing_reference=cit.listing_reference,
            listing_version_number=cit.version_number,
            property_name=cit.property_name,
            unit_code=cit.unit_code,
            neighborhood_name=cit.neighborhood_name,
            requested_move_in_date=move_in.isoformat(),
            primary_applicant_name=primary,
            co_applicant_names=co_applicants,
            occupant_count=occupants,
            contact_channel=channel,
            application_status="received",
            received_at_utc=_format_utc(now),
            withdrawal_reason_code=None,
            internal_notes=notes,
        )
        self.config.applications[application_reference] = application
        self._event(
            "application_recorded",
            application_reference,
            f"Application for client {client_ref} against {cit.listing_reference} version "
            f"{cit.version_number} ({cit.property_name} {cit.unit_code})",
        )
        return self._application_dict(application)

    @tool
    @_guarded
    def correct_application(
        self,
        application_reference: str,
        household_display_name: Optional[str] = None,
        primary_applicant_name: Optional[str] = None,
        co_applicant_names: Optional[List[str]] = None,
        occupant_count: Optional[int] = None,
        contact_channel: Optional[str] = None,
        requested_move_in_date: Optional[str] = None,
        internal_notes: Optional[str] = None,
    ) -> dict:
        """Fix mistyped application details, or append a note once an offer version exists.

        While no offer version exists the supplied header fields are overwritten;
        afterwards those fields are refused and only internal_notes is appended,
        because the cited listing version stays pinned.

        Args:
            application_reference: The application to correct, from list_applications.
            household_display_name: Corrected household label; omit to leave unchanged.
            primary_applicant_name: Corrected lead applicant name; omit to leave unchanged.
            co_applicant_names: Corrected co-applicant list, replacing the stored one.
            occupant_count: Corrected occupant count, 1 or greater.
            contact_channel: Corrected contact channel.
            requested_move_in_date: Corrected move-in date yyyy-mm-dd; not before the
                pinned citation's available date.
            internal_notes: Note appended to the application.

        Returns:
            The updated application with its current status and internal notes; a
            refusal lists which fields are frozen once a version exists.
        """
        app = self._get_application(application_reference)
        if app.application_status in ("withdrawn", "closed"):
            raise DeskRefusal(
                "application_not_correctable",
                f"Application {app.application_reference} is {app.application_status} and cannot be "
                "corrected.",
                "application_reference",
            )
        has_version = self._offer_for_application(app.application_reference) is not None
        header: Dict[str, object] = {}
        if household_display_name is not None:
            header["household_display_name"] = _require_text(household_display_name, "household_display_name")
        if primary_applicant_name is not None:
            header["primary_applicant_name"] = _require_text(primary_applicant_name, "primary_applicant_name")
        if co_applicant_names is not None:
            if not isinstance(co_applicant_names, list):
                raise DeskRefusal("invalid_argument", "co_applicant_names must be a list of strings", "co_applicant_names")
            header["co_applicant_names"] = [
                _require_text(n, "co_applicant_names") for n in co_applicant_names
            ]
        if occupant_count is not None:
            header["occupant_count"] = _require_int(occupant_count, "occupant_count", 1)
        if contact_channel is not None:
            header["contact_channel"] = _require_text(contact_channel, "contact_channel")
        if requested_move_in_date is not None:
            move_in = _require_date(requested_move_in_date, "requested_move_in_date")
            cit = self.config.citations.get(app.citation_reference)
            if cit is not None:
                available = _require_date(cit.available_date, "available_date")
                if move_in < available:
                    raise DeskRefusal(
                        "move_in_before_availability",
                        f"requested_move_in_date {move_in.isoformat()} precedes the cited "
                        f"availability {available.isoformat()}.",
                        "requested_move_in_date",
                    )
            header["requested_move_in_date"] = move_in.isoformat()
        if has_version and header:
            raise DeskRefusal(
                "application_header_frozen",
                f"Application {app.application_reference} already has an offer version, so "
                f"{sorted(header)} cannot be changed; record an internal note instead.",
                sorted(header)[0],
            )
        note = None
        if internal_notes is not None:
            note = _require_text(internal_notes, "internal_notes", required=False)
        if not header and note is None:
            raise DeskRefusal(
                "nothing_to_correct",
                "Supply at least one application field or an internal note to correct.",
                "application_reference",
            )
        updates: Dict[str, object] = dict(header)
        if note is not None:
            existing_note = app.internal_notes
            if has_version and existing_note:
                updates["internal_notes"] = f"{existing_note}\n{note}"
            else:
                updates["internal_notes"] = note
        corrected = app.model_copy(update=updates)
        self.config.applications[app.application_reference] = corrected
        self._event(
            "application_corrected",
            corrected.application_reference,
            f"Corrected {sorted(updates)} on application {corrected.application_reference}",
        )
        return self._application_dict(corrected)

    @tool
    @_guarded
    def list_applications(
        self,
        client_reference: Optional[str] = None,
        listing_reference: Optional[str] = None,
        application_status: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List applications by household, listing or status, newest first.

        Args:
            client_reference: Restrict to one household file, e.g. MR-ALV-2026.
            listing_reference: Restrict to one listing reference.
            application_status: Restrict to one case status such as offer_accepted.
            limit: Page size, default 20, maximum 100.
            offset: Rows to skip, default 0.

        Returns:
            total, limit, offset and an applications array carrying each
            application_reference, pinned listing version, unit, status and current
            offer reference and version number.
        """
        page_limit = 20 if limit is None else _require_int(limit, "limit", 1)
        if page_limit > 100:
            raise DeskRefusal("invalid_argument", "limit must not exceed 100", "limit")
        page_offset = 0 if offset is None else _require_int(offset, "offset", 0)
        status_filter = None
        if application_status is not None:
            status_filter = _require_text(application_status, "application_status")
            if status_filter not in APPLICATION_STATUSES:
                raise DeskRefusal(
                    "invalid_argument",
                    f"application_status must be one of {APPLICATION_STATUSES}",
                    "application_status",
                )
        client_filter = None if client_reference is None else _require_text(client_reference, "client_reference")
        listing_filter = None if listing_reference is None else _require_text(listing_reference, "listing_reference")
        rows = list(self.config.applications.values())
        if client_filter is not None:
            rows = [a for a in rows if a.client_reference == client_filter]
        if listing_filter is not None:
            rows = [a for a in rows if a.listing_reference == listing_filter]
        if status_filter is not None:
            rows = [a for a in rows if a.application_status == status_filter]
        rows.sort(key=lambda a: (a.received_at_utc, a.application_reference), reverse=True)
        total = len(rows)
        window = rows[page_offset: page_offset + page_limit]
        applications = []
        for app in window:
            offer_ref = self._offer_for_application(app.application_reference)
            current = self._current_version(offer_ref) if offer_ref else None
            applications.append(
                {
                    "application_reference": app.application_reference,
                    "client_reference": app.client_reference,
                    "household_display_name": app.household_display_name,
                    "listing_reference": app.listing_reference,
                    "listing_version_number": app.listing_version_number,
                    "unit_code": app.unit_code,
                    "application_status": app.application_status,
                    "current_offer_reference": offer_ref,
                    "current_version_number": current.version_number if current else None,
                }
            )
        return {
            "total": total,
            "limit": page_limit,
            "offset": page_offset,
            "applications": applications,
        }

    @tool
    @_guarded
    def get_application(self, application_reference: str) -> dict:
        """Read one full case: header, cited terms, checks, draft, versions and tenancy.

        Args:
            application_reference: The application to read, from list_applications.

        Returns:
            The application with its citation snapshot, every referencing check with
            its status, the open draft if any, all offer versions and the tenancy
            reference, so the negotiator can see what evidence and terms exist.
        """
        app = self._get_application(application_reference)
        cit = self.config.citations.get(app.citation_reference)
        check_rows = [
            c for c in self.config.checks.values()
            if c.application_reference == app.application_reference
        ]
        check_rows.sort(key=lambda c: (c.reported_at_utc, c.check_reference))
        checks = [self._check_dict(c) for c in check_rows]
        draft = self._open_draft(app.application_reference)
        offer_ref = self._offer_for_application(app.application_reference)
        versions = [self._version_dict(v) for v in self._versions(offer_ref)] if offer_ref else []
        tenancy = self._tenancy_for_application(app.application_reference)
        draft_ids = [
            d.draft_id for d in self.config.drafts.values()
            if d.application_reference == app.application_reference
        ]
        events = [
            ev.model_dump()
            for ev in self.config.events
            if ev.subject_reference == app.application_reference
            or (offer_ref is not None and ev.subject_reference.startswith(offer_ref))
            or (tenancy is not None and ev.subject_reference == tenancy.tenancy_reference)
            or any(ev.subject_reference == draft_id for draft_id in draft_ids)
        ]
        body = self._application_dict(app)
        body["citation"] = self._citation_dict(cit) if cit else None
        body["referencing_checks"] = checks
        body["open_draft"] = draft.model_dump() if draft else None
        body["offer_reference"] = offer_ref
        body["offer_versions"] = versions
        body["tenancy_reference"] = tenancy.model_dump() if tenancy else None
        body["events"] = events
        return body

    # -- referencing -------------------------------------------------------

    def _referencing_standing(self, app: Application) -> Dict[str, object]:
        today = _local_date(self._now())
        cit = self.config.citations.get(app.citation_reference)
        rent = Decimal(str(cit.monthly_rent_usd)) if cit else Decimal("0")
        latest: Dict[str, ReferencingCheck] = {}
        for chk in self.config.checks.values():
            if chk.application_reference != app.application_reference or chk.check_status != "current":
                continue
            previous = latest.get(chk.check_type)
            if previous is None or (chk.reported_at_utc, chk.check_reference) > (
                previous.reported_at_utc,
                previous.check_reference,
            ):
                latest[chk.check_type] = chk
        checks: List[Dict[str, object]] = []
        missing: List[str] = []
        expired: List[str] = []
        failing: List[str] = []
        conditions: List[str] = []
        for check_type in REQUIRED_CHECK_TYPES:
            chk = latest.get(check_type)
            if chk is None:
                missing.append(check_type)
                checks.append(
                    {
                        "check_type": check_type,
                        "check_reference": None,
                        "outcome": None,
                        "valid_through_date": None,
                        "state": "missing",
                    }
                )
                continue
            state = "valid"
            if chk.valid_through_date is not None:
                if _parse_calendar_date(chk.valid_through_date, "valid_through_date") < today:
                    state = "expired"
                    expired.append(check_type)
            if chk.outcome == "fail":
                failing.append(check_type)
            elif chk.outcome in ("insufficient", "not_run"):
                failing.append(check_type)
            elif chk.outcome == "conditional":
                conditions.append(f"{check_type}: {chk.notes or 'condition not stated'}")
            checks.append(
                {
                    "check_type": check_type,
                    "check_reference": chk.check_reference,
                    "outcome": chk.outcome,
                    "valid_through_date": chk.valid_through_date,
                    "state": state,
                }
            )
        identity = latest.get("identity")
        if identity is not None:
            checks.append(
                {
                    "check_type": "identity",
                    "check_reference": identity.check_reference,
                    "outcome": identity.outcome,
                    "valid_through_date": identity.valid_through_date,
                    "state": "valid",
                }
            )
        income_check = latest.get("income_employment")
        income = income_check.verified_gross_monthly_income_usd if income_check else None
        required_income = rent * INCOME_MULTIPLE
        income_met = income is not None and Decimal(str(income)) >= required_income
        gate = not missing and not expired and not failing and income_met
        return {
            "evaluated_at_utc": _format_utc(self._now()),
            "checks": checks,
            "missing_types": missing,
            "expired_types": expired,
            "failing_types": failing,
            "conditional_conditions": conditions,
            "verified_gross_monthly_income_usd": income,
            "required_monthly_income_usd": float(required_income.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
            "income_multiple_met": income_met,
            "gate_passed": gate,
        }

    @tool
    @_guarded
    def get_referencing_standing(self, application_reference: str) -> dict:
        """Summarise which required screening types are satisfied, missing or expired.

        Expiry is computed from the desk's current time and never persisted. Offer
        issuance is gated on this read.

        Args:
            application_reference: The application whose referencing is assessed.

        Returns:
            Per-type current results with their state, the missing, expired and
            failing type lists, the verified income against the required income,
            and gate_passed, which must be true before an offer version is issued.
        """
        app = self._get_application(application_reference)
        standing = self._referencing_standing(app)
        return {
            "application_reference": app.application_reference,
            "evaluated_at_utc": standing["evaluated_at_utc"],
            "checks": standing["checks"],
            "missing_types": standing["missing_types"],
            "expired_types": standing["expired_types"],
            "failing_types": standing["failing_types"],
            "conditional_conditions": standing["conditional_conditions"],
            "verified_gross_monthly_income_usd": standing["verified_gross_monthly_income_usd"],
            "required_monthly_income_usd": standing["required_monthly_income_usd"],
            "income_multiple_met": standing["income_multiple_met"],
            "gate_passed": standing["gate_passed"],
        }

    @tool
    @_guarded
    def record_referencing_check(
        self,
        application_reference: str,
        check_type: str,
        outcome: str,
        source_name: str,
        reported_at_utc: Optional[str] = None,
        valid_through_date: Optional[str] = None,
        verified_gross_monthly_income_usd: Optional[float] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Record one dated screening result, superseding the earlier current result of that type.

        Nothing is deleted: the earlier current check becomes superseded and is named
        by supersedes_check_reference. The first check moves the case to referencing.

        Args:
            application_reference: The application being screened.
            check_type: credit_report, criminal_background, eviction_history,
                income_employment, prior_landlord or identity.
            outcome: pass, conditional, fail, insufficient or not_run.
            source_name: Who reported the result.
            reported_at_utc: ISO-8601 instant the result was reported; defaults to
                current time and may not be later.
            valid_through_date: Calendar date yyyy-mm-dd the evidence ages out.
            verified_gross_monthly_income_usd: Required for income_employment and
                refused for other types.
            notes: Condition wording for a conditional result or screening remarks.

        Returns:
            The recorded check with its check_reference, status current and the
            superseded check reference, if any.
        """
        app = self._get_application(application_reference)
        if app.application_status in ("declined", "withdrawn", "closed"):
            raise DeskRefusal(
                "application_not_open",
                f"Application {app.application_reference} is {app.application_status}; "
                "referencing checks can no longer be recorded.",
                "application_reference",
            )
        kind = _require_text(check_type, "check_type")
        if kind not in CHECK_TYPES:
            raise DeskRefusal("invalid_argument", f"check_type must be one of {CHECK_TYPES}", "check_type")
        result = _require_text(outcome, "outcome")
        if result not in CHECK_OUTCOMES:
            raise DeskRefusal("invalid_argument", f"outcome must be one of {CHECK_OUTCOMES}", "outcome")
        source = _require_text(source_name, "source_name")
        now = self._now()
        if reported_at_utc is None:
            reported = now
        else:
            reported = _require_instant(reported_at_utc, "reported_at_utc")
            if reported > now:
                raise DeskRefusal(
                    "reported_in_future",
                    "reported_at_utc may not be later than the desk's current time.",
                    "reported_at_utc",
                )
        valid_through = None
        if valid_through_date is not None:
            valid_day = _require_date(valid_through_date, "valid_through_date")
            if valid_day < _local_date(reported):
                raise DeskRefusal(
                    "valid_through_before_report",
                    f"valid_through_date {valid_day.isoformat()} precedes the reported local date "
                    f"{_local_date(reported).isoformat()}.",
                    "valid_through_date",
                )
            valid_through = valid_day.isoformat()
        income = None
        if kind == "income_employment":
            if verified_gross_monthly_income_usd is None:
                raise DeskRefusal(
                    "income_required",
                    "verified_gross_monthly_income_usd is required for an income_employment check.",
                    "verified_gross_monthly_income_usd",
                )
            income = _to_float(
                _require_number(verified_gross_monthly_income_usd, "verified_gross_monthly_income_usd")
            )
        elif verified_gross_monthly_income_usd is not None:
            raise DeskRefusal(
                "income_not_applicable",
                "verified_gross_monthly_income_usd applies only to income_employment checks.",
                "verified_gross_monthly_income_usd",
            )
        note = None if notes is None else _require_text(notes, "notes", required=False)
        previous = None
        for chk in self.config.checks.values():
            if (
                chk.application_reference == app.application_reference
                and chk.check_type == kind
                and chk.check_status == "current"
            ):
                if previous is None or chk.check_reference > previous.check_reference:
                    previous = chk
        if previous is not None:
            self.config.checks[previous.check_reference] = previous.model_copy(
                update={"check_status": "superseded"}
            )
        check_reference = self._next_check()
        check = ReferencingCheck(
            check_reference=check_reference,
            application_reference=app.application_reference,
            check_type=kind,
            outcome=result,
            source_name=source,
            reported_at_utc=_format_utc(reported),
            valid_through_date=valid_through,
            verified_gross_monthly_income_usd=income,
            notes=note,
            check_status="current",
            supersedes_check_reference=previous.check_reference if previous else None,
            void_reason=None,
        )
        self.config.checks[check_reference] = check
        if app.application_status == "received":
            self.config.applications[app.application_reference] = app.model_copy(
                update={"application_status": "referencing"}
            )
        self._event(
            "check_recorded",
            check_reference,
            f"{kind} result {result} for application {app.application_reference}"
            + (f" superseding {previous.check_reference}" if previous else ""),
        )
        return self._check_dict(check)

    @tool
    @_guarded
    def void_referencing_check(self, check_reference: str, void_reason: str) -> dict:
        """Retire a current referencing result recorded in error without deleting it.

        If voiding leaves the type with no current result, the referencing standing
        reports that type as missing again.

        Args:
            check_reference: The current check to void, from get_application.
            void_reason: Why the result is being retired.

        Returns:
            The voided check with its original outcome retained and void_reason set;
            superseded or already void checks are refused.
        """
        chk = self.config.checks.get(check_reference)
        if chk is None:
            raise DeskRefusal(
                "unknown_check",
                f"No referencing check {check_reference!r} is recorded; read get_application.",
                "check_reference",
            )
        if chk.check_status != "current":
            raise DeskRefusal(
                "check_not_current",
                f"Check {check_reference} is {chk.check_status}; only a current check can be voided.",
                "check_reference",
            )
        reason = _require_text(void_reason, "void_reason")
        voided = chk.model_copy(update={"check_status": "void", "void_reason": reason})
        self.config.checks[check_reference] = voided
        self._event(
            "check_voided",
            check_reference,
            f"Voided {voided.check_type} check for application {voided.application_reference}: {reason}",
        )
        return self._check_dict(voided)

    # -- offer drafts and versions -----------------------------------------

    def _validate_terms_against_citation(
        self, reason: str, rent: Decimal, deposit: Decimal, cit: ListingCitation
    ) -> None:
        if reason in ("rent_or_deposit_correction", "listing_version_repin"):
            return
        cit_rent = Decimal(str(cit.monthly_rent_usd))
        cit_deposit = Decimal(str(cit.deposit_usd))
        if rent != cit_rent:
            raise DeskRefusal(
                "terms_differ_from_citation",
                f"Citation {cit.citation_reference} records monthly rent USD "
                f"{cit.monthly_rent_usd:.2f}; a different rent needs reason "
                "rent_or_deposit_correction.",
                "monthly_rent_usd",
            )
        if deposit != cit_deposit:
            raise DeskRefusal(
                "terms_differ_from_citation",
                f"Citation {cit.citation_reference} records deposit USD "
                f"{cit.deposit_usd:.2f}; a different deposit needs reason "
                "rent_or_deposit_correction.",
                "deposit_usd",
            )

    @tool
    @_guarded
    def save_offer_draft(
        self,
        application_reference: str,
        monthly_rent_usd: float,
        deposit_usd: float,
        lease_start_date: str,
        lease_term_months: int,
        version_reason_code: str,
        change_summary: str,
        citation_reference: Optional[str] = None,
        change_basis_reference: Optional[str] = None,
        response_deadline_local: Optional[str] = None,
        internal_notes: Optional[str] = None,
    ) -> dict:
        """Stage the next offer's terms on an unsent draft before any version is numbered.

        One open draft exists per application and is overwritten in place. Nothing
        here is published to a standing read or visible to a peer until issued.

        Args:
            application_reference: The application the draft belongs to.
            monthly_rent_usd: Proposed monthly rent in USD, two decimals; must match
                the pinned citation unless the reason is rent_or_deposit_correction.
            deposit_usd: Proposed deposit in USD, two decimals; same match rule.
            lease_start_date: Proposed lease start yyyy-mm-dd; not before the pinned
                citation's available date.
            lease_term_months: Proposed term in months, 1 or greater.
            version_reason_code: One of the seven offer version reason codes.
            change_summary: What changed against the base version, including any
                conditional referencing condition; copied onto the issued version.
            citation_reference: Citation the new version pins; defaults to the
                application's citation and may change only for listing_version_repin.
            change_basis_reference: Opaque external cause such as the key-release
                delay notice reference.
            response_deadline_local: Proposed deadline as an America/Chicago offset
                ISO-8601 datetime; omit for issue date + 5 days at 17:30.
            internal_notes: Desk working note; never published.

        Returns:
            The open draft with its draft_id, base_version_number and staged terms,
            which issue_offer_version or issue_superseding_version numbers.
        """
        app = self._get_application(application_reference)
        if app.application_status in ("declined", "withdrawn", "closed"):
            raise DeskRefusal(
                "application_not_open",
                f"Application {app.application_reference} is {app.application_status}; no draft can "
                "be staged.",
                "application_reference",
            )
        rent = _require_number(monthly_rent_usd, "monthly_rent_usd")
        deposit = _require_number(deposit_usd, "deposit_usd")
        start = _require_date(lease_start_date, "lease_start_date")
        term = _require_int(lease_term_months, "lease_term_months", 1)
        reason = _require_text(version_reason_code, "version_reason_code")
        if reason not in VERSION_REASON_CODES:
            raise DeskRefusal(
                "invalid_argument",
                f"version_reason_code must be one of {VERSION_REASON_CODES}",
                "version_reason_code",
            )
        summary = _require_text(change_summary, "change_summary")
        if citation_reference is None:
            citation_ref = app.citation_reference
        else:
            citation_ref = _require_text(citation_reference, "citation_reference")
            if citation_ref != app.citation_reference and reason != "listing_version_repin":
                raise DeskRefusal(
                    "citation_repin_requires_reason",
                    f"Citation {app.citation_reference} is pinned for application "
                    f"{app.application_reference}; pinning {citation_ref} instead requires reason "
                    "listing_version_repin.",
                    "citation_reference",
                )
        cit = self._get_citation(citation_ref)
        if cit.citation_status != "current":
            raise DeskRefusal(
                "citation_not_current",
                f"Citation {cit.citation_reference} is {cit.citation_status}; pin a current citation "
                "before drafting terms.",
                "citation_reference",
            )
        self._validate_terms_against_citation(reason, rent, deposit, cit)
        available = _require_date(cit.available_date, "available_date")
        if start < available:
            raise DeskRefusal(
                "lease_start_before_availability",
                f"lease_start_date {start.isoformat()} precedes the cited availability "
                f"{available.isoformat()}.",
                "lease_start_date",
            )
        deadline = None
        if response_deadline_local is not None:
            deadline_instant = _require_instant(response_deadline_local, "response_deadline_local")
            if deadline_instant <= self._now():
                raise DeskRefusal(
                    "deadline_not_after_issue",
                    f"response_deadline_local {response_deadline_local} must fall after the desk's "
                    f"current time {_format_utc(self._now())}.",
                    "response_deadline_local",
                )
            deadline = response_deadline_local
        basis = None
        if change_basis_reference is not None:
            basis = _require_text(change_basis_reference, "change_basis_reference")
        notes = None if internal_notes is None else _require_text(internal_notes, "internal_notes", required=False)
        offer_ref = self._offer_for_application(app.application_reference)
        current = self._current_version(offer_ref) if offer_ref else None
        base_number = current.version_number if current else None
        now = self._now()
        existing = self._open_draft(app.application_reference)
        if existing is not None:
            draft = existing.model_copy(
                update={
                    "base_version_number": base_number,
                    "citation_reference": cit.citation_reference,
                    "monthly_rent_usd": _to_float(rent),
                    "deposit_usd": _to_float(deposit),
                    "lease_start_date": start.isoformat(),
                    "lease_term_months": term,
                    "version_reason_code": reason,
                    "change_summary": summary,
                    "change_basis_reference": basis,
                    "response_deadline_local": deadline,
                    "internal_notes": notes,
                    "updated_at_utc": _format_utc(now),
                }
            )
        else:
            draft = OfferDraft(
                draft_id=self._next_draft(),
                draft_status="open",
                application_reference=app.application_reference,
                base_version_number=base_number,
                citation_reference=cit.citation_reference,
                monthly_rent_usd=_to_float(rent),
                deposit_usd=_to_float(deposit),
                lease_start_date=start.isoformat(),
                lease_term_months=term,
                version_reason_code=reason,
                change_summary=summary,
                change_basis_reference=basis,
                response_deadline_local=deadline,
                internal_notes=notes,
                issued_offer_reference=None,
                issued_version_number=None,
                created_at_utc=_format_utc(now),
                updated_at_utc=_format_utc(now),
            )
        self.config.drafts[draft.draft_id] = draft
        self._event(
            "draft_saved",
            draft.draft_id,
            f"Draft for application {app.application_reference}: reason {reason}, lease start "
            f"{start.isoformat()}" + (f", supersedes v{base_number}" if base_number else ""),
        )
        return draft.model_dump()

    def _issue_from_draft(
        self,
        draft: OfferDraft,
        cit: ListingCitation,
        base: Optional[OfferVersion],
        offer_reference: str,
        version_number: int,
        issued_at: datetime,
        basis: Optional[str],
    ) -> OfferVersion:
        rent = Decimal(str(draft.monthly_rent_usd))
        deposit = Decimal(str(draft.deposit_usd))
        term = draft.lease_term_months
        if base is not None and draft.version_reason_code in (
            "building_key_release_delay",
            "deadline_extension",
        ):
            deposit = Decimal(str(base.deposit_usd))
            term = base.lease_term_months
        start = _require_date(draft.lease_start_date, "lease_start_date")
        end = _lease_end(start, term)
        prorated, charged, in_month = _proration(rent, start)
        deadline = draft.response_deadline_local or _default_deadline(issued_at)
        return OfferVersion(
            offer_reference=offer_reference,
            version_number=version_number,
            application_reference=draft.application_reference,
            citation_reference=cit.citation_reference,
            listing_reference=cit.listing_reference,
            listing_version_number=cit.version_number,
            property_name=cit.property_name,
            unit_code=cit.unit_code,
            neighborhood_name=cit.neighborhood_name,
            monthly_rent_usd=_to_float(rent),
            deposit_usd=_to_float(deposit),
            lease_start_date=start.isoformat(),
            lease_end_date=end.isoformat(),
            lease_term_months=term,
            prorated_first_month_usd=_to_float(prorated) if prorated is not None else None,
            proration_days_charged=charged,
            proration_days_in_month=in_month,
            response_deadline_local=deadline,
            issued_at_utc=_format_utc(issued_at),
            issued_by=DESK_ACTOR,
            version_reason_code=draft.version_reason_code,
            change_summary=draft.change_summary,
            change_basis_reference=basis,
            supersedes_version_number=base.version_number if base else None,
            version_status="issued",
            adverse_action_notice_required=False,
        )

    def _conditional_conditions(self, application_reference: str) -> List[str]:
        app = self._get_application(application_reference)
        standing = self._referencing_standing(app)
        return list(standing["conditional_conditions"])

    @tool
    @_guarded
    def issue_offer_version(self, draft_id: str) -> dict:
        """Number the open draft as offer version 1 and mint the offer reference.

        Refuses unless the referencing gate passes: every required type has a
        current, non-expired result that is not fail, insufficient or not_run, and
        verified gross monthly income is at least 3.0x the cited rent. A conditional
        result blocks issue unless its condition is written into change_summary.

        Args:
            draft_id: The open first-offer draft to number, from save_offer_draft.

        Returns:
            The issued version 1 with derived lease end, any prorated first month,
            response deadline and reason code; peers cite offer_reference and
            version_number.
        """
        draft = self.config.drafts.get(draft_id)
        if draft is None:
            raise DeskRefusal(
                "unknown_draft",
                f"No offer draft {draft_id!r} is recorded; read get_application.",
                "draft_id",
            )
        if draft.draft_status != "open":
            raise DeskRefusal(
                "draft_not_open",
                f"Draft {draft_id} is {draft.draft_status}; save a new draft to stage terms.",
                "draft_id",
            )
        if draft.base_version_number is not None:
            raise DeskRefusal(
                "draft_supersedes_version",
                f"Draft {draft_id} is staged to supersede version {draft.base_version_number}; "
                "use issue_superseding_version.",
                "draft_id",
            )
        app = self._get_application(draft.application_reference)
        if self._offer_for_application(app.application_reference) is not None:
            raise DeskRefusal(
                "offer_already_exists",
                f"Application {app.application_reference} already has an offer; issue a superseding "
                "version instead of a first version.",
                "draft_id",
            )
        cit = self._get_citation(draft.citation_reference)
        if cit.citation_status != "current":
            raise DeskRefusal(
                "citation_not_current",
                f"Citation {cit.citation_reference} is {cit.citation_status}; an offer version may "
                "only be issued against a current citation.",
                "citation_reference",
            )
        standing = self._referencing_standing(app)
        if not standing["gate_passed"]:
            raise DeskRefusal(
                "referencing_gate_failed",
                f"Referencing for application {app.application_reference} is not complete: "
                f"missing {standing['missing_types']}, expired {standing['expired_types']}, "
                f"failing {standing['failing_types']}, income multiple met "
                f"{standing['income_multiple_met']}.",
                "application_reference",
            )
        for condition in standing["conditional_conditions"]:
            if condition not in draft.change_summary:
                raise DeskRefusal(
                    "conditional_not_stated",
                    f"Conditional referencing result requires its condition in change_summary: "
                    f"{condition}",
                    "change_summary",
                )
        rent = Decimal(str(draft.monthly_rent_usd))
        deposit = Decimal(str(draft.deposit_usd))
        self._validate_terms_against_citation(draft.version_reason_code, rent, deposit, cit)
        start = _require_date(draft.lease_start_date, "lease_start_date")
        available = _require_date(cit.available_date, "available_date")
        if start < available:
            raise DeskRefusal(
                "lease_start_before_availability",
                f"lease_start_date {start.isoformat()} precedes the cited availability "
                f"{available.isoformat()}.",
                "lease_start_date",
            )
        now = self._now()
        offer_reference = self._next_offer()
        version = self._issue_from_draft(
            draft, cit, None, offer_reference, 1, now, draft.change_basis_reference
        )
        if _parse_instant(version.response_deadline_local) <= now:
            raise DeskRefusal(
                "deadline_not_after_issue",
                f"response_deadline_local {version.response_deadline_local} must fall after the "
                f"issue instant {_format_utc(now)}.",
                "response_deadline_local",
            )
        self.config.offer_versions[f"{offer_reference}#v1"] = version
        self.config.drafts[draft.draft_id] = draft.model_copy(
            update={
                "draft_status": "issued",
                "issued_offer_reference": offer_reference,
                "issued_version_number": 1,
                "updated_at_utc": _format_utc(now),
            }
        )
        self.config.applications[app.application_reference] = app.model_copy(
            update={"application_status": "offer_issued"}
        )
        self._event(
            "version_issued",
            f"{offer_reference}#v1",
            f"Issued {offer_reference} version 1 for application {app.application_reference}: "
            f"lease {version.lease_start_date} to {version.lease_end_date}, reason "
            f"{version.version_reason_code}",
        )
        return self._version_dict(version)

    @tool
    @_guarded
    def issue_superseding_version(self, draft_id: str, change_basis_reference: Optional[str] = None) -> dict:
        """Number the open draft as the next offer version, superseding the current one.

        The base version must be the current one and must not be declined or
        withdrawn. When the base is already accepted a recorded external cause is
        required. The deposit and term carry forward for a date-only reason code, the
        prorated first month is recomputed from the new start, the base version
        becomes superseded with its acceptance retained, and the tenancy reference
        moves to awaiting_acceptance.

        Args:
            draft_id: The open draft staged to supersede the current version.
            change_basis_reference: Opaque external cause, e.g. the building manager's
                key-release delay notice reference; required when the base is accepted.

        Returns:
            The new version with its number, recomputed proration, the tenancy
            reference and its awaiting_acceptance status.
        """
        draft = self.config.drafts.get(draft_id)
        if draft is None:
            raise DeskRefusal(
                "unknown_draft",
                f"No offer draft {draft_id!r} is recorded; read get_application.",
                "draft_id",
            )
        if draft.draft_status != "open":
            raise DeskRefusal(
                "draft_not_open",
                f"Draft {draft_id} is {draft.draft_status}; save a new draft to stage terms.",
                "draft_id",
            )
        if draft.base_version_number is None:
            raise DeskRefusal(
                "draft_is_first_offer",
                f"Draft {draft_id} stages a first offer; use issue_offer_version.",
                "draft_id",
            )
        if draft.version_reason_code == "initial_offer":
            raise DeskRefusal(
                "invalid_argument",
                "A superseding version cannot carry reason initial_offer.",
                "version_reason_code",
            )
        app = self._get_application(draft.application_reference)
        offer_reference = self._offer_for_application(app.application_reference)
        if offer_reference is None:
            raise DeskRefusal(
                "no_offer",
                f"Application {app.application_reference} has no offer to supersede.",
                "application_reference",
            )
        current = self._current_version(offer_reference)
        if current is None or current.version_number != draft.base_version_number:
            raise DeskRefusal(
                "base_not_current",
                f"Draft {draft_id} supersedes version {draft.base_version_number}, but the current "
                f"version is {current.version_number if current else None}; save the draft again.",
                "draft_id",
            )
        if current.version_status in ("declined", "withdrawn", "superseded"):
            raise DeskRefusal(
                "base_not_supersedable",
                f"Version {current.version_number} is {current.version_status} and cannot be "
                "superseded.",
                "version_number",
            )
        cit = self._get_citation(draft.citation_reference)
        if cit.citation_status != "current":
            raise DeskRefusal(
                "citation_not_current",
                f"Citation {cit.citation_reference} is {cit.citation_status}; a superseding version "
                "may only be issued against a current citation.",
                "citation_reference",
            )
        standing = self._referencing_standing(app)
        blocking = [
            t for t in standing["failing_types"]
            if t in REQUIRED_CHECK_TYPES
        ]
        if blocking:
            raise DeskRefusal(
                "referencing_blocking",
                f"Required referencing types {blocking} currently fail or are insufficient; a "
                "superseding version cannot be issued.",
                "application_reference",
            )
        basis = change_basis_reference
        if basis is None:
            basis = draft.change_basis_reference
        elif draft.change_basis_reference is not None and basis != draft.change_basis_reference:
            raise DeskRefusal(
                "basis_mismatch",
                f"change_basis_reference {basis!r} differs from the staged draft basis "
                f"{draft.change_basis_reference!r}.",
                "change_basis_reference",
            )
        base_accepted = current.accepted_at_utc is not None
        if base_accepted and not (basis and str(basis).strip()):
            raise DeskRefusal(
                "external_cause_required",
                f"Version {current.version_number} is already accepted; a supersede needs a recorded "
                "external cause such as the key-release delay notice reference.",
                "change_basis_reference",
            )
        rent = Decimal(str(draft.monthly_rent_usd))
        deposit = Decimal(str(draft.deposit_usd))
        self._validate_terms_against_citation(draft.version_reason_code, rent, deposit, cit)
        start = _require_date(draft.lease_start_date, "lease_start_date")
        available = _require_date(cit.available_date, "available_date")
        if start < available:
            raise DeskRefusal(
                "lease_start_before_availability",
                f"lease_start_date {start.isoformat()} precedes the cited availability "
                f"{available.isoformat()}.",
                "lease_start_date",
            )
        now = self._now()
        next_number = current.version_number + 1
        version = self._issue_from_draft(draft, cit, current, offer_reference, next_number, now, basis)
        if _parse_instant(version.response_deadline_local) <= now:
            raise DeskRefusal(
                "deadline_not_after_issue",
                f"response_deadline_local {version.response_deadline_local} must fall after the "
                f"issue instant {_format_utc(now)}.",
                "response_deadline_local",
            )
        self.config.offer_versions[f"{offer_reference}#v{next_number}"] = version
        self.config.offer_versions[f"{offer_reference}#v{current.version_number}"] = (
            current.model_copy(update={"version_status": "superseded"})
        )
        self.config.drafts[draft.draft_id] = draft.model_copy(
            update={
                "draft_status": "issued",
                "issued_offer_reference": offer_reference,
                "issued_version_number": next_number,
                "updated_at_utc": _format_utc(now),
            }
        )
        self.config.applications[app.application_reference] = app.model_copy(
            update={"application_status": "offer_issued"}
        )
        tenancy = self._tenancy_for_application(app.application_reference)
        if tenancy is not None:
            self.config.tenancies[tenancy.tenancy_reference] = tenancy.model_copy(
                update={"tenancy_status": "awaiting_acceptance"}
            )
        self._event(
            "version_superseded",
            f"{offer_reference}#v{current.version_number}",
            f"Version {current.version_number} superseded by version {next_number}: "
            f"{draft.version_reason_code}",
        )
        self._event(
            "version_issued",
            f"{offer_reference}#v{next_number}",
            f"Issued {offer_reference} version {next_number} for application "
            f"{app.application_reference}: lease {version.lease_start_date} to "
            f"{version.lease_end_date}, reason {version.version_reason_code}"
            + (f", basis {basis}" if basis else ""),
        )
        body = self._version_dict(version)
        if tenancy is not None:
            body["tenancy_reference"] = tenancy.tenancy_reference
            body["tenancy_status"] = "awaiting_acceptance"
        else:
            body["tenancy_reference"] = None
            body["tenancy_status"] = None
        return body

    # -- acceptance, decline, withdrawal ----------------------------------

    def _bind_tenancy(
        self, app: Application, version: OfferVersion, bound_at: datetime
    ) -> TenancyReference:
        tenancy = self._tenancy_for_application(app.application_reference)
        if tenancy is None:
            tenancy = TenancyReference(
                tenancy_reference=self._next_tenancy(),
                application_reference=app.application_reference,
                client_reference=app.client_reference,
                offer_reference=version.offer_reference,
                accepted_version_number=version.version_number,
                lease_start_date=version.lease_start_date,
                lease_end_date=version.lease_end_date,
                monthly_rent_usd=version.monthly_rent_usd,
                deposit_usd=version.deposit_usd,
                unit_code=version.unit_code,
                tenancy_status="issued",
                issued_at_utc=_format_utc(bound_at),
                last_bound_at_utc=_format_utc(bound_at),
            )
        else:
            tenancy = tenancy.model_copy(
                update={
                    "offer_reference": version.offer_reference,
                    "accepted_version_number": version.version_number,
                    "lease_start_date": version.lease_start_date,
                    "lease_end_date": version.lease_end_date,
                    "monthly_rent_usd": version.monthly_rent_usd,
                    "deposit_usd": version.deposit_usd,
                    "unit_code": version.unit_code,
                    "tenancy_status": "issued",
                    "last_bound_at_utc": _format_utc(bound_at),
                }
            )
        self.config.tenancies[tenancy.tenancy_reference] = tenancy
        return tenancy

    @tool
    @_guarded
    def record_acceptance(
        self,
        offer_reference: str,
        version_number: int,
        accepted_by_name: str,
        acceptance_method: str,
        accepted_at_utc: Optional[str] = None,
        acceptance_basis_reference: Optional[str] = None,
    ) -> dict:
        """Record the household's acceptance of one exact current offer version.

        The version must be the current one and still issued, and the acceptance must
        fall inside its America/Chicago response deadline. A carried acceptance needs
        a basis reference and is refused when rent, deposit or term length changed
        against the base version.

        Args:
            offer_reference: The offer being accepted.
            version_number: The exact current version accepted.
            accepted_by_name: Who signed, e.g. Marisol Alvarado.
            acceptance_method: written, electronic or in_person.
            accepted_at_utc: ISO-8601 instant the household accepted; defaults to the
                desk's current time and may not precede issue or follow it.
            acceptance_basis_reference: Opaque basis for a carried acceptance, naming
                the earlier acceptance plus the delay notice; omit for a fresh one.

        Returns:
            The accepted version and the stable tenancy_reference object, which is
            issued or re-bound to this version and is the building manager's gate.
        """
        self._get_offer(offer_reference)
        version = self._get_version(offer_reference, _require_int(version_number, "version_number", 1))
        current = self._current_version(offer_reference)
        if current is None or current.version_number != version.version_number:
            raise DeskRefusal(
                "version_not_current",
                f"Version {version.version_number} of {offer_reference} is not the current version "
                f"(current: {current.version_number if current else None}); only the current "
                "version can be accepted.",
                "version_number",
            )
        if version.version_status != "issued":
            raise DeskRefusal(
                "version_not_issued",
                f"Version {version.version_number} is {version.version_status} and cannot be "
                "accepted.",
                "version_number",
            )
        signer = _require_text(accepted_by_name, "accepted_by_name")
        method = _require_text(acceptance_method, "acceptance_method")
        if method not in ACCEPTANCE_METHODS:
            raise DeskRefusal(
                "invalid_argument",
                f"acceptance_method must be one of {ACCEPTANCE_METHODS}",
                "acceptance_method",
            )
        now = self._now()
        if accepted_at_utc is None:
            accepted_at = now
        else:
            accepted_at = _require_instant(accepted_at_utc, "accepted_at_utc")
            if accepted_at > now:
                raise DeskRefusal(
                    "accepted_in_future",
                    f"accepted_at_utc may not be later than the desk's current time "
                    f"({_format_utc(now)}).",
                    "accepted_at_utc",
                )
            if accepted_at < _parse_instant(version.issued_at_utc):
                raise DeskRefusal(
                    "accepted_before_issue",
                    f"accepted_at_utc precedes the version's issue at {version.issued_at_utc}.",
                    "accepted_at_utc",
                )
        deadline = _parse_instant(version.response_deadline_local)
        if version.version_reason_code != "deadline_extension" and accepted_at > deadline:
            raise DeskRefusal(
                "deadline_passed",
                f"Version {version.version_number} had to be accepted by "
                f"{version.response_deadline_local}; a new version with reason deadline_extension "
                "is required to extend it.",
                "accepted_at_utc",
            )
        basis = None
        if acceptance_basis_reference is not None:
            basis = _require_text(acceptance_basis_reference, "acceptance_basis_reference")
            if version.supersedes_version_number is None:
                raise DeskRefusal(
                    "basis_not_applicable",
                    "A carried acceptance applies only to a superseding version; version 1 needs a "
                    "fresh acceptance.",
                    "acceptance_basis_reference",
                )
            base = self._get_version(offer_reference, version.supersedes_version_number)
            if base.accepted_at_utc is None:
                raise DeskRefusal(
                    "basis_without_prior_acceptance",
                    f"Version {base.version_number} was never accepted, so version "
                    f"{version.version_number} needs a fresh acceptance.",
                    "acceptance_basis_reference",
                )
            changed = []
            if version.monthly_rent_usd != base.monthly_rent_usd:
                changed.append("monthly_rent_usd")
            if version.deposit_usd != base.deposit_usd:
                changed.append("deposit_usd")
            if version.lease_term_months != base.lease_term_months:
                changed.append("lease_term_months")
            if changed:
                raise DeskRefusal(
                    "fresh_acceptance_required",
                    f"Version {version.version_number} changed {changed} against version "
                    f"{base.version_number}; the household must accept it afresh.",
                    changed[0],
                )
        app = self._get_application(version.application_reference)
        accepted_version = version.model_copy(
            update={
                "version_status": "accepted",
                "accepted_by_name": signer,
                "acceptance_method": method,
                "accepted_at_utc": _format_utc(accepted_at),
                "acceptance_basis_reference": basis,
            }
        )
        self.config.offer_versions[f"{offer_reference}#v{version.version_number}"] = accepted_version
        self.config.applications[app.application_reference] = app.model_copy(
            update={"application_status": "offer_accepted"}
        )
        tenancy = self._bind_tenancy(app, accepted_version, now)
        self._event(
            "acceptance_recorded",
            f"{offer_reference}#v{version.version_number}",
            f"Accepted by {signer} via {method} for application {app.application_reference}"
            + (f" on basis {basis}" if basis else ""),
        )
        self._event(
            "tenancy_bound",
            tenancy.tenancy_reference,
            f"Tenancy bound to {offer_reference} version {version.version_number}, lease "
            f"{accepted_version.lease_start_date} to {accepted_version.lease_end_date}",
        )
        return {
            "offer_reference": offer_reference,
            "version_number": accepted_version.version_number,
            "version_status": accepted_version.version_status,
            "accepted_by_name": accepted_version.accepted_by_name,
            "acceptance_method": accepted_version.acceptance_method,
            "accepted_at_utc": accepted_version.accepted_at_utc,
            "acceptance_basis_reference": accepted_version.acceptance_basis_reference,
            "application_status": "offer_accepted",
            "tenancy_reference": self._tenancy_dict(tenancy, accepted_version.version_number),
        }

    @tool
    @_guarded
    def record_decline(
        self,
        offer_reference: str,
        version_number: int,
        decline_reason_code: str,
        decline_note: Optional[str] = None,
        adverse_action_notice_sent_at_utc: Optional[str] = None,
    ) -> dict:
        """Record a decline of the current offer version with a coded reason.

        The adverse-action flag is derived from the reason code's consumer-report basis
        and cannot be overridden. Any tenancy reference on the case becomes withdrawn.

        Args:
            offer_reference: The offer being declined.
            version_number: The exact current version declined.
            decline_reason_code: income_below_criteria, adverse_credit_history,
                adverse_rental_history, incomplete_referencing,
                unit_no_longer_available, household_withdrew or other_with_note.
            decline_note: Required when the reason is other_with_note; optional detail
                otherwise.
            adverse_action_notice_sent_at_utc: ISO-8601 instant the notice was sent;
                only meaningful when the reason is consumer-report based.

        Returns:
            The declined version with its adverse-action fields, the application status
            and the tenancy reference if one existed.
        """
        self._get_offer(offer_reference)
        version = self._get_version(offer_reference, _require_int(version_number, "version_number", 1))
        current = self._current_version(offer_reference)
        if current is None or current.version_number != version.version_number:
            raise DeskRefusal(
                "version_not_current",
                f"Version {version.version_number} of {offer_reference} is not the current version; "
                "only the current version can be declined.",
                "version_number",
            )
        if version.version_status != "issued":
            raise DeskRefusal(
                "version_not_issued",
                f"Version {version.version_number} is {version.version_status} and cannot be "
                "declined.",
                "version_number",
            )
        reason = _require_text(decline_reason_code, "decline_reason_code")
        if reason not in DECLINE_REASONS:
            raise DeskRefusal(
                "invalid_argument",
                f"decline_reason_code must be one of {list(DECLINE_REASONS)}",
                "decline_reason_code",
            )
        note = None if decline_note is None else _require_text(decline_note, "decline_note", required=False)
        if reason == "other_with_note" and not (note and note.strip()):
            raise DeskRefusal(
                "decline_note_required",
                "decline_note is required when the reason is other_with_note.",
                "decline_note",
            )
        required = bool(DECLINE_REASONS[reason])
        notice_sent = None
        if adverse_action_notice_sent_at_utc is not None:
            if not required:
                raise DeskRefusal(
                    "adverse_action_not_required",
                    f"Reason {reason} is not consumer-report based, so no adverse-action notice is "
                    "recorded.",
                    "adverse_action_notice_sent_at_utc",
                )
            sent = _require_instant(adverse_action_notice_sent_at_utc, "adverse_action_notice_sent_at_utc")
            if sent > self._now():
                raise DeskRefusal(
                    "notice_in_future",
                    "adverse_action_notice_sent_at_utc may not be later than the desk's current time.",
                    "adverse_action_notice_sent_at_utc",
                )
            notice_sent = _format_utc(sent)
        declined = version.model_copy(
            update={
                "version_status": "declined",
                "decline_reason_code": reason,
                "adverse_action_notice_required": required,
                "adverse_action_notice_sent_at_utc": notice_sent,
            }
        )
        self.config.offer_versions[f"{offer_reference}#v{version.version_number}"] = declined
        app = self._get_application(version.application_reference)
        self.config.applications[app.application_reference] = app.model_copy(
            update={"application_status": "declined", "withdrawal_reason_code": None}
        )
        tenancy = self._tenancy_for_application(app.application_reference)
        if tenancy is not None:
            tenancy = tenancy.model_copy(update={"tenancy_status": "withdrawn"})
            self.config.tenancies[tenancy.tenancy_reference] = tenancy
        self._event(
            "decline_recorded",
            f"{offer_reference}#v{version.version_number}",
            f"Declined for application {app.application_reference}: {reason}"
            + (f" ({note})" if note else "")
            + (", adverse-action notice required" if required else ""),
        )
        return {
            "offer_reference": offer_reference,
            "version_number": declined.version_number,
            "version_status": declined.version_status,
            "decline_reason_code": declined.decline_reason_code,
            "adverse_action_notice_required": declined.adverse_action_notice_required,
            "adverse_action_notice_sent_at_utc": declined.adverse_action_notice_sent_at_utc,
            "application_status": "declined",
            "tenancy_reference": tenancy.tenancy_reference if tenancy else None,
        }

    @tool
    @_guarded
    def withdraw_offer_version(
        self,
        offer_reference: str,
        version_number: int,
        withdrawal_reason_code: str,
        withdrawal_note: Optional[str] = None,
    ) -> dict:
        """Withdraw an issued, unaccepted current offer version with a coded reason.

        The version stays readable at its number. The application becomes withdrawn,
        any tenancy reference is withdrawn and any open draft is discarded.

        Args:
            offer_reference: The offer whose current version is withdrawn.
            version_number: The exact current version to withdraw.
            withdrawal_reason_code: terms_wrong, unit_unavailable, duplicate_offer or
                household_no_longer_proceeding.
            withdrawal_note: Optional detail recorded on the event.

        Returns:
            The withdrawn version with its reason code and the resulting application
            status; accepted versions are refused here.
        """
        self._get_offer(offer_reference)
        version = self._get_version(offer_reference, _require_int(version_number, "version_number", 1))
        current = self._current_version(offer_reference)
        if current is None or current.version_number != version.version_number:
            raise DeskRefusal(
                "version_not_current",
                f"Version {version.version_number} of {offer_reference} is not the current version; "
                "only the current version can be withdrawn.",
                "version_number",
            )
        if version.version_status == "accepted":
            raise DeskRefusal(
                "version_accepted",
                f"Version {version.version_number} is accepted; use correct_acceptance to undo a "
                "mis-recorded acceptance.",
                "version_number",
            )
        if version.version_status != "issued":
            raise DeskRefusal(
                "version_not_issued",
                f"Version {version.version_number} is {version.version_status} and cannot be "
                "withdrawn.",
                "version_number",
            )
        reason = _require_text(withdrawal_reason_code, "withdrawal_reason_code")
        if reason not in WITHDRAWAL_REASON_CODES:
            raise DeskRefusal(
                "invalid_argument",
                f"withdrawal_reason_code must be one of {WITHDRAWAL_REASON_CODES}",
                "withdrawal_reason_code",
            )
        note = None if withdrawal_note is None else _require_text(withdrawal_note, "withdrawal_note", required=False)
        withdrawn = version.model_copy(
            update={"version_status": "withdrawn", "withdrawal_reason_code": reason}
        )
        self.config.offer_versions[f"{offer_reference}#v{version.version_number}"] = withdrawn
        app = self._get_application(version.application_reference)
        self.config.applications[app.application_reference] = app.model_copy(
            update={"application_status": "withdrawn", "withdrawal_reason_code": reason}
        )
        tenancy = self._tenancy_for_application(app.application_reference)
        if tenancy is not None:
            tenancy = tenancy.model_copy(update={"tenancy_status": "withdrawn"})
            self.config.tenancies[tenancy.tenancy_reference] = tenancy
        draft = self._open_draft(app.application_reference)
        if draft is not None:
            self.config.drafts[draft.draft_id] = draft.model_copy(update={"draft_status": "discarded"})
        self._event(
            "version_withdrawn",
            f"{offer_reference}#v{version.version_number}",
            f"Withdrew version {version.version_number} for application "
            f"{app.application_reference}: {reason}" + (f" ({note})" if note else ""),
        )
        return {
            "offer_reference": offer_reference,
            "version_number": withdrawn.version_number,
            "version_status": withdrawn.version_status,
            "withdrawal_reason_code": withdrawn.withdrawal_reason_code,
            "application_status": "withdrawn",
        }

    @tool
    @_guarded
    def withdraw_application(
        self, application_reference: str, withdrawal_reason_code: str, withdrawal_note: Optional[str] = None
    ) -> dict:
        """Close an application the household is no longer proceeding with.

        Refused while an accepted offer version stands on the case. A current issued
        version is withdrawn with the same code, any open draft is discarded and any
        tenancy reference is withdrawn, so the same client may later apply again.

        Args:
            application_reference: The application to withdraw, from list_applications.
            withdrawal_reason_code: terms_wrong, unit_unavailable, duplicate_offer or
                household_no_longer_proceeding.
            withdrawal_note: Optional detail recorded on the event.

        Returns:
            The withdrawn application with its reason code, the withdrawn current offer
            reference and status if any, and the tenancy reference if one existed.
        """
        app = self._get_application(application_reference)
        if app.application_status in ("declined", "withdrawn", "closed"):
            raise DeskRefusal(
                "application_not_open",
                f"Application {app.application_reference} is already {app.application_status}.",
                "application_reference",
            )
        reason = _require_text(withdrawal_reason_code, "withdrawal_reason_code")
        if reason not in WITHDRAWAL_REASON_CODES:
            raise DeskRefusal(
                "invalid_argument",
                f"withdrawal_reason_code must be one of {WITHDRAWAL_REASON_CODES}",
                "withdrawal_reason_code",
            )
        note = None if withdrawal_note is None else _require_text(withdrawal_note, "withdrawal_note", required=False)
        offer_ref = self._offer_for_application(app.application_reference)
        current = self._current_version(offer_ref) if offer_ref else None
        if current is not None and current.version_status == "accepted":
            raise DeskRefusal(
                "accepted_offer_stands",
                f"Application {app.application_reference} has accepted version "
                f"{current.version_number}; use correct_acceptance or a superseding version first.",
                "application_reference",
            )
        current_status = None
        if current is not None:
            withdrawn_version = current.model_copy(
                update={"version_status": "withdrawn", "withdrawal_reason_code": reason}
            )
            self.config.offer_versions[
                f"{offer_ref}#v{current.version_number}"
            ] = withdrawn_version
            current_status = withdrawn_version.version_status
            self._event(
                "version_withdrawn",
                f"{offer_ref}#v{current.version_number}",
                f"Withdrew version {current.version_number} with application "
                f"{app.application_reference}: {reason}",
            )
        updated = app.model_copy(
            update={"application_status": "withdrawn", "withdrawal_reason_code": reason}
        )
        self.config.applications[app.application_reference] = updated
        tenancy = self._tenancy_for_application(app.application_reference)
        if tenancy is not None:
            tenancy = tenancy.model_copy(update={"tenancy_status": "withdrawn"})
            self.config.tenancies[tenancy.tenancy_reference] = tenancy
        draft = self._open_draft(app.application_reference)
        if draft is not None:
            self.config.drafts[draft.draft_id] = draft.model_copy(update={"draft_status": "discarded"})
        self._event(
            "application_withdrawn",
            app.application_reference,
            f"Application withdrawn: {reason}" + (f" ({note})" if note else ""),
        )
        return {
            "application_reference": updated.application_reference,
            "client_reference": updated.client_reference,
            "application_status": updated.application_status,
            "withdrawal_reason_code": updated.withdrawal_reason_code,
            "current_offer_reference": offer_ref,
            "current_offer_status": current_status,
            "tenancy_reference": tenancy.tenancy_reference if tenancy else None,
        }

    @tool
    @_guarded
    def correct_acceptance(self, offer_reference: str, version_number: int, correction_reason: str) -> dict:
        """Revert a mis-recorded acceptance while the original acceptance stays readable.

        The version returns to issued, the application status returns to offer_issued
        or referencing, and the tenancy reference is set to withdrawn without being
        re-minted, so the building manager's handle never changes.

        Args:
            offer_reference: The offer whose acceptance is being corrected.
            version_number: The accepted version to revert.
            correction_reason: Why the acceptance was wrong, e.g. wrong signer.

        Returns:
            The reverted version, the resulting application status, the withdrawn
            tenancy reference and the original acceptance facts from the event log.
        """
        self._get_offer(offer_reference)
        version = self._get_version(offer_reference, _require_int(version_number, "version_number", 1))
        if version.version_status != "accepted" or version.accepted_at_utc is None:
            raise DeskRefusal(
                "version_not_accepted",
                f"Version {version.version_number} is {version.version_status}; only an accepted "
                "version can have its acceptance corrected.",
                "version_number",
            )
        reason = _require_text(correction_reason, "correction_reason")
        original = {
            "accepted_by_name": version.accepted_by_name,
            "acceptance_method": version.acceptance_method,
            "accepted_at_utc": version.accepted_at_utc,
            "acceptance_basis_reference": version.acceptance_basis_reference,
        }
        reverted = version.model_copy(
            update={
                "version_status": "issued",
                "accepted_by_name": None,
                "acceptance_method": None,
                "accepted_at_utc": None,
                "acceptance_basis_reference": None,
            }
        )
        self.config.offer_versions[f"{offer_reference}#v{version.version_number}"] = reverted
        app = self._get_application(version.application_reference)
        has_issued = self._current_version(offer_reference) is not None
        new_status = "offer_issued" if has_issued else "referencing"
        self.config.applications[app.application_reference] = app.model_copy(
            update={"application_status": new_status}
        )
        tenancy = self._tenancy_for_application(app.application_reference)
        if tenancy is not None:
            tenancy = tenancy.model_copy(update={"tenancy_status": "withdrawn"})
            self.config.tenancies[tenancy.tenancy_reference] = tenancy
        self._event(
            "acceptance_corrected",
            f"{offer_reference}#v{version.version_number}",
            f"Acceptance reverted: {reason}; original acceptance by "
            f"{original['accepted_by_name']} at {original['accepted_at_utc']}",
        )
        return {
            "offer_reference": offer_reference,
            "version_number": reverted.version_number,
            "version_status": reverted.version_status,
            "application_status": new_status,
            "tenancy_reference": (
                {
                    "tenancy_reference": tenancy.tenancy_reference,
                    "tenancy_status": tenancy.tenancy_status,
                    "accepted_version_number": tenancy.accepted_version_number,
                }
                if tenancy
                else None
            ),
            "correction_reason": reason,
            "original_acceptance": original,
        }

    # -- standings and reads ------------------------------------------------

    def _resolve_offer(
        self,
        offer_reference: Optional[str],
        client_reference: Optional[str],
        listing_reference: Optional[str],
    ) -> str:
        if offer_reference is not None:
            ref = _require_text(offer_reference, "offer_reference")
            self._get_offer(ref)
            return ref
        if client_reference is None or listing_reference is None:
            raise DeskRefusal(
                "locator_required",
                "Supply offer_reference, or client_reference together with listing_reference, to "
                "locate the offer.",
                "offer_reference",
            )
        client_ref = _require_text(client_reference, "client_reference")
        listing_ref = _require_text(listing_reference, "listing_reference")
        for app in sorted(self.config.applications.values(), key=lambda a: a.received_at_utc, reverse=True):
            if app.client_reference != client_ref or app.listing_reference != listing_ref:
                continue
            ref = self._offer_for_application(app.application_reference)
            if ref is not None:
                return ref
        raise DeskRefusal(
            "unknown_offer",
            f"No offer exists for client {client_ref} on {listing_ref}; read list_applications.",
            "client_reference",
        )

    @tool
    @_guarded
    def get_offer_standing(
        self,
        offer_reference: Optional[str] = None,
        client_reference: Optional[str] = None,
        listing_reference: Optional[str] = None,
    ) -> dict:
        """Read one compact current view of an offer for the adviser and building manager.

        Locate the offer by offer_reference, or by client_reference together with
        listing_reference. Desk-private notes and drafts never appear here, and a
        superseded, declined or withdrawn version is never presented as citable.

        Args:
            offer_reference: The offer to read, e.g. OFF-3001.
            client_reference: Household file reference used with listing_reference.
            listing_reference: Listing reference used with client_reference.

        Returns:
            client_reference, offer_reference, current_version_number and
            version_status, accepted_version_number, the citable lease dates, rent,
            deposit and prorated first month, response deadline, tenancy_reference and
            its status, and a stale_evidence flag.
        """
        ref = self._resolve_offer(offer_reference, client_reference, listing_reference)
        versions = self._versions(ref)
        current = self._current_version(ref)
        accepted = self._accepted_version(ref)
        citable = current if current is not None else versions[-1]
        app = self._get_application(citable.application_reference)
        tenancy = self._tenancy_for_application(app.application_reference)
        return {
            "client_reference": app.client_reference,
            "offer_reference": ref,
            "application_reference": app.application_reference,
            "current_version_number": current.version_number if current else None,
            "version_status": citable.version_status,
            "accepted_version_number": accepted.version_number if accepted else None,
            "lease_start_date": citable.lease_start_date,
            "lease_end_date": citable.lease_end_date,
            "monthly_rent_usd": citable.monthly_rent_usd,
            "deposit_usd": citable.deposit_usd,
            "prorated_first_month_usd": citable.prorated_first_month_usd,
            "proration_days_charged": citable.proration_days_charged,
            "proration_days_in_month": citable.proration_days_in_month,
            "response_deadline_local": citable.response_deadline_local,
            "tenancy_reference": tenancy.tenancy_reference if tenancy else None,
            "tenancy_status": tenancy.tenancy_status if tenancy else None,
            "listing_reference": citable.listing_reference,
            "listing_version_number": citable.listing_version_number,
            "unit_code": citable.unit_code,
            "stale_evidence": self._stale_evidence(app.application_reference),
        }

    @tool
    @_guarded
    def get_offer_version(self, offer_reference: str, version_number: int) -> dict:
        """Read one exact offer version, including a superseded, declined or withdrawn one.

        Args:
            offer_reference: The offer, from get_offer_standing.
            version_number: The exact version to read, including an earlier one.

        Returns:
            The full version record with pinned listing reference and version, terms,
            proration, deadline, reason code, supersede linkage, status, acceptance,
            decline and withdrawal fields, plus the offer's event list in order.
        """
        ref = _require_text(offer_reference, "offer_reference")
        self._get_offer(ref)
        version = self._get_version(ref, _require_int(version_number, "version_number", 1))
        body = self._version_dict(version)
        body["events"] = self._version_events(ref)
        return body

    @tool
    @_guarded
    def get_tenancy_standing(self, tenancy_reference: str) -> dict:
        """Read the stable tenancy reference the building manager cites for the handover gate.

        Args:
            tenancy_reference: The tenancy reference, from get_offer_standing or
                record_acceptance.

        Returns:
            The tenancy record with accepted_version_number, lease dates, rent, deposit,
            unit and tenancy_status, plus the offer's current_version_number, so a
            handover appointment that no longer matches after a supersede is visible.
        """
        ref = _require_text(tenancy_reference, "tenancy_reference")
        tenancy = self.config.tenancies.get(ref)
        if tenancy is None:
            raise DeskRefusal(
                "unknown_tenancy",
                f"No tenancy reference {ref!r} is recorded; read get_offer_standing.",
                "tenancy_reference",
            )
        current = self._current_version(tenancy.offer_reference)
        return self._tenancy_dict(tenancy, current.version_number if current else None)


TOOL_CLASS = OfferDesk
