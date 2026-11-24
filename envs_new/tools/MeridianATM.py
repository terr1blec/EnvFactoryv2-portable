"""MeridianATM — ATM replenishment console for Meridian ATM Services.

Owner: Meridian ATM Services (ATM operations coordinator) inside the
SaginawValleyCash ecosystem.  The console versions ATM replenishment requests it
exports to Saginaw Commerce Bank, imports the bank's versioned ATM allocations
and Sentinel Armored Transport's versioned delivery confirmations, records
local cassette counts with discrepancies, and reviews exceptions.  It never
issues currency, holds a vault, or dispatches trucks.
"""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

ACTIVITY_START = date(2026, 9, 8)
ACTIVITY_END = date(2026, 11, 25)

_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")

DenominationCode = Literal["USD_20_NOTE", "USD_10_NOTE", "USD_QUARTER_ROLL"]
ExceptionFlag = Literal[
    "NO_ALLOCATION",
    "ALLOCATION_DENIED",
    "STALE_ALLOCATION",
    "ALLOCATION_SITE_MISMATCH",
    "ALLOCATION_VARIANCE",
    "CARRIER_DISCREPANCY",
    "SEAL_MISMATCH",
    "STALE_CONFIRMATION",
]
DiscrepancyKind = Literal[
    "COUNT_VARIANCE",
    "CARRIER_VARIANCE",
    "SEAL_MISMATCH",
    "ALLOCATION_EXCEPTION",
    "STALE_CONFIRMATION",
]


