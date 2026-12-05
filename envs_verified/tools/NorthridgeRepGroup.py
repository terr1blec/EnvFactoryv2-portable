"""Northridge Rep Group rep desk for the CedarWorks Millwork network.

Local rep-agency records (contacts, leads, deal-registration drafts and follow-up tasks),
versioned deal-registration exports to CedarWorks Millwork and immutable received quote copies.
"""

import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Constants and reference data
# --------------------------------------------------------------------------------------

REP_AGENCY_ID = "NRG-004"
CURRENCY = "USD"
PARTY_IDS = ("CWM-001", "NRG-004", "GDS-014", "HWB-021", "ALP-009")
CONTACT_ROLES = ("OWNER", "ARCHITECT", "GENERAL_CONTRACTOR", "INSTALLER", "CONSULTANT", "MANUFACTURER", "OTHER")
LEAD_STATUSES = ("NEW", "CONTACTED", "QUALIFIED", "DISQUALIFIED")
TASK_STATUSES = ("OPEN", "COMPLETED", "CANCELLED")
TASK_PRIORITIES = ("LOW", "NORMAL", "HIGH")
RELATED_TYPES = ("ACCOUNT", "CONTACT", "LEAD", "OPPORTUNITY", "DEAL_REGISTRATION", "QUOTE")
REGISTRATION_STATUSES = ("REGISTERED", "WITHDRAWN")
QUOTE_STATUSES = ("ISSUED", "SUPERSEDED", "WITHDRAWN")

DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
INSTANT_PATTERN = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$"
_DEFAULT_DATE = "2026-04-06"
_DEFAULT_INSTANT = "2026-04-06T15:00:00+00:00"

DateStr = Annotated[str, Field(json_schema_extra={"format": "date"})]
DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

_OPENING_ACCOUNTS = {
    "CW-0142": {"account_id": "CW-0142", "account_name": "Glacier Ridge Lodge"},
}

_OPENING_OPPORTUNITIES = {
    "OPP-2026-0017": {
        "opportunity_id": "OPP-2026-0017",
        "account_id": "CW-0142",
        "project_name": "Glacier Ridge Lodge Public Spaces Renovation",
        "site_address": "2450 Big Mountain Road, Whitefish, MT 59937",
        "estimated_value": 185000.0,
        "currency": "USD",
        "target_bid_date": "2026-04-17",
    },
}

_OPENING_REGISTRATION_VERSIONS = {
    "DLR-2026-0042::v1": {
        "deal_registration_id": "DLR-2026-0042",
        "version": 1,
        "predecessor_version": None,
        "status": "REGISTERED",
        "rep_agency_id": "NRG-004",
        "account_id": "CW-0142",
        "account_name": "Glacier Ridge Lodge",
        "opportunity_id": "OPP-2026-0017",
        "project_name": "Glacier Ridge Lodge Public Spaces Renovation",
        "site_address": "2450 Big Mountain Road, Whitefish, MT 59937",
        "estimated_value": 185000.0,
        "currency": "USD",
        "target_bid_date": "2026-04-17",
        "registered_at": "2026-04-06T14:42:00Z",
    },
}


def _opening_accounts() -> Dict[str, "Account"]:
    return {key: Account(**row) for key, row in _OPENING_ACCOUNTS.items()}


def _opening_opportunities() -> Dict[str, "Opportunity"]:
    return {key: Opportunity(**row) for key, row in _OPENING_OPPORTUNITIES.items()}


def _opening_registration_versions() -> Dict[str, "DealRegistrationVersion"]:
    return {key: DealRegistrationVersion(**row) for key, row in _OPENING_REGISTRATION_VERSIONS.items()}


# --------------------------------------------------------------------------------------
# Shared parsing helpers (deterministic, no wall clock, no RNG)
# --------------------------------------------------------------------------------------

try:  # pragma: no cover - zoneinfo is present on supported runtimes
    from zoneinfo import ZoneInfo

    _DENVER_ZONE = ZoneInfo("America/Denver")
except Exception:  # pragma: no cover
    _DENVER_ZONE = None


class _Refusal(Exception):
    """Controlled business refusal rendered as the native error envelope."""

    def __init__(self, code: str, message: str, field: str):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def as_dict(self) -> Dict[str, str]:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


_UNSET_TEXT = "__NRG_UNSET_ARG__"


class _Unset(str):
    """Sentinel default marking an omitted tool argument, distinct from an explicit null."""

    __slots__ = ()

    def __repr__(self) -> str:  # pragma: no cover - debugging aid only
        return "UNSET"


_UNSET = _Unset(_UNSET_TEXT)


def _is_unset(value) -> bool:
    """True when the caller omitted the argument instead of supplying a value or an explicit null."""
    if value is _UNSET:
        return True
    return isinstance(value, str) and value == _UNSET_TEXT


