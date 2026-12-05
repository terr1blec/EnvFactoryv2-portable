"""CedarWorks Millwork — Kalispell architectural-millwork sales operations.

The signed-in operator is the sales operations manager at CedarWorks
Millwork's Kalispell mill during the 2026 Flathead Valley construction
season.  The environment receives rep, architect, GC and installer handoff
versions, issues quote / submittal / work-order versions, opens sales
orders, gates installation on approved submittals and closes local
warranty service cases.
"""

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Time zone handling (America/Denver, dependency-free fallback)
# ---------------------------------------------------------------------------

try:  # pragma: no cover - depends on platform tzdata
    from zoneinfo import ZoneInfo

    _DENVER_TZ = ZoneInfo("America/Denver")
except Exception:  # pragma: no cover
    _DENVER_TZ = None


def _denver(dt: datetime) -> datetime:
    """Convert an aware instant to America/Denver wall time."""
    if _DENVER_TZ is not None:  # pragma: no cover - normal path
        try:
            return dt.astimezone(_DENVER_TZ)
        except Exception:
            pass
    utc = dt.astimezone(timezone.utc)
    year = utc.year
    mar1 = datetime(year, 3, 1, tzinfo=timezone.utc)
    first_sunday_mar = mar1 + timedelta(days=(6 - mar1.weekday()) % 7)
    dst_start = first_sunday_mar + timedelta(days=7, hours=9)
    nov1 = datetime(year, 11, 1, tzinfo=timezone.utc)
    first_sunday_nov = nov1 + timedelta(days=(6 - nov1.weekday()) % 7)
    dst_end = first_sunday_nov + timedelta(hours=8)
    if dst_start <= utc < dst_end:
        return utc.astimezone(timezone(timedelta(hours=-6)))
    return utc.astimezone(timezone(timedelta(hours=-7)))


def _iso(dt: datetime) -> str:
    """Render an aware instant in UTC with a Z suffix."""
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _add_one_year(dt: datetime) -> datetime:
    """Add exactly twelve calendar months to an aware instant."""
    try:
        return dt.replace(year=dt.year + 1)
    except ValueError:  # 29 February
        return dt.replace(year=dt.year + 1, day=28)


