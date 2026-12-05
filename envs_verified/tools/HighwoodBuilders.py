"""Highwood Builders - GC procurement and closeout desk.

CedarWorks ecosystem member for the Glacier Ridge Lodge Public Spaces Renovation in
Whitefish, Montana. The signed-in project manager imports CedarWorks Millwork quote
versions and Alpine Installation completion evidence, issues versioned purchase
orders, acceptances (punch / retention terms) and warranty claims, and reads every
version back exactly as received or sent.
"""

import calendar
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool


# --------------------------------------------------------------------------------------
# Time zone and parsing helpers (America/Denver, no wall clock anywhere)
# --------------------------------------------------------------------------------------

try:  # prefer the real tz database when the runtime ships one
    from zoneinfo import ZoneInfo

    _DENVER_TZ = ZoneInfo("America/Denver")
except Exception:  # pragma: no cover - fallback to the US DST rule
    _DENVER_TZ = None

_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _nth_sunday(year: int, month: int, n: int) -> date:
    """Return the n-th Sunday of a month."""
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _denver_offset(utc_instant: datetime) -> timedelta:
    """US Mountain offset for a UTC instant (DST second Sunday March - first Sunday November)."""
    year = utc_instant.year
    start = datetime.combine(_nth_sunday(year, 3, 2), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=9)
    end = datetime.combine(_nth_sunday(year, 11, 1), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=8)
    if start <= utc_instant < end:
        return timedelta(hours=-6)
    return timedelta(hours=-7)


def _denver_datetime(instant: datetime) -> datetime:
    """Convert a timezone-aware instant to America/Denver local time."""
    utc = instant.astimezone(timezone.utc)
    if _DENVER_TZ is not None:
        return utc.astimezone(_DENVER_TZ)
    return utc + _denver_offset(utc)


def _denver_date(instant: datetime) -> date:
    """America/Denver calendar date of an instant."""
    return _denver_datetime(instant).date()


def _add_months(day: date, months: int) -> date:
    """Add whole months to a date, clamping to the last day of the target month."""
    total = (day.year * 12 + (day.month - 1)) + months
    year = total // 12
    month = total % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


# --------------------------------------------------------------------------------------
# Refusals
# --------------------------------------------------------------------------------------


class _Refusal(Exception):
    """Native refusal envelope carrying a top-level error object."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        body: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field:
            body["field"] = self.field
        return {"error": body}


def _parse_instant(value, field: str) -> datetime:
    """Parse a timezone-aware ISO 8601 instant, refusing naive or malformed text."""
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a timezone-aware ISO 8601 instant.", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a timezone-aware ISO 8601 instant.", field)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must include a timezone offset.", field)
    return parsed


def _parse_date(value, field: str) -> date:
    """Parse an America/Denver calendar date written as YYYY-MM-DD."""
    if not isinstance(value, str) or not _DATE_PATTERN.match(value.strip()):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a calendar date written as YYYY-MM-DD.", field)
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise _Refusal("INVALID_ARGUMENT", f"{field} is not a real calendar date.", field)


def _require_str(value, field: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a string.", field)
    if not allow_empty and not value.strip():
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a non-empty string.", field)
    return value


def _require_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be at least {minimum}.", field)
    return value


def _require_enum(value, field: str, allowed) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be one of {', '.join(sorted(allowed))}.", field)
    return value


def _money(value, field: str, minimum: Optional[Decimal] = None, maximum: Optional[Decimal] = None) -> Decimal:
    """Validate a two-decimal USD amount exactly (no binary-float rounding)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a number of US dollars.", field)
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a number of US dollars.", field)
    if not amount.is_finite():
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a finite number.", field)
    if amount.as_tuple().exponent < -2:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must have at most two decimal places.", field)
    if minimum is not None and amount < minimum:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be at least {minimum}.", field)
    if maximum is not None and amount > maximum:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must not exceed {maximum}.", field)
    return amount


def _as_decimal(value) -> Decimal:
    return Decimal(str(value))