def _require_str(value: str, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_VALUE", f"{field} must be a string.", field)
    if not value.strip():
        raise _Refusal("INVALID_VALUE", f"{field} must be a non-empty string.", field)
    return value


def _optional_str(value: Optional[str], field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise _Refusal("INVALID_VALUE", f"{field} must be a string or null.", field)
    return value


def _require_int(value: int, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_VALUE", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_VALUE", f"{field} must be at least {minimum}.", field)
    return value


def _require_bool(value: bool, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("INVALID_VALUE", f"{field} must be a boolean.", field)
    return value


def _require_enum(value: str, field: str, allowed, code: str = "INVALID_VALUE") -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(code, f"{field} must be one of {', '.join(allowed)}.", field)
    return value


def _money(value: float, field: str) -> float:
    """Validate a two-decimal USD amount and return it as a JSON number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("INVALID_VALUE", f"{field} must be a number with at most two decimals.", field)
    if not math.isfinite(value):
        raise _Refusal("INVALID_VALUE", f"{field} must be a finite number.", field)
    try:
        amount = Decimal(str(value))
        quantized = amount.quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        raise _Refusal("INVALID_VALUE", f"{field} must be a number with at most two decimals.", field)
    if amount != quantized:
        raise _Refusal("INVALID_VALUE", f"{field} must have at most two decimal places.", field)
    if quantized < 0:
        raise _Refusal("INVALID_VALUE", f"{field} must be non-negative.", field)
    return float(quantized)


def _money_equal(left: float, right: float) -> bool:
    return Decimal(str(left)).quantize(Decimal("0.01")) == Decimal(str(right)).quantize(Decimal("0.01"))


def _money_out(value: float) -> float:
    return float(Decimal(str(value)).quantize(Decimal("0.01")))


_DATE_RE = re.compile(DATE_PATTERN)


def _require_date(value: str, field: str) -> str:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise _Refusal("INVALID_VALUE", f"{field} must be an ISO calendar date (YYYY-MM-DD).", field)
    try:
        date.fromisoformat(value)
    except ValueError:
        raise _Refusal("INVALID_VALUE", f"{field} must be a real ISO calendar date (YYYY-MM-DD).", field)
    return value


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("timezone offset required")
    return parsed


def _require_instant(value: str, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal("INVALID_VALUE", f"{field} must be a timezone-aware ISO 8601 instant.", field)
    try:
        return _parse_instant(value)
    except ValueError:
        raise _Refusal("INVALID_VALUE", f"{field} must be a timezone-aware ISO 8601 instant.", field)


def _nth_sunday(year: int, month: int, n: int) -> int:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return 1 + offset + 7 * (n - 1)


def _denver_offset_hours(instant_utc: datetime) -> int:
    year = instant_utc.year
    dst_start = datetime(year, 3, _nth_sunday(year, 3, 2), 9, 0, tzinfo=timezone.utc)
    dst_end = datetime(year, 11, _nth_sunday(year, 11, 1), 8, 0, tzinfo=timezone.utc)
    return -6 if dst_start <= instant_utc < dst_end else -7


def _denver_date(instant: datetime) -> date:
    utc_instant = instant.astimezone(timezone.utc)
    if _DENVER_ZONE is not None:
        return utc_instant.astimezone(_DENVER_ZONE).date()
    return (utc_instant + timedelta(hours=_denver_offset_hours(utc_instant))).date()


# --------------------------------------------------------------------------------------
# Database schema
# --------------------------------------------------------------------------------------


class Account(BaseModel):
    account_id: str = Field(default="CW-0142", description="Manufacturer-authoritative account ID.")
    account_name: str = Field(default="Glacier Ridge Lodge", description="Manufacturer-authoritative account display name.")


class Opportunity(BaseModel):
    opportunity_id: str = Field(default="OPP-2026-0017", description="Manufacturer-authoritative opportunity ID.")
    account_id: str = Field(default="CW-0142", description="Account that owns the opportunity.")
    project_name: str = Field(default="", description="Shared project name.")
    site_address: str = Field(default="", description="Shared project site address.")
    estimated_value: float = Field(default=0.0, ge=0.0, description="Two-decimal USD estimated project value.")
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$", description="ISO currency code.")
    target_bid_date: str = Field(
        default=_DEFAULT_DATE, pattern=DATE_PATTERN, description="America/Denver calendar target bid date."
    )


class AccountContact(BaseModel):
    contact_id: str = Field(default="", description="Local contact identifier generated by the system.")
    account_id: str = Field(default="", description="Account served by this contact.")
    full_name: str = Field(default="", description="Contact full name.")
    title: str = Field(default="", description="Contact job title.")
    organization_name: str = Field(default="", description="Employer or organization display name.")
    party_id: Optional[str] = Field(
        default=None, description="Shared party ID when the employer is a known project party; otherwise null."
    )
    role: Literal[
        "OWNER",
        "ARCHITECT",
        "GENERAL_CONTRACTOR",
        "INSTALLER",
        "CONSULTANT",
        "MANUFACTURER",
        "OTHER",
    ] = Field(default="OTHER", description="Simulator-local contact role on the account.")
    email: str = Field(default="", description="Contact email address.")
    phone: str = Field(default="", description="Contact phone number.")
    is_primary: bool = Field(default=False, description="Whether this is the account's primary contact.")
    active: bool = Field(default=True, description="False after departure or reassignment.")
    notes: Optional[str] = Field(default=None, description="Local notes shown on contact readback; null when no text.")


class Lead(BaseModel):
    lead_id: str = Field(default="", description="Local lead identifier generated by the system.")
    company_name: str = Field(default="", description="Prospect company name.")
    contact_name: str = Field(default="", description="Prospect contact name.")
    email: str = Field(default="", description="Prospect email address.")
    phone: str = Field(default="", description="Prospect phone number.")
    source: str = Field(default="", description="Lead source label, such as REFERRAL or WEBSITE.")
    status: Literal["NEW", "CONTACTED", "QUALIFIED", "DISQUALIFIED"] = Field(
        default="NEW", description="Local lead status; DISQUALIFIED is terminal."
    )
    estimated_project_value: float = Field(
        default=0.0, ge=0.0, description="Two-decimal USD estimated project value."
    )
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$", description="ISO currency code, fixed USD.")
    target_bid_date: str = Field(
        default=_DEFAULT_DATE, pattern=DATE_PATTERN, description="America/Denver calendar target bid date."
    )
    site_address: str = Field(default="", description="Prospect project site address.")
    notes: Optional[str] = Field(default=None, description="Local notes shown on lead readback; null when no text.")
    disqualification_reason: Optional[str] = Field(
        default=None, description="Required and retained when status is DISQUALIFIED; otherwise null."
    )
    account_id: Optional[str] = Field(
        default=None, description="Optional link to an existing account for expansion leads; null when unlinked."
    )


class DealRegistrationDraft(BaseModel):
    draft_id: str = Field(default="", description="Local draft identifier generated by the system.")
    deal_registration_id: str = Field(default="", description="Business identity of the registration.")
    version: int = Field(default=1, ge=1, description="Positive version being prepared; first version is 1.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Immediately preceding version, or null for version 1."
    )
    status: Literal["REGISTERED", "WITHDRAWN"] = Field(
        default="REGISTERED", description="Wire status this draft will export."
    )
    rep_agency_id: str = Field(default=REP_AGENCY_ID, description="Fixed NRG-004.")
    account_id: str = Field(default="", description="Derived from the cited opportunity.")
    account_name: str = Field(default="", description="Derived from the account.")
    opportunity_id: str = Field(default="", description="Manufacturer-authoritative opportunity ID cited.")
    project_name: str = Field(default="", description="Derived from the opportunity.")
    site_address: str = Field(default="", description="Registration site address.")
    estimated_value: float = Field(default=0.0, ge=0.0, description="Two-decimal USD estimated value claimed.")
    currency: str = Field(default=CURRENCY, pattern=r"^[A-Z]{3}$", description="Fixed USD.")
    target_bid_date: str = Field(
        default=_DEFAULT_DATE, pattern=DATE_PATTERN, description="America/Denver calendar target bid date claimed."
    )
    registered_at: str = Field(
        default=_DEFAULT_INSTANT, pattern=INSTANT_PATTERN, description="Timezone-aware registration event instant."
    )


class DealRegistrationVersion(BaseModel):
    deal_registration_id: str = Field(default="", description="Business identity of the registration.")
    version: int = Field(default=1, ge=1, description="Positive version; highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Immediately preceding version, or null for version 1."
    )
    status: Literal["REGISTERED", "WITHDRAWN"] = Field(default="REGISTERED", description="Wire status.")
    rep_agency_id: str = Field(default=REP_AGENCY_ID, description="Fixed NRG-004.")
    account_id: str = Field(default="", description="Account ID cited by the registration.")
    account_name: str = Field(default="", description="Account display name cited by the registration.")
    opportunity_id: str = Field(default="", description="Opportunity ID cited by the registration.")
    project_name: str = Field(default="", description="Project name cited by the registration.")
    site_address: str = Field(default="", description="Registration site address, preserved verbatim.")
    estimated_value: float = Field(default=0.0, ge=0.0, description="Two-decimal USD estimated value.")
    currency: str = Field(default=CURRENCY, pattern=r"^[A-Z]{3}$", description="Fixed USD.")
    target_bid_date: str = Field(
        default=_DEFAULT_DATE, pattern=DATE_PATTERN, description="America/Denver calendar target bid date."
    )
    registered_at: str = Field(
        default=_DEFAULT_INSTANT, pattern=INSTANT_PATTERN, description="Timezone-aware registration instant."
    )


class QuoteVersion(BaseModel):
    quote_id: str = Field(default="", description="Business identity of the quote.")
    version: int = Field(default=1, ge=1, description="Positive version; highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Immediately preceding version, or null for version 1."
    )
    status: Literal["ISSUED", "SUPERSEDED", "WITHDRAWN"] = Field(
        default="ISSUED", description="Wire status; SUPERSEDED or WITHDRAWN is not a live offer."
    )
    opportunity_id: str = Field(default="", description="Cited opportunity ID, preserved verbatim.")
    account_id: str = Field(default="", description="Cited account ID, preserved verbatim.")
    project_name: str = Field(default="", description="Project name from the quote wire, preserved verbatim.")
    total_amount: float = Field(default=0.0, ge=0.0, description="Two-decimal USD quoted total.")
    currency: str = Field(default=CURRENCY, pattern=r"^[A-Z]{3}$", description="ISO currency code, USD.")
    valid_until: str = Field(
        default=_DEFAULT_DATE, pattern=DATE_PATTERN, description="America/Denver calendar validity end date."
    )
    issued_at: str = Field(
        default=_DEFAULT_INSTANT, pattern=INSTANT_PATTERN, description="Timezone-aware issue instant."
    )
    scope_summary: str = Field(default="", description="Scope text from the quote wire, preserved verbatim.")


class FollowUpTask(BaseModel):
    task_id: str = Field(default="", description="Local task identifier generated by the system.")
    subject: str = Field(default="", description="Short task subject.")
    notes: Optional[str] = Field(default=None, description="Local task notes; null when no text.")
    due_date: str = Field(default=_DEFAULT_DATE, pattern=DATE_PATTERN, description="America/Denver calendar due date.")
    status: Literal["OPEN", "COMPLETED", "CANCELLED"] = Field(
        default="OPEN", description="Task status; COMPLETED and CANCELLED are terminal."
    )
    priority: Literal["LOW", "NORMAL", "HIGH"] = Field(default="NORMAL", description="Local priority.")
    assignee: str = Field(default="", description="Person or desk responsible for the task.")
    related_type: Literal[
        "ACCOUNT",
        "CONTACT",
        "LEAD",
        "OPPORTUNITY",
        "DEAL_REGISTRATION",
        "QUOTE",
    ] = Field(default="ACCOUNT", description="Type of the linked record.")
    related_id: str = Field(default="", description="Business or local ID of the linked record.")
    related_version: Optional[int] = Field(
        default=None, description="Exact version for DEAL_REGISTRATION or QUOTE links; null for other link types."
    )
    created_at: str = Field(
        default=_DEFAULT_INSTANT, pattern=INSTANT_PATTERN, description="Timezone-aware creation instant."
    )
    completed_at: Optional[str] = Field(
        default=None, description="Timezone-aware completion instant; null unless COMPLETED."
    )
    cancelled_at: Optional[str] = Field(
        default=None, description="Timezone-aware cancellation instant; null unless CANCELLED."
    )
    outcome_note: Optional[str] = Field(
        default=None, description="Completion outcome retained for readback; null unless COMPLETED."
    )
    cancel_reason: Optional[str] = Field(
        default=None, description="Cancellation reason retained for readback; null unless CANCELLED."
    )


class NorthridgeRepGroupState(BaseModel):
    current_time: str = Field(
        default=_DEFAULT_INSTANT,
        pattern=INSTANT_PATTERN,
        description="Timezone-aware instant used as 'now' for every tool call.",
    )
    accounts: Dict[str, Account] = Field(
        default_factory=_opening_accounts, description="Manufacturer-authoritative account mirrors keyed by account_id."
    )
    opportunities: Dict[str, Opportunity] = Field(
        default_factory=_opening_opportunities, description="Shared opportunity mirrors keyed by opportunity_id."
    )
    contacts: Dict[str, AccountContact] = Field(
        default_factory=dict, description="Local account contacts keyed by contact_id."
    )
    leads: Dict[str, Lead] = Field(default_factory=dict, description="Local pre-opportunity leads keyed by lead_id.")
    deal_registration_drafts: Dict[str, DealRegistrationDraft] = Field(
        default_factory=dict, description="Unsent registration drafts keyed by draft_id."
    )
    deal_registration_versions: Dict[str, DealRegistrationVersion] = Field(
        default_factory=_opening_registration_versions,
        description="Sent immutable registration versions keyed by '<deal_registration_id>::v<version>'.",
    )
    quote_versions: Dict[str, QuoteVersion] = Field(
        default_factory=dict,
        description="Received immutable quote versions keyed by '<quote_id>::v<version>'.",
    )
    follow_up_tasks: Dict[str, FollowUpTask] = Field(
        default_factory=dict, description="Local follow-up tasks keyed by task_id."
    )
    contact_seq: int = Field(default=0, ge=0, description="Last issued CNT local contact number.")
    lead_seq: int = Field(default=0, ge=0, description="Last issued LEAD local lead number.")
    draft_seq: int = Field(default=0, ge=0, description="Last issued DRD draft number.")
    task_seq: int = Field(default=0, ge=0, description="Last issued TASK number.")


AUTHORING_POLICY = {
    "seed": ["/accounts", "/opportunities", "/deal_registration_versions", "/quote_versions"],
    "advance": [],
    "protected": [
        "/deal_registration_versions/*/deal_registration_id",
        "/deal_registration_versions/*/version",
        "/deal_registration_versions/*/predecessor_version",
        "/quote_versions/*/quote_id",
        "/quote_versions/*/version",
        "/quote_versions/*/predecessor_version",
    ],
    "collections": {
        "/contacts": {"key": "contact_id", "counter": "/contact_seq"},
        "/leads": {"key": "lead_id", "counter": "/lead_seq"},
        "/deal_registration_drafts": {"key": "draft_id", "counter": "/draft_seq"},
        "/follow_up_tasks": {"key": "task_id", "counter": "/task_seq"},
    },
}


def _as_dict(row) -> dict:
    if isinstance(row, dict):
        return row
    if hasattr(row, "model_dump"):
        return row.model_dump()
    return {}


def _check_registration_row(label: str, row: dict, accounts: dict, opportunities: dict) -> None:
    opportunity = opportunities.get(row.get("opportunity_id"))
    if opportunity is None:
        raise ValueError(
            f"{label} cites opportunity_id {row.get('opportunity_id')!r}; "
            f"use one of {sorted(opportunities)} so the registration can be derived."
        )
    opp = _as_dict(opportunity)
    account_id = opp.get("account_id")
    account = _as_dict(accounts.get(account_id))
    if row.get("account_id") != account_id:
        raise ValueError(f"{label} account_id must be {account_id!r} copied from the opportunity, not {row.get('account_id')!r}.")
    if row.get("account_name") != account.get("account_name"):
        raise ValueError(f"{label} account_name must be {account.get('account_name')!r} copied from account {account_id!r}.")
    if row.get("project_name") != opp.get("project_name"):
        raise ValueError(f"{label} project_name must be {opp.get('project_name')!r} copied from the opportunity.")
    if row.get("rep_agency_id") != REP_AGENCY_ID:
        raise ValueError(f"{label} rep_agency_id must be {REP_AGENCY_ID!r}.")
    if row.get("currency") != CURRENCY:
        raise ValueError(f"{label} currency must be {CURRENCY!r}.")


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain invariants that Seed/Advance must not break (pure, no mutation)."""
    accounts = {key: _as_dict(row) for key, row in (after.get("accounts") or {}).items()}
    opportunities = {key: _as_dict(row) for key, row in (after.get("opportunities") or {}).items()}

    if mode != "seed":
        if accounts != {key: _as_dict(row) for key, row in (before.get("accounts") or {}).items()}:
            raise ValueError("accounts are manufacturer-authoritative and read-only to the rep; leave /accounts unchanged.")
        if opportunities != {key: _as_dict(row) for key, row in (before.get("opportunities") or {}).items()}:
            raise ValueError(
                "opportunities are manufacturer-authoritative and read-only to the rep; leave /opportunities unchanged."
            )

    active_primaries: Dict[str, int] = {}
    for key, contact in (after.get("contacts") or {}).items():
        row = _as_dict(contact)
        account_id = row.get("account_id")
        if account_id not in accounts:
            raise ValueError(f"contact {key} references account_id {account_id!r}; use one of {sorted(accounts)}.")
        party_id = row.get("party_id")
        if party_id is not None and party_id not in PARTY_IDS:
            raise ValueError(f"contact {key} party_id {party_id!r} must be null or one of {list(PARTY_IDS)}.")
        if row.get("is_primary") and row.get("active"):
            active_primaries[account_id] = active_primaries.get(account_id, 0) + 1
    for account_id, count in active_primaries.items():
        if count > 1:
            raise ValueError(
                f"account {account_id} would hold {count} active primary contacts; keep at most one is_primary=true "
                "active contact per account."
            )

    for key, lead in (after.get("leads") or {}).items():
        row = _as_dict(lead)
        account_id = row.get("account_id")
        if account_id is not None and account_id not in accounts:
            raise ValueError(f"lead {key} account_id {account_id!r} must be null or one of {sorted(accounts)}.")
        disqualified = row.get("status") == "DISQUALIFIED"
        reason = row.get("disqualification_reason")
        if disqualified and not reason:
            raise ValueError(f"lead {key} status DISQUALIFIED requires a disqualification_reason.")
        if reason and not disqualified:
            raise ValueError(f"lead {key} keeps disqualification_reason only when status is DISQUALIFIED.")

    for key, draft in (after.get("deal_registration_drafts") or {}).items():
        _check_registration_row(f"deal registration draft {key}", _as_dict(draft), accounts, opportunities)

    versions_by_id: Dict[str, List[dict]] = {}
    for key, version in (after.get("deal_registration_versions") or {}).items():
        row = _as_dict(version)
        _check_registration_row(f"deal registration version {key}", row, accounts, opportunities)
        number = row.get("version")
        if not isinstance(number, int) or number < 1:
            raise ValueError(f"deal registration version {key} needs a positive integer version.")
        expected = None if number == 1 else number - 1
        if row.get("predecessor_version") != expected:
            raise ValueError(
                f"deal registration version {key} predecessor_version must be {expected!r} for version {number}."
            )
        versions_by_id.setdefault(row.get("deal_registration_id"), []).append(row)
    for deal_registration_id, rows in versions_by_id.items():
        numbers = sorted(int(row.get("version")) for row in rows)
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError(
                f"deal registration {deal_registration_id} versions {numbers} must run 1..{len(numbers)} with no gaps."
            )
        for row in rows:
            if row.get("status") == "WITHDRAWN" and int(row.get("version")) != max(numbers):
                raise ValueError(
                    f"deal registration {deal_registration_id} version {row.get('version')} is WITHDRAWN, which is "
                    "terminal; no later version may follow it."
                )

    seen_quotes = set()
    for key, quote in (after.get("quote_versions") or {}).items():
        row = _as_dict(quote)
        opportunity_id = row.get("opportunity_id")
        if opportunity_id not in opportunities:
            raise ValueError(f"quote version {key} cites opportunity_id {opportunity_id!r}; use one of {sorted(opportunities)}.")
        opp = opportunities[opportunity_id]
        if row.get("account_id") != opp.get("account_id"):
            raise ValueError(f"quote version {key} account_id must equal the opportunity account_id {opp.get('account_id')!r}.")
        if row.get("currency") != CURRENCY:
            raise ValueError(f"quote version {key} currency must be {CURRENCY!r}.")
        number = row.get("version")
        if not isinstance(number, int) or number < 1:
            raise ValueError(f"quote version {key} needs a positive integer version.")
        expected = None if number == 1 else number - 1
        if row.get("predecessor_version") != expected:
            raise ValueError(f"quote version {key} predecessor_version must be {expected!r} for version {number}.")
        identity = (row.get("quote_id"), number)
        if identity in seen_quotes:
            raise ValueError(f"quote {row.get('quote_id')} version {number} appears more than once; keep one row per version.")
        seen_quotes.add(identity)

    contacts = after.get("contacts") or {}
    leads = after.get("leads") or {}
    quote_ids = {_as_dict(row).get("quote_id") for row in (after.get("quote_versions") or {}).values()}
    registration_ids = set(versions_by_id)
    for key, task in (after.get("follow_up_tasks") or {}).items():
        row = _as_dict(task)
        related_type = row.get("related_type")
        related_id = row.get("related_id")
        if related_type == "ACCOUNT":
            ok = related_id in accounts
        elif related_type == "CONTACT":
            ok = related_id in contacts
        elif related_type == "LEAD":
            ok = related_id in leads
        elif related_type == "OPPORTUNITY":
            ok = related_id in opportunities
        elif related_type == "DEAL_REGISTRATION":
            ok = related_id in registration_ids and row.get("related_version") is not None
        elif related_type == "QUOTE":
            ok = related_id in quote_ids and row.get("related_version") is not None
        else:
            raise ValueError(f"follow-up task {key} related_type {related_type!r} must be one of {list(RELATED_TYPES)}.")
        if not ok:
            raise ValueError(
                f"follow-up task {key} links to {related_type} {related_id!r} which does not exist; "
                "link an existing record and supply related_version for versioned types."
            )
        if related_type not in ("DEAL_REGISTRATION", "QUOTE") and row.get("related_version") is not None:
            raise ValueError(f"follow-up task {key} must leave related_version null for {related_type} links.")
        if row.get("status") == "COMPLETED" and not row.get("outcome_note"):
            raise ValueError(f"follow-up task {key} status COMPLETED requires an outcome_note.")
        if row.get("status") == "CANCELLED" and not row.get("cancel_reason"):
            raise ValueError(f"follow-up task {key} status CANCELLED requires a cancel_reason.")


# --------------------------------------------------------------------------------------
# Serializers
# --------------------------------------------------------------------------------------


def _contact_dict(contact: AccountContact) -> dict:
    return {
        "contact_id": contact.contact_id,
        "account_id": contact.account_id,
        "full_name": contact.full_name,
        "title": contact.title,
        "organization_name": contact.organization_name,
        "party_id": contact.party_id,
        "role": contact.role,
        "email": contact.email,
        "phone": contact.phone,
        "is_primary": contact.is_primary,
        "active": contact.active,
        "notes": contact.notes,
    }


def _lead_dict(lead: Lead) -> dict:
    return {
        "lead_id": lead.lead_id,
        "company_name": lead.company_name,
        "contact_name": lead.contact_name,
        "email": lead.email,
        "phone": lead.phone,
        "source": lead.source,
        "status": lead.status,
        "estimated_project_value": _money_out(lead.estimated_project_value),
        "currency": lead.currency,
        "target_bid_date": lead.target_bid_date,
        "site_address": lead.site_address,
        "notes": lead.notes,
        "disqualification_reason": lead.disqualification_reason,
        "account_id": lead.account_id,
    }


def _draft_dict(draft: DealRegistrationDraft) -> dict:
    return {
        "draft_id": draft.draft_id,
        "deal_registration_id": draft.deal_registration_id,
        "version": draft.version,
        "predecessor_version": draft.predecessor_version,
        "status": draft.status,
        "rep_agency_id": draft.rep_agency_id,
        "account_id": draft.account_id,
        "account_name": draft.account_name,
        "opportunity_id": draft.opportunity_id,
        "project_name": draft.project_name,
        "site_address": draft.site_address,
        "estimated_value": _money_out(draft.estimated_value),
        "currency": draft.currency,
        "target_bid_date": draft.target_bid_date,
        "registered_at": draft.registered_at,
    }


def _registration_wire(version: DealRegistrationVersion) -> dict:
    return {
        "deal_registration_id": version.deal_registration_id,
        "version": version.version,
        "predecessor_version": version.predecessor_version,
        "status": version.status,
        "rep_agency_id": version.rep_agency_id,
        "account_id": version.account_id,
        "account_name": version.account_name,
        "opportunity_id": version.opportunity_id,
        "project_name": version.project_name,
        "site_address": version.site_address,
        "estimated_value": _money_out(version.estimated_value),
        "currency": version.currency,
        "target_bid_date": version.target_bid_date,
        "registered_at": version.registered_at,
    }


def _quote_wire(version: QuoteVersion) -> dict:
    return {
        "quote_id": version.quote_id,
        "version": version.version,
        "predecessor_version": version.predecessor_version,
        "status": version.status,
        "opportunity_id": version.opportunity_id,
        "account_id": version.account_id,
        "project_name": version.project_name,
        "total_amount": _money_out(version.total_amount),
        "currency": version.currency,
        "valid_until": version.valid_until,
        "issued_at": version.issued_at,
        "scope_summary": version.scope_summary,
    }


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class NorthridgeRepGroup:
    """Northridge Rep Group rep desk: account contacts, leads, registrations, quotes, tasks."""

    def __init__(self, config: dict):
        self.config = NorthridgeRepGroupState(**config)

    # ---------------- internal helpers ----------------

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _today(self) -> date:
        return _denver_date(self._now())

    def _allocate_id(self, prefix: str, counter_attr: str, existing: Dict[str, BaseModel]) -> str:
        number = getattr(self.config, counter_attr) + 1
        while f"{prefix}-{number:04d}" in existing:
            number += 1
        setattr(self.config, counter_attr, number)
        return f"{prefix}-{number:04d}"

    def _registration_versions(self, deal_registration_id: str) -> List[DealRegistrationVersion]:
        rows = [
            row
            for row in self.config.deal_registration_versions.values()
            if row.deal_registration_id == deal_registration_id
        ]
        return sorted(rows, key=lambda row: row.version)

    def _draft_for(self, deal_registration_id: str) -> Optional[DealRegistrationDraft]:
        for draft in self.config.deal_registration_drafts.values():
            if draft.deal_registration_id == deal_registration_id:
                return draft
        return None

    def _quote_versions(self, quote_id: str) -> List[QuoteVersion]:
        rows = [row for row in self.config.quote_versions.values() if row.quote_id == quote_id]
        return sorted(rows, key=lambda row: row.version)

    def _related_is_current(self, related_type: str, related_id: str, related_version: Optional[int]) -> bool:
        if related_type == "DEAL_REGISTRATION":
            rows = self._registration_versions(related_id)
            if not rows:
                return False
            current = rows[-1]
            return related_version == current.version and current.status == "REGISTERED"
        if related_type == "QUOTE":
            rows = self._quote_versions(related_id)
            if not rows:
                return False
            current = rows[-1]
            return related_version == current.version and current.status == "ISSUED"
        return True

    def _task_dict(self, task: FollowUpTask) -> dict:
        overdue = task.status == "OPEN" and task.due_date < self._today().isoformat()
        return {
            "task_id": task.task_id,
            "subject": task.subject,
            "notes": task.notes,
            "due_date": task.due_date,
            "status": task.status,
            "priority": task.priority,
            "assignee": task.assignee,
            "related_type": task.related_type,
            "related_id": task.related_id,
            "related_version": task.related_version,
            "created_at": task.created_at,
            "completed_at": task.completed_at,
            "cancelled_at": task.cancelled_at,
            "outcome_note": task.outcome_note,
            "cancel_reason": task.cancel_reason,
            "is_overdue": overdue,
            "related_is_current": self._related_is_current(task.related_type, task.related_id, task.related_version),
        }

    # ---------------- shared reference readback ----------------

    @tool
    def get_account(self, account_id: str) -> dict:
        """Read one manufacturer-authoritative account mirror; the rep never creates or renames accounts.

        Args:
            account_id: Manufacturer-authoritative account ID, such as CW-0142.

        Returns:
            A dict with account_id and account_name, or an error envelope with code NOT_FOUND and field account_id when the ID is unknown.
        """
        try:
            key = _require_str(account_id, "account_id")
            account = self.config.accounts.get(key)
            if account is None:
                raise _Refusal("NOT_FOUND", f"Account {key} was not found.", "account_id")
            return {"account_id": account.account_id, "account_name": account.account_name}
        except _Refusal as exc:
            return exc.as_dict()

    @tool
    def get_opportunity(self, opportunity_id: str) -> dict:
        """Read the shared opportunity mirror that supplies project identity for registrations and tasks.

        Args:
            opportunity_id: Manufacturer-authoritative opportunity ID, such as OPP-2026-0017.

        Returns:
            A dict with opportunity_id, account_id, project_name, site_address, estimated_value, currency and target_bid_date; unknown IDs return code NOT_FOUND.
        """
        try:
            key = _require_str(opportunity_id, "opportunity_id")
            opportunity = self.config.opportunities.get(key)
            if opportunity is None:
                raise _Refusal("NOT_FOUND", f"Opportunity {key} was not found.", "opportunity_id")
            return {
                "opportunity_id": opportunity.opportunity_id,
                "account_id": opportunity.account_id,
                "project_name": opportunity.project_name,
                "site_address": opportunity.site_address,
                "estimated_value": _money_out(opportunity.estimated_value),
                "currency": opportunity.currency,
                "target_bid_date": opportunity.target_bid_date,
            }
        except _Refusal as exc:
            return exc.as_dict()

    # ---------------- account contacts ----------------

    @tool
    def create_account_contact(
        self,
        account_id: str,
        full_name: str,
        title: str,
        organization_name: str,
        email: str,
        phone: str,
        role: Literal[
            "OWNER",
            "ARCHITECT",
            "GENERAL_CONTRACTOR",
            "INSTALLER",
            "CONSULTANT",
            "MANUFACTURER",
            "OTHER",
        ],
        party_id: Optional[str] = None,
        is_primary: bool = False,
        notes: Optional[str] = None,
    ) -> dict:
        """Create an active local account contact; is_primary true clears any other primary for that account.

        Args:
            account_id: Existing account served by the contact, such as CW-0142.
            full_name: Contact full name.
            title: Contact job title.
            organization_name: Employer or organization display name.
            email: Contact email address.
            phone: Contact phone number.
            role: Local contact role on the account.
            party_id: Optional shared party ID (CWM-001, NRG-004, GDS-014, HWB-021, ALP-009); null when unknown.
            is_primary: Whether this becomes the account's primary contact; defaults to false.
            notes: Local notes; null when no text.

        Returns:
            The stored contact including contact_id and active=true, or an error envelope with code INVALID_REFERENCE or INVALID_VALUE and no write.
        """
        try:
            account = self.config.accounts.get(_require_str(account_id, "account_id"))
            if account is None:
                raise _Refusal(
                    "INVALID_REFERENCE",
                    f"Account {account_id} was not found; use a known account such as CW-0142.",
                    "account_id",
                )
            name = _require_str(full_name, "full_name")
            job_title = _require_str(title, "title")
            organization = _require_str(organization_name, "organization_name")
            mail = _require_str(email, "email")
            phone_number = _require_str(phone, "phone")
            role_value = _require_enum(role, "role", CONTACT_ROLES)
            party = None if party_id is None else _require_enum(party_id, "party_id", PARTY_IDS)
            primary = _require_bool(is_primary, "is_primary")
            note_text = _optional_str(notes, "notes")

            contact_id = self._allocate_id("CNT", "contact_seq", self.config.contacts)
            if primary:
                for other in self.config.contacts.values():
                    if other.account_id == account.account_id and other.is_primary:
                        other.is_primary = False
            contact = AccountContact(
                contact_id=contact_id,
                account_id=account.account_id,
                full_name=name,
                title=job_title,
                organization_name=organization,
                party_id=party,
                role=role_value,
                email=mail,
                phone=phone_number,
                is_primary=primary,
                active=True,
                notes=note_text,
            )
            self.config.contacts[contact_id] = contact
            return _contact_dict(contact)
        except _Refusal as exc:
            return exc.as_dict()

    @tool
    def update_account_contact(
        self,
        contact_id: str,
        full_name: Optional[str] = None,
        title: Optional[str] = None,
        organization_name: Optional[str] = None,
        party_id: Optional[str] = _UNSET,
        role: Optional[
            Literal[
                "OWNER",
                "ARCHITECT",
                "GENERAL_CONTRACTOR",
                "INSTALLER",
                "CONSULTANT",
                "MANUFACTURER",
                "OTHER",
            ]
        ] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        is_primary: Optional[bool] = None,
        active: Optional[bool] = None,
        notes: Optional[str] = _UNSET,
    ) -> dict:
        """Edit or deactivate an existing local contact, keeping historical task references intact.

        Args:
            contact_id: Local contact ID from create_account_contact or list_account_contacts.
            full_name: Replacement full name; omit to keep.
            title: Replacement job title; omit to keep.
            organization_name: Replacement employer; omit to keep.
            party_id: Replacement shared party ID (CWM-001, NRG-004, GDS-014, HWB-021, ALP-009); explicit null clears, omit to keep.
            role: Replacement local contact role; omit to keep.
            email: Replacement email; omit to keep.
            phone: Replacement phone; omit to keep.
            is_primary: true makes this the account's only primary contact; false removes primary.
            active: false deactivates the contact and clears is_primary; a primary contact must stay active.
            notes: Replacement notes; explicit null clears, omit to keep.

        Returns:
            The updated contact, or an error envelope with code NOT_FOUND, INVALID_VALUE or INVALID_STATE and no write; at least one value must change.
        """
        try:
            key = _require_str(contact_id, "contact_id")
            contact = self.config.contacts.get(key)
            if contact is None:
                raise _Refusal("NOT_FOUND", f"Contact {key} was not found.", "contact_id")

            new_name = contact.full_name if full_name is None else _require_str(full_name, "full_name")
            new_title = contact.title if title is None else _require_str(title, "title")
            new_organization = (
                contact.organization_name if organization_name is None else _require_str(organization_name, "organization_name")
            )
            if _is_unset(party_id):
                new_party = contact.party_id
            elif party_id is None:
                new_party = None
            else:
                new_party = _require_enum(party_id, "party_id", PARTY_IDS)
            new_role = contact.role if role is None else _require_enum(role, "role", CONTACT_ROLES)
            new_email = contact.email if email is None else _require_str(email, "email")
            new_phone = contact.phone if phone is None else _require_str(phone, "phone")
            new_notes = contact.notes if _is_unset(notes) else _optional_str(notes, "notes")
            new_active = contact.active if active is None else _require_bool(active, "active")
            if is_primary is None:
                new_primary = contact.is_primary
            else:
                new_primary = _require_bool(is_primary, "is_primary")
            if not new_active:
                new_primary = False
            if new_primary and not new_active:
                raise _Refusal("INVALID_STATE", "A primary contact must be active.", "is_primary")

            unchanged = (
                new_name == contact.full_name
                and new_title == contact.title
                and new_organization == contact.organization_name
                and new_party == contact.party_id
                and new_role == contact.role
                and new_email == contact.email
                and new_phone == contact.phone
                and new_notes == contact.notes
                and new_primary == contact.is_primary
                and new_active == contact.active
            )
            if unchanged:
                raise _Refusal(
                    "INVALID_VALUE",
                    "At least one editable field must be supplied with a value that changes the contact.",
                    "contact_id",
                )

            if new_primary:
                for other in self.config.contacts.values():
                    if other.contact_id != contact.contact_id and other.account_id == contact.account_id and other.is_primary:
                        other.is_primary = False

            contact.full_name = new_name
            contact.title = new_title
            contact.organization_name = new_organization
            contact.party_id = new_party
            contact.role = new_role
            contact.email = new_email
            contact.phone = new_phone
            contact.notes = new_notes
            contact.active = new_active
            contact.is_primary = new_primary
            return _contact_dict(contact)
        except _Refusal as exc:
            return exc.as_dict()

    @tool
    def list_account_contacts(
        self,
        account_id: Optional[str] = None,
        role: Optional[
            Literal[
                "OWNER",
                "ARCHITECT",
                "GENERAL_CONTRACTOR",
                "INSTALLER",
                "CONSULTANT",
                "MANUFACTURER",
                "OTHER",
            ]
        ] = None,
        active: Optional[bool] = None,
        contact_id: Optional[str] = None,
    ) -> dict:
        """List local account contacts, optionally filtered by account, role, active state or exact contact ID.

        Args:
            account_id: Optional account filter, such as CW-0142.
            role: Optional local role filter.
            active: Optional active-state filter; omit for both active and inactive contacts.
            contact_id: Optional exact local contact ID filter.

        Returns:
            A dict with contacts (ordered by contact_id) and count; no pagination.
        """
        try:
            account_filter = None if account_id is None else _require_str(account_id, "account_id")
            role_filter = None if role is None else _require_enum(role, "role", CONTACT_ROLES, code="INVALID_FILTER")
            active_filter = None if active is None else _require_bool(active, "active")
            id_filter = None if contact_id is None else _require_str(contact_id, "contact_id")

            rows = []
            for contact in self.config.contacts.values():
                if account_filter is not None and contact.account_id != account_filter:
                    continue
                if role_filter is not None and contact.role != role_filter:
                    continue
                if active_filter is not None and contact.active != active_filter:
                    continue
                if id_filter is not None and contact.contact_id != id_filter:
                    continue
                rows.append(contact)
            rows.sort(key=lambda row: row.contact_id)
            return {"contacts": [_contact_dict(row) for row in rows], "count": len(rows)}
        except _Refusal as exc:
            return exc.as_dict()

    # ---------------- leads ----------------

    @tool
    def create_lead(
        self,
        company_name: str,
        contact_name: str,
        email: str,
        phone: str,
        source: str,
        estimated_project_value: float,
        target_bid_date: DateStr,
        site_address: str,
        account_id: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Create a local pre-opportunity lead in status NEW; qualification never mints a shared opportunity.

        Args:
            company_name: Prospect company name.
            contact_name: Prospect contact name.
            email: Prospect email address.
            phone: Prospect phone number.
            source: Lead source label, such as REFERRAL or WEBSITE.
            estimated_project_value: Two-decimal USD estimate; must be non-negative.
            target_bid_date: America/Denver calendar target bid date (YYYY-MM-DD).
            site_address: Prospect project site address.
            account_id: Optional existing account link, such as CW-0142; null when unlinked.
            notes: Local notes; null when no text.

        Returns:
            The stored lead with lead_id, status NEW, currency USD and null disqualification_reason, or an error envelope with no write.
        """
        try:
            company = _require_str(company_name, "company_name")
            contact_person = _require_str(contact_name, "contact_name")
            mail = _require_str(email, "email")
            phone_number = _require_str(phone, "phone")
            source_value = _require_str(source, "source")
            value = _money(estimated_project_value, "estimated_project_value")
            bid_date = _require_date(target_bid_date, "target_bid_date")
            site = _require_str(site_address, "site_address")
            note_text = _optional_str(notes, "notes")
            if account_id is not None:
                linked = _require_str(account_id, "account_id")
                if linked not in self.config.accounts:
                    raise _Refusal(
                        "INVALID_REFERENCE",
                        f"Account {linked} was not found; omit account_id or use one of {sorted(self.config.accounts)}.",
                        "account_id",
                    )
            lead_id = self._allocate_id("LEAD", "lead_seq", self.config.leads)
            lead = Lead(
                lead_id=lead_id,
                company_name=company,
                contact_name=contact_person,
                email=mail,
                phone=phone_number,
                source=source_value,
                status="NEW",
                estimated_project_value=value,
                currency=CURRENCY,
                target_bid_date=bid_date,
                site_address=site,
                notes=note_text,
                disqualification_reason=None,
                account_id=account_id,
            )
            self.config.leads[lead_id] = lead
            return _lead_dict(lead)
        except _Refusal as exc:
            return exc.as_dict()

    @tool
    def update_lead(
        self,
        lead_id: str,
        company_name: Optional[str] = None,
        contact_name: Optional[str] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        source: Optional[str] = None,
        estimated_project_value: Optional[float] = None,
        target_bid_date: Optional[DateStr] = None,
        site_address: Optional[str] = None,
        notes: Optional[str] = _UNSET,
        account_id: Optional[str] = _UNSET,
        status: Optional[Literal["NEW", "CONTACTED", "QUALIFIED", "DISQUALIFIED"]] = None,
        disqualification_reason: Optional[str] = None,
    ) -> dict:
        """Update local lead facts or move an OPEN lead through qualification until it is disqualified.

        Args:
            lead_id: Local lead ID from create_lead or list_leads.
            company_name: Replacement company name; omit to keep.
            contact_name: Replacement contact name; omit to keep.
            email: Replacement email; omit to keep.
            phone: Replacement phone; omit to keep.
            source: Replacement source label; omit to keep.
            estimated_project_value: Replacement two-decimal USD estimate; omit to keep.
            target_bid_date: Replacement America/Denver bid date (YYYY-MM-DD); omit to keep.
            site_address: Replacement site address; omit to keep.
            notes: Replacement notes; explicit null clears, omit to keep.
            account_id: Replacement account link, such as CW-0142; explicit null unlinks, omit to keep.
            status: New local status; DISQUALIFIED is terminal and requires disqualification_reason.
            disqualification_reason: Required when status is DISQUALIFIED; null clears otherwise.

        Returns:
            The updated lead, or an error envelope with code NOT_FOUND, INVALID_STATE or INVALID_STATUS and no write; a DISQUALIFIED lead cannot be edited.
        """
        try:
            key = _require_str(lead_id, "lead_id")
            lead = self.config.leads.get(key)
            if lead is None:
                raise _Refusal("NOT_FOUND", f"Lead {key} was not found.", "lead_id")
            if lead.status == "DISQUALIFIED":
                raise _Refusal(
                    "INVALID_STATE",
                    f"Lead {key} is DISQUALIFIED and terminal; re-engage with a new lead instead.",
                    "lead_id",
                )

            new_company = lead.company_name if company_name is None else _require_str(company_name, "company_name")
            new_contact = lead.contact_name if contact_name is None else _require_str(contact_name, "contact_name")
            new_email = lead.email if email is None else _require_str(email, "email")
            new_phone = lead.phone if phone is None else _require_str(phone, "phone")
            new_source = lead.source if source is None else _require_str(source, "source")
            new_value = (
                lead.estimated_project_value
                if estimated_project_value is None
                else _money(estimated_project_value, "estimated_project_value")
            )
            new_bid = lead.target_bid_date if target_bid_date is None else _require_date(target_bid_date, "target_bid_date")
            new_site = lead.site_address if site_address is None else _require_str(site_address, "site_address")
            new_notes = lead.notes if _is_unset(notes) else _optional_str(notes, "notes")
            if _is_unset(account_id):
                new_account = lead.account_id
            elif account_id is None:
                new_account = None
            else:
                new_account = _require_str(account_id, "account_id")
                if new_account not in self.config.accounts:
                    raise _Refusal(
                        "INVALID_REFERENCE",
                        f"Account {new_account} was not found; omit account_id or use one of {sorted(self.config.accounts)}.",
                        "account_id",
                    )
            new_status = lead.status if status is None else _require_enum(status, "status", LEAD_STATUSES, code="INVALID_STATUS")
            reason = _optional_str(disqualification_reason, "disqualification_reason")
            if new_status == "DISQUALIFIED":
                if not reason:
                    raise _Refusal(
                        "INVALID_STATUS",
                        "A disqualification reason is required when status is DISQUALIFIED.",
                        "disqualification_reason",
                    )
                new_reason = reason
            else:
                if reason:
                    raise _Refusal(
                        "INVALID_STATUS",
                        "disqualification_reason may only be set when status is DISQUALIFIED.",
                        "disqualification_reason",
                    )
                new_reason = None

            unchanged = (
                new_company == lead.company_name
                and new_contact == lead.contact_name
                and new_email == lead.email
                and new_phone == lead.phone
                and new_source == lead.source
                and _money_equal(new_value, lead.estimated_project_value)
                and new_bid == lead.target_bid_date
                and new_site == lead.site_address
                and new_notes == lead.notes
                and new_account == lead.account_id
                and new_status == lead.status
                and new_reason == lead.disqualification_reason
            )
            if unchanged:
                raise _Refusal(
                    "INVALID_VALUE",
                    "At least one editable field must be supplied with a value that changes the lead.",
                    "lead_id",
                )

            lead.company_name = new_company
            lead.contact_name = new_contact
            lead.email = new_email
            lead.phone = new_phone
            lead.source = new_source
            lead.estimated_project_value = new_value
            lead.target_bid_date = new_bid
            lead.site_address = new_site
            lead.notes = new_notes
            lead.account_id = new_account
            lead.status = new_status
            lead.disqualification_reason = new_reason
            return _lead_dict(lead)
        except _Refusal as exc:
            return exc.as_dict()

    @tool
    def list_leads(
        self,
        lead_id: Optional[str] = None,
        status: Optional[Literal["NEW", "CONTACTED", "QUALIFIED", "DISQUALIFIED"]] = None,
        source: Optional[str] = None,
        target_bid_date: Optional[DateStr] = None,
        account_id: Optional[str] = None,
    ) -> dict:
        """List local leads, optionally filtered by exact ID, status, source, bid date or linked account.

        Args:
            lead_id: Optional exact local lead ID filter.
            status: Optional local status filter; disqualified leads keep their reason.
            source: Optional source label filter.
            target_bid_date: Optional exact America/Denver bid date filter (YYYY-MM-DD).
            account_id: Optional linked account filter, such as CW-0142.

        Returns:
            A dict with leads (ordered by lead_id) and count; no pagination.
        """
        try:
            id_filter = None if lead_id is None else _require_str(lead_id, "lead_id")
            status_filter = None if status is None else _require_enum(status, "status", LEAD_STATUSES, code="INVALID_FILTER")
            source_filter = None if source is None else _require_str(source, "source")
            date_filter = None if target_bid_date is None else _require_date(target_bid_date, "target_bid_date")
            account_filter = None if account_id is None else _require_str(account_id, "account_id")

            rows = []
            for lead in self.config.leads.values():
                if id_filter is not None and lead.lead_id != id_filter:
                    continue
                if status_filter is not None and lead.status != status_filter:
                    continue
                if source_filter is not None and lead.source != source_filter:
                    continue
                if date_filter is not None and lead.target_bid_date != date_filter:
                    continue
                if account_filter is not None and lead.account_id != account_filter:
                    continue
                rows.append(lead)
            rows.sort(key=lambda row: row.lead_id)
            return {"leads": [_lead_dict(row) for row in rows], "count": len(rows)}
        except _Refusal as exc:
            return exc.as_dict()

    # ---------------- deal registrations ----------------

    @tool
    def create_deal_registration_draft(
        self,
        deal_registration_id: str,
        status: Literal["REGISTERED", "WITHDRAWN"],
        opportunity_id: Optional[str] = None,
        site_address: Optional[str] = None,
        estimated_value: Optional[float] = None,
        target_bid_date: Optional[DateStr] = None,
        registered_at: Optional[DateTimeStr] = None,
    ) -> dict:
        """Draft the next unsent deal-registration version for a known opportunity, for later export.

        Args:
            deal_registration_id: Business identity; a new ID such as DLR-2026-0042 or an existing sent ID for a correction.
            status: REGISTERED for new registrations and corrections; WITHDRAWN only as a later, terminal version.
            opportunity_id: Known opportunity ID; required for version 1 and must match the current version otherwise.
            site_address: Registration site address; required for version 1, omitted copies the current version.
            estimated_value: Two-decimal USD estimate; required for version 1, omitted copies the current version.
            target_bid_date: America/Denver bid date (YYYY-MM-DD); required for version 1, omitted copies the current version.
            registered_at: Timezone-aware ISO 8601 instant not later than now; required for version 1, omitted preserves the original event time.

        Returns:
            The unsent draft with draft_id, version and predecessor_version, or an error envelope with code INVALID_STATE, INVALID_REFERENCE or INVALID_VALUE and no write.
        """
        try:
            rid = _require_str(deal_registration_id, "deal_registration_id")
            status_value = _require_enum(status, "status", REGISTRATION_STATUSES)
            versions = self._registration_versions(rid)
            if self._draft_for(rid) is not None:
                raise _Refusal(
                    "INVALID_STATE",
                    f"A draft already exists for deal registration {rid}; export, correct or discard it first.",
                    "deal_registration_id",
                )
            now = self._now()

            if not versions:
                if status_value != "REGISTERED":
                    raise _Refusal(
                        "INVALID_STATE",
                        f"Deal registration {rid} has no sent version; a first version must be REGISTERED and an unwanted draft is discarded instead.",
                        "status",
                    )
                if opportunity_id is None:
                    raise _Refusal("INVALID_VALUE", "opportunity_id is required for a first registration version.", "opportunity_id")
                if site_address is None:
                    raise _Refusal("INVALID_VALUE", "site_address is required for a first registration version.", "site_address")
                if estimated_value is None:
                    raise _Refusal("INVALID_VALUE", "estimated_value is required for a first registration version.", "estimated_value")
                if target_bid_date is None:
                    raise _Refusal("INVALID_VALUE", "target_bid_date is required for a first registration version.", "target_bid_date")
                if registered_at is None:
                    raise _Refusal("INVALID_VALUE", "registered_at is required for a first registration version.", "registered_at")
                opportunity = self.config.opportunities.get(_require_str(opportunity_id, "opportunity_id"))
                if opportunity is None:
                    raise _Refusal(
                        "INVALID_REFERENCE",
                        f"Opportunity {opportunity_id} was not found; use one of {sorted(self.config.opportunities)}.",
                        "opportunity_id",
                    )
                for other_id in {row.deal_registration_id for row in self.config.deal_registration_versions.values()}:
                    other_versions = self._registration_versions(other_id)
                    if not other_versions:
                        continue
                    current = other_versions[-1]
                    if current.status == "REGISTERED" and current.opportunity_id == opportunity.opportunity_id:
                        raise _Refusal(
                            "INVALID_STATE",
                            f"Deal registration {other_id} is the current REGISTERED registration for opportunity "
                            f"{opportunity.opportunity_id}; correct or withdraw it instead of creating {rid}.",
                            "opportunity_id",
                        )
                site = _require_str(site_address, "site_address")
                value = _money(estimated_value, "estimated_value")
                bid_date = _require_date(target_bid_date, "target_bid_date")
                registered_instant = _require_instant(registered_at, "registered_at")
                if registered_instant > now:
                    raise _Refusal(
                        "INVALID_VALUE",
                        f"registered_at {registered_at} is later than current_time {self.config.current_time}.",
                        "registered_at",
                    )
                registered_text = registered_at
                account = self.config.accounts.get(opportunity.account_id)
                account_name = account.account_name if account is not None else ""
                version_number = 1
                predecessor = None
            else:
                current = versions[-1]
                if current.status == "WITHDRAWN":
                    raise _Refusal(
                        "INVALID_STATE",
                        f"Deal registration {rid} version {current.version} is WITHDRAWN and terminal; no later version may be exported.",
                        "deal_registration_id",
                    )
                if opportunity_id is not None and _require_str(opportunity_id, "opportunity_id") != current.opportunity_id:
                    raise _Refusal(
                        "INVALID_STATE",
                        f"Deal registration {rid} is registered against opportunity {current.opportunity_id}; "
                        "changing the opportunity requires withdrawing this ID and using a new deal_registration_id.",
                        "opportunity_id",
                    )
                if status_value == "WITHDRAWN":
                    for field_name, supplied, existing in (
                        ("site_address", site_address, current.site_address),
                        ("estimated_value", estimated_value, current.estimated_value),
                        ("target_bid_date", target_bid_date, current.target_bid_date),
                        ("registered_at", registered_at, current.registered_at),
                    ):
                        if supplied is None:
                            continue
                        if field_name == "estimated_value":
                            if not _money_equal(_money(supplied, field_name), existing):
                                raise _Refusal(
                                    "INVALID_STATE",
                                    f"A WITHDRAWN version copies deal registration {rid} version {current.version} and cannot change {field_name}.",
                                    field_name,
                                )
                        elif field_name == "target_bid_date":
                            if _require_date(supplied, field_name) != existing:
                                raise _Refusal(
                                    "INVALID_STATE",
                                    f"A WITHDRAWN version copies deal registration {rid} version {current.version} and cannot change {field_name}.",
                                    field_name,
                                )
                        elif field_name == "registered_at":
                            if _require_instant(supplied, field_name) != _parse_instant(existing):
                                raise _Refusal(
                                    "INVALID_STATE",
                                    f"A WITHDRAWN version copies deal registration {rid} version {current.version} and cannot change {field_name}.",
                                    field_name,
                                )
                        elif supplied != existing:
                            raise _Refusal(
                                "INVALID_STATE",
                                f"A WITHDRAWN version copies deal registration {rid} version {current.version} and cannot change {field_name}.",
                                field_name,
                            )
                    site = current.site_address
                    value = current.estimated_value
                    bid_date = current.target_bid_date
                    registered_instant = _parse_instant(current.registered_at)
                    registered_text = current.registered_at
                else:
                    site = current.site_address if site_address is None else _require_str(site_address, "site_address")
                    value = current.estimated_value if estimated_value is None else _money(estimated_value, "estimated_value")
                    bid_date = (
                        current.target_bid_date if target_bid_date is None else _require_date(target_bid_date, "target_bid_date")
                    )
                    if registered_at is None:
                        registered_instant = _parse_instant(current.registered_at)
                        registered_text = current.registered_at
                    else:
                        registered_instant = _require_instant(registered_at, "registered_at")
                        registered_text = registered_at
                    if registered_instant > now:
                        raise _Refusal(
                            "INVALID_VALUE",
                            f"registered_at {registered_at} is later than current_time {self.config.current_time}.",
                            "registered_at",
                        )
                    if (
                        site == current.site_address
                        and _money_equal(value, current.estimated_value)
                        and bid_date == current.target_bid_date
                        and registered_instant == _parse_instant(current.registered_at)
                    ):
                        raise _Refusal(
                            "INVALID_STATE",
                            f"A correction to deal registration {rid} must change site_address, estimated_value, "
                            "target_bid_date or registered_at; discard the draft instead if nothing changed.",
                            "deal_registration_id",
                        )
                version_number = current.version + 1
                predecessor = current.version
                account = self.config.accounts.get(current.account_id)
                account_name = account.account_name if account is not None else ""
                opportunity = self.config.opportunities.get(current.opportunity_id)

            if opportunity is None:
                raise _Refusal(
                    "INVALID_REFERENCE",
                    f"Opportunity {current.opportunity_id if versions else opportunity_id} was not found.",
                    "opportunity_id",
                )

            draft_id = self._allocate_id("DRD", "draft_seq", self.config.deal_registration_drafts)
            draft = DealRegistrationDraft(
                draft_id=draft_id,
                deal_registration_id=rid,
                version=version_number,
                predecessor_version=predecessor,
                status=status_value,
                rep_agency_id=REP_AGENCY_ID,
                account_id=opportunity.account_id,
                account_name=account_name,
                opportunity_id=opportunity.opportunity_id,
                project_name=opportunity.project_name,
                site_address=site,
                estimated_value=value,
                currency=CURRENCY,
                target_bid_date=bid_date,
                registered_at=registered_text,
            )
            self.config.deal_registration_drafts[draft_id] = draft
            return _draft_dict(draft)
        except _Refusal as exc:
            return exc.as_dict()

    @tool
    def update_deal_registration_draft(
        self,
        draft_id: str,
        site_address: Optional[str] = None,
        estimated_value: Optional[float] = None,
        target_bid_date: Optional[DateStr] = None,
        registered_at: Optional[DateTimeStr] = None,
    ) -> dict:
        """Correct the editable values of an unsent REGISTERED deal-registration draft before export.

        Args:
            draft_id: Local draft ID from create_deal_registration_draft.
            site_address: Replacement site address; omit to keep.
            estimated_value: Replacement two-decimal USD estimate; omit to keep.
            target_bid_date: Replacement America/Denver bid date (YYYY-MM-DD); omit to keep.
            registered_at: Replacement timezone-aware ISO 8601 instant not later than now; omit to preserve the original event time.

        Returns:
            The updated draft, or an error envelope with code NOT_FOUND, INVALID_STATE or INVALID_VALUE and no write; a WITHDRAWN draft cannot be edited.
        """
        try:
            key = _require_str(draft_id, "draft_id")
            draft = self.config.deal_registration_drafts.get(key)
            if draft is None:
                raise _Refusal("NOT_FOUND", f"Draft {key} was not found.", "draft_id")
            if draft.status == "WITHDRAWN":
                raise _Refusal(
                    "INVALID_STATE",
                    f"Draft {key} is WITHDRAWN and cannot be edited; discard and recreate it.",
                    "draft_id",
                )
            if site_address is None and estimated_value is None and target_bid_date is None and registered_at is None:
                raise _Refusal(
                    "INVALID_VALUE",
                    "At least one of site_address, estimated_value, target_bid_date or registered_at is required.",
                    "draft_id",
                )
            new_site = draft.site_address if site_address is None else _require_str(site_address, "site_address")
            new_value = draft.estimated_value if estimated_value is None else _money(estimated_value, "estimated_value")
            new_bid = draft.target_bid_date if target_bid_date is None else _require_date(target_bid_date, "target_bid_date")
            new_registered = draft.registered_at
            if registered_at is not None:
                instant = _require_instant(registered_at, "registered_at")
                if instant > self._now():
                    raise _Refusal(
                        "INVALID_VALUE",
                        f"registered_at {registered_at} is later than current_time {self.config.current_time}.",
                        "registered_at",
                    )
                new_registered = registered_at

            draft.site_address = new_site
            draft.estimated_value = new_value
            draft.target_bid_date = new_bid
            draft.registered_at = new_registered
            return _draft_dict(draft)
        except _Refusal as exc:
            return exc.as_dict()

    @tool
    def discard_deal_registration_draft(self, draft_id: str) -> dict:
        """Delete an unsent deal-registration draft locally; no version is sent and no peer is affected.

        Args:
            draft_id: Local draft ID to delete.

        Returns:
            A dict with draft_id and discarded true, or an error envelope with code NOT_FOUND and field draft_id.
        """
        try:
            key = _require_str(draft_id, "draft_id")
            if key not in self.config.deal_registration_drafts:
                raise _Refusal("NOT_FOUND", f"Draft {key} was not found.", "draft_id")
            del self.config.deal_registration_drafts[key]
            return {"draft_id": key, "discarded": True}
        except _Refusal as exc:
            return exc.as_dict()

    @tool
    def export_deal_registration(self, draft_id: str) -> dict:
        """Send the draft as the next deal-registration version to CedarWorks Millwork over the fixed handoff.

        Args:
            draft_id: Local draft ID whose values are exported verbatim.

        Returns:
            The flat wire record (deal_registration_id, version, predecessor_version, status, rep_agency_id, account and opportunity IDs, project_name, site_address, estimated_value, currency, target_bid_date, registered_at), or an error envelope with no write.
        """
        try:
            key = _require_str(draft_id, "draft_id")
            draft = self.config.deal_registration_drafts.get(key)
            if draft is None:
                raise _Refusal("NOT_FOUND", f"Draft {key} was not found; it may already have been exported or discarded.", "draft_id")
            versions = self._registration_versions(draft.deal_registration_id)
            current = versions[-1] if versions else None
            if current is not None and current.status == "WITHDRAWN":
                raise _Refusal(
                    "INVALID_STATE",
                    f"Deal registration {draft.deal_registration_id} version {current.version} is WITHDRAWN and terminal; no later version may be exported.",
                    "deal_registration_id",
                )
            expected_version = 1 if current is None else current.version + 1
            expected_predecessor = None if current is None else current.version
            if draft.version != expected_version or draft.predecessor_version != expected_predecessor:
                raise _Refusal(
                    "STALE_VERSION",
                    f"The draft is version {draft.version} with predecessor {draft.predecessor_version} but "
                    f"{draft.deal_registration_id} requires version {expected_version} with predecessor {expected_predecessor}.",
                    "draft_id",
                )
            row_key = f"{draft.deal_registration_id}::v{draft.version}"
            if row_key in self.config.deal_registration_versions:
                raise _Refusal(
                    "DUPLICATE_EXPORT",
                    f"Deal registration {draft.deal_registration_id} version {draft.version} has already been exported.",
                    "version",
                )
            version_row = DealRegistrationVersion(
                deal_registration_id=draft.deal_registration_id,
                version=draft.version,
                predecessor_version=draft.predecessor_version,
                status=draft.status,
                rep_agency_id=draft.rep_agency_id,
                account_id=draft.account_id,
                account_name=draft.account_name,
                opportunity_id=draft.opportunity_id,
                project_name=draft.project_name,
                site_address=draft.site_address,
                estimated_value=draft.estimated_value,
                currency=draft.currency,
                target_bid_date=draft.target_bid_date,
                registered_at=draft.registered_at,
            )
            self.config.deal_registration_versions[row_key] = version_row
            del self.config.deal_registration_drafts[key]
            return _registration_wire(version_row)
        except _Refusal as exc:
            return exc.as_dict()

    @tool
    def get_deal_registration(self, deal_registration_id: str, version: Optional[int] = None) -> dict:
        """Read sent deal-registration versions plus any pending draft for one business ID.

        Args:
            deal_registration_id: Business identity, such as DLR-2026-0042.
            version: Optional exact sent version to return; omit to read every sent version.

        Returns:
            A dict with deal_registration_id, current_version, current_status, versions (exact wire records) and pending_draft; unknown IDs return NOT_FOUND.
        """
        try:
            rid = _require_str(deal_registration_id, "deal_registration_id")
            versions = self._registration_versions(rid)
            draft = self._draft_for(rid)
            if not versions and draft is None:
                raise _Refusal("NOT_FOUND", f"Deal registration {rid} was not found.", "deal_registration_id")
            if version is not None:
                wanted = _require_int(version, "version", 1)
                filtered = [row for row in versions if row.version == wanted]
                if not filtered:
                    raise _Refusal(
                        "NOT_FOUND",
                        f"Deal registration {rid} version {wanted} was never sent.",
                        "version",
                    )
                versions = filtered
            current = self._registration_versions(rid)
            return {
                "deal_registration_id": rid,
                "current_version": current[-1].version if current else None,
                "current_status": current[-1].status if current else None,
                "versions": [_registration_wire(row) for row in versions],
                "pending_draft": _draft_dict(draft) if draft is not None else None,
            }
        except _Refusal as exc:
            return exc.as_dict()

    # ---------------- quotes (received copies) ----------------

    @tool
    def import_quote(
        self,
        quote_id: str,
        version: int,
        predecessor_version: Optional[int],
        status: Literal["ISSUED", "SUPERSEDED", "WITHDRAWN"],
        opportunity_id: str,
        account_id: str,
        project_name: str,
        total_amount: float,
        currency: str,
        valid_until: DateStr,
        issued_at: DateTimeStr,
        scope_summary: str,
    ) -> dict:
        """Receive a CedarWorks-issued quote version and keep it as an immutable copy for customer follow-up.

        Args:
            quote_id: Quote business identity from CedarWorks, such as Q-2026-0031.
            version: Positive quote version; the highest received version is current.
            predecessor_version: null for version 1, otherwise exactly version-1.
            status: Quote wire status ISSUED, SUPERSEDED or WITHDRAWN.
            opportunity_id: Cited opportunity ID; must be a known opportunity.
            account_id: Cited account ID; must equal the opportunity account.
            project_name: Project name from the quote wire, preserved verbatim.
            total_amount: Two-decimal USD quoted total; must be non-negative.
            currency: ISO currency code, USD.
            valid_until: America/Denver calendar validity end date (YYYY-MM-DD).
            issued_at: Timezone-aware ISO 8601 issue instant not later than now.
            scope_summary: Scope text from the quote wire, preserved verbatim.

        Returns:
            The exact received wire record, or an error envelope with code DUPLICATE_IMPORT, INVALID_VALUE or INVALID_REFERENCE and no write.
        """
        try:
            qid = _require_str(quote_id, "quote_id")
            number = _require_int(version, "version", 1)
            if number == 1:
                if predecessor_version is not None:
                    raise _Refusal("INVALID_VALUE", "predecessor_version must be null for version 1.", "predecessor_version")
                predecessor = None
            else:
                predecessor = _require_int(predecessor_version, "predecessor_version", 1)
                if predecessor != number - 1:
                    raise _Refusal(
                        "INVALID_VALUE",
                        f"predecessor_version must be {number - 1} for quote version {number}.",
                        "predecessor_version",
                    )
            status_value = _require_enum(status, "status", QUOTE_STATUSES)
            opportunity = self.config.opportunities.get(_require_str(opportunity_id, "opportunity_id"))
            if opportunity is None:
                raise _Refusal(
                    "INVALID_REFERENCE",
                    f"Opportunity {opportunity_id} was not found; use one of {sorted(self.config.opportunities)}.",
                    "opportunity_id",
                )
            account = _require_str(account_id, "account_id")
            if account != opportunity.account_id:
                raise _Refusal(
                    "INVALID_REFERENCE",
                    f"account_id {account} does not match opportunity {opportunity.opportunity_id} account {opportunity.account_id}.",
                    "account_id",
                )
            name = _require_str(project_name, "project_name")
            total = _money(total_amount, "total_amount")
            currency_value = _require_enum(currency, "currency", (CURRENCY,))
            validity = _require_date(valid_until, "valid_until")
            issued_instant = _require_instant(issued_at, "issued_at")
            if issued_instant > self._now():
                raise _Refusal(
                    "INVALID_VALUE",
                    f"issued_at {issued_at} is later than current_time {self.config.current_time}; this quote has not been issued yet.",
                    "issued_at",
                )
            scope = _require_str(scope_summary, "scope_summary")

            row_key = f"{qid}::v{number}"
            if row_key in self.config.quote_versions:
                raise _Refusal("DUPLICATE_IMPORT", f"Quote {qid} version {number} has already been imported.", "version")

            quote = QuoteVersion(
                quote_id=qid,
                version=number,
                predecessor_version=predecessor,
                status=status_value,
                opportunity_id=opportunity.opportunity_id,
                account_id=account,
                project_name=name,
                total_amount=total,
                currency=currency_value,
                valid_until=validity,
                issued_at=issued_at,
                scope_summary=scope,
            )
            self.config.quote_versions[row_key] = quote
            return _quote_wire(quote)
        except _Refusal as exc:
            return exc.as_dict()

    @tool
    def list_quotes(self, quote_id: Optional[str] = None, version: Optional[int] = None) -> dict:
        """List received quote versions grouped by quote ID, with currentness for follow-up discovery.

        Args:
            quote_id: Optional quote ID filter, such as Q-2026-0031; omit to list every received quote.
            version: Optional exact version filter; requires quote_id.

        Returns:
            A dict with quotes (each holding quote_id, current_version, current_status and its exact wire version records) and count of quote groups.
        """
        try:
            quote_filter = None if quote_id is None else _require_str(quote_id, "quote_id")
            version_filter = None if version is None else _require_int(version, "version", 1)
            if version_filter is not None and quote_filter is None:
                raise _Refusal("INVALID_FILTER", "version requires quote_id.", "quote_id")

            groups = {}
            for row in self.config.quote_versions.values():
                groups.setdefault(row.quote_id, []).append(row)

            out = []
            for qid in sorted(groups):
                if quote_filter is not None and qid != quote_filter:
                    continue
                rows = sorted(groups[qid], key=lambda row: row.version)
                current = rows[-1]
                if version_filter is not None:
                    rows = [row for row in rows if row.version == version_filter]
                out.append(
                    {
                        "quote_id": qid,
                        "current_version": current.version,
                        "current_status": current.status,
                        "versions": [_quote_wire(row) for row in rows],
                    }
                )
            return {"quotes": out, "count": len(out)}
        except _Refusal as exc:
            return exc.as_dict()

    # ---------------- follow-up tasks ----------------

    @tool
    def create_follow_up_task(
        self,
        subject: str,
        due_date: DateStr,
        assignee: str,
        related_type: Literal["ACCOUNT", "CONTACT", "LEAD", "OPPORTUNITY", "DEAL_REGISTRATION", "QUOTE"],
        related_id: str,
        related_version: Optional[int] = None,
        priority: Literal["LOW", "NORMAL", "HIGH"] = "NORMAL",
        notes: Optional[str] = None,
    ) -> dict:
        """Create an OPEN follow-up task linked to a record or to the exact current registration or quote version.

        Args:
            subject: Short task subject.
            due_date: America/Denver calendar due date (YYYY-MM-DD).
            assignee: Person or desk responsible for the task.
            related_type: ACCOUNT, CONTACT, LEAD, OPPORTUNITY, DEAL_REGISTRATION or QUOTE.
            related_id: Business or local ID of the linked record, such as CW-0142 or DLR-2026-0042.
            related_version: Required exact version for DEAL_REGISTRATION or QUOTE (must be current and live); omit for other types.
            priority: LOW, NORMAL or HIGH; defaults to NORMAL.
            notes: Local task notes; null when no text.

        Returns:
            The task with created_at, is_overdue and related_is_current, or an error envelope with code STALE_REFERENCE, NOT_FOUND or INVALID_VALUE and no write.
        """
        try:
            task_subject = _require_str(subject, "subject")
            due = _require_date(due_date, "due_date")
            owner = _require_str(assignee, "assignee")
            type_value = _require_enum(related_type, "related_type", RELATED_TYPES)
            related = _require_str(related_id, "related_id")
            priority_value = _require_enum(priority, "priority", TASK_PRIORITIES)
            note_text = _optional_str(notes, "notes")

            if type_value in ("DEAL_REGISTRATION", "QUOTE"):
                if related_version is None:
                    raise _Refusal(
                        "INVALID_VALUE",
                        f"related_version is required for {type_value} links.",
                        "related_version",
                    )
                wanted = _require_int(related_version, "related_version", 1)
                if type_value == "DEAL_REGISTRATION":
                    rows = self._registration_versions(related)
                else:
                    rows = self._quote_versions(related)
                if not rows:
                    raise _Refusal(
                        "NOT_FOUND",
                        f"{type_value} {related} has no received or sent version to link.",
                        "related_id",
                    )
                current = rows[-1]
                live = current.status == ("REGISTERED" if type_value == "DEAL_REGISTRATION" else "ISSUED")
                if wanted != current.version or not live:
                    raise _Refusal(
                        "STALE_REFERENCE",
                        f"{type_value} {related} version {wanted} is not the current live version "
                        f"({current.version} with status {current.status}).",
                        "related_version",
                    )
            else:
                if related_version is not None:
                    raise _Refusal(
                        "INVALID_VALUE",
                        f"related_version must be omitted for {type_value} links.",
                        "related_version",
                    )
                wanted = None
                if type_value == "ACCOUNT":
                    exists = related in self.config.accounts
                elif type_value == "CONTACT":
                    exists = related in self.config.contacts
                elif type_value == "LEAD":
                    exists = related in self.config.leads
                else:
                    exists = related in self.config.opportunities
                if not exists:
                    raise _Refusal("NOT_FOUND", f"{type_value} {related} was not found.", "related_id")

            task_id = self._allocate_id("TASK", "task_seq", self.config.follow_up_tasks)
            task = FollowUpTask(
                task_id=task_id,
                subject=task_subject,
                notes=note_text,
                due_date=due,
                status="OPEN",
                priority=priority_value,
                assignee=owner,
                related_type=type_value,
                related_id=related,
                related_version=wanted,
                created_at=self.config.current_time,
                completed_at=None,
                cancelled_at=None,
                outcome_note=None,
                cancel_reason=None,
            )
            self.config.follow_up_tasks[task_id] = task
            return self._task_dict(task)
        except _Refusal as exc:
            return exc.as_dict()

    @tool
    def update_follow_up_task(
        self,
        task_id: str,
        subject: Optional[str] = None,
        notes: Optional[str] = _UNSET,
        due_date: Optional[DateStr] = None,
        priority: Optional[Literal["LOW", "NORMAL", "HIGH"]] = None,
        assignee: Optional[str] = None,
    ) -> dict:
        """Edit or reschedule an OPEN follow-up task; the typed link to its record or version never changes.

        Args:
            task_id: Local task ID from create_follow_up_task or list_follow_up_tasks.
            subject: Replacement subject; omit to keep.
            notes: Replacement notes; explicit null clears, omit to keep.
            due_date: Replacement America/Denver due date (YYYY-MM-DD); omit to keep.
            priority: Replacement priority LOW, NORMAL or HIGH; omit to keep.
            assignee: Replacement assignee; omit to keep.

        Returns:
            The updated task with recomputed is_overdue and related_is_current, or an error envelope with code NOT_FOUND or INVALID_STATE and no write.
        """
        try:
            key = _require_str(task_id, "task_id")
            task = self.config.follow_up_tasks.get(key)
            if task is None:
                raise _Refusal("NOT_FOUND", f"Task {key} was not found.", "task_id")
            if task.status != "OPEN":
                raise _Refusal("INVALID_STATE", f"Task {key} is {task.status} and terminal; only an OPEN task can be edited.", "task_id")
            if subject is None and _is_unset(notes) and due_date is None and priority is None and assignee is None:
                raise _Refusal(
                    "INVALID_VALUE",
                    "At least one of subject, notes, due_date, priority or assignee is required.",
                    "task_id",
                )
            new_subject = task.subject if subject is None else _require_str(subject, "subject")
            new_notes = task.notes if _is_unset(notes) else _optional_str(notes, "notes")
            new_due = task.due_date if due_date is None else _require_date(due_date, "due_date")
            new_priority = task.priority if priority is None else _require_enum(priority, "priority", TASK_PRIORITIES)
            new_assignee = task.assignee if assignee is None else _require_str(assignee, "assignee")

            task.subject = new_subject
            task.notes = new_notes
            task.due_date = new_due
            task.priority = new_priority
            task.assignee = new_assignee
            return self._task_dict(task)
        except _Refusal as exc:
            return exc.as_dict()

    @tool
    def complete_follow_up_task(self, task_id: str, outcome_note: str) -> dict:
        """Complete an OPEN follow-up task with a retained outcome; completion is terminal and may be early.

        Args:
            task_id: Local OPEN task ID to complete.
            outcome_note: Outcome or result retained on the completed task.

        Returns:
            The COMPLETED task with completed_at set from current_time, or an error envelope with code NOT_FOUND or INVALID_STATE and no write.
        """
        try:
            key = _require_str(task_id, "task_id")
            task = self.config.follow_up_tasks.get(key)
            if task is None:
                raise _Refusal("NOT_FOUND", f"Task {key} was not found.", "task_id")
            if task.status != "OPEN":
                raise _Refusal("INVALID_STATE", f"Task {key} is {task.status} and terminal; only an OPEN task can be completed.", "task_id")
            outcome = _require_str(outcome_note, "outcome_note")
            if self._now() < _parse_instant(task.created_at):
                raise _Refusal(
                    "INVALID_STATE",
                    f"Task {key} was created at {task.created_at}, later than current_time {self.config.current_time}.",
                    "task_id",
                )
            task.status = "COMPLETED"
            task.completed_at = self.config.current_time
            task.outcome_note = outcome
            return self._task_dict(task)
        except _Refusal as exc:
            return exc.as_dict()

    @tool
    def cancel_follow_up_task(self, task_id: str, reason: str) -> dict:
        """Cancel an OPEN follow-up task with a retained reason; cancellation is terminal and remains readable.

        Args:
            task_id: Local OPEN task ID to cancel.
            reason: Cancellation reason retained on the terminal task.

        Returns:
            The CANCELLED task with cancelled_at set from current_time, or an error envelope with code NOT_FOUND or INVALID_STATE and no write.
        """
        try:
            key = _require_str(task_id, "task_id")
            task = self.config.follow_up_tasks.get(key)
            if task is None:
                raise _Refusal("NOT_FOUND", f"Task {key} was not found.", "task_id")
            if task.status != "OPEN":
                raise _Refusal("INVALID_STATE", f"Task {key} is {task.status} and terminal; only an OPEN task can be cancelled.", "task_id")
            why = _require_str(reason, "reason")
            task.status = "CANCELLED"
            task.cancelled_at = self.config.current_time
            task.cancel_reason = why
            return self._task_dict(task)
        except _Refusal as exc:
            return exc.as_dict()

    @tool
    def list_follow_up_tasks(
        self,
        status: Optional[Literal["OPEN", "COMPLETED", "CANCELLED"]] = None,
        overdue_only: bool = False,
        related_type: Optional[Literal["ACCOUNT", "CONTACT", "LEAD", "OPPORTUNITY", "DEAL_REGISTRATION", "QUOTE"]] = None,
        related_id: Optional[str] = None,
        task_id: Optional[str] = None,
    ) -> dict:
        """List follow-up tasks by status, overdue state, linked type or linked record, ordered by due date then task ID.

        Args:
            status: Optional OPEN, COMPLETED or CANCELLED filter.
            overdue_only: When true, return only OPEN tasks past their America/Denver due date; defaults to false.
            related_type: Optional linked-record type filter.
            related_id: Optional linked business or local ID filter.
            task_id: Optional exact local task ID filter.

        Returns:
            A dict with tasks ordered by due_date then task_id (each carrying is_overdue and related_is_current) and count; no pagination.
        """
        try:
            status_filter = None if status is None else _require_enum(status, "status", TASK_STATUSES, code="INVALID_FILTER")
            overdue_filter = _require_bool(overdue_only, "overdue_only")
            type_filter = None if related_type is None else _require_enum(related_type, "related_type", RELATED_TYPES, code="INVALID_FILTER")
            id_filter = None if related_id is None else _require_str(related_id, "related_id")
            task_filter = None if task_id is None else _require_str(task_id, "task_id")

            today = self._today().isoformat()
            rows = []
            for task in self.config.follow_up_tasks.values():
                if status_filter is not None and task.status != status_filter:
                    continue
                if overdue_filter and not (task.status == "OPEN" and task.due_date < today):
                    continue
                if type_filter is not None and task.related_type != type_filter:
                    continue
                if id_filter is not None and task.related_id != id_filter:
                    continue
                if task_filter is not None and task.task_id != task_filter:
                    continue
                rows.append(task)
            rows.sort(key=lambda row: (row.due_date, row.task_id))
            return {"tasks": [self._task_dict(row) for row in rows], "count": len(rows)}
        except _Refusal as exc:
            return exc.as_dict()


DATABASE_SCHEMA = [
    Account,
    Opportunity,
    AccountContact,
    Lead,
    DealRegistrationDraft,
    DealRegistrationVersion,
    QuoteVersion,
    FollowUpTask,
    NorthridgeRepGroupState,
]

TOOL_CLASS = NorthridgeRepGroup
