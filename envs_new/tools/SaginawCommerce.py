"""Saginaw Commerce Bank treasury operations console — Saginaw Valley fall currency cycle.

State schema and agent tools for the SaginawCommerce environment: branch and ATM currency
ordering, armored deposit pickup requests, carrier delivery confirmation intake, vault
receipt acceptance and local discrepancy review.
"""

import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

LOCAL_TZ = ZoneInfo("America/Detroit")
CURRENCY = "USD"
OPENING_TIME = "2026-09-14T13:00:00+00:00"
ACTIVITY_START = date(2026, 9, 8)
ACTIVITY_END = date(2026, 11, 25)
NON_BUSINESS_DAYS = (date(2026, 10, 12), date(2026, 11, 11))
ACCEPTING_OPERATOR = "Saginaw Commerce Treasury"
DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"

DateStr = Annotated[str, Field(json_schema_extra={"format": "date"})]
DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]


# ---------------------------------------------------------------------------
# refusals and input helpers
# ---------------------------------------------------------------------------
class ToolRefusal(Exception):
    """A controlled refusal carrying the console's native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        body: dict = {"code": self.code, "message": self.message}
        if self.field is not None:
            body["field"] = self.field
        return {"error": body}


def _as_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise ToolRefusal("invalid_type", "%s must be a string, got %s" % (field, type(value).__name__), field)
    return value


def _as_non_empty_str(value, field: str) -> str:
    text = _as_str(value, field)
    if text.strip() == "":
        raise ToolRefusal("invalid_value", "%s must be a non-empty string" % field, field)
    return text


def _as_int(value, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolRefusal("invalid_type", "%s must be an integer, got %s" % (field, type(value).__name__), field)
    if minimum is not None and value < minimum:
        raise ToolRefusal("invalid_value", "%s must be >= %d, got %d" % (field, minimum, value), field)
    if maximum is not None and value > maximum:
        raise ToolRefusal("invalid_value", "%s must be <= %d, got %d" % (field, maximum, value), field)
    return value


def _as_optional_int(value, field: str, minimum: Optional[int] = None) -> Optional[int]:
    if value is None:
        return None
    return _as_int(value, field, minimum=minimum)


def _as_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise ToolRefusal("invalid_type", "%s must be a boolean, got %s" % (field, type(value).__name__), field)
    return value


def _as_list(value, field: str) -> list:
    if not isinstance(value, list):
        raise ToolRefusal("invalid_type", "%s must be an array, got %s" % (field, type(value).__name__), field)
    return value


def _parse_instant(text, field: str) -> datetime:
    if not isinstance(text, str):
        raise ToolRefusal("invalid_type", "%s must be a string, got %s" % (field, type(text).__name__), field)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise ToolRefusal(
            "invalid_datetime",
            "%s must be an ISO 8601 instant with an offset such as 2026-09-15T14:52:00Z, got %r" % (field, text),
            field,
        )
    if parsed.tzinfo is None:
        raise ToolRefusal(
            "invalid_datetime",
            "%s must carry an explicit UTC offset such as 2026-09-15T14:52:00Z, got %r" % (field, text),
            field,
        )
    return parsed.astimezone(timezone.utc)


def _parse_calendar_date(text, field: str) -> date:
    if not isinstance(text, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        raise ToolRefusal(
            "invalid_date", "%s must be a calendar date formatted YYYY-MM-DD, got %r" % (field, text), field
        )
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ToolRefusal("invalid_date", "%s %r is not a real calendar date" % (field, text), field)


def _is_business_day(day: date) -> bool:
    return ACTIVITY_START <= day <= ACTIVITY_END and day.weekday() < 5 and day not in NON_BUSINESS_DAYS


def _require_business_day(day: date, field: str) -> date:
    if not _is_business_day(day):
        raise ToolRefusal(
            "invalid_business_day",
            "%s %s is not a business day between 2026-09-08 and 2026-11-25 (weekdays excluding the "
            "2026-10-12 and 2026-11-11 holidays)" % (field, day.isoformat()),
            field,
        )
    return day


def _earliest_delivery_date(now: datetime) -> date:
    """Next business day after the local export date, or the second next at/after noon local."""
    local = now.astimezone(LOCAL_TZ)
    remaining = 1 if local.time() < time(12, 0) else 2
    cursor = local.date()
    while remaining > 0:
        cursor += timedelta(days=1)
        if cursor.weekday() < 5 and cursor not in NON_BUSINESS_DAYS:
            remaining -= 1
    return cursor


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------
class CashOrderLine(BaseModel):
    denomination_code: str = Field(
        description="Denomination or packaging-unit code from the shared reference data, e.g. USD_20_NOTE."
    )
    quantity: int = Field(gt=0, description="Integer count of that denomination or packaging unit; positive.")


class CashReference(BaseModel):
    reference_type: Literal["branch", "atm_site", "denomination", "vault"] = Field(
        description="Kind of shared reference row: branch, atm_site, denomination or vault."
    )
    reference_id: str = Field(
        description="Exact shared reference ID such as BR-0142, ATM-0142, USD_20_NOTE or VLT-SAG-01."
    )
    name: str = Field(description="Display name of the reference record.")
    unit_value_cents: Optional[int] = Field(
        default=None,
        ge=0,
        description="Integer cents per denomination or packaging unit; null for branches, ATM sites and vaults.",
    )
    currency: Literal["USD"] = Field(default=CURRENCY, description="Always USD.")


class AtmReplenishmentRequest(BaseModel):
    record_key: str = Field(description="Internal storage key of this stored version, formed as request_id#version.")
    request_id: str = Field(description="MeridianATM request business ID, exact string.")
    version: int = Field(ge=1, description="Integer request version starting at 1.")
    predecessor_version: Optional[int] = Field(
        default=None, ge=1, description="Null for version 1; otherwise the immediately replaced version."
    )
    atm_site_id: str = Field(description="ATM site reference ID such as ATM-0142.")
    requested_amount_cents: int = Field(ge=0, description="Requested USD amount in integer cents.")
    currency: Literal["USD"] = Field(default=CURRENCY, description="Always USD.")
    requested_delivery_date: str = Field(
        pattern=DATE_PATTERN, description="Requested delivery calendar date in America/Detroit, YYYY-MM-DD."
    )
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(description="SUBMITTED or WITHDRAWN.")


class AtmAllocation(BaseModel):
    record_key: str = Field(description="Internal storage key of this stored row, allocation_id#version or #draft.")
    allocation_id: str = Field(description="Bank allocation business ID, exact string.")
    version: Optional[int] = Field(default=None, ge=1, description="Null while unsent draft; assigned at export from 1.")
    predecessor_version: Optional[int] = Field(
        default=None, ge=1, description="Null for version 1; otherwise the replaced version; for a draft, the version it replaces."
    )
    request_id: str = Field(description="Pinned ATM replenishment request business ID.")
    request_version: int = Field(ge=1, description="Exact ATM replenishment request version answered.")
    atm_site_id: str = Field(description="ATM site reference ID; equals the pinned request's atm_site_id.")
    approved_amount_cents: int = Field(ge=0, description="Approved USD amount in integer cents; zero means denial.")
    currency: Literal["USD"] = Field(default=CURRENCY, description="Always USD.")
    expected_delivery_date: str = Field(pattern=DATE_PATTERN, description="Expected delivery calendar date, YYYY-MM-DD.")
    status: Optional[Literal["APPROVED", "PARTIAL", "DENIED"]] = Field(
        default=None, description="APPROVED, PARTIAL or DENIED after export; null while unsent draft."
    )
    is_draft: bool = Field(default=False, description="True while this row is an unsent local draft.")


class CashOrder(BaseModel):
    record_key: str = Field(description="Internal storage key of this stored row, order_id#version or #draft.")
    order_id: str = Field(description="Bank cash order business ID, exact string.")
    version: Optional[int] = Field(default=None, ge=1, description="Null while unsent draft; assigned at export from 1.")
    predecessor_version: Optional[int] = Field(
        default=None, ge=1, description="Null for version 1; otherwise the replaced version; for a draft, the version it replaces."
    )
    source_allocation_id: Optional[str] = Field(
        default=None, description="Null for BRANCH orders; the ATM allocation ID for ATM orders."
    )
    source_allocation_version: Optional[int] = Field(
        default=None, ge=1, description="Local audit only: exact allocation version evaluated for an ATM order."
    )
    destination_type: Literal["BRANCH", "ATM"] = Field(description="BRANCH or ATM.")
    destination_id: str = Field(description="Branch ID when BRANCH; ATM site ID when ATM.")
    currency: Literal["USD"] = Field(default=CURRENCY, description="Always USD.")
    lines: List[CashOrderLine] = Field(description="Ordered denomination and quantity lines.")
    total_amount_cents: int = Field(ge=0, description="Exact sum of quantity times denomination unit value in cents.")
    requested_delivery_date: str = Field(pattern=DATE_PATTERN, description="Requested delivery calendar date, YYYY-MM-DD.")
    status: Optional[Literal["CONFIRMED", "CORRECTED", "CANCELLED"]] = Field(
        default=None, description="CONFIRMED, CORRECTED or CANCELLED after export; null while unsent draft."
    )
    draft_action: Optional[Literal["CONFIRM", "CORRECT", "CANCEL"]] = Field(
        default=None, description="Local unsent intent; null after export."
    )
    exported_at: Optional[str] = Field(default=None, description="Local audit instant when this version was exported.")
    is_draft: bool = Field(default=False, description="True while this row is an unsent local draft.")


class DeliveryConfirmation(BaseModel):
    record_key: str = Field(description="Internal storage key of this stored version, confirmation_id#version.")
    confirmation_id: str = Field(description="Sentinel Armored confirmation business ID, exact string.")
    version: int = Field(ge=1, description="Integer confirmation version starting at 1.")
    predecessor_version: Optional[int] = Field(
        default=None, ge=1, description="Null for version 1; otherwise the immediately replaced version."
    )
    dispatch_id: str = Field(description="Carrier dispatch business ID.")
    dispatch_version: int = Field(ge=1, description="Exact carrier dispatch version.")
    order_id: str = Field(description="Bank cash order business ID named by the carrier.")
    order_version: int = Field(ge=1, description="Exact bank cash order version named by the carrier.")
    destination_type: Literal["BRANCH", "ATM"] = Field(description="BRANCH or ATM.")
    destination_id: str = Field(description="Branch or ATM site ID matching the named order version.")
    delivered_amount_cents: int = Field(ge=0, description="Carrier delivered USD amount in integer cents.")
    currency: Literal["USD"] = Field(default=CURRENCY, description="Always USD.")
    seal_number: str = Field(description="Exact carrier seal string.")
    delivered_at: str = Field(description="Timezone-aware ISO 8601 delivery instant in UTC.")
    discrepancy_amount_cents: int = Field(
        description="Delivered minus expected; may be negative, zero or positive."
    )
    status: Literal["DELIVERED", "CORRECTED", "VOID"] = Field(description="DELIVERED, CORRECTED or VOID.")


class DepositPickupRequest(BaseModel):
    record_key: str = Field(description="Internal storage key of this stored row, pickup_id#version or #draft.")
    pickup_id: str = Field(description="Bank deposit pickup business ID, exact string.")
    version: Optional[int] = Field(default=None, ge=1, description="Null while unsent draft; assigned at export from 1.")
    predecessor_version: Optional[int] = Field(
        default=None, ge=1, description="Null for version 1; otherwise the replaced version; for a draft, the version it replaces."
    )
    branch_id: str = Field(description="Branch reference ID whose bags are authorized for collection.")
    declared_amount_cents: int = Field(ge=0, description="Bank declared deposit amount in integer cents.")
    currency: Literal["USD"] = Field(default=CURRENCY, description="Always USD.")
    bag_count: int = Field(gt=0, description="Integer bag count; positive.")
    scheduled_pickup_at: str = Field(description="Timezone-aware ISO 8601 pickup instant in UTC.")
    status: Optional[Literal["REQUESTED", "CANCELLED"]] = Field(
        default=None, description="REQUESTED or CANCELLED after export; null while unsent draft."
    )
    draft_action: Optional[Literal["REQUEST", "CANCEL"]] = Field(
        default=None, description="Local unsent intent; null after export."
    )
    is_draft: bool = Field(default=False, description="True while this row is an unsent local draft.")


class DepositAdvice(BaseModel):
    record_key: str = Field(description="Internal storage key of this stored version, advice_id#version.")
    advice_id: str = Field(description="Saginaw Cash Center advice business ID, exact string.")
    version: int = Field(ge=1, description="Integer advice version starting at 1.")
    predecessor_version: Optional[int] = Field(
        default=None, ge=1, description="Null for version 1; otherwise the immediately replaced version."
    )
    pickup_id: str = Field(description="Bank deposit pickup business ID being counted.")
    pickup_version: int = Field(ge=1, description="Exact pickup request version cited by the advice.")
    branch_id: str = Field(description="Branch ID matching the cited pickup version.")
    counted_amount_cents: int = Field(ge=0, description="Cash-center counted USD amount in integer cents.")
    currency: Literal["USD"] = Field(default=CURRENCY, description="Always USD.")
    discrepancy_amount_cents: int = Field(description="Counted minus declared; may be negative, zero or positive.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="FINAL, CORRECTED or VOID.")


class VaultReceiptAcceptance(BaseModel):
    record_key: str = Field(description="Internal storage key of this stored version, receipt_id#version.")
    receipt_id: str = Field(description="Generated local receipt ID.")
    version: int = Field(ge=1, description="Local acceptance version starting at 1.")
    predecessor_version: Optional[int] = Field(
        default=None, ge=1, description="Null for version 1; otherwise the immediately replaced local receipt version."
    )
    confirmation_id: str = Field(description="Delivery confirmation business ID accepted against.")
    confirmation_version: int = Field(ge=1, description="Exact delivery confirmation version accepted against.")
    order_id: str = Field(description="Cash order business ID accepted against.")
    order_version: int = Field(ge=1, description="Exact cash order version accepted against.")
    destination_type: Literal["BRANCH", "ATM"] = Field(description="BRANCH or ATM.")
    destination_id: str = Field(description="Branch or ATM site ID matching the order version.")
    received_amount_cents: int = Field(ge=0, description="Bank counted received USD amount in integer cents.")
    ordered_amount_cents: int = Field(ge=0, description="Total of the exact cash order version accepted against.")
    discrepancy_amount_cents: int = Field(description="Received minus ordered; may be negative, zero or positive.")
    currency: Literal["USD"] = Field(default=CURRENCY, description="Always USD.")
    seal_number: str = Field(description="Carrier seal string copied from the accepted confirmation version.")
    accepted_at: str = Field(description="Bank acceptance instant in UTC.")
    accepting_operator: str = Field(default=ACCEPTING_OPERATOR, description="Fixed single operator label.")
    status: Literal["ACCEPTED", "CORRECTED", "VOID"] = Field(description="ACCEPTED, CORRECTED or VOID.")
    reason: Optional[str] = Field(default=None, description="Non-empty reason for a CORRECTED or VOID version.")


class DiscrepancyCase(BaseModel):
    case_id: str = Field(description="Generated local discrepancy case ID.")
    status: Literal["OPEN", "CLOSED"] = Field(description="OPEN or CLOSED.")
    source_type: Literal["RECEIPT_ACCEPTANCE", "DEPOSIT_ADVICE"] = Field(
        description="RECEIPT_ACCEPTANCE or DEPOSIT_ADVICE."
    )
    source_id: str = Field(description="receipt_id for RECEIPT_ACCEPTANCE; advice_id for DEPOSIT_ADVICE.")
    source_version: int = Field(ge=1, description="Original source record version used to open the case.")
    current_source_version: int = Field(ge=1, description="Latest source version for the same source_id.")
    current_discrepancy_amount_cents: int = Field(description="Discrepancy amount from the current source version.")
    currency: Literal["USD"] = Field(default=CURRENCY, description="Always USD.")
    peer_reference_id: str = Field(description="confirmation_id for a receipt acceptance; advice_id for an advice.")
    review_note: Optional[str] = Field(default=None, description="Review disposition note.")
    closure_evidence: Optional[str] = Field(default=None, description="Evidence text recorded when the case closed.")
    opened_at: str = Field(description="Timezone-aware ISO 8601 instant in UTC.")
    closed_at: Optional[str] = Field(default=None, description="Timezone-aware ISO 8601 instant in UTC; null while open.")
    stale: bool = Field(default=False, description="True when a newer source version exists than the case last used.")


def _opening_references() -> Dict[str, CashReference]:
    rows = [
        CashReference(reference_type="branch", reference_id="BR-0142", name="Saginaw Main"),
        CashReference(reference_type="branch", reference_id="BR-0187", name="Bay City"),
        CashReference(reference_type="branch", reference_id="BR-0210", name="Midland"),
        CashReference(reference_type="atm_site", reference_id="ATM-0142", name="Saginaw Main ATM"),
        CashReference(reference_type="atm_site", reference_id="ATM-0207", name="Bay City Plaza ATM"),
        CashReference(
            reference_type="denomination", reference_id="USD_20_NOTE", name="USD 20 note", unit_value_cents=2000
        ),
        CashReference(
            reference_type="denomination", reference_id="USD_10_NOTE", name="USD 10 note", unit_value_cents=1000
        ),
        CashReference(
            reference_type="denomination", reference_id="USD_QUARTER_ROLL", name="USD quarter roll", unit_value_cents=1000
        ),
        CashReference(reference_type="vault", reference_id="VLT-SAG-01", name="Saginaw Vault"),
    ]
    return {row.reference_id: row for row in rows}


def _opening_atm_requests() -> Dict[str, AtmReplenishmentRequest]:
    record = AtmReplenishmentRequest(
        record_key="ATMREQ-2026-09-14-0142#1",
        request_id="ATMREQ-2026-09-14-0142",
        version=1,
        predecessor_version=None,
        atm_site_id="ATM-0142",
        requested_amount_cents=6000000,
        currency=CURRENCY,
        requested_delivery_date="2026-09-16",
        status="SUBMITTED",
    )
    return {record.record_key: record}


class MainModel(BaseModel):
    current_time: str = Field(
        default=OPENING_TIME, description="Current instant of the console as a timezone-aware ISO 8601 string."
    )
    references: Dict[str, CashReference] = Field(
        default_factory=_opening_references, description="Read-only shared reference rows keyed by reference_id."
    )
    atm_requests: Dict[str, AtmReplenishmentRequest] = Field(
        default_factory=_opening_atm_requests, description="Received MeridianATM request versions keyed by record_key."
    )
    atm_allocations: Dict[str, AtmAllocation] = Field(
        default_factory=dict, description="ATM allocation versions and unsent drafts keyed by record_key."
    )
    cash_orders: Dict[str, CashOrder] = Field(
        default_factory=dict, description="Cash order versions and unsent drafts keyed by record_key."
    )
    delivery_confirmations: Dict[str, DeliveryConfirmation] = Field(
        default_factory=dict, description="Received carrier delivery confirmation versions keyed by record_key."
    )
    deposit_pickups: Dict[str, DepositPickupRequest] = Field(
        default_factory=dict, description="Deposit pickup request versions and unsent drafts keyed by record_key."
    )
    deposit_advices: Dict[str, DepositAdvice] = Field(
        default_factory=dict, description="Received cash-center deposit advice versions keyed by record_key."
    )
    vault_receipts: Dict[str, VaultReceiptAcceptance] = Field(
        default_factory=dict, description="Local vault or ATM receipt acceptance versions keyed by record_key."
    )
    discrepancy_cases: Dict[str, DiscrepancyCase] = Field(
        default_factory=dict, description="Local discrepancy review cases keyed by case_id."
    )


DATABASE_SCHEMA = [
    CashOrderLine,
    CashReference,
    AtmReplenishmentRequest,
    AtmAllocation,
    CashOrder,
    DeliveryConfirmation,
    DepositPickupRequest,
    DepositAdvice,
    VaultReceiptAcceptance,
    DiscrepancyCase,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/references", "/atm_requests", "/delivery_confirmations", "/deposit_advices"],
    "advance": ["/atm_requests", "/delivery_confirmations", "/deposit_advices"],
    "protected": ["/references/*/reference_id"],
    "collections": {
        "/references": {"key": "reference_id"},
        "/atm_requests": {"key": "record_key"},
        "/atm_allocations": {"key": "record_key"},
        "/cash_orders": {"key": "record_key"},
        "/delivery_confirmations": {"key": "record_key"},
        "/deposit_pickups": {"key": "record_key"},
        "/deposit_advices": {"key": "record_key"},
        "/vault_receipts": {"key": "record_key"},
        "/discrepancy_cases": {"key": "case_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of the SaginawCommerce state."""
    references = after.get("references") or {}

    def require_reference(reference_id, reference_type, where):
        row = references.get(reference_id)
        if row is None:
            raise ValueError(
                "%s: reference %r does not exist in /references; add the row or use one of %s"
                % (where, reference_id, sorted(references))
            )
        if row.get("reference_type") != reference_type:
            raise ValueError(
                "%s: reference %r is a %r row; a %s reference id is required"
                % (where, reference_id, row.get("reference_type"), reference_type)
            )
        return row

    keyed = [
        ("references", "reference_id"),
        ("atm_requests", "record_key"),
        ("atm_allocations", "record_key"),
        ("cash_orders", "record_key"),
        ("delivery_confirmations", "record_key"),
        ("deposit_pickups", "record_key"),
        ("deposit_advices", "record_key"),
        ("vault_receipts", "record_key"),
        ("discrepancy_cases", "case_id"),
    ]
    for name, key_field in keyed:
        rows = after.get(name) or {}
        previous = before.get(name) or {}
        for key, row in rows.items():
            if row.get(key_field) != key:
                raise ValueError(
                    "/%s/%s: %s must equal the collection key %r, got %r"
                    % (name, key, key_field, key, row.get(key_field))
                )
            if key in previous and previous[key] != row:
                raise ValueError(
                    "/%s/%s: a stored %s row cannot be rewritten; export or import a new version instead"
                    % (name, key, name)
                )

    versioned = [
        ("atm_requests", "request_id"),
        ("atm_allocations", "allocation_id"),
        ("cash_orders", "order_id"),
        ("delivery_confirmations", "confirmation_id"),
        ("deposit_pickups", "pickup_id"),
        ("deposit_advices", "advice_id"),
        ("vault_receipts", "receipt_id"),
    ]
    for name, id_field in versioned:
        grouped: Dict[str, List[dict]] = {}
        for row in (after.get(name) or {}).values():
            if row.get("version") is None:
                continue
            grouped.setdefault(row[id_field], []).append(row)
        for business_id, versions in grouped.items():
            versions.sort(key=lambda item: item["version"])
            numbers = [item["version"] for item in versions]
            if numbers != list(range(1, len(numbers) + 1)):
                raise ValueError(
                    "/%s/%s: versions must run 1..N without gaps, found %s" % (name, business_id, numbers)
                )
            for index, row in enumerate(versions):
                expected = None if index == 0 else versions[index - 1]["version"]
                if row.get("predecessor_version") != expected:
                    raise ValueError(
                        "/%s/%s version %d: predecessor_version must be %r, got %r"
                        % (name, business_id, row["version"], expected, row.get("predecessor_version"))
                    )

    denominations = {
        reference_id: row.get("unit_value_cents")
        for reference_id, row in references.items()
        if row.get("reference_type") == "denomination"
    }
    requests = list((after.get("atm_requests") or {}).values())
    allocations = list((after.get("atm_allocations") or {}).values())
    orders = list((after.get("cash_orders") or {}).values())
    confirmations = list((after.get("delivery_confirmations") or {}).values())
    pickups = list((after.get("deposit_pickups") or {}).values())
    advices = list((after.get("deposit_advices") or {}).values())
    receipts = list((after.get("vault_receipts") or {}).values())

    def find(rows, id_field, business_id, version):
        for row in rows:
            if row.get(id_field) == business_id and row.get("version") == version:
                return row
        return None

    for row in requests:
        require_reference(row["atm_site_id"], "atm_site", "/atm_requests/%s atm_site_id" % row["record_key"])

    for row in allocations:
        where = "/atm_allocations/%s" % row["record_key"]
        require_reference(row["atm_site_id"], "atm_site", where + " atm_site_id")
        pinned = find(requests, "request_id", row["request_id"], row["request_version"])
        if pinned is None:
            raise ValueError(
                "%s: request_version must name a stored /atm_requests version of %r; none exists for version %r"
                % (where, row["request_id"], row["request_version"])
            )
        if pinned["atm_site_id"] != row["atm_site_id"]:
            raise ValueError(
                "%s: atm_site_id must equal the pinned request atm_site_id %r, got %r"
                % (where, pinned["atm_site_id"], row["atm_site_id"])
            )

    for row in orders:
        where = "/cash_orders/%s" % row["record_key"]
        if row["destination_type"] == "BRANCH":
            require_reference(row["destination_id"], "branch", where + " destination_id")
            if row.get("source_allocation_id") is not None:
                raise ValueError(
                    "%s: BRANCH orders must have source_allocation_id null, got %r"
                    % (where, row["source_allocation_id"])
                )
        else:
            require_reference(row["destination_id"], "atm_site", where + " destination_id")
        total = 0
        for index, line in enumerate(row["lines"]):
            code = line["denomination_code"]
            if code not in denominations or denominations[code] is None:
                raise ValueError(
                    "%s: lines[%d].denomination_code %r is not a denomination reference; use one of %s"
                    % (where, index, code, sorted(denominations))
                )
            total += line["quantity"] * denominations[code]
        if total != row["total_amount_cents"]:
            raise ValueError(
                "%s: total_amount_cents must equal the sum of line values %d, got %d"
                % (where, total, row["total_amount_cents"])
            )

    for row in confirmations:
        where = "/delivery_confirmations/%s" % row["record_key"]
        order = find(orders, "order_id", row["order_id"], row["order_version"])
        if order is None:
            raise ValueError(
                "%s: order_version must name a stored exported /cash_orders version of %r; none exists for version %r"
                % (where, row["order_id"], row["order_version"])
            )
        if order["destination_type"] != row["destination_type"] or order["destination_id"] != row["destination_id"]:
            raise ValueError(
                "%s: destination must match the named order version %r/%r, got %r/%r"
                % (
                    where,
                    order["destination_type"],
                    order["destination_id"],
                    row["destination_type"],
                    row["destination_id"],
                )
            )
        expected = row["delivered_amount_cents"] - order["total_amount_cents"]
        if expected != row["discrepancy_amount_cents"]:
            raise ValueError(
                "%s: discrepancy_amount_cents must equal delivered minus ordered %d, got %d"
                % (where, expected, row["discrepancy_amount_cents"])
            )

    for row in pickups:
        require_reference(row["branch_id"], "branch", "/deposit_pickups/%s branch_id" % row["record_key"])

    for row in advices:
        where = "/deposit_advices/%s" % row["record_key"]
        pickup = find(pickups, "pickup_id", row["pickup_id"], row["pickup_version"])
        if pickup is None:
            raise ValueError(
                "%s: pickup_version must name a stored exported /deposit_pickups version of %r; none exists for version %r"
                % (where, row["pickup_id"], row["pickup_version"])
            )
        if pickup["branch_id"] != row["branch_id"]:
            raise ValueError(
                "%s: branch_id must equal the pinned pickup branch_id %r, got %r"
                % (where, pickup["branch_id"], row["branch_id"])
            )
        expected = row["counted_amount_cents"] - pickup["declared_amount_cents"]
        if expected != row["discrepancy_amount_cents"]:
            raise ValueError(
                "%s: discrepancy_amount_cents must equal counted minus declared %d, got %d"
                % (where, expected, row["discrepancy_amount_cents"])
            )

    for row in receipts:
        where = "/vault_receipts/%s" % row["record_key"]
        confirmation = find(confirmations, "confirmation_id", row["confirmation_id"], row["confirmation_version"])
        if confirmation is None:
            raise ValueError(
                "%s: confirmation_version must name a stored /delivery_confirmations version of %r; none exists for version %r"
                % (where, row["confirmation_id"], row["confirmation_version"])
            )
        order = find(orders, "order_id", row["order_id"], row["order_version"])
        if order is None:
            raise ValueError(
                "%s: order_version must name a stored exported /cash_orders version of %r; none exists for version %r"
                % (where, row["order_id"], row["order_version"])
            )
        if order["total_amount_cents"] != row["ordered_amount_cents"]:
            raise ValueError(
                "%s: ordered_amount_cents must equal the order version total %d, got %d"
                % (where, order["total_amount_cents"], row["ordered_amount_cents"])
            )
        expected = row["received_amount_cents"] - row["ordered_amount_cents"]
        if expected != row["discrepancy_amount_cents"]:
            raise ValueError(
                "%s: discrepancy_amount_cents must equal received minus ordered %d, got %d"
                % (where, expected, row["discrepancy_amount_cents"])
            )
        if confirmation["seal_number"] != row["seal_number"]:
            raise ValueError(
                "%s: seal_number must equal the accepted confirmation seal %r, got %r"
                % (where, confirmation["seal_number"], row["seal_number"])
            )

    for row in (after.get("discrepancy_cases") or {}).values():
        where = "/discrepancy_cases/%s" % row["case_id"]
        if row["source_type"] == "RECEIPT_ACCEPTANCE":
            source = find(receipts, "receipt_id", row["source_id"], row["current_source_version"])
        else:
            source = find(advices, "advice_id", row["source_id"], row["current_source_version"])
        if source is None:
            raise ValueError(
                "%s: current_source_version must name a stored %s version of %r; none exists for version %r"
                % (where, row["source_type"], row["source_id"], row["current_source_version"])
            )
        if source["discrepancy_amount_cents"] != row["current_discrepancy_amount_cents"]:
            raise ValueError(
                "%s: current_discrepancy_amount_cents must equal the source discrepancy %d, got %d"
                % (where, source["discrepancy_amount_cents"], row["current_discrepancy_amount_cents"])
            )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class SaginawCommerce:
    """Treasury operations console for Saginaw Commerce Bank."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------- internal helpers ----------------
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _refs_of(self, reference_type: str) -> Dict[str, CashReference]:
        return {
            row.reference_id: row
            for row in self.config.references.values()
            if row.reference_type == reference_type
        }

    def _denomination_values(self) -> Dict[str, int]:
        values: Dict[str, int] = {}
        for row in self.config.references.values():
            if row.reference_type == "denomination" and row.unit_value_cents is not None:
                values[row.reference_id] = row.unit_value_cents
        return values

    def _require_reference(self, reference_type: str, reference_id: str, field: str) -> None:
        table = self._refs_of(reference_type)
        if reference_id not in table:
            raise ToolRefusal(
                "unknown_reference",
                "%s %r is not a known %s reference; known values: %s"
                % (field, reference_id, reference_type.replace("_", " "), sorted(table)),
                field,
            )

    def _current(self, collection, id_field: str, record_id: str):
        best = None
        for row in collection.values():
            if getattr(row, id_field) != record_id:
                continue
            version = getattr(row, "version", None)
            if version is None:
                continue
            if best is None or version > best.version:
                best = row
        return best

    def _version(self, collection, id_field: str, record_id: str, version: int):
        for row in collection.values():
            if getattr(row, id_field) == record_id and getattr(row, "version", None) == version:
                return row
        return None

    def _draft(self, collection, record_id: str):
        return collection.get("%s#draft" % record_id)

    def _orders_for_allocation(self, allocation_id: str) -> List[str]:
        found: List[str] = []
        for row in self.config.cash_orders.values():
            if row.source_allocation_id == allocation_id and row.order_id not in found:
                found.append(row.order_id)
        return sorted(found)

    def _pickup_evidence(self, order_id: str) -> bool:
        """True when any stored carrier confirmation for the order is not VOID."""
        for row in self.config.delivery_confirmations.values():
            if row.order_id == order_id and row.status != "VOID":
                return True
        return False

    def _advice_received(self, pickup_id: str) -> bool:
        for row in self.config.deposit_advices.values():
            if row.pickup_id == pickup_id:
                return True
        return False

    def _parse_lines(self, raw_lines, destination_type: str):
        entries = _as_list(raw_lines, "lines")
        if not entries:
            raise ToolRefusal("invalid_lines", "lines must contain at least one denomination line", "lines")
        denominations = self._denomination_values()
        parsed: List[CashOrderLine] = []
        total = 0
        for index, entry in enumerate(entries):
            if not isinstance(entry, dict):
                raise ToolRefusal(
                    "invalid_lines",
                    "lines[%d] must be an object with denomination_code and quantity" % index,
                    "lines",
                )
            if set(entry.keys()) != {"denomination_code", "quantity"}:
                raise ToolRefusal(
                    "invalid_lines",
                    "lines[%d] must contain exactly denomination_code and quantity, got %s"
                    % (index, sorted(entry.keys())),
                    "lines",
                )
            code = _as_str(entry["denomination_code"], "lines[%d].denomination_code" % index)
            quantity = _as_int(entry["quantity"], "lines[%d].quantity" % index, minimum=1)
            if code not in denominations:
                raise ToolRefusal(
                    "unknown_denomination",
                    "lines[%d].denomination_code %r is not a known denomination; known codes: %s"
                    % (index, code, sorted(denominations)),
                    "lines",
                )
            if destination_type == "ATM" and code == "USD_QUARTER_ROLL":
                raise ToolRefusal(
                    "invalid_denomination",
                    "lines[%d].denomination_code USD_QUARTER_ROLL cannot be ordered for an ATM destination" % index,
                    "lines",
                )
            parsed.append(CashOrderLine(denomination_code=code, quantity=quantity))
            total += quantity * denominations[code]
        return parsed, total

    @staticmethod
    def _lines_payload(lines: List[CashOrderLine]) -> List[dict]:
        return [{"denomination_code": line.denomination_code, "quantity": line.quantity} for line in lines]

    @staticmethod
    def _request_wire(row: AtmReplenishmentRequest) -> dict:
        return {
            "request_id": row.request_id,
            "version": row.version,
            "predecessor_version": row.predecessor_version,
            "atm_site_id": row.atm_site_id,
            "requested_amount_cents": row.requested_amount_cents,
            "currency": row.currency,
            "requested_delivery_date": row.requested_delivery_date,
            "status": row.status,
        }

    @staticmethod
    def _allocation_wire(row: AtmAllocation) -> dict:
        return {
            "allocation_id": row.allocation_id,
            "version": row.version,
            "predecessor_version": row.predecessor_version,
            "request_id": row.request_id,
            "request_version": row.request_version,
            "atm_site_id": row.atm_site_id,
            "approved_amount_cents": row.approved_amount_cents,
            "currency": row.currency,
            "expected_delivery_date": row.expected_delivery_date,
            "status": row.status,
        }

    def _cash_order_wire(self, row: CashOrder) -> dict:
        return {
            "order_id": row.order_id,
            "version": row.version,
            "predecessor_version": row.predecessor_version,
            "source_allocation_id": row.source_allocation_id,
            "destination_type": row.destination_type,
            "destination_id": row.destination_id,
            "currency": row.currency,
            "lines": self._lines_payload(row.lines),
            "total_amount_cents": row.total_amount_cents,
            "requested_delivery_date": row.requested_delivery_date,
            "status": row.status,
        }

    def _cash_order_draft_view(self, row: CashOrder) -> dict:
        body = self._cash_order_wire(row)
        body["version"] = None
        body["status"] = None
        body["draft_action"] = row.draft_action
        body["source_allocation_version"] = row.source_allocation_version
        return body

    @staticmethod
    def _pickup_wire(row: DepositPickupRequest) -> dict:
        return {
            "pickup_id": row.pickup_id,
            "version": row.version,
            "predecessor_version": row.predecessor_version,
            "branch_id": row.branch_id,
            "declared_amount_cents": row.declared_amount_cents,
            "currency": row.currency,
            "bag_count": row.bag_count,
            "scheduled_pickup_at": row.scheduled_pickup_at,
            "status": row.status,
        }

    def _pickup_draft_view(self, row: DepositPickupRequest) -> dict:
        body = self._pickup_wire(row)
        body["version"] = None
        body["status"] = None
        body["draft_action"] = row.draft_action
        return body

    @staticmethod
    def _confirmation_wire(row: DeliveryConfirmation) -> dict:
        return {
            "confirmation_id": row.confirmation_id,
            "version": row.version,
            "predecessor_version": row.predecessor_version,
            "dispatch_id": row.dispatch_id,
            "dispatch_version": row.dispatch_version,
            "order_id": row.order_id,
            "order_version": row.order_version,
            "destination_type": row.destination_type,
            "destination_id": row.destination_id,
            "delivered_amount_cents": row.delivered_amount_cents,
            "currency": row.currency,
            "seal_number": row.seal_number,
            "delivered_at": row.delivered_at,
            "discrepancy_amount_cents": row.discrepancy_amount_cents,
            "status": row.status,
        }

    @staticmethod
    def _advice_wire(row: DepositAdvice) -> dict:
        return {
            "advice_id": row.advice_id,
            "version": row.version,
            "predecessor_version": row.predecessor_version,
            "pickup_id": row.pickup_id,
            "pickup_version": row.pickup_version,
            "branch_id": row.branch_id,
            "counted_amount_cents": row.counted_amount_cents,
            "currency": row.currency,
            "discrepancy_amount_cents": row.discrepancy_amount_cents,
            "status": row.status,
        }

    @staticmethod
    def _receipt_view(row: VaultReceiptAcceptance) -> dict:
        return {
            "receipt_id": row.receipt_id,
            "version": row.version,
            "predecessor_version": row.predecessor_version,
            "confirmation_id": row.confirmation_id,
            "confirmation_version": row.confirmation_version,
            "order_id": row.order_id,
            "order_version": row.order_version,
            "destination_type": row.destination_type,
            "destination_id": row.destination_id,
            "received_amount_cents": row.received_amount_cents,
            "ordered_amount_cents": row.ordered_amount_cents,
            "discrepancy_amount_cents": row.discrepancy_amount_cents,
            "currency": row.currency,
            "seal_number": row.seal_number,
            "accepted_at": row.accepted_at,
            "accepting_operator": row.accepting_operator,
            "status": row.status,
            "reason": row.reason,
        }

    @staticmethod
    def _case_view(row: DiscrepancyCase) -> dict:
        return {
            "case_id": row.case_id,
            "status": row.status,
            "source_type": row.source_type,
            "source_id": row.source_id,
            "source_version": row.source_version,
            "current_source_version": row.current_source_version,
            "current_discrepancy_amount_cents": row.current_discrepancy_amount_cents,
            "currency": row.currency,
            "peer_reference_id": row.peer_reference_id,
            "review_note": row.review_note,
            "closure_evidence": row.closure_evidence,
            "opened_at": row.opened_at,
            "closed_at": row.closed_at,
            "stale": row.stale,
        }

    def _next_receipt_id(self) -> str:
        highest = 0
        for row in self.config.vault_receipts.values():
            match = re.fullmatch(r"RCPT-(\d+)", row.receipt_id)
            if match:
                highest = max(highest, int(match.group(1)))
        return "RCPT-%04d" % (highest + 1)

    def _next_case_id(self) -> str:
        highest = 0
        for case_id in self.config.discrepancy_cases:
            match = re.fullmatch(r"CASE-(\d+)", case_id)
            if match:
                highest = max(highest, int(match.group(1)))
        return "CASE-%04d" % (highest + 1)

    def _refresh_cases(self, source_type: str, source_id: str, new_version: int, new_discrepancy: int) -> None:
        for case in self.config.discrepancy_cases.values():
            if case.source_type != source_type or case.source_id != source_id:
                continue
            if case.source_version < new_version:
                case.stale = True
                if case.status == "OPEN":
                    case.current_source_version = new_version
                    case.current_discrepancy_amount_cents = new_discrepancy

    # ---------------- received: ATM replenishment requests ----------------
    @tool
    def import_replenishment_request(
        self,
        request_id: str,
        version: int,
        predecessor_version: Optional[int],
        atm_site_id: str,
        requested_amount_cents: int,
        currency: str,
        requested_delivery_date: DateStr,
        status: str,
    ) -> dict:
        """Receive one MeridianATM ATM replenishment request version into the bank console.

        Stores the wire values verbatim as an immutable version so the request can be answered
        by an ATM allocation. Version 1 must be SUBMITTED with a null predecessor; a later
        version must be the next version, name the current version as predecessor, and may be
        SUBMITTED or WITHDRAWN. An exact duplicate of a stored version is refused with no write.

        Args:
            request_id: MeridianATM request business ID, exact string.
            version: Integer request version starting at 1.
            predecessor_version: Null for version 1; otherwise the exact replaced version.
            atm_site_id: ATM site reference ID such as ATM-0142.
            requested_amount_cents: Requested USD amount in integer cents, zero or greater.
            currency: Must be USD.
            requested_delivery_date: Requested delivery date, YYYY-MM-DD, on a business day
                between 2026-09-08 and 2026-11-25 (historical dates are accepted).
            status: SUBMITTED or WITHDRAWN.

        Returns:
            The stored request version with every wire field, or an error envelope when the
            version, reference, amount, currency, date or status is rejected.
        """
        try:
            request_id = _as_str(request_id, "request_id")
            if request_id.strip() == "":
                raise ToolRefusal("invalid_value", "request_id must be a non-empty string", "request_id")
            version = _as_int(version, "version", minimum=1)
            predecessor_version = _as_optional_int(predecessor_version, "predecessor_version", minimum=1)
            atm_site_id = _as_str(atm_site_id, "atm_site_id")
            requested_amount_cents = _as_int(requested_amount_cents, "requested_amount_cents", minimum=0)
            currency = _as_str(currency, "currency")
            status = _as_str(status, "status")
            if currency != CURRENCY:
                raise ToolRefusal("invalid_currency", "currency must be USD, got %r" % currency, "currency")
            if status not in ("SUBMITTED", "WITHDRAWN"):
                raise ToolRefusal(
                    "invalid_status", "status must be SUBMITTED or WITHDRAWN, got %r" % status, "status"
                )
            self._require_reference("atm_site", atm_site_id, "atm_site_id")
            delivery_date = _require_business_day(
                _parse_calendar_date(requested_delivery_date, "requested_delivery_date"), "requested_delivery_date"
            )

            key = "%s#%d" % (request_id, version)
            if key in self.config.atm_requests:
                raise ToolRefusal(
                    "duplicate_version",
                    "request_id %s version %d already exists" % (request_id, version),
                    "version",
                )
            current = self._current(self.config.atm_requests, "request_id", request_id)
            if version == 1:
                if predecessor_version is not None:
                    raise ToolRefusal(
                        "invalid_predecessor",
                        "version 1 must have predecessor_version null, got %d" % predecessor_version,
                        "predecessor_version",
                    )
                if status == "WITHDRAWN":
                    raise ToolRefusal(
                        "invalid_status", "version 1 cannot be WITHDRAWN; it must be SUBMITTED", "status"
                    )
            else:
                if current is None:
                    raise ToolRefusal(
                        "unknown_predecessor",
                        "request_id %s has no stored version, so version %d cannot be received; start at version 1"
                        % (request_id, version),
                        "predecessor_version",
                    )
                if version != current.version + 1:
                    raise ToolRefusal(
                        "invalid_version",
                        "next receivable version for %s is %d, got %d" % (request_id, current.version + 1, version),
                        "version",
                    )
                if predecessor_version != current.version:
                    raise ToolRefusal(
                        "invalid_predecessor",
                        "predecessor_version must be %d, got %s"
                        % (current.version, "null" if predecessor_version is None else predecessor_version),
                        "predecessor_version",
                    )

            record = AtmReplenishmentRequest(
                record_key=key,
                request_id=request_id,
                version=version,
                predecessor_version=predecessor_version,
                atm_site_id=atm_site_id,
                requested_amount_cents=requested_amount_cents,
                currency=CURRENCY,
                requested_delivery_date=delivery_date.isoformat(),
                status=status,
            )
            self.config.atm_requests[key] = record
            return self._request_wire(record)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except ValidationError as error:
            return ToolRefusal("invalid_request", str(error), "request_id").envelope()

    # ---------------- ATM allocation drafts and export ----------------
    @tool
    def save_atm_allocation_draft(
        self,
        allocation_id: str,
        request_id: str,
        request_version: int,
        atm_site_id: str,
        approved_amount_cents: int,
        currency: str,
        expected_delivery_date: DateStr,
    ) -> dict:
        """Create or replace the unsent draft of an ATM allocation for a pinned request version.

        The pinned request_id and request_version must exist, atm_site_id must equal that
        request version's ATM site, and the approved amount must be between zero (denial) and
        the pinned request's requested amount. The draft stays local until export_atm_allocation.

        Args:
            allocation_id: Bank allocation business ID supplied by the operator.
            request_id: ATM replenishment request business ID from list_records.
            request_version: Exact request version being answered.
            atm_site_id: ATM site reference ID matching the pinned request.
            approved_amount_cents: Approved USD amount in integer cents; zero means denial.
            currency: Must be USD.
            expected_delivery_date: Expected delivery date, YYYY-MM-DD, a business day in the
                activity window and not earlier than the pinned request's delivery date.

        Returns:
            The stored draft with version null, status null, is_draft true, the pinned request
            fields and the derived allocation fields, or an error envelope.
        """
        try:
            allocation_id = _as_str(allocation_id, "allocation_id")
            request_id = _as_str(request_id, "request_id")
            request_version = _as_int(request_version, "request_version", minimum=1)
            atm_site_id = _as_str(atm_site_id, "atm_site_id")
            approved_amount_cents = _as_int(approved_amount_cents, "approved_amount_cents", minimum=0)
            currency = _as_str(currency, "currency")
            if currency != CURRENCY:
                raise ToolRefusal("invalid_currency", "currency must be USD, got %r" % currency, "currency")
            if allocation_id.strip() == "":
                raise ToolRefusal("invalid_value", "allocation_id must be a non-empty string", "allocation_id")

            request = self._version(self.config.atm_requests, "request_id", request_id, request_version)
            if request is None:
                raise ToolRefusal(
                    "unknown_request_version",
                    "request_id %s version %d is not stored; known request IDs: %s"
                    % (request_id, request_version, sorted({row.request_id for row in self.config.atm_requests.values()})),
                    "request_version",
                )
            if request.atm_site_id != atm_site_id:
                raise ToolRefusal(
                    "atm_site_mismatch",
                    "atm_site_id must equal the pinned request atm_site_id %s, got %s"
                    % (request.atm_site_id, atm_site_id),
                    "atm_site_id",
                )
            if approved_amount_cents > request.requested_amount_cents:
                raise ToolRefusal(
                    "invalid_amount",
                    "approved_amount_cents may not exceed the pinned request amount %d, got %d"
                    % (request.requested_amount_cents, approved_amount_cents),
                    "approved_amount_cents",
                )
            expected = _require_business_day(
                _parse_calendar_date(expected_delivery_date, "expected_delivery_date"), "expected_delivery_date"
            )
            request_date = _parse_calendar_date(request.requested_delivery_date, "requested_delivery_date")
            if expected < request_date:
                raise ToolRefusal(
                    "invalid_delivery_date",
                    "expected_delivery_date %s precedes the pinned request date %s"
                    % (expected.isoformat(), request_date.isoformat()),
                    "expected_delivery_date",
                )

            current = self._current(self.config.atm_allocations, "allocation_id", allocation_id)
            if current is not None and current.status == "DENIED":
                raise ToolRefusal(
                    "terminal_allocation",
                    "allocation %s version %d is DENIED and terminal; no further draft may be saved"
                    % (allocation_id, current.version),
                    "allocation_id",
                )

            draft = AtmAllocation(
                record_key="%s#draft" % allocation_id,
                allocation_id=allocation_id,
                version=None,
                predecessor_version=None if current is None else current.version,
                request_id=request_id,
                request_version=request_version,
                atm_site_id=atm_site_id,
                approved_amount_cents=approved_amount_cents,
                currency=CURRENCY,
                expected_delivery_date=expected.isoformat(),
                status=None,
                is_draft=True,
            )
            self.config.atm_allocations[draft.record_key] = draft
            body = self._allocation_wire(draft)
            body["is_draft"] = True
            return body
        except ToolRefusal as refusal:
            return refusal.envelope()
        except ValidationError as error:
            return ToolRefusal("invalid_draft", str(error), "allocation_id").envelope()

    @tool
    def export_atm_allocation(self, allocation_id: str) -> dict:
        """Emit the pending ATM allocation draft as the next version to MeridianATM.

        A new or re-approval version may answer only the current SUBMITTED request version and
        is refused once the allocation is DENIED. When the pinned request was withdrawn or
        superseded, only a DENIED version with approved_amount_cents zero may be exported, and
        only after every dependent cash order without a non-VOID delivery confirmation is
        CANCELLED. Approvals may not promise delivery before the earliest allowed date.

        Args:
            allocation_id: Allocation business ID whose pending draft should be exported.

        Returns:
            The exported allocation version with exactly the wire keys (allocation_id, version,
            predecessor_version, request_id, request_version, atm_site_id,
            approved_amount_cents, currency, expected_delivery_date, status), or an error
            envelope when the draft is stale or the request state forbids it.
        """
        try:
            allocation_id = _as_str(allocation_id, "allocation_id")
            draft = self._draft(self.config.atm_allocations, allocation_id)
            if draft is None:
                raise ToolRefusal(
                    "no_draft",
                    "no unsent draft allocation %s exists; call save_atm_allocation_draft first" % allocation_id,
                    "allocation_id",
                )
            current = self._current(self.config.atm_allocations, "allocation_id", allocation_id)
            current_version = None if current is None else current.version
            if draft.predecessor_version != current_version:
                raise ToolRefusal(
                    "stale_draft",
                    "draft for %s was prepared against version %s but the current allocation version is %s; save the draft again"
                    % (allocation_id, draft.predecessor_version, current_version),
                    "allocation_id",
                )
            if current is not None and current.status == "DENIED":
                raise ToolRefusal(
                    "terminal_allocation",
                    "allocation %s version %d is DENIED and terminal" % (allocation_id, current.version),
                    "allocation_id",
                )

            request = self._version(self.config.atm_requests, "request_id", draft.request_id, draft.request_version)
            if request is None:
                raise ToolRefusal(
                    "unknown_request_version",
                    "pinned request %s version %d is not stored" % (draft.request_id, draft.request_version),
                    "request_version",
                )
            if request.atm_site_id != draft.atm_site_id:
                raise ToolRefusal(
                    "atm_site_mismatch",
                    "draft atm_site_id must equal the pinned request atm_site_id %s, got %s"
                    % (request.atm_site_id, draft.atm_site_id),
                    "atm_site_id",
                )
            expected = _require_business_day(
                _parse_calendar_date(draft.expected_delivery_date, "expected_delivery_date"), "expected_delivery_date"
            )
            now = self._now()
            current_request = self._current(self.config.atm_requests, "request_id", draft.request_id)
            answering_current = (
                current_request is not None
                and current_request.version == draft.request_version
                and current_request.status == "SUBMITTED"
            )

            if answering_current:
                if draft.approved_amount_cents > request.requested_amount_cents:
                    raise ToolRefusal(
                        "invalid_amount",
                        "approved_amount_cents may not exceed the pinned request amount %d, got %d"
                        % (request.requested_amount_cents, draft.approved_amount_cents),
                        "approved_amount_cents",
                    )
                if draft.approved_amount_cents == request.requested_amount_cents:
                    status = "APPROVED"
                elif draft.approved_amount_cents == 0:
                    status = "DENIED"
                else:
                    status = "PARTIAL"
                if status != "DENIED":
                    earliest = _earliest_delivery_date(now)
                    if expected < earliest:
                        raise ToolRefusal(
                            "invalid_delivery_date",
                            "expected_delivery_date %s precedes the earliest allowed delivery date %s"
                            % (expected.isoformat(), earliest.isoformat()),
                            "expected_delivery_date",
                        )
            else:
                if draft.approved_amount_cents != 0:
                    raise ToolRefusal(
                        "invalid_amount",
                        "request %s version %d is no longer the current SUBMITTED request (%s); only a DENIED version with approved_amount_cents 0 may be exported"
                        % (
                            draft.request_id,
                            draft.request_version,
                            "withdrawn" if current_request is not None and current_request.status == "WITHDRAWN" else "superseded",
                        ),
                        "approved_amount_cents",
                    )
                status = "DENIED"
                for order_id in self._orders_for_allocation(allocation_id):
                    order = self._current(self.config.cash_orders, "order_id", order_id)
                    if order is None or order.status == "CANCELLED":
                        continue
                    if not self._pickup_evidence(order_id):
                        raise ToolRefusal(
                            "dependent_order_open",
                            "allocation %s cannot be retracted while cash order %s version %d is %s and has no non-VOID delivery confirmation; cancel it first"
                            % (allocation_id, order_id, order.version, order.status),
                            "allocation_id",
                        )

            version = 1 if current is None else current.version + 1
            record = AtmAllocation(
                record_key="%s#%d" % (allocation_id, version),
                allocation_id=allocation_id,
                version=version,
                predecessor_version=current_version,
                request_id=draft.request_id,
                request_version=draft.request_version,
                atm_site_id=draft.atm_site_id,
                approved_amount_cents=draft.approved_amount_cents,
                currency=CURRENCY,
                expected_delivery_date=expected.isoformat(),
                status=status,
                is_draft=False,
            )
            self.config.atm_allocations[record.record_key] = record
            del self.config.atm_allocations[draft.record_key]
            return self._allocation_wire(record)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except ValidationError as error:
            return ToolRefusal("invalid_export", str(error), "allocation_id").envelope()

    # ---------------- cash order drafts and export ----------------
    @tool
    def save_cash_order_draft(
        self,
        order_id: str,
        action: Literal["CONFIRM", "CORRECT", "CANCEL"],
        source_allocation_id: Optional[str],
        destination_type: Literal["BRANCH", "ATM"],
        destination_id: str,
        currency: str,
        lines: List[dict],
        requested_delivery_date: DateStr,
    ) -> dict:
        """Create or replace an unsent cash-order draft for a branch or ATM destination.

        CONFIRM is allowed only when no version was exported yet; CORRECT and CANCEL require a
        current exported version that is not CANCELLED. Lines must use known denomination
        codes, positive quantities, and the total is derived exactly from their unit values.
        BRANCH orders carry a null source_allocation_id; ATM orders must name a current APPROVED
        or PARTIAL allocation for the same ATM site whose approved amount covers the total.
        CANCEL is refused once any non-void delivery confirmation names the order, and it copies
        the current version unchanged.

        Args:
            order_id: Bank cash order business ID supplied by the operator.
            action: CONFIRM for the first version, CORRECT for a corrected version, CANCEL for a
                terminal cancellation.
            source_allocation_id: Null for BRANCH; the ATM allocation ID for ATM.
            destination_type: BRANCH or ATM.
            destination_id: Branch ID for BRANCH, ATM site ID for ATM.
            currency: Must be USD.
            lines: Ordered array of objects with denomination_code string and positive integer
                quantity.
            requested_delivery_date: Delivery date, YYYY-MM-DD, a business day in the activity
                window; a draft without pickup evidence may not precede the earliest allowed
                delivery date.

        Returns:
            The stored draft with version null, status null, derived total_amount_cents, the
            local source_allocation_version and draft_action, or an error envelope.
        """
        try:
            order_id = _as_str(order_id, "order_id")
            if order_id.strip() == "":
                raise ToolRefusal("invalid_value", "order_id must be a non-empty string", "order_id")
            action = _as_str(action, "action")
            if action not in ("CONFIRM", "CORRECT", "CANCEL"):
                raise ToolRefusal("invalid_action", "action must be CONFIRM, CORRECT or CANCEL, got %r" % action, "action")
            destination_type = _as_str(destination_type, "destination_type")
            if destination_type not in ("BRANCH", "ATM"):
                raise ToolRefusal(
                    "invalid_destination_type", "destination_type must be BRANCH or ATM, got %r" % destination_type, "destination_type"
                )
            destination_id = _as_str(destination_id, "destination_id")
            currency = _as_str(currency, "currency")
            if currency != CURRENCY:
                raise ToolRefusal("invalid_currency", "currency must be USD, got %r" % currency, "currency")
            if source_allocation_id is not None:
                source_allocation_id = _as_str(source_allocation_id, "source_allocation_id")
            _as_list(lines, "lines")
            _as_str(requested_delivery_date, "requested_delivery_date")

            current = self._current(self.config.cash_orders, "order_id", order_id)
            if action == "CONFIRM":
                if current is not None:
                    raise ToolRefusal(
                        "already_exported",
                        "order_id %s already has exported version %d; use CORRECT or CANCEL" % (order_id, current.version),
                        "action",
                    )
            else:
                if current is None:
                    raise ToolRefusal(
                        "no_exported_version",
                        "order_id %s has no exported version; use CONFIRM for the first version" % order_id,
                        "action",
                    )
                if current.status == "CANCELLED":
                    raise ToolRefusal(
                        "terminal_order",
                        "order_id %s version %d is CANCELLED and terminal" % (order_id, current.version),
                        "action",
                    )

            now = self._now()
            evidence = self._pickup_evidence(order_id)

            if action == "CANCEL":
                if evidence:
                    raise ToolRefusal(
                        "pickup_recorded",
                        "order_id %s has a non-VOID delivery confirmation, so it can no longer be cancelled; export a CORRECTED version instead"
                        % order_id,
                        "action",
                    )
                draft = CashOrder(
                    record_key="%s#draft" % order_id,
                    order_id=order_id,
                    version=None,
                    predecessor_version=current.version,
                    source_allocation_id=current.source_allocation_id,
                    source_allocation_version=current.source_allocation_version,
                    destination_type=current.destination_type,
                    destination_id=current.destination_id,
                    currency=current.currency,
                    lines=list(current.lines),
                    total_amount_cents=current.total_amount_cents,
                    requested_delivery_date=current.requested_delivery_date,
                    status=None,
                    draft_action="CANCEL",
                    exported_at=None,
                    is_draft=True,
                )
                self.config.cash_orders[draft.record_key] = draft
                return self._cash_order_draft_view(draft)

            if destination_type == "BRANCH":
                if source_allocation_id is not None:
                    raise ToolRefusal(
                        "invalid_source_allocation",
                        "BRANCH orders must have source_allocation_id null, got %r" % source_allocation_id,
                        "source_allocation_id",
                    )
                self._require_reference("branch", destination_id, "destination_id")
                allocation_version = None
            else:
                if source_allocation_id is None:
                    raise ToolRefusal(
                        "missing_source_allocation",
                        "ATM orders require source_allocation_id naming a current approved allocation",
                        "source_allocation_id",
                    )
                self._require_reference("atm_site", destination_id, "destination_id")

            parsed_lines, total = self._parse_lines(lines, destination_type)

            if destination_type == "ATM":
                allocation = self._current(self.config.atm_allocations, "allocation_id", source_allocation_id)
                if allocation is None:
                    raise ToolRefusal(
                        "unknown_allocation",
                        "source_allocation_id %r has no exported allocation version; known allocations: %s"
                        % (source_allocation_id, sorted({row.allocation_id for row in self.config.atm_allocations.values()})),
                        "source_allocation_id",
                    )
                if allocation.status not in ("APPROVED", "PARTIAL"):
                    raise ToolRefusal(
                        "unusable_allocation",
                        "allocation %s version %d is %s; an APPROVED or PARTIAL allocation is required"
                        % (source_allocation_id, allocation.version, allocation.status),
                        "source_allocation_id",
                    )
                if allocation.atm_site_id != destination_id:
                    raise ToolRefusal(
                        "destination_mismatch",
                        "allocation %s version %d covers ATM site %s, not %s"
                        % (source_allocation_id, allocation.version, allocation.atm_site_id, destination_id),
                        "destination_id",
                    )
                if allocation.approved_amount_cents < total:
                    raise ToolRefusal(
                        "amount_exceeds_allocation",
                        "order total %d exceeds the approved amount %d of allocation %s version %d"
                        % (total, allocation.approved_amount_cents, source_allocation_id, allocation.version),
                        "lines",
                    )
                allocation_version = allocation.version

            delivery_date = _require_business_day(
                _parse_calendar_date(requested_delivery_date, "requested_delivery_date"), "requested_delivery_date"
            )
            if not evidence:
                earliest = _earliest_delivery_date(now)
                if delivery_date < earliest:
                    raise ToolRefusal(
                        "invalid_delivery_date",
                        "requested_delivery_date %s precedes the earliest allowed delivery date %s"
                        % (delivery_date.isoformat(), earliest.isoformat()),
                        "requested_delivery_date",
                    )

            if action == "CORRECT":
                unchanged = (
                    current.destination_type == destination_type
                    and current.destination_id == destination_id
                    and current.source_allocation_id == source_allocation_id
                    and current.total_amount_cents == total
                    and current.requested_delivery_date == delivery_date.isoformat()
                    and self._lines_payload(current.lines) == self._lines_payload(parsed_lines)
                )
                if unchanged:
                    raise ToolRefusal(
                        "no_change",
                        "CORRECT must change destination, source allocation, lines, total or requested_delivery_date of order %s version %d"
                        % (order_id, current.version),
                        "action",
                    )

            draft = CashOrder(
                record_key="%s#draft" % order_id,
                order_id=order_id,
                version=None,
                predecessor_version=None if current is None else current.version,
                source_allocation_id=source_allocation_id,
                source_allocation_version=allocation_version,
                destination_type=destination_type,
                destination_id=destination_id,
                currency=CURRENCY,
                lines=parsed_lines,
                total_amount_cents=total,
                requested_delivery_date=delivery_date.isoformat(),
                status=None,
                draft_action=action,
                exported_at=None,
                is_draft=True,
            )
            self.config.cash_orders[draft.record_key] = draft
            return self._cash_order_draft_view(draft)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except ValidationError as error:
            return ToolRefusal("invalid_draft", str(error), "order_id").envelope()

    @tool
    def export_cash_order(self, order_id: str) -> dict:
        """Emit the pending cash-order draft as the next version to Saginaw Cash Center.

        Revalidates destination, denomination lines, derived total and, for ATM orders, the
        locally pinned allocation version: if that allocation version is no longer current or no
        longer covers the total, only cancellation may proceed. CONFIRM emits CONFIRMED,
        CORRECT emits CORRECTED and must change a field, CANCEL emits CANCELLED and is allowed
        only while no non-VOID delivery confirmation names the order. After pickup evidence only
        a CORRECTED version may be exported, and it may keep a historical delivery date.

        Args:
            order_id: Cash order business ID whose pending draft should be exported.

        Returns:
            The exported cash order version with exactly the wire keys (order_id, version,
            predecessor_version, source_allocation_id, destination_type, destination_id,
            currency, lines, total_amount_cents, requested_delivery_date, status), or an error
            envelope.
        """
        try:
            order_id = _as_str(order_id, "order_id")
            draft = self._draft(self.config.cash_orders, order_id)
            if draft is None:
                raise ToolRefusal(
                    "no_draft",
                    "no unsent draft cash order %s exists; call save_cash_order_draft first" % order_id,
                    "order_id",
                )
            current = self._current(self.config.cash_orders, "order_id", order_id)
            current_version = None if current is None else current.version
            if draft.predecessor_version != current_version:
                raise ToolRefusal(
                    "stale_draft",
                    "draft for %s was prepared against version %s but the current order version is %s; save the draft again"
                    % (order_id, draft.predecessor_version, current_version),
                    "order_id",
                )
            if current is not None and current.status == "CANCELLED":
                raise ToolRefusal(
                    "terminal_order",
                    "order_id %s version %d is CANCELLED and terminal" % (order_id, current.version),
                    "order_id",
                )
            now = self._now()
            evidence = self._pickup_evidence(order_id)
            action = draft.draft_action

            if action == "CONFIRM" and current is not None:
                raise ToolRefusal(
                    "already_exported",
                    "order_id %s already has exported version %d; CORRECT or CANCEL is required" % (order_id, current.version),
                    "order_id",
                )
            if action in ("CORRECT", "CANCEL") and current is None:
                raise ToolRefusal(
                    "no_exported_version",
                    "order_id %s has no exported version to correct or cancel" % order_id,
                    "order_id",
                )

            if action == "CANCEL":
                if evidence:
                    raise ToolRefusal(
                        "pickup_recorded",
                        "order_id %s has a non-VOID delivery confirmation, so it can no longer be cancelled"
                        % order_id,
                        "order_id",
                    )
                unchanged = (
                    draft.source_allocation_id == current.source_allocation_id
                    and draft.source_allocation_version == current.source_allocation_version
                    and draft.destination_type == current.destination_type
                    and draft.destination_id == current.destination_id
                    and draft.total_amount_cents == current.total_amount_cents
                    and draft.requested_delivery_date == current.requested_delivery_date
                    and self._lines_payload(draft.lines) == self._lines_payload(current.lines)
                )
                if not unchanged:
                    raise ToolRefusal(
                        "cancel_mismatch",
                        "a CANCEL version must copy current version %d of %s unchanged; save the draft again"
                        % (current.version, order_id),
                        "order_id",
                    )
                status = "CANCELLED"
            else:
                if draft.destination_type == "BRANCH":
                    if draft.source_allocation_id is not None:
                        raise ToolRefusal(
                            "invalid_source_allocation",
                            "BRANCH orders must have source_allocation_id null, got %r" % draft.source_allocation_id,
                            "order_id",
                        )
                    self._require_reference("branch", draft.destination_id, "destination_id")
                else:
                    if draft.source_allocation_id is None or draft.source_allocation_version is None:
                        raise ToolRefusal(
                            "missing_source_allocation",
                            "ATM order %s must pin a source allocation and its version" % order_id,
                            "source_allocation_id",
                        )
                    self._require_reference("atm_site", draft.destination_id, "destination_id")
                    allocation = self._version(
                        self.config.atm_allocations,
                        "allocation_id",
                        draft.source_allocation_id,
                        draft.source_allocation_version,
                    )
                    if allocation is None:
                        raise ToolRefusal(
                            "unknown_allocation",
                            "pinned allocation %s version %d is not stored"
                            % (draft.source_allocation_id, draft.source_allocation_version),
                            "source_allocation_id",
                        )
                    current_allocation = self._current(
                        self.config.atm_allocations, "allocation_id", draft.source_allocation_id
                    )
                    if current_allocation is None or current_allocation.version != allocation.version:
                        raise ToolRefusal(
                            "stale_allocation",
                            "order %s pins allocation %s version %d but the current allocation version is %s; only cancellation may proceed"
                            % (
                                order_id,
                                draft.source_allocation_id,
                                allocation.version,
                                "none" if current_allocation is None else current_allocation.version,
                            ),
                            "source_allocation_id",
                        )
                    if allocation.status not in ("APPROVED", "PARTIAL"):
                        raise ToolRefusal(
                            "unusable_allocation",
                            "allocation %s version %d is %s; an APPROVED or PARTIAL allocation is required"
                            % (draft.source_allocation_id, allocation.version, allocation.status),
                            "source_allocation_id",
                        )
                    if allocation.atm_site_id != draft.destination_id:
                        raise ToolRefusal(
                            "destination_mismatch",
                            "allocation %s version %d covers ATM site %s, not %s"
                            % (draft.source_allocation_id, allocation.version, allocation.atm_site_id, draft.destination_id),
                            "destination_id",
                        )
                    if allocation.approved_amount_cents < draft.total_amount_cents:
                        raise ToolRefusal(
                            "amount_exceeds_allocation",
                            "order total %d exceeds the approved amount %d of allocation %s version %d"
                            % (
                                draft.total_amount_cents,
                                allocation.approved_amount_cents,
                                draft.source_allocation_id,
                                allocation.version,
                            ),
                            "order_id",
                        )

                delivery_date = _require_business_day(
                    _parse_calendar_date(draft.requested_delivery_date, "requested_delivery_date"),
                    "requested_delivery_date",
                )
                if not evidence:
                    earliest = _earliest_delivery_date(now)
                    if delivery_date < earliest:
                        raise ToolRefusal(
                            "invalid_delivery_date",
                            "requested_delivery_date %s precedes the earliest allowed delivery date %s"
                            % (delivery_date.isoformat(), earliest.isoformat()),
                            "requested_delivery_date",
                        )
                if action == "CORRECT":
                    unchanged = (
                        current.destination_type == draft.destination_type
                        and current.destination_id == draft.destination_id
                        and current.source_allocation_id == draft.source_allocation_id
                        and current.total_amount_cents == draft.total_amount_cents
                        and current.requested_delivery_date == draft.requested_delivery_date
                        and self._lines_payload(current.lines) == self._lines_payload(draft.lines)
                    )
                    if unchanged:
                        raise ToolRefusal(
                            "no_change",
                            "CORRECT must change destination, source allocation, lines, total or requested_delivery_date of order %s version %d"
                            % (order_id, current.version),
                            "order_id",
                        )
                status = "CONFIRMED" if action == "CONFIRM" else "CORRECTED"
                draft.requested_delivery_date = delivery_date.isoformat()

            version = 1 if current is None else current.version + 1
            record = CashOrder(
                record_key="%s#%d" % (order_id, version),
                order_id=order_id,
                version=version,
                predecessor_version=current_version,
                source_allocation_id=draft.source_allocation_id,
                source_allocation_version=draft.source_allocation_version,
                destination_type=draft.destination_type,
                destination_id=draft.destination_id,
                currency=CURRENCY,
                lines=list(draft.lines),
                total_amount_cents=draft.total_amount_cents,
                requested_delivery_date=draft.requested_delivery_date,
                status=status,
                draft_action=None,
                exported_at=self.config.current_time,
                is_draft=False,
            )
            self.config.cash_orders[record.record_key] = record
            del self.config.cash_orders[draft.record_key]
            return self._cash_order_wire(record)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except ValidationError as error:
            return ToolRefusal("invalid_export", str(error), "order_id").envelope()

    # ---------------- deposit pickup drafts and export ----------------
    @tool
    def save_deposit_pickup_draft(
        self,
        pickup_id: str,
        action: Literal["REQUEST", "CANCEL"],
        branch_id: str,
        declared_amount_cents: int,
        currency: str,
        bag_count: int,
        scheduled_pickup_at: DateTimeStr,
    ) -> dict:
        """Create or replace the unsent draft of a branch deposit pickup request.

        REQUEST creates the first version or corrects the current REQUESTED version; CANCEL
        requires a current REQUESTED version and is refused at or after its scheduled pickup
        instant or once a deposit advice exists for the pickup, copying the current version
        unchanged. The scheduled instant must fall on an America/Detroit business day inside the
        activity window, and a draft without a passed pickup may not precede the earliest
        allowed pickup date.

        Args:
            pickup_id: Bank deposit pickup business ID supplied by the operator.
            action: REQUEST for the first or corrected request, CANCEL for a terminal
                cancellation.
            branch_id: Branch reference ID such as BR-0187.
            declared_amount_cents: Declared deposit USD amount in integer cents, zero or greater.
            currency: Must be USD.
            bag_count: Positive integer bag count.
            scheduled_pickup_at: Pickup instant as an ISO 8601 instant with an offset, e.g.
                2026-09-16T14:00:00Z.

        Returns:
            The stored draft with version null, status null, draft_action and every wire field
            of the pickup, or an error envelope.
        """
        try:
            pickup_id = _as_str(pickup_id, "pickup_id")
            if pickup_id.strip() == "":
                raise ToolRefusal("invalid_value", "pickup_id must be a non-empty string", "pickup_id")
            action = _as_str(action, "action")
            if action not in ("REQUEST", "CANCEL"):
                raise ToolRefusal("invalid_action", "action must be REQUEST or CANCEL, got %r" % action, "action")
            branch_id = _as_str(branch_id, "branch_id")
            declared_amount_cents = _as_int(declared_amount_cents, "declared_amount_cents", minimum=0)
            currency = _as_str(currency, "currency")
            if currency != CURRENCY:
                raise ToolRefusal("invalid_currency", "currency must be USD, got %r" % currency, "currency")
            bag_count = _as_int(bag_count, "bag_count", minimum=1)

            current = self._current(self.config.deposit_pickups, "pickup_id", pickup_id)
            now = self._now()

            if action == "REQUEST":
                if current is not None and current.status == "CANCELLED":
                    raise ToolRefusal(
                        "terminal_pickup",
                        "pickup_id %s version %d is CANCELLED and terminal" % (pickup_id, current.version),
                        "action",
                    )
            else:
                if current is None:
                    raise ToolRefusal(
                        "no_exported_version",
                        "pickup_id %s has no exported version; use REQUEST for the first version" % pickup_id,
                        "action",
                    )
                if current.status == "CANCELLED":
                    raise ToolRefusal(
                        "terminal_pickup",
                        "pickup_id %s version %d is CANCELLED and terminal" % (pickup_id, current.version),
                        "action",
                    )
                scheduled_current = _parse_instant(current.scheduled_pickup_at, "scheduled_pickup_at")
                if now >= scheduled_current:
                    raise ToolRefusal(
                        "pickup_passed",
                        "pickup_id %s version %d was scheduled for %s and the current time is %s; the bags are in custody, so the request can no longer be cancelled"
                        % (pickup_id, current.version, current.scheduled_pickup_at, self.config.current_time),
                        "action",
                    )
                if self._advice_received(pickup_id):
                    raise ToolRefusal(
                        "advice_received",
                        "pickup_id %s already has a deposit advice, so it can no longer be cancelled" % pickup_id,
                        "action",
                    )
                draft = DepositPickupRequest(
                    record_key="%s#draft" % pickup_id,
                    pickup_id=pickup_id,
                    version=None,
                    predecessor_version=current.version,
                    branch_id=current.branch_id,
                    declared_amount_cents=current.declared_amount_cents,
                    currency=current.currency,
                    bag_count=current.bag_count,
                    scheduled_pickup_at=current.scheduled_pickup_at,
                    status=None,
                    draft_action="CANCEL",
                    is_draft=True,
                )
                self.config.deposit_pickups[draft.record_key] = draft
                return self._pickup_draft_view(draft)

            self._require_reference("branch", branch_id, "branch_id")
            scheduled = _parse_instant(scheduled_pickup_at, "scheduled_pickup_at")
            local_date = _require_business_day(
                scheduled.astimezone(LOCAL_TZ).date(), "scheduled_pickup_at"
            )
            historical = current is not None and now >= _parse_instant(current.scheduled_pickup_at, "scheduled_pickup_at")
            if not historical:
                earliest = _earliest_delivery_date(now)
                if local_date < earliest:
                    raise ToolRefusal(
                        "invalid_pickup_date",
                        "scheduled_pickup_at falls on %s, before the earliest allowed pickup date %s"
                        % (local_date.isoformat(), earliest.isoformat()),
                        "scheduled_pickup_at",
                    )
            if current is not None and current.status == "REQUESTED":
                unchanged = (
                    current.branch_id == branch_id
                    and current.declared_amount_cents == declared_amount_cents
                    and current.bag_count == bag_count
                    and current.scheduled_pickup_at == scheduled_pickup_at
                )
                if unchanged:
                    raise ToolRefusal(
                        "no_change",
                        "a corrected REQUEST must change branch_id, declared_amount_cents, bag_count or scheduled_pickup_at of pickup %s version %d"
                        % (pickup_id, current.version),
                        "action",
                    )

            draft = DepositPickupRequest(
                record_key="%s#draft" % pickup_id,
                pickup_id=pickup_id,
                version=None,
                predecessor_version=None if current is None else current.version,
                branch_id=branch_id,
                declared_amount_cents=declared_amount_cents,
                currency=CURRENCY,
                bag_count=bag_count,
                scheduled_pickup_at=scheduled_pickup_at,
                status=None,
                draft_action="REQUEST",
                is_draft=True,
            )
            self.config.deposit_pickups[draft.record_key] = draft
            return self._pickup_draft_view(draft)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except ValidationError as error:
            return ToolRefusal("invalid_draft", str(error), "pickup_id").envelope()

    @tool
    def export_deposit_pickup_request(self, pickup_id: str) -> dict:
        """Emit the pending deposit pickup draft as the next version to Sentinel Armored.

        A first REQUEST emits REQUESTED; a later REQUEST emits a corrected REQUESTED version and
        must change a field; CANCEL emits CANCELLED only while the current time is before the
        current scheduled pickup instant and no deposit advice has been received. The branch and
        business-day instant are revalidated, and a future-dated request may not precede the
        earliest allowed pickup date.

        Args:
            pickup_id: Deposit pickup business ID whose pending draft should be exported.

        Returns:
            The exported pickup version with exactly the wire keys (pickup_id, version,
            predecessor_version, branch_id, declared_amount_cents, currency, bag_count,
            scheduled_pickup_at, status), or an error envelope when the draft is stale or the
            pickup state forbids it.
        """
        try:
            pickup_id = _as_str(pickup_id, "pickup_id")
            draft = self._draft(self.config.deposit_pickups, pickup_id)
            if draft is None:
                raise ToolRefusal(
                    "no_draft",
                    "no unsent draft deposit pickup %s exists; call save_deposit_pickup_draft first" % pickup_id,
                    "pickup_id",
                )
            current = self._current(self.config.deposit_pickups, "pickup_id", pickup_id)
            current_version = None if current is None else current.version
            if draft.predecessor_version != current_version:
                raise ToolRefusal(
                    "stale_draft",
                    "draft for %s was prepared against version %s but the current pickup version is %s; save the draft again"
                    % (pickup_id, draft.predecessor_version, current_version),
                    "pickup_id",
                )
            if current is not None and current.status == "CANCELLED":
                raise ToolRefusal(
                    "terminal_pickup",
                    "pickup_id %s version %d is CANCELLED and terminal" % (pickup_id, current.version),
                    "pickup_id",
                )
            now = self._now()
            action = draft.draft_action

            if action == "REQUEST" and current is not None and current.status != "REQUESTED":
                raise ToolRefusal(
                    "terminal_pickup",
                    "pickup_id %s version %d is %s; only a REQUESTED version may be corrected"
                    % (pickup_id, current.version, current.status),
                    "pickup_id",
                )
            if action == "CANCEL":
                if current is None:
                    raise ToolRefusal(
                        "no_exported_version",
                        "pickup_id %s has no exported version to cancel" % pickup_id,
                        "pickup_id",
                    )
                if now >= _parse_instant(current.scheduled_pickup_at, "scheduled_pickup_at"):
                    raise ToolRefusal(
                        "pickup_passed",
                        "pickup_id %s version %d was scheduled for %s and the current time is %s; cancellation is refused"
                        % (pickup_id, current.version, current.scheduled_pickup_at, self.config.current_time),
                        "pickup_id",
                    )
                if self._advice_received(pickup_id):
                    raise ToolRefusal(
                        "advice_received",
                        "pickup_id %s already has a deposit advice, so it can no longer be cancelled" % pickup_id,
                        "pickup_id",
                    )
                unchanged = (
                    draft.branch_id == current.branch_id
                    and draft.declared_amount_cents == current.declared_amount_cents
                    and draft.bag_count == current.bag_count
                    and draft.scheduled_pickup_at == current.scheduled_pickup_at
                )
                if not unchanged:
                    raise ToolRefusal(
                        "cancel_mismatch",
                        "a CANCEL version must copy current version %d of %s unchanged; save the draft again"
                        % (current.version, pickup_id),
                        "pickup_id",
                    )
                status = "CANCELLED"
            else:
                self._require_reference("branch", draft.branch_id, "branch_id")
                scheduled = _parse_instant(draft.scheduled_pickup_at, "scheduled_pickup_at")
                local_date = _require_business_day(scheduled.astimezone(LOCAL_TZ).date(), "scheduled_pickup_at")
                historical = current is not None and now >= _parse_instant(
                    current.scheduled_pickup_at, "scheduled_pickup_at"
                )
                if not historical:
                    earliest = _earliest_delivery_date(now)
                    if local_date < earliest:
                        raise ToolRefusal(
                            "invalid_pickup_date",
                            "scheduled_pickup_at falls on %s, before the earliest allowed pickup date %s"
                            % (local_date.isoformat(), earliest.isoformat()),
                            "scheduled_pickup_at",
                        )
                if current is not None:
                    unchanged = (
                        current.branch_id == draft.branch_id
                        and current.declared_amount_cents == draft.declared_amount_cents
                        and current.bag_count == draft.bag_count
                        and current.scheduled_pickup_at == draft.scheduled_pickup_at
                    )
                    if unchanged:
                        raise ToolRefusal(
                            "no_change",
                            "a corrected REQUEST must change branch_id, declared_amount_cents, bag_count or scheduled_pickup_at of pickup %s version %d"
                            % (pickup_id, current.version),
                            "pickup_id",
                        )
                status = "REQUESTED"

            version = 1 if current is None else current.version + 1
            record = DepositPickupRequest(
                record_key="%s#%d" % (pickup_id, version),
                pickup_id=pickup_id,
                version=version,
                predecessor_version=current_version,
                branch_id=draft.branch_id,
                declared_amount_cents=draft.declared_amount_cents,
                currency=CURRENCY,
                bag_count=draft.bag_count,
                scheduled_pickup_at=draft.scheduled_pickup_at,
                status=status,
                draft_action=None,
                is_draft=False,
            )
            self.config.deposit_pickups[record.record_key] = record
            del self.config.deposit_pickups[draft.record_key]
            return self._pickup_wire(record)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except ValidationError as error:
            return ToolRefusal("invalid_export", str(error), "pickup_id").envelope()

    @tool
    def discard_draft(
        self, record_type: Literal["atm_allocation", "cash_order", "deposit_pickup"], record_id: str
    ) -> dict:
        """Discard an unsent ATM allocation, cash order or deposit pickup draft.

        Deletes only the pending unsent draft. Exported versions and received peer records are
        untouched and the draft is never exported.

        Args:
            record_type: atm_allocation, cash_order or deposit_pickup.
            record_id: allocation_id, order_id or pickup_id of the draft to discard.

        Returns:
            An object with discarded true plus the supplied record_type and record_id, or an
            error envelope when no unsent draft exists for that identifier.
        """
        try:
            record_type = _as_str(record_type, "record_type")
            record_id = _as_str(record_id, "record_id")
            collections = {
                "atm_allocation": self.config.atm_allocations,
                "cash_order": self.config.cash_orders,
                "deposit_pickup": self.config.deposit_pickups,
            }
            if record_type not in collections:
                raise ToolRefusal(
                    "invalid_record_type",
                    "record_type must be atm_allocation, cash_order or deposit_pickup, got %r" % record_type,
                    "record_type",
                )
            collection = collections[record_type]
            key = "%s#draft" % record_id
            if key not in collection:
                raise ToolRefusal(
                    "no_draft",
                    "no unsent %s draft exists for %r" % (record_type, record_id),
                    "record_id",
                )
            del collection[key]
            return {"discarded": True, "record_type": record_type, "record_id": record_id}
        except ToolRefusal as refusal:
            return refusal.envelope()

    # ---------------- received: carrier delivery confirmations ----------------
    @tool
    def import_delivery_confirmation(
        self,
        confirmation_id: str,
        version: int,
        predecessor_version: Optional[int],
        dispatch_id: str,
        dispatch_version: int,
        order_id: str,
        order_version: int,
        destination_type: Literal["BRANCH", "ATM"],
        destination_id: str,
        delivered_amount_cents: int,
        currency: str,
        seal_number: str,
        delivered_at: DateTimeStr,
        discrepancy_amount_cents: int,
        status: str,
    ) -> dict:
        """Receive one Sentinel Armored delivery confirmation version as carrier custody evidence.

        Stores the wire values verbatim; it never creates a bank receipt acceptance. Version 1
        must be DELIVERED; later versions must be the next version, name the current version as
        predecessor and be CORRECTED or VOID. The named order version must be an exported cash
        order with the same destination, the delivery instant must lie between that order's
        export and the current time, and delivered minus ordered must equal the stated
        discrepancy. An exact duplicate is refused without writing.

        Args:
            confirmation_id: Sentinel Armored confirmation business ID.
            version: Integer confirmation version starting at 1.
            predecessor_version: Null for version 1; otherwise the exact replaced version.
            dispatch_id: Carrier dispatch business ID, non-empty.
            dispatch_version: Exact carrier dispatch version, positive.
            order_id: Bank cash order business ID named by the carrier.
            order_version: Exact exported bank cash order version named by the carrier.
            destination_type: BRANCH or ATM.
            destination_id: Branch or ATM site ID matching the named order version.
            delivered_amount_cents: Delivered USD amount in integer cents, zero or greater.
            currency: Must be USD.
            seal_number: Exact carrier seal string, non-empty.
            delivered_at: Delivery instant, ISO 8601 with offset, not after the current time.
            discrepancy_amount_cents: Delivered minus ordered; may be negative, zero or positive.
            status: DELIVERED, CORRECTED or VOID.

        Returns:
            The stored confirmation version with every wire field, or an error envelope when the
            version chain, order link, arithmetic or instant is rejected.
        """
        try:
            confirmation_id = _as_str(confirmation_id, "confirmation_id")
            if confirmation_id.strip() == "":
                raise ToolRefusal("invalid_value", "confirmation_id must be a non-empty string", "confirmation_id")
            version = _as_int(version, "version", minimum=1)
            predecessor_version = _as_optional_int(predecessor_version, "predecessor_version", minimum=1)
            dispatch_id = _as_non_empty_str(dispatch_id, "dispatch_id")
            dispatch_version = _as_int(dispatch_version, "dispatch_version", minimum=1)
            order_id = _as_str(order_id, "order_id")
            order_version = _as_int(order_version, "order_version", minimum=1)
            destination_type = _as_str(destination_type, "destination_type")
            if destination_type not in ("BRANCH", "ATM"):
                raise ToolRefusal(
                    "invalid_destination_type",
                    "destination_type must be BRANCH or ATM, got %r" % destination_type,
                    "destination_type",
                )
            destination_id = _as_str(destination_id, "destination_id")
            delivered_amount_cents = _as_int(delivered_amount_cents, "delivered_amount_cents", minimum=0)
            currency = _as_str(currency, "currency")
            if currency != CURRENCY:
                raise ToolRefusal("invalid_currency", "currency must be USD, got %r" % currency, "currency")
            seal_number = _as_non_empty_str(seal_number, "seal_number")
            delivered_at_text = _as_str(delivered_at, "delivered_at")
            discrepancy_amount_cents = _as_int(discrepancy_amount_cents, "discrepancy_amount_cents")
            status = _as_str(status, "status")
            if status not in ("DELIVERED", "CORRECTED", "VOID"):
                raise ToolRefusal(
                    "invalid_status", "status must be DELIVERED, CORRECTED or VOID, got %r" % status, "status"
                )

            key = "%s#%d" % (confirmation_id, version)
            if key in self.config.delivery_confirmations:
                raise ToolRefusal(
                    "duplicate_version",
                    "confirmation_id %s version %d already exists" % (confirmation_id, version),
                    "version",
                )
            current = self._current(self.config.delivery_confirmations, "confirmation_id", confirmation_id)
            if version == 1:
                if predecessor_version is not None:
                    raise ToolRefusal(
                        "invalid_predecessor",
                        "version 1 must have predecessor_version null, got %d" % predecessor_version,
                        "predecessor_version",
                    )
                if status != "DELIVERED":
                    raise ToolRefusal("invalid_status", "version 1 must be DELIVERED, got %r" % status, "status")
            else:
                if current is None:
                    raise ToolRefusal(
                        "unknown_predecessor",
                        "confirmation_id %s has no stored version, so version %d cannot be received"
                        % (confirmation_id, version),
                        "predecessor_version",
                    )
                if version != current.version + 1:
                    raise ToolRefusal(
                        "invalid_version",
                        "next receivable version for %s is %d, got %d"
                        % (confirmation_id, current.version + 1, version),
                        "version",
                    )
                if predecessor_version != current.version:
                    raise ToolRefusal(
                        "invalid_predecessor",
                        "predecessor_version must be %d, got %s"
                        % (current.version, "null" if predecessor_version is None else predecessor_version),
                        "predecessor_version",
                    )
                if status not in ("CORRECTED", "VOID"):
                    raise ToolRefusal(
                        "invalid_status", "a later version must be CORRECTED or VOID, got %r" % status, "status"
                    )

            order = self._version(self.config.cash_orders, "order_id", order_id, order_version)
            if order is None:
                raise ToolRefusal(
                    "unknown_order_version",
                    "order_id %s version %d is not an exported cash order; known order IDs: %s"
                    % (order_id, order_version, sorted({row.order_id for row in self.config.cash_orders.values()})),
                    "order_version",
                )
            if order.destination_type != destination_type or order.destination_id != destination_id:
                raise ToolRefusal(
                    "destination_mismatch",
                    "destination must equal order %s version %d destination %s/%s, got %s/%s"
                    % (order_id, order_version, order.destination_type, order.destination_id, destination_type, destination_id),
                    "destination_id",
                )
            delivered_instant = _parse_instant(delivered_at_text, "delivered_at")
            now = self._now()
            if delivered_instant > now:
                raise ToolRefusal(
                    "future_delivery",
                    "delivered_at %s is after the current time %s" % (delivered_at_text, self.config.current_time),
                    "delivered_at",
                )
            if order.exported_at:
                exported_instant = _parse_instant(order.exported_at, "exported_at")
                if delivered_instant < exported_instant:
                    raise ToolRefusal(
                        "delivery_precedes_export",
                        "delivered_at %s precedes the export of order %s version %d at %s"
                        % (delivered_at_text, order_id, order_version, order.exported_at),
                        "delivered_at",
                    )
            expected_discrepancy = delivered_amount_cents - order.total_amount_cents
            if expected_discrepancy != discrepancy_amount_cents:
                raise ToolRefusal(
                    "discrepancy_mismatch",
                    "discrepancy_amount_cents must equal delivered %d minus order total %d = %d, got %d"
                    % (delivered_amount_cents, order.total_amount_cents, expected_discrepancy, discrepancy_amount_cents),
                    "discrepancy_amount_cents",
                )

            record = DeliveryConfirmation(
                record_key=key,
                confirmation_id=confirmation_id,
                version=version,
                predecessor_version=predecessor_version,
                dispatch_id=dispatch_id,
                dispatch_version=dispatch_version,
                order_id=order_id,
                order_version=order_version,
                destination_type=destination_type,
                destination_id=destination_id,
                delivered_amount_cents=delivered_amount_cents,
                currency=CURRENCY,
                seal_number=seal_number,
                delivered_at=delivered_at_text,
                discrepancy_amount_cents=discrepancy_amount_cents,
                status=status,
            )
            self.config.delivery_confirmations[key] = record
            return self._confirmation_wire(record)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except ValidationError as error:
            return ToolRefusal("invalid_confirmation", str(error), "confirmation_id").envelope()

    # ---------------- received: cash-center deposit advices ----------------
    @tool
    def import_deposit_advice(
        self,
        advice_id: str,
        version: int,
        predecessor_version: Optional[int],
        pickup_id: str,
        pickup_version: int,
        branch_id: str,
        counted_amount_cents: int,
        currency: str,
        discrepancy_amount_cents: int,
        status: str,
    ) -> dict:
        """Receive one Saginaw Cash Center deposit advice version as a counting result.

        Stores the wire values verbatim; an advice is a counting result, not a transfer of
        ownership, and it never rewrites the pickup request. Version 1 must be FINAL; later
        versions must be the next version, name the current version as predecessor and be
        CORRECTED or VOID. The cited pickup version must be an exported pickup whose branch
        matches, and counted minus declared must equal the stated discrepancy. A later version
        flags earlier discrepancy cases stale and refreshes open ones. Exact duplicates are
        refused without writing.

        Args:
            advice_id: Saginaw Cash Center advice business ID.
            version: Integer advice version starting at 1.
            predecessor_version: Null for version 1; otherwise the exact replaced version.
            pickup_id: Bank deposit pickup business ID being counted.
            pickup_version: Exact pickup request version cited by the advice.
            branch_id: Branch ID matching the cited pickup version.
            counted_amount_cents: Counted USD amount in integer cents, zero or greater.
            currency: Must be USD.
            discrepancy_amount_cents: Counted minus declared; may be negative, zero or positive.
            status: FINAL, CORRECTED or VOID.

        Returns:
            The stored advice version with every wire field, or an error envelope when the
            version chain, pickup link, branch or arithmetic is rejected.
        """
        try:
            advice_id = _as_str(advice_id, "advice_id")
            if advice_id.strip() == "":
                raise ToolRefusal("invalid_value", "advice_id must be a non-empty string", "advice_id")
            version = _as_int(version, "version", minimum=1)
            predecessor_version = _as_optional_int(predecessor_version, "predecessor_version", minimum=1)
            pickup_id = _as_str(pickup_id, "pickup_id")
            pickup_version = _as_int(pickup_version, "pickup_version", minimum=1)
            branch_id = _as_str(branch_id, "branch_id")
            counted_amount_cents = _as_int(counted_amount_cents, "counted_amount_cents", minimum=0)
            currency = _as_str(currency, "currency")
            if currency != CURRENCY:
                raise ToolRefusal("invalid_currency", "currency must be USD, got %r" % currency, "currency")
            discrepancy_amount_cents = _as_int(discrepancy_amount_cents, "discrepancy_amount_cents")
            status = _as_str(status, "status")
            if status not in ("FINAL", "CORRECTED", "VOID"):
                raise ToolRefusal(
                    "invalid_status", "status must be FINAL, CORRECTED or VOID, got %r" % status, "status"
                )

            key = "%s#%d" % (advice_id, version)
            if key in self.config.deposit_advices:
                raise ToolRefusal(
                    "duplicate_version",
                    "advice_id %s version %d already exists" % (advice_id, version),
                    "version",
                )
            current = self._current(self.config.deposit_advices, "advice_id", advice_id)
            if version == 1:
                if predecessor_version is not None:
                    raise ToolRefusal(
                        "invalid_predecessor",
                        "version 1 must have predecessor_version null, got %d" % predecessor_version,
                        "predecessor_version",
                    )
                if status != "FINAL":
                    raise ToolRefusal("invalid_status", "version 1 must be FINAL, got %r" % status, "status")
            else:
                if current is None:
                    raise ToolRefusal(
                        "unknown_predecessor",
                        "advice_id %s has no stored version, so version %d cannot be received" % (advice_id, version),
                        "predecessor_version",
                    )
                if version != current.version + 1:
                    raise ToolRefusal(
                        "invalid_version",
                        "next receivable version for %s is %d, got %d" % (advice_id, current.version + 1, version),
                        "version",
                    )
                if predecessor_version != current.version:
                    raise ToolRefusal(
                        "invalid_predecessor",
                        "predecessor_version must be %d, got %s"
                        % (current.version, "null" if predecessor_version is None else predecessor_version),
                        "predecessor_version",
                    )
                if status not in ("CORRECTED", "VOID"):
                    raise ToolRefusal(
                        "invalid_status", "a later version must be CORRECTED or VOID, got %r" % status, "status"
                    )

            pickup = self._version(self.config.deposit_pickups, "pickup_id", pickup_id, pickup_version)
            if pickup is None:
                raise ToolRefusal(
                    "unknown_pickup_version",
                    "pickup_id %s version %d is not an exported deposit pickup; known pickup IDs: %s"
                    % (pickup_id, pickup_version, sorted({row.pickup_id for row in self.config.deposit_pickups.values()})),
                    "pickup_version",
                )
            if pickup.branch_id != branch_id:
                raise ToolRefusal(
                    "branch_mismatch",
                    "branch_id must equal the cited pickup version branch %s, got %s" % (pickup.branch_id, branch_id),
                    "branch_id",
                )
            expected_discrepancy = counted_amount_cents - pickup.declared_amount_cents
            if expected_discrepancy != discrepancy_amount_cents:
                raise ToolRefusal(
                    "discrepancy_mismatch",
                    "discrepancy_amount_cents must equal counted %d minus declared %d = %d, got %d"
                    % (counted_amount_cents, pickup.declared_amount_cents, expected_discrepancy, discrepancy_amount_cents),
                    "discrepancy_amount_cents",
                )

            record = DepositAdvice(
                record_key=key,
                advice_id=advice_id,
                version=version,
                predecessor_version=predecessor_version,
                pickup_id=pickup_id,
                pickup_version=pickup_version,
                branch_id=branch_id,
                counted_amount_cents=counted_amount_cents,
                currency=CURRENCY,
                discrepancy_amount_cents=discrepancy_amount_cents,
                status=status,
            )
            self.config.deposit_advices[key] = record
            if version > 1:
                self._refresh_cases("DEPOSIT_ADVICE", advice_id, version, discrepancy_amount_cents)
            return self._advice_wire(record)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except ValidationError as error:
            return ToolRefusal("invalid_advice", str(error), "advice_id").envelope()

    # ---------------- local vault / ATM receipt acceptance ----------------
    @tool
    def record_vault_receipt(
        self,
        confirmation_id: str,
        confirmation_version: int,
        order_id: str,
        order_version: int,
        received_amount_cents: int,
        accepted_at: DateTimeStr,
    ) -> dict:
        """Record the bank's own receipt acceptance against a carrier confirmation and order version.

        Requires the current non-VOID delivery confirmation version and the exported cash order
        version it names, with matching destination. The bank's received amount may differ from
        the carrier delivered amount; ordered_amount_cents and the local discrepancy come from
        the exact order version and the seal is copied from the confirmation. The carrier wire is
        never altered. Recording is refused while a current non-VOID acceptance still exists for
        that confirmation version; once that acceptance is voided, a fresh acceptance may be
        recorded against the still-current carrier confirmation.

        Args:
            confirmation_id: Delivery confirmation business ID from list_records.
            confirmation_version: Exact current non-VOID confirmation version.
            order_id: Cash order business ID named by the confirmation.
            order_version: Exact exported cash order version named by the confirmation.
            received_amount_cents: Bank counted received USD amount in integer cents, zero or
                greater.
            accepted_at: Acceptance instant, ISO 8601 with offset, at or after delivered_at and
                not after the current time.

        Returns:
            The full local receipt record including receipt_id and version for later correction,
            or an error envelope when the confirmation, order link or instant is rejected.
        """
        try:
            confirmation_id = _as_str(confirmation_id, "confirmation_id")
            confirmation_version = _as_int(confirmation_version, "confirmation_version", minimum=1)
            order_id = _as_str(order_id, "order_id")
            order_version = _as_int(order_version, "order_version", minimum=1)
            received_amount_cents = _as_int(received_amount_cents, "received_amount_cents", minimum=0)
            accepted_text = _as_str(accepted_at, "accepted_at")

            confirmation = self._version(
                self.config.delivery_confirmations, "confirmation_id", confirmation_id, confirmation_version
            )
            if confirmation is None:
                raise ToolRefusal(
                    "unknown_confirmation_version",
                    "confirmation_id %s version %d is not stored; known confirmation IDs: %s"
                    % (
                        confirmation_id,
                        confirmation_version,
                        sorted({row.confirmation_id for row in self.config.delivery_confirmations.values()}),
                    ),
                    "confirmation_version",
                )
            current = self._current(self.config.delivery_confirmations, "confirmation_id", confirmation_id)
            if current is None or current.version != confirmation_version:
                raise ToolRefusal(
                    "stale_confirmation",
                    "confirmation %s version %d is not current; the current version is %s"
                    % (confirmation_id, confirmation_version, "none" if current is None else current.version),
                    "confirmation_version",
                )
            if confirmation.status == "VOID":
                raise ToolRefusal(
                    "void_confirmation",
                    "confirmation %s version %d is VOID and cannot be accepted"
                    % (confirmation_id, confirmation_version),
                    "confirmation_version",
                )

            order = self._version(self.config.cash_orders, "order_id", order_id, order_version)
            if order is None:
                raise ToolRefusal(
                    "unknown_order_version",
                    "order_id %s version %d is not an exported cash order" % (order_id, order_version),
                    "order_version",
                )
            if order_id != confirmation.order_id or order_version != confirmation.order_version:
                raise ToolRefusal(
                    "order_mismatch",
                    "confirmation %s version %d names order %s version %d; order_id and order_version must match it"
                    % (confirmation_id, confirmation_version, confirmation.order_id, confirmation.order_version),
                    "order_version",
                )
            if order.destination_type != confirmation.destination_type or order.destination_id != confirmation.destination_id:
                raise ToolRefusal(
                    "destination_mismatch",
                    "order %s version %d destination %s/%s does not match the confirmation destination %s/%s"
                    % (
                        order_id,
                        order_version,
                        order.destination_type,
                        order.destination_id,
                        confirmation.destination_type,
                        confirmation.destination_id,
                    ),
                    "order_version",
                )

            accepted_instant = _parse_instant(accepted_text, "accepted_at")
            delivered_instant = _parse_instant(confirmation.delivered_at, "delivered_at")
            now = self._now()
            if accepted_instant < delivered_instant:
                raise ToolRefusal(
                    "invalid_acceptance_time",
                    "accepted_at %s precedes the carrier delivery at %s" % (accepted_text, confirmation.delivered_at),
                    "accepted_at",
                )
            if accepted_instant > now:
                raise ToolRefusal(
                    "future_acceptance",
                    "accepted_at %s is after the current time %s" % (accepted_text, self.config.current_time),
                    "accepted_at",
                )
            for existing_id in sorted({row.receipt_id for row in self.config.vault_receipts.values()}):
                current_receipt = self._current(self.config.vault_receipts, "receipt_id", existing_id)
                if current_receipt is None:
                    continue
                if (
                    current_receipt.confirmation_id == confirmation_id
                    and current_receipt.confirmation_version == confirmation_version
                    and current_receipt.status != "VOID"
                ):
                    raise ToolRefusal(
                        "receipt_already_recorded",
                        "receipt %s version %d is a current non-VOID acceptance of confirmation %s version %d; correct or void it before recording a new acceptance"
                        % (
                            current_receipt.receipt_id,
                            current_receipt.version,
                            confirmation_id,
                            confirmation_version,
                        ),
                        "confirmation_version",
                    )

            receipt_id = self._next_receipt_id()
            record = VaultReceiptAcceptance(
                record_key="%s#1" % receipt_id,
                receipt_id=receipt_id,
                version=1,
                predecessor_version=None,
                confirmation_id=confirmation_id,
                confirmation_version=confirmation_version,
                order_id=order_id,
                order_version=order_version,
                destination_type=order.destination_type,
                destination_id=order.destination_id,
                received_amount_cents=received_amount_cents,
                ordered_amount_cents=order.total_amount_cents,
                discrepancy_amount_cents=received_amount_cents - order.total_amount_cents,
                currency=CURRENCY,
                seal_number=confirmation.seal_number,
                accepted_at=accepted_text,
                accepting_operator=ACCEPTING_OPERATOR,
                status="ACCEPTED",
                reason=None,
            )
            self.config.vault_receipts[record.record_key] = record
            return self._receipt_view(record)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except ValidationError as error:
            return ToolRefusal("invalid_receipt", str(error), "confirmation_id").envelope()

    @tool
    def correct_vault_receipt(
        self, receipt_id: str, received_amount_cents: int, accepted_at: DateTimeStr, reason: str
    ) -> dict:
        """Correct a local receipt acceptance as a new version, leaving peer wires unchanged.

        Creates the next version of the same receipt_id with status CORRECTED, the same
        confirmation and order references, a recomputed local discrepancy and a required reason.
        The acceptance instant must still be at or after the carrier delivery and not after the
        current time. Discrepancy cases based on an earlier receipt version are flagged stale.

        Args:
            receipt_id: Local receipt ID from record_vault_receipt.
            received_amount_cents: Corrected bank received USD amount in integer cents, zero or
                greater.
            accepted_at: Corrected acceptance instant, ISO 8601 with offset.
            reason: Non-empty reason for the correction.

        Returns:
            The full corrected receipt version, or an error envelope when the receipt is unknown
            or already void, the instant is impossible, or the reason is empty.
        """
        try:
            receipt_id = _as_str(receipt_id, "receipt_id")
            received_amount_cents = _as_int(received_amount_cents, "received_amount_cents", minimum=0)
            accepted_text = _as_str(accepted_at, "accepted_at")
            reason = _as_non_empty_str(reason, "reason")
            current = self._current(self.config.vault_receipts, "receipt_id", receipt_id)
            if current is None:
                raise ToolRefusal(
                    "unknown_receipt",
                    "receipt_id %s does not exist; known receipt IDs: %s"
                    % (receipt_id, sorted({row.receipt_id for row in self.config.vault_receipts.values()})),
                    "receipt_id",
                )
            if current.status == "VOID":
                raise ToolRefusal(
                    "void_receipt",
                    "receipt %s version %d is VOID and terminal" % (receipt_id, current.version),
                    "receipt_id",
                )
            confirmation = self._version(
                self.config.delivery_confirmations,
                "confirmation_id",
                current.confirmation_id,
                current.confirmation_version,
            )
            if confirmation is None:
                raise ToolRefusal(
                    "unknown_confirmation_version",
                    "the accepted confirmation %s version %d is not stored"
                    % (current.confirmation_id, current.confirmation_version),
                    "receipt_id",
                )
            accepted_instant = _parse_instant(accepted_text, "accepted_at")
            delivered_instant = _parse_instant(confirmation.delivered_at, "delivered_at")
            if accepted_instant < delivered_instant:
                raise ToolRefusal(
                    "invalid_acceptance_time",
                    "accepted_at %s precedes the carrier delivery at %s" % (accepted_text, confirmation.delivered_at),
                    "accepted_at",
                )
            if accepted_instant > self._now():
                raise ToolRefusal(
                    "future_acceptance",
                    "accepted_at %s is after the current time %s" % (accepted_text, self.config.current_time),
                    "accepted_at",
                )
            version = current.version + 1
            record = VaultReceiptAcceptance(
                record_key="%s#%d" % (receipt_id, version),
                receipt_id=receipt_id,
                version=version,
                predecessor_version=current.version,
                confirmation_id=current.confirmation_id,
                confirmation_version=current.confirmation_version,
                order_id=current.order_id,
                order_version=current.order_version,
                destination_type=current.destination_type,
                destination_id=current.destination_id,
                received_amount_cents=received_amount_cents,
                ordered_amount_cents=current.ordered_amount_cents,
                discrepancy_amount_cents=received_amount_cents - current.ordered_amount_cents,
                currency=CURRENCY,
                seal_number=current.seal_number,
                accepted_at=accepted_text,
                accepting_operator=ACCEPTING_OPERATOR,
                status="CORRECTED",
                reason=reason,
            )
            self.config.vault_receipts[record.record_key] = record
            self._refresh_cases("RECEIPT_ACCEPTANCE", receipt_id, version, record.discrepancy_amount_cents)
            return self._receipt_view(record)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except ValidationError as error:
            return ToolRefusal("invalid_receipt", str(error), "receipt_id").envelope()

    @tool
    def void_vault_receipt(self, receipt_id: str, reason: str) -> dict:
        """Void a local receipt acceptance as a terminal new version, leaving peer wires unchanged.

        Creates the next version of the same receipt_id with status VOID, the same amounts and
        references, and a required reason. Discrepancy cases based on an earlier receipt version
        are flagged stale.

        Args:
            receipt_id: Local receipt ID from record_vault_receipt.
            reason: Non-empty reason for the void.

        Returns:
            The full void receipt version, or an error envelope when the receipt is unknown,
            already void, or the reason is empty.
        """
        try:
            receipt_id = _as_str(receipt_id, "receipt_id")
            reason = _as_non_empty_str(reason, "reason")
            current = self._current(self.config.vault_receipts, "receipt_id", receipt_id)
            if current is None:
                raise ToolRefusal(
                    "unknown_receipt",
                    "receipt_id %s does not exist; known receipt IDs: %s"
                    % (receipt_id, sorted({row.receipt_id for row in self.config.vault_receipts.values()})),
                    "receipt_id",
                )
            if current.status == "VOID":
                raise ToolRefusal(
                    "void_receipt",
                    "receipt %s version %d is already VOID" % (receipt_id, current.version),
                    "receipt_id",
                )
            version = current.version + 1
            record = VaultReceiptAcceptance(
                record_key="%s#%d" % (receipt_id, version),
                receipt_id=receipt_id,
                version=version,
                predecessor_version=current.version,
                confirmation_id=current.confirmation_id,
                confirmation_version=current.confirmation_version,
                order_id=current.order_id,
                order_version=current.order_version,
                destination_type=current.destination_type,
                destination_id=current.destination_id,
                received_amount_cents=current.received_amount_cents,
                ordered_amount_cents=current.ordered_amount_cents,
                discrepancy_amount_cents=current.discrepancy_amount_cents,
                currency=CURRENCY,
                seal_number=current.seal_number,
                accepted_at=current.accepted_at,
                accepting_operator=ACCEPTING_OPERATOR,
                status="VOID",
                reason=reason,
            )
            self.config.vault_receipts[record.record_key] = record
            self._refresh_cases("RECEIPT_ACCEPTANCE", receipt_id, version, record.discrepancy_amount_cents)
            return self._receipt_view(record)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except ValidationError as error:
            return ToolRefusal("invalid_receipt", str(error), "receipt_id").envelope()

    # ---------------- local discrepancy cases ----------------
    @tool
    def open_discrepancy_case(
        self,
        source_type: Literal["RECEIPT_ACCEPTANCE", "DEPOSIT_ADVICE"],
        source_id: str,
        source_version: int,
    ) -> dict:
        """Open a local review case for a non-zero discrepancy from a receipt acceptance or advice.

        The source record version must exist, must not be VOID, and must carry a non-zero
        discrepancy. Only one OPEN case may exist per source type, source ID and source version.

        Args:
            source_type: RECEIPT_ACCEPTANCE or DEPOSIT_ADVICE.
            source_id: receipt_id for RECEIPT_ACCEPTANCE; advice_id for DEPOSIT_ADVICE.
            source_version: Exact source record version to review.

        Returns:
            The full case record with case_id, OPEN status, peer_reference_id and the source
            discrepancy for later annotation and closure, or an error envelope.
        """
        try:
            source_type = _as_str(source_type, "source_type")
            if source_type not in ("RECEIPT_ACCEPTANCE", "DEPOSIT_ADVICE"):
                raise ToolRefusal(
                    "invalid_source_type",
                    "source_type must be RECEIPT_ACCEPTANCE or DEPOSIT_ADVICE, got %r" % source_type,
                    "source_type",
                )
            source_id = _as_str(source_id, "source_id")
            source_version = _as_int(source_version, "source_version", minimum=1)

            if source_type == "RECEIPT_ACCEPTANCE":
                source = self._version(self.config.vault_receipts, "receipt_id", source_id, source_version)
                if source is None:
                    raise ToolRefusal(
                        "unknown_source",
                        "receipt_id %s version %d is not stored; known receipt IDs: %s"
                        % (source_id, source_version, sorted({row.receipt_id for row in self.config.vault_receipts.values()})),
                        "source_id",
                    )
                peer_reference_id = source.confirmation_id
            else:
                source = self._version(self.config.deposit_advices, "advice_id", source_id, source_version)
                if source is None:
                    raise ToolRefusal(
                        "unknown_source",
                        "advice_id %s version %d is not stored; known advice IDs: %s"
                        % (source_id, source_version, sorted({row.advice_id for row in self.config.deposit_advices.values()})),
                        "source_id",
                    )
                peer_reference_id = source.advice_id

            if source.status == "VOID":
                raise ToolRefusal(
                    "void_source",
                    "%s %s version %d is VOID; a non-VOID source version is required"
                    % (source_type, source_id, source_version),
                    "source_version",
                )
            if source.discrepancy_amount_cents == 0:
                raise ToolRefusal(
                    "no_discrepancy",
                    "%s %s version %d has zero discrepancy; only a non-zero discrepancy can be reviewed"
                    % (source_type, source_id, source_version),
                    "source_version",
                )
            for case in self.config.discrepancy_cases.values():
                if (
                    case.status == "OPEN"
                    and case.source_type == source_type
                    and case.source_id == source_id
                    and case.source_version == source_version
                ):
                    raise ToolRefusal(
                        "case_exists",
                        "case %s is already OPEN for %s %s version %d"
                        % (case.case_id, source_type, source_id, source_version),
                        "source_id",
                    )

            case_id = self._next_case_id()
            record = DiscrepancyCase(
                case_id=case_id,
                status="OPEN",
                source_type=source_type,
                source_id=source_id,
                source_version=source_version,
                current_source_version=source_version,
                current_discrepancy_amount_cents=source.discrepancy_amount_cents,
                currency=CURRENCY,
                peer_reference_id=peer_reference_id,
                review_note=None,
                closure_evidence=None,
                opened_at=self.config.current_time,
                closed_at=None,
                stale=False,
            )
            self.config.discrepancy_cases[case_id] = record
            return self._case_view(record)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except ValidationError as error:
            return ToolRefusal("invalid_case", str(error), "source_id").envelope()

    @tool
    def annotate_discrepancy_case(self, case_id: str, review_note: str) -> dict:
        """Record or replace the review note on an open discrepancy case.

        The case must be OPEN. The note is stored exactly; a stale flag is not cleared here,
        close_discrepancy_case resolves it.

        Args:
            case_id: Local discrepancy case ID from open_discrepancy_case.
            review_note: Non-empty review disposition note.

        Returns:
            The full case record with the stored review note, or an error envelope when the case
            is unknown or already closed, or the note is empty.
        """
        try:
            case_id = _as_str(case_id, "case_id")
            review_note = _as_non_empty_str(review_note, "review_note")
            case = self.config.discrepancy_cases.get(case_id)
            if case is None:
                raise ToolRefusal(
                    "unknown_case",
                    "case_id %s does not exist; known case IDs: %s"
                    % (case_id, sorted(self.config.discrepancy_cases)),
                    "case_id",
                )
            if case.status != "OPEN":
                raise ToolRefusal(
                    "case_closed", "case %s is CLOSED and cannot be annotated" % case_id, "case_id"
                )
            case.review_note = review_note
            return self._case_view(case)
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def close_discrepancy_case(self, case_id: str, review_note: str, closure_evidence: str) -> dict:
        """Close an open discrepancy case with a final review note and closure evidence.

        The case must be OPEN. The status becomes CLOSED, closed_at is the current time, the
        final note and evidence are stored exactly, and a stale flag is resolved against the
        current source version while the original source_version is retained.

        Args:
            case_id: Local discrepancy case ID from open_discrepancy_case.
            review_note: Final non-empty review disposition note.
            closure_evidence: Non-empty evidence text supporting closure.

        Returns:
            The full closed case record, or an error envelope when the case is unknown or already
            closed, or a note or evidence text is empty.
        """
        try:
            case_id = _as_str(case_id, "case_id")
            review_note = _as_non_empty_str(review_note, "review_note")
            closure_evidence = _as_non_empty_str(closure_evidence, "closure_evidence")
            case = self.config.discrepancy_cases.get(case_id)
            if case is None:
                raise ToolRefusal(
                    "unknown_case",
                    "case_id %s does not exist; known case IDs: %s"
                    % (case_id, sorted(self.config.discrepancy_cases)),
                    "case_id",
                )
            if case.status != "OPEN":
                raise ToolRefusal(
                    "case_closed", "case %s is already CLOSED" % case_id, "case_id"
                )
            case.status = "CLOSED"
            case.closed_at = self.config.current_time
            case.review_note = review_note
            case.closure_evidence = closure_evidence
            case.stale = False
            return self._case_view(case)
        except ToolRefusal as refusal:
            return refusal.envelope()

    # ---------------- reads ----------------
    def _request_item(self, row: AtmReplenishmentRequest, is_current: bool) -> dict:
        body = self._request_wire(row)
        body["is_current"] = is_current
        return body

    def _allocation_item(self, row: AtmAllocation, is_current: bool) -> dict:
        body = self._allocation_wire(row)
        body["is_current"] = is_current
        return body

    def _cash_order_item(self, row: CashOrder, is_current: bool) -> dict:
        body = self._cash_order_wire(row)
        body["source_allocation_version"] = row.source_allocation_version
        body["draft_action"] = row.draft_action
        body["exported_at"] = row.exported_at
        body["is_current"] = is_current
        return body

    def _confirmation_item(self, row: DeliveryConfirmation, is_current: bool) -> dict:
        body = self._confirmation_wire(row)
        body["is_current"] = is_current
        return body

    def _pickup_item(self, row: DepositPickupRequest, is_current: bool) -> dict:
        body = self._pickup_wire(row)
        body["draft_action"] = row.draft_action
        body["is_current"] = is_current
        return body

    def _advice_item(self, row: DepositAdvice, is_current: bool) -> dict:
        body = self._advice_wire(row)
        body["is_current"] = is_current
        current_pickup = self._current(self.config.deposit_pickups, "pickup_id", row.pickup_id)
        body["pickup_version_is_current"] = (
            current_pickup is not None and current_pickup.version == row.pickup_version
        )
        return body

    def _receipt_item(self, row: VaultReceiptAcceptance, is_current: bool) -> dict:
        body = self._receipt_view(row)
        body["is_current"] = is_current
        return body

    def _case_item(self, row: DiscrepancyCase) -> dict:
        return self._case_view(row)

    def _serialize(self, collection, id_field: str, record_id: Optional[str], include_versions: bool, builder):
        rows = [row for row in collection.values() if record_id is None or getattr(row, id_field) == record_id]
        highest: Dict[str, int] = {}
        for row in rows:
            version = getattr(row, "version", None)
            if version is None:
                continue
            business_id = getattr(row, id_field)
            if version > highest.get(business_id, 0):
                highest[business_id] = version
        ordered = []
        for row in rows:
            version = getattr(row, "version", None)
            is_current = version is not None and version == highest.get(getattr(row, id_field), 0)
            if not include_versions and version is not None and not is_current:
                continue
            ordered.append(
                (builder(row, is_current), getattr(row, id_field), -1 if version is None else version, row.record_key)
            )
        ordered.sort(key=lambda item: (item[1], item[2], item[3]))
        return [item[0] for item in ordered]

    def _collect_items(self, record_type: str, record_id: Optional[str], include_versions: bool) -> List[dict]:
        if record_type == "atm_replenishment_request":
            return self._serialize(self.config.atm_requests, "request_id", record_id, include_versions, self._request_item)
        if record_type == "atm_allocation":
            return self._serialize(
                self.config.atm_allocations, "allocation_id", record_id, include_versions, self._allocation_item
            )
        if record_type == "cash_order":
            return self._serialize(self.config.cash_orders, "order_id", record_id, include_versions, self._cash_order_item)
        if record_type == "delivery_confirmation":
            return self._serialize(
                self.config.delivery_confirmations,
                "confirmation_id",
                record_id,
                include_versions,
                self._confirmation_item,
            )
        if record_type == "deposit_pickup_request":
            return self._serialize(
                self.config.deposit_pickups, "pickup_id", record_id, include_versions, self._pickup_item
            )
        if record_type == "deposit_advice":
            return self._serialize(
                self.config.deposit_advices, "advice_id", record_id, include_versions, self._advice_item
            )
        if record_type == "vault_receipt_acceptance":
            return self._serialize(
                self.config.vault_receipts, "receipt_id", record_id, include_versions, self._receipt_item
            )
        rows = [
            case
            for case in self.config.discrepancy_cases.values()
            if record_id is None or case.case_id == record_id
        ]
        return [self._case_item(case) for case in sorted(rows, key=lambda case: case.case_id)]

    @tool
    def list_records(
        self,
        record_type: Literal[
            "atm_replenishment_request",
            "atm_allocation",
            "cash_order",
            "delivery_confirmation",
            "deposit_pickup_request",
            "deposit_advice",
            "vault_receipt_acceptance",
            "discrepancy_case",
        ],
        record_id: Optional[str] = None,
        include_versions: Optional[bool] = False,
        limit: Optional[int] = 50,
        offset: Optional[int] = 0,
    ) -> dict:
        """List received peer versions, exported versions, unsent drafts, receipts and cases.

        Returns full stored records of one record_type, optionally filtered by an exact business
        or local ID; a missing record_id yields an empty items array, not an error. Unsent drafts
        with a null version are always included; include_versions false returns only the current
        highest version per business ID. Items are ordered by record_id then version ascending
        and each row carries every stored wire or local field plus is_current (and
        pickup_version_is_current for deposit advices).

        Args:
            record_type: atm_replenishment_request, atm_allocation, cash_order,
                delivery_confirmation, deposit_pickup_request, deposit_advice,
                vault_receipt_acceptance or discrepancy_case.
            record_id: Exact business or local ID to filter on; omit to list all rows of the
                type.
            include_versions: True to return every stored version, false (default) for only the
                current version per business ID plus any unsent draft.
            limit: Maximum items to return, 1 to 200; default 50.
            offset: Number of items to skip, zero or greater; default 0.

        Returns:
            An object with items, total (matching rows before pagination), limit and offset; use
            the returned IDs and versions to build later requests.
        """
        try:
            record_type = _as_str(record_type, "record_type")
            if record_type not in (
                "atm_replenishment_request",
                "atm_allocation",
                "cash_order",
                "delivery_confirmation",
                "deposit_pickup_request",
                "deposit_advice",
                "vault_receipt_acceptance",
                "discrepancy_case",
            ):
                raise ToolRefusal(
                    "invalid_record_type",
                    "record_type must be one of atm_replenishment_request, atm_allocation, cash_order, "
                    "delivery_confirmation, deposit_pickup_request, deposit_advice, "
                    "vault_receipt_acceptance or discrepancy_case, got %r" % record_type,
                    "record_type",
                )
            if record_id is not None:
                record_id = _as_str(record_id, "record_id")
            include_versions = False if include_versions is None else _as_bool(include_versions, "include_versions")
            limit = 50 if limit is None else _as_int(limit, "limit", minimum=1, maximum=200)
            offset = 0 if offset is None else _as_int(offset, "offset", minimum=0)

            items = self._collect_items(record_type, record_id, include_versions)
            total = len(items)
            page = items[offset : offset + limit]
            return {"items": page, "total": total, "limit": limit, "offset": offset}
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def list_reference_data(self, reference_type: Optional[str] = None) -> dict:
        """Read the shared branch, ATM site, denomination and vault references and cycle window.

        No state is written. The returned activity window fixes the currency, the
        America/Detroit calendar basis, the 2026-09-08 to 2026-11-25 span and the two non-business
        days used to validate delivery and pickup dates.

        Args:
            reference_type: Optional filter of branch, atm_site, denomination or vault; omit to
                return every reference row.

        Returns:
            An object with currency, activity_window (start_date, end_date, time_zone,
            non_business_days) and references, each with reference_type, reference_id, name,
            unit_value_cents and currency.
        """
        try:
            rows = list(self.config.references.values())
            if reference_type is not None:
                reference_type = _as_str(reference_type, "reference_type")
                if reference_type not in ("branch", "atm_site", "denomination", "vault"):
                    raise ToolRefusal(
                        "invalid_reference_type",
                        "reference_type must be branch, atm_site, denomination or vault, got %r" % reference_type,
                        "reference_type",
                    )
                rows = [row for row in rows if row.reference_type == reference_type]
            rows.sort(key=lambda row: (row.reference_type, row.reference_id))
            return {
                "currency": CURRENCY,
                "activity_window": {
                    "start_date": ACTIVITY_START.isoformat(),
                    "end_date": ACTIVITY_END.isoformat(),
                    "time_zone": "America/Detroit",
                    "non_business_days": [day.isoformat() for day in NON_BUSINESS_DAYS],
                },
                "references": [
                    {
                        "reference_type": row.reference_type,
                        "reference_id": row.reference_id,
                        "name": row.name,
                        "unit_value_cents": row.unit_value_cents,
                        "currency": row.currency,
                    }
                    for row in rows
                ],
            }
        except ToolRefusal as refusal:
            return refusal.envelope()


TOOL_CLASS = SaginawCommerce