def _safe_decimal(value, label: str) -> Decimal:
    """Authoring-side decimal conversion that reports problems as ValueError."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a number, got {value!r}")
    try:
        return Decimal(str(value))
    except InvalidOperation:
        raise ValueError(f"{label} must be a number, got {value!r}")


def _wire_equal(existing: dict, candidate: dict, instant_fields) -> bool:
    """Compare two wire payloads, comparing date-time fields by instant."""
    if set(existing.keys()) != set(candidate.keys()):
        return False
    for key, left in existing.items():
        right = candidate[key]
        if key in instant_fields:
            try:
                if _parse_instant(left, key) != _parse_instant(right, key):
                    return False
            except _Refusal:
                return False
        elif left != right:
            return False
    return True


# --------------------------------------------------------------------------------------
# Database schema
# --------------------------------------------------------------------------------------

QUOTE_STATUSES = ("ISSUED", "SUPERSEDED", "WITHDRAWN")
PO_STATUSES = ("ISSUED", "CANCELLED")
COMPLETION_STATUSES = ("COMPLETE", "COMPLETE_WITH_PUNCH", "INCOMPLETE")
ACCEPTANCE_STATUSES = ("ACCEPTED", "ACCEPTED_WITH_PUNCH", "REJECTED")
CLAIM_STATUSES = ("OPEN", "WITHDRAWN", "CLOSED")
SEVERITIES = ("LOW", "MEDIUM", "HIGH", "SAFETY")

QUOTE_WIRE_KEYS = (
    "quote_id",
    "version",
    "predecessor_version",
    "status",
    "opportunity_id",
    "account_id",
    "project_name",
    "total_amount",
    "currency",
    "valid_until",
    "issued_at",
    "scope_summary",
)
PO_WIRE_KEYS = (
    "purchase_order_id",
    "version",
    "predecessor_version",
    "status",
    "quote_id",
    "quote_version",
    "opportunity_id",
    "account_id",
    "total_amount",
    "currency",
    "deposit_due",
    "requested_delivery_date",
    "issued_at",
)
COMPLETION_WIRE_KEYS = (
    "completion_id",
    "version",
    "predecessor_version",
    "status",
    "work_order_id",
    "work_order_version",
    "completed_at",
    "punch_list_count",
    "punch_summary",
    "installed_by",
)
ACCEPTANCE_WIRE_KEYS = (
    "acceptance_id",
    "version",
    "predecessor_version",
    "status",
    "completion_id",
    "completion_version",
    "opportunity_id",
    "accepted_at",
    "retention_release_due",
    "comments",
)
CLAIM_WIRE_KEYS = (
    "claim_id",
    "version",
    "predecessor_version",
    "status",
    "order_id",
    "opportunity_id",
    "reported_at",
    "issue_description",
    "affected_area",
    "severity",
    "requested_response_date",
)


class ProjectReference(BaseModel):
    """Read-only shared project context for the single Glacier Ridge Lodge renovation."""

    account_id: str = Field(default="CW-0142", description="Manufacturer-owned account ID.")
    account_name: str = Field(default="Glacier Ridge Lodge", description="Account display name.")
    opportunity_id: str = Field(default="OPP-2026-0017", description="Manufacturer-owned opportunity ID.")
    project_name: str = Field(
        default="Glacier Ridge Lodge Public Spaces Renovation", description="Project display name."
    )
    site_address: str = Field(
        default="2450 Big Mountain Road, Whitefish, MT 59937", description="Project site address."
    )
    gc_party_id: str = Field(default="HWB-021", description="Highwood Builders party ID.")
    manufacturer_party_id: str = Field(default="CWM-001", description="CedarWorks Millwork party ID.")
    installer_party_id: str = Field(default="ALP-009", description="Alpine Installation party ID.")
    bid_due_date: str = Field(default="2026-04-17", description="America/Denver bid due date, YYYY-MM-DD.")
    currency: str = Field(default="USD", description="Currency code used by every monetary wire field.")
    timezone: str = Field(default="America/Denver", description="IANA time zone for every calendar-date rule.")
    warranty_term_months: int = Field(
        default=12, ge=1, description="Modeled contract-correction period in months after acceptance."
    )


class QuoteReceipt(BaseModel):
    """Verbatim imported CedarWorks quote version plus local bid-receipt audit."""

    quote_id: str = Field(description="CedarWorks quote business ID, for example Q-2026-0031.")
    version: int = Field(ge=1, description="Positive quote version; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Immediately preceding quote version; null for version 1."
    )
    status: Literal["ISSUED", "SUPERSEDED", "WITHDRAWN"] = Field(description="Quote wire status.")
    opportunity_id: str = Field(description="Opportunity ID carried on the quote wire.")
    account_id: str = Field(description="Account ID carried on the quote wire.")
    project_name: str = Field(description="Project display name carried on the quote wire.")
    total_amount: float = Field(ge=0, description="Two-decimal USD quote total.")
    currency: str = Field(description="Currency code of the quote total; USD.")
    valid_until: str = Field(description="America/Denver date the offer stays valid through, inclusive.")
    issued_at: str = Field(description="Timezone-aware instant the quote was issued.")
    scope_summary: str = Field(description="Quoted millwork scope summary.")
    received_at: str = Field(description="Local receipt instant, stamped from current_time on import.")
    on_time: bool = Field(description="True when the America/Denver receipt date is on or before the bid due date.")


class PurchaseOrder(BaseModel):
    """GC-authored acceptance of a specific quote version, exported to CedarWorks Millwork."""

    purchase_order_id: str = Field(description="GC purchase-order business ID, for example PO-2026-0114.")
    version: int = Field(ge=1, description="Positive purchase-order version; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Immediately preceding purchase-order version; null for version 1."
    )
    status: Literal["ISSUED", "CANCELLED"] = Field(description="ISSUED or CANCELLED; CANCELLED is terminal.")
    quote_id: str = Field(description="CedarWorks quote ID cited by the purchase order.")
    quote_version: int = Field(ge=1, description="CedarWorks quote version cited by the purchase order.")
    opportunity_id: str = Field(description="Opportunity ID copied from the cited quote.")
    account_id: str = Field(description="Account ID copied from the cited quote.")
    total_amount: float = Field(ge=0, description="Quote total copied from the cited quote, never caller-set.")
    currency: str = Field(description="Currency copied from the cited quote.")
    deposit_due: float = Field(ge=0, description="Two-decimal USD deposit, between 0 and the quote total inclusive.")
    requested_delivery_date: str = Field(description="America/Denver requested delivery date, on or after the issue date.")
    issued_at: str = Field(description="Timezone-aware instant the purchase order was issued.")


class InstallationCompletion(BaseModel):
    """Verbatim Alpine Installation completion evidence, including punch state."""

    completion_id: str = Field(description="Alpine completion business ID, for example IC-2026-0073.")
    version: int = Field(ge=1, description="Positive completion version; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Immediately preceding completion version; null for version 1."
    )
    status: Literal["COMPLETE", "COMPLETE_WITH_PUNCH", "INCOMPLETE"] = Field(
        description="COMPLETE, COMPLETE_WITH_PUNCH or INCOMPLETE."
    )
    work_order_id: str = Field(description="Alpine installation work-order ID cited by the completion.")
    work_order_version: int = Field(ge=1, description="Alpine installation work-order version cited by the completion.")
    completed_at: str = Field(description="Timezone-aware instant installation was completed.")
    punch_list_count: int = Field(ge=0, description="Number of outstanding punch items.")
    punch_summary: Optional[str] = Field(
        default=None, description="Punch summary text; null exactly when punch_list_count is 0."
    )
    installed_by: str = Field(description="Installer party ID; ALP-009.")

    @model_validator(mode="after")
    def _punch_consistency(self):
        if self.punch_list_count == 0:
            if self.punch_summary is not None:
                raise ValueError("punch_summary must be null when punch_list_count is 0")
        else:
            if not (self.punch_summary or "").strip():
                raise ValueError("punch_summary must be non-empty when punch_list_count is greater than 0")
        if self.status == "COMPLETE" and self.punch_list_count != 0:
            raise ValueError("COMPLETE requires punch_list_count 0")
        if self.status == "COMPLETE_WITH_PUNCH" and self.punch_list_count == 0:
            raise ValueError("COMPLETE_WITH_PUNCH requires at least one punch item")
        return self


class Acceptance(BaseModel):
    """GC project acceptance decision for a specific current completion version."""

    acceptance_id: str = Field(description="GC acceptance business ID, for example ACC-2026-0041.")
    version: int = Field(ge=1, description="Positive acceptance version; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Immediately preceding acceptance version; null for version 1."
    )
    status: Literal["ACCEPTED", "ACCEPTED_WITH_PUNCH", "REJECTED"] = Field(
        description="ACCEPTED, ACCEPTED_WITH_PUNCH or REJECTED."
    )
    completion_id: str = Field(description="Imported Alpine completion ID cited by the decision.")
    completion_version: int = Field(ge=1, description="Alpine completion version cited by the decision.")
    opportunity_id: str = Field(description="Opportunity ID, derived from the project reference.")
    accepted_at: str = Field(description="Timezone-aware instant of the acceptance decision.")
    retention_release_due: str = Field(description="America/Denver retention release date, on or after the acceptance date.")
    comments: Optional[str] = Field(default=None, description="Acceptance notes; null when none. REJECTED requires a reason.")


class WarrantyClaim(BaseModel):
    """GC-authored post-acceptance condition report exported to CedarWorks Millwork."""

    claim_id: str = Field(description="GC warranty-claim business ID, for example WC-2026-0009.")
    version: int = Field(ge=1, description="Positive claim version; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Immediately preceding claim version; null for version 1."
    )
    status: Literal["OPEN", "WITHDRAWN", "CLOSED"] = Field(description="OPEN, WITHDRAWN or CLOSED; the last two are terminal.")
    order_id: str = Field(description="GC project-file order reference such as SO-2026-0028; not validated against imports.")
    opportunity_id: str = Field(description="Opportunity ID, derived from the project reference.")
    reported_at: str = Field(description="Timezone-aware instant the condition was reported.")
    issue_description: str = Field(description="Description of the reported condition.")
    affected_area: str = Field(description="Project area affected by the condition.")
    severity: Literal["LOW", "MEDIUM", "HIGH", "SAFETY"] = Field(description="LOW, MEDIUM, HIGH or SAFETY.")
    requested_response_date: str = Field(description="America/Denver requested response date, on or after the report date.")
    supporting_acceptance_id: str = Field(description="Local eligibility link: acceptance ID owning the warranty window.")
    supporting_acceptance_version: int = Field(ge=1, description="Local eligibility link: acceptance version owning the window.")


class HighwoodBuildersState(BaseModel):
    """Complete Highwood Builders GC desk state for the Glacier Ridge Lodge renovation."""

    current_time: str = Field(
        default="2026-04-06T15:00:00+00:00", description="Current instant of this member's clock, ISO 8601."
    )
    project: ProjectReference = Field(
        default_factory=ProjectReference, description="Read-only shared project, account and party context."
    )
    quotes: Dict[str, QuoteReceipt] = Field(
        default_factory=dict, description="Imported quote versions keyed by '<quote_id>#<version>'."
    )
    purchase_orders: Dict[str, PurchaseOrder] = Field(
        default_factory=dict, description="Issued and cancelled purchase-order versions keyed by '<id>#<version>'."
    )
    completions: Dict[str, InstallationCompletion] = Field(
        default_factory=dict, description="Imported installation completion versions keyed by '<id>#<version>'."
    )
    acceptances: Dict[str, Acceptance] = Field(
        default_factory=dict, description="GC acceptance versions keyed by '<acceptance_id>#<version>'."
    )
    warranty_claims: Dict[str, WarrantyClaim] = Field(
        default_factory=dict, description="Warranty-claim versions keyed by '<claim_id>#<version>'."
    )
    purchase_order_seq: int = Field(default=0, ge=0, description="Last numeric suffix issued for a purchase-order ID.")
    acceptance_seq: int = Field(default=0, ge=0, description="Last numeric suffix issued for an acceptance ID.")
    warranty_claim_seq: int = Field(default=0, ge=0, description="Last numeric suffix issued for a warranty-claim ID.")


DATABASE_SCHEMA = [
    ProjectReference,
    QuoteReceipt,
    PurchaseOrder,
    InstallationCompletion,
    Acceptance,
    WarrantyClaim,
    HighwoodBuildersState,
]


# --------------------------------------------------------------------------------------
# Authoring policy
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/quotes",
        "/purchase_orders",
        "/completions",
        "/acceptances",
        "/warranty_claims",
    ],
    "advance": [
        "/quotes",
        "/completions",
    ],
    "protected": [
        "/project",
        "/quotes/*/quote_id",
        "/quotes/*/version",
        "/purchase_orders/*/purchase_order_id",
        "/purchase_orders/*/version",
        "/completions/*/completion_id",
        "/completions/*/version",
        "/acceptances/*/acceptance_id",
        "/acceptances/*/version",
        "/warranty_claims/*/claim_id",
        "/warranty_claims/*/version",
    ],
    "collections": {},
}


def _rows_of(state: dict, name: str) -> dict:
    value = state.get(name)
    return value if isinstance(value, dict) else {}


def _previous_version(rows: dict, id_field: str, business_id, version) -> Optional[dict]:
    if not isinstance(version, int) or version <= 1:
        return None
    for row in rows.values():
        if isinstance(row, dict) and row.get(id_field) == business_id and row.get("version") == version - 1:
            return row
    return None


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain links and copied values for Seed/Advance edits. Never mutates inputs."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise ValueError("authoring validation requires before and after state dictionaries")

    project = after.get("project") or {}
    opportunity_id = project.get("opportunity_id")
    account_id = project.get("account_id")
    currency = project.get("currency")
    installer = project.get("installer_party_id")

    collections = ("quotes", "purchase_orders", "completions", "acceptances", "warranty_claims")
    for name in collections:
        old = _rows_of(before, name)
        new = _rows_of(after, name)
        for key, row in old.items():
            if key not in new:
                raise ValueError(f"{name}[{key}] was removed; committed records must stay readable")
            if new[key] != row:
                raise ValueError(
                    f"{name}[{key}] was edited in place; issue a new version of the same business ID instead"
                )

    for key, row in _rows_of(after, "quotes").items():
        if _rows_of(before, "quotes").get(key) == row:
            continue
        quote_id = row.get("quote_id")
        version = row.get("version")
        if key != f"{quote_id}#{version}":
            raise ValueError(f"quotes[{key}] must be keyed by '<quote_id>#<version>'")
        if version == 1:
            if row.get("predecessor_version") is not None:
                raise ValueError(
                    f"quote {quote_id} version 1 must have predecessor_version null, got "
                    f"{row.get('predecessor_version')}"
                )
        elif row.get("predecessor_version") != version - 1:
            raise ValueError(
                f"quote {quote_id} version {version} must have predecessor_version {version - 1}, got "
                f"{row.get('predecessor_version')}"
            )
        if row.get("opportunity_id") != opportunity_id:
            raise ValueError(f"quote {quote_id} cites opportunity {row.get('opportunity_id')}, expected {opportunity_id}")
        if row.get("account_id") != account_id:
            raise ValueError(f"quote {quote_id} cites account {row.get('account_id')}, expected {account_id}")
        if row.get("currency") != currency:
            raise ValueError(f"quote {quote_id} currency {row.get('currency')} must be {currency}")

    quotes = _rows_of(after, "quotes")
    for key, row in _rows_of(after, "purchase_orders").items():
        if _rows_of(before, "purchase_orders").get(key) == row:
            continue
        po_id = row.get("purchase_order_id")
        version = row.get("version")
        if key != f"{po_id}#{version}":
            raise ValueError(f"purchase_orders[{key}] must be keyed by '<purchase_order_id>#<version>'")
        previous = _previous_version(_rows_of(after, "purchase_orders"), "purchase_order_id", po_id, version)
        if version == 1:
            if row.get("predecessor_version") is not None:
                raise ValueError(
                    f"purchase order {po_id} version 1 must have predecessor_version null, got "
                    f"{row.get('predecessor_version')}"
                )
            if row.get("status") != "ISSUED":
                raise ValueError(f"purchase order {po_id} version 1 must be ISSUED, got {row.get('status')}")
        elif row.get("predecessor_version") != version - 1:
            raise ValueError(
                f"purchase order {po_id} version {version} must have predecessor_version {version - 1}, got "
                f"{row.get('predecessor_version')}"
            )
        if previous is not None and previous.get("status") == "CANCELLED":
            raise ValueError(
                f"purchase order {po_id} version {version} follows CANCELLED version {previous.get('version')}; "
                "CANCELLED is terminal"
            )
        cited_key = f"{row.get('quote_id')}#{row.get('quote_version')}"
        quote = quotes.get(cited_key)
        if quote is None:
            raise ValueError(
                f"purchase order {po_id} version {version} cites quote {cited_key}, which is not in state"
            )
        for copied in ("total_amount", "currency", "account_id", "opportunity_id"):
            if row.get(copied) != quote.get(copied):
                raise ValueError(
                    f"purchase order {po_id} version {version} field {copied} is {row.get(copied)!r} but cited quote "
                    f"{cited_key} has {quote.get(copied)!r}"
                )
        deposit = _safe_decimal(row.get("deposit_due"), f"purchase order {po_id} version {version} deposit_due")
        total = _safe_decimal(quote.get("total_amount"), f"cited quote {cited_key} total_amount")
        if deposit < 0 or deposit > total:
            raise ValueError(
                f"purchase order {po_id} version {version} deposit_due {deposit} must be between 0 and {total}"
            )

    completions = _rows_of(after, "completions")
    for key, row in completions.items():
        if _rows_of(before, "completions").get(key) == row:
            continue
        completion_id = row.get("completion_id")
        version = row.get("version")
        if key != f"{completion_id}#{version}":
            raise ValueError(f"completions[{key}] must be keyed by '<completion_id>#<version>'")
        if version == 1:
            if row.get("predecessor_version") is not None:
                raise ValueError(
                    f"completion {completion_id} version 1 must have predecessor_version null, got "
                    f"{row.get('predecessor_version')}"
                )
        elif row.get("predecessor_version") != version - 1:
            raise ValueError(
                f"completion {completion_id} version {version} must have predecessor_version {version - 1}, got "
                f"{row.get('predecessor_version')}"
            )
        if row.get("installed_by") != installer:
            raise ValueError(
                f"completion {completion_id} installed_by {row.get('installed_by')!r} must be {installer!r}"
            )
        count = row.get("punch_list_count")
        summary = row.get("punch_summary")
        if count == 0 and summary is not None:
            raise ValueError(f"completion {completion_id} must have null punch_summary when punch_list_count is 0")
        if isinstance(count, int) and count > 0 and not (summary or "").strip():
            raise ValueError(
                f"completion {completion_id} needs a non-empty punch_summary when punch_list_count > 0"
            )

    acceptances = _rows_of(after, "acceptances")
    acceptance_ids = {row.get("acceptance_id") for row in acceptances.values() if isinstance(row, dict)}
    if len(acceptance_ids) > 1:
        raise ValueError(
            "only one acceptance chain is allowed for the project; found " + ", ".join(sorted(str(i) for i in acceptance_ids))
        )
    for key, row in acceptances.items():
        if _rows_of(before, "acceptances").get(key) == row:
            continue
        acceptance_id = row.get("acceptance_id")
        version = row.get("version")
        if key != f"{acceptance_id}#{version}":
            raise ValueError(f"acceptances[{key}] must be keyed by '<acceptance_id>#<version>'")
        if version == 1:
            if row.get("predecessor_version") is not None:
                raise ValueError(
                    f"acceptance {acceptance_id} version 1 must have predecessor_version null, got "
                    f"{row.get('predecessor_version')}"
                )
        elif row.get("predecessor_version") != version - 1:
            raise ValueError(
                f"acceptance {acceptance_id} version {version} must have predecessor_version {version - 1}, got "
                f"{row.get('predecessor_version')}"
            )
        cited_key = f"{row.get('completion_id')}#{row.get('completion_version')}"
        completion = completions.get(cited_key)
        if completion is None:
            raise ValueError(
                f"acceptance {acceptance_id} version {version} cites completion {cited_key}, which is not in state"
            )
        status = row.get("status")
        if status == "ACCEPTED" and completion.get("status") != "COMPLETE":
            raise ValueError(
                f"acceptance {acceptance_id} version {version} is ACCEPTED but completion {cited_key} is "
                f"{completion.get('status')}; only COMPLETE can be accepted outright"
            )
        if status == "ACCEPTED_WITH_PUNCH" and completion.get("status") != "COMPLETE_WITH_PUNCH":
            raise ValueError(
                f"acceptance {acceptance_id} version {version} is ACCEPTED_WITH_PUNCH but completion {cited_key} is "
                f"{completion.get('status')}; COMPLETE_WITH_PUNCH is required"
            )
        if status == "REJECTED" and not (row.get("comments") or "").strip():
            raise ValueError(f"acceptance {acceptance_id} version {version} is REJECTED and requires non-empty comments")
        if row.get("opportunity_id") != opportunity_id:
            raise ValueError(
                f"acceptance {acceptance_id} cites opportunity {row.get('opportunity_id')}, expected {opportunity_id}"
            )

    for key, row in _rows_of(after, "warranty_claims").items():
        if _rows_of(before, "warranty_claims").get(key) == row:
            continue
        claim_id = row.get("claim_id")
        version = row.get("version")
        if key != f"{claim_id}#{version}":
            raise ValueError(f"warranty_claims[{key}] must be keyed by '<claim_id>#<version>'")
        previous = _previous_version(_rows_of(after, "warranty_claims"), "claim_id", claim_id, version)
        if version == 1:
            if row.get("predecessor_version") is not None:
                raise ValueError(
                    f"warranty claim {claim_id} version 1 must have predecessor_version null, got "
                    f"{row.get('predecessor_version')}"
                )
            if row.get("status") != "OPEN":
                raise ValueError(f"warranty claim {claim_id} version 1 must be OPEN, got {row.get('status')}")
        elif row.get("predecessor_version") != version - 1:
            raise ValueError(
                f"warranty claim {claim_id} version {version} must have predecessor_version {version - 1}, got "
                f"{row.get('predecessor_version')}"
            )
        if previous is not None and previous.get("status") in ("WITHDRAWN", "CLOSED"):
            raise ValueError(
                f"warranty claim {claim_id} version {version} follows terminal {previous.get('status')} version "
                f"{previous.get('version')}; a later defect needs a new claim_id"
            )
        supporting_key = f"{row.get('supporting_acceptance_id')}#{row.get('supporting_acceptance_version')}"
        if supporting_key not in acceptances:
            raise ValueError(
                f"warranty claim {claim_id} version {version} references supporting acceptance {supporting_key}, "
                "which is not in state"
            )
        if row.get("opportunity_id") != opportunity_id:
            raise ValueError(
                f"warranty claim {claim_id} cites opportunity {row.get('opportunity_id')}, expected {opportunity_id}"
            )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class HighwoodBuilders:
    """Highwood Builders GC procurement and closeout desk for the Glacier Ridge Lodge renovation."""

    def __init__(self, config: dict):
        self.config = HighwoodBuildersState(**config)

    # ------------------------------ internal helpers ------------------------------

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _project(self) -> ProjectReference:
        return self.config.project

    @staticmethod
    def _quote_wire(record: QuoteReceipt) -> dict:
        return {key: getattr(record, key) for key in QUOTE_WIRE_KEYS}

    @staticmethod
    def _po_wire(record: PurchaseOrder) -> dict:
        return {key: getattr(record, key) for key in PO_WIRE_KEYS}

    @staticmethod
    def _completion_wire(record: InstallationCompletion) -> dict:
        return {key: getattr(record, key) for key in COMPLETION_WIRE_KEYS}

    @staticmethod
    def _acceptance_wire(record: Acceptance) -> dict:
        return {key: getattr(record, key) for key in ACCEPTANCE_WIRE_KEYS}

    @staticmethod
    def _claim_wire(record: WarrantyClaim) -> dict:
        return {key: getattr(record, key) for key in CLAIM_WIRE_KEYS}

    def _quote_versions(self, quote_id: str) -> List[QuoteReceipt]:
        rows = [r for r in self.config.quotes.values() if r.quote_id == quote_id]
        return sorted(rows, key=lambda r: r.version)

    def _quote_row(self, quote_id: str, version: int) -> Optional[QuoteReceipt]:
        return self.config.quotes.get(f"{quote_id}#{version}")

    def _current_quote(self, quote_id: str) -> Optional[QuoteReceipt]:
        rows = self._quote_versions(quote_id)
        return rows[-1] if rows else None

    def _po_versions(self, purchase_order_id: str) -> List[PurchaseOrder]:
        rows = [r for r in self.config.purchase_orders.values() if r.purchase_order_id == purchase_order_id]
        return sorted(rows, key=lambda r: r.version)

    def _current_purchase_orders(self) -> List[PurchaseOrder]:
        ids = sorted({r.purchase_order_id for r in self.config.purchase_orders.values()})
        current: List[PurchaseOrder] = []
        for po_id in ids:
            rows = self._po_versions(po_id)
            if rows:
                current.append(rows[-1])
        return current

    def _completion_versions(self, completion_id: str) -> List[InstallationCompletion]:
        rows = [r for r in self.config.completions.values() if r.completion_id == completion_id]
        return sorted(rows, key=lambda r: r.version)

    def _current_completion(self, completion_id: str) -> Optional[InstallationCompletion]:
        rows = self._completion_versions(completion_id)
        return rows[-1] if rows else None

    def _acceptance_ids(self) -> List[str]:
        return sorted({r.acceptance_id for r in self.config.acceptances.values()})

    def _acceptance_versions(self, acceptance_id: str) -> List[Acceptance]:
        rows = [r for r in self.config.acceptances.values() if r.acceptance_id == acceptance_id]
        return sorted(rows, key=lambda r: r.version)

    def _current_acceptance(self) -> Optional[Acceptance]:
        ids = self._acceptance_ids()
        if not ids:
            return None
        rows = self._acceptance_versions(ids[0])
        return rows[-1] if rows else None

    def _acceptance_is_stale(self, record: Acceptance) -> bool:
        current = self._current_completion(record.completion_id)
        if current is None:
            return True
        return current.version != record.completion_version

    def _claim_versions(self, claim_id: str) -> List[WarrantyClaim]:
        rows = [r for r in self.config.warranty_claims.values() if r.claim_id == claim_id]
        return sorted(rows, key=lambda r: r.version)

    def _next_po_id(self):
        seq = self.config.purchase_order_seq
        taken = {r.purchase_order_id for r in self.config.purchase_orders.values()}
        seq += 1
        while f"PO-2026-{seq:04d}" in taken:
            seq += 1
        return f"PO-2026-{seq:04d}", seq

    def _next_acceptance_id(self):
        seq = self.config.acceptance_seq
        taken = {r.acceptance_id for r in self.config.acceptances.values()}
        seq += 1
        while f"ACC-2026-{seq:04d}" in taken:
            seq += 1
        return f"ACC-2026-{seq:04d}", seq

    def _next_claim_id(self):
        seq = self.config.warranty_claim_seq
        taken = {r.claim_id for r in self.config.warranty_claims.values()}
        seq += 1
        while f"WC-2026-{seq:04d}" in taken:
            seq += 1
        return f"WC-2026-{seq:04d}", seq

    def _warranty_window(self, acceptance: Acceptance):
        accepted_at = _parse_instant(acceptance.accepted_at, "accepted_at")
        start_date = _denver_date(accepted_at)
        end_date = _add_months(start_date, self.config.project.warranty_term_months)
        return accepted_at, start_date, end_date

    # ------------------------------ read tools ------------------------------

    @tool
    def get_project_reference(self) -> dict:
        """Return the read-only project, account and party context used by every workflow.

        Returns:
            The single project reference: account and opportunity IDs and names, site address,
            GC, manufacturer and installer party IDs, bid due date, currency, time zone and the
            modeled warranty term in months.
        """
        project = self.config.project
        return {
            "account_id": project.account_id,
            "account_name": project.account_name,
            "opportunity_id": project.opportunity_id,
            "project_name": project.project_name,
            "site_address": project.site_address,
            "gc_party_id": project.gc_party_id,
            "manufacturer_party_id": project.manufacturer_party_id,
            "installer_party_id": project.installer_party_id,
            "bid_due_date": project.bid_due_date,
            "currency": project.currency,
            "timezone": project.timezone,
            "warranty_term_months": project.warranty_term_months,
        }

    @tool
    def list_quote_versions(self, quote_id: Optional[str] = None) -> dict:
        """List received CedarWorks quote versions with exact wire values and currentness.

        Args:
            quote_id: Optional quote business ID; omit to return every received quote version.

        Returns:
            {"versions": [...]} sorted by quote_id then version; each entry carries the verbatim
            12-key quote wire as "record", plus local received_at, on_time and is_current, which is
            true only for the highest version of that quote ID. Empty when nothing matches.
        """
        try:
            if quote_id is not None:
                quote_id = _require_str(quote_id, "quote_id")
            rows = list(self.config.quotes.values())
            if quote_id is not None:
                rows = [r for r in rows if r.quote_id == quote_id]
            rows.sort(key=lambda r: (r.quote_id, r.version))
            highest: Dict[str, int] = {}
            for record in rows:
                highest[record.quote_id] = max(highest.get(record.quote_id, 0), record.version)
            return {
                "versions": [
                    {
                        "record": self._quote_wire(record),
                        "received_at": record.received_at,
                        "on_time": record.on_time,
                        "is_current": record.version == highest[record.quote_id],
                    }
                    for record in rows
                ]
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_purchase_order_versions(self, purchase_order_id: Optional[str] = None) -> dict:
        """List Highwood Builders purchase-order versions with exact wire values and currentness.

        Args:
            purchase_order_id: Optional purchase-order business ID; omit to return every version.

        Returns:
            {"versions": [...]} sorted by purchase_order_id then version; each entry carries the
            verbatim 13-key purchase-order wire as "record" plus is_current, true only for the highest
            version of that ID. CANCELLED terminal versions remain readable.
        """
        try:
            if purchase_order_id is not None:
                purchase_order_id = _require_str(purchase_order_id, "purchase_order_id")
            rows = list(self.config.purchase_orders.values())
            if purchase_order_id is not None:
                rows = [r for r in rows if r.purchase_order_id == purchase_order_id]
            rows.sort(key=lambda r: (r.purchase_order_id, r.version))
            highest: Dict[str, int] = {}
            for record in rows:
                highest[record.purchase_order_id] = max(highest.get(record.purchase_order_id, 0), record.version)
            return {
                "versions": [
                    {
                        "record": self._po_wire(record),
                        "is_current": record.version == highest[record.purchase_order_id],
                    }
                    for record in rows
                ]
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_installation_completion_versions(self, completion_id: Optional[str] = None) -> dict:
        """List Alpine Installation completion versions with exact wire values and punch evidence.

        Args:
            completion_id: Optional completion business ID; omit to return every imported version.

        Returns:
            {"versions": [...]} sorted by completion_id then version; each entry carries the verbatim
            10-key completion wire as "record" plus is_current, true only for the highest version of
            that ID. Older and INCOMPLETE versions remain readable.
        """
        try:
            if completion_id is not None:
                completion_id = _require_str(completion_id, "completion_id")
            rows = list(self.config.completions.values())
            if completion_id is not None:
                rows = [r for r in rows if r.completion_id == completion_id]
            rows.sort(key=lambda r: (r.completion_id, r.version))
            highest: Dict[str, int] = {}
            for record in rows:
                highest[record.completion_id] = max(highest.get(record.completion_id, 0), record.version)
            return {
                "versions": [
                    {
                        "record": self._completion_wire(record),
                        "is_current": record.version == highest[record.completion_id],
                    }
                    for record in rows
                ]
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_acceptance_versions(self, acceptance_id: Optional[str] = None) -> dict:
        """List acceptance versions with exact wire values, currentness and staleness.

        Args:
            acceptance_id: Optional acceptance business ID; omit to return every version.

        Returns:
            {"versions": [...]} sorted by acceptance_id then version; each entry carries the verbatim
            10-key acceptance wire as "record", is_current (highest version of that ID) and is_stale
            (cited completion version is no longer the current completion version).
        """
        try:
            if acceptance_id is not None:
                acceptance_id = _require_str(acceptance_id, "acceptance_id")
            rows = list(self.config.acceptances.values())
            if acceptance_id is not None:
                rows = [r for r in rows if r.acceptance_id == acceptance_id]
            rows.sort(key=lambda r: (r.acceptance_id, r.version))
            highest: Dict[str, int] = {}
            for record in rows:
                highest[record.acceptance_id] = max(highest.get(record.acceptance_id, 0), record.version)
            return {
                "versions": [
                    {
                        "record": self._acceptance_wire(record),
                        "is_current": record.version == highest[record.acceptance_id],
                        "is_stale": self._acceptance_is_stale(record),
                    }
                    for record in rows
                ]
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_warranty_claim_versions(self, claim_id: Optional[str] = None) -> dict:
        """List warranty-claim versions with exact wire values and their supporting acceptance link.

        Args:
            claim_id: Optional claim business ID; omit to return every claim version.

        Returns:
            {"versions": [...]} sorted by claim_id then version; each entry carries the verbatim
            11-key claim wire as "record", is_current (highest version of that ID) and the local
            supporting_acceptance_id / supporting_acceptance_version that fixed its warranty window.
        """
        try:
            if claim_id is not None:
                claim_id = _require_str(claim_id, "claim_id")
            rows = list(self.config.warranty_claims.values())
            if claim_id is not None:
                rows = [r for r in rows if r.claim_id == claim_id]
            rows.sort(key=lambda r: (r.claim_id, r.version))
            highest: Dict[str, int] = {}
            for record in rows:
                highest[record.claim_id] = max(highest.get(record.claim_id, 0), record.version)
            return {
                "versions": [
                    {
                        "record": self._claim_wire(record),
                        "is_current": record.version == highest[record.claim_id],
                        "supporting_acceptance_id": record.supporting_acceptance_id,
                        "supporting_acceptance_version": record.supporting_acceptance_version,
                    }
                    for record in rows
                ]
            }
        except _Refusal as exc:
            return exc.envelope()

    # ------------------------------ import tools ------------------------------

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
        valid_until: Annotated[str, Field(json_schema_extra={"format": "date"})],
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        scope_summary: str,
    ) -> dict:
        """Import a CedarWorks Millwork quote version as the GC bid receipt.

        The quote must reference this project and account, carry USD, be issued no later than the
        current time, and stay valid through at least its issue date. Receipt time and the on-time
        flag against the 2026-04-17 bid due date are recorded locally; a late quote is stored, not
        refused. An exact duplicate or a same-version value change is refused without writing.

        Args:
            quote_id: CedarWorks quote business ID, for example Q-2026-0031.
            version: Positive quote version; the highest version per quote ID is current.
            predecessor_version: Immediately preceding version, or null for version 1.
            status: ISSUED, SUPERSEDED or WITHDRAWN.
            opportunity_id: Must be OPP-2026-0017 for this project.
            account_id: Must be CW-0142 for this project.
            project_name: Project display name carried on the quote wire.
            total_amount: Quote total in USD with at most two decimal places.
            currency: Must be USD.
            valid_until: America/Denver date the offer stays valid through, inclusive.
            issued_at: Timezone-aware instant the quote was issued, not after the current time.
            scope_summary: Quoted millwork scope summary.

        Returns:
            {"record": verbatim 12-key quote wire, "received_at": local receipt instant,
            "on_time": bid-due-date flag}. Refusals are DUPLICATE_IMPORT or CONFLICTING_VERSION
            and write nothing.
        """
        try:
            quote_id = _require_str(quote_id, "quote_id")
            version = _require_int(version, "version", minimum=1)
            if predecessor_version is not None:
                predecessor_version = _require_int(predecessor_version, "predecessor_version", minimum=1)
            if version == 1 and predecessor_version is not None:
                raise _Refusal(
                    "INVALID_PREDECESSOR",
                    f"Quote {quote_id} version 1 must have predecessor_version null.",
                    "predecessor_version",
                )
            if version != 1 and predecessor_version != version - 1:
                raise _Refusal(
                    "INVALID_PREDECESSOR",
                    f"Quote {quote_id} version {version} must have predecessor_version {version - 1}.",
                    "predecessor_version",
                )
            status = _require_enum(status, "status", QUOTE_STATUSES)
            opportunity_id = _require_str(opportunity_id, "opportunity_id")
            account_id = _require_str(account_id, "account_id")
            project_name = _require_str(project_name, "project_name")
            amount = _money(total_amount, "total_amount", minimum=Decimal("0"))
            currency = _require_str(currency, "currency")
            valid_until_date = _parse_date(valid_until, "valid_until")
            issued = _parse_instant(issued_at, "issued_at")
            scope_summary = _require_str(scope_summary, "scope_summary")

            project = self._project()
            if opportunity_id != project.opportunity_id:
                raise _Refusal(
                    "WRONG_OPPORTUNITY",
                    f"Quote {quote_id} cites opportunity {opportunity_id}; this desk only handles "
                    f"{project.opportunity_id}.",
                    "opportunity_id",
                )
            if account_id != project.account_id:
                raise _Refusal(
                    "WRONG_ACCOUNT",
                    f"Quote {quote_id} cites account {account_id}; this project's account is {project.account_id}.",
                    "account_id",
                )
            if currency != project.currency:
                raise _Refusal(
                    "INVALID_CURRENCY",
                    f"Quote {quote_id} currency must be {project.currency}.",
                    "currency",
                )
            if issued > self._now():
                raise _Refusal(
                    "ISSUED_IN_FUTURE",
                    f"issued_at {issued_at} is later than the current time {self.config.current_time}.",
                    "issued_at",
                )
            if valid_until_date < _denver_date(issued):
                raise _Refusal(
                    "INVALID_VALIDITY",
                    f"valid_until {valid_until} is before the quote issue date {_denver_date(issued).isoformat()}.",
                    "valid_until",
                )

            received_at = self.config.current_time
            on_time = _denver_date(_parse_instant(received_at, "received_at")) <= _parse_date(
                project.bid_due_date, "bid_due_date"
            )
            candidate = {
                "quote_id": quote_id,
                "version": version,
                "predecessor_version": predecessor_version,
                "status": status,
                "opportunity_id": opportunity_id,
                "account_id": account_id,
                "project_name": project_name,
                "total_amount": float(amount),
                "currency": currency,
                "valid_until": valid_until,
                "issued_at": issued_at,
                "scope_summary": scope_summary,
            }

            key = f"{quote_id}#{version}"
            existing = self.config.quotes.get(key)
            if existing is not None:
                if _wire_equal(self._quote_wire(existing), candidate, {"issued_at"}):
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        f"Quote {quote_id} version {version} has already been imported.",
                        "quote_id",
                    )
                raise _Refusal(
                    "CONFLICTING_VERSION",
                    f"Quote {quote_id} version {version} was already imported with different values; "
                    "a correction must arrive as a higher version.",
                    "quote_id",
                )

            record = QuoteReceipt(**candidate, received_at=received_at, on_time=on_time)
            self.config.quotes = {**self.config.quotes, key: record}
            return {"record": self._quote_wire(record), "received_at": received_at, "on_time": on_time}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def import_installation_completion(
        self,
        completion_id: str,
        version: int,
        predecessor_version: Optional[int],
        status: Literal["COMPLETE", "COMPLETE_WITH_PUNCH", "INCOMPLETE"],
        work_order_id: str,
        work_order_version: int,
        completed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        punch_list_count: int,
        punch_summary: Optional[str],
        installed_by: str,
    ) -> dict:
        """Import Alpine Installation completion evidence for the GC acceptance decision.

        Punch data must be internally consistent: punch_summary is null exactly when
        punch_list_count is 0, COMPLETE requires zero punch items, COMPLETE_WITH_PUNCH requires at
        least one with a summary, and INCOMPLETE may carry either. Completion is never later than
        the current time and installed_by must be ALP-009. INCOMPLETE is a stored negative outcome.
        An exact duplicate or a same-version value change is refused without writing.

        Args:
            completion_id: Alpine completion business ID, for example IC-2026-0073.
            version: Positive completion version; the highest version per completion ID is current.
            predecessor_version: Immediately preceding version, or null for version 1.
            status: COMPLETE, COMPLETE_WITH_PUNCH or INCOMPLETE.
            work_order_id: Alpine installation work-order ID cited by the completion.
            work_order_version: Alpine installation work-order version cited by the completion.
            completed_at: Timezone-aware instant installation was completed, not after the current time.
            punch_list_count: Number of outstanding punch items, zero or greater.
            punch_summary: Punch summary text; must be null exactly when punch_list_count is 0.
            installed_by: Installer party ID; must be ALP-009.

        Returns:
            {"record": verbatim 10-key completion wire}. Refusals are DUPLICATE_IMPORT or
            CONFLICTING_VERSION and write nothing.
        """
        try:
            completion_id = _require_str(completion_id, "completion_id")
            version = _require_int(version, "version", minimum=1)
            if predecessor_version is not None:
                predecessor_version = _require_int(predecessor_version, "predecessor_version", minimum=1)
            if version == 1 and predecessor_version is not None:
                raise _Refusal(
                    "INVALID_PREDECESSOR",
                    f"Completion {completion_id} version 1 must have predecessor_version null.",
                    "predecessor_version",
                )
            if version != 1 and predecessor_version != version - 1:
                raise _Refusal(
                    "INVALID_PREDECESSOR",
                    f"Completion {completion_id} version {version} must have predecessor_version {version - 1}.",
                    "predecessor_version",
                )
            status = _require_enum(status, "status", COMPLETION_STATUSES)
            work_order_id = _require_str(work_order_id, "work_order_id")
            work_order_version = _require_int(work_order_version, "work_order_version", minimum=1)
            completed = _parse_instant(completed_at, "completed_at")
            count = _require_int(punch_list_count, "punch_list_count", minimum=0)
            if punch_summary is not None:
                punch_summary = _require_str(punch_summary, "punch_summary")
            installed_by = _require_str(installed_by, "installed_by")

            if count == 0 and punch_summary is not None:
                raise _Refusal(
                    "PUNCH_INCONSISTENT",
                    f"Completion {completion_id} must have punch_summary null when punch_list_count is 0.",
                    "punch_summary",
                )
            if count > 0 and punch_summary is None:
                raise _Refusal(
                    "PUNCH_INCONSISTENT",
                    f"Completion {completion_id} needs a punch_summary when punch_list_count is {count}.",
                    "punch_summary",
                )
            if status == "COMPLETE" and count != 0:
                raise _Refusal(
                    "PUNCH_INCONSISTENT",
                    f"Completion {completion_id} is COMPLETE and must have punch_list_count 0.",
                    "punch_list_count",
                )
            if status == "COMPLETE_WITH_PUNCH" and count == 0:
                raise _Refusal(
                    "PUNCH_INCONSISTENT",
                    f"Completion {completion_id} is COMPLETE_WITH_PUNCH and must list at least one punch item.",
                    "punch_list_count",
                )
            if installed_by != self._project().installer_party_id:
                raise _Refusal(
                    "INVALID_INSTALLER",
                    f"installed_by must be {self._project().installer_party_id}.",
                    "installed_by",
                )
            if completed > self._now():
                raise _Refusal(
                    "COMPLETED_IN_FUTURE",
                    f"completed_at {completed_at} is later than the current time {self.config.current_time}.",
                    "completed_at",
                )

            candidate = {
                "completion_id": completion_id,
                "version": version,
                "predecessor_version": predecessor_version,
                "status": status,
                "work_order_id": work_order_id,
                "work_order_version": work_order_version,
                "completed_at": completed_at,
                "punch_list_count": count,
                "punch_summary": punch_summary,
                "installed_by": installed_by,
            }

            key = f"{completion_id}#{version}"
            existing = self.config.completions.get(key)
            if existing is not None:
                if _wire_equal(self._completion_wire(existing), candidate, {"completed_at"}):
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        f"Installation completion {completion_id} version {version} has already been imported.",
                        "completion_id",
                    )
                raise _Refusal(
                    "CONFLICTING_VERSION",
                    f"Installation completion {completion_id} version {version} was already imported with "
                    "different values; a correction must arrive as a higher version.",
                    "completion_id",
                )

            record = InstallationCompletion(**candidate)
            self.config.completions = {**self.config.completions, key: record}
            return {"record": self._completion_wire(record)}
        except _Refusal as exc:
            return exc.envelope()

    # ------------------------------ purchase orders ------------------------------

    @tool
    def export_purchase_order(
        self,
        status: Literal["ISSUED", "CANCELLED"],
        quote_id: str,
        quote_version: int,
        deposit_due: float,
        requested_delivery_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        purchase_order_id: Optional[str] = None,
        issued_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """Issue, correct or cancel a versioned Highwood Builders purchase order.

        A new purchase order starts at ISSUED version 1 and must cite the current ISSUED, unexpired
        quote version; total_amount, currency, account_id and opportunity_id are copied from that
        quote, never caller-set. Only one non-CANCELLED purchase order may exist for this project.
        Later versions repeat the same business ID with the next version and the immediately
        preceding predecessor_version; CANCELLED repeats the predecessor terms, is terminal and is
        refused once the project acceptance is ACCEPTED or ACCEPTED_WITH_PUNCH. A version that
        changes nothing is refused NO_CHANGES.

        Args:
            status: ISSUED for a new or corrected order, CANCELLED to cancel an existing one.
            quote_id: CedarWorks quote ID the order relies on, for example Q-2026-0031.
            quote_version: Quote version relied on; must be current and ISSUED unless it repeats the
                predecessor's citation unchanged.
            deposit_due: Deposit in USD with two decimals, from 0 through the quote total inclusive.
            requested_delivery_date: America/Denver delivery date, not before the order issue date.
            purchase_order_id: Optional order ID. Omit to auto-generate a new ID; pass an existing ID
                to add the next version; pass a new ID to create that ID. CANCELLED needs an existing ID.
            issued_at: Optional timezone-aware issue instant. Defaults to the current time for a first
                version and to the predecessor issue instant for a later version.

        Returns:
            The exact 13-key purchase-order wire CedarWorks Millwork receives, including version,
            status, quote citation, copied totals, deposit_due, requested_delivery_date and issued_at.
        """
        try:
            status = _require_enum(status, "status", PO_STATUSES)
            quote_id = _require_str(quote_id, "quote_id")
            quote_version = _require_int(quote_version, "quote_version", minimum=1)
            deposit = _money(deposit_due, "deposit_due", minimum=Decimal("0"))
            delivery = _parse_date(requested_delivery_date, "requested_delivery_date")
            if purchase_order_id is not None:
                purchase_order_id = _require_str(purchase_order_id, "purchase_order_id")
            supplied_issued = None
            if issued_at is not None:
                supplied_issued = _parse_instant(issued_at, "issued_at")
            now = self._now()

            existing_rows = self._po_versions(purchase_order_id) if purchase_order_id else []
            current = existing_rows[-1] if existing_rows else None
            new_seq = None

            if current is None:
                target_id = purchase_order_id
                if target_id is None:
                    target_id, new_seq = self._next_po_id()
                if status != "ISSUED":
                    raise _Refusal(
                        "INVALID_STATUS",
                        f"Purchase order {target_id} is new and must start with status ISSUED; CANCELLED needs an "
                        "existing purchase order.",
                        "status",
                    )
                active = [po for po in self._current_purchase_orders() if po.status == "ISSUED"]
                if active:
                    raise _Refusal(
                        "ACTIVE_PO_EXISTS",
                        f"Purchase order {active[0].purchase_order_id} is already ISSUED for this project; correct, "
                        "cancel or version that order instead of opening a second one.",
                        "purchase_order_id",
                    )
                quote = self._current_quote(quote_id)
                if quote is None:
                    raise _Refusal(
                        "QUOTE_NOT_FOUND",
                        f"Quote {quote_id} has not been received; import it before issuing a purchase order.",
                        "quote_id",
                    )
                if quote.version != quote_version:
                    raise _Refusal(
                        "QUOTE_NOT_CURRENT",
                        f"Quote {quote_id} version {quote_version} is not current; version {quote.version} is current.",
                        "quote_version",
                    )
                if quote.status != "ISSUED":
                    raise _Refusal(
                        "QUOTE_NOT_CURRENT",
                        f"Quote {quote_id} version {quote.version} has status {quote.status}; only an ISSUED quote "
                        "supports a purchase order.",
                        "quote_id",
                    )
                effective_issued = supplied_issued if supplied_issued is not None else now
                quote_issued = _parse_instant(quote.issued_at, "issued_at")
                valid_until = _parse_date(quote.valid_until, "valid_until")
                if effective_issued < quote_issued:
                    raise _Refusal(
                        "ISSUED_BEFORE_QUOTE",
                        f"issued_at {effective_issued.isoformat()} is before the quote issue instant {quote.issued_at}.",
                        "issued_at",
                    )
                if effective_issued > now:
                    raise _Refusal(
                        "ISSUED_IN_FUTURE",
                        f"issued_at is later than the current time {self.config.current_time}.",
                        "issued_at",
                    )
                if _denver_date(effective_issued) > valid_until:
                    raise _Refusal(
                        "QUOTE_EXPIRED",
                        f"Quote {quote_id} version {quote.version} was valid only through {quote.valid_until}.",
                        "quote_version",
                    )
                total = _as_decimal(quote.total_amount)
                if deposit > total:
                    raise _Refusal(
                        "INVALID_DEPOSIT",
                        f"deposit_due {deposit} exceeds the quoted total {total}.",
                        "deposit_due",
                    )
                if delivery < _denver_date(effective_issued):
                    raise _Refusal(
                        "INVALID_DELIVERY_DATE",
                        f"requested_delivery_date {delivery.isoformat()} is before the order issue date "
                        f"{_denver_date(effective_issued).isoformat()}.",
                        "requested_delivery_date",
                    )
                record = PurchaseOrder(
                    purchase_order_id=target_id,
                    version=1,
                    predecessor_version=None,
                    status="ISSUED",
                    quote_id=quote.quote_id,
                    quote_version=quote.version,
                    opportunity_id=quote.opportunity_id,
                    account_id=quote.account_id,
                    total_amount=float(total),
                    currency=quote.currency,
                    deposit_due=float(deposit),
                    requested_delivery_date=requested_delivery_date,
                    issued_at=effective_issued.isoformat() if supplied_issued is not None else self.config.current_time,
                )
            else:
                target_id = current.purchase_order_id
                if current.status == "CANCELLED":
                    raise _Refusal(
                        "PO_CANCELLED",
                        f"Purchase order {target_id} version {current.version} is CANCELLED and cannot be versioned "
                        "again; open a new purchase order ID if more work is needed.",
                        "purchase_order_id",
                    )
                version = current.version + 1
                predecessor_quote = self._quote_row(current.quote_id, current.quote_version)
                same_quote = quote_id == current.quote_id and quote_version == current.quote_version

                if status == "CANCELLED":
                    acceptance = self._current_acceptance()
                    if acceptance is not None and acceptance.status in ("ACCEPTED", "ACCEPTED_WITH_PUNCH"):
                        raise _Refusal(
                            "PO_CANCEL_AFTER_ACCEPTANCE",
                            f"Acceptance {acceptance.acceptance_id} version {acceptance.version} already "
                            f"{acceptance.status} the work; a purchase order it supports cannot be cancelled.",
                            "purchase_order_id",
                        )
                    if not same_quote:
                        raise _Refusal(
                            "CANCEL_MISMATCH",
                            f"Cancellation of {target_id} must repeat quote {current.quote_id} version "
                            f"{current.quote_version}.",
                            "quote_id",
                        )
                    if deposit != _as_decimal(current.deposit_due):
                        raise _Refusal(
                            "CANCEL_MISMATCH",
                            f"Cancellation must repeat deposit_due {current.deposit_due}.",
                            "deposit_due",
                        )
                    if delivery != _parse_date(current.requested_delivery_date, "requested_delivery_date"):
                        raise _Refusal(
                            "CANCEL_MISMATCH",
                            f"Cancellation must repeat requested_delivery_date {current.requested_delivery_date}.",
                            "requested_delivery_date",
                        )
                    inherited_issued = _parse_instant(current.issued_at, "issued_at")
                    if supplied_issued is not None and supplied_issued != inherited_issued:
                        raise _Refusal(
                            "ISSUED_AT_MISMATCH",
                            f"Cancellation must keep the predecessor issue instant {current.issued_at}.",
                            "issued_at",
                        )
                    if predecessor_quote is None:
                        raise _Refusal(
                            "QUOTE_NOT_FOUND",
                            f"Quote {current.quote_id} version {current.quote_version} is no longer in state.",
                            "quote_id",
                        )
                    record = PurchaseOrder(
                        purchase_order_id=target_id,
                        version=version,
                        predecessor_version=current.version,
                        status="CANCELLED",
                        quote_id=current.quote_id,
                        quote_version=current.quote_version,
                        opportunity_id=predecessor_quote.opportunity_id,
                        account_id=predecessor_quote.account_id,
                        total_amount=predecessor_quote.total_amount,
                        currency=predecessor_quote.currency,
                        deposit_due=current.deposit_due,
                        requested_delivery_date=current.requested_delivery_date,
                        issued_at=current.issued_at,
                    )
                else:
                    quote = self._quote_row(quote_id, quote_version)
                    if quote is None:
                        raise _Refusal(
                            "QUOTE_NOT_FOUND",
                            f"Quote {quote_id} version {quote_version} has not been received.",
                            "quote_id",
                        )
                    quote_issued = _parse_instant(quote.issued_at, "issued_at")
                    valid_until = _parse_date(quote.valid_until, "valid_until")
                    if same_quote:
                        effective_issued = (
                            supplied_issued
                            if supplied_issued is not None
                            else _parse_instant(current.issued_at, "issued_at")
                        )
                        if supplied_issued is not None:
                            if effective_issued < quote_issued:
                                raise _Refusal(
                                    "ISSUED_BEFORE_QUOTE",
                                    f"issued_at is before the quote issue instant {quote.issued_at}.",
                                    "issued_at",
                                )
                            if _denver_date(effective_issued) > valid_until:
                                raise _Refusal(
                                    "QUOTE_EXPIRED",
                                    f"Quote {quote_id} version {quote_version} was valid only through "
                                    f"{quote.valid_until}.",
                                    "issued_at",
                                )
                    else:
                        current_quote = self._current_quote(quote_id)
                        if current_quote is None or current_quote.version != quote_version:
                            raise _Refusal(
                                "QUOTE_NOT_CURRENT",
                                f"Quote {quote_id} version {quote_version} is not the current version.",
                                "quote_version",
                            )
                        if quote.status != "ISSUED":
                            raise _Refusal(
                                "QUOTE_NOT_CURRENT",
                                f"Quote {quote_id} version {quote_version} has status {quote.status}; only an ISSUED "
                                "quote supports a purchase order.",
                                "quote_id",
                            )
                        effective_issued = supplied_issued if supplied_issued is not None else now
                        if effective_issued < quote_issued:
                            raise _Refusal(
                                "ISSUED_BEFORE_QUOTE",
                                f"issued_at is before the quote issue instant {quote.issued_at}.",
                                "issued_at",
                            )
                        if _denver_date(effective_issued) > valid_until:
                            raise _Refusal(
                                "QUOTE_EXPIRED",
                                f"Quote {quote_id} version {quote_version} was valid only through {quote.valid_until}.",
                                "quote_version",
                            )
                    if effective_issued > now:
                        raise _Refusal(
                            "ISSUED_IN_FUTURE",
                            f"issued_at is later than the current time {self.config.current_time}.",
                            "issued_at",
                        )
                    total = _as_decimal(quote.total_amount)
                    if deposit > total:
                        raise _Refusal(
                            "INVALID_DEPOSIT",
                            f"deposit_due {deposit} exceeds the quoted total {total}.",
                            "deposit_due",
                        )
                    if delivery < _denver_date(effective_issued):
                        raise _Refusal(
                            "INVALID_DELIVERY_DATE",
                            f"requested_delivery_date {delivery.isoformat()} is before the order issue date "
                            f"{_denver_date(effective_issued).isoformat()}.",
                            "requested_delivery_date",
                        )
                    if (
                        same_quote
                        and deposit == _as_decimal(current.deposit_due)
                        and delivery == _parse_date(current.requested_delivery_date, "requested_delivery_date")
                        and effective_issued == _parse_instant(current.issued_at, "issued_at")
                    ):
                        raise _Refusal(
                            "NO_CHANGES",
                            f"Purchase order {target_id} version {version} would repeat version {current.version}; "
                            "a new version must change a term.",
                            "status",
                        )
                    record = PurchaseOrder(
                        purchase_order_id=target_id,
                        version=version,
                        predecessor_version=current.version,
                        status="ISSUED",
                        quote_id=quote.quote_id,
                        quote_version=quote.version,
                        opportunity_id=quote.opportunity_id,
                        account_id=quote.account_id,
                        total_amount=float(total),
                        currency=quote.currency,
                        deposit_due=float(deposit),
                        requested_delivery_date=requested_delivery_date,
                        issued_at=(
                            effective_issued.isoformat()
                            if supplied_issued is not None
                            else current.issued_at
                        ),
                    )

            key = f"{record.purchase_order_id}#{record.version}"
            self.config.purchase_orders = {**self.config.purchase_orders, key: record}
            if new_seq is not None:
                self.config.purchase_order_seq = new_seq
            return self._po_wire(record)
        except _Refusal as exc:
            return exc.envelope()

    # ------------------------------ acceptance ------------------------------

    @tool
    def export_acceptance(
        self,
        status: Literal["ACCEPTED", "ACCEPTED_WITH_PUNCH", "REJECTED"],
        completion_id: str,
        completion_version: int,
        accepted_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        retention_release_due: Annotated[str, Field(json_schema_extra={"format": "date"})],
        comments: Optional[str],
        acceptance_id: Optional[str] = None,
    ) -> dict:
        """Issue or correct the GC project acceptance for the current installation completion.

        There is one acceptance chain for OPP-2026-0017. The cited completion version must be the
        current version of that completion, the project must hold a current ISSUED purchase order,
        accepted_at must fall between the completion instant and the current time, and
        retention_release_due must not precede the acceptance date. ACCEPTED needs a zero-punch
        COMPLETE completion, ACCEPTED_WITH_PUNCH needs COMPLETE_WITH_PUNCH, and REJECTED accepts any
        current completion but requires a reason in comments. The acceptance instant starts the
        modeled 12-month correction period.

        Args:
            status: ACCEPTED, ACCEPTED_WITH_PUNCH or REJECTED.
            completion_id: Imported Alpine completion ID, for example IC-2026-0073.
            completion_version: Completion version relied on; must be the current version.
            accepted_at: Timezone-aware acceptance instant, at or after completed_at and not after
                the current time.
            retention_release_due: America/Denver retention release date, on or after the acceptance date.
            comments: Acceptance notes, or null when none. REJECTED requires a non-empty reason.
            acceptance_id: Optional acceptance ID. Omit to auto-generate the first ID or to add a
                version to the existing chain; a new ID is only accepted while no chain exists.

        Returns:
            The exact 10-key acceptance wire CedarWorks Millwork receives, including version, status,
            the cited completion version, accepted_at, retention_release_due and comments.
        """
        try:
            status = _require_enum(status, "status", ACCEPTANCE_STATUSES)
            completion_id = _require_str(completion_id, "completion_id")
            completion_version = _require_int(completion_version, "completion_version", minimum=1)
            accepted = _parse_instant(accepted_at, "accepted_at")
            retention = _parse_date(retention_release_due, "retention_release_due")
            if comments is not None:
                comments = _require_str(comments, "comments")
            if acceptance_id is not None:
                acceptance_id = _require_str(acceptance_id, "acceptance_id")
            now = self._now()

            chain_ids = self._acceptance_ids()
            new_seq = None
            if acceptance_id is not None and acceptance_id in chain_ids:
                if len(chain_ids) > 1:
                    raise _Refusal(
                        "SINGLE_ACCEPTANCE_CHAIN",
                        "This project allows one acceptance chain; found "
                        + ", ".join(chain_ids)
                        + ".",
                        "acceptance_id",
                    )
                target_id = acceptance_id
            elif acceptance_id is not None:
                if chain_ids:
                    raise _Refusal(
                        "SINGLE_ACCEPTANCE_CHAIN",
                        f"Acceptance {chain_ids[0]} already exists for this project; a new version must reuse that "
                        "acceptance_id.",
                        "acceptance_id",
                    )
                target_id = acceptance_id
            elif chain_ids:
                if len(chain_ids) > 1:
                    raise _Refusal(
                        "SINGLE_ACCEPTANCE_CHAIN",
                        "This project allows one acceptance chain; found " + ", ".join(chain_ids) + ".",
                        "acceptance_id",
                    )
                target_id = chain_ids[0]
            else:
                target_id, new_seq = self._next_acceptance_id()

            versions = self._acceptance_versions(target_id)
            current = versions[-1] if versions else None

            completion_rows = self._completion_versions(completion_id)
            if not completion_rows:
                raise _Refusal(
                    "COMPLETION_NOT_FOUND",
                    f"Installation completion {completion_id} has not been imported.",
                    "completion_id",
                )
            completion = completion_rows[-1]
            if completion.version != completion_version:
                raise _Refusal(
                    "COMPLETION_NOT_CURRENT",
                    f"Completion {completion_id} version {completion_version} is not current; version "
                    f"{completion.version} is current.",
                    "completion_version",
                )

            current_pos = [po for po in self._current_purchase_orders() if po.status == "ISSUED"]
            if not current_pos:
                if self.config.purchase_orders:
                    raise _Refusal(
                        "PO_CANCELLED",
                        "Every purchase order for this project is cancelled, so millwork cannot be accepted.",
                        "completion_id",
                    )
                raise _Refusal(
                    "NO_CURRENT_PO",
                    "No issued CedarWorks purchase order exists for this project.",
                    "completion_id",
                )

            completed = _parse_instant(completion.completed_at, "completed_at")
            if accepted < completed:
                raise _Refusal(
                    "ACCEPTED_BEFORE_COMPLETION",
                    f"accepted_at {accepted_at} is before the completion instant {completion.completed_at}.",
                    "accepted_at",
                )
            if accepted > now:
                raise _Refusal(
                    "ACCEPTED_IN_FUTURE",
                    f"accepted_at {accepted_at} is later than the current time {self.config.current_time}.",
                    "accepted_at",
                )
            if retention < _denver_date(accepted):
                raise _Refusal(
                    "INVALID_RETENTION_DATE",
                    f"retention_release_due {retention_release_due} is before the acceptance date "
                    f"{_denver_date(accepted).isoformat()}.",
                    "retention_release_due",
                )
            if status == "ACCEPTED" and completion.status != "COMPLETE":
                raise _Refusal(
                    "COMPLETION_STATUS_MISMATCH",
                    f"Completion {completion_id} version {completion.version} is {completion.status}; only a "
                    "COMPLETE completion can be accepted outright. Use ACCEPTED_WITH_PUNCH or REJECTED.",
                    "status",
                )
            if status == "ACCEPTED_WITH_PUNCH" and completion.status != "COMPLETE_WITH_PUNCH":
                raise _Refusal(
                    "COMPLETION_STATUS_MISMATCH",
                    f"Completion {completion_id} version {completion.version} is {completion.status}; "
                    "ACCEPTED_WITH_PUNCH requires COMPLETE_WITH_PUNCH.",
                    "status",
                )
            if status == "REJECTED" and not (comments or "").strip():
                raise _Refusal(
                    "REJECTION_REASON_REQUIRED",
                    "A REJECTED acceptance must carry the reason in comments.",
                    "comments",
                )

            version = 1 if current is None else current.version + 1
            predecessor = None if current is None else current.version
            if current is not None:
                if (
                    current.status == status
                    and current.completion_id == completion_id
                    and current.completion_version == completion_version
                    and _parse_instant(current.accepted_at, "accepted_at") == accepted
                    and _parse_date(current.retention_release_due, "retention_release_due") == retention
                    and current.comments == comments
                ):
                    raise _Refusal(
                        "NO_CHANGES",
                        f"Acceptance {target_id} version {version} would repeat version {current.version}; "
                        "a new version must change a decision term.",
                        "status",
                    )

            record = Acceptance(
                acceptance_id=target_id,
                version=version,
                predecessor_version=predecessor,
                status=status,
                completion_id=completion_id,
                completion_version=completion_version,
                opportunity_id=self._project().opportunity_id,
                accepted_at=accepted_at,
                retention_release_due=retention_release_due,
                comments=comments,
            )
            key = f"{record.acceptance_id}#{record.version}"
            self.config.acceptances = {**self.config.acceptances, key: record}
            if new_seq is not None:
                self.config.acceptance_seq = new_seq
            return self._acceptance_wire(record)
        except _Refusal as exc:
            return exc.envelope()

    # ------------------------------ warranty claims ------------------------------

    @tool
    def export_warranty_claim(
        self,
        status: Literal["OPEN", "WITHDRAWN", "CLOSED"],
        order_id: str,
        reported_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        issue_description: str,
        affected_area: str,
        severity: Literal["LOW", "MEDIUM", "HIGH", "SAFETY"],
        requested_response_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        claim_id: Optional[str] = None,
    ) -> dict:
        """Open, correct, withdraw or close a versioned Highwood Builders warranty claim.

        A new claim must be OPEN and needs a current, non-stale ACCEPTED or ACCEPTED_WITH_PUNCH
        acceptance for this project; reported_at must fall between that acceptance instant and the
        end of the first America/Denver anniversary of the acceptance date, and must not be later
        than the current time. Later versions repeat the same claim_id with the next version and the
        immediately preceding predecessor_version and keep the original supporting acceptance, so a
        later acceptance correction never rewrites an issued claim. WITHDRAWN and CLOSED are terminal;
        a later defect needs a new claim_id. A version that changes nothing is refused NO_CHANGES.

        Args:
            status: OPEN to report or correct a condition, WITHDRAWN to retract, CLOSED to record the
                GC's own resolution.
            order_id: Non-empty GC project-file order reference such as SO-2026-0028; not validated
                against any imported order.
            reported_at: Timezone-aware instant the condition was reported.
            issue_description: Description of the reported condition.
            affected_area: Project area affected by the condition.
            severity: LOW, MEDIUM, HIGH or SAFETY.
            requested_response_date: America/Denver requested response date, on or after the report date.
            claim_id: Optional claim ID. Omit to auto-generate a new claim; pass an existing ID to add
                the next version.

        Returns:
            The exact 11-key warranty-claim wire CedarWorks Millwork receives, including version,
            status, order_id, reported_at, severity and requested_response_date.
        """
        try:
            status = _require_enum(status, "status", CLAIM_STATUSES)
            order_id = _require_str(order_id, "order_id")
            reported = _parse_instant(reported_at, "reported_at")
            issue_description = _require_str(issue_description, "issue_description")
            affected_area = _require_str(affected_area, "affected_area")
            severity = _require_enum(severity, "severity", SEVERITIES)
            response_date = _parse_date(requested_response_date, "requested_response_date")
            if claim_id is not None:
                claim_id = _require_str(claim_id, "claim_id")
            now = self._now()

            existing_rows = self._claim_versions(claim_id) if claim_id else []
            current = existing_rows[-1] if existing_rows else None
            new_seq = None

            if current is None:
                target_id = claim_id
                if target_id is None:
                    target_id, new_seq = self._next_claim_id()
                if status != "OPEN":
                    raise _Refusal(
                        "INVALID_STATUS",
                        f"Warranty claim {target_id} is new and must start with status OPEN.",
                        "status",
                    )
                acceptance = self._current_acceptance()
                if acceptance is None or acceptance.status not in ("ACCEPTED", "ACCEPTED_WITH_PUNCH"):
                    raise _Refusal(
                        "NO_ELIGIBLE_ACCEPTANCE",
                        "No current ACCEPTED or ACCEPTED_WITH_PUNCH acceptance exists, so no warranty window is open.",
                        "claim_id",
                    )
                current_completion = self._current_completion(acceptance.completion_id)
                if current_completion is None or current_completion.version != acceptance.completion_version:
                    raise _Refusal(
                        "STALE_ACCEPTANCE",
                        f"Acceptance {acceptance.acceptance_id} version {acceptance.version} cites completion "
                        f"{acceptance.completion_id} version {acceptance.completion_version}, which is not current; "
                        "issue a new acceptance version first.",
                        "claim_id",
                    )
                supporting = acceptance
                accepted_at, start_date, end_date = self._warranty_window(supporting)
                if reported < accepted_at:
                    raise _Refusal(
                        "REPORTED_BEFORE_ACCEPTANCE",
                        f"reported_at {reported_at} is before the supporting acceptance instant "
                        f"{supporting.accepted_at}.",
                        "reported_at",
                    )
                if reported > now:
                    raise _Refusal(
                        "REPORTED_IN_FUTURE",
                        f"reported_at {reported_at} is later than the current time {self.config.current_time}.",
                        "reported_at",
                    )
                if _denver_date(reported) > end_date:
                    raise _Refusal(
                        "WARRANTY_EXPIRED",
                        f"reported_at falls after the correction period ending {end_date.isoformat()} "
                        f"(acceptance date {start_date.isoformat()} plus {self.config.project.warranty_term_months} months).",
                        "reported_at",
                    )
                if response_date < _denver_date(reported):
                    raise _Refusal(
                        "INVALID_RESPONSE_DATE",
                        f"requested_response_date {response_date.isoformat()} is before the report date "
                        f"{_denver_date(reported).isoformat()}.",
                        "requested_response_date",
                    )
                version = 1
                predecessor = None
                supporting_id = supporting.acceptance_id
                supporting_version = supporting.version
                record = WarrantyClaim(
                    claim_id=target_id,
                    version=version,
                    predecessor_version=predecessor,
                    status=status,
                    order_id=order_id,
                    opportunity_id=self._project().opportunity_id,
                    reported_at=reported_at,
                    issue_description=issue_description,
                    affected_area=affected_area,
                    severity=severity,
                    requested_response_date=requested_response_date,
                    supporting_acceptance_id=supporting_id,
                    supporting_acceptance_version=supporting_version,
                )
            else:
                target_id = current.claim_id
                if current.status in ("WITHDRAWN", "CLOSED"):
                    raise _Refusal(
                        "CLAIM_TERMINAL",
                        f"Warranty claim {target_id} version {current.version} is {current.status} and cannot be "
                        "versioned again; a later defect needs a new claim_id.",
                        "claim_id",
                    )
                supporting_key = f"{current.supporting_acceptance_id}#{current.supporting_acceptance_version}"
                supporting = self.config.acceptances.get(supporting_key)
                if supporting is None:
                    raise _Refusal(
                        "SUPPORTING_ACCEPTANCE_MISSING",
                        f"Warranty claim {target_id} cites supporting acceptance {supporting_key}, which is not in state.",
                        "claim_id",
                    )
                accepted_at, start_date, end_date = self._warranty_window(supporting)
                if reported < accepted_at:
                    raise _Refusal(
                        "REPORTED_BEFORE_ACCEPTANCE",
                        f"reported_at {reported_at} is before the supporting acceptance instant "
                        f"{supporting.accepted_at}.",
                        "reported_at",
                    )
                if reported > now:
                    raise _Refusal(
                        "REPORTED_IN_FUTURE",
                        f"reported_at {reported_at} is later than the current time {self.config.current_time}.",
                        "reported_at",
                    )
                if _denver_date(reported) > end_date:
                    raise _Refusal(
                        "WARRANTY_EXPIRED",
                        f"reported_at falls after the correction period ending {end_date.isoformat()}.",
                        "reported_at",
                    )
                if response_date < _denver_date(reported):
                    raise _Refusal(
                        "INVALID_RESPONSE_DATE",
                        f"requested_response_date {response_date.isoformat()} is before the report date "
                        f"{_denver_date(reported).isoformat()}.",
                        "requested_response_date",
                    )
                version = current.version + 1
                if (
                    current.status == status
                    and current.order_id == order_id
                    and _parse_instant(current.reported_at, "reported_at") == reported
                    and current.issue_description == issue_description
                    and current.affected_area == affected_area
                    and current.severity == severity
                    and _parse_date(current.requested_response_date, "requested_response_date") == response_date
                ):
                    raise _Refusal(
                        "NO_CHANGES",
                        f"Warranty claim {target_id} version {version} would repeat version {current.version}; "
                        "a new version must change a reported value or the status.",
                        "status",
                    )
                record = WarrantyClaim(
                    claim_id=target_id,
                    version=version,
                    predecessor_version=current.version,
                    status=status,
                    order_id=order_id,
                    opportunity_id=self._project().opportunity_id,
                    reported_at=reported_at,
                    issue_description=issue_description,
                    affected_area=affected_area,
                    severity=severity,
                    requested_response_date=requested_response_date,
                    supporting_acceptance_id=current.supporting_acceptance_id,
                    supporting_acceptance_version=current.supporting_acceptance_version,
                )

            key = f"{record.claim_id}#{record.version}"
            self.config.warranty_claims = {**self.config.warranty_claims, key: record}
            if new_seq is not None:
                self.config.warranty_claim_seq = new_seq
            return self._claim_wire(record)
        except _Refusal as exc:
            return exc.envelope()


TOOL_CLASS = HighwoodBuilders