# ---------------------------------------------------------------------------
# small helpers (module level, pure)
# ---------------------------------------------------------------------------
class _Refuse(Exception):
    """Internal refusal carrying the shared error envelope fields."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_instant(value: str) -> datetime:
    """Parse a timezone-aware ISO 8601 instant into an aware UTC datetime."""
    if not isinstance(value, str):
        raise ValueError("value must be an ISO 8601 timestamp string")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError("value must be a valid ISO 8601 instant") from exc
    if parsed.tzinfo is None:
        raise ValueError("instant must carry a timezone offset")
    return parsed.astimezone(timezone.utc)


def _parse_instant_arg(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refuse("invalid_datetime", f"{field} must be a timezone-aware ISO 8601 instant string.", field)
    try:
        return _parse_instant(value)
    except ValueError as exc:
        raise _Refuse("invalid_datetime", f"{field} is not a valid timezone-aware ISO 8601 instant: {value!r}.", field) from exc


def _parse_calendar_date(value, field: str) -> date:
    if not isinstance(value, str):
        raise _Refuse("invalid_date", f"{field} must be a calendar date string in YYYY-MM-DD format.", field)
    text = value.strip()
    if not _DATE_PATTERN.match(text):
        raise _Refuse("invalid_date", f"{field} must be a calendar date in YYYY-MM-DD format; got {value!r}.", field)
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise _Refuse("invalid_date", f"{field} is not a real calendar date: {value!r}.", field) from exc


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _detroit_date(instant: datetime) -> date:
    """America/Detroit calendar date for an aware UTC instant."""
    try:
        from zoneinfo import ZoneInfo

        return instant.astimezone(ZoneInfo("America/Detroit")).date()
    except Exception:
        year = instant.year
        dst_start = datetime(year, 3, _nth_sunday(year, 3, 2).day, 7, 0, tzinfo=timezone.utc)
        dst_end = datetime(year, 11, _nth_sunday(year, 11, 1).day, 6, 0, tzinfo=timezone.utc)
        hours = -4 if dst_start <= instant < dst_end else -5
        return (instant + timedelta(hours=hours)).date()


def _request_key(request_id: str, version: int) -> str:
    return f"{request_id}@v{version}"


def _allocation_key(allocation_id: str, version: int) -> str:
    return f"{allocation_id}@v{version}"


def _confirmation_key(confirmation_id: str, version: int) -> str:
    return f"{confirmation_id}@v{version}"


def _receipt_key(receipt_id: str, version: int) -> str:
    return f"{receipt_id}@v{version}"


# ---------------------------------------------------------------------------
# database schema
# ---------------------------------------------------------------------------
class AtmSiteReference(BaseModel):
    atm_site_id: str = Field(description="Exact ATM site identifier.")
    name: str = Field(description="Human-readable ATM site name.")


class DenominationReference(BaseModel):
    denomination_code: DenominationCode = Field(description="Exact shared denomination code.")
    value_cents: int = Field(ge=0, description="Integer value of one unit in USD cents.")
    unit_type: Literal["NOTE", "ROLL"] = Field(description="Simulator-local unit label.")


class ReplenishmentRequestDraft(BaseModel):
    request_id: str = Field(description="Exact request business ID chosen by the operator.")
    action: Literal["NEW", "CORRECTION", "WITHDRAWAL"] = Field(
        description="Action the next export will perform."
    )
    atm_site_id: str = Field(description="Target ATM site ID for the pending export.")
    requested_amount_cents: int = Field(
        gt=0, description="Positive integer USD cents requested."
    )
    currency: Literal["USD"] = Field(default="USD", description="Currency; always USD.")
    requested_delivery_date: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Calendar date YYYY-MM-DD in America/Detroit.",
    )


class ReplenishmentRequest(BaseModel):
    request_id: str = Field(description="Exact immutable business ID shared by every version.")
    version: int = Field(ge=1, description="Integer version starting at 1; currentness is highest.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Null for version 1; otherwise the replaced version."
    )
    atm_site_id: str = Field(description="ATM site being replenished.")
    requested_amount_cents: int = Field(gt=0, description="Positive integer USD cents requested.")
    currency: Literal["USD"] = Field(default="USD", description="Currency; always USD.")
    requested_delivery_date: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Calendar date YYYY-MM-DD in America/Detroit.",
    )
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(
        description="SUBMITTED or WITHDRAWN; WITHDRAWN is terminal for the request_id."
    )


class AtmAllocation(BaseModel):
    allocation_id: str = Field(description="Exact allocation business ID.")
    version: int = Field(ge=1, description="Integer version starting at 1; currentness is highest.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Null for version 1; otherwise the replaced version."
    )
    request_id: str = Field(description="Exact ReplenishmentRequest business ID answered.")
    request_version: int = Field(ge=1, description="Pinned request version answered.")
    atm_site_id: str = Field(description="ATM site of the pinned request version.")
    approved_amount_cents: int = Field(ge=0, description="Integer USD cents approved.")
    currency: Literal["USD"] = Field(default="USD", description="Currency; always USD.")
    expected_delivery_date: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Calendar date YYYY-MM-DD in America/Detroit.",
    )
    status: Literal["APPROVED", "PARTIAL", "DENIED"] = Field(
        description="APPROVED, PARTIAL or DENIED."
    )


class DeliveryConfirmation(BaseModel):
    confirmation_id: str = Field(description="Exact confirmation business ID.")
    version: int = Field(ge=1, description="Integer version starting at 1; currentness is highest.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Null for version 1; otherwise the replaced version."
    )
    dispatch_id: str = Field(description="Exact carrier dispatch ID recorded from the wire.")
    dispatch_version: int = Field(ge=1, description="Pinned dispatch version recorded from the wire.")
    order_id: str = Field(description="Exact cash order ID recorded from the wire.")
    order_version: int = Field(ge=1, description="Pinned cash order version recorded from the wire.")
    destination_type: Literal["ATM"] = Field(
        description="ATM for this member; BRANCH confirmations are out of scope."
    )
    destination_id: str = Field(description="ATM site ID that received the delivery.")
    delivered_amount_cents: int = Field(ge=0, description="Integer USD cents delivered.")
    currency: Literal["USD"] = Field(default="USD", description="Currency; always USD.")
    seal_number: str = Field(description="Exact carrier seal string.")
    delivered_at: str = Field(description="Timezone-aware ISO 8601 instant of the delivery.")
    discrepancy_amount_cents: int = Field(description="Signed integer carrier count variance.")
    status: Literal["DELIVERED", "CORRECTED", "VOID"] = Field(
        description="DELIVERED, CORRECTED or VOID; VOID is terminal."
    )


class CassetteLine(BaseModel):
    denomination_code: DenominationCode = Field(description="Shared denomination code counted.")
    quantity: int = Field(ge=0, description="Integer count of notes or rolls counted.")


class CassetteReceipt(BaseModel):
    receipt_id: str = Field(description="Simulator-local receipt business ID shared by every version.")
    version: int = Field(ge=1, description="Integer version starting at 1; currentness is highest.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Null for version 1; otherwise the replaced receipt version."
    )
    confirmation_id: str = Field(description="Delivery confirmation ID cited by this version.")
    confirmation_version: int = Field(ge=1, description="Exact confirmation version cited.")
    dispatch_id: str = Field(description="Snapshot of the cited confirmation dispatch ID.")
    dispatch_version: int = Field(ge=1, description="Snapshot of the cited confirmation dispatch version.")
    order_id: str = Field(description="Snapshot of the cited confirmation order ID.")
    order_version: int = Field(ge=1, description="Snapshot of the cited confirmation order version.")
    allocation_id: Optional[str] = Field(
        default=None, description="Optional cited allocation ID; null when no allocation was cited."
    )
    allocation_version: Optional[int] = Field(
        default=None, description="Optional cited allocation version; null when none was cited."
    )
    atm_site_id: str = Field(description="ATM site from the cited confirmation destination.")
    currency: Literal["USD"] = Field(default="USD", description="Currency; always USD.")
    seal_number_observed: str = Field(description="Exact seal string observed during the local count.")
    lines: List[CassetteLine] = Field(
        default_factory=list, description="Ordered counted denomination lines."
    )
    counted_amount_cents: int = Field(ge=0, description="Exact sum of line quantity times value.")
    expected_delivered_amount_cents: int = Field(
        ge=0, description="Snapshot of the cited confirmation delivered_amount_cents."
    )
    discrepancy_amount_cents: int = Field(
        description="Signed counted_amount_cents minus expected_delivered_amount_cents."
    )
    allocation_variance_cents: Optional[int] = Field(
        default=None,
        description="Signed expected delivered minus cited allocation approved amount; null without allocation.",
    )
    counted_at: str = Field(description="Timezone-aware ISO 8601 instant of the local count.")
    status: Literal["RECORDED", "CORRECTED", "VOID"] = Field(
        description="RECORDED, CORRECTED or VOID; VOID is terminal for the receipt_id."
    )
    exception_flags: List[ExceptionFlag] = Field(
        default_factory=list, description="Simulator-local exception flags derived at recording time."
    )
    reason: Optional[str] = Field(
        default=None, description="Correction or void reason; null for the initial recorded version."
    )


class CassetteDiscrepancy(BaseModel):
    discrepancy_id: str = Field(description="Simulator-local review ID.")
    receipt_id: str = Field(description="Cassette receipt business ID under review.")
    receipt_version: int = Field(ge=1, description="Exact receipt version under review.")
    kind: DiscrepancyKind = Field(description="Review kind.")
    amount_cents: Optional[int] = Field(
        default=None, description="Signed integer amount when the kind carries one; null otherwise."
    )
    status: Literal["OPEN", "RESOLVED"] = Field(description="OPEN or RESOLVED.")
    resolution_note: Optional[str] = Field(
        default=None, description="Exact resolution note; null while OPEN."
    )
    resolved_at: Optional[str] = Field(
        default=None, description="Timezone-aware instant of resolution; null while OPEN."
    )


def _seed_atm_sites() -> Dict[str, AtmSiteReference]:
    return {
        "ATM-0142": AtmSiteReference(atm_site_id="ATM-0142", name="Saginaw Main ATM"),
        "ATM-0207": AtmSiteReference(atm_site_id="ATM-0207", name="Bay City Plaza ATM"),
    }


def _seed_denominations() -> Dict[str, DenominationReference]:
    return {
        "USD_20_NOTE": DenominationReference(
            denomination_code="USD_20_NOTE", value_cents=2000, unit_type="NOTE"
        ),
        "USD_10_NOTE": DenominationReference(
            denomination_code="USD_10_NOTE", value_cents=1000, unit_type="NOTE"
        ),
        "USD_QUARTER_ROLL": DenominationReference(
            denomination_code="USD_QUARTER_ROLL", value_cents=1000, unit_type="ROLL"
        ),
    }


def _seed_requests() -> Dict[str, ReplenishmentRequest]:
    opening = ReplenishmentRequest(
        request_id="ATMREQ-2026-09-14-0142",
        version=1,
        predecessor_version=None,
        atm_site_id="ATM-0142",
        requested_amount_cents=6000000,
        currency="USD",
        requested_delivery_date="2026-09-16",
        status="SUBMITTED",
    )
    return {_request_key(opening.request_id, opening.version): opening}


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-09-14T13:00:00+00:00",
        description="Console clock as a timezone-aware ISO 8601 instant; runtime-owned.",
    )
    atm_sites: Dict[str, AtmSiteReference] = Field(
        default_factory=_seed_atm_sites, description="Shared ATM site reference records."
    )
    denominations: Dict[str, DenominationReference] = Field(
        default_factory=_seed_denominations, description="Shared denomination reference records."
    )
    request_drafts: Dict[str, ReplenishmentRequestDraft] = Field(
        default_factory=dict, description="Unsent request drafts keyed by request_id."
    )
    requests: Dict[str, ReplenishmentRequest] = Field(
        default_factory=_seed_requests,
        description="Every exported request version keyed by request_id@v<version>.",
    )
    allocations: Dict[str, AtmAllocation] = Field(
        default_factory=dict,
        description="Every imported allocation version keyed by allocation_id@v<version>.",
    )
    confirmations: Dict[str, DeliveryConfirmation] = Field(
        default_factory=dict,
        description="Every imported delivery confirmation version keyed by confirmation_id@v<version>.",
    )
    receipts: Dict[str, CassetteReceipt] = Field(
        default_factory=dict,
        description="Every local cassette receipt version keyed by receipt_id@v<version>.",
    )
    discrepancies: Dict[str, CassetteDiscrepancy] = Field(
        default_factory=dict, description="Local discrepancy reviews keyed by discrepancy_id."
    )
    receipt_seq: int = Field(default=0, ge=0, description="Last issued local receipt number.")
    discrepancy_seq: int = Field(default=0, ge=0, description="Last issued local review number.")


DATABASE_SCHEMA = [
    AtmSiteReference,
    DenominationReference,
    ReplenishmentRequestDraft,
    ReplenishmentRequest,
    AtmAllocation,
    DeliveryConfirmation,
    CassetteLine,
    CassetteReceipt,
    CassetteDiscrepancy,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/atm_sites",
        "/denominations",
        "/requests",
        "/request_drafts",
        "/receipts",
        "/discrepancies",
        "/receipt_seq",
        "/discrepancy_seq",
    ],
    "advance": ["/allocations", "/confirmations"],
    "protected": [
        "/requests/*/request_id",
        "/requests/*/version",
        "/allocations/*/allocation_id",
        "/allocations/*/version",
        "/confirmations/*/confirmation_id",
        "/confirmations/*/version",
        "/receipts/*/receipt_id",
        "/receipts/*/version",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance: links between records and derived totals."""
    sites = after.get("atm_sites") or {}
    denominations = after.get("denominations") or {}
    requests = after.get("requests") or {}
    allocations = after.get("allocations") or {}
    confirmations = after.get("confirmations") or {}
    receipts = after.get("receipts") or {}
    discrepancies = after.get("discrepancies") or {}

    if mode == "advance":
        for name in (
            "requests",
            "request_drafts",
            "allocations",
            "confirmations",
            "receipts",
            "discrepancies",
        ):
            previous = before.get(name) or {}
            current = after.get(name) or {}
            for record_key, record in previous.items():
                if current.get(record_key) != record:
                    raise ValueError(
                        f"/{name}/{record_key}: committed history cannot be changed or removed; "
                        "append a new version instead"
                    )

    for key, req in requests.items():
        expected_key = f"{req.get('request_id')}@v{req.get('version')}"
        if key != expected_key:
            raise ValueError(
                f"/requests/{key}: record key must be request_id@v<version>; "
                f"request_id {req.get('request_id')!r} version {req.get('version')!r} expects {expected_key!r}"
            )
        if req.get("atm_site_id") not in sites:
            raise ValueError(
                f"/requests/{key}/atm_site_id: {req.get('atm_site_id')!r} is not a known ATM site; "
                f"accepted values are {sorted(sites)}"
            )
        amount = req.get("requested_amount_cents")
        if not _is_int(amount) or amount <= 0:
            raise ValueError(
                f"/requests/{key}/requested_amount_cents: {amount!r} must be a positive integer number of USD cents"
            )
        version = req.get("version")
        predecessor = req.get("predecessor_version")
        if version == 1 and predecessor is not None:
            raise ValueError(
                f"/requests/{key}/predecessor_version: version 1 must have null predecessor_version, "
                f"got {predecessor!r}"
            )
        if _is_int(version) and version > 1 and (
            not _is_int(predecessor) or predecessor < 1 or predecessor >= version
        ):
            raise ValueError(
                f"/requests/{key}/predecessor_version: {predecessor!r} must be a lower existing version "
                f"below {version}"
            )

    for key, alloc in allocations.items():
        expected_key = f"{alloc.get('allocation_id')}@v{alloc.get('version')}"
        if key != expected_key:
            raise ValueError(
                f"/allocations/{key}: record key must be allocation_id@v<version>; "
                f"expected {expected_key!r}"
            )
        pinned_key = f"{alloc.get('request_id')}@v{alloc.get('request_version')}"
        pinned = requests.get(pinned_key)
        if pinned is None:
            raise ValueError(
                f"/allocations/{key}: request {alloc.get('request_id')!r} version "
                f"{alloc.get('request_version')!r} is not an exported request version; "
                f"import allocations only for exported request versions such as {sorted(requests)}"
            )
        if alloc.get("atm_site_id") != pinned.get("atm_site_id"):
            raise ValueError(
                f"/allocations/{key}/atm_site_id: {alloc.get('atm_site_id')!r} must equal the pinned "
                f"request site {pinned.get('atm_site_id')!r}"
            )
        approved = alloc.get("approved_amount_cents")
        if not _is_int(approved) or approved < 0:
            raise ValueError(
                f"/allocations/{key}/approved_amount_cents: {approved!r} must be an integer of at least 0"
            )

    for key, conf in confirmations.items():
        if conf.get("destination_type") != "ATM":
            raise ValueError(
                f"/confirmations/{key}/destination_type: {conf.get('destination_type')!r} is out of scope; "
                "MeridianATM stores ATM confirmations only"
            )
        if conf.get("destination_id") not in sites:
            raise ValueError(
                f"/confirmations/{key}/destination_id: {conf.get('destination_id')!r} is not a known ATM site; "
                f"accepted values are {sorted(sites)}"
            )

    for key, receipt in receipts.items():
        expected_key = f"{receipt.get('receipt_id')}@v{receipt.get('version')}"
        if key != expected_key:
            raise ValueError(
                f"/receipts/{key}: record key must be receipt_id@v<version>; expected {expected_key!r}"
            )
        confirmation = confirmations.get(
            f"{receipt.get('confirmation_id')}@v{receipt.get('confirmation_version')}"
        )
        if confirmation is None:
            raise ValueError(
                f"/receipts/{key}/confirmation_id: no stored delivery confirmation "
                f"{receipt.get('confirmation_id')!r} version {receipt.get('confirmation_version')!r}"
            )
        snapshot_fields = ("dispatch_id", "dispatch_version", "order_id", "order_version")
        for field_name in snapshot_fields:
            if receipt.get(field_name) != confirmation.get(field_name):
                raise ValueError(
                    f"/receipts/{key}/{field_name}: {receipt.get(field_name)!r} must match the cited "
                    f"confirmation value {confirmation.get(field_name)!r}"
                )
        if receipt.get("atm_site_id") != confirmation.get("destination_id"):
            raise ValueError(
                f"/receipts/{key}/atm_site_id: {receipt.get('atm_site_id')!r} must match the cited "
                f"confirmation destination {confirmation.get('destination_id')!r}"
            )
        total = 0
        for line in receipt.get("lines") or []:
            denomination = denominations.get(line.get("denomination_code"))
            if denomination is None:
                raise ValueError(
                    f"/receipts/{key}/lines: denomination_code {line.get('denomination_code')!r} is not a "
                    f"shared denomination; accepted values are {sorted(denominations)}"
                )
            quantity = line.get("quantity")
            if not _is_int(quantity) or quantity < 0:
                raise ValueError(
                    f"/receipts/{key}/lines: quantity {quantity!r} must be an integer of at least 0"
                )
            total += quantity * denomination.get("value_cents", 0)
        if receipt.get("counted_amount_cents") != total:
            raise ValueError(
                f"/receipts/{key}/counted_amount_cents: {receipt.get('counted_amount_cents')!r} must equal the "
                f"line total {total}"
            )
        expected = receipt.get("expected_delivered_amount_cents")
        if receipt.get("discrepancy_amount_cents") != total - (expected or 0):
            raise ValueError(
                f"/receipts/{key}/discrepancy_amount_cents: {receipt.get('discrepancy_amount_cents')!r} must equal "
                f"counted {total} minus expected {expected!r}"
            )
        if receipt.get("allocation_id") is not None:
            allocation = allocations.get(
                f"{receipt.get('allocation_id')}@v{receipt.get('allocation_version')}"
            )
            if allocation is None:
                raise ValueError(
                    f"/receipts/{key}/allocation_id: no stored allocation {receipt.get('allocation_id')!r} "
                    f"version {receipt.get('allocation_version')!r}; omit the allocation or cite a stored version"
                )
            if receipt.get("allocation_variance_cents") != (expected or 0) - allocation.get(
                "approved_amount_cents", 0
            ):
                raise ValueError(
                    f"/receipts/{key}/allocation_variance_cents: {receipt.get('allocation_variance_cents')!r} must "
                    f"equal expected {expected!r} minus approved {allocation.get('approved_amount_cents')!r}"
                )

    for key, review in discrepancies.items():
        if key != review.get("discrepancy_id"):
            raise ValueError(
                f"/discrepancies/{key}: record key must equal discrepancy_id {review.get('discrepancy_id')!r}"
            )
        receipt_key = f"{review.get('receipt_id')}@v{review.get('receipt_version')}"
        if receipts.get(receipt_key) is None:
            raise ValueError(
                f"/discrepancies/{key}: receipt {review.get('receipt_id')!r} version "
                f"{review.get('receipt_version')!r} does not exist; review an existing receipt version"
            )