# ---------------------------------------------------------------------------
# Input validation helpers (the runtime does not enforce annotations)
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    """A controlled, non-mutating request refusal."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


def _s(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a string; got {type(value).__name__}.", field)
    if not value.strip():
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a non-empty string.", field)
    return value


def _opt_s(value, field: str) -> Optional[str]:
    if value is None:
        return None
    text = _s(value, field)
    return text if text.strip() else None


def _i(value, field: str, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an integer; got {type(value).__name__}.", field)
    if value < minimum:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be >= {minimum}; got {value}.", field)
    return value


def _opt_i(value, field: str, minimum: int = 1) -> Optional[int]:
    if value is None:
        return None
    return _i(value, field, minimum)


def _b(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a boolean; got {type(value).__name__}.", field)
    return value


def _enum(value, allowed, field: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be one of {', '.join(allowed)}; got {value!r}.",
            field,
        )
    return value


def _dec(value) -> Decimal:
    return Decimal(str(value))


def _money(value, field: str, nonneg: bool = True) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be a JSON number of USD; got {type(value).__name__}.",
            field,
        )
    if not math.isfinite(float(value)):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a finite number.", field)
    amount = _dec(value)
    if amount.as_tuple().exponent < -2:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be a two-decimal USD amount; got {value}.",
            field,
        )
    if nonneg and amount < 0:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must not be negative; got {value}.", field)
    return float(amount)


def _hours(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be a JSON number of decimal hours; got {type(value).__name__}.",
            field,
        )
    if not math.isfinite(float(value)):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a finite number.", field)
    if float(value) < 0:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must not be negative; got {value}.", field)
    return float(value)


_DATE_LEN = 10


def _cal_date(value, field: str) -> str:
    text = _s(value, field)
    if len(text) != _DATE_LEN or text[4] != "-" or text[7] != "-":
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be an America/Denver calendar date written YYYY-MM-DD; got {text!r}.",
            field,
        )
    try:
        date.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be a real calendar date; got {text!r}.",
            field,
        )
    return text


def _instant(value, field: str) -> datetime:
    text = _s(value, field)
    raw = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be a timezone-aware ISO 8601 instant; got {text!r}.",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must carry a UTC offset, for example 2026-04-06T15:00:00Z; got {text!r}.",
            field,
        )
    return parsed


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

WireValue = Union[str, bool, int, float, None]

WireType = Literal[
    "deal_registration",
    "specification_package",
    "quote",
    "purchase_order",
    "submittal_package",
    "submittal_review",
    "installation_work_order",
    "installation_completion",
    "acceptance",
    "warranty_claim",
    "service_work_order",
    "service_completion",
]

WireStatus = Literal[
    "REGISTERED",
    "WITHDRAWN",
    "ISSUED",
    "SUPERSEDED",
    "CANCELLED",
    "SUBMITTED",
    "VOID",
    "COMPLETE",
    "COMPLETE_WITH_PUNCH",
    "INCOMPLETE",
    "ACCEPTED",
    "ACCEPTED_WITH_PUNCH",
    "REJECTED",
    "OPEN",
    "CLOSED",
    "RESOLVED",
    "PARTS_PENDING",
    "ESCALATED",
]

WIRE_ID_FIELD: Dict[str, str] = {
    "deal_registration": "deal_registration_id",
    "specification_package": "package_id",
    "quote": "quote_id",
    "purchase_order": "purchase_order_id",
    "submittal_package": "submittal_id",
    "submittal_review": "review_id",
    "installation_work_order": "work_order_id",
    "installation_completion": "completion_id",
    "acceptance": "acceptance_id",
    "warranty_claim": "claim_id",
    "service_work_order": "service_work_order_id",
    "service_completion": "service_completion_id",
}

TERMINAL_STATUS: Dict[str, tuple] = {
    "deal_registration": ("WITHDRAWN",),
    "specification_package": ("WITHDRAWN",),
    "quote": ("WITHDRAWN",),
    "purchase_order": ("CANCELLED",),
    "submittal_package": ("WITHDRAWN",),
    "submittal_review": ("VOID",),
    "installation_work_order": ("CANCELLED",),
    "installation_completion": (),
    "acceptance": (),
    "warranty_claim": ("WITHDRAWN", "CLOSED"),
    "service_work_order": ("CANCELLED",),
    "service_completion": (),
}


class Party(BaseModel):
    """Read-only shared party reference row."""

    party_id: str = Field(description="Shared party identifier such as CWM-001 or NRG-004.")
    display_name: str = Field(description="Exact shared display name for the party.")
    party_role: Literal[
        "MANUFACTURER", "REP_AGENCY", "ARCHITECT", "GENERAL_CONTRACTOR", "INSTALLER"
    ] = Field(description="Role the party plays on this project.")


class Project(BaseModel):
    """Manufacturer-owned account and opportunity plus the shared site and finish data."""

    account_id: str = Field(description="Account business ID, CW-0142 for Glacier Ridge Lodge.")
    account_name: str = Field(description="Exact account display name.")
    opportunity_id: str = Field(description="Opportunity business ID, OPP-2026-0017 at opening.")
    project_name: str = Field(description="Exact opportunity display name.")
    site_address: str = Field(description="Project site street address in Whitefish, Montana.")
    facility_id: str = Field(description="CedarWorks manufacturing facility, CWM-KAL-01.")
    estimated_value: float = Field(ge=0, description="Two-decimal USD opportunity estimate; never a quote floor or ceiling.")
    target_bid_date: str = Field(description="America/Denver target bid date written YYYY-MM-DD.")
    current_deal_registration_id: str = Field(description="Current received deal-registration business ID.")
    current_deal_registration_version: int = Field(ge=1, description="Current received deal-registration version.")
    current_spec_package_id: str = Field(description="Current received specification-package business ID.")
    current_spec_package_version: int = Field(ge=1, description="Current received specification-package version.")
    finish_schedule_ref: str = Field(description="Architect-owned finish schedule reference, FS-2026-03.")
    finish_code: str = Field(description="Architect-owned finish lookup code, CW-WHITE-OAK-03.")


class WireRecord(BaseModel):
    """One immutable handoff version held by CedarWorks Millwork."""

    record_key: str = Field(description="Storage key 'wire_type|business_id|version'.")
    wire_type: WireType = Field(description="Handoff family this version belongs to.")
    direction: Literal["INBOUND", "OUTBOUND"] = Field(description="Whether the version was received or exported.")
    business_id: str = Field(description="Exact wire business ID for this handoff family.")
    version: int = Field(ge=1, description="Positive wire version; the highest held version is current.")
    predecessor_version: Optional[int] = Field(default=None, description="Immediately preceding version, null for version 1.")
    status: WireStatus = Field(description="Exact wire status enum value for this wire_type.")
    payload: Dict[str, WireValue] = Field(default_factory=dict, description="Exact handoff object, stored verbatim and never edited.")
    is_current: bool = Field(default=False, description="True only for the highest held version of this business ID.")
    recorded_at: str = Field(description="Timezone-aware local receipt or export instant.")
    retired_by_business_id: Optional[str] = Field(default=None, description="Local replacement link recorded for a retired installation completion.")
    retired_at: Optional[str] = Field(default=None, description="Instant the local retirement link was recorded.")
    local_spec_package_id: Optional[str] = Field(default=None, description="Local quote basis specification package ID; quote records only.")
    local_spec_package_version: Optional[int] = Field(default=None, description="Local quote basis specification package version; quote records only.")


class QuoteDraft(BaseModel):
    """Unsent local quote values prepared for export_quote."""

    quote_id: str = Field(description="Quote business ID the draft will issue.")
    opportunity_id: str = Field(description="Opportunity cited by the draft.")
    account_id: str = Field(description="Account cited by the draft.")
    project_name: str = Field(description="Project display name copied into the quote wire.")
    total_amount: Optional[float] = Field(default=None, ge=0, description="Two-decimal USD quote total, or null while incomplete.")
    currency: str = Field(default="USD", description="Currency code, always USD.")
    valid_until: Optional[str] = Field(default=None, description="America/Denver date the offer stays valid, or null while incomplete.")
    scope_summary: Optional[str] = Field(default=None, description="Quote scope summary, or null while incomplete.")
    spec_package_id: str = Field(description="Specification package the draft prices.")
    spec_package_version: int = Field(ge=1, description="Specification package version the draft prices.")
    updated_at: str = Field(description="Timezone-aware instant of the last draft save.")


class SalesOrder(BaseModel):
    """Local production authority opened from a current issued purchase order."""

    order_id: str = Field(description="Generated local sales-order ID, SO-YYYY-NNNN.")
    purchase_order_id: str = Field(description="Purchase-order business ID that authorized the order.")
    purchase_order_version: int = Field(ge=1, description="Purchase-order version applied at opening.")
    quote_id: str = Field(description="Quote business ID cited by the purchase order.")
    quote_version: int = Field(ge=1, description="Quote version cited by the purchase order.")
    opportunity_id: str = Field(description="Opportunity business ID copied from the purchase order.")
    account_id: str = Field(description="Account business ID copied from the purchase order.")
    project_name: str = Field(description="Project display name copied from the quote.")
    total_amount: float = Field(ge=0, description="Two-decimal USD order amount copied from the purchase order.")
    currency: str = Field(description="Currency code, always USD.")
    deposit_due: float = Field(ge=0, description="GC-declared two-decimal USD deposit, recorded not recomputed.")
    requested_delivery_date: str = Field(description="GC-requested America/Denver delivery date.")
    status: Literal["ACTIVE", "CANCELLED"] = Field(description="Order status: ACTIVE or CANCELLED.")
    opened_at: str = Field(description="Timezone-aware local opening instant.")
    cancelled_at: Optional[str] = Field(default=None, description="Timezone-aware cancellation instant, or null.")


class WarrantyCase(BaseModel):
    """Local dispatch and closure determination for one received warranty claim."""

    claim_id: str = Field(description="Received warranty-claim business ID.")
    current_claim_version: int = Field(ge=1, description="Current received claim version.")
    order_id: str = Field(description="Sales order cited by the claim.")
    opportunity_id: str = Field(description="Opportunity business ID cited by the claim.")
    case_status: Literal["OPEN", "CLOSED", "WITHDRAWN"] = Field(description="Local case status.")
    current_service_work_order_id: Optional[str] = Field(default=None, description="Latest issued service work-order business ID, or null.")
    current_service_completion_id: Optional[str] = Field(default=None, description="Current service-completion business ID, or null.")
    closed_at: Optional[str] = Field(default=None, description="Instant the local case became CLOSED or WITHDRAWN, or null.")


# ---------------------------------------------------------------------------
# Opening fixtures
# ---------------------------------------------------------------------------


def _opening_parties() -> Dict[str, Party]:
    rows = [
        ("CWM-001", "CedarWorks Millwork", "MANUFACTURER"),
        ("NRG-004", "Northridge Rep Group", "REP_AGENCY"),
        ("GDS-014", "Glacier Design Studio", "ARCHITECT"),
        ("HWB-021", "Highwood Builders", "GENERAL_CONTRACTOR"),
        ("ALP-009", "Alpine Installation", "INSTALLER"),
    ]
    return {pid: Party(party_id=pid, display_name=name, party_role=role) for pid, name, role in rows}


def _opening_projects() -> Dict[str, Project]:
    project = Project(
        account_id="CW-0142",
        account_name="Glacier Ridge Lodge",
        opportunity_id="OPP-2026-0017",
        project_name="Glacier Ridge Lodge Public Spaces Renovation",
        site_address="2450 Big Mountain Road, Whitefish, MT 59937",
        facility_id="CWM-KAL-01",
        estimated_value=185000.00,
        target_bid_date="2026-04-17",
        current_deal_registration_id="DLR-2026-0042",
        current_deal_registration_version=1,
        current_spec_package_id="SPEC-2026-0007",
        current_spec_package_version=1,
        finish_schedule_ref="FS-2026-03",
        finish_code="CW-WHITE-OAK-03",
    )
    return {project.opportunity_id: project}


def _opening_wire_records() -> Dict[str, WireRecord]:
    registration = {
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
    }
    specification = {
        "package_id": "SPEC-2026-0007",
        "version": 1,
        "predecessor_version": None,
        "status": "ISSUED",
        "opportunity_id": "OPP-2026-0017",
        "architect_firm_id": "GDS-014",
        "project_name": "Glacier Ridge Lodge Public Spaces Renovation",
        "issue_date": "2026-04-03",
        "bid_due_date": "2026-04-17",
        "product_scope": "Custom cedar casework, reception desk, and wall paneling for lobby and lounge",
        "finish_schedule_ref": "FS-2026-03",
        "sample_required": True,
    }
    records = [
        WireRecord(
            record_key="deal_registration|DLR-2026-0042|1",
            wire_type="deal_registration",
            direction="INBOUND",
            business_id="DLR-2026-0042",
            version=1,
            predecessor_version=None,
            status="REGISTERED",
            payload=registration,
            is_current=True,
            recorded_at="2026-04-06T15:00:00Z",
        ),
        WireRecord(
            record_key="specification_package|SPEC-2026-0007|1",
            wire_type="specification_package",
            direction="INBOUND",
            business_id="SPEC-2026-0007",
            version=1,
            predecessor_version=None,
            status="ISSUED",
            payload=specification,
            is_current=True,
            recorded_at="2026-04-06T15:00:00Z",
        ),
    ]
    return {record.record_key: record for record in records}


def _opening_quote_drafts() -> Dict[str, QuoteDraft]:
    draft = QuoteDraft(
        quote_id="Q-2026-0031",
        opportunity_id="OPP-2026-0017",
        account_id="CW-0142",
        project_name="Glacier Ridge Lodge Public Spaces Renovation",
        total_amount=None,
        currency="USD",
        valid_until=None,
        scope_summary=None,
        spec_package_id="SPEC-2026-0007",
        spec_package_version=1,
        updated_at="2026-04-06T15:00:00Z",
    )
    return {draft.quote_id: draft}


class MainModel(BaseModel):
    """Complete CedarWorks Millwork sales-operations state."""

    current_time: str = Field(default="2026-04-06T15:00:00+00:00", description="Runtime clock as a timezone-aware ISO 8601 instant.")
    parties: Dict[str, Party] = Field(default_factory=_opening_parties, description="Read-only party reference rows keyed by party_id.")
    projects: Dict[str, Project] = Field(default_factory=_opening_projects, description="Account/opportunity records keyed by opportunity_id.")
    wire_records: Dict[str, WireRecord] = Field(default_factory=_opening_wire_records, description="Every held handoff version keyed by record_key.")
    quote_drafts: Dict[str, QuoteDraft] = Field(default_factory=_opening_quote_drafts, description="Unsent quote drafts keyed by quote_id.")
    sales_orders: Dict[str, SalesOrder] = Field(default_factory=dict, description="Local sales orders keyed by order_id.")
    warranty_cases: Dict[str, WarrantyCase] = Field(default_factory=dict, description="Local warranty dispatch cases keyed by claim_id.")
    order_seq: int = Field(default=0, ge=0, description="Last issued sales-order sequence number.")


DATABASE_SCHEMA = [Party, Project, WireRecord, QuoteDraft, SalesOrder, WarrantyCase, MainModel]


# ---------------------------------------------------------------------------
# Authoring policy and domain invariants
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/parties",
        "/projects",
        "/wire_records",
        "/quote_drafts",
        "/sales_orders",
        "/warranty_cases",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/parties/*/party_id",
        "/projects/*/account_id",
        "/projects/*/opportunity_id",
    ],
    "collections": {
        "/wire_records": {"key": "record_key"},
        "/quote_drafts": {"key": "quote_id"},
        "/sales_orders": {"key": "order_id", "counter": "/order_seq", "counter_prefix": "SO-2026-"},
        "/warranty_cases": {"key": "claim_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored state whose record links or version bookkeeping is broken."""

    errors: List[str] = []
    projects = after.get("projects", {}) or {}
    wires = after.get("wire_records", {}) or {}
    orders = after.get("sales_orders", {}) or {}
    cases = after.get("warranty_cases", {}) or {}
    drafts = after.get("quote_drafts", {}) or {}

    families: Dict[tuple, List[dict]] = {}
    for key, rec in wires.items():
        wire_type = rec.get("wire_type")
        business_id = rec.get("business_id")
        version = rec.get("version")
        if key != f"{wire_type}|{business_id}|{version}":
            errors.append(
                f"wire record key {key!r} must equal '{wire_type}|{business_id}|{version}'"
            )
        id_field = WIRE_ID_FIELD.get(wire_type)
        if id_field is None:
            errors.append(f"wire record {key!r} has unknown wire_type {wire_type!r}")
        else:
            payload = rec.get("payload") or {}
            if payload.get(id_field) != business_id:
                errors.append(
                    f"wire record {key!r} payload {id_field} is {payload.get(id_field)!r}, "
                    f"expected business_id {business_id!r}"
                )
            if payload.get("version") != version:
                errors.append(
                    f"wire record {key!r} payload version is {payload.get('version')!r}, "
                    f"expected {version!r}"
                )
        families.setdefault((wire_type, business_id), []).append(rec)

    for (wire_type, business_id), recs in families.items():
        current = [r for r in recs if r.get("is_current")]
        if len(current) != 1:
            errors.append(
                f"{wire_type} {business_id} must have exactly one current version, found {len(current)}"
            )
            continue
        highest = max(r.get("version") for r in recs)
        if current[0].get("version") != highest:
            errors.append(
                f"{wire_type} {business_id} current version is {current[0].get('version')}, "
                f"expected the highest held version {highest}"
            )

    for order_id, order in orders.items():
        if order.get("order_id") != order_id:
            errors.append(f"sales order key {order_id!r} does not match order_id {order.get('order_id')!r}")
        po_id = order.get("purchase_order_id")
        if not any(
            r.get("wire_type") == "purchase_order" and r.get("business_id") == po_id
            for r in wires.values()
        ):
            errors.append(
                f"sales order {order_id} cites purchase order {po_id!r}, which has no received version"
            )
        if order.get("opportunity_id") not in projects:
            errors.append(
                f"sales order {order_id} cites opportunity {order.get('opportunity_id')!r}, "
                f"not one of {sorted(projects)}"
            )

    for claim_id, case in cases.items():
        if case.get("claim_id") != claim_id:
            errors.append(f"warranty case key {claim_id!r} does not match claim_id {case.get('claim_id')!r}")
        if not any(
            r.get("wire_type") == "warranty_claim" and r.get("business_id") == claim_id
            for r in wires.values()
        ):
            errors.append(f"warranty case {claim_id} has no received warranty-claim version")
        if case.get("order_id") not in orders:
            errors.append(
                f"warranty case {claim_id} cites order {case.get('order_id')!r}, "
                f"not one of {sorted(orders)}"
            )

    for quote_id, draft in drafts.items():
        if draft.get("quote_id") != quote_id:
            errors.append(f"quote draft key {quote_id!r} does not match quote_id {draft.get('quote_id')!r}")
        if draft.get("opportunity_id") not in projects:
            errors.append(
                f"quote draft {quote_id} cites opportunity {draft.get('opportunity_id')!r}, "
                f"not one of {sorted(projects)}"
            )

    for opportunity_id, project in projects.items():
        spec_id = project.get("current_spec_package_id")
        if spec_id and not any(
            r.get("wire_type") == "specification_package" and r.get("business_id") == spec_id
            for r in wires.values()
        ):
            errors.append(
                f"project {opportunity_id} points at specification package {spec_id!r}, "
                "which has no received version"
            )
        deal_id = project.get("current_deal_registration_id")
        if deal_id and not any(
            r.get("wire_type") == "deal_registration" and r.get("business_id") == deal_id
            for r in wires.values()
        ):
            errors.append(
                f"project {opportunity_id} points at deal registration {deal_id!r}, "
                "which has no received version"
            )

    if errors:
        raise ValueError("; ".join(errors))


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class CedarWorksMillwork:
    """Sales operations desk at CedarWorks Millwork's Kalispell mill."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internals ---------------------------------------------------------

    def _restore(self, snapshot: dict) -> None:
        self.config = MainModel(**snapshot)

    def _now(self) -> datetime:
        return _instant(self.config.current_time, "current_time")

    def _now_iso(self) -> str:
        return _iso(self._now())

    def _today(self) -> date:
        return _denver(self._now()).date()

    def _versions(self, wire_type: str, business_id: str) -> List[WireRecord]:
        rows = [
            rec
            for rec in self.config.wire_records.values()
            if rec.wire_type == wire_type and rec.business_id == business_id
        ]
        rows.sort(key=lambda rec: rec.version)
        return rows

    def _current(self, wire_type: str, business_id: str) -> Optional[WireRecord]:
        rows = self._versions(wire_type, business_id)
        return rows[-1] if rows else None

    def _version_of(self, wire_type: str, business_id, version) -> Optional[WireRecord]:
        if not isinstance(business_id, str):
            return None
        if isinstance(version, bool) or not isinstance(version, int):
            return None
        return self.config.wire_records.get(f"{wire_type}|{business_id}|{version}")

    def _store_wire(
        self,
        wire_type: str,
        direction: str,
        business_id: str,
        version: int,
        predecessor_version: Optional[int],
        status: str,
        payload: dict,
        local_spec_package_id: Optional[str] = None,
        local_spec_package_version: Optional[int] = None,
    ) -> WireRecord:
        key = f"{wire_type}|{business_id}|{version}"
        existing = self.config.wire_records.get(key)
        if existing is not None:
            if dict(existing.payload) == dict(payload):
                raise _Refusal(
                    "DUPLICATE_VERSION",
                    f"{wire_type} {business_id} version {version} is already stored; nothing was written.",
                    "version",
                )
            raise _Refusal(
                "VERSION_CONTENT_MISMATCH",
                f"{wire_type} {business_id} version {version} is already stored with different "
                "content; a sent record can never be changed, so the producer must issue a new version.",
                "version",
            )
        rows = self._versions(wire_type, business_id)
        if rows:
            newest = rows[-1]
            if newest.status in TERMINAL_STATUS.get(wire_type, ()):
                raise _Refusal(
                    "TERMINAL_VERSION",
                    f"{wire_type} {business_id} version {newest.version} is {newest.status} and is "
                    "terminal; no later version can supersede it and a new business ID is required.",
                    "version",
                )
        if version == 1:
            if predecessor_version is not None:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"predecessor_version must be null for version 1; got {predecessor_version}.",
                    "predecessor_version",
                )
        else:
            if predecessor_version != version - 1:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"predecessor_version must be {version - 1} for version {version}; "
                    f"got {predecessor_version}.",
                    "predecessor_version",
                )
            if not any(rec.version == version - 1 for rec in rows):
                raise _Refusal(
                    "UNKNOWN_PREDECESSOR",
                    f"{wire_type} {business_id} version {version} names predecessor version "
                    f"{version - 1}, which has not been received; versions are accepted in order.",
                    "predecessor_version",
                )
        highest = rows[-1].version if rows else 0
        becomes_current = version > highest
        if becomes_current:
            for rec in rows:
                rec.is_current = False
        record = WireRecord(
            record_key=key,
            wire_type=wire_type,
            direction=direction,
            business_id=business_id,
            version=version,
            predecessor_version=predecessor_version,
            status=status,
            payload=dict(payload),
            is_current=becomes_current,
            recorded_at=self._now_iso(),
            local_spec_package_id=local_spec_package_id,
            local_spec_package_version=local_spec_package_version,
        )
        self.config.wire_records[key] = record
        return record

    def _party(self, party_id: str, role: Optional[str], field: str) -> Party:
        party = self.config.parties.get(party_id)
        if party is None:
            raise _Refusal(
                "UNKNOWN_PARTY",
                f"{field} {party_id!r} is not a known party; known parties are "
                f"{sorted(self.config.parties)}.",
                field,
            )
        if role is not None and party.party_role != role:
            raise _Refusal(
                "UNKNOWN_PARTY",
                f"{field} {party_id!r} is recorded as {party.party_role}, expected {role}.",
                field,
            )
        return party

    def _project(self, opportunity_id: str, field: str = "opportunity_id") -> Project:
        project = self.config.projects.get(opportunity_id)
        if project is None:
            raise _Refusal(
                "UNKNOWN_REFERENCE",
                f"{field} {opportunity_id!r} is not a known opportunity; known opportunities are "
                f"{sorted(self.config.projects)}.",
                field,
            )
        return project

    def _require_current_spec(self, project: Project, field: str = "spec_package_version") -> WireRecord:
        record = self._current("specification_package", project.current_spec_package_id)
        if record is None:
            raise _Refusal(
                "UNKNOWN_REFERENCE",
                f"No specification package {project.current_spec_package_id} has been received.",
                field,
            )
        if record.status != "ISSUED":
            raise _Refusal(
                "SPEC_NOT_ISSUED",
                f"The current specification package {record.business_id} version {record.version} is "
                f"{record.status}; a current ISSUED specification package is required.",
                field,
            )
        return record

    def _po_live(self, order: SalesOrder) -> bool:
        po = self._current("purchase_order", order.purchase_order_id)
        return po is not None and po.status == "ISSUED"

    def _iwo_chain_reasons(self, work_order_id, work_order_version) -> List[str]:
        """Reasons why an installation work order no longer authorizes work."""
        reasons: List[str] = []
        iwo = self._version_of("installation_work_order", work_order_id, work_order_version)
        if iwo is None:
            return ["WORK_ORDER_NOT_FOUND"]
        current_iwo = self._current("installation_work_order", iwo.business_id)
        if current_iwo is None or current_iwo.version != iwo.version:
            reasons.append("WORK_ORDER_SUPERSEDED")
        if iwo.status != "ISSUED":
            reasons.append("WORK_ORDER_NOT_ISSUED")
        order = self.config.sales_orders.get(iwo.payload.get("order_id"))
        if order is None:
            reasons.append("ORDER_NOT_FOUND")
        elif order.status != "ACTIVE":
            reasons.append("ORDER_NOT_ACTIVE")
        review = self._version_of(
            "submittal_review",
            iwo.payload.get("submittal_review_id"),
            iwo.payload.get("submittal_review_version"),
        )
        if review is None:
            reasons.append("REVIEW_NOT_FOUND")
        else:
            current_review = self._current("submittal_review", review.business_id)
            if current_review is None or current_review.version != review.version:
                reasons.append("REVIEW_SUPERSEDED")
            if review.status != "ISSUED":
                reasons.append("REVIEW_VOID")
            if review.payload.get("decision") not in ("APPROVED", "APPROVED_AS_NOTED"):
                reasons.append("REVIEW_NOT_APPROVING")
            if review.payload.get("resubmittal_required") is not False:
                reasons.append("RESUBMITTAL_REQUIRED")
            submittal = self._version_of(
                "submittal_package",
                review.payload.get("submittal_id"),
                review.payload.get("submittal_version"),
            )
            if submittal is None:
                reasons.append("SUBMITTAL_NOT_FOUND")
            else:
                current_submittal = self._current("submittal_package", submittal.business_id)
                if current_submittal is None or current_submittal.version != submittal.version:
                    reasons.append("SUBMITTAL_SUPERSEDED")
                if submittal.status != "SUBMITTED":
                    reasons.append("SUBMITTAL_NOT_SUBMITTED")
        return reasons

    def _acceptance_for_order(self, order_id: str) -> Optional[WireRecord]:
        candidates = []
        for rec in self.config.wire_records.values():
            if rec.wire_type != "acceptance" or not rec.is_current:
                continue
            completion = self._version_of(
                "installation_completion",
                rec.payload.get("completion_id"),
                rec.payload.get("completion_version"),
            )
            if completion is None:
                continue
            iwo = self._version_of(
                "installation_work_order",
                completion.payload.get("work_order_id"),
                completion.payload.get("work_order_version"),
            )
            if iwo is None or iwo.payload.get("order_id") != order_id:
                continue
            key = (str(rec.payload.get("accepted_at")), rec.business_id, rec.version)
            candidates.append((key, rec))
        if not candidates:
            return None
        candidates.sort(key=lambda item: item[0])
        return candidates[-1][1]

    def _live_service_work_orders(self, claim_id: str) -> List[WireRecord]:
        rows = [
            rec
            for rec in self.config.wire_records.values()
            if rec.wire_type == "service_work_order"
            and rec.is_current
            and rec.status == "ISSUED"
            and rec.payload.get("claim_id") == claim_id
        ]
        rows.sort(key=lambda rec: rec.business_id)
        return rows

    def _current_service_completion(self, service_work_order_id: str) -> Optional[WireRecord]:
        rows = [
            rec
            for rec in self.config.wire_records.values()
            if rec.wire_type == "service_completion"
            and rec.is_current
            and rec.payload.get("service_work_order_id") == service_work_order_id
        ]
        rows.sort(key=lambda rec: rec.business_id)
        return rows[-1] if rows else None

    def _next_order_id(self) -> str:
        year = _denver(self._now()).year
        taken = set(self.config.sales_orders)
        taken.update(rec.business_id for rec in self.config.wire_records.values())
        while True:
            self.config.order_seq += 1
            order_id = "SO-%d-%04d" % (year, self.config.order_seq)
            if order_id not in taken:
                return order_id

    def _envelope(self, record: WireRecord) -> dict:
        return {
            "wire_type": record.wire_type,
            "business_id": record.business_id,
            "version": record.version,
            "is_current": record.is_current,
            "received_at": record.recorded_at,
            "payload": dict(record.payload),
        }

    def _order_id_of(self, record: WireRecord) -> Optional[str]:
        payload = record.payload
        direct = payload.get("order_id")
        if isinstance(direct, str):
            return direct
        if record.wire_type == "installation_completion":
            iwo = self._version_of(
                "installation_work_order",
                payload.get("work_order_id"),
                payload.get("work_order_version"),
            )
            if iwo is not None and isinstance(iwo.payload.get("order_id"), str):
                return iwo.payload["order_id"]
        if record.wire_type == "acceptance":
            completion = self._version_of(
                "installation_completion",
                payload.get("completion_id"),
                payload.get("completion_version"),
            )
            if completion is not None:
                return self._order_id_of(completion)
        return None

    # -- inbound handoffs --------------------------------------------------

    @tool
    def import_deal_registration(
        self,
        deal_registration_id: str,
        version: int,
        predecessor_version: Optional[int],
        status: Literal["REGISTERED", "WITHDRAWN"],
        rep_agency_id: str,
        account_id: str,
        account_name: str,
        opportunity_id: str,
        project_name: str,
        site_address: str,
        estimated_value: float,
        currency: str,
        target_bid_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        registered_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Receives the rep agency's versioned deal registration and stores it verbatim.

        Deal registration is attribution and margin protection only; it never
        authorizes pricing. A WITHDRAWN version is terminal, an exact duplicate
        is refused without writes, and a higher version becomes current and
        updates the project's current registration pointer.

        Args:
            deal_registration_id: Rep wire business ID, e.g. DLR-2026-0042.
            version: Positive version; 1 for a first registration.
            predecessor_version: Immediately preceding version, or null for version 1.
            status: REGISTERED or WITHDRAWN.
            rep_agency_id: Rep-agency party ID; must be NRG-004 (a REP_AGENCY party).
            account_id: Account business ID, CW-0142.
            account_name: Exact account display name, Glacier Ridge Lodge.
            opportunity_id: Opportunity business ID, OPP-2026-0017.
            project_name: Exact opportunity display name.
            site_address: Project site address as the rep states it.
            estimated_value: Two-decimal USD rep estimate; not a quote floor or ceiling.
            currency: USD.
            target_bid_date: America/Denver calendar date, YYYY-MM-DD.
            registered_at: Timezone-aware ISO 8601 instant, not after current_time.

        Returns:
            The stored handoff envelope with wire_type, business_id, version,
            is_current, received_at and the verbatim payload.
        """
        snapshot = self.config.model_dump()
        try:
            reg_id = _s(deal_registration_id, "deal_registration_id")
            ver = _i(version, "version", 1)
            pred = _opt_i(predecessor_version, "predecessor_version", 1)
            state = _enum(status, ("REGISTERED", "WITHDRAWN"), "status")
            rep = _s(rep_agency_id, "rep_agency_id")
            self._party(rep, "REP_AGENCY", "rep_agency_id")
            acct = _s(account_id, "account_id")
            acct_name = _s(account_name, "account_name")
            opp = _s(opportunity_id, "opportunity_id")
            proj_name = _s(project_name, "project_name")
            site = _s(site_address, "site_address")
            estimate = _money(estimated_value, "estimated_value")
            cur = _s(currency, "currency")
            bid_date = _cal_date(target_bid_date, "target_bid_date")
            registered = _instant(registered_at, "registered_at")

            project = self._project(opp)
            if acct != project.account_id:
                raise _Refusal(
                    "REFERENCE_MISMATCH",
                    f"account_id {acct!r} does not match opportunity {opp} account "
                    f"{project.account_id!r}.",
                    "account_id",
                )
            if acct_name != project.account_name:
                raise _Refusal(
                    "REFERENCE_MISMATCH",
                    f"account_name {acct_name!r} is not the registered account name "
                    f"{project.account_name!r}.",
                    "account_name",
                )
            if proj_name != project.project_name:
                raise _Refusal(
                    "REFERENCE_MISMATCH",
                    f"project_name {proj_name!r} is not the shared opportunity name "
                    f"{project.project_name!r}.",
                    "project_name",
                )
            if cur != "USD":
                raise _Refusal("INVALID_ARGUMENT", f"currency must be USD; got {cur!r}.", "currency")
            if registered > self._now():
                raise _Refusal(
                    "FUTURE_EVENT",
                    f"registered_at {registered_at!r} is after current_time "
                    f"{self.config.current_time!r}.",
                    "registered_at",
                )

            payload = {
                "deal_registration_id": reg_id,
                "version": ver,
                "predecessor_version": pred,
                "status": state,
                "rep_agency_id": rep,
                "account_id": acct,
                "account_name": acct_name,
                "opportunity_id": opp,
                "project_name": proj_name,
                "site_address": site,
                "estimated_value": estimate,
                "currency": cur,
                "target_bid_date": bid_date,
                "registered_at": registered_at,
            }
            record = self._store_wire("deal_registration", "INBOUND", reg_id, ver, pred, state, payload)
            if record.is_current:
                project.current_deal_registration_id = reg_id
                project.current_deal_registration_version = ver
            return self._envelope(record)
        except _Refusal as exc:
            self._restore(snapshot)
            return exc.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return {"error": {"code": "REQUEST_REFUSED", "message": f"The request was refused: {exc}", "field": None}}

    @tool
    def import_specification_package(
        self,
        package_id: str,
        version: int,
        predecessor_version: Optional[int],
        status: Literal["ISSUED", "WITHDRAWN"],
        opportunity_id: str,
        architect_firm_id: str,
        project_name: str,
        issue_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        bid_due_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        product_scope: str,
        finish_schedule_ref: str,
        sample_required: bool,
    ) -> dict:
        """Receives the architect's versioned specification package as the scope of record.

        The current ISSUED version is the only basis a quote or submittal may
        cite; a WITHDRAWN version is terminal and freezes quote drafting and
        submittal releases until the architect issues a new package.

        Args:
            package_id: Architect wire business ID, e.g. SPEC-2026-0007.
            version: Positive version; 1 for a first issue.
            predecessor_version: Immediately preceding version, or null for version 1.
            status: ISSUED or WITHDRAWN.
            opportunity_id: Opportunity business ID, OPP-2026-0017.
            architect_firm_id: Architect party ID; must be GDS-014.
            project_name: Exact opportunity display name.
            issue_date: America/Denver calendar issue date, YYYY-MM-DD, not after today.
            bid_due_date: America/Denver calendar bid due date, YYYY-MM-DD.
            product_scope: Architect-written product scope of record.
            finish_schedule_ref: Finish schedule reference, FS-2026-03.
            sample_required: Whether finish samples must accompany the submittal.

        Returns:
            The stored handoff envelope with business_id, version, is_current,
            received_at and the verbatim payload.
        """
        snapshot = self.config.model_dump()
        try:
            pkg = _s(package_id, "package_id")
            ver = _i(version, "version", 1)
            pred = _opt_i(predecessor_version, "predecessor_version", 1)
            state = _enum(status, ("ISSUED", "WITHDRAWN"), "status")
            opp = _s(opportunity_id, "opportunity_id")
            architect = _s(architect_firm_id, "architect_firm_id")
            self._party(architect, "ARCHITECT", "architect_firm_id")
            proj_name = _s(project_name, "project_name")
            issued = _cal_date(issue_date, "issue_date")
            bid_due = _cal_date(bid_due_date, "bid_due_date")
            scope = _s(product_scope, "product_scope")
            schedule = _s(finish_schedule_ref, "finish_schedule_ref")
            samples = _b(sample_required, "sample_required")

            project = self._project(opp)
            if architect != "GDS-014":
                raise _Refusal(
                    "REFERENCE_MISMATCH",
                    f"architect_firm_id must be GDS-014 for this project; got {architect!r}.",
                    "architect_firm_id",
                )
            if proj_name != project.project_name:
                raise _Refusal(
                    "REFERENCE_MISMATCH",
                    f"project_name {proj_name!r} is not the shared opportunity name "
                    f"{project.project_name!r}.",
                    "project_name",
                )
            if schedule != project.finish_schedule_ref:
                raise _Refusal(
                    "REFERENCE_MISMATCH",
                    f"finish_schedule_ref must be {project.finish_schedule_ref!r}; got {schedule!r}.",
                    "finish_schedule_ref",
                )
            if date.fromisoformat(issued) > self._today():
                raise _Refusal(
                    "FUTURE_EVENT",
                    f"issue_date {issued} is after today; only issued packages can be received.",
                    "issue_date",
                )
            if date.fromisoformat(bid_due) < date.fromisoformat(issued):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"bid_due_date {bid_due} is before issue_date {issued}.",
                    "bid_due_date",
                )

            payload = {
                "package_id": pkg,
                "version": ver,
                "predecessor_version": pred,
                "status": state,
                "opportunity_id": opp,
                "architect_firm_id": architect,
                "project_name": proj_name,
                "issue_date": issued,
                "bid_due_date": bid_due,
                "product_scope": scope,
                "finish_schedule_ref": schedule,
                "sample_required": samples,
            }
            record = self._store_wire("specification_package", "INBOUND", pkg, ver, pred, state, payload)
            if record.is_current:
                project.current_spec_package_id = pkg
                project.current_spec_package_version = ver
            return self._envelope(record)
        except _Refusal as exc:
            self._restore(snapshot)
            return exc.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return {"error": {"code": "REQUEST_REFUSED", "message": f"The request was refused: {exc}", "field": None}}

    @tool
    def import_purchase_order(
        self,
        purchase_order_id: str,
        version: int,
        predecessor_version: Optional[int],
        status: Literal["ISSUED", "CANCELLED"],
        quote_id: str,
        quote_version: int,
        opportunity_id: str,
        account_id: str,
        total_amount: float,
        currency: str,
        deposit_due: float,
        requested_delivery_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Receives the GC's versioned purchase order and preserves it as received.

        Only a current ISSUED purchase order citing the current ISSUED quote
        version can later open a sales order. A CANCELLED version is terminal
        and cancels any linked local sales order at current_time; outstanding
        installation work orders must then be cancelled separately.

        Args:
            purchase_order_id: GC wire business ID, e.g. PO-2026-0114.
            version: Positive version; 1 for a first order.
            predecessor_version: Immediately preceding version, or null for version 1.
            status: ISSUED or CANCELLED.
            quote_id: Quote business ID the GC accepted, e.g. Q-2026-0031.
            quote_version: Quote version cited; that version must already be held here.
            opportunity_id: Opportunity business ID, OPP-2026-0017.
            account_id: Account business ID, CW-0142.
            total_amount: Two-decimal USD order total, stored as declared.
            currency: USD.
            deposit_due: Two-decimal USD deposit declared by the GC; never recomputed.
            requested_delivery_date: America/Denver calendar delivery date, YYYY-MM-DD.
            issued_at: Timezone-aware ISO 8601 instant, not before the quote issue instant.

        Returns:
            The stored handoff envelope with business_id, version, is_current,
            received_at and the verbatim payload.
        """
        snapshot = self.config.model_dump()
        try:
            po_id = _s(purchase_order_id, "purchase_order_id")
            ver = _i(version, "version", 1)
            pred = _opt_i(predecessor_version, "predecessor_version", 1)
            state = _enum(status, ("ISSUED", "CANCELLED"), "status")
            qid = _s(quote_id, "quote_id")
            q_ver = _i(quote_version, "quote_version", 1)
            opp = _s(opportunity_id, "opportunity_id")
            acct = _s(account_id, "account_id")
            total = _money(total_amount, "total_amount")
            cur = _s(currency, "currency")
            deposit = _money(deposit_due, "deposit_due")
            delivery = _cal_date(requested_delivery_date, "requested_delivery_date")
            issued = _instant(issued_at, "issued_at")

            project = self._project(opp)
            if acct != project.account_id:
                raise _Refusal(
                    "REFERENCE_MISMATCH",
                    f"account_id {acct!r} does not match opportunity {opp} account "
                    f"{project.account_id!r}.",
                    "account_id",
                )
            quote = self._version_of("quote", qid, q_ver)
            if quote is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"quote {qid} version {q_ver} has not been issued by CedarWorks; "
                    f"held versions are "
                    f"{[r.version for r in self._versions('quote', qid)]}.",
                    "quote_version",
                )
            quote_payload = quote.payload
            if quote_payload.get("account_id") != acct:
                raise _Refusal(
                    "REFERENCE_MISMATCH",
                    f"account_id {acct!r} does not match quote {qid} account "
                    f"{quote_payload.get('account_id')!r}.",
                    "account_id",
                )
            if quote_payload.get("opportunity_id") != opp:
                raise _Refusal(
                    "REFERENCE_MISMATCH",
                    f"opportunity_id {opp!r} does not match quote {qid} opportunity "
                    f"{quote_payload.get('opportunity_id')!r}.",
                    "opportunity_id",
                )
            if cur != quote_payload.get("currency"):
                raise _Refusal(
                    "REFERENCE_MISMATCH",
                    f"currency {cur!r} does not match quote {qid} currency "
                    f"{quote_payload.get('currency')!r}.",
                    "currency",
                )
            if issued > self._now():
                raise _Refusal(
                    "FUTURE_EVENT",
                    f"issued_at {issued_at!r} is after current_time "
                    f"{self.config.current_time!r}.",
                    "issued_at",
                )
            quote_issued = _instant(quote_payload.get("issued_at"), "quote.issued_at")
            if issued < quote_issued:
                raise _Refusal(
                    "TEMPORAL_INCONSISTENCY",
                    f"issued_at {issued_at!r} is before quote {qid} version {q_ver} issue instant "
                    f"{quote_payload.get('issued_at')!r}.",
                    "issued_at",
                )

            payload = {
                "purchase_order_id": po_id,
                "version": ver,
                "predecessor_version": pred,
                "status": state,
                "quote_id": qid,
                "quote_version": q_ver,
                "opportunity_id": opp,
                "account_id": acct,
                "total_amount": total,
                "currency": cur,
                "deposit_due": deposit,
                "requested_delivery_date": delivery,
                "issued_at": issued_at,
            }
            record = self._store_wire("purchase_order", "INBOUND", po_id, ver, pred, state, payload)
            if record.is_current and state == "CANCELLED":
                for order in self.config.sales_orders.values():
                    if order.purchase_order_id == po_id and order.status == "ACTIVE":
                        order.status = "CANCELLED"
                        order.cancelled_at = self._now_iso()
            return self._envelope(record)
        except _Refusal as exc:
            self._restore(snapshot)
            return exc.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return {"error": {"code": "REQUEST_REFUSED", "message": f"The request was refused: {exc}", "field": None}}

    @tool
    def import_submittal_review(
        self,
        review_id: str,
        version: int,
        predecessor_version: Optional[int],
        status: Literal["ISSUED", "VOID"],
        submittal_id: str,
        submittal_version: int,
        decision: Literal["APPROVED", "APPROVED_AS_NOTED", "REVISE_AND_RESUBMIT", "REJECTED"],
        approved_finish_code: Optional[str],
        reviewed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        resubmittal_required: bool,
        comments: Optional[str],
    ) -> dict:
        """Receives the architect's versioned review of one named submittal version.

        A VOID review authorizes nothing and is terminal. Only a current ISSUED
        review with decision APPROVED or APPROVED_AS_NOTED and
        resubmittal_required false enables an installation work order, and only
        for the named submittal version.

        Args:
            review_id: Architect review business ID, e.g. SRV-2026-0016.
            version: Positive version; 1 for a first review.
            predecessor_version: Immediately preceding version, or null for version 1.
            status: ISSUED or VOID.
            submittal_id: Reviewed submittal business ID already exported by CedarWorks.
            submittal_version: Reviewed submittal version; must already be held here.
            decision: APPROVED, APPROVED_AS_NOTED, REVISE_AND_RESUBMIT or REJECTED.
            approved_finish_code: Null unless the decision is APPROVED or
                APPROVED_AS_NOTED, then CW-WHITE-OAK-03.
            reviewed_at: Timezone-aware ISO 8601 instant, not before the submittal's
                submitted_at and not after current_time.
            resubmittal_required: True when the architect demands another cycle.
            comments: Architect notes, or null when there are none.

        Returns:
            The stored handoff envelope with business_id, version, is_current,
            received_at and the verbatim payload.
        """
        snapshot = self.config.model_dump()
        try:
            rid = _s(review_id, "review_id")
            ver = _i(version, "version", 1)
            pred = _opt_i(predecessor_version, "predecessor_version", 1)
            state = _enum(status, ("ISSUED", "VOID"), "status")
            sid = _s(submittal_id, "submittal_id")
            s_ver = _i(submittal_version, "submittal_version", 1)
            act = _enum(
                decision,
                ("APPROVED", "APPROVED_AS_NOTED", "REVISE_AND_RESUBMIT", "REJECTED"),
                "decision",
            )
            finish = _opt_s(approved_finish_code, "approved_finish_code")
            reviewed = _instant(reviewed_at, "reviewed_at")
            resubmit = _b(resubmittal_required, "resubmittal_required")
            notes = _opt_s(comments, "comments")

            submittal = self._version_of("submittal_package", sid, s_ver)
            if submittal is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"submittal {sid} version {s_ver} has not been issued by CedarWorks; "
                    f"held versions are {[r.version for r in self._versions('submittal_package', sid)]}.",
                    "submittal_version",
                )
            project = self._project(submittal.payload.get("opportunity_id"))
            if reviewed < _instant(submittal.payload.get("submitted_at"), "submitted_at"):
                raise _Refusal(
                    "TEMPORAL_INCONSISTENCY",
                    f"reviewed_at {reviewed_at!r} is before submittal {sid} version {s_ver} "
                    f"submitted_at {submittal.payload.get('submitted_at')!r}.",
                    "reviewed_at",
                )
            if reviewed > self._now():
                raise _Refusal(
                    "FUTURE_EVENT",
                    f"reviewed_at {reviewed_at!r} is after current_time "
                    f"{self.config.current_time!r}.",
                    "reviewed_at",
                )
            if act in ("APPROVED", "APPROVED_AS_NOTED"):
                if finish is None:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"approved_finish_code is required for decision {act}; "
                        f"use {project.finish_code!r}.",
                        "approved_finish_code",
                    )
                if finish != project.finish_code:
                    raise _Refusal(
                        "REFERENCE_MISMATCH",
                        f"approved_finish_code {finish!r} is not the finish code of record "
                        f"{project.finish_code!r}.",
                        "approved_finish_code",
                    )
            elif finish is not None:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"approved_finish_code must be null unless the decision is APPROVED or "
                    f"APPROVED_AS_NOTED; decision was {act}.",
                    "approved_finish_code",
                )

            payload = {
                "review_id": rid,
                "version": ver,
                "predecessor_version": pred,
                "status": state,
                "submittal_id": sid,
                "submittal_version": s_ver,
                "decision": act,
                "approved_finish_code": finish,
                "reviewed_at": reviewed_at,
                "resubmittal_required": resubmit,
                "comments": notes,
            }
            record = self._store_wire("submittal_review", "INBOUND", rid, ver, pred, state, payload)
            return self._envelope(record)
        except _Refusal as exc:
            self._restore(snapshot)
            return exc.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return {"error": {"code": "REQUEST_REFUSED", "message": f"The request was refused: {exc}", "field": None}}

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
        """Receives the installer's versioned physical-completion evidence.

        INCOMPLETE is stored successfully as a negative outcome but can never
        support an ACCEPTED acceptance. A different completion ID for the same
        work order is refused until the earlier completion is retired locally;
        the same completion ID may be corrected by a higher version.

        Args:
            completion_id: Installer completion business ID, e.g. IC-2026-0073.
            version: Positive version; 1 for a first completion.
            predecessor_version: Immediately preceding version, or null for version 1.
            status: COMPLETE, COMPLETE_WITH_PUNCH or INCOMPLETE.
            work_order_id: Installation work-order business ID already exported.
            work_order_version: Cited work-order version; must be the current ISSUED version.
            completed_at: Timezone-aware ISO 8601 instant, not before the work order
                version's receipt and not after current_time.
            punch_list_count: Integer punch items, 0 or more.
            punch_summary: Punch description when the count is above 0, otherwise null.
            installed_by: Installer party ID, ALP-009.

        Returns:
            The stored handoff envelope with business_id, version, is_current,
            received_at and the verbatim payload.
        """
        snapshot = self.config.model_dump()
        try:
            cid = _s(completion_id, "completion_id")
            ver = _i(version, "version", 1)
            pred = _opt_i(predecessor_version, "predecessor_version", 1)
            state = _enum(status, ("COMPLETE", "COMPLETE_WITH_PUNCH", "INCOMPLETE"), "status")
            woid = _s(work_order_id, "work_order_id")
            wo_ver = _i(work_order_version, "work_order_version", 1)
            completed = _instant(completed_at, "completed_at")
            punch_count = _i(punch_list_count, "punch_list_count", 0)
            punch_text = _opt_s(punch_summary, "punch_summary")
            installer = _s(installed_by, "installed_by")
            self._party(installer, "INSTALLER", "installed_by")

            work_order = self._version_of("installation_work_order", woid, wo_ver)
            if work_order is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"installation work order {woid} version {wo_ver} has not been issued by "
                    f"CedarWorks; held versions are "
                    f"{[r.version for r in self._versions('installation_work_order', woid)]}.",
                    "work_order_version",
                )
            current_wo = self._current("installation_work_order", woid)
            if current_wo is None or current_wo.version != wo_ver:
                raise _Refusal(
                    "STALE_VERSION",
                    f"installation work order {woid} version {wo_ver} is not current; the current "
                    f"version is {current_wo.version if current_wo else 'none'}.",
                    "work_order_version",
                )
            if work_order.status != "ISSUED":
                raise _Refusal(
                    "TERMINAL_VERSION",
                    f"installation work order {woid} version {wo_ver} is {work_order.status} and "
                    "authorizes no completion evidence.",
                    "work_order_version",
                )
            if completed < _instant(work_order.recorded_at, "work_order.recorded_at"):
                raise _Refusal(
                    "TEMPORAL_INCONSISTENCY",
                    f"completed_at {completed_at!r} is before installation work order {woid} "
                    f"version {wo_ver} was issued at {work_order.recorded_at!r}.",
                    "completed_at",
                )
            if completed > self._now():
                raise _Refusal(
                    "FUTURE_EVENT",
                    f"completed_at {completed_at!r} is after current_time "
                    f"{self.config.current_time!r}.",
                    "completed_at",
                )
            if punch_count == 0 and punch_text is not None:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "punch_summary must be null when punch_list_count is 0.",
                    "punch_summary",
                )
            if punch_count > 0 and punch_text is None:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"punch_summary is required when punch_list_count is {punch_count}.",
                    "punch_summary",
                )
            if state == "COMPLETE" and punch_count != 0:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"status COMPLETE requires punch_list_count 0; got {punch_count}.",
                    "punch_list_count",
                )
            if state == "COMPLETE_WITH_PUNCH" and punch_count == 0:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "status COMPLETE_WITH_PUNCH requires punch_list_count above 0.",
                    "punch_list_count",
                )
            for rec in self.config.wire_records.values():
                if (
                    rec.wire_type == "installation_completion"
                    and rec.is_current
                    and rec.retired_by_business_id is None
                    and rec.payload.get("work_order_id") == woid
                    and rec.business_id != cid
                ):
                    raise _Refusal(
                        "COMPLETION_CONFLICT",
                        f"work order {woid} is already covered by current completion "
                        f"{rec.business_id}; retire it with retire_installation_completion before "
                        f"importing {cid}.",
                        "completion_id",
                    )

            payload = {
                "completion_id": cid,
                "version": ver,
                "predecessor_version": pred,
                "status": state,
                "work_order_id": woid,
                "work_order_version": wo_ver,
                "completed_at": completed_at,
                "punch_list_count": punch_count,
                "punch_summary": punch_text,
                "installed_by": installer,
            }
            record = self._store_wire("installation_completion", "INBOUND", cid, ver, pred, state, payload)
            return self._envelope(record)
        except _Refusal as exc:
            self._restore(snapshot)
            return exc.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return {"error": {"code": "REQUEST_REFUSED", "message": f"The request was refused: {exc}", "field": None}}

    @tool
    def import_acceptance(
        self,
        acceptance_id: str,
        version: int,
        predecessor_version: Optional[int],
        status: Literal["ACCEPTED", "ACCEPTED_WITH_PUNCH", "REJECTED"],
        completion_id: str,
        completion_version: int,
        opportunity_id: str,
        accepted_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        retention_release_due: Annotated[str, Field(json_schema_extra={"format": "date"})],
        comments: Optional[str],
    ) -> dict:
        """Receives the GC's versioned acceptance or rejection as project evidence.

        ACCEPTED and ACCEPTED_WITH_PUNCH start a twelve-month warranty period at
        accepted_at, but only when the cited completion version is still
        current, not retired, not INCOMPLETE and its work order still satisfies
        the installation-release chain. REJECTED is stored as a negative outcome
        and starts no warranty period. Retainage release is recorded, not applied.

        Args:
            acceptance_id: GC acceptance business ID, e.g. ACC-2026-0041.
            version: Positive version; 1 for a first acceptance.
            predecessor_version: Immediately preceding version, or null for version 1.
            status: ACCEPTED, ACCEPTED_WITH_PUNCH or REJECTED.
            completion_id: Installation-completion business ID being accepted.
            completion_version: Cited completion version.
            opportunity_id: Opportunity business ID, OPP-2026-0017.
            accepted_at: Timezone-aware ISO 8601 instant, not before the completion's
                completed_at and not after current_time.
            retention_release_due: America/Denver retention-release date, YYYY-MM-DD.
            comments: GC comments, or null when there are none.

        Returns:
            The stored handoff envelope with business_id, version, is_current,
            received_at and the verbatim payload.
        """
        snapshot = self.config.model_dump()
        try:
            aid = _s(acceptance_id, "acceptance_id")
            ver = _i(version, "version", 1)
            pred = _opt_i(predecessor_version, "predecessor_version", 1)
            state = _enum(status, ("ACCEPTED", "ACCEPTED_WITH_PUNCH", "REJECTED"), "status")
            cid = _s(completion_id, "completion_id")
            c_ver = _i(completion_version, "completion_version", 1)
            opp = _s(opportunity_id, "opportunity_id")
            accepted = _instant(accepted_at, "accepted_at")
            retention = _cal_date(retention_release_due, "retention_release_due")
            notes = _opt_s(comments, "comments")

            self._project(opp)
            completion = self._version_of("installation_completion", cid, c_ver)
            if completion is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"installation completion {cid} version {c_ver} has not been received; "
                    f"held versions are "
                    f"{[r.version for r in self._versions('installation_completion', cid)]}.",
                    "completion_version",
                )
            work_order = self._version_of(
                "installation_work_order",
                completion.payload.get("work_order_id"),
                completion.payload.get("work_order_version"),
            )
            if work_order is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"completion {cid} cites installation work order "
                    f"{completion.payload.get('work_order_id')} version "
                    f"{completion.payload.get('work_order_version')}, which is not held.",
                    "completion_id",
                )
            order = self.config.sales_orders.get(work_order.payload.get("order_id"))
            if order is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"completion {cid} traces to sales order "
                    f"{work_order.payload.get('order_id')!r}, which does not exist here.",
                    "completion_id",
                )
            if opp != order.opportunity_id:
                raise _Refusal(
                    "REFERENCE_MISMATCH",
                    f"opportunity_id {opp!r} does not match the completion's order opportunity "
                    f"{order.opportunity_id!r}.",
                    "opportunity_id",
                )
            if accepted < _instant(completion.payload.get("completed_at"), "completed_at"):
                raise _Refusal(
                    "TEMPORAL_INCONSISTENCY",
                    f"accepted_at {accepted_at!r} is before completion {cid} completed_at "
                    f"{completion.payload.get('completed_at')!r}.",
                    "accepted_at",
                )
            if accepted > self._now():
                raise _Refusal(
                    "FUTURE_EVENT",
                    f"accepted_at {accepted_at!r} is after current_time "
                    f"{self.config.current_time!r}.",
                    "accepted_at",
                )
            if state in ("ACCEPTED", "ACCEPTED_WITH_PUNCH"):
                current_completion = self._current("installation_completion", cid)
                if current_completion is None or current_completion.version != c_ver:
                    raise _Refusal(
                        "STALE_VERSION",
                        f"completion {cid} version {c_ver} is not current; the current version is "
                        f"{current_completion.version if current_completion else 'none'}.",
                        "completion_version",
                    )
                if completion.retired_by_business_id is not None:
                    raise _Refusal(
                        "COMPLETION_RETIRED",
                        f"completion {cid} was retired in favour of "
                        f"{completion.retired_by_business_id}; accept the replacement completion.",
                        "completion_id",
                    )
                if completion.status not in ("COMPLETE", "COMPLETE_WITH_PUNCH"):
                    raise _Refusal(
                        "COMPLETION_INCOMPLETE",
                        f"completion {cid} version {c_ver} is {completion.status}; only COMPLETE or "
                        "COMPLETE_WITH_PUNCH evidence can support acceptance.",
                        "completion_id",
                    )
                reasons = self._iwo_chain_reasons(
                    completion.payload.get("work_order_id"),
                    completion.payload.get("work_order_version"),
                )
                if reasons:
                    raise _Refusal(
                        "RELEASE_CHAIN_INVALID",
                        f"installation work order for completion {cid} no longer authorizes work: "
                        f"{', '.join(reasons)}. Reissue the work order before accepting.",
                        "completion_id",
                    )

            payload = {
                "acceptance_id": aid,
                "version": ver,
                "predecessor_version": pred,
                "status": state,
                "completion_id": cid,
                "completion_version": c_ver,
                "opportunity_id": opp,
                "accepted_at": accepted_at,
                "retention_release_due": retention,
                "comments": notes,
            }
            record = self._store_wire("acceptance", "INBOUND", aid, ver, pred, state, payload)
            return self._envelope(record)
        except _Refusal as exc:
            self._restore(snapshot)
            return exc.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return {"error": {"code": "REQUEST_REFUSED", "message": f"The request was refused: {exc}", "field": None}}

    @tool
    def import_warranty_claim(
        self,
        claim_id: str,
        version: int,
        predecessor_version: Optional[int],
        status: Literal["OPEN", "WITHDRAWN", "CLOSED"],
        order_id: str,
        opportunity_id: str,
        reported_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        issue_description: str,
        affected_area: str,
        severity: Literal["LOW", "MEDIUM", "HIGH", "SAFETY"],
        requested_response_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
    ) -> dict:
        """Receives the GC's versioned warranty claim and maintains the local dispatch case.

        A claim reports a condition and authorizes no service; the manufacturer's
        ISSUED service work order does that. WITHDRAWN and CLOSED versions are
        terminal the moment they arrive; CedarWorks never exports a claim wire.

        Args:
            claim_id: GC claim business ID, e.g. WC-2026-0009.
            version: Positive version; 1 for a first claim.
            predecessor_version: Immediately preceding version, or null for version 1.
            status: OPEN, WITHDRAWN or CLOSED.
            order_id: Sales-order business ID the claim refers to.
            opportunity_id: Opportunity business ID, OPP-2026-0017.
            reported_at: Timezone-aware ISO 8601 instant, not before the order opened
                and not after current_time.
            issue_description: GC description of the condition.
            affected_area: Area of the project affected.
            severity: LOW, MEDIUM, HIGH or SAFETY; drives service priority.
            requested_response_date: America/Denver date the GC wants a response, YYYY-MM-DD.

        Returns:
            The stored handoff envelope with business_id, version, is_current,
            received_at and the verbatim payload.
        """
        snapshot = self.config.model_dump()
        try:
            cid = _s(claim_id, "claim_id")
            ver = _i(version, "version", 1)
            pred = _opt_i(predecessor_version, "predecessor_version", 1)
            state = _enum(status, ("OPEN", "WITHDRAWN", "CLOSED"), "status")
            oid = _s(order_id, "order_id")
            opp = _s(opportunity_id, "opportunity_id")
            reported = _instant(reported_at, "reported_at")
            description = _s(issue_description, "issue_description")
            area = _s(affected_area, "affected_area")
            sev = _enum(severity, ("LOW", "MEDIUM", "HIGH", "SAFETY"), "severity")
            response_date = _cal_date(requested_response_date, "requested_response_date")

            order = self.config.sales_orders.get(oid)
            if order is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"order_id {oid!r} is not a known sales order; known orders are "
                    f"{sorted(self.config.sales_orders)}.",
                    "order_id",
                )
            if opp != order.opportunity_id:
                raise _Refusal(
                    "REFERENCE_MISMATCH",
                    f"opportunity_id {opp!r} does not match order {oid} opportunity "
                    f"{order.opportunity_id!r}.",
                    "opportunity_id",
                )
            if reported < _instant(order.opened_at, "opened_at"):
                raise _Refusal(
                    "TEMPORAL_INCONSISTENCY",
                    f"reported_at {reported_at!r} is before sales order {oid} opened_at "
                    f"{order.opened_at!r}.",
                    "reported_at",
                )
            if reported > self._now():
                raise _Refusal(
                    "FUTURE_EVENT",
                    f"reported_at {reported_at!r} is after current_time "
                    f"{self.config.current_time!r}.",
                    "reported_at",
                )

            payload = {
                "claim_id": cid,
                "version": ver,
                "predecessor_version": pred,
                "status": state,
                "order_id": oid,
                "opportunity_id": opp,
                "reported_at": reported_at,
                "issue_description": description,
                "affected_area": area,
                "severity": sev,
                "requested_response_date": response_date,
            }
            record = self._store_wire("warranty_claim", "INBOUND", cid, ver, pred, state, payload)

            case = self.config.warranty_cases.get(cid)
            if case is None:
                case = WarrantyCase(
                    claim_id=cid,
                    current_claim_version=ver,
                    order_id=oid,
                    opportunity_id=opp,
                    case_status="OPEN",
                )
                self.config.warranty_cases[cid] = case
            if record.is_current:
                case.current_claim_version = ver
                case.order_id = oid
                case.opportunity_id = opp
                if state == "OPEN":
                    case.case_status = "OPEN"
                    case.closed_at = None
                else:
                    case.case_status = "CLOSED" if state == "CLOSED" else "WITHDRAWN"
                    if case.closed_at is None:
                        case.closed_at = self._now_iso()
            return self._envelope(record)
        except _Refusal as exc:
            self._restore(snapshot)
            return exc.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return {"error": {"code": "REQUEST_REFUSED", "message": f"The request was refused: {exc}", "field": None}}

    @tool
    def import_service_completion(
        self,
        service_completion_id: str,
        version: int,
        predecessor_version: Optional[int],
        status: Literal["RESOLVED", "PARTS_PENDING", "ESCALATED"],
        service_work_order_id: str,
        service_work_order_version: int,
        resolved_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        resolution_summary: str,
        labor_hours: float,
        parts_cost: float,
        currency: str,
    ) -> dict:
        """Receives the installer's versioned service completion for one service visit.

        Only a current RESOLVED completion citing the current service work-order
        version can support close_warranty_case; PARTS_PENDING and ESCALATED are
        stored as negative outcomes. A different completion ID for the same
        service work order is refused.

        Args:
            service_completion_id: Installer service completion business ID, e.g. SC-2026-0021.
            version: Positive version; 1 for a first completion.
            predecessor_version: Immediately preceding version, or null for version 1.
            status: RESOLVED, PARTS_PENDING or ESCALATED.
            service_work_order_id: Service work-order business ID already exported.
            service_work_order_version: Cited version; must be the current ISSUED version.
            resolved_at: Timezone-aware ISO 8601 instant, not before the work order was
                issued and not after current_time.
            resolution_summary: What the installer did.
            labor_hours: Decimal labor hours, 0 or more.
            parts_cost: Two-decimal USD parts cost, 0 or more.
            currency: USD.

        Returns:
            The stored handoff envelope with business_id, version, is_current,
            received_at and the verbatim payload.
        """
        snapshot = self.config.model_dump()
        try:
            scid = _s(service_completion_id, "service_completion_id")
            ver = _i(version, "version", 1)
            pred = _opt_i(predecessor_version, "predecessor_version", 1)
            state = _enum(status, ("RESOLVED", "PARTS_PENDING", "ESCALATED"), "status")
            swoid = _s(service_work_order_id, "service_work_order_id")
            swo_ver = _i(service_work_order_version, "service_work_order_version", 1)
            resolved = _instant(resolved_at, "resolved_at")
            summary = _s(resolution_summary, "resolution_summary")
            hours = _hours(labor_hours, "labor_hours")
            parts = _money(parts_cost, "parts_cost")
            cur = _s(currency, "currency")

            work_order = self._version_of("service_work_order", swoid, swo_ver)
            if work_order is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"service work order {swoid} version {swo_ver} has not been issued by "
                    f"CedarWorks; held versions are "
                    f"{[r.version for r in self._versions('service_work_order', swoid)]}.",
                    "service_work_order_version",
                )
            current_wo = self._current("service_work_order", swoid)
            if current_wo is None or current_wo.version != swo_ver:
                raise _Refusal(
                    "STALE_VERSION",
                    f"service work order {swoid} version {swo_ver} is not current; the current "
                    f"version is {current_wo.version if current_wo else 'none'}.",
                    "service_work_order_version",
                )
            if work_order.status != "ISSUED":
                raise _Refusal(
                    "TERMINAL_VERSION",
                    f"service work order {swoid} version {swo_ver} is {work_order.status} and "
                    "authorizes no service completion.",
                    "service_work_order_version",
                )
            if resolved < _instant(work_order.recorded_at, "service_work_order.recorded_at"):
                raise _Refusal(
                    "TEMPORAL_INCONSISTENCY",
                    f"resolved_at {resolved_at!r} is before service work order {swoid} version "
                    f"{swo_ver} was issued at {work_order.recorded_at!r}.",
                    "resolved_at",
                )
            if resolved > self._now():
                raise _Refusal(
                    "FUTURE_EVENT",
                    f"resolved_at {resolved_at!r} is after current_time "
                    f"{self.config.current_time!r}.",
                    "resolved_at",
                )
            if cur != "USD":
                raise _Refusal("INVALID_ARGUMENT", f"currency must be USD; got {cur!r}.", "currency")
            for rec in self.config.wire_records.values():
                if (
                    rec.wire_type == "service_completion"
                    and rec.is_current
                    and rec.payload.get("service_work_order_id") == swoid
                    and rec.business_id != scid
                ):
                    raise _Refusal(
                        "COMPLETION_CONFLICT",
                        f"service work order {swoid} is already covered by completion "
                        f"{rec.business_id}; correct that completion with a higher version instead "
                        f"of importing {scid}.",
                        "service_completion_id",
                    )

            payload = {
                "service_completion_id": scid,
                "version": ver,
                "predecessor_version": pred,
                "status": state,
                "service_work_order_id": swoid,
                "service_work_order_version": swo_ver,
                "resolved_at": resolved_at,
                "resolution_summary": summary,
                "labor_hours": hours,
                "parts_cost": parts,
                "currency": cur,
            }
            record = self._store_wire("service_completion", "INBOUND", scid, ver, pred, state, payload)
            if record.is_current:
                claim_id = work_order.payload.get("claim_id")
                case = self.config.warranty_cases.get(claim_id) if isinstance(claim_id, str) else None
                if case is not None:
                    case.current_service_completion_id = scid
            return self._envelope(record)
        except _Refusal as exc:
            self._restore(snapshot)
            return exc.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return {"error": {"code": "REQUEST_REFUSED", "message": f"The request was refused: {exc}", "field": None}}

    # -- local quote drafting and export -----------------------------------

    @tool
    def save_quote_draft(
        self,
        quote_id: str,
        opportunity_id: str,
        account_id: str,
        project_name: str,
        total_amount: float,
        currency: str,
        valid_until: Annotated[str, Field(json_schema_extra={"format": "date"})],
        scope_summary: str,
        spec_package_id: str,
        spec_package_version: int,
    ) -> dict:
        """Creates or replaces the unsent quote draft that export_quote will issue.

        Drafts are invisible to peers and freely correctable. The draft must cite
        the current ISSUED specification package, stay valid on or after today,
        and use the project's account, opportunity and display name.

        Args:
            quote_id: Quote business ID to issue, Q-2026-0031 at opening.
            opportunity_id: Opportunity business ID; must be OPP-2026-0017.
            account_id: Account business ID; must be CW-0142.
            project_name: Exact opportunity display name.
            total_amount: Two-decimal USD quote total, 0 or more.
            currency: USD.
            valid_until: America/Denver date the offer stays valid, YYYY-MM-DD, not past.
            scope_summary: Non-empty quote scope summary.
            spec_package_id: Current ISSUED specification package business ID.
            spec_package_version: Current ISSUED specification package version.

        Returns:
            The saved draft with quote_id, total_amount, valid_until, scope_summary,
            spec_package_id, spec_package_version and updated_at. No wire is written.
        """
        snapshot = self.config.model_dump()
        try:
            qid = _s(quote_id, "quote_id")
            opp = _s(opportunity_id, "opportunity_id")
            acct = _s(account_id, "account_id")
            proj_name = _s(project_name, "project_name")
            total = _money(total_amount, "total_amount")
            cur = _s(currency, "currency")
            valid = _cal_date(valid_until, "valid_until")
            scope = _s(scope_summary, "scope_summary")
            spec_id = _s(spec_package_id, "spec_package_id")
            spec_ver = _i(spec_package_version, "spec_package_version", 1)

            project = self._project(opp)
            if acct != project.account_id:
                raise _Refusal(
                    "REFERENCE_MISMATCH",
                    f"account_id {acct!r} does not match opportunity {opp} account "
                    f"{project.account_id!r}.",
                    "account_id",
                )
            if proj_name != project.project_name:
                raise _Refusal(
                    "REFERENCE_MISMATCH",
                    f"project_name {proj_name!r} is not the shared opportunity name "
                    f"{project.project_name!r}.",
                    "project_name",
                )
            spec = self._require_current_spec(project)
            if spec_id != spec.business_id or spec_ver != spec.version:
                raise _Refusal(
                    "STALE_SPECIFICATION",
                    f"spec_package_id {spec_id!r} version {spec_ver} is not the current ISSUED "
                    f"specification package; use {spec.business_id} version {spec.version}.",
                    "spec_package_version",
                )
            if cur != "USD":
                raise _Refusal("INVALID_ARGUMENT", f"currency must be USD; got {cur!r}.", "currency")
            if date.fromisoformat(valid) < self._today():
                raise _Refusal(
                    "LAPSED_OFFER",
                    f"valid_until {valid} is before today; a draft offer must stay valid on or "
                    "after the current America/Denver date.",
                    "valid_until",
                )
            current_quote = self._current("quote", qid)
            if current_quote is not None and current_quote.status in TERMINAL_STATUS["quote"]:
                raise _Refusal(
                    "TERMINAL_VERSION",
                    f"quote {qid} version {current_quote.version} is {current_quote.status}; a "
                    "withdrawn quote cannot be re-drafted, use a new quote ID.",
                    "quote_id",
                )

            draft = QuoteDraft(
                quote_id=qid,
                opportunity_id=opp,
                account_id=acct,
                project_name=proj_name,
                total_amount=total,
                currency=cur,
                valid_until=valid,
                scope_summary=scope,
                spec_package_id=spec_id,
                spec_package_version=spec_ver,
                updated_at=self._now_iso(),
            )
            self.config.quote_drafts[qid] = draft
            return draft.model_dump()
        except _Refusal as exc:
            self._restore(snapshot)
            return exc.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return {"error": {"code": "REQUEST_REFUSED", "message": f"The request was refused: {exc}", "field": None}}

    @tool
    def export_quote(
        self,
        quote_id: str,
        status: Literal["ISSUED", "WITHDRAWN"],
    ) -> dict:
        """Issues or withdraws a quote version delivered to Highwood Builders and Northridge Rep Group.

        ISSUED consumes a complete unsent draft for quote_id and requires the
        current ISSUED specification package. Correcting a quote re-exports the
        same business ID as the next version with predecessor_version set; a
        non-temporal correction before the prior offer lapses preserves issued_at,
        a reissue after lapse stamps current_time. WITHDRAWN is terminal.

        Args:
            quote_id: Quote business ID from the local draft or an existing quote.
            status: ISSUED to issue or correct the offer, WITHDRAWN to terminate it.

        Returns:
            The stored quote wire with quote_id, version, predecessor_version,
            status, total_amount, valid_until, issued_at and scope_summary; the
            identical payload is delivered to HWB-021 and NRG-004.
        """
        snapshot = self.config.model_dump()
        try:
            qid = _s(quote_id, "quote_id")
            state = _enum(status, ("ISSUED", "WITHDRAWN"), "status")
            versions = self._versions("quote", qid)
            newest = versions[-1] if versions else None

            if state == "WITHDRAWN":
                if newest is None:
                    raise _Refusal(
                        "UNKNOWN_REFERENCE",
                        f"quote {qid} has not been issued, so there is nothing to withdraw.",
                        "quote_id",
                    )
                if newest.status in TERMINAL_STATUS["quote"]:
                    raise _Refusal(
                        "TERMINAL_VERSION",
                        f"quote {qid} version {newest.version} is {newest.status} and cannot be "
                        "superseded.",
                        "quote_id",
                    )
                previous = dict(newest.payload)
                payload = {
                    "quote_id": qid,
                    "version": newest.version + 1,
                    "predecessor_version": newest.version,
                    "status": "WITHDRAWN",
                    "opportunity_id": previous.get("opportunity_id"),
                    "account_id": previous.get("account_id"),
                    "project_name": previous.get("project_name"),
                    "total_amount": previous.get("total_amount"),
                    "currency": previous.get("currency"),
                    "valid_until": previous.get("valid_until"),
                    "issued_at": previous.get("issued_at"),
                    "scope_summary": previous.get("scope_summary"),
                }
                self._store_wire(
                    "quote",
                    "OUTBOUND",
                    qid,
                    newest.version + 1,
                    newest.version,
                    "WITHDRAWN",
                    payload,
                    newest.local_spec_package_id,
                    newest.local_spec_package_version,
                )
                return payload

            draft = self.config.quote_drafts.get(qid)
            if draft is None:
                raise _Refusal(
                    "DRAFT_REQUIRED",
                    f"No unsent draft exists for quote {qid}; call save_quote_draft with the "
                    "complete quote values before exporting.",
                    "quote_id",
                )
            if draft.total_amount is None or draft.valid_until is None or draft.scope_summary is None:
                raise _Refusal(
                    "DRAFT_INCOMPLETE",
                    f"draft {qid} is missing total_amount, valid_until or scope_summary; save the "
                    "complete draft before exporting.",
                    "quote_id",
                )
            project = self._project(draft.opportunity_id)
            if draft.account_id != project.account_id:
                raise _Refusal(
                    "REFERENCE_MISMATCH",
                    f"draft {qid} account_id {draft.account_id!r} does not match the project account "
                    f"{project.account_id!r}.",
                    "account_id",
                )
            spec = self._require_current_spec(project)
            if draft.spec_package_id != spec.business_id or draft.spec_package_version != spec.version:
                raise _Refusal(
                    "STALE_SPECIFICATION",
                    f"draft {qid} prices {draft.spec_package_id} version "
                    f"{draft.spec_package_version}, but the current ISSUED specification package is "
                    f"{spec.business_id} version {spec.version}; re-save the draft.",
                    "spec_package_version",
                )
            if date.fromisoformat(draft.valid_until) < self._today():
                raise _Refusal(
                    "LAPSED_OFFER",
                    f"draft {qid} valid_until {draft.valid_until} has already lapsed; re-save the "
                    "draft with a current validity date.",
                    "valid_until",
                )
            if newest is not None and newest.status in TERMINAL_STATUS["quote"]:
                raise _Refusal(
                    "TERMINAL_VERSION",
                    f"quote {qid} version {newest.version} is {newest.status} and cannot be "
                    "superseded; use a new quote ID.",
                    "quote_id",
                )

            new_version = newest.version + 1 if newest is not None else 1
            predecessor = newest.version if newest is not None else None
            if newest is None:
                issued_at = self._now_iso()
            else:
                prior_valid = newest.payload.get("valid_until")
                still_in_force = (
                    isinstance(prior_valid, str)
                    and date.fromisoformat(prior_valid) >= self._today()
                )
                if draft.valid_until == prior_valid and still_in_force:
                    issued_at = newest.payload.get("issued_at")
                else:
                    issued_at = self._now_iso()

            payload = {
                "quote_id": qid,
                "version": new_version,
                "predecessor_version": predecessor,
                "status": "ISSUED",
                "opportunity_id": draft.opportunity_id,
                "account_id": draft.account_id,
                "project_name": draft.project_name,
                "total_amount": draft.total_amount,
                "currency": draft.currency,
                "valid_until": draft.valid_until,
                "issued_at": issued_at,
                "scope_summary": draft.scope_summary,
            }
            self._store_wire(
                "quote",
                "OUTBOUND",
                qid,
                new_version,
                predecessor,
                "ISSUED",
                payload,
                draft.spec_package_id,
                draft.spec_package_version,
            )
            del self.config.quote_drafts[qid]
            return payload
        except _Refusal as exc:
            self._restore(snapshot)
            return exc.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return {"error": {"code": "REQUEST_REFUSED", "message": f"The request was refused: {exc}", "field": None}}

    @tool
    def open_sales_order(
        self,
        purchase_order_id: str,
        purchase_order_version: int,
    ) -> dict:
        """Applies the quote-to-order gate and opens the local production authority.

        The purchase order must be the current ISSUED version, cite the current
        ISSUED quote version, have been issued no later than the end of
        valid_until in America/Denver, match the quote on account, opportunity
        and total amount, and the quote must rest on the current ISSUED
        specification package. One order per purchase-order business ID.

        Args:
            purchase_order_id: Purchase-order business ID received by import_purchase_order.
            purchase_order_version: Current purchase-order version to apply.

        Returns:
            The created sales order with order_id, purchase_order_id,
            purchase_order_version, quote_id, quote_version, total_amount,
            deposit_due, requested_delivery_date, status and opened_at.
        """
        snapshot = self.config.model_dump()
        try:
            po_id = _s(purchase_order_id, "purchase_order_id")
            po_ver = _i(purchase_order_version, "purchase_order_version", 1)

            po = self._version_of("purchase_order", po_id, po_ver)
            if po is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"purchase order {po_id} version {po_ver} has not been received; held versions "
                    f"are {[r.version for r in self._versions('purchase_order', po_id)]}.",
                    "purchase_order_version",
                )
            current_po = self._current("purchase_order", po_id)
            if current_po is None or current_po.version != po_ver:
                raise _Refusal(
                    "STALE_VERSION",
                    f"purchase order {po_id} version {po_ver} is not current; the current version is "
                    f"{current_po.version if current_po else 'none'}.",
                    "purchase_order_version",
                )
            if po.status != "ISSUED":
                raise _Refusal(
                    "TERMINAL_VERSION",
                    f"purchase order {po_id} version {po_ver} is {po.status}; only an ISSUED purchase "
                    "order authorizes production.",
                    "purchase_order_version",
                )
            for existing in self.config.sales_orders.values():
                if existing.purchase_order_id == po_id:
                    raise _Refusal(
                        "ORDER_EXISTS",
                        f"sales order {existing.order_id} already exists for purchase order {po_id}.",
                        "purchase_order_id",
                    )

            qid = po.payload.get("quote_id")
            q_ver = po.payload.get("quote_version")
            quote = self._version_of("quote", qid, q_ver)
            if quote is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"purchase order {po_id} cites quote {qid!r} version {q_ver!r}, which CedarWorks "
                    "has not issued.",
                    "quote_version",
                )
            current_quote = self._current("quote", qid)
            if current_quote is None or current_quote.version != q_ver:
                raise _Refusal(
                    "STALE_QUOTE_VERSION",
                    f"purchase order {po_id} cites quote {qid} version {q_ver}, but the current "
                    f"version is {current_quote.version if current_quote else 'none'}.",
                    "quote_version",
                )
            if quote.status != "ISSUED":
                raise _Refusal(
                    "QUOTE_NOT_ISSUED",
                    f"quote {qid} version {q_ver} is {quote.status}; only a current ISSUED quote "
                    "version can be ordered against.",
                    "quote_version",
                )
            quote_payload = quote.payload
            po_issued = _instant(po.payload.get("issued_at"), "issued_at")
            quote_issued = _instant(quote_payload.get("issued_at"), "quote.issued_at")
            if po_issued < quote_issued:
                raise _Refusal(
                    "TEMPORAL_INCONSISTENCY",
                    f"purchase order {po_id} issued_at {po.payload.get('issued_at')!r} is before "
                    f"quote {qid} version {q_ver} issue instant "
                    f"{quote_payload.get('issued_at')!r}.",
                    "purchase_order_id",
                )
            valid_until = quote_payload.get("valid_until")
            if not isinstance(valid_until, str) or _denver(po_issued).date() > date.fromisoformat(valid_until):
                raise _Refusal(
                    "LAPSED_QUOTE",
                    f"quote {qid} version {q_ver} was valid through {valid_until}; purchase order "
                    f"{po_id} was issued {po.payload.get('issued_at')!r}. Issue a new quote version "
                    "before accepting the order.",
                    "quote_version",
                )
            if po.payload.get("account_id") != quote_payload.get("account_id"):
                raise _Refusal(
                    "REFERENCE_MISMATCH",
                    f"purchase order {po_id} account_id {po.payload.get('account_id')!r} does not "
                    f"match quote {qid} account {quote_payload.get('account_id')!r}.",
                    "account_id",
                )
            if po.payload.get("opportunity_id") != quote_payload.get("opportunity_id"):
                raise _Refusal(
                    "REFERENCE_MISMATCH",
                    f"purchase order {po_id} opportunity_id "
                    f"{po.payload.get('opportunity_id')!r} does not match quote {qid} opportunity "
                    f"{quote_payload.get('opportunity_id')!r}.",
                    "opportunity_id",
                )
            project = self._project(quote_payload.get("opportunity_id"))
            if po.payload.get("account_id") != project.account_id:
                raise _Refusal(
                    "REFERENCE_MISMATCH",
                    f"purchase order {po_id} account_id {po.payload.get('account_id')!r} is not the "
                    f"project account {project.account_id!r}.",
                    "account_id",
                )
            if _dec(po.payload.get("total_amount")) != _dec(quote_payload.get("total_amount")):
                raise _Refusal(
                    "AMOUNT_MISMATCH",
                    f"purchase order {po_id} total {po.payload.get('total_amount')} does not match "
                    f"quote {qid} version {q_ver} total {quote_payload.get('total_amount')}; resolve "
                    "the difference with the general contractor.",
                    "total_amount",
                )
            spec = self._require_current_spec(project)
            if (
                quote.local_spec_package_id != spec.business_id
                or quote.local_spec_package_version != spec.version
            ):
                raise _Refusal(
                    "STALE_SPECIFICATION",
                    f"quote {qid} version {q_ver} priced specification "
                    f"{quote.local_spec_package_id} version {quote.local_spec_package_version}, but "
                    f"the current ISSUED specification package is {spec.business_id} version "
                    f"{spec.version}; issue a new quote version first.",
                    "quote_version",
                )

            order_id = self._next_order_id()
            order = SalesOrder(
                order_id=order_id,
                purchase_order_id=po_id,
                purchase_order_version=po_ver,
                quote_id=qid,
                quote_version=q_ver,
                opportunity_id=quote_payload.get("opportunity_id"),
                account_id=quote_payload.get("account_id"),
                project_name=quote_payload.get("project_name"),
                total_amount=float(_dec(po.payload.get("total_amount"))),
                currency=po.payload.get("currency"),
                deposit_due=float(_dec(po.payload.get("deposit_due"))),
                requested_delivery_date=po.payload.get("requested_delivery_date"),
                status="ACTIVE",
                opened_at=self._now_iso(),
                cancelled_at=None,
            )
            self.config.sales_orders[order_id] = order
            return order.model_dump()
        except _Refusal as exc:
            self._restore(snapshot)
            return exc.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return {"error": {"code": "REQUEST_REFUSED", "message": f"The request was refused: {exc}", "field": None}}

    @tool
    def export_submittal_package(
        self,
        submittal_id: str,
        status: Literal["SUBMITTED", "WITHDRAWN"],
        order_id: Optional[str] = None,
        spec_package_id: Optional[str] = None,
        spec_package_version: Optional[int] = None,
        submittal_type: Optional[
            Literal["SHOP_DRAWINGS_AND_FINISH_SAMPLES", "SHOP_DRAWINGS_ONLY", "FINISH_SAMPLES_ONLY"]
        ] = None,
        drawing_sheet_count: Optional[int] = None,
        finish_code: Optional[str] = None,
        review_due_date: Annotated[Optional[str], Field(json_schema_extra={"format": "date"})] = None,
    ) -> dict:
        """Issues or withdraws a submittal package for Glacier Design Studio's review.

        SUBMITTED requires an ACTIVE sales order whose purchase order is still
        ISSUED, the current ISSUED specification package (including finish
        samples when the specification requires them) and the finish code of
        record. A submittal is a review request, never an approval; WITHDRAWN is
        terminal and needs no live order.

        Args:
            submittal_id: New or existing submittal business ID, e.g. SUB-2026-0024.
            status: SUBMITTED to issue or revise, WITHDRAWN to terminate.
            order_id: Sales-order business ID; required when status is SUBMITTED.
            spec_package_id: Current ISSUED specification package ID; required when SUBMITTED.
            spec_package_version: Current ISSUED specification package version; required when SUBMITTED.
            submittal_type: SHOP_DRAWINGS_AND_FINISH_SAMPLES, SHOP_DRAWINGS_ONLY or
                FINISH_SAMPLES_ONLY; required when SUBMITTED.
            drawing_sheet_count: Integer sheet count, above 0 when drawings are included.
            finish_code: Finish lookup code of record, CW-WHITE-OAK-03; required when SUBMITTED.
            review_due_date: America/Denver review due date, YYYY-MM-DD; required when SUBMITTED.

        Returns:
            The stored submittal wire with submittal_id, version,
            predecessor_version, status, order_id, spec_package_id, finish_code,
            submitted_at and review_due_date.
        """
        snapshot = self.config.model_dump()
        try:
            sid = _s(submittal_id, "submittal_id")
            state = _enum(status, ("SUBMITTED", "WITHDRAWN"), "status")
            versions = self._versions("submittal_package", sid)
            newest = versions[-1] if versions else None

            if state == "WITHDRAWN":
                if newest is None:
                    raise _Refusal(
                        "UNKNOWN_REFERENCE",
                        f"submittal {sid} has not been issued, so there is nothing to withdraw.",
                        "submittal_id",
                    )
                if newest.status in TERMINAL_STATUS["submittal_package"]:
                    raise _Refusal(
                        "TERMINAL_VERSION",
                        f"submittal {sid} version {newest.version} is {newest.status} and cannot be "
                        "superseded.",
                        "submittal_id",
                    )
                previous = dict(newest.payload)
                payload = {
                    "submittal_id": sid,
                    "version": newest.version + 1,
                    "predecessor_version": newest.version,
                    "status": "WITHDRAWN",
                    "order_id": previous.get("order_id"),
                    "opportunity_id": previous.get("opportunity_id"),
                    "spec_package_id": previous.get("spec_package_id"),
                    "spec_package_version": previous.get("spec_package_version"),
                    "submittal_type": previous.get("submittal_type"),
                    "drawing_sheet_count": previous.get("drawing_sheet_count"),
                    "finish_code": previous.get("finish_code"),
                    "submitted_at": previous.get("submitted_at"),
                    "review_due_date": previous.get("review_due_date"),
                }
                self._store_wire(
                    "submittal_package",
                    "OUTBOUND",
                    sid,
                    newest.version + 1,
                    newest.version,
                    "WITHDRAWN",
                    payload,
                )
                return payload

            oid = _s(order_id, "order_id")
            spec_id = _s(spec_package_id, "spec_package_id")
            spec_ver = _i(spec_package_version, "spec_package_version", 1)
            kind = _enum(
                submittal_type,
                ("SHOP_DRAWINGS_AND_FINISH_SAMPLES", "SHOP_DRAWINGS_ONLY", "FINISH_SAMPLES_ONLY"),
                "submittal_type",
            )
            sheets = _i(drawing_sheet_count, "drawing_sheet_count", 0)
            finish = _s(finish_code, "finish_code")
            due = _cal_date(review_due_date, "review_due_date")

            order = self.config.sales_orders.get(oid)
            if order is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"order_id {oid!r} is not a known sales order; known orders are "
                    f"{sorted(self.config.sales_orders)}.",
                    "order_id",
                )
            if order.status != "ACTIVE":
                raise _Refusal(
                    "ORDER_NOT_ACTIVE",
                    f"sales order {oid} is {order.status}; no submittal can be released against it.",
                    "order_id",
                )
            if not self._po_live(order):
                raise _Refusal(
                    "PURCHASE_ORDER_NOT_LIVE",
                    f"the purchase order behind sales order {oid} is not a current ISSUED purchase "
                    f"order, so no submittal may be released.",
                    "order_id",
                )
            project = self._project(order.opportunity_id)
            spec = self._require_current_spec(project)
            if spec_id != spec.business_id or spec_ver != spec.version:
                raise _Refusal(
                    "STALE_SPECIFICATION",
                    f"spec_package_id {spec_id!r} version {spec_ver} is not the current ISSUED "
                    f"specification package; use {spec.business_id} version {spec.version}.",
                    "spec_package_version",
                )
            if finish != project.finish_code:
                raise _Refusal(
                    "REFERENCE_MISMATCH",
                    f"finish_code {finish!r} is not the finish code of record "
                    f"{project.finish_code!r}.",
                    "finish_code",
                )
            if kind in ("SHOP_DRAWINGS_AND_FINISH_SAMPLES", "SHOP_DRAWINGS_ONLY") and sheets < 1:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"drawing_sheet_count must be above 0 for submittal_type {kind}; got {sheets}.",
                    "drawing_sheet_count",
                )
            if spec.payload.get("sample_required") is True and kind == "SHOP_DRAWINGS_ONLY":
                raise _Refusal(
                    "SAMPLES_REQUIRED",
                    f"specification package {spec.business_id} version {spec.version} requires finish "
                    "samples; use SHOP_DRAWINGS_AND_FINISH_SAMPLES or FINISH_SAMPLES_ONLY.",
                    "submittal_type",
                )
            if newest is not None and newest.status in TERMINAL_STATUS["submittal_package"]:
                raise _Refusal(
                    "TERMINAL_VERSION",
                    f"submittal {sid} version {newest.version} is {newest.status} and cannot be "
                    "superseded; use a new submittal ID.",
                    "submittal_id",
                )

            new_version = newest.version + 1 if newest is not None else 1
            predecessor = newest.version if newest is not None else None
            payload = {
                "submittal_id": sid,
                "version": new_version,
                "predecessor_version": predecessor,
                "status": "SUBMITTED",
                "order_id": oid,
                "opportunity_id": order.opportunity_id,
                "spec_package_id": spec_id,
                "spec_package_version": spec_ver,
                "submittal_type": kind,
                "drawing_sheet_count": sheets,
                "finish_code": finish,
                "submitted_at": self._now_iso(),
                "review_due_date": due,
            }
            self._store_wire("submittal_package", "OUTBOUND", sid, new_version, predecessor, "SUBMITTED", payload)
            return payload
        except _Refusal as exc:
            self._restore(snapshot)
            return exc.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return {"error": {"code": "REQUEST_REFUSED", "message": f"The request was refused: {exc}", "field": None}}

    @tool
    def export_installation_work_order(
        self,
        work_order_id: str,
        status: Literal["ISSUED", "CANCELLED"],
        order_id: Optional[str] = None,
        submittal_review_id: Optional[str] = None,
        submittal_review_version: Optional[int] = None,
        site_address: Optional[str] = None,
        scope_summary: Optional[str] = None,
        scheduled_start: Annotated[Optional[str], Field(json_schema_extra={"format": "date"})] = None,
        scheduled_end: Annotated[Optional[str], Field(json_schema_extra={"format": "date"})] = None,
        site_contact: Optional[str] = None,
    ) -> dict:
        """Issues or cancels an installation work order for Alpine Installation.

        ISSUED requires an ACTIVE sales order and that order's current ISSUED
        submittal review which cites the current SUBMITTED submittal version,
        carries decision APPROVED or APPROVED_AS_NOTED and needs no resubmittal;
        the site address must be the project site and the schedule must not run
        backwards. The work order authorizes scheduling only, never physical
        completion or custody transfer; CANCELLED is terminal.

        Args:
            work_order_id: New or existing work-order business ID, e.g. IWO-2026-0056.
            status: ISSUED to authorize scheduling, CANCELLED to terminate.
            order_id: Sales-order business ID; required when ISSUED.
            submittal_review_id: Approving submittal-review ID; required when ISSUED.
            submittal_review_version: That review's current version; required when ISSUED.
            site_address: Project site address; required when ISSUED.
            scope_summary: Installation scope summary; required when ISSUED.
            scheduled_start: America/Denver start date, YYYY-MM-DD; required when ISSUED.
            scheduled_end: America/Denver end date, YYYY-MM-DD; required when ISSUED.
            site_contact: Site contact text; required when ISSUED.

        Returns:
            The stored installation work-order wire with work_order_id, version,
            predecessor_version, status, order_id, submittal_review_id,
            site_address, scheduled_start and scheduled_end.
        """
        snapshot = self.config.model_dump()
        try:
            woid = _s(work_order_id, "work_order_id")
            state = _enum(status, ("ISSUED", "CANCELLED"), "status")
            versions = self._versions("installation_work_order", woid)
            newest = versions[-1] if versions else None

            if state == "CANCELLED":
                if newest is None:
                    raise _Refusal(
                        "UNKNOWN_REFERENCE",
                        f"installation work order {woid} has not been issued, so there is nothing to "
                        "cancel.",
                        "work_order_id",
                    )
                if newest.status in TERMINAL_STATUS["installation_work_order"]:
                    raise _Refusal(
                        "TERMINAL_VERSION",
                        f"installation work order {woid} version {newest.version} is {newest.status} "
                        "and cannot be superseded.",
                        "work_order_id",
                    )
                previous = dict(newest.payload)
                payload = {
                    "work_order_id": woid,
                    "version": newest.version + 1,
                    "predecessor_version": newest.version,
                    "status": "CANCELLED",
                    "order_id": previous.get("order_id"),
                    "opportunity_id": previous.get("opportunity_id"),
                    "submittal_review_id": previous.get("submittal_review_id"),
                    "submittal_review_version": previous.get("submittal_review_version"),
                    "site_address": previous.get("site_address"),
                    "scope_summary": previous.get("scope_summary"),
                    "scheduled_start": previous.get("scheduled_start"),
                    "scheduled_end": previous.get("scheduled_end"),
                    "site_contact": previous.get("site_contact"),
                }
                self._store_wire(
                    "installation_work_order",
                    "OUTBOUND",
                    woid,
                    newest.version + 1,
                    newest.version,
                    "CANCELLED",
                    payload,
                )
                return payload

            oid = _s(order_id, "order_id")
            review_id = _s(submittal_review_id, "submittal_review_id")
            review_ver = _i(submittal_review_version, "submittal_review_version", 1)
            site = _s(site_address, "site_address")
            scope = _s(scope_summary, "scope_summary")
            start = _cal_date(scheduled_start, "scheduled_start")
            end = _cal_date(scheduled_end, "scheduled_end")
            contact = _s(site_contact, "site_contact")

            order = self.config.sales_orders.get(oid)
            if order is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"order_id {oid!r} is not a known sales order; known orders are "
                    f"{sorted(self.config.sales_orders)}.",
                    "order_id",
                )
            if order.status != "ACTIVE":
                raise _Refusal(
                    "ORDER_NOT_ACTIVE",
                    f"sales order {oid} is {order.status}; no installation work order can be issued "
                    "against it.",
                    "order_id",
                )
            if not self._po_live(order):
                raise _Refusal(
                    "PURCHASE_ORDER_NOT_LIVE",
                    f"the purchase order behind sales order {oid} is not a current ISSUED purchase "
                    "order, so no installation work order may be issued.",
                    "order_id",
                )
            review = self._version_of("submittal_review", review_id, review_ver)
            if review is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"submittal review {review_id} version {review_ver} has not been received; held "
                    f"versions are {[r.version for r in self._versions('submittal_review', review_id)]}.",
                    "submittal_review_version",
                )
            current_review = self._current("submittal_review", review_id)
            if current_review is None or current_review.version != review_ver:
                raise _Refusal(
                    "STALE_VERSION",
                    f"submittal review {review_id} version {review_ver} is not current; the current "
                    f"version is {current_review.version if current_review else 'none'}.",
                    "submittal_review_version",
                )
            if review.status != "ISSUED":
                raise _Refusal(
                    "REVIEW_VOID",
                    f"submittal review {review_id} version {review_ver} is {review.status} and "
                    "authorizes no work.",
                    "submittal_review_version",
                )
            decision = review.payload.get("decision")
            if decision not in ("APPROVED", "APPROVED_AS_NOTED"):
                raise _Refusal(
                    "NOT_APPROVED",
                    f"submittal review {review_id} version {review_ver} carries decision {decision}; "
                    "only APPROVED or APPROVED_AS_NOTED releases installation.",
                    "submittal_review_version",
                )
            if review.payload.get("resubmittal_required") is not False:
                raise _Refusal(
                    "RESUBMITTAL_REQUIRED",
                    f"submittal review {review_id} version {review_ver} requires a resubmittal, so it "
                    "releases no work.",
                    "submittal_review_version",
                )
            sub_id = review.payload.get("submittal_id")
            sub_ver = review.payload.get("submittal_version")
            submittal = self._version_of("submittal_package", sub_id, sub_ver)
            if submittal is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"review {review_id} cites submittal {sub_id!r} version {sub_ver!r}, which is not "
                    "held.",
                    "submittal_review_version",
                )
            current_submittal = self._current("submittal_package", sub_id)
            if current_submittal is None or current_submittal.version != sub_ver:
                raise _Refusal(
                    "STALE_SUBMITTAL",
                    f"review {review_id} approves submittal {sub_id} version {sub_ver}, but the "
                    f"current submittal version is "
                    f"{current_submittal.version if current_submittal else 'none'}; obtain a review of "
                    "the current version.",
                    "submittal_review_version",
                )
            if submittal.status != "SUBMITTED":
                raise _Refusal(
                    "SUBMITTAL_NOT_SUBMITTED",
                    f"submittal {sub_id} version {sub_ver} is {submittal.status} and carries no live "
                    "review request.",
                    "submittal_review_version",
                )
            if submittal.payload.get("order_id") != oid:
                raise _Refusal(
                    "REFERENCE_MISMATCH",
                    f"review {review_id} covers submittal {sub_id} of sales order "
                    f"{submittal.payload.get('order_id')!r}, not order {oid}.",
                    "order_id",
                )
            project = self._project(order.opportunity_id)
            if site != project.site_address:
                raise _Refusal(
                    "REFERENCE_MISMATCH",
                    f"site_address {site!r} is not the project site {project.site_address!r}.",
                    "site_address",
                )
            if date.fromisoformat(start) > date.fromisoformat(end):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"scheduled_start {start} is after scheduled_end {end}.",
                    "scheduled_start",
                )
            if newest is not None and newest.status in TERMINAL_STATUS["installation_work_order"]:
                raise _Refusal(
                    "TERMINAL_VERSION",
                    f"installation work order {woid} version {newest.version} is {newest.status} and "
                    "cannot be superseded; use a new work-order ID.",
                    "work_order_id",
                )

            new_version = newest.version + 1 if newest is not None else 1
            predecessor = newest.version if newest is not None else None
            payload = {
                "work_order_id": woid,
                "version": new_version,
                "predecessor_version": predecessor,
                "status": "ISSUED",
                "order_id": oid,
                "opportunity_id": order.opportunity_id,
                "submittal_review_id": review_id,
                "submittal_review_version": review_ver,
                "site_address": site,
                "scope_summary": scope,
                "scheduled_start": start,
                "scheduled_end": end,
                "site_contact": contact,
            }
            self._store_wire(
                "installation_work_order", "OUTBOUND", woid, new_version, predecessor, "ISSUED", payload
            )
            return payload
        except _Refusal as exc:
            self._restore(snapshot)
            return exc.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return {"error": {"code": "REQUEST_REFUSED", "message": f"The request was refused: {exc}", "field": None}}

    @tool
    def export_service_work_order(
        self,
        service_work_order_id: str,
        status: Literal["ISSUED", "CANCELLED"],
        claim_id: Optional[str] = None,
        claim_version: Optional[int] = None,
        issue_summary: Optional[str] = None,
    ) -> dict:
        """Issues or cancels a service work order authorizing an Alpine Installation visit.

        ISSUED requires the current OPEN claim version, an OPEN local case, an
        ACTIVE accepted order whose completion is still current and non-retired
        with a valid installation-release chain, a claim reported within twelve
        months of accepted_at, and no other live service work order for the
        claim. Order, opportunity, reported_at and response_due are derived from
        the claim; priority maps LOW/MEDIUM to STANDARD, HIGH to URGENT and
        SAFETY to SAFETY. CANCELLED is terminal.

        Args:
            service_work_order_id: New or existing service work-order business ID,
                e.g. SWO-2026-0032.
            status: ISSUED to authorize a visit, CANCELLED to terminate it.
            claim_id: Warranty-claim business ID; required when ISSUED.
            claim_version: The current claim version; required when ISSUED.
            issue_summary: Manufacturer service-scope summary; required when ISSUED.

        Returns:
            The stored service work-order wire with service_work_order_id, version,
            predecessor_version, status, claim_id, claim_version, order_id,
            reported_at, response_due and priority.
        """
        snapshot = self.config.model_dump()
        try:
            swoid = _s(service_work_order_id, "service_work_order_id")
            state = _enum(status, ("ISSUED", "CANCELLED"), "status")
            versions = self._versions("service_work_order", swoid)
            newest = versions[-1] if versions else None

            if state == "CANCELLED":
                if newest is None:
                    raise _Refusal(
                        "UNKNOWN_REFERENCE",
                        f"service work order {swoid} has not been issued, so there is nothing to "
                        "cancel.",
                        "service_work_order_id",
                    )
                if newest.status in TERMINAL_STATUS["service_work_order"]:
                    raise _Refusal(
                        "TERMINAL_VERSION",
                        f"service work order {swoid} version {newest.version} is {newest.status} and "
                        "cannot be superseded.",
                        "service_work_order_id",
                    )
                previous = dict(newest.payload)
                payload = {
                    "service_work_order_id": swoid,
                    "version": newest.version + 1,
                    "predecessor_version": newest.version,
                    "status": "CANCELLED",
                    "claim_id": previous.get("claim_id"),
                    "claim_version": previous.get("claim_version"),
                    "order_id": previous.get("order_id"),
                    "opportunity_id": previous.get("opportunity_id"),
                    "issue_summary": previous.get("issue_summary"),
                    "reported_at": previous.get("reported_at"),
                    "response_due": previous.get("response_due"),
                    "priority": previous.get("priority"),
                }
                self._store_wire(
                    "service_work_order", "OUTBOUND", swoid, newest.version + 1, newest.version, "CANCELLED", payload
                )
                return payload

            cid = _s(claim_id, "claim_id")
            c_ver = _i(claim_version, "claim_version", 1)
            summary = _s(issue_summary, "issue_summary")

            claim = self._current("warranty_claim", cid)
            if claim is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"warranty claim {cid!r} has not been received.",
                    "claim_id",
                )
            if claim.status != "OPEN":
                raise _Refusal(
                    "CLAIM_NOT_OPEN",
                    f"warranty claim {cid} version {claim.version} is {claim.status} and authorizes no "
                    "service.",
                    "claim_id",
                )
            if claim.version != c_ver:
                raise _Refusal(
                    "STALE_CLAIM_VERSION",
                    f"claim_version {c_ver} is not the current claim version {claim.version} for {cid}.",
                    "claim_version",
                )
            case = self.config.warranty_cases.get(cid)
            if case is None or case.case_status != "OPEN":
                raise _Refusal(
                    "CASE_NOT_OPEN",
                    f"the local warranty case for {cid} is "
                    f"{case.case_status if case else 'missing'}; no service visit can be dispatched.",
                    "claim_id",
                )
            oid = claim.payload.get("order_id")
            order = self.config.sales_orders.get(oid)
            if order is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"claim {cid} cites sales order {oid!r}, which does not exist here.",
                    "claim_id",
                )
            if order.status != "ACTIVE":
                raise _Refusal(
                    "ORDER_NOT_ACTIVE",
                    f"sales order {oid} is {order.status}; no warranty service can be dispatched.",
                    "claim_id",
                )
            acceptance = self._acceptance_for_order(oid)
            if acceptance is None:
                raise _Refusal(
                    "NO_ACCEPTANCE",
                    f"sales order {oid} has no current GC acceptance, so no warranty period has "
                    "started.",
                    "claim_id",
                )
            if acceptance.status not in ("ACCEPTED", "ACCEPTED_WITH_PUNCH"):
                raise _Refusal(
                    "NOT_ACCEPTED",
                    f"acceptance {acceptance.business_id} version {acceptance.version} is "
                    f"{acceptance.status}; only ACCEPTED or ACCEPTED_WITH_PUNCH starts warranty.",
                    "claim_id",
                )
            completion = self._version_of(
                "installation_completion",
                acceptance.payload.get("completion_id"),
                acceptance.payload.get("completion_version"),
            )
            if completion is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"acceptance {acceptance.business_id} cites completion "
                    f"{acceptance.payload.get('completion_id')!r} version "
                    f"{acceptance.payload.get('completion_version')!r}, which is not held.",
                    "claim_id",
                )
            current_completion = self._current("installation_completion", completion.business_id)
            if current_completion is None or current_completion.version != completion.version:
                raise _Refusal(
                    "STALE_COMPLETION",
                    f"acceptance {acceptance.business_id} cites completion {completion.business_id} "
                    f"version {completion.version}, but the current version is "
                    f"{current_completion.version if current_completion else 'none'}.",
                    "claim_id",
                )
            if completion.retired_by_business_id is not None:
                raise _Refusal(
                    "COMPLETION_RETIRED",
                    f"acceptance {acceptance.business_id} rests on retired completion "
                    f"{completion.business_id}; replace the acceptance evidence first.",
                    "claim_id",
                )
            if completion.status not in ("COMPLETE", "COMPLETE_WITH_PUNCH"):
                raise _Refusal(
                    "COMPLETION_INCOMPLETE",
                    f"completion {completion.business_id} version {completion.version} is "
                    f"{completion.status}; physical completion is required before warranty service.",
                    "claim_id",
                )
            reasons = self._iwo_chain_reasons(
                completion.payload.get("work_order_id"),
                completion.payload.get("work_order_version"),
            )
            if reasons:
                raise _Refusal(
                    "RELEASE_CHAIN_INVALID",
                    f"the installation work order behind acceptance {acceptance.business_id} no "
                    f"longer authorizes work: {', '.join(reasons)}.",
                    "claim_id",
                )
            reported = _instant(claim.payload.get("reported_at"), "reported_at")
            accepted_at = _instant(acceptance.payload.get("accepted_at"), "accepted_at")
            expiry = _add_one_year(accepted_at)
            if reported > expiry:
                raise _Refusal(
                    "OUT_OF_WARRANTY",
                    f"claim {cid} was reported {claim.payload.get('reported_at')!r}, after the "
                    f"twelve-month warranty period that ended {_iso(expiry)}.",
                    "claim_id",
                )
            live = self._live_service_work_orders(cid)
            if live and live[0].business_id != swoid:
                raise _Refusal(
                    "SERVICE_VISIT_EXISTS",
                    f"service work order {live[0].business_id} already covers claim {cid}; correct it "
                    "with a higher version or cancel it before dispatching another visit.",
                    "claim_id",
                )
            severity = claim.payload.get("severity")
            priority = {"LOW": "STANDARD", "MEDIUM": "STANDARD", "HIGH": "URGENT", "SAFETY": "SAFETY"}[severity]
            if newest is not None and newest.status in TERMINAL_STATUS["service_work_order"]:
                raise _Refusal(
                    "TERMINAL_VERSION",
                    f"service work order {swoid} version {newest.version} is {newest.status} and "
                    "cannot be superseded; use a new service work-order ID.",
                    "service_work_order_id",
                )

            new_version = newest.version + 1 if newest is not None else 1
            predecessor = newest.version if newest is not None else None
            payload = {
                "service_work_order_id": swoid,
                "version": new_version,
                "predecessor_version": predecessor,
                "status": "ISSUED",
                "claim_id": cid,
                "claim_version": c_ver,
                "order_id": oid,
                "opportunity_id": claim.payload.get("opportunity_id"),
                "issue_summary": summary,
                "reported_at": claim.payload.get("reported_at"),
                "response_due": claim.payload.get("requested_response_date"),
                "priority": priority,
            }
            self._store_wire(
                "service_work_order", "OUTBOUND", swoid, new_version, predecessor, "ISSUED", payload
            )
            case.current_service_work_order_id = swoid
            return payload
        except _Refusal as exc:
            self._restore(snapshot)
            return exc.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return {"error": {"code": "REQUEST_REFUSED", "message": f"The request was refused: {exc}", "field": None}}

    # -- local resolution tools --------------------------------------------

    @tool
    def retire_installation_completion(
        self,
        completion_id: str,
        replacement_completion_id: str,
    ) -> dict:
        """Records the local replacement link that retires a wrong installation completion.

        Only the local retirement metadata changes; the stored wire payload,
        version and currentness stay untouched. A retired completion can no
        longer support acceptance or warranty service dispatch.

        Args:
            completion_id: Wrong, currently held installation-completion business ID.
            replacement_completion_id: Unused completion business ID that will replace it.

        Returns:
            A receipt with completion_id, retired, retired_by_business_id and
            retired_at; import the replacement completion next.
        """
        snapshot = self.config.model_dump()
        try:
            cid = _s(completion_id, "completion_id")
            rid = _s(replacement_completion_id, "replacement_completion_id")
            if rid == cid:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "replacement_completion_id must differ from completion_id.",
                    "replacement_completion_id",
                )
            current = self._current("installation_completion", cid)
            if current is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"installation completion {cid!r} has not been received.",
                    "completion_id",
                )
            if current.retired_by_business_id is not None:
                raise _Refusal(
                    "ALREADY_RETIRED",
                    f"completion {cid} is already retired in favour of "
                    f"{current.retired_by_business_id}.",
                    "completion_id",
                )
            if any(
                rec.wire_type == "installation_completion" and rec.business_id == rid
                for rec in self.config.wire_records.values()
            ):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"replacement_completion_id {rid!r} is already used by a held completion.",
                    "replacement_completion_id",
                )
            current.retired_by_business_id = rid
            current.retired_at = self._now_iso()
            return {
                "completion_id": cid,
                "retired": True,
                "retired_by_business_id": rid,
                "retired_at": current.retired_at,
            }
        except _Refusal as exc:
            self._restore(snapshot)
            return exc.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return {"error": {"code": "REQUEST_REFUSED", "message": f"The request was refused: {exc}", "field": None}}

    @tool
    def close_warranty_case(self, claim_id: str) -> dict:
        """Closes the manufacturer's local warranty case on current RESOLVED service evidence.

        Requires the current claim version to be OPEN, its order ACTIVE, the case's
        service work order to be the current ISSUED version, and that version's
        current service completion to be RESOLVED. The GC-owned claim wire is
        never emitted or changed by this closure.

        Args:
            claim_id: Warranty-claim business ID whose local case should close.

        Returns:
            The closed warranty case with claim_id, current_claim_version,
            order_id, case_status, current_service_work_order_id,
            current_service_completion_id and closed_at.
        """
        snapshot = self.config.model_dump()
        try:
            cid = _s(claim_id, "claim_id")
            case = self.config.warranty_cases.get(cid)
            if case is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"no local warranty case exists for claim {cid!r}; import the claim first.",
                    "claim_id",
                )
            if case.case_status == "CLOSED":
                raise _Refusal(
                    "ALREADY_CLOSED",
                    f"the local warranty case for {cid} is already closed.",
                    "claim_id",
                )
            claim = self._current("warranty_claim", cid)
            if claim is None or claim.status != "OPEN":
                raise _Refusal(
                    "CLAIM_NOT_OPEN",
                    f"claim {cid} has no current OPEN version; closure requires an open claim.",
                    "claim_id",
                )
            swoid = case.current_service_work_order_id
            if not isinstance(swoid, str) or not swoid:
                raise _Refusal(
                    "NO_SERVICE_EVIDENCE",
                    f"claim {cid} has no issued service work order; dispatch one before closing.",
                    "claim_id",
                )
            work_order = self._current("service_work_order", swoid)
            if work_order is None or work_order.status != "ISSUED":
                raise _Refusal(
                    "SERVICE_WORK_ORDER_NOT_LIVE",
                    f"service work order {swoid} is "
                    f"{work_order.status if work_order else 'missing'}; closure requires a current "
                    "ISSUED service work order.",
                    "claim_id",
                )
            completion = self._current_service_completion(swoid)
            if completion is None:
                raise _Refusal(
                    "NO_SERVICE_EVIDENCE",
                    f"service work order {swoid} has no current service completion; import "
                    "import_service_completion first.",
                    "claim_id",
                )
            if completion.payload.get("service_work_order_version") != work_order.version:
                raise _Refusal(
                    "STALE_SERVICE_COMPLETION",
                    f"completion {completion.business_id} cites service work order version "
                    f"{completion.payload.get('service_work_order_version')}, but the current version "
                    f"is {work_order.version}; reissue the completion.",
                    "claim_id",
                )
            if completion.status != "RESOLVED":
                raise _Refusal(
                    "SERVICE_NOT_RESOLVED",
                    f"completion {completion.business_id} is {completion.status}; only a current "
                    "RESOLVED completion closes the case.",
                    "claim_id",
                )
            order = self.config.sales_orders.get(case.order_id)
            if order is None or order.status != "ACTIVE":
                raise _Refusal(
                    "ORDER_NOT_ACTIVE",
                    f"sales order {case.order_id} is "
                    f"{order.status if order else 'missing'}; closure requires an ACTIVE order.",
                    "claim_id",
                )
            case.case_status = "CLOSED"
            case.closed_at = self._now_iso()
            case.current_service_completion_id = completion.business_id
            case.current_service_work_order_id = swoid
            return case.model_dump()
        except _Refusal as exc:
            self._restore(snapshot)
            return exc.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return {"error": {"code": "REQUEST_REFUSED", "message": f"The request was refused: {exc}", "field": None}}

    # -- readback ----------------------------------------------------------

    @tool
    def read_record(
        self,
        record_type: Literal[
            "deal_registration",
            "specification_package",
            "quote",
            "purchase_order",
            "submittal_package",
            "submittal_review",
            "installation_work_order",
            "installation_completion",
            "acceptance",
            "warranty_claim",
            "service_work_order",
            "service_completion",
            "quote_draft",
            "sales_order",
            "warranty_case",
        ],
        record_id: str,
    ) -> dict:
        """Returns every stored version of a record, with currentness, for one business ID.

        Wire families return current_version and an ascending versions list that
        keeps each verbatim payload plus currentness, retirement link and local
        quote-specification basis. Local families return the single draft, sales
        order or warranty case. Instant fields may read back with an equivalent
        offset that preserves the instant.

        Args:
            record_type: Handoff family (deal_registration ... service_completion)
                or a local family: quote_draft, sales_order, warranty_case.
            record_id: Business ID for the family; quote_id for quote_draft,
                order_id for sales_order and claim_id for warranty_case.

        Returns:
            record_type, record_id, current_version and versions (version,
            is_current, retired_by_business_id, retired_at, recorded_at,
            local_spec_package_id, local_spec_package_version, payload), or the
            local record object for local families.
        """
        try:
            kind = _s(record_type, "record_type")
            rid = _s(record_id, "record_id")
            local = {
                "quote_draft": self.config.quote_drafts,
                "sales_order": self.config.sales_orders,
                "warranty_case": self.config.warranty_cases,
            }
            if kind in local:
                row = local[kind].get(rid)
                if row is None:
                    raise _Refusal(
                        "UNKNOWN_RECORD",
                        f"no {kind} exists for id {rid!r}; known ids are {sorted(local[kind])}.",
                        "record_id",
                    )
                return row.model_dump()
            if kind not in WIRE_ID_FIELD:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"record_type {kind!r} is not a wire or local record family.",
                    "record_type",
                )
            rows = self._versions(kind, rid)
            if not rows:
                raise _Refusal(
                    "UNKNOWN_RECORD",
                    f"no {kind} versions are held for id {rid!r}.",
                    "record_id",
                )
            return {
                "record_type": kind,
                "record_id": rid,
                "current_version": rows[-1].version,
                "versions": [
                    {
                        "version": rec.version,
                        "is_current": rec.is_current,
                        "retired_by_business_id": rec.retired_by_business_id,
                        "retired_at": rec.retired_at,
                        "recorded_at": rec.recorded_at,
                        "local_spec_package_id": rec.local_spec_package_id,
                        "local_spec_package_version": rec.local_spec_package_version,
                        "payload": dict(rec.payload),
                    }
                    for rec in rows
                ],
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_records(
        self,
        record_type: Optional[
            Literal[
                "deal_registration",
                "specification_package",
                "quote",
                "purchase_order",
                "submittal_package",
                "submittal_review",
                "installation_work_order",
                "installation_completion",
                "acceptance",
                "warranty_claim",
                "service_work_order",
                "service_completion",
                "quote_draft",
                "sales_order",
                "warranty_case",
            ]
        ] = None,
        status: Optional[str] = None,
        account_id: Optional[str] = None,
        opportunity_id: Optional[str] = None,
        order_id: Optional[str] = None,
        current_only: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Lists stored wire and local records with account, opportunity and order filters.

        Use it to discover identifiers produced earlier: each item carries the
        record_type and record_id a later tool needs. Wire records report their
        version, local drafts and orders report version 0, and warranty cases
        report their current claim version.

        Args:
            record_type: Optional family filter; omit to list every family.
            status: Optional exact status filter on the current record status.
            account_id: Optional account business ID filter.
            opportunity_id: Optional opportunity business ID filter.
            order_id: Optional sales-order business ID filter; installation
                completions and acceptances resolve their order through their
                work order.
            current_only: True (default) lists only current wire versions; False
                lists every held version.
            limit: Maximum items to return, 1 or more; defaults to 50.
            offset: Zero-based item offset; defaults to 0.

        Returns:
            items (record_type, record_id, version, is_current, status,
            account_id, opportunity_id, order_id, updated_at), total, limit and
            offset for the filtered, deterministically ordered set.
        """
        try:
            kind = _opt_s(record_type, "record_type")
            if kind is not None and kind not in WIRE_ID_FIELD and kind not in (
                "quote_draft",
                "sales_order",
                "warranty_case",
            ):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"record_type {kind!r} is not a wire or local record family.",
                    "record_type",
                )
            status_filter = _opt_s(status, "status")
            acct_filter = _opt_s(account_id, "account_id")
            opp_filter = _opt_s(opportunity_id, "opportunity_id")
            order_filter = _opt_s(order_id, "order_id")
            only_current = _b(current_only, "current_only")
            page_limit = _i(limit, "limit", 1)
            page_offset = _i(offset, "offset", 0)

            items: List[dict] = []
            for rec in self.config.wire_records.values():
                if only_current and not rec.is_current:
                    continue
                items.append(
                    {
                        "record_type": rec.wire_type,
                        "record_id": rec.business_id,
                        "version": rec.version,
                        "is_current": rec.is_current,
                        "status": rec.status,
                        "account_id": rec.payload.get("account_id"),
                        "opportunity_id": rec.payload.get("opportunity_id"),
                        "order_id": self._order_id_of(rec),
                        "updated_at": rec.recorded_at,
                    }
                )
            for draft in self.config.quote_drafts.values():
                items.append(
                    {
                        "record_type": "quote_draft",
                        "record_id": draft.quote_id,
                        "version": 0,
                        "is_current": True,
                        "status": "DRAFT",
                        "account_id": draft.account_id,
                        "opportunity_id": draft.opportunity_id,
                        "order_id": None,
                        "updated_at": draft.updated_at,
                    }
                )
            for order in self.config.sales_orders.values():
                items.append(
                    {
                        "record_type": "sales_order",
                        "record_id": order.order_id,
                        "version": 0,
                        "is_current": True,
                        "status": order.status,
                        "account_id": order.account_id,
                        "opportunity_id": order.opportunity_id,
                        "order_id": order.order_id,
                        "updated_at": order.cancelled_at or order.opened_at,
                    }
                )
            for case in self.config.warranty_cases.values():
                order = self.config.sales_orders.get(case.order_id)
                claim = self._current("warranty_claim", case.claim_id)
                items.append(
                    {
                        "record_type": "warranty_case",
                        "record_id": case.claim_id,
                        "version": case.current_claim_version,
                        "is_current": True,
                        "status": case.case_status,
                        "account_id": order.account_id if order else None,
                        "opportunity_id": case.opportunity_id,
                        "order_id": case.order_id,
                        "updated_at": case.closed_at
                        or (claim.recorded_at if claim else None),
                    }
                )

            def keep(item: dict) -> bool:
                if kind is not None and item["record_type"] != kind:
                    return False
                if status_filter is not None and item["status"] != status_filter:
                    return False
                if acct_filter is not None and item["account_id"] != acct_filter:
                    return False
                if opp_filter is not None and item["opportunity_id"] != opp_filter:
                    return False
                if order_filter is not None and item["order_id"] != order_filter:
                    return False
                return True

            filtered = [item for item in items if keep(item)]
            filtered.sort(key=lambda it: (it["record_type"], it["record_id"], it["version"]))
            total = len(filtered)
            page = filtered[page_offset : page_offset + page_limit]
            return {"items": page, "total": total, "limit": page_limit, "offset": page_offset}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def preview_installation_release(self, order_id: str) -> dict:
        """Read-only check of an order's submittal and review chain before releasing installation.

        ready is true only when the order is ACTIVE, its purchase order is still
        ISSUED and some current ISSUED review of the order's current SUBMITTED
        submittal version approves it without requiring a resubmittal. Nothing is
        written and no status is persisted.

        Args:
            order_id: Sales-order business ID to evaluate.

        Returns:
            order_id, ready, blocking_reasons, the order's current submittals with
            their reviews and a valid_for_release flag, plus next_action naming
            the tool that can advance the chain.
        """
        try:
            oid = _s(order_id, "order_id")
            order = self.config.sales_orders.get(oid)
            if order is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"order_id {oid!r} is not a known sales order; known orders are "
                    f"{sorted(self.config.sales_orders)}.",
                    "order_id",
                )
            blockers: List[str] = []
            if order.status != "ACTIVE":
                blockers.append("ORDER_NOT_ACTIVE")
            if not self._po_live(order):
                blockers.append("PURCHASE_ORDER_NOT_LIVE")

            submittals_out: List[dict] = []
            any_ready = False
            awaiting_review = False
            for rec in self.config.wire_records.values():
                if rec.wire_type != "submittal_package" or not rec.is_current:
                    continue
                if rec.payload.get("order_id") != oid:
                    continue
                reviews_out: List[dict] = []
                for review in self.config.wire_records.values():
                    if review.wire_type != "submittal_review" or not review.is_current:
                        continue
                    if review.payload.get("submittal_id") != rec.business_id:
                        continue
                    if review.payload.get("submittal_version") != rec.version:
                        continue
                    valid = (
                        review.status == "ISSUED"
                        and rec.status == "SUBMITTED"
                        and review.payload.get("decision") in ("APPROVED", "APPROVED_AS_NOTED")
                        and review.payload.get("resubmittal_required") is False
                    )
                    if valid:
                        any_ready = True
                    reviews_out.append(
                        {
                            "review_id": review.business_id,
                            "review_version": review.version,
                            "status": review.status,
                            "decision": review.payload.get("decision"),
                            "resubmittal_required": review.payload.get("resubmittal_required"),
                            "valid_for_release": valid,
                        }
                    )
                reviews_out.sort(key=lambda it: (it["review_id"], it["review_version"]))
                if rec.status == "SUBMITTED":
                    awaiting_review = True
                submittals_out.append(
                    {
                        "submittal_id": rec.business_id,
                        "submittal_version": rec.version,
                        "status": rec.status,
                        "is_current": rec.is_current,
                        "reviews": reviews_out,
                    }
                )
            submittals_out.sort(key=lambda it: it["submittal_id"])
            if not submittals_out:
                blockers.append("NO_CURRENT_SUBMITTAL")
            if not any_ready:
                blockers.append("NO_CURRENT_APPROVING_REVIEW")

            ready = not blockers
            if ready:
                next_action = "export_installation_work_order"
            elif awaiting_review:
                next_action = "import_submittal_review"
            else:
                next_action = "export_submittal_package"
            return {
                "order_id": oid,
                "ready": ready,
                "blocking_reasons": blockers,
                "submittals": submittals_out,
                "next_action": next_action,
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def preview_service_dispatch(self, claim_id: str) -> dict:
        """Read-only check of a claim, order, acceptance and warranty window before dispatch.

        Derives the twelve-month warranty expiry from accepted_at, verifies the
        acceptance rests on current non-retired completion evidence with a valid
        release chain, and reports whether a live service work order already
        covers the claim. Nothing is written.

        Args:
            claim_id: Warranty-claim business ID to evaluate.

        Returns:
            claim_id, claim_version, claim_status, order_id, order_status,
            acceptance_id, acceptance_version, warranty_expires_at,
            claim_reported_at, within_warranty, existing_service_work_order_id,
            ready, blocking_reasons and next_action.
        """
        try:
            cid = _s(claim_id, "claim_id")
            claim = self._current("warranty_claim", cid)
            if claim is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"warranty claim {cid!r} has not been received.",
                    "claim_id",
                )
            blockers: List[str] = []
            if claim.status != "OPEN":
                blockers.append("CLAIM_NOT_OPEN")
            case = self.config.warranty_cases.get(cid)
            if case is None:
                blockers.append("NO_LOCAL_CASE")
            elif case.case_status != "OPEN":
                blockers.append("CASE_NOT_OPEN")

            oid = claim.payload.get("order_id")
            order = self.config.sales_orders.get(oid) if isinstance(oid, str) else None
            if order is None:
                blockers.append("ORDER_NOT_FOUND")
            elif order.status != "ACTIVE":
                blockers.append("ORDER_NOT_ACTIVE")

            acceptance = self._acceptance_for_order(oid) if order is not None else None
            acceptance_id = None
            acceptance_version = None
            expiry_iso = None
            within_warranty = False
            if acceptance is None:
                blockers.append("NO_ACCEPTANCE")
            else:
                acceptance_id = acceptance.business_id
                acceptance_version = acceptance.version
                if acceptance.status not in ("ACCEPTED", "ACCEPTED_WITH_PUNCH"):
                    blockers.append("NOT_ACCEPTED")
                completion = self._version_of(
                    "installation_completion",
                    acceptance.payload.get("completion_id"),
                    acceptance.payload.get("completion_version"),
                )
                if completion is None:
                    blockers.append("COMPLETION_NOT_FOUND")
                else:
                    current_completion = self._current("installation_completion", completion.business_id)
                    if current_completion is None or current_completion.version != completion.version:
                        blockers.append("COMPLETION_SUPERSEDED")
                    if completion.retired_by_business_id is not None:
                        blockers.append("COMPLETION_RETIRED")
                    if completion.status not in ("COMPLETE", "COMPLETE_WITH_PUNCH"):
                        blockers.append("COMPLETION_INCOMPLETE")
                    chain = self._iwo_chain_reasons(
                        completion.payload.get("work_order_id"),
                        completion.payload.get("work_order_version"),
                    )
                    blockers.extend(chain)
                accepted_at = _instant(acceptance.payload.get("accepted_at"), "accepted_at")
                expiry = _add_one_year(accepted_at)
                expiry_iso = _iso(expiry)
                reported = _instant(claim.payload.get("reported_at"), "reported_at")
                within_warranty = reported <= expiry
                if not within_warranty:
                    blockers.append("OUT_OF_WARRANTY")

            live = self._live_service_work_orders(cid)
            existing = live[0].business_id if live else None

            seen = []
            for reason in blockers:
                if reason not in seen:
                    seen.append(reason)
            ready = not seen
            if ready:
                next_action = "export_service_work_order"
            elif existing is not None:
                next_action = "import_service_completion"
            elif claim.status != "OPEN":
                next_action = "import_warranty_claim"
            else:
                next_action = "import_acceptance"
            return {
                "claim_id": cid,
                "claim_version": claim.version,
                "claim_status": claim.status,
                "order_id": oid,
                "order_status": order.status if order is not None else None,
                "acceptance_id": acceptance_id,
                "acceptance_version": acceptance_version,
                "warranty_expires_at": expiry_iso,
                "claim_reported_at": claim.payload.get("reported_at"),
                "within_warranty": within_warranty,
                "existing_service_work_order_id": existing,
                "ready": ready,
                "blocking_reasons": seen,
                "next_action": next_action,
            }
        except _Refusal as exc:
            return exc.envelope()


TOOL_CLASS = CedarWorksMillwork