# ---------------------------------------------------------------------------
# response serializers (public wire shapes only)
# ---------------------------------------------------------------------------
def _request_wire(req: ReplenishmentRequest) -> dict:
    return {
        "request_id": req.request_id,
        "version": req.version,
        "predecessor_version": req.predecessor_version,
        "atm_site_id": req.atm_site_id,
        "requested_amount_cents": req.requested_amount_cents,
        "currency": req.currency,
        "requested_delivery_date": req.requested_delivery_date,
        "status": req.status,
    }


def _allocation_wire(alloc: AtmAllocation) -> dict:
    return {
        "allocation_id": alloc.allocation_id,
        "version": alloc.version,
        "predecessor_version": alloc.predecessor_version,
        "request_id": alloc.request_id,
        "request_version": alloc.request_version,
        "atm_site_id": alloc.atm_site_id,
        "approved_amount_cents": alloc.approved_amount_cents,
        "currency": alloc.currency,
        "expected_delivery_date": alloc.expected_delivery_date,
        "status": alloc.status,
    }


def _confirmation_wire(conf: DeliveryConfirmation) -> dict:
    return {
        "confirmation_id": conf.confirmation_id,
        "version": conf.version,
        "predecessor_version": conf.predecessor_version,
        "dispatch_id": conf.dispatch_id,
        "dispatch_version": conf.dispatch_version,
        "order_id": conf.order_id,
        "order_version": conf.order_version,
        "destination_type": conf.destination_type,
        "destination_id": conf.destination_id,
        "delivered_amount_cents": conf.delivered_amount_cents,
        "currency": conf.currency,
        "seal_number": conf.seal_number,
        "delivered_at": conf.delivered_at,
        "discrepancy_amount_cents": conf.discrepancy_amount_cents,
        "status": conf.status,
    }


def _receipt_wire(receipt: CassetteReceipt) -> dict:
    return {
        "receipt_id": receipt.receipt_id,
        "version": receipt.version,
        "predecessor_version": receipt.predecessor_version,
        "confirmation_id": receipt.confirmation_id,
        "confirmation_version": receipt.confirmation_version,
        "dispatch_id": receipt.dispatch_id,
        "dispatch_version": receipt.dispatch_version,
        "order_id": receipt.order_id,
        "order_version": receipt.order_version,
        "allocation_id": receipt.allocation_id,
        "allocation_version": receipt.allocation_version,
        "atm_site_id": receipt.atm_site_id,
        "currency": receipt.currency,
        "seal_number_observed": receipt.seal_number_observed,
        "lines": [
            {"denomination_code": line.denomination_code, "quantity": line.quantity}
            for line in receipt.lines
        ],
        "counted_amount_cents": receipt.counted_amount_cents,
        "expected_delivered_amount_cents": receipt.expected_delivered_amount_cents,
        "discrepancy_amount_cents": receipt.discrepancy_amount_cents,
        "allocation_variance_cents": receipt.allocation_variance_cents,
        "counted_at": receipt.counted_at,
        "status": receipt.status,
        "exception_flags": list(receipt.exception_flags),
        "reason": receipt.reason,
    }


def _discrepancy_wire(review: CassetteDiscrepancy) -> dict:
    return {
        "discrepancy_id": review.discrepancy_id,
        "receipt_id": review.receipt_id,
        "receipt_version": review.receipt_version,
        "kind": review.kind,
        "amount_cents": review.amount_cents,
        "status": review.status,
        "resolution_note": review.resolution_note,
        "resolved_at": review.resolved_at,
    }


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class MeridianATM:
    """ATM operations coordinator's console for Meridian ATM Services."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers --------------------------------------------------
    def _now(self) -> datetime:
        try:
            return _parse_instant(self.config.current_time)
        except ValueError:
            return datetime(2026, 9, 14, 13, 0, tzinfo=timezone.utc)

    def _local_today(self) -> date:
        return _detroit_date(self._now())

    @staticmethod
    def _max_version(records, id_field: str, business_id: str) -> Optional[int]:
        versions = [
            getattr(record, "version")
            for record in records.values()
            if getattr(record, id_field) == business_id
        ]
        return max(versions) if versions else None

    def _check_delivery_window(self, delivery: date, field: str = "requested_delivery_date") -> None:
        if delivery < ACTIVITY_START or delivery > ACTIVITY_END:
            raise _Refuse(
                "date_out_of_window",
                f"{field} must fall between 2026-09-08 and 2026-11-25; got {delivery.isoformat()}.",
                field,
            )
        today = self._local_today()
        if delivery < today:
            raise _Refuse(
                "date_in_past",
                f"{field} must not precede the current America/Detroit date {today.isoformat()}; "
                f"got {delivery.isoformat()}.",
                field,
            )

    def _require_current_confirmation(
        self, confirmation_id, confirmation_version
    ) -> DeliveryConfirmation:
        if not isinstance(confirmation_id, str) or not confirmation_id:
            raise _Refuse(
                "invalid_confirmation_id", "confirmation_id must be a non-empty exact string.",
                "confirmation_id",
            )
        if not _is_int(confirmation_version) or confirmation_version < 1:
            raise _Refuse(
                "invalid_version", "confirmation_version must be an integer of at least 1.",
                "confirmation_version",
            )
        confirmation = self.config.confirmations.get(
            _confirmation_key(confirmation_id, confirmation_version)
        )
        if confirmation is None:
            raise _Refuse(
                "confirmation_not_found",
                f"No delivery confirmation {confirmation_id} version {confirmation_version} has been received.",
                "confirmation_id",
            )
        current = self._max_version(self.config.confirmations, "confirmation_id", confirmation_id)
        if confirmation_version != current:
            raise _Refuse(
                "confirmation_not_current",
                f"Confirmation {confirmation_id} version {confirmation_version} is not current; "
                f"the current version is {current}. Cite the current version.",
                "confirmation_version",
            )
        if confirmation.status == "VOID":
            raise _Refuse(
                "confirmation_void",
                f"Confirmation {confirmation_id} version {confirmation_version} is VOID and cannot back a receipt.",
                "confirmation_version",
            )
        return confirmation

    def _resolve_allocation(self, allocation_id, allocation_version) -> Optional[AtmAllocation]:
        if allocation_id is None and allocation_version is None:
            return None
        if allocation_id is None or allocation_version is None:
            raise _Refuse(
                "allocation_reference_incomplete",
                "allocation_id and allocation_version must be supplied together or omitted together.",
                "allocation_id" if allocation_id is None else "allocation_version",
            )
        if not isinstance(allocation_id, str) or not allocation_id:
            raise _Refuse(
                "invalid_allocation_id", "allocation_id must be a non-empty exact string.",
                "allocation_id",
            )
        if not _is_int(allocation_version) or allocation_version < 1:
            raise _Refuse(
                "invalid_allocation_version", "allocation_version must be an integer of at least 1.",
                "allocation_version",
            )
        allocation = self.config.allocations.get(
            _allocation_key(allocation_id, allocation_version)
        )
        if allocation is None:
            raise _Refuse(
                "allocation_not_found",
                f"No ATM allocation {allocation_id} version {allocation_version} has been received.",
                "allocation_id",
            )
        return allocation

    def _value_lines(self, raw_lines):
        if not isinstance(raw_lines, list):
            raise _Refuse(
                "invalid_lines",
                "lines must be an ordered array of objects with denomination_code and quantity.",
                "lines",
            )
        if not raw_lines:
            raise _Refuse("invalid_lines", "lines must contain at least one denomination line.", "lines")
        valued: List[CassetteLine] = []
        total = 0
        for index, item in enumerate(raw_lines):
            if not isinstance(item, dict):
                raise _Refuse(
                    "invalid_lines",
                    f"lines[{index}] must be an object with denomination_code and quantity.",
                    "lines",
                )
            code = item.get("denomination_code")
            quantity = item.get("quantity")
            if not isinstance(code, str) or code not in self.config.denominations:
                raise _Refuse(
                    "unknown_denomination",
                    f"lines[{index}].denomination_code must be one of "
                    f"{sorted(self.config.denominations)}.",
                    "lines",
                )
            if not _is_int(quantity) or quantity < 0:
                raise _Refuse(
                    "invalid_quantity",
                    f"lines[{index}].quantity must be an integer of at least 0.",
                    "lines",
                )
            valued.append(CassetteLine(denomination_code=code, quantity=quantity))
            total += quantity * self.config.denominations[code].value_cents
        return valued, total

    def _prepare_receipt(self, confirmation, allocation, raw_lines, seal_observed, counted_at_raw):
        lines, counted_total = self._value_lines(raw_lines)
        if not isinstance(seal_observed, str):
            raise _Refuse(
                "invalid_seal", "seal_number_observed must be an exact string.",
                "seal_number_observed",
            )
        counted_at = _parse_instant_arg(counted_at_raw, "counted_at")
        delivered_at = _parse_instant(confirmation.delivered_at)
        now = self._now()
        if counted_at < delivered_at:
            raise _Refuse(
                "invalid_counted_at",
                f"counted_at must be at or after the cited confirmation delivered_at "
                f"{confirmation.delivered_at}.",
                "counted_at",
            )
        if counted_at > now:
            raise _Refuse(
                "invalid_counted_at",
                f"counted_at must not be later than the console current_time "
                f"{self.config.current_time}.",
                "counted_at",
            )

        expected = confirmation.delivered_amount_cents
        discrepancy = counted_total - expected
        allocation_variance: Optional[int] = None
        flags: List[str] = []
        if allocation is None:
            flags.append("NO_ALLOCATION")
        else:
            allocation_variance = expected - allocation.approved_amount_cents
            if allocation.status == "DENIED":
                flags.append("ALLOCATION_DENIED")
            current_allocation_version = self._max_version(
                self.config.allocations, "allocation_id", allocation.allocation_id
            )
            current_request_version = self._max_version(
                self.config.requests, "request_id", allocation.request_id
            )
            pinned = self.config.requests.get(
                _request_key(allocation.request_id, allocation.request_version)
            )
            if (
                allocation.version != current_allocation_version
                or allocation.request_version != current_request_version
                or (pinned is not None and pinned.status == "WITHDRAWN")
            ):
                flags.append("STALE_ALLOCATION")
            if allocation.atm_site_id != confirmation.destination_id:
                flags.append("ALLOCATION_SITE_MISMATCH")
            if allocation_variance != 0:
                flags.append("ALLOCATION_VARIANCE")
        if confirmation.discrepancy_amount_cents != 0:
            flags.append("CARRIER_DISCREPANCY")
        if seal_observed != confirmation.seal_number:
            flags.append("SEAL_MISMATCH")

        reviews: List[tuple] = []
        if discrepancy != 0:
            reviews.append(("COUNT_VARIANCE", discrepancy))
        if confirmation.discrepancy_amount_cents != 0:
            reviews.append(("CARRIER_VARIANCE", confirmation.discrepancy_amount_cents))
        if "SEAL_MISMATCH" in flags:
            reviews.append(("SEAL_MISMATCH", None))
        if any(
            flag in flags
            for flag in (
                "NO_ALLOCATION",
                "ALLOCATION_DENIED",
                "STALE_ALLOCATION",
                "ALLOCATION_SITE_MISMATCH",
                "ALLOCATION_VARIANCE",
            )
        ):
            reviews.append(("ALLOCATION_EXCEPTION", allocation_variance))

        payload = {
            "confirmation_id": confirmation.confirmation_id,
            "confirmation_version": confirmation.version,
            "dispatch_id": confirmation.dispatch_id,
            "dispatch_version": confirmation.dispatch_version,
            "order_id": confirmation.order_id,
            "order_version": confirmation.order_version,
            "allocation_id": allocation.allocation_id if allocation is not None else None,
            "allocation_version": allocation.version if allocation is not None else None,
            "atm_site_id": confirmation.destination_id,
            "currency": confirmation.currency,
            "seal_number_observed": seal_observed,
            "lines": lines,
            "counted_amount_cents": counted_total,
            "expected_delivered_amount_cents": expected,
            "discrepancy_amount_cents": discrepancy,
            "allocation_variance_cents": allocation_variance,
            "counted_at": counted_at_raw,
            "exception_flags": flags,
        }
        return payload, reviews

    def _current_receipts(self) -> List[CassetteReceipt]:
        best: Dict[str, CassetteReceipt] = {}
        for receipt in self.config.receipts.values():
            current = best.get(receipt.receipt_id)
            if current is None or receipt.version > current.version:
                best[receipt.receipt_id] = receipt
        return [best[receipt_id] for receipt_id in sorted(best)]

    def _receipt_citing(
        self, confirmation_id: str, confirmation_version: int, exclude_receipt_id: Optional[str] = None
    ) -> Optional[CassetteReceipt]:
        for receipt in self._current_receipts():
            if receipt.status == "VOID":
                continue
            if exclude_receipt_id is not None and receipt.receipt_id == exclude_receipt_id:
                continue
            if (
                receipt.confirmation_id == confirmation_id
                and receipt.confirmation_version == confirmation_version
            ):
                return receipt
        return None

    def _next_receipt_id(self) -> str:
        taken = {receipt.receipt_id for receipt in self.config.receipts.values()}
        number = self.config.receipt_seq
        while True:
            number += 1
            candidate = f"RCPT-{number:04d}"
            if candidate not in taken:
                break
        self.config.receipt_seq = number
        return candidate

    def _next_discrepancy_id(self) -> str:
        taken = set(self.config.discrepancies)
        number = self.config.discrepancy_seq
        while True:
            number += 1
            candidate = f"DISC-{number:04d}"
            if candidate not in taken:
                break
        self.config.discrepancy_seq = number
        return candidate

    def _open_review(self, receipt_id: str, receipt_version: int, kind: str, amount) -> str:
        discrepancy_id = self._next_discrepancy_id()
        self.config.discrepancies[discrepancy_id] = CassetteDiscrepancy(
            discrepancy_id=discrepancy_id,
            receipt_id=receipt_id,
            receipt_version=receipt_version,
            kind=kind,
            amount_cents=amount,
            status="OPEN",
            resolution_note=None,
            resolved_at=None,
        )
        return discrepancy_id

    def _flag_receipt(self, receipt: CassetteReceipt, flag: str, kind: str, amount=None) -> None:
        if flag not in receipt.exception_flags:
            receipt.exception_flags.append(flag)
        existing = any(
            review.receipt_id == receipt.receipt_id
            and review.receipt_version == receipt.version
            and review.kind == kind
            for review in self.config.discrepancies.values()
        )
        if not existing:
            self._open_review(receipt.receipt_id, receipt.version, kind, amount)

    def _mark_stale_for_allocation(self, allocation_id: str, new_version: int) -> None:
        for receipt in self._current_receipts():
            if receipt.status == "VOID" or receipt.allocation_id != allocation_id:
                continue
            if receipt.allocation_version is None or receipt.allocation_version >= new_version:
                continue
            self._flag_receipt(receipt, "STALE_ALLOCATION", "ALLOCATION_EXCEPTION")

    def _mark_stale_for_confirmation(self, confirmation_id: str, new_version: int) -> None:
        for receipt in self._current_receipts():
            if receipt.status == "VOID" or receipt.confirmation_id != confirmation_id:
                continue
            if receipt.confirmation_version >= new_version:
                continue
            self._flag_receipt(receipt, "STALE_CONFIRMATION", "STALE_CONFIRMATION")

    def _mark_stale_for_request(self, request_id: str, new_version: int) -> None:
        for receipt in self._current_receipts():
            if receipt.status == "VOID" or not receipt.allocation_id:
                continue
            allocation = self.config.allocations.get(
                _allocation_key(receipt.allocation_id, receipt.allocation_version or 0)
            )
            if allocation is None:
                continue
            if allocation.request_id == request_id and allocation.request_version != new_version:
                self._flag_receipt(receipt, "STALE_ALLOCATION", "ALLOCATION_EXCEPTION")

    def _allocation_payload(self, allocation: AtmAllocation) -> dict:
        payload = _allocation_wire(allocation)
        current_allocation_version = self._max_version(
            self.config.allocations, "allocation_id", allocation.allocation_id
        )
        current_request_version = self._max_version(
            self.config.requests, "request_id", allocation.request_id
        )
        pinned = self.config.requests.get(
            _request_key(allocation.request_id, allocation.request_version)
        )
        payload["is_current"] = allocation.version == current_allocation_version
        payload["request_is_current"] = allocation.request_version == current_request_version
        payload["pinned_request_status"] = pinned.status if pinned is not None else None
        return payload

    def _require_current_receipt(self, receipt_id) -> CassetteReceipt:
        if not isinstance(receipt_id, str) or not receipt_id:
            raise _Refuse("invalid_receipt_id", "receipt_id must be a non-empty exact string.", "receipt_id")
        current_version = self._max_version(self.config.receipts, "receipt_id", receipt_id)
        if current_version is None:
            raise _Refuse(
                "receipt_not_found", f"No cassette receipt {receipt_id} has been recorded.", "receipt_id"
            )
        return self.config.receipts[_receipt_key(receipt_id, current_version)]

    @staticmethod
    def _page(limit, offset) -> tuple:
        if not _is_int(limit) or limit < 1 or limit > 100:
            raise _Refuse("invalid_limit", "limit must be an integer from 1 through 100.", "limit")
        if not _is_int(offset) or offset < 0:
            raise _Refuse("invalid_offset", "offset must be an integer of at least 0.", "offset")
        return limit, offset

    # -- reference reads ---------------------------------------------------
    @tool
    def list_atm_sites(self) -> dict:
        """List the shared ATM sites this console may request, receive and count cash for.

        Returns:
            An items array sorted by atm_site_id, each entry carrying atm_site_id and name. Use these
            IDs for drafts, allocation imports, confirmation destinations and cassette receipts.
        """
        items = [
            {"atm_site_id": site.atm_site_id, "name": site.name}
            for site in sorted(self.config.atm_sites.values(), key=lambda s: s.atm_site_id)
        ]
        return {"items": items}

    @tool
    def list_denominations(self) -> dict:
        """List the shared denomination codes and cent values used to value cassette counts.

        Returns:
            An items array sorted by denomination_code, each entry carrying denomination_code,
            value_cents and unit_type. Use these codes in cassette receipt lines.
        """
        items = [
            {
                "denomination_code": denomination.denomination_code,
                "value_cents": denomination.value_cents,
                "unit_type": denomination.unit_type,
            }
            for denomination in sorted(
                self.config.denominations.values(), key=lambda d: d.denomination_code
            )
        ]
        return {"items": items}

    # -- request authoring -------------------------------------------------
    @tool
    def save_replenishment_request_draft(
        self,
        request_id: str,
        action: Literal["NEW", "CORRECTION", "WITHDRAWAL"],
        atm_site_id: str,
        requested_amount_cents: int,
        currency: str,
        requested_delivery_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
    ) -> dict:
        """Create or replace an unsent replenishment request draft; nothing is sent to the bank.

        Args:
            request_id: Exact request business ID; must be fresh for NEW and already exported for
                CORRECTION or WITHDRAWAL.
            action: NEW, CORRECTION or WITHDRAWAL; decides what the next export appends.
            atm_site_id: Known ATM site ID from list_atm_sites; a WITHDRAWAL must repeat the current
                request version value.
            requested_amount_cents: Positive integer USD cents; a WITHDRAWAL must repeat the current value.
            currency: Must be USD.
            requested_delivery_date: Calendar date YYYY-MM-DD in America/Detroit within 2026-09-08
                through 2026-11-25 and not before the current local date; a WITHDRAWAL must repeat the
                current value and skips the date check.

        Returns:
            The saved draft with request_id, action, atm_site_id, requested_amount_cents, currency and
            requested_delivery_date. Refusals return an error envelope and leave state unchanged.
        """
        try:
            if not isinstance(request_id, str) or not request_id:
                raise _Refuse(
                    "invalid_request_id", "request_id must be a non-empty exact string.", "request_id"
                )
            if action not in ("NEW", "CORRECTION", "WITHDRAWAL"):
                raise _Refuse(
                    "invalid_action", "action must be NEW, CORRECTION or WITHDRAWAL.", "action"
                )
            if not isinstance(currency, str) or currency != "USD":
                raise _Refuse("invalid_currency", "currency must be USD.", "currency")
            if not _is_int(requested_amount_cents) or requested_amount_cents <= 0:
                raise _Refuse(
                    "invalid_amount",
                    "requested_amount_cents must be a positive integer number of USD cents.",
                    "requested_amount_cents",
                )
            delivery = _parse_calendar_date(requested_delivery_date, "requested_delivery_date")
            if not isinstance(atm_site_id, str) or atm_site_id not in self.config.atm_sites:
                raise _Refuse(
                    "unknown_atm_site",
                    f"atm_site_id must be a known ATM site; accepted values are "
                    f"{sorted(self.config.atm_sites)}.",
                    "atm_site_id",
                )

            current_version = self._max_version(self.config.requests, "request_id", request_id)
            if action == "NEW":
                if current_version is not None:
                    raise _Refuse(
                        "request_already_exists",
                        f"Request {request_id} has already been exported; use CORRECTION or WITHDRAWAL.",
                        "request_id",
                    )
                self._check_delivery_window(delivery)
            else:
                if current_version is None:
                    raise _Refuse(
                        "request_not_found",
                        f"No exported request exists for {request_id}; use action NEW.",
                        "request_id",
                    )
                current = self.config.requests[_request_key(request_id, current_version)]
                if current.status == "WITHDRAWN":
                    raise _Refuse(
                        "request_withdrawn",
                        f"Request {request_id} version {current_version} is WITHDRAWN and terminal; "
                        "open a new request_id.",
                        "request_id",
                    )
                if action == "WITHDRAWAL":
                    if (
                        atm_site_id != current.atm_site_id
                        or requested_amount_cents != current.requested_amount_cents
                        or currency != current.currency
                        or requested_delivery_date != current.requested_delivery_date
                    ):
                        raise _Refuse(
                            "withdrawal_mismatch",
                            "A WITHDRAWAL draft must repeat the current request version exactly: "
                            f"atm_site_id {current.atm_site_id}, requested_amount_cents "
                            f"{current.requested_amount_cents}, currency {current.currency}, "
                            f"requested_delivery_date {current.requested_delivery_date}.",
                            "request_id",
                        )
                else:
                    self._check_delivery_window(delivery)

            draft = ReplenishmentRequestDraft(
                request_id=request_id,
                action=action,
                atm_site_id=atm_site_id,
                requested_amount_cents=requested_amount_cents,
                currency=currency,
                requested_delivery_date=requested_delivery_date,
            )
            self.config.request_drafts[request_id] = draft
            return {
                "request_id": draft.request_id,
                "action": draft.action,
                "atm_site_id": draft.atm_site_id,
                "requested_amount_cents": draft.requested_amount_cents,
                "currency": draft.currency,
                "requested_delivery_date": draft.requested_delivery_date,
            }
        except _Refuse as exc:
            return _error(exc.code, exc.message, exc.field)

    @tool
    def discard_replenishment_request_draft(self, request_id: str) -> dict:
        """Delete an unsent request draft without touching any exported request version.

        Args:
            request_id: Exact request business ID whose unsent draft should be removed.

        Returns:
            request_id and discarded true. Exported requests, allocations, confirmations and receipts
            are unchanged; a missing draft is refused with an error envelope and no write.
        """
        try:
            if not isinstance(request_id, str) or request_id not in self.config.request_drafts:
                raise _Refuse(
                    "draft_not_found",
                    f"No unsent draft exists for request_id {request_id!r}.",
                    "request_id",
                )
            del self.config.request_drafts[request_id]
            return {"request_id": request_id, "discarded": True}
        except _Refuse as exc:
            return _error(exc.code, exc.message, exc.field)

    @tool
    def export_replenishment_request(self, request_id: str) -> dict:
        """Append the next ReplenishmentRequest version from the saved draft and send it to SaginawCommerce.

        Args:
            request_id: Exact request business ID whose saved draft becomes the next wire version.

        Returns:
            The exported request with request_id, version, predecessor_version, atm_site_id,
            requested_amount_cents, currency, requested_delivery_date and status. The draft is consumed;
            refusals return an error envelope and write nothing.
        """
        try:
            if not isinstance(request_id, str) or not request_id:
                raise _Refuse(
                    "invalid_request_id", "request_id must be a non-empty exact string.", "request_id"
                )
            draft = self.config.request_drafts.get(request_id)
            if draft is None:
                raise _Refuse(
                    "draft_not_found",
                    f"No unsent draft exists for request_id {request_id}; save one before exporting.",
                    "request_id",
                )
            current_version = self._max_version(self.config.requests, "request_id", request_id)

            if draft.action == "NEW":
                if current_version is not None:
                    raise _Refuse(
                        "request_already_exists",
                        f"Request {request_id} has already been exported; use CORRECTION or WITHDRAWAL.",
                        "request_id",
                    )
                self._check_delivery_window(
                    _parse_calendar_date(draft.requested_delivery_date, "requested_delivery_date")
                )
                version = 1
                predecessor = None
                status = "SUBMITTED"
                values = {
                    "atm_site_id": draft.atm_site_id,
                    "requested_amount_cents": draft.requested_amount_cents,
                    "currency": draft.currency,
                    "requested_delivery_date": draft.requested_delivery_date,
                }
            else:
                if current_version is None:
                    raise _Refuse(
                        "request_not_found",
                        f"No exported request exists for {request_id}; save a NEW draft first.",
                        "request_id",
                    )
                current = self.config.requests[_request_key(request_id, current_version)]
                if current.status == "WITHDRAWN":
                    raise _Refuse(
                        "request_withdrawn",
                        f"Request {request_id} version {current_version} is WITHDRAWN and terminal; "
                        "open a new request_id.",
                        "request_id",
                    )
                version = current_version + 1
                predecessor = current_version
                if draft.action == "CORRECTION":
                    if draft.atm_site_id not in self.config.atm_sites:
                        raise _Refuse(
                            "unknown_atm_site",
                            f"atm_site_id must be a known ATM site; accepted values are "
                            f"{sorted(self.config.atm_sites)}.",
                            "atm_site_id",
                        )
                    self._check_delivery_window(
                        _parse_calendar_date(
                            draft.requested_delivery_date, "requested_delivery_date"
                        )
                    )
                    status = "SUBMITTED"
                    values = {
                        "atm_site_id": draft.atm_site_id,
                        "requested_amount_cents": draft.requested_amount_cents,
                        "currency": draft.currency,
                        "requested_delivery_date": draft.requested_delivery_date,
                    }
                else:
                    if (
                        draft.atm_site_id != current.atm_site_id
                        or draft.requested_amount_cents != current.requested_amount_cents
                        or draft.currency != current.currency
                        or draft.requested_delivery_date != current.requested_delivery_date
                    ):
                        raise _Refuse(
                            "stale_draft",
                            "The WITHDRAWAL draft no longer matches the current request version; save "
                            "the draft again repeating the current values.",
                            "request_id",
                        )
                    status = "WITHDRAWN"
                    values = {
                        "atm_site_id": current.atm_site_id,
                        "requested_amount_cents": current.requested_amount_cents,
                        "currency": current.currency,
                        "requested_delivery_date": current.requested_delivery_date,
                    }

            exported = ReplenishmentRequest(
                request_id=request_id,
                version=version,
                predecessor_version=predecessor,
                atm_site_id=values["atm_site_id"],
                requested_amount_cents=values["requested_amount_cents"],
                currency=values["currency"],
                requested_delivery_date=values["requested_delivery_date"],
                status=status,
            )
            self.config.requests[_request_key(request_id, version)] = exported
            del self.config.request_drafts[request_id]
            self._mark_stale_for_request(request_id, version)
            return _request_wire(exported)
        except _Refuse as exc:
            return _error(exc.code, exc.message, exc.field)

    # -- receiving bank allocations ---------------------------------------
    @tool
    def import_atm_allocation(
        self,
        allocation_id: str,
        version: int,
        predecessor_version: Optional[int],
        request_id: str,
        request_version: int,
        atm_site_id: str,
        approved_amount_cents: int,
        currency: str,
        expected_delivery_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        status: Literal["APPROVED", "PARTIAL", "DENIED"],
    ) -> dict:
        """Receive one SaginawCommerce ATM allocation version for a known exported request version.

        Args:
            allocation_id: Exact allocation business ID.
            version: Integer version starting at 1.
            predecessor_version: Null for version 1, otherwise the replaced lower version.
            request_id: Request business ID already exported by this console.
            request_version: Exact exported request version answered; pinned, never inferred.
            atm_site_id: Must equal the pinned request version's site.
            approved_amount_cents: Integer USD cents approved, at least 0.
            currency: Must be USD.
            expected_delivery_date: Calendar date YYYY-MM-DD in America/Detroit.
            status: APPROVED, PARTIAL or DENIED.

        Returns:
            The stored allocation with all ten wire fields plus is_current, request_is_current and
            pinned_request_status. Duplicates and same-version collisions are refused with no write.
        """
        try:
            if not isinstance(allocation_id, str) or not allocation_id:
                raise _Refuse(
                    "invalid_allocation_id", "allocation_id must be a non-empty exact string.",
                    "allocation_id",
                )
            if not _is_int(version) or version < 1:
                raise _Refuse("invalid_version", "version must be an integer of at least 1.", "version")
            if version == 1:
                if predecessor_version is not None:
                    raise _Refuse(
                        "invalid_predecessor_version",
                        "version 1 must have predecessor_version null.",
                        "predecessor_version",
                    )
            else:
                if (
                    not _is_int(predecessor_version)
                    or predecessor_version < 1
                    or predecessor_version >= version
                ):
                    raise _Refuse(
                        "invalid_predecessor_version",
                        f"predecessor_version must be an integer lower than version {version}.",
                        "predecessor_version",
                    )
            if not isinstance(request_id, str) or not request_id:
                raise _Refuse(
                    "invalid_request_id", "request_id must be a non-empty exact string.", "request_id"
                )
            if not _is_int(request_version) or request_version < 1:
                raise _Refuse(
                    "invalid_request_version",
                    "request_version must be an integer of at least 1.",
                    "request_version",
                )
            pinned = self.config.requests.get(_request_key(request_id, request_version))
            if pinned is None:
                raise _Refuse(
                    "unknown_request_version",
                    f"Request {request_id} version {request_version} has not been exported by this console.",
                    "request_version",
                )
            if not isinstance(atm_site_id, str) or atm_site_id != pinned.atm_site_id:
                raise _Refuse(
                    "atm_site_mismatch",
                    f"atm_site_id must equal the pinned request version site {pinned.atm_site_id}.",
                    "atm_site_id",
                )
            if not _is_int(approved_amount_cents) or approved_amount_cents < 0:
                raise _Refuse(
                    "invalid_approved_amount",
                    "approved_amount_cents must be an integer of at least 0.",
                    "approved_amount_cents",
                )
            if not isinstance(currency, str) or currency != "USD":
                raise _Refuse("invalid_currency", "currency must be USD.", "currency")
            _parse_calendar_date(expected_delivery_date, "expected_delivery_date")
            if status not in ("APPROVED", "PARTIAL", "DENIED"):
                raise _Refuse(
                    "invalid_status", "status must be APPROVED, PARTIAL or DENIED.", "status"
                )
            key = _allocation_key(allocation_id, version)
            if key in self.config.allocations:
                raise _Refuse(
                    "duplicate_allocation",
                    f"Allocation {allocation_id} version {version} has already been received; imports are "
                    "append-only, so send a later version instead.",
                    "version",
                )

            previous_current = self._max_version(
                self.config.allocations, "allocation_id", allocation_id
            )
            record = AtmAllocation(
                allocation_id=allocation_id,
                version=version,
                predecessor_version=predecessor_version,
                request_id=request_id,
                request_version=request_version,
                atm_site_id=atm_site_id,
                approved_amount_cents=approved_amount_cents,
                currency=currency,
                expected_delivery_date=expected_delivery_date,
                status=status,
            )
            self.config.allocations[key] = record
            if previous_current is None or version > previous_current:
                self._mark_stale_for_allocation(allocation_id, version)
            return self._allocation_payload(record)
        except _Refuse as exc:
            return _error(exc.code, exc.message, exc.field)

    # -- receiving carrier confirmations ----------------------------------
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
        destination_type: str,
        destination_id: str,
        delivered_amount_cents: int,
        currency: str,
        seal_number: str,
        delivered_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        discrepancy_amount_cents: int,
        status: Literal["DELIVERED", "CORRECTED", "VOID"],
    ) -> dict:
        """Receive one SentinelArmored delivery confirmation version for an ATM site.

        Args:
            confirmation_id: Exact confirmation business ID.
            version: Integer version starting at 1.
            predecessor_version: Null for version 1, otherwise the replaced lower version.
            dispatch_id: Exact carrier dispatch ID.
            dispatch_version: Pinned dispatch version recorded from the wire.
            order_id: Exact cash order ID.
            order_version: Pinned cash order version recorded from the wire.
            destination_type: Must be ATM; a BRANCH confirmation is out of scope and refused.
            destination_id: Known ATM site ID from list_atm_sites.
            delivered_amount_cents: Integer USD cents delivered, at least 0.
            currency: Must be USD.
            seal_number: Exact carrier seal string.
            delivered_at: Timezone-aware ISO 8601 instant not later than the console current_time.
            discrepancy_amount_cents: Signed integer carrier count variance.
            status: DELIVERED, CORRECTED or VOID; version 1 must be DELIVERED, later versions CORRECTED
                or VOID, and a VOID current version is terminal.

        Returns:
            The stored confirmation with all fifteen wire fields plus is_current. Duplicates,
            same-version collisions and future delivery instants are refused with no write.
        """
        try:
            if not isinstance(confirmation_id, str) or not confirmation_id:
                raise _Refuse(
                    "invalid_confirmation_id", "confirmation_id must be a non-empty exact string.",
                    "confirmation_id",
                )
            if not _is_int(version) or version < 1:
                raise _Refuse("invalid_version", "version must be an integer of at least 1.", "version")
            if version == 1:
                if predecessor_version is not None:
                    raise _Refuse(
                        "invalid_predecessor_version",
                        "version 1 must have predecessor_version null.",
                        "predecessor_version",
                    )
                if status != "DELIVERED":
                    raise _Refuse(
                        "invalid_status", "Version 1 must have status DELIVERED.", "status"
                    )
            else:
                if (
                    not _is_int(predecessor_version)
                    or predecessor_version < 1
                    or predecessor_version >= version
                ):
                    raise _Refuse(
                        "invalid_predecessor_version",
                        f"predecessor_version must be an integer lower than version {version}.",
                        "predecessor_version",
                    )
                if status not in ("CORRECTED", "VOID"):
                    raise _Refuse(
                        "invalid_status",
                        f"A version after the first must have status CORRECTED or VOID; got {status!r}.",
                        "status",
                    )
            for field_name, value in (
                ("dispatch_id", dispatch_id),
                ("order_id", order_id),
                ("seal_number", seal_number),
            ):
                if not isinstance(value, str) or not value:
                    raise _Refuse(
                        f"invalid_{field_name}", f"{field_name} must be a non-empty exact string.",
                        field_name,
                    )
            for field_name, value in (
                ("dispatch_version", dispatch_version),
                ("order_version", order_version),
            ):
                if not _is_int(value) or value < 1:
                    raise _Refuse(
                        f"invalid_{field_name}", f"{field_name} must be an integer of at least 1.",
                        field_name,
                    )
            if destination_type != "ATM":
                raise _Refuse(
                    "out_of_scope_destination",
                    f"destination_type must be ATM; {destination_type!r} is outside MeridianATM's scope.",
                    "destination_type",
                )
            if not isinstance(destination_id, str) or destination_id not in self.config.atm_sites:
                raise _Refuse(
                    "unknown_atm_site",
                    f"destination_id must be a known ATM site; accepted values are "
                    f"{sorted(self.config.atm_sites)}.",
                    "destination_id",
                )
            if not _is_int(delivered_amount_cents) or delivered_amount_cents < 0:
                raise _Refuse(
                    "invalid_delivered_amount",
                    "delivered_amount_cents must be an integer of at least 0.",
                    "delivered_amount_cents",
                )
            if not isinstance(currency, str) or currency != "USD":
                raise _Refuse("invalid_currency", "currency must be USD.", "currency")
            if not _is_int(discrepancy_amount_cents):
                raise _Refuse(
                    "invalid_discrepancy",
                    "discrepancy_amount_cents must be a signed integer number of USD cents.",
                    "discrepancy_amount_cents",
                )
            delivered_instant = _parse_instant_arg(delivered_at, "delivered_at")
            if delivered_instant > self._now():
                raise _Refuse(
                    "future_event",
                    f"delivered_at must not be later than the console current_time "
                    f"{self.config.current_time}.",
                    "delivered_at",
                )

            key = _confirmation_key(confirmation_id, version)
            if key in self.config.confirmations:
                raise _Refuse(
                    "duplicate_confirmation",
                    f"Confirmation {confirmation_id} version {version} has already been received; imports "
                    "are append-only, so send a later version instead.",
                    "version",
                )
            previous_current = self._max_version(
                self.config.confirmations, "confirmation_id", confirmation_id
            )
            if previous_current is not None and version > previous_current:
                previous = self.config.confirmations[
                    _confirmation_key(confirmation_id, previous_current)
                ]
                if previous.status == "VOID":
                    raise _Refuse(
                        "confirmation_void",
                        f"Confirmation {confirmation_id} version {previous_current} is VOID and terminal; "
                        "no later version can be received for this confirmation_id.",
                        "version",
                    )

            record = DeliveryConfirmation(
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
                currency=currency,
                seal_number=seal_number,
                delivered_at=delivered_at,
                discrepancy_amount_cents=discrepancy_amount_cents,
                status=status,
            )
            self.config.confirmations[key] = record
            if previous_current is None or version > previous_current:
                self._mark_stale_for_confirmation(confirmation_id, version)
            payload = _confirmation_wire(record)
            payload["is_current"] = version == self._max_version(
                self.config.confirmations, "confirmation_id", confirmation_id
            )
            return payload
        except _Refuse as exc:
            return _error(exc.code, exc.message, exc.field)

    # -- local cassette receipts ------------------------------------------
    @tool
    def record_cassette_receipt(
        self,
        confirmation_id: str,
        confirmation_version: int,
        lines: List[dict],
        seal_number_observed: str,
        counted_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        allocation_id: Optional[str] = None,
        allocation_version: Optional[int] = None,
    ) -> dict:
        """Record a local ATM cassette count against the current carrier confirmation version.

        Args:
            confirmation_id: Delivery confirmation ID from list_delivery_confirmations.
            confirmation_version: Exact current, non-VOID confirmation version to cite.
            lines: Non-empty ordered array of objects with denomination_code from list_denominations and
                integer quantity of at least 0; order and values are preserved.
            seal_number_observed: Exact seal string observed during the count; a mismatch is flagged,
                never dropped.
            counted_at: Timezone-aware ISO 8601 instant at or after the confirmation delivered_at and
                not later than the console current_time.
            allocation_id: Optional allocation ID; supply together with allocation_version or omit both.
            allocation_version: Optional allocation version; supply together with allocation_id.

        Returns:
            The new RECORDED receipt version with a local receipt_id, every snapshot, computed amounts,
            exception_flags and a discrepancy_ids array of opened reviews.
        """
        try:
            confirmation = self._require_current_confirmation(confirmation_id, confirmation_version)
            allocation = self._resolve_allocation(allocation_id, allocation_version)
            existing = self._receipt_citing(confirmation.confirmation_id, confirmation.version)
            if existing is not None:
                raise _Refuse(
                    "confirmation_already_received",
                    f"Receipt {existing.receipt_id} version {existing.version} already covers confirmation "
                    f"{confirmation.confirmation_id} version {confirmation.version}; use "
                    "correct_cassette_receipt or void it first.",
                    "confirmation_id",
                )
            payload, reviews = self._prepare_receipt(
                confirmation, allocation, lines, seal_number_observed, counted_at
            )
            receipt_id = self._next_receipt_id()
            receipt = CassetteReceipt(
                receipt_id=receipt_id,
                version=1,
                predecessor_version=None,
                status="RECORDED",
                reason=None,
                **payload,
            )
            self.config.receipts[_receipt_key(receipt_id, 1)] = receipt
            discrepancy_ids = [
                self._open_review(receipt.receipt_id, receipt.version, kind, amount)
                for kind, amount in reviews
            ]
            response = _receipt_wire(receipt)
            response["discrepancy_ids"] = discrepancy_ids
            return response
        except _Refuse as exc:
            return _error(exc.code, exc.message, exc.field)

    @tool
    def correct_cassette_receipt(
        self,
        receipt_id: str,
        confirmation_id: str,
        confirmation_version: int,
        lines: List[dict],
        seal_number_observed: str,
        counted_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        reason: str,
        allocation_id: Optional[str] = None,
        allocation_version: Optional[int] = None,
    ) -> dict:
        """Append a corrected receipt version against the current carrier confirmation, recomputing counts.

        Args:
            receipt_id: Exact receipt business ID from record_cassette_receipt or list_cassette_receipts.
            confirmation_id: Must equal the current receipt confirmation_id; a different confirmation
                requires voiding and recording a new receipt.
            confirmation_version: Exact current, non-VOID confirmation version to cite.
            lines: Non-empty ordered array of objects with denomination_code and integer quantity of at
                least 0.
            seal_number_observed: Exact seal string observed during the corrected count.
            counted_at: Timezone-aware instant at or after the cited confirmation delivered_at and not
                later than the console current_time.
            reason: Non-empty explanation for the corrected version.
            allocation_id: Optional allocation ID; supply together with allocation_version or omit both.
            allocation_version: Optional allocation version; supply together with allocation_id.

        Returns:
            The new CORRECTED receipt version with predecessor_version, every snapshot, recomputed
            amounts, exception_flags and a discrepancy_ids array of newly opened reviews.
        """
        try:
            current = self._require_current_receipt(receipt_id)
            if current.status == "VOID":
                raise _Refuse(
                    "receipt_void",
                    f"Receipt {receipt_id} version {current.version} is VOID and terminal; corrections are "
                    "not accepted.",
                    "receipt_id",
                )
            if not isinstance(reason, str) or not reason.strip():
                raise _Refuse(
                    "invalid_reason",
                    "reason must be a non-empty explanation for the corrected receipt version.",
                    "reason",
                )
            if not isinstance(confirmation_id, str) or confirmation_id != current.confirmation_id:
                raise _Refuse(
                    "confirmation_identity_change",
                    f"Receipt {receipt_id} cites confirmation {current.confirmation_id}; void this receipt "
                    "and record a new one for a different confirmation.",
                    "confirmation_id",
                )
            confirmation = self._require_current_confirmation(confirmation_id, confirmation_version)
            allocation = self._resolve_allocation(allocation_id, allocation_version)
            other = self._receipt_citing(
                confirmation.confirmation_id,
                confirmation.version,
                exclude_receipt_id=receipt_id,
            )
            if other is not None:
                raise _Refuse(
                    "confirmation_already_received",
                    f"Receipt {other.receipt_id} version {other.version} already covers confirmation "
                    f"{confirmation.confirmation_id} version {confirmation.version}.",
                    "confirmation_id",
                )
            payload, reviews = self._prepare_receipt(
                confirmation, allocation, lines, seal_number_observed, counted_at
            )
            version = current.version + 1
            receipt = CassetteReceipt(
                receipt_id=receipt_id,
                version=version,
                predecessor_version=current.version,
                status="CORRECTED",
                reason=reason,
                **payload,
            )
            self.config.receipts[_receipt_key(receipt_id, version)] = receipt
            discrepancy_ids = [
                self._open_review(receipt.receipt_id, receipt.version, kind, amount)
                for kind, amount in reviews
            ]
            response = _receipt_wire(receipt)
            response["discrepancy_ids"] = discrepancy_ids
            return response
        except _Refuse as exc:
            return _error(exc.code, exc.message, exc.field)

    @tool
    def void_cassette_receipt(self, receipt_id: str, reason: str) -> dict:
        """Append a terminal VOID receipt version that preserves every prior version and review.

        Args:
            receipt_id: Exact receipt business ID whose current version should be voided.
            reason: Non-empty terminal void reason.

        Returns:
            The new VOID version copying every field of the prior version plus predecessor_version and
            reason. Existing reviews stay readable; no new reviews are opened.
        """
        try:
            current = self._require_current_receipt(receipt_id)
            if current.status == "VOID":
                raise _Refuse(
                    "receipt_void",
                    f"Receipt {receipt_id} version {current.version} is already VOID and terminal.",
                    "receipt_id",
                )
            if not isinstance(reason, str) or not reason.strip():
                raise _Refuse(
                    "invalid_reason", "reason must be a non-empty terminal void reason.", "reason"
                )
            data = current.model_dump()
            data["lines"] = [dict(line) for line in data["lines"]]
            data["exception_flags"] = list(data["exception_flags"])
            data.update(
                {
                    "version": current.version + 1,
                    "predecessor_version": current.version,
                    "status": "VOID",
                    "reason": reason,
                }
            )
            voided = CassetteReceipt(**data)
            self.config.receipts[_receipt_key(receipt_id, voided.version)] = voided
            return _receipt_wire(voided)
        except _Refuse as exc:
            return _error(exc.code, exc.message, exc.field)

    @tool
    def resolve_cassette_discrepancy(self, discrepancy_id: str, resolution_note: str) -> dict:
        """Close an open local discrepancy review with a recorded resolution note.

        Args:
            discrepancy_id: Exact review ID from a receipt response or list_cassette_discrepancies.
            resolution_note: Non-empty note explaining how the discrepancy was resolved.

        Returns:
            The resolved review with status RESOLVED, the exact resolution_note and resolved_at set to
            the console current_time. The receipt and all peer records are unchanged.
        """
        try:
            if not isinstance(discrepancy_id, str) or discrepancy_id not in self.config.discrepancies:
                raise _Refuse(
                    "discrepancy_not_found",
                    f"No discrepancy review {discrepancy_id!r} exists.",
                    "discrepancy_id",
                )
            review = self.config.discrepancies[discrepancy_id]
            if review.status != "OPEN":
                raise _Refuse(
                    "discrepancy_resolved",
                    f"Discrepancy review {discrepancy_id} is already RESOLVED.",
                    "discrepancy_id",
                )
            if not isinstance(resolution_note, str) or not resolution_note.strip():
                raise _Refuse(
                    "invalid_resolution_note",
                    "resolution_note must be a non-empty explanation.",
                    "resolution_note",
                )
            review.status = "RESOLVED"
            review.resolution_note = resolution_note
            review.resolved_at = self.config.current_time
            return _discrepancy_wire(review)
        except _Refuse as exc:
            return _error(exc.code, exc.message, exc.field)

    # -- reads -------------------------------------------------------------
    @tool
    def list_replenishment_requests(
        self,
        request_id: Optional[str] = None,
        atm_site_id: Optional[str] = None,
        status: Optional[Literal["SUBMITTED", "WITHDRAWN"]] = None,
        current_only: bool = False,
        include_drafts: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List unsent drafts and every exported replenishment request version with currentness.

        Args:
            request_id: Optional exact request business ID filter.
            atm_site_id: Optional exact ATM site ID filter.
            status: Optional exported status filter, SUBMITTED or WITHDRAWN; supplied values omit drafts.
            current_only: When true keep only the highest version per request_id.
            include_drafts: When true include unsent drafts (default true).
            limit: Page size, 1 through 100 (default 50).
            offset: Number of matching items to skip (default 0).

        Returns:
            items (REQUEST records with all eight wire fields plus is_current, then DRAFT records when
            included), total, limit and offset. Use version, status and is_current to pick the next action.
        """
        try:
            limit, offset = self._page(limit, offset)
            if status is not None and status not in ("SUBMITTED", "WITHDRAWN"):
                raise _Refuse(
                    "invalid_status", "status must be SUBMITTED or WITHDRAWN.", "status"
                )
            items: List[dict] = []
            for request in sorted(
                self.config.requests.values(), key=lambda r: (r.request_id, r.version)
            ):
                if request_id is not None and request.request_id != request_id:
                    continue
                if atm_site_id is not None and request.atm_site_id != atm_site_id:
                    continue
                if status is not None and request.status != status:
                    continue
                is_current = request.version == self._max_version(
                    self.config.requests, "request_id", request.request_id
                )
                if current_only and not is_current:
                    continue
                item = {"record_type": "REQUEST"}
                item.update(_request_wire(request))
                item["is_current"] = is_current
                items.append(item)
            if include_drafts and status is None:
                for draft in sorted(
                    self.config.request_drafts.values(), key=lambda d: d.request_id
                ):
                    if request_id is not None and draft.request_id != request_id:
                        continue
                    if atm_site_id is not None and draft.atm_site_id != atm_site_id:
                        continue
                    items.append(
                        {
                            "record_type": "DRAFT",
                            "request_id": draft.request_id,
                            "action": draft.action,
                            "atm_site_id": draft.atm_site_id,
                            "requested_amount_cents": draft.requested_amount_cents,
                            "currency": draft.currency,
                            "requested_delivery_date": draft.requested_delivery_date,
                        }
                    )
            total = len(items)
            return {
                "items": items[offset : offset + limit],
                "total": total,
                "limit": limit,
                "offset": offset,
            }
        except _Refuse as exc:
            return _error(exc.code, exc.message, exc.field)

    @tool
    def list_atm_allocations(
        self,
        allocation_id: Optional[str] = None,
        version: Optional[int] = None,
        request_id: Optional[str] = None,
        atm_site_id: Optional[str] = None,
        status: Optional[Literal["APPROVED", "PARTIAL", "DENIED"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List every imported bank allocation version with its wire fields and currentness.

        Args:
            allocation_id: Optional exact allocation business ID filter.
            version: Optional exact allocation version filter.
            request_id: Optional exact request business ID filter.
            atm_site_id: Optional exact ATM site ID filter.
            status: Optional status filter, APPROVED, PARTIAL or DENIED.
            current_only: When true keep only the highest version per allocation_id.
            limit: Page size, 1 through 100 (default 50).
            offset: Number of matching items to skip (default 0).

        Returns:
            items with all ten wire fields plus is_current, request_is_current and pinned_request_status;
            plus total, limit and offset. Cite allocation_id and version when recording a receipt.
        """
        try:
            limit, offset = self._page(limit, offset)
            if status is not None and status not in ("APPROVED", "PARTIAL", "DENIED"):
                raise _Refuse(
                    "invalid_status", "status must be APPROVED, PARTIAL or DENIED.", "status"
                )
            items: List[dict] = []
            for allocation in sorted(
                self.config.allocations.values(), key=lambda a: (a.allocation_id, a.version)
            ):
                if allocation_id is not None and allocation.allocation_id != allocation_id:
                    continue
                if version is not None and allocation.version != version:
                    continue
                if request_id is not None and allocation.request_id != request_id:
                    continue
                if atm_site_id is not None and allocation.atm_site_id != atm_site_id:
                    continue
                if status is not None and allocation.status != status:
                    continue
                payload = self._allocation_payload(allocation)
                if current_only and not payload["is_current"]:
                    continue
                items.append(payload)
            total = len(items)
            return {
                "items": items[offset : offset + limit],
                "total": total,
                "limit": limit,
                "offset": offset,
            }
        except _Refuse as exc:
            return _error(exc.code, exc.message, exc.field)

    @tool
    def list_delivery_confirmations(
        self,
        confirmation_id: Optional[str] = None,
        version: Optional[int] = None,
        dispatch_id: Optional[str] = None,
        order_id: Optional[str] = None,
        destination_id: Optional[str] = None,
        status: Optional[Literal["DELIVERED", "CORRECTED", "VOID"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List every imported carrier delivery confirmation version with all wire fields.

        Args:
            confirmation_id: Optional exact confirmation business ID filter.
            version: Optional exact confirmation version filter.
            dispatch_id: Optional exact carrier dispatch ID filter.
            order_id: Optional exact cash order ID filter.
            destination_id: Optional exact ATM destination ID filter.
            status: Optional status filter, DELIVERED, CORRECTED or VOID.
            current_only: When true keep only the highest version per confirmation_id.
            limit: Page size, 1 through 100 (default 50).
            offset: Number of matching items to skip (default 0).

        Returns:
            items with all fifteen wire fields plus is_current, then total, limit and offset. Only a
            current non-VOID version can back a new cassette receipt.
        """
        try:
            limit, offset = self._page(limit, offset)
            if status is not None and status not in ("DELIVERED", "CORRECTED", "VOID"):
                raise _Refuse(
                    "invalid_status", "status must be DELIVERED, CORRECTED or VOID.", "status"
                )
            items: List[dict] = []
            for confirmation in sorted(
                self.config.confirmations.values(), key=lambda c: (c.confirmation_id, c.version)
            ):
                if confirmation_id is not None and confirmation.confirmation_id != confirmation_id:
                    continue
                if version is not None and confirmation.version != version:
                    continue
                if dispatch_id is not None and confirmation.dispatch_id != dispatch_id:
                    continue
                if order_id is not None and confirmation.order_id != order_id:
                    continue
                if destination_id is not None and confirmation.destination_id != destination_id:
                    continue
                if status is not None and confirmation.status != status:
                    continue
                is_current = confirmation.version == self._max_version(
                    self.config.confirmations, "confirmation_id", confirmation.confirmation_id
                )
                if current_only and not is_current:
                    continue
                payload = _confirmation_wire(confirmation)
                payload["is_current"] = is_current
                items.append(payload)
            total = len(items)
            return {
                "items": items[offset : offset + limit],
                "total": total,
                "limit": limit,
                "offset": offset,
            }
        except _Refuse as exc:
            return _error(exc.code, exc.message, exc.field)

    @tool
    def list_cassette_receipts(
        self,
        receipt_id: Optional[str] = None,
        version: Optional[int] = None,
        confirmation_id: Optional[str] = None,
        confirmation_version: Optional[int] = None,
        atm_site_id: Optional[str] = None,
        status: Optional[Literal["RECORDED", "CORRECTED", "VOID"]] = None,
        exception_flag: Optional[
            Literal[
                "NO_ALLOCATION",
                "ALLOCATION_DENIED",
                "STALE_ALLOCATION",
                "ALLOCATION_SITE_MISMATCH",
                "ALLOCATION_VARIANCE",
                "CARRIER_DISCREPANCY",
                "SEAL_MISMATCH",
                "STALE_CONFIRMATION",
            ]
        ] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List every local cassette receipt version with snapshots, computed amounts and flags.

        Args:
            receipt_id: Optional exact receipt business ID filter.
            version: Optional exact receipt version filter.
            confirmation_id: Optional exact cited confirmation ID filter.
            confirmation_version: Optional exact cited confirmation version filter.
            atm_site_id: Optional exact ATM site ID filter.
            status: Optional status filter, RECORDED, CORRECTED or VOID.
            exception_flag: Optional flag filter from the declared exception flag set.
            current_only: When true keep only the highest version per receipt_id.
            limit: Page size, 1 through 100 (default 50).
            offset: Number of matching items to skip (default 0).

        Returns:
            items with every receipt field (lines, calculated cents, exception_flags, reason) plus
            is_current, then total, limit and offset.
        """
        try:
            limit, offset = self._page(limit, offset)
            if status is not None and status not in ("RECORDED", "CORRECTED", "VOID"):
                raise _Refuse(
                    "invalid_status", "status must be RECORDED, CORRECTED or VOID.", "status"
                )
            if exception_flag is not None and exception_flag not in (
                "NO_ALLOCATION",
                "ALLOCATION_DENIED",
                "STALE_ALLOCATION",
                "ALLOCATION_SITE_MISMATCH",
                "ALLOCATION_VARIANCE",
                "CARRIER_DISCREPANCY",
                "SEAL_MISMATCH",
                "STALE_CONFIRMATION",
            ):
                raise _Refuse(
                    "invalid_exception_flag",
                    "exception_flag must be one of the declared exception flags.",
                    "exception_flag",
                )
            items: List[dict] = []
            for receipt in sorted(
                self.config.receipts.values(), key=lambda r: (r.receipt_id, r.version)
            ):
                if receipt_id is not None and receipt.receipt_id != receipt_id:
                    continue
                if version is not None and receipt.version != version:
                    continue
                if confirmation_id is not None and receipt.confirmation_id != confirmation_id:
                    continue
                if (
                    confirmation_version is not None
                    and receipt.confirmation_version != confirmation_version
                ):
                    continue
                if atm_site_id is not None and receipt.atm_site_id != atm_site_id:
                    continue
                if status is not None and receipt.status != status:
                    continue
                if exception_flag is not None and exception_flag not in receipt.exception_flags:
                    continue
                is_current = receipt.version == self._max_version(
                    self.config.receipts, "receipt_id", receipt.receipt_id
                )
                if current_only and not is_current:
                    continue
                payload = _receipt_wire(receipt)
                payload["is_current"] = is_current
                items.append(payload)
            total = len(items)
            return {
                "items": items[offset : offset + limit],
                "total": total,
                "limit": limit,
                "offset": offset,
            }
        except _Refuse as exc:
            return _error(exc.code, exc.message, exc.field)

    @tool
    def list_cassette_discrepancies(
        self,
        receipt_id: Optional[str] = None,
        receipt_version: Optional[int] = None,
        status: Optional[Literal["OPEN", "RESOLVED"]] = None,
        kind: Optional[
            Literal[
                "COUNT_VARIANCE",
                "CARRIER_VARIANCE",
                "SEAL_MISMATCH",
                "ALLOCATION_EXCEPTION",
                "STALE_CONFIRMATION",
            ]
        ] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List local discrepancy reviews for receipt versions, open and resolved.

        Args:
            receipt_id: Optional exact receipt business ID filter.
            receipt_version: Optional exact receipt version filter.
            status: Optional status filter, OPEN or RESOLVED.
            kind: Optional kind filter from COUNT_VARIANCE, CARRIER_VARIANCE, SEAL_MISMATCH,
                ALLOCATION_EXCEPTION or STALE_CONFIRMATION.
            limit: Page size, 1 through 100 (default 50).
            offset: Number of matching items to skip (default 0).

        Returns:
            items with discrepancy_id, receipt_id, receipt_version, kind, amount_cents, status,
            resolution_note and resolved_at, then total, limit and offset.
        """
        try:
            limit, offset = self._page(limit, offset)
            if status is not None and status not in ("OPEN", "RESOLVED"):
                raise _Refuse("invalid_status", "status must be OPEN or RESOLVED.", "status")
            if kind is not None and kind not in (
                "COUNT_VARIANCE",
                "CARRIER_VARIANCE",
                "SEAL_MISMATCH",
                "ALLOCATION_EXCEPTION",
                "STALE_CONFIRMATION",
            ):
                raise _Refuse("invalid_kind", "kind must be a declared review kind.", "kind")
            items: List[dict] = []
            for review in sorted(
                self.config.discrepancies.values(), key=lambda d: d.discrepancy_id
            ):
                if receipt_id is not None and review.receipt_id != receipt_id:
                    continue
                if receipt_version is not None and review.receipt_version != receipt_version:
                    continue
                if status is not None and review.status != status:
                    continue
                if kind is not None and review.kind != kind:
                    continue
                items.append(_discrepancy_wire(review))
            total = len(items)
            return {
                "items": items[offset : offset + limit],
                "total": total,
                "limit": limit,
                "offset": offset,
            }
        except _Refuse as exc:
            return _error(exc.code, exc.message, exc.field)


TOOL_CLASS = MeridianATM
