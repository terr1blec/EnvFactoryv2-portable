"""Sentinel Armored Transport dispatch supervisor console (Saginaw Valley, MI).

State module and agent tools for the armored carrier member of the
SaginawValleyCash ecosystem.  The console imports cash-center dispatch orders and
bank deposit pickup requests, assigns trucks and guards, records signed pickup and
destination custody with seals and bag counts, and exports versioned delivery
confirmations and deposit deliveries.  It never owns currency, vault balances or a
peer's records.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool


# --------------------------------------------------------------------------------------
# Shared calendar facts (America/Detroit 2026 fall cycle) used by the scheduling rules.
# --------------------------------------------------------------------------------------
CYCLE_START = datetime(2026, 9, 8, 0, 0, tzinfo=timezone(timedelta(hours=-4)))
CYCLE_END = datetime(2026, 11, 26, 0, 0, tzinfo=timezone(timedelta(hours=-5)))

SEAL_INTEGRITY_VALUES = ("INTACT", "BROKEN", "MISSING", "UNREADABLE")
REFERENCE_TYPES = ("BRANCH", "ATM", "VAULT", "TRUCK", "GUARD")

REQUIRED_REFERENCES = (
    ("BR-0142", "BRANCH"),
    ("BR-0187", "BRANCH"),
    ("BR-0210", "BRANCH"),
    ("ATM-0142", "ATM"),
    ("ATM-0207", "ATM"),
    ("VLT-SAG-01", "VAULT"),
    ("TRK-208", "TRUCK"),
    ("TRK-311", "TRUCK"),
    ("GRD-041", "GUARD"),
    ("GRD-058", "GUARD"),
)


# --------------------------------------------------------------------------------------
# Small refusal / validation helpers
# --------------------------------------------------------------------------------------
class _Refusal(Exception):
    """Internal carrier for a controlled refusal envelope."""

    def __init__(self, payload: dict):
        super().__init__(payload)
        self.payload = payload


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    error: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


def _require_str(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal(_err("INVALID_ARGUMENT", f"{field} must be a string", field))
    return value


def _require_int(value: object, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(_err("INVALID_ARGUMENT", f"{field} must be an integer", field))
    if minimum is not None and value < minimum:
        raise _Refusal(_err("INVALID_ARGUMENT", f"{field} must be at least {minimum}", field))
    return value


def _require_bool(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal(_err("INVALID_ARGUMENT", f"{field} must be a boolean", field))
    return value


def _require_enum(value: object, field: str, allowed: tuple) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            _err("INVALID_ARGUMENT", f"{field} must be one of {', '.join(allowed)}", field)
        )
    return value


def _parse_instant(value: object, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal(_err("INVALID_ARGUMENT", f"{field} must be an ISO 8601 date-time string", field))
    text = value
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            _err("INVALID_ARGUMENT", f"{field} must be a valid ISO 8601 date-time with an offset", field)
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _Refusal(
            _err("INVALID_ARGUMENT", f"{field} must be timezone-aware (include Z or an UTC offset)", field)
        )
    return parsed.astimezone(timezone.utc)


def _fmt_instant(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _check_cycle(value: datetime, field: str) -> None:
    if value < CYCLE_START or value >= CYCLE_END:
        raise _Refusal(
            _err(
                "INVALID_ARGUMENT",
                f"{field} must fall inside the 2026-09-08 through 2026-11-25 America/Detroit activity cycle",
                field,
            )
        )


# --------------------------------------------------------------------------------------
# Pydantic v2 state models
# --------------------------------------------------------------------------------------
class TransportReference(BaseModel):
    """Static shared reference row (branch, ATM site, vault, truck or guard)."""

    reference_type: Literal["BRANCH", "ATM", "VAULT", "TRUCK", "GUARD"] = Field(
        description="Row kind: BRANCH, ATM, VAULT, TRUCK or GUARD."
    )
    reference_id: str = Field(
        description="Exact shared ID such as BR-0142, ATM-0142, VLT-SAG-01, TRK-208 or GRD-041."
    )
    display_name: Optional[str] = Field(
        default=None,
        description="Location display name for BRANCH, ATM and VAULT rows; null for TRUCK and GUARD rows.",
    )


class DispatchOrder(BaseModel):
    """Immutable imported SaginawCashCenter dispatch-order wire version."""

    dispatch_id: str = Field(description="Exact dispatch business ID supplied by SaginawCashCenter.")
    version: int = Field(ge=1, description="Integer version starting at 1; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Null for version 1; otherwise the exact replaced version."
    )
    order_id: str = Field(description="Pinned SaginawCommerce cash-order ID carried from the producer.")
    order_version: int = Field(ge=1, description="Pinned cash-order version carried from the producer.")
    vault_id: str = Field(description="Cash pickup origin; the shared vault VLT-SAG-01.")
    destination_type: Literal["BRANCH", "ATM"] = Field(description="BRANCH or ATM.")
    destination_id: str = Field(description="Branch ID when BRANCH; ATM site ID when ATM.")
    currency: str = Field(description="Wire currency; only USD.")
    total_amount_cents: int = Field(ge=0, description="Shipment total in integer USD cents.")
    bag_count: int = Field(ge=0, description="Integer bag count declared by the cash center.")
    seal_number: str = Field(description="Exact seal string applied by the cash center.")
    scheduled_pickup_at: str = Field(description="Scheduled pickup instant stored as a UTC ISO 8601 instant.")
    scheduled_delivery_at: str = Field(description="Scheduled delivery instant stored as a UTC ISO 8601 instant.")
    status: Literal["READY", "CORRECTED", "CANCELLED"] = Field(
        description="READY, CORRECTED or CANCELLED; CANCELLED is terminal."
    )


class DepositPickupRequest(BaseModel):
    """Immutable imported SaginawCommerce deposit pickup request wire version."""

    pickup_id: str = Field(description="Exact pickup business ID supplied by SaginawCommerce.")
    version: int = Field(ge=1, description="Integer version starting at 1; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Null for version 1; otherwise the exact replaced version."
    )
    branch_id: str = Field(description="Branch whose sealed bags are authorized for collection.")
    declared_amount_cents: int = Field(
        ge=0, description="Branch-declared amount in integer USD cents; carried unchanged."
    )
    currency: str = Field(description="Wire currency; only USD.")
    bag_count: int = Field(ge=0, description="Integer bag count declared by the branch.")
    scheduled_pickup_at: str = Field(description="Scheduled pickup instant stored as a UTC ISO 8601 instant.")
    status: Literal["REQUESTED", "CANCELLED"] = Field(
        description="REQUESTED or CANCELLED; CANCELLED is terminal for collection."
    )


class RunAssignment(BaseModel):
    """Local scheduling record binding one pinned wire version to a truck and guards."""

    assignment_id: str = Field(description="Generated local assignment ID.")
    reference_type: Literal["DISPATCH", "DEPOSIT_PICKUP"] = Field(
        description="DISPATCH or DEPOSIT_PICKUP."
    )
    reference_id: str = Field(description="Imported dispatch_id or pickup_id being assigned.")
    reference_version: int = Field(ge=1, description="Exact pinned wire version assigned.")
    truck_id: str = Field(description="Truck ID from the shared reference rows.")
    guard_ids: List[str] = Field(default_factory=list, description="One or two distinct guard IDs.")
    window_start_at: str = Field(description="Start of the reserved run window (UTC ISO 8601 instant).")
    window_end_at: str = Field(description="End of the reserved half-open run window (UTC ISO 8601 instant).")
    status: Literal["ASSIGNED", "CANCELLED", "COMPLETED"] = Field(
        description="ASSIGNED, CANCELLED or COMPLETED."
    )
    cancellation_reason: Optional[str] = Field(
        default=None, description="Required reason when cancelled; null otherwise."
    )
    cancelled_at: Optional[str] = Field(
        default=None, description="Cancellation instant; null unless cancelled."
    )
    completed_at: Optional[str] = Field(
        default=None, description="Completion instant set when live delivery custody is recorded."
    )


class PickupCustodyRecord(BaseModel):
    """Local signed pickup custody event, versioned per record ID."""

    custody_record_id: str = Field(description="Generated local custody record ID shared across versions.")
    version: int = Field(ge=1, description="Local record version starting at 1; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Null for version 1; otherwise the replaced local version."
    )
    assignment_id: str = Field(description="Run assignment used for the pickup.")
    reference_type: Literal["DISPATCH", "DEPOSIT_PICKUP"] = Field(
        description="DISPATCH or DEPOSIT_PICKUP."
    )
    reference_id: str = Field(description="Pinned dispatch_id or pickup_id.")
    reference_version: int = Field(ge=1, description="Exact pinned authorizing wire version.")
    pickup_location_id: str = Field(
        description="VLT-SAG-01 for DISPATCH; the branch ID for DEPOSIT_PICKUP."
    )
    truck_id: str = Field(description="Truck recorded from the assignment.")
    guard_ids: List[str] = Field(default_factory=list, description="Guards present, copied from the assignment.")
    picked_up_at: str = Field(description="Actual pickup instant (UTC ISO 8601).")
    observed_bag_count: int = Field(ge=0, description="Physical bag count observed at pickup, stored exactly.")
    observed_seal_number: str = Field(description="Seal string observed at pickup, stored exactly.")
    seal_integrity: Literal["INTACT", "BROKEN", "MISSING", "UNREADABLE"] = Field(
        description="INTACT, BROKEN, MISSING or UNREADABLE."
    )
    counterparty_signer: str = Field(description="Signer who released custody.")
    receipt_reference: str = Field(description="Signed receipt or manifest reference.")
    exception_codes: List[str] = Field(
        default_factory=list,
        description="Derived exceptions: BAG_COUNT_MISMATCH, SEAL_MISMATCH, SEAL_INTEGRITY_EXCEPTION.",
    )
    status: Literal["RECORDED", "VOID"] = Field(description="RECORDED or VOID.")
    void_reason: Optional[str] = Field(default=None, description="Required reason when voided; null otherwise.")
    voided_at: Optional[str] = Field(default=None, description="Void instant; null unless voided.")


class DeliveryCustodyRecord(BaseModel):
    """Local destination-side signed delivery custody event, versioned per record ID."""

    delivery_record_id: str = Field(description="Generated local delivery custody record ID.")
    version: int = Field(ge=1, description="Local record version starting at 1; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Null for version 1; otherwise the replaced local version."
    )
    pickup_record_id: str = Field(description="Source pickup custody record ID.")
    pickup_record_version: int = Field(ge=1, description="Source pickup custody version used for delivery.")
    reference_type: Literal["DISPATCH", "DEPOSIT_PICKUP"] = Field(
        description="DISPATCH or DEPOSIT_PICKUP."
    )
    reference_id: str = Field(description="Pinned dispatch_id or pickup_id.")
    reference_version: int = Field(ge=1, description="Exact pinned authorizing wire version.")
    destination_id: str = Field(
        description="Pinned dispatch destination for DISPATCH; VLT-SAG-01 for DEPOSIT_PICKUP."
    )
    delivered_at: str = Field(description="Actual delivery instant (UTC ISO 8601).")
    observed_seal_number: str = Field(description="Seal string observed at delivery, stored exactly.")
    observed_bag_count: int = Field(ge=0, description="Bag count observed at delivery, stored exactly.")
    destination_reported_amount_cents: Optional[int] = Field(
        default=None,
        description="Destination-reported amount in integer USD cents for DISPATCH; null for DEPOSIT_PICKUP.",
    )
    discrepancy_amount_cents: Optional[int] = Field(
        default=None,
        description="Reported amount minus pinned dispatch total for DISPATCH; null for DEPOSIT_PICKUP.",
    )
    seal_integrity: Literal["INTACT", "BROKEN", "MISSING", "UNREADABLE"] = Field(
        description="INTACT, BROKEN, MISSING or UNREADABLE."
    )
    counterparty_signer: str = Field(description="Signer who accepted custody at the destination.")
    receipt_reference: str = Field(description="Signed receipt or manifest reference.")
    exception_codes: List[str] = Field(
        default_factory=list,
        description="Derived exceptions: SEAL_MISMATCH, BAG_COUNT_MISMATCH, SEAL_INTEGRITY_EXCEPTION, AMOUNT_DISCREPANCY.",
    )
    status: Literal["RECORDED", "VOID"] = Field(description="RECORDED or VOID.")
    void_reason: Optional[str] = Field(default=None, description="Required reason when voided; null otherwise.")
    voided_at: Optional[str] = Field(default=None, description="Void instant; null unless voided.")


class DeliveryConfirmation(BaseModel):
    """Exported versioned delivery-confirmation wire version for a dispatch leg."""

    confirmation_id: str = Field(description="Generated business ID for the confirmation chain.")
    version: int = Field(ge=1, description="Integer version starting at 1; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Null for version 1; otherwise the replaced confirmation version."
    )
    dispatch_id: str = Field(description="Pinned dispatch business ID.")
    dispatch_version: int = Field(ge=1, description="Exact dispatch version recorded by delivery custody.")
    order_id: str = Field(description="Pinned cash-order ID from the pinned dispatch version.")
    order_version: int = Field(ge=1, description="Pinned cash-order version from the pinned dispatch version.")
    destination_type: Literal["BRANCH", "ATM"] = Field(
        description="BRANCH (SaginawCommerce) or ATM (MeridianATM) recipient selector."
    )
    destination_id: str = Field(description="Pinned branch or ATM site ID.")
    delivered_amount_cents: int = Field(ge=0, description="Destination-reported delivered amount in integer USD cents.")
    currency: str = Field(description="Wire currency; only USD.")
    seal_number: str = Field(description="Observed delivery seal string.")
    delivered_at: str = Field(description="Delivery instant (UTC ISO 8601).")
    discrepancy_amount_cents: int = Field(
        description="Delivered amount minus pinned dispatch total; may be negative, zero or positive."
    )
    status: Literal["DELIVERED", "CORRECTED", "VOID"] = Field(
        description="DELIVERED, CORRECTED or VOID; VOID is terminal for the chain."
    )
    source_delivery_custody_id: str = Field(description="Internal link to the source delivery custody record.")
    source_delivery_custody_version: int = Field(
        ge=1, description="Internal delivery custody version used to build this confirmation."
    )


class DepositDelivery(BaseModel):
    """Exported versioned deposit-delivery wire version for a branch deposit leg."""

    deposit_delivery_id: str = Field(description="Generated business ID for the deposit delivery chain.")
    version: int = Field(ge=1, description="Integer version starting at 1; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Null for version 1; otherwise the replaced deposit delivery version."
    )
    pickup_id: str = Field(description="Pinned deposit pickup business ID.")
    pickup_version: int = Field(ge=1, description="Exact pickup request version recorded by delivery custody.")
    branch_id: str = Field(description="Branch ID from the pinned pickup request.")
    bag_count: int = Field(ge=0, description="Bag count observed at delivery, stored exactly.")
    declared_amount_cents: int = Field(
        ge=0, description="Branch-declared amount from the pinned pickup request, carried unchanged."
    )
    currency: str = Field(description="Wire currency; only USD.")
    seal_number: str = Field(description="Observed delivery seal string.")
    delivered_at: str = Field(description="Delivery instant (UTC ISO 8601).")
    status: Literal["DELIVERED", "CORRECTED", "VOID"] = Field(
        description="DELIVERED, CORRECTED or VOID; VOID is terminal for the chain."
    )
    source_delivery_custody_id: str = Field(description="Internal link to the source delivery custody record.")
    source_delivery_custody_version: int = Field(
        ge=1, description="Internal delivery custody version used to build this delivery."
    )


def _seed_references() -> Dict[str, TransportReference]:
    rows = [
        ("BRANCH", "BR-0142", "Saginaw Main"),
        ("BRANCH", "BR-0187", "Bay City"),
        ("BRANCH", "BR-0210", "Midland"),
        ("ATM", "ATM-0142", "Saginaw Main ATM"),
        ("ATM", "ATM-0207", "Bay City Plaza ATM"),
        ("VAULT", "VLT-SAG-01", "Saginaw Vault"),
        ("TRUCK", "TRK-208", None),
        ("TRUCK", "TRK-311", None),
        ("GUARD", "GRD-041", None),
        ("GUARD", "GRD-058", None),
    ]
    return {
        reference_id: TransportReference(
            reference_type=reference_type, reference_id=reference_id, display_name=display_name
        )
        for reference_type, reference_id, display_name in rows
    }


class MainModel(BaseModel):
    """Complete Sentinel Armored Transport console state."""

    current_time: str = Field(
        default="2026-09-14T13:00:00+00:00",
        description="Timezone-aware ISO 8601 instant the console treats as now; owned by the runtime clock.",
    )
    references: Dict[str, TransportReference] = Field(
        default_factory=_seed_references,
        description="Static shared reference rows keyed by reference_id.",
    )
    dispatch_orders: Dict[str, DispatchOrder] = Field(
        default_factory=dict,
        description="Imported dispatch-order versions keyed by '<dispatch_id>#v<version>'.",
    )
    deposit_pickup_requests: Dict[str, DepositPickupRequest] = Field(
        default_factory=dict,
        description="Imported deposit pickup request versions keyed by '<pickup_id>#v<version>'.",
    )
    run_assignments: Dict[str, RunAssignment] = Field(
        default_factory=dict, description="Local run assignments keyed by assignment_id."
    )
    pickup_custody_records: Dict[str, PickupCustodyRecord] = Field(
        default_factory=dict,
        description="Pickup custody versions keyed by '<custody_record_id>#v<version>'.",
    )
    delivery_custody_records: Dict[str, DeliveryCustodyRecord] = Field(
        default_factory=dict,
        description="Delivery custody versions keyed by '<delivery_record_id>#v<version>'.",
    )
    delivery_confirmations: Dict[str, DeliveryConfirmation] = Field(
        default_factory=dict,
        description="Exported confirmation versions keyed by '<confirmation_id>#v<version>'.",
    )
    deposit_deliveries: Dict[str, DepositDelivery] = Field(
        default_factory=dict,
        description="Exported deposit delivery versions keyed by '<deposit_delivery_id>#v<version>'.",
    )
    assignment_seq: int = Field(default=0, ge=0, description="Last issued local assignment ID counter.")
    pickup_seq: int = Field(default=0, ge=0, description="Last issued pickup custody record ID counter.")
    delivery_seq: int = Field(default=0, ge=0, description="Last issued delivery custody record ID counter.")
    confirmation_seq: int = Field(default=0, ge=0, description="Last issued delivery confirmation ID counter.")
    deposit_delivery_seq: int = Field(default=0, ge=0, description="Last issued deposit delivery ID counter.")


DATABASE_SCHEMA = [
    TransportReference,
    DispatchOrder,
    DepositPickupRequest,
    RunAssignment,
    PickupCustodyRecord,
    DeliveryCustodyRecord,
    DeliveryConfirmation,
    DepositDelivery,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/references"],
    "advance": [],
    "protected": [
        "/dispatch_orders",
        "/deposit_pickup_requests",
        "/delivery_confirmations",
        "/deposit_deliveries",
    ],
    "collections": {
        "/references": {"key": "reference_id"},
        "/run_assignments": {"key": "assignment_id"},
    },
}

_COMMITTED_COLLECTIONS = (
    "dispatch_orders",
    "deposit_pickup_requests",
    "delivery_confirmations",
    "deposit_deliveries",
)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants an authoring edit must preserve (host owns paths and clock)."""
    refs = after.get("references") or {}

    if mode == "seed":
        for reference_id, reference_type in REQUIRED_REFERENCES:
            row = refs.get(reference_id)
            if row is None:
                raise ValueError(
                    f"references[{reference_id}]: required shared {reference_type} reference row is missing; "
                    f"restore {reference_id} with reference_type {reference_type}"
                )
            if row.get("reference_type") != reference_type:
                raise ValueError(
                    f"references[{reference_id}].reference_type: must be {reference_type}, "
                    f"got {row.get('reference_type')!r}"
                )

    for key, row in refs.items():
        if row.get("reference_id") != key:
            raise ValueError(
                f"references[{key}].reference_id: must equal the map key {key!r}, "
                f"got {row.get('reference_id')!r}"
            )

    for key, order in (after.get("dispatch_orders") or {}).items():
        vault = refs.get(order.get("vault_id"))
        if vault is None or vault.get("reference_type") != "VAULT":
            raise ValueError(
                f"dispatch_orders[{key}].vault_id: must name an existing VAULT reference such as VLT-SAG-01"
            )
        expected = "BRANCH" if order.get("destination_type") == "BRANCH" else "ATM"
        destination = refs.get(order.get("destination_id"))
        if destination is None or destination.get("reference_type") != expected:
            raise ValueError(
                f"dispatch_orders[{key}].destination_id: must name an existing {expected} reference, "
                f"got {order.get('destination_id')!r}"
            )

    for key, pickup in (after.get("deposit_pickup_requests") or {}).items():
        branch = refs.get(pickup.get("branch_id"))
        if branch is None or branch.get("reference_type") != "BRANCH":
            raise ValueError(
                f"deposit_pickup_requests[{key}].branch_id: must name an existing BRANCH reference, "
                f"got {pickup.get('branch_id')!r}"
            )

    for key, assignment in (after.get("run_assignments") or {}).items():
        truck = refs.get(assignment.get("truck_id"))
        if truck is None or truck.get("reference_type") != "TRUCK":
            raise ValueError(
                f"run_assignments[{key}].truck_id: must name an existing TRUCK reference, "
                f"got {assignment.get('truck_id')!r}"
            )
        for guard_id in assignment.get("guard_ids") or []:
            guard = refs.get(guard_id)
            if guard is None or guard.get("reference_type") != "GUARD":
                raise ValueError(
                    f"run_assignments[{key}].guard_ids: {guard_id!r} must name an existing GUARD reference"
                )

    for collection in _COMMITTED_COLLECTIONS:
        old_rows = before.get(collection) or {}
        new_rows = after.get(collection) or {}
        for key, row in old_rows.items():
            if key not in new_rows:
                raise ValueError(f"{collection}[{key}]: committed record may not be removed")
            if new_rows[key] != row:
                raise ValueError(f"{collection}[{key}]: committed record may not be modified")


# --------------------------------------------------------------------------------------
# Serializers (public response contract only)
# --------------------------------------------------------------------------------------
def _dispatch_view(row: DispatchOrder, current: bool) -> dict:
    return {
        "dispatch_id": row.dispatch_id,
        "version": row.version,
        "predecessor_version": row.predecessor_version,
        "order_id": row.order_id,
        "order_version": row.order_version,
        "vault_id": row.vault_id,
        "destination_type": row.destination_type,
        "destination_id": row.destination_id,
        "currency": row.currency,
        "total_amount_cents": row.total_amount_cents,
        "bag_count": row.bag_count,
        "seal_number": row.seal_number,
        "scheduled_pickup_at": row.scheduled_pickup_at,
        "scheduled_delivery_at": row.scheduled_delivery_at,
        "status": row.status,
        "current": current,
    }


def _pickup_request_view(row: DepositPickupRequest, current: bool) -> dict:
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
        "current": current,
    }


def _assignment_view(row: RunAssignment) -> dict:
    return {
        "assignment_id": row.assignment_id,
        "reference_type": row.reference_type,
        "reference_id": row.reference_id,
        "reference_version": row.reference_version,
        "truck_id": row.truck_id,
        "guard_ids": list(row.guard_ids),
        "window_start_at": row.window_start_at,
        "window_end_at": row.window_end_at,
        "status": row.status,
        "cancellation_reason": row.cancellation_reason,
        "cancelled_at": row.cancelled_at,
        "completed_at": row.completed_at,
    }


def _pickup_custody_view(row: PickupCustodyRecord, current: bool) -> dict:
    return {
        "custody_record_id": row.custody_record_id,
        "version": row.version,
        "predecessor_version": row.predecessor_version,
        "assignment_id": row.assignment_id,
        "reference_type": row.reference_type,
        "reference_id": row.reference_id,
        "reference_version": row.reference_version,
        "pickup_location_id": row.pickup_location_id,
        "truck_id": row.truck_id,
        "guard_ids": list(row.guard_ids),
        "picked_up_at": row.picked_up_at,
        "observed_bag_count": row.observed_bag_count,
        "observed_seal_number": row.observed_seal_number,
        "seal_integrity": row.seal_integrity,
        "counterparty_signer": row.counterparty_signer,
        "receipt_reference": row.receipt_reference,
        "exception_codes": list(row.exception_codes),
        "status": row.status,
        "void_reason": row.void_reason,
        "voided_at": row.voided_at,
        "current": current,
    }


def _delivery_custody_view(row: DeliveryCustodyRecord, current: bool) -> dict:
    return {
        "delivery_record_id": row.delivery_record_id,
        "version": row.version,
        "predecessor_version": row.predecessor_version,
        "pickup_record_id": row.pickup_record_id,
        "pickup_record_version": row.pickup_record_version,
        "reference_type": row.reference_type,
        "reference_id": row.reference_id,
        "reference_version": row.reference_version,
        "destination_id": row.destination_id,
        "delivered_at": row.delivered_at,
        "observed_seal_number": row.observed_seal_number,
        "observed_bag_count": row.observed_bag_count,
        "destination_reported_amount_cents": row.destination_reported_amount_cents,
        "discrepancy_amount_cents": row.discrepancy_amount_cents,
        "seal_integrity": row.seal_integrity,
        "counterparty_signer": row.counterparty_signer,
        "receipt_reference": row.receipt_reference,
        "exception_codes": list(row.exception_codes),
        "status": row.status,
        "void_reason": row.void_reason,
        "voided_at": row.voided_at,
        "current": current,
    }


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


def _deposit_delivery_wire(row: DepositDelivery) -> dict:
    return {
        "deposit_delivery_id": row.deposit_delivery_id,
        "version": row.version,
        "predecessor_version": row.predecessor_version,
        "pickup_id": row.pickup_id,
        "pickup_version": row.pickup_version,
        "branch_id": row.branch_id,
        "bag_count": row.bag_count,
        "declared_amount_cents": row.declared_amount_cents,
        "currency": row.currency,
        "seal_number": row.seal_number,
        "delivered_at": row.delivered_at,
        "status": row.status,
    }


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------
class SentinelArmored:
    """Dispatch supervisor's console for Sentinel Armored Transport."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _row_key(business_id: str, version: int) -> str:
        return f"{business_id}#v{version}"

    def _now(self, state: Optional[MainModel] = None) -> datetime:
        source = state if state is not None else self.config
        try:
            parsed = datetime.fromisoformat(source.current_time.replace("Z", "+00:00"))
        except (AttributeError, ValueError):
            return datetime(2026, 9, 14, 13, 0, tzinfo=timezone.utc)
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    def _now_str(self, state: Optional[MainModel] = None) -> str:
        return _fmt_instant(self._now(state))

    @staticmethod
    def _latest_records(rows, id_field: str) -> List[object]:
        order: List[str] = []
        best: Dict[str, object] = {}
        for row in rows.values():
            record_id = getattr(row, id_field)
            if record_id not in best:
                order.append(record_id)
            current = best.get(record_id)
            if current is None or row.version > current.version:
                best[record_id] = row
        return [best[record_id] for record_id in order]

    @staticmethod
    def _current_versions(rows, id_field: str) -> Dict[str, int]:
        versions: Dict[str, int] = {}
        source = rows.values() if hasattr(rows, "values") else rows
        for row in source:
            record_id = getattr(row, id_field)
            versions[record_id] = max(versions.get(record_id, 0), row.version)
        return versions

    @staticmethod
    def _chain(rows, id_field: str, record_id: str) -> List[object]:
        chain = [row for row in rows.values() if getattr(row, id_field) == record_id]
        chain.sort(key=lambda row: row.version)
        return chain

    def _current_row(self, rows, id_field: str, record_id: str):
        chain = self._chain(rows, id_field, record_id)
        return chain[-1] if chain else None

    def _allocate(self, state: MainModel, prefix: str, seq_field: str, rows) -> str:
        date_part = self._now(state).astimezone(timezone.utc).strftime("%Y-%m-%d")
        seq = getattr(state, seq_field)
        while True:
            seq += 1
            candidate = f"{prefix}-{date_part}-{seq:04d}"
            taken = any(
                key == candidate or key.startswith(candidate + "#") for key in rows
            )
            if not taken:
                break
        setattr(state, seq_field, seq)
        return candidate

    # ---- wire lookups
    def _wire_rows(self, state: MainModel, reference_type: str) -> List[object]:
        if reference_type == "DISPATCH":
            return list(state.dispatch_orders.values())
        return list(state.deposit_pickup_requests.values())

    @staticmethod
    def _wire_id(row) -> str:
        if isinstance(row, DispatchOrder):
            return row.dispatch_id
        return row.pickup_id

    def _current_wire(self, state: MainModel, reference_type: str, reference_id: str):
        rows = [row for row in self._wire_rows(state, reference_type) if self._wire_id(row) == reference_id]
        if not rows:
            return None
        return max(rows, key=lambda row: row.version)

    def _wire_at(self, state: MainModel, reference_type: str, reference_id: str, version: int):
        key = self._row_key(reference_id, version)
        if reference_type == "DISPATCH":
            return state.dispatch_orders.get(key)
        return state.deposit_pickup_requests.get(key)

    @staticmethod
    def _wire_effective(reference_type: str, row) -> bool:
        if reference_type == "DISPATCH":
            return row.status in ("READY", "CORRECTED")
        return row.status == "REQUESTED"

    # ---- custody lookups
    def _live_pickup_for_wire(self, state: MainModel, reference_type: str, reference_id: str, reference_version: int):
        for row in self._latest_records(state.pickup_custody_records, "custody_record_id"):
            if (
                row.reference_type == reference_type
                and row.reference_id == reference_id
                and row.reference_version == reference_version
                and row.status == "RECORDED"
            ):
                return row
        return None

    def _live_delivery_for_pickup(self, state: MainModel, pickup_record_id: str):
        for row in self._latest_records(state.delivery_custody_records, "delivery_record_id"):
            if row.pickup_record_id == pickup_record_id and row.status == "RECORDED":
                return row
        return None

    @staticmethod
    def _pickup_exception_codes(reference_type, wire, bag_count, seal_number, seal_integrity) -> List[str]:
        codes: List[str] = []
        if bag_count != wire.bag_count:
            codes.append("BAG_COUNT_MISMATCH")
        if reference_type == "DISPATCH" and seal_number != wire.seal_number:
            codes.append("SEAL_MISMATCH")
        if seal_integrity != "INTACT":
            codes.append("SEAL_INTEGRITY_EXCEPTION")
        return codes

    @staticmethod
    def _delivery_exception_codes(pickup, seal_number, bag_count, seal_integrity, discrepancy) -> List[str]:
        codes: List[str] = []
        if seal_number != pickup.observed_seal_number:
            codes.append("SEAL_MISMATCH")
        if bag_count != pickup.observed_bag_count:
            codes.append("BAG_COUNT_MISMATCH")
        if seal_integrity != "INTACT":
            codes.append("SEAL_INTEGRITY_EXCEPTION")
        if discrepancy is not None and discrepancy != 0:
            codes.append("AMOUNT_DISCREPANCY")
        return codes

    @staticmethod
    def _overlaps(first_start: datetime, first_end: datetime, second_start: datetime, second_end: datetime) -> bool:
        return first_start < second_end and second_start < first_end

    def _validate_page(self, offset: int, limit: int) -> None:
        _require_int(offset, "offset", 0)
        _require_int(limit, "limit", 1)
        if limit > 200:
            raise _Refusal(_err("INVALID_ARGUMENT", "limit must be between 1 and 200", "limit"))

    # ================================================================== imports
    @tool
    def import_dispatch_order(
        self,
        dispatch_id: str,
        version: int,
        predecessor_version: Optional[int],
        order_id: str,
        order_version: int,
        vault_id: str,
        destination_type: Literal["BRANCH", "ATM"],
        destination_id: str,
        currency: str,
        total_amount_cents: int,
        bag_count: int,
        seal_number: str,
        scheduled_pickup_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        scheduled_delivery_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        status: Literal["READY", "CORRECTED", "CANCELLED"],
    ) -> dict:
        """Import one SaginawCashCenter dispatch-order wire version so it can authorize a run, pickup and delivery confirmation.

        Args:
            dispatch_id: Exact dispatch business ID from SaginawCashCenter.
            version: Integer version starting at 1; only the highest version is current.
            predecessor_version: Null at version 1, otherwise the exact replaced version, which must be locally current.
            order_id: Pinned SaginawCommerce cash-order ID; stored exactly, never inferred.
            order_version: Pinned cash-order version.
            vault_id: Cash pickup origin; only the shared vault VLT-SAG-01 is valid.
            destination_type: BRANCH or ATM.
            destination_id: Branch ID for BRANCH, ATM site ID for ATM.
            currency: Only USD is accepted.
            total_amount_cents: Nonnegative integer USD cents.
            bag_count: Nonnegative integer bag count.
            seal_number: Exact seal string applied by the cash center.
            scheduled_pickup_at: Timezone-aware ISO 8601 pickup instant.
            scheduled_delivery_at: Timezone-aware ISO 8601 delivery instant, not before scheduled_pickup_at.
            status: READY, CORRECTED or CANCELLED; CANCELLED is terminal.

        Returns:
            {"dispatch_order": {...}} with every wire field plus current, or a refusal envelope with a top-level error code; refusals leave state unchanged.
        """
        try:
            _require_str(dispatch_id, "dispatch_id")
            _require_int(version, "version", 1)
            if predecessor_version is not None:
                _require_int(predecessor_version, "predecessor_version", 1)
            _require_str(order_id, "order_id")
            _require_int(order_version, "order_version", 1)
            _require_str(vault_id, "vault_id")
            _require_enum(destination_type, "destination_type", ("BRANCH", "ATM"))
            _require_str(destination_id, "destination_id")
            _require_str(currency, "currency")
            _require_int(total_amount_cents, "total_amount_cents", 0)
            _require_int(bag_count, "bag_count", 0)
            _require_str(seal_number, "seal_number")
            _require_enum(status, "status", ("READY", "CORRECTED", "CANCELLED"))
            pickup_at = _parse_instant(scheduled_pickup_at, "scheduled_pickup_at")
            delivery_at = _parse_instant(scheduled_delivery_at, "scheduled_delivery_at")
            if delivery_at < pickup_at:
                raise _Refusal(
                    _err(
                        "INVALID_ARGUMENT",
                        "scheduled_delivery_at must not be earlier than scheduled_pickup_at",
                        "scheduled_delivery_at",
                    )
                )
            if currency != "USD":
                raise _Refusal(_err("UNSUPPORTED_CURRENCY", "currency must be USD", "currency"))

            state = self.config.model_copy(deep=True)
            vault = state.references.get(vault_id)
            if vault is None or vault.reference_type != "VAULT":
                raise _Refusal(
                    _err("UNKNOWN_REFERENCE", "vault_id must name an existing VAULT reference such as VLT-SAG-01", "vault_id")
                )
            expected_type = "BRANCH" if destination_type == "BRANCH" else "ATM"
            destination = state.references.get(destination_id)
            if destination is None or destination.reference_type != expected_type:
                raise _Refusal(
                    _err(
                        "UNKNOWN_REFERENCE",
                        f"destination_id must name an existing {expected_type} reference",
                        "destination_id",
                    )
                )

            key = self._row_key(dispatch_id, version)
            if key in state.dispatch_orders:
                raise _Refusal(
                    _err("DUPLICATE_IMPORT", "dispatch_id and version already imported", "version")
                )
            existing = [row for row in state.dispatch_orders.values() if row.dispatch_id == dispatch_id]
            if not existing:
                if version != 1:
                    raise _Refusal(
                        _err("GAP_PREDECESSOR", "the first imported version of a dispatch_id must be version 1", "version")
                    )
                if predecessor_version is not None:
                    raise _Refusal(
                        _err("GAP_PREDECESSOR", "predecessor_version must be null for version 1", "predecessor_version")
                    )
            else:
                current_max = max(row.version for row in existing)
                if predecessor_version != current_max:
                    raise _Refusal(
                        _err(
                            "GAP_PREDECESSOR",
                            f"predecessor_version must equal the locally current version {current_max}",
                            "predecessor_version",
                        )
                    )
                if version != current_max + 1:
                    raise _Refusal(
                        _err(
                            "GAP_PREDECESSOR",
                            f"version must be {current_max + 1} to succeed the current version",
                            "version",
                        )
                    )

            row = DispatchOrder(
                dispatch_id=dispatch_id,
                version=version,
                predecessor_version=predecessor_version,
                order_id=order_id,
                order_version=order_version,
                vault_id=vault_id,
                destination_type=destination_type,
                destination_id=destination_id,
                currency=currency,
                total_amount_cents=total_amount_cents,
                bag_count=bag_count,
                seal_number=seal_number,
                scheduled_pickup_at=_fmt_instant(pickup_at),
                scheduled_delivery_at=_fmt_instant(delivery_at),
                status=status,
            )
            state.dispatch_orders[key] = row
            self.config = state
            return {"dispatch_order": _dispatch_view(row, True)}
        except _Refusal as refusal:
            return refusal.payload
        except ValidationError as exc:
            return _err("INVALID_ARGUMENT", exc.errors()[0].get("msg", "invalid dispatch order"), None)

    @tool
    def import_deposit_pickup_request(
        self,
        pickup_id: str,
        version: int,
        predecessor_version: Optional[int],
        branch_id: str,
        declared_amount_cents: int,
        currency: str,
        bag_count: int,
        scheduled_pickup_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        status: Literal["REQUESTED", "CANCELLED"],
    ) -> dict:
        """Import one SaginawCommerce deposit pickup request version so a run can be assigned and a deposit delivery exported later.

        Args:
            pickup_id: Exact pickup business ID from SaginawCommerce.
            version: Integer version starting at 1; only the highest version is current.
            predecessor_version: Null at version 1, otherwise the exact replaced version, which must be locally current.
            branch_id: Branch whose sealed bags are authorized for collection.
            declared_amount_cents: Nonnegative integer USD cents declared by the branch; carried unchanged.
            currency: Only USD is accepted.
            bag_count: Nonnegative integer bag count declared by the branch.
            scheduled_pickup_at: Timezone-aware ISO 8601 pickup instant.
            status: REQUESTED or CANCELLED; CANCELLED is terminal for collection.

        Returns:
            {"deposit_pickup_request": {...}} with every wire field plus current, or a refusal envelope with a top-level error code; refusals leave state unchanged.
        """
        try:
            _require_str(pickup_id, "pickup_id")
            _require_int(version, "version", 1)
            if predecessor_version is not None:
                _require_int(predecessor_version, "predecessor_version", 1)
            _require_str(branch_id, "branch_id")
            _require_int(declared_amount_cents, "declared_amount_cents", 0)
            _require_str(currency, "currency")
            _require_int(bag_count, "bag_count", 0)
            _require_enum(status, "status", ("REQUESTED", "CANCELLED"))
            pickup_at = _parse_instant(scheduled_pickup_at, "scheduled_pickup_at")
            if currency != "USD":
                raise _Refusal(_err("UNSUPPORTED_CURRENCY", "currency must be USD", "currency"))

            state = self.config.model_copy(deep=True)
            branch = state.references.get(branch_id)
            if branch is None or branch.reference_type != "BRANCH":
                raise _Refusal(
                    _err("UNKNOWN_REFERENCE", "branch_id must name an existing BRANCH reference", "branch_id")
                )

            key = self._row_key(pickup_id, version)
            if key in state.deposit_pickup_requests:
                raise _Refusal(
                    _err("DUPLICATE_IMPORT", "pickup_id and version already imported", "version")
                )
            existing = [
                row for row in state.deposit_pickup_requests.values() if row.pickup_id == pickup_id
            ]
            if not existing:
                if version != 1:
                    raise _Refusal(
                        _err("GAP_PREDECESSOR", "the first imported version of a pickup_id must be version 1", "version")
                    )
                if predecessor_version is not None:
                    raise _Refusal(
                        _err("GAP_PREDECESSOR", "predecessor_version must be null for version 1", "predecessor_version")
                    )
            else:
                current_max = max(row.version for row in existing)
                if predecessor_version != current_max:
                    raise _Refusal(
                        _err(
                            "GAP_PREDECESSOR",
                            f"predecessor_version must equal the locally current version {current_max}",
                            "predecessor_version",
                        )
                    )
                if version != current_max + 1:
                    raise _Refusal(
                        _err(
                            "GAP_PREDECESSOR",
                            f"version must be {current_max + 1} to succeed the current version",
                            "version",
                        )
                    )

            row = DepositPickupRequest(
                pickup_id=pickup_id,
                version=version,
                predecessor_version=predecessor_version,
                branch_id=branch_id,
                declared_amount_cents=declared_amount_cents,
                currency=currency,
                bag_count=bag_count,
                scheduled_pickup_at=_fmt_instant(pickup_at),
                status=status,
            )
            state.deposit_pickup_requests[key] = row
            self.config = state
            return {"deposit_pickup_request": _pickup_request_view(row, True)}
        except _Refusal as refusal:
            return refusal.payload
        except ValidationError as exc:
            return _err("INVALID_ARGUMENT", exc.errors()[0].get("msg", "invalid pickup request"), None)

    # =============================================================== assignment
    @tool
    def create_run_assignment(
        self,
        reference_type: Literal["DISPATCH", "DEPOSIT_PICKUP"],
        reference_id: str,
        reference_version: int,
        truck_id: str,
        guard_ids: List[str],
        window_start_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        window_end_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Create a run assignment binding an exact current wire version to a truck and one or two guards for a non-overlapping window.

        Args:
            reference_type: DISPATCH or DEPOSIT_PICKUP.
            reference_id: Imported dispatch_id or pickup_id from the import or list tool.
            reference_version: Exact current wire version to assign.
            truck_id: Truck ID from list_reference_data.
            guard_ids: One or two distinct guard IDs from list_reference_data.
            window_start_at: Timezone-aware ISO 8601 start of the reserved run window.
            window_end_at: Timezone-aware ISO 8601 end of the reserved half-open window; must be after window_start_at and after current_time.

        Returns:
            {"assignment": {...}} with the generated assignment_id and window, or a refusal envelope; a conflicting truck or guard returns RESOURCE_CONFLICT and state is unchanged.
        """
        try:
            _require_enum(reference_type, "reference_type", ("DISPATCH", "DEPOSIT_PICKUP"))
            _require_str(reference_id, "reference_id")
            _require_int(reference_version, "reference_version", 1)
            _require_str(truck_id, "truck_id")
            if not isinstance(guard_ids, list):
                raise _Refusal(_err("INVALID_ARGUMENT", "guard_ids must be a list of guard IDs", "guard_ids"))
            if len(guard_ids) < 1 or len(guard_ids) > 2:
                raise _Refusal(
                    _err("INVALID_ARGUMENT", "guard_ids must contain one or two guard IDs", "guard_ids")
                )
            for guard_id in guard_ids:
                _require_str(guard_id, "guard_ids")
            if len(set(guard_ids)) != len(guard_ids):
                raise _Refusal(
                    _err("INVALID_ARGUMENT", "guard_ids must contain distinct guard IDs", "guard_ids")
                )
            window_start = _parse_instant(window_start_at, "window_start_at")
            window_end = _parse_instant(window_end_at, "window_end_at")
            if window_end <= window_start:
                raise _Refusal(
                    _err("INVALID_ARGUMENT", "window_end_at must be after window_start_at", "window_end_at")
                )
            _check_cycle(window_start, "window_start_at")
            _check_cycle(window_end, "window_end_at")

            state = self.config.model_copy(deep=True)
            now = self._now(state)
            if window_end <= now:
                raise _Refusal(
                    _err("INVALID_ARGUMENT", "window_end_at must be after current_time", "window_end_at")
                )

            wire = self._wire_at(state, reference_type, reference_id, reference_version)
            if wire is None:
                raise _Refusal(
                    _err(
                        "NOT_FOUND",
                        f"no {reference_type} wire record {reference_id} version {reference_version} has been imported",
                        "reference_id",
                    )
                )
            current_wire = self._current_wire(state, reference_type, reference_id)
            if current_wire is None or current_wire.version != reference_version:
                raise _Refusal(
                    _err(
                        "INVALID_STATE",
                        f"version {reference_version} is superseded by current version {current_wire.version if current_wire else 'none'}",
                        "reference_version",
                    )
                )
            if not self._wire_effective(reference_type, wire):
                raise _Refusal(
                    _err(
                        "INVALID_STATE",
                        f"current {reference_type} version {reference_version} has status {wire.status} and cannot be assigned",
                        "reference_version",
                    )
                )

            for assignment in state.run_assignments.values():
                if (
                    assignment.reference_type == reference_type
                    and assignment.reference_id == reference_id
                    and assignment.reference_version == reference_version
                    and assignment.status == "ASSIGNED"
                ):
                    raise _Refusal(
                        _err(
                            "INVALID_STATE",
                            f"live assignment {assignment.assignment_id} already covers this wire version",
                            "reference_id",
                        )
                    )
            live_pickup = self._live_pickup_for_wire(state, reference_type, reference_id, reference_version)
            if live_pickup is not None:
                raise _Refusal(
                    _err(
                        "INVALID_STATE",
                        f"pickup custody {live_pickup.custody_record_id} already exists for this wire version",
                        "reference_id",
                    )
                )

            truck = state.references.get(truck_id)
            if truck is None or truck.reference_type != "TRUCK":
                raise _Refusal(
                    _err("UNKNOWN_REFERENCE", "truck_id must name an existing TRUCK reference", "truck_id")
                )
            for guard_id in guard_ids:
                guard = state.references.get(guard_id)
                if guard is None or guard.reference_type != "GUARD":
                    raise _Refusal(
                        _err("UNKNOWN_REFERENCE", f"{guard_id} must name an existing GUARD reference", "guard_ids")
                    )

            scheduled_pickup = _parse_instant(wire.scheduled_pickup_at, "scheduled_pickup_at")
            if not (window_start <= scheduled_pickup <= window_end):
                raise _Refusal(
                    _err(
                        "INVALID_ARGUMENT",
                        "the window must contain the wire scheduled_pickup_at",
                        "window_start_at",
                    )
                )
            if reference_type == "DISPATCH":
                scheduled_delivery = _parse_instant(wire.scheduled_delivery_at, "scheduled_delivery_at")
                if not (window_start <= scheduled_delivery <= window_end):
                    raise _Refusal(
                        _err(
                            "INVALID_ARGUMENT",
                            "the window must contain the dispatch scheduled_delivery_at",
                            "window_end_at",
                        )
                    )

            for assignment in state.run_assignments.values():
                if assignment.status != "ASSIGNED":
                    continue
                other_start = _parse_instant(assignment.window_start_at, "window_start_at")
                other_end = _parse_instant(assignment.window_end_at, "window_end_at")
                if not self._overlaps(window_start, window_end, other_start, other_end):
                    continue
                if assignment.truck_id == truck_id or any(
                    guard_id in assignment.guard_ids for guard_id in guard_ids
                ):
                    raise _Refusal(
                        _err(
                            "RESOURCE_CONFLICT",
                            f"truck or guard is already assigned by {assignment.assignment_id} to an overlapping window",
                            "window_start_at",
                        )
                    )

            assignment_id = self._allocate(state, "ASN", "assignment_seq", state.run_assignments)
            row = RunAssignment(
                assignment_id=assignment_id,
                reference_type=reference_type,
                reference_id=reference_id,
                reference_version=reference_version,
                truck_id=truck_id,
                guard_ids=list(guard_ids),
                window_start_at=_fmt_instant(window_start),
                window_end_at=_fmt_instant(window_end),
                status="ASSIGNED",
                cancellation_reason=None,
                cancelled_at=None,
                completed_at=None,
            )
            state.run_assignments[assignment_id] = row
            self.config = state
            return {"assignment": _assignment_view(row)}
        except _Refusal as refusal:
            return refusal.payload
        except ValidationError as exc:
            return _err("INVALID_ARGUMENT", exc.errors()[0].get("msg", "invalid assignment"), None)

    @tool
    def cancel_run_assignment(self, assignment_id: str, cancellation_reason: str) -> dict:
        """Cancel an ASSIGNED run before live pickup custody exists, releasing its truck and guard capacity.

        Args:
            assignment_id: Assignment ID from create_run_assignment or list_run_assignments.
            cancellation_reason: Required reason retained for audit and readback.

        Returns:
            {"assignment": {...}} with status CANCELLED, cancellation_reason and cancelled_at stamped from current_time, or a refusal envelope; state is unchanged on refusal.
        """
        try:
            _require_str(assignment_id, "assignment_id")
            _require_str(cancellation_reason, "cancellation_reason")
            state = self.config.model_copy(deep=True)
            assignment = state.run_assignments.get(assignment_id)
            if assignment is None:
                raise _Refusal(
                    _err("NOT_FOUND", "no run assignment with this ID", "assignment_id")
                )
            if assignment.status != "ASSIGNED":
                raise _Refusal(
                    _err(
                        "INVALID_STATE",
                        f"assignment status is {assignment.status}; only an ASSIGNED run can be cancelled",
                        "assignment_id",
                    )
                )
            for row in self._latest_records(state.pickup_custody_records, "custody_record_id"):
                if row.assignment_id == assignment_id and row.status == "RECORDED":
                    raise _Refusal(
                        _err(
                            "INVALID_STATE",
                            "assignment cannot be cancelled after live pickup custody exists; void the pickup custody instead",
                            "assignment_id",
                        )
                    )
            if not cancellation_reason:
                raise _Refusal(
                    _err("INVALID_ARGUMENT", "cancellation_reason must not be empty", "cancellation_reason")
                )
            assignment.status = "CANCELLED"
            assignment.cancellation_reason = cancellation_reason
            assignment.cancelled_at = self._now_str(state)
            self.config = state
            return {"assignment": _assignment_view(assignment)}
        except _Refusal as refusal:
            return refusal.payload

    # ============================================================ pickup custody
    @tool
    def record_pickup_custody(
        self,
        assignment_id: str,
        picked_up_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        observed_bag_count: int,
        observed_seal_number: str,
        seal_integrity: Literal["INTACT", "BROKEN", "MISSING", "UNREADABLE"],
        counterparty_signer: str,
        receipt_reference: str,
    ) -> dict:
        """Record signed pickup custody against a live run assignment, storing observed seal and bag evidence exactly.

        Args:
            assignment_id: ASSIGNED assignment ID from create_run_assignment or list_run_assignments.
            picked_up_at: Timezone-aware ISO 8601 actual pickup instant, at or after the assignment window start and not after current_time.
            observed_bag_count: Physical bag count observed at pickup; stored exactly.
            observed_seal_number: Exact seal string observed at pickup.
            seal_integrity: INTACT, BROKEN, MISSING or UNREADABLE.
            counterparty_signer: Signer who released custody.
            receipt_reference: Signed receipt or manifest reference.

        Returns:
            {"pickup_custody_record": {...}} version 1 RECORDED with derived exception_codes and its custody_record_id, or a refusal envelope; state is unchanged on refusal.
        """
        try:
            _require_str(assignment_id, "assignment_id")
            _require_int(observed_bag_count, "observed_bag_count", 0)
            _require_str(observed_seal_number, "observed_seal_number")
            _require_enum(seal_integrity, "seal_integrity", SEAL_INTEGRITY_VALUES)
            _require_str(counterparty_signer, "counterparty_signer")
            _require_str(receipt_reference, "receipt_reference")
            picked_up = _parse_instant(picked_up_at, "picked_up_at")

            state = self.config.model_copy(deep=True)
            now = self._now(state)
            assignment = state.run_assignments.get(assignment_id)
            if assignment is None:
                raise _Refusal(_err("NOT_FOUND", "no run assignment with this ID", "assignment_id"))
            if assignment.status != "ASSIGNED":
                raise _Refusal(
                    _err(
                        "INVALID_STATE",
                        f"assignment status is {assignment.status}; pickup custody requires an ASSIGNED run",
                        "assignment_id",
                    )
                )
            wire = self._wire_at(
                state, assignment.reference_type, assignment.reference_id, assignment.reference_version
            )
            if wire is None:
                raise _Refusal(
                    _err("NOT_FOUND", "the pinned authorizing wire version is not imported", "assignment_id")
                )
            current_wire = self._current_wire(state, assignment.reference_type, assignment.reference_id)
            if current_wire is None or current_wire.version != assignment.reference_version:
                raise _Refusal(
                    _err(
                        "INVALID_STATE",
                        "the pinned authorizing version is superseded; assign the current version instead",
                        "assignment_id",
                    )
                )
            if not self._wire_effective(assignment.reference_type, wire):
                raise _Refusal(
                    _err(
                        "INVALID_STATE",
                        f"authorizing version status is {wire.status}; pickup is not authorized",
                        "assignment_id",
                    )
                )
            live = self._live_pickup_for_wire(
                state, assignment.reference_type, assignment.reference_id, assignment.reference_version
            )
            if live is not None:
                raise _Refusal(
                    _err(
                        "INVALID_STATE",
                        "pickup custody already recorded for this authorizing version",
                        "assignment_id",
                    )
                )
            window_start = _parse_instant(assignment.window_start_at, "window_start_at")
            if picked_up < window_start:
                raise _Refusal(
                    _err(
                        "INVALID_ARGUMENT",
                        "picked_up_at must not be earlier than the assignment window_start_at",
                        "picked_up_at",
                    )
                )
            if picked_up > now:
                raise _Refusal(
                    _err("INVALID_ARGUMENT", "picked_up_at must not be later than current_time", "picked_up_at")
                )
            _check_cycle(picked_up, "picked_up_at")

            location = wire.vault_id if assignment.reference_type == "DISPATCH" else wire.branch_id
            exceptions = self._pickup_exception_codes(
                assignment.reference_type, wire, observed_bag_count, observed_seal_number, seal_integrity
            )
            record_id = self._allocate(state, "PUC", "pickup_seq", state.pickup_custody_records)
            row = PickupCustodyRecord(
                custody_record_id=record_id,
                version=1,
                predecessor_version=None,
                assignment_id=assignment.assignment_id,
                reference_type=assignment.reference_type,
                reference_id=assignment.reference_id,
                reference_version=assignment.reference_version,
                pickup_location_id=location,
                truck_id=assignment.truck_id,
                guard_ids=list(assignment.guard_ids),
                picked_up_at=_fmt_instant(picked_up),
                observed_bag_count=observed_bag_count,
                observed_seal_number=observed_seal_number,
                seal_integrity=seal_integrity,
                counterparty_signer=counterparty_signer,
                receipt_reference=receipt_reference,
                exception_codes=exceptions,
                status="RECORDED",
                void_reason=None,
                voided_at=None,
            )
            state.pickup_custody_records[self._row_key(record_id, 1)] = row
            self.config = state
            return {"pickup_custody_record": _pickup_custody_view(row, True)}
        except _Refusal as refusal:
            return refusal.payload
        except ValidationError as exc:
            return _err("INVALID_ARGUMENT", exc.errors()[0].get("msg", "invalid pickup custody record"), None)

    @tool
    def amend_pickup_custody(
        self,
        custody_record_id: str,
        base_version: int,
        action: Literal["CORRECT", "VOID"],
        picked_up_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        observed_bag_count: Optional[int] = None,
        observed_seal_number: Optional[str] = None,
        seal_integrity: Optional[Literal["INTACT", "BROKEN", "MISSING", "UNREADABLE"]] = None,
        counterparty_signer: Optional[str] = None,
        receipt_reference: Optional[str] = None,
        reference_version: Optional[int] = None,
        void_reason: Optional[str] = None,
    ) -> dict:
        """Correct or void a pickup custody record as a new local version, preserving prior audit before delivery custody exists.

        Args:
            custody_record_id: Pickup custody record ID from record_pickup_custody or list_pickup_custody_records.
            base_version: Current local version being replaced; must match the highest version.
            action: CORRECT to record a new RECORDED version, VOID to record a VOID version.
            picked_up_at: Optional replacement pickup instant, at or after the assignment window start and not after current_time.
            observed_bag_count: Optional replacement observed bag count, stored exactly.
            observed_seal_number: Optional replacement observed seal string, stored exactly.
            seal_integrity: Optional replacement integrity: INTACT, BROKEN, MISSING or UNREADABLE.
            counterparty_signer: Optional replacement signer.
            receipt_reference: Optional replacement receipt reference.
            reference_version: Optional current authorizing wire version to repin to; observed seal and bag evidence must match it.
            void_reason: Required when action is VOID.

        Returns:
            {"pickup_custody_record": {...}} for the new local version, or a refusal envelope; a correction is refused once live delivery custody exists and state is unchanged on refusal.
        """
        try:
            _require_str(custody_record_id, "custody_record_id")
            _require_int(base_version, "base_version", 1)
            _require_enum(action, "action", ("CORRECT", "VOID"))
            if void_reason is not None:
                _require_str(void_reason, "void_reason")
            if picked_up_at is not None:
                _require_str(picked_up_at, "picked_up_at")
            if observed_bag_count is not None:
                _require_int(observed_bag_count, "observed_bag_count", 0)
            if observed_seal_number is not None:
                _require_str(observed_seal_number, "observed_seal_number")
            if seal_integrity is not None:
                _require_enum(seal_integrity, "seal_integrity", SEAL_INTEGRITY_VALUES)
            if counterparty_signer is not None:
                _require_str(counterparty_signer, "counterparty_signer")
            if receipt_reference is not None:
                _require_str(receipt_reference, "receipt_reference")
            if reference_version is not None:
                _require_int(reference_version, "reference_version", 1)

            state = self.config.model_copy(deep=True)
            now = self._now(state)
            record = self._current_row(
                state.pickup_custody_records, "custody_record_id", custody_record_id
            )
            if record is None:
                raise _Refusal(_err("NOT_FOUND", "no pickup custody record with this ID", "custody_record_id"))
            if record.version != base_version:
                raise _Refusal(
                    _err(
                        "INVALID_STATE",
                        f"base_version must equal the current version {record.version}",
                        "base_version",
                    )
                )
            if record.status == "VOID":
                raise _Refusal(
                    _err("INVALID_STATE", "pickup custody record is already void", "custody_record_id")
                )
            live_delivery = self._live_delivery_for_pickup(state, custody_record_id)
            if live_delivery is not None:
                raise _Refusal(
                    _err(
                        "INVALID_STATE",
                        "pickup custody cannot be amended after live delivery custody exists; correct the delivery custody instead",
                        "custody_record_id",
                    )
                )
            assignment = state.run_assignments.get(record.assignment_id)

            if action == "VOID":
                if not void_reason:
                    raise _Refusal(
                        _err("INVALID_ARGUMENT", "void_reason is required when action is VOID", "void_reason")
                    )
                new_row = record.model_copy(
                    update={
                        "version": record.version + 1,
                        "predecessor_version": record.version,
                        "status": "VOID",
                        "void_reason": void_reason,
                        "voided_at": self._now_str(state),
                    }
                )
                state.pickup_custody_records[self._row_key(custody_record_id, new_row.version)] = new_row
                if assignment is not None and assignment.status == "ASSIGNED":
                    assignment.status = "CANCELLED"
                    assignment.cancellation_reason = "PICKUP_VOIDED"
                    assignment.cancelled_at = self._now_str(state)
                self.config = state
                return {"pickup_custody_record": _pickup_custody_view(new_row, True)}

            # CORRECT
            target_version = record.reference_version
            if reference_version is not None:
                wire = self._wire_at(state, record.reference_type, record.reference_id, reference_version)
                if wire is None:
                    raise _Refusal(
                        _err(
                            "NOT_FOUND",
                            f"no {record.reference_type} wire record {record.reference_id} version {reference_version}",
                            "reference_version",
                        )
                    )
                current_wire = self._current_wire(state, record.reference_type, record.reference_id)
                if current_wire is None or current_wire.version != reference_version:
                    raise _Refusal(
                        _err("INVALID_STATE", "reference_version must be the current version", "reference_version")
                    )
                if not self._wire_effective(record.reference_type, wire):
                    raise _Refusal(
                        _err(
                            "INVALID_STATE",
                            f"status {wire.status} does not authorize repinning to this version",
                            "reference_version",
                        )
                    )
                target_version = reference_version

            wire = self._wire_at(state, record.reference_type, record.reference_id, target_version)
            if wire is None:
                raise _Refusal(
                    _err("NOT_FOUND", "the pinned authorizing wire version is not imported", "reference_version")
                )
            if not self._wire_effective(record.reference_type, wire):
                raise _Refusal(
                    _err(
                        "INVALID_STATE",
                        f"authorizing version status is {wire.status}; pickup is not authorized",
                        "reference_version",
                    )
                )

            new_bag = observed_bag_count if observed_bag_count is not None else record.observed_bag_count
            new_seal = (
                observed_seal_number if observed_seal_number is not None else record.observed_seal_number
            )
            new_integrity = seal_integrity if seal_integrity is not None else record.seal_integrity
            new_signer = (
                counterparty_signer if counterparty_signer is not None else record.counterparty_signer
            )
            new_receipt = (
                receipt_reference if receipt_reference is not None else record.receipt_reference
            )
            new_picked_up = (
                _parse_instant(picked_up_at, "picked_up_at")
                if picked_up_at is not None
                else _parse_instant(record.picked_up_at, "picked_up_at")
            )

            if reference_version is not None:
                if new_bag != wire.bag_count or (
                    record.reference_type == "DISPATCH" and new_seal != wire.seal_number
                ):
                    raise _Refusal(
                        _err(
                            "REFERENCE_MISMATCH",
                            "observed seal and bag evidence must match the version being repinned to",
                            "reference_version",
                        )
                    )

            if assignment is not None:
                window_start = _parse_instant(assignment.window_start_at, "window_start_at")
                if new_picked_up < window_start:
                    raise _Refusal(
                        _err(
                            "INVALID_ARGUMENT",
                            "picked_up_at must not be earlier than the assignment window_start_at",
                            "picked_up_at",
                        )
                    )
            if new_picked_up > now:
                raise _Refusal(
                    _err("INVALID_ARGUMENT", "picked_up_at must not be later than current_time", "picked_up_at")
                )
            _check_cycle(new_picked_up, "picked_up_at")

            exceptions = self._pickup_exception_codes(
                record.reference_type, wire, new_bag, new_seal, new_integrity
            )
            new_row = PickupCustodyRecord(
                custody_record_id=record.custody_record_id,
                version=record.version + 1,
                predecessor_version=record.version,
                assignment_id=record.assignment_id,
                reference_type=record.reference_type,
                reference_id=record.reference_id,
                reference_version=target_version,
                pickup_location_id=wire.vault_id if record.reference_type == "DISPATCH" else wire.branch_id,
                truck_id=record.truck_id,
                guard_ids=list(record.guard_ids),
                picked_up_at=_fmt_instant(new_picked_up),
                observed_bag_count=new_bag,
                observed_seal_number=new_seal,
                seal_integrity=new_integrity,
                counterparty_signer=new_signer,
                receipt_reference=new_receipt,
                exception_codes=exceptions,
                status="RECORDED",
                void_reason=None,
                voided_at=None,
            )
            state.pickup_custody_records[self._row_key(custody_record_id, new_row.version)] = new_row
            if reference_version is not None and assignment is not None and assignment.status == "ASSIGNED":
                assignment.reference_version = reference_version
            self.config = state
            return {"pickup_custody_record": _pickup_custody_view(new_row, True)}
        except _Refusal as refusal:
            return refusal.payload
        except ValidationError as exc:
            return _err("INVALID_ARGUMENT", exc.errors()[0].get("msg", "invalid pickup custody record"), None)

    # ========================================================== delivery custody
    @tool
    def record_delivery_custody(
        self,
        pickup_custody_id: str,
        pickup_custody_version: int,
        destination_id: str,
        delivered_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        observed_seal_number: str,
        observed_bag_count: int,
        seal_integrity: Literal["INTACT", "BROKEN", "MISSING", "UNREADABLE"],
        counterparty_signer: str,
        receipt_reference: str,
        destination_reported_amount_cents: Optional[int] = None,
    ) -> dict:
        """Record destination-side signed delivery custody for a live pickup, deriving discrepancy and exceptions from pinned evidence.

        Args:
            pickup_custody_id: Live pickup custody record ID from record_pickup_custody or list_pickup_custody_records.
            pickup_custody_version: Exact current pickup custody version.
            destination_id: For DISPATCH must equal the pinned dispatch destination_id; for DEPOSIT_PICKUP must be VLT-SAG-01.
            delivered_at: Timezone-aware ISO 8601 delivery instant, at or after the pickup instant and not after current_time.
            observed_seal_number: Exact seal string observed at delivery.
            observed_bag_count: Bag count observed at delivery; stored exactly.
            seal_integrity: INTACT, BROKEN, MISSING or UNREADABLE.
            counterparty_signer: Signer who accepted custody at the destination.
            receipt_reference: Signed receipt or manifest reference.
            destination_reported_amount_cents: Required integer USD cents for DISPATCH; omitted or null for DEPOSIT_PICKUP.

        Returns:
            {"delivery_custody_record": {...}} version 1 RECORDED with discrepancy_amount_cents and exception_codes; the linked assignment becomes COMPLETED. Refusals leave state unchanged.
        """
        try:
            _require_str(pickup_custody_id, "pickup_custody_id")
            _require_int(pickup_custody_version, "pickup_custody_version", 1)
            _require_str(destination_id, "destination_id")
            _require_str(observed_seal_number, "observed_seal_number")
            _require_int(observed_bag_count, "observed_bag_count", 0)
            _require_enum(seal_integrity, "seal_integrity", SEAL_INTEGRITY_VALUES)
            _require_str(counterparty_signer, "counterparty_signer")
            _require_str(receipt_reference, "receipt_reference")
            if destination_reported_amount_cents is not None:
                _require_int(destination_reported_amount_cents, "destination_reported_amount_cents", 0)
            delivered = _parse_instant(delivered_at, "delivered_at")

            state = self.config.model_copy(deep=True)
            now = self._now(state)
            pickup = state.pickup_custody_records.get(
                self._row_key(pickup_custody_id, pickup_custody_version)
            )
            if pickup is None:
                raise _Refusal(
                    _err("NOT_FOUND", "no pickup custody record at this ID and version", "pickup_custody_id")
                )
            current_pickup = self._current_row(
                state.pickup_custody_records, "custody_record_id", pickup_custody_id
            )
            if current_pickup is None or current_pickup.version != pickup_custody_version:
                raise _Refusal(
                    _err("INVALID_STATE", "pickup_custody_version is not the current pickup version", "pickup_custody_version")
                )
            if pickup.status != "RECORDED":
                raise _Refusal(
                    _err("INVALID_STATE", "delivery custody requires a current recorded pickup", "pickup_custody_id")
                )
            wire = self._wire_at(state, pickup.reference_type, pickup.reference_id, pickup.reference_version)
            if wire is None:
                raise _Refusal(
                    _err("NOT_FOUND", "the pinned authorizing wire version is not imported", "pickup_custody_id")
                )
            current_wire = self._current_wire(state, pickup.reference_type, pickup.reference_id)
            if current_wire is None or current_wire.version != pickup.reference_version:
                raise _Refusal(
                    _err(
                        "INVALID_STATE",
                        "the pinned authorizing version is superseded; delivery requires a current version",
                        "pickup_custody_id",
                    )
                )
            if not self._wire_effective(pickup.reference_type, wire):
                raise _Refusal(
                    _err(
                        "INVALID_STATE",
                        f"authorizing version status is {wire.status}; delivery is not authorized",
                        "pickup_custody_id",
                    )
                )
            live = self._live_delivery_for_pickup(state, pickup_custody_id)
            if live is not None:
                raise _Refusal(
                    _err(
                        "INVALID_STATE",
                        "delivery custody already recorded for this pickup; amend or void that record instead",
                        "pickup_custody_id",
                    )
                )

            if pickup.reference_type == "DISPATCH":
                if destination_id != wire.destination_id:
                    raise _Refusal(
                        _err(
                            "INVALID_ARGUMENT",
                            f"destination_id must be the pinned dispatch destination {wire.destination_id}",
                            "destination_id",
                        )
                    )
                if destination_reported_amount_cents is None:
                    raise _Refusal(
                        _err(
                            "INVALID_ARGUMENT",
                            "destination_reported_amount_cents is required for a dispatch delivery",
                            "destination_reported_amount_cents",
                        )
                    )
                discrepancy = destination_reported_amount_cents - wire.total_amount_cents
            else:
                if destination_id != "VLT-SAG-01":
                    raise _Refusal(
                        _err(
                            "INVALID_ARGUMENT",
                            "destination_id must be VLT-SAG-01 for a deposit pickup delivery",
                            "destination_id",
                        )
                    )
                if destination_reported_amount_cents is not None:
                    raise _Refusal(
                        _err(
                            "INVALID_ARGUMENT",
                            "destination_reported_amount_cents must be omitted or null for a deposit pickup delivery",
                            "destination_reported_amount_cents",
                        )
                    )
                discrepancy = None

            picked_up = _parse_instant(pickup.picked_up_at, "picked_up_at")
            if delivered < picked_up:
                raise _Refusal(
                    _err("INVALID_ARGUMENT", "delivered_at must not be earlier than the pickup instant", "delivered_at")
                )
            if delivered > now:
                raise _Refusal(
                    _err("INVALID_ARGUMENT", "delivered_at must not be later than current_time", "delivered_at")
                )
            _check_cycle(delivered, "delivered_at")

            exceptions = self._delivery_exception_codes(
                pickup, observed_seal_number, observed_bag_count, seal_integrity, discrepancy
            )
            record_id = self._allocate(state, "DLC", "delivery_seq", state.delivery_custody_records)
            row = DeliveryCustodyRecord(
                delivery_record_id=record_id,
                version=1,
                predecessor_version=None,
                pickup_record_id=pickup.custody_record_id,
                pickup_record_version=pickup.version,
                reference_type=pickup.reference_type,
                reference_id=pickup.reference_id,
                reference_version=pickup.reference_version,
                destination_id=destination_id,
                delivered_at=_fmt_instant(delivered),
                observed_seal_number=observed_seal_number,
                observed_bag_count=observed_bag_count,
                destination_reported_amount_cents=destination_reported_amount_cents,
                discrepancy_amount_cents=discrepancy,
                seal_integrity=seal_integrity,
                counterparty_signer=counterparty_signer,
                receipt_reference=receipt_reference,
                exception_codes=exceptions,
                status="RECORDED",
                void_reason=None,
                voided_at=None,
            )
            state.delivery_custody_records[self._row_key(record_id, 1)] = row
            assignment = state.run_assignments.get(pickup.assignment_id)
            if assignment is not None and assignment.status == "ASSIGNED":
                assignment.status = "COMPLETED"
                assignment.completed_at = _fmt_instant(delivered)
            self.config = state
            return {"delivery_custody_record": _delivery_custody_view(row, True)}
        except _Refusal as refusal:
            return refusal.payload
        except ValidationError as exc:
            return _err("INVALID_ARGUMENT", exc.errors()[0].get("msg", "invalid delivery custody record"), None)

    @tool
    def amend_delivery_custody(
        self,
        delivery_record_id: str,
        base_version: int,
        action: Literal["CORRECT", "VOID"],
        delivered_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        observed_seal_number: Optional[str] = None,
        observed_bag_count: Optional[int] = None,
        seal_integrity: Optional[Literal["INTACT", "BROKEN", "MISSING", "UNREADABLE"]] = None,
        destination_reported_amount_cents: Optional[int] = None,
        counterparty_signer: Optional[str] = None,
        receipt_reference: Optional[str] = None,
        void_reason: Optional[str] = None,
    ) -> dict:
        """Correct or void a delivery custody record as a new local version, preserving prior audit and enabling a corrected export.

        Args:
            delivery_record_id: Delivery custody record ID from record_delivery_custody or list_delivery_custody_records.
            base_version: Current local version being replaced; must match the highest version.
            action: CORRECT to record a new RECORDED version, VOID to record a VOID version.
            delivered_at: Optional replacement delivery instant, at or after the pickup instant and not after current_time.
            observed_seal_number: Optional replacement observed seal string, stored exactly.
            observed_bag_count: Optional replacement observed bag count, stored exactly.
            seal_integrity: Optional replacement integrity: INTACT, BROKEN, MISSING or UNREADABLE.
            destination_reported_amount_cents: Optional replacement destination-reported amount; required for DISPATCH and must be null for DEPOSIT_PICKUP.
            counterparty_signer: Optional replacement signer.
            receipt_reference: Optional replacement receipt reference.
            void_reason: Required when action is VOID.

        Returns:
            {"delivery_custody_record": {...}} for the new local version with recomputed discrepancy and exception_codes, or a refusal envelope; voiding returns the linked assignment to ASSIGNED.
        """
        try:
            _require_str(delivery_record_id, "delivery_record_id")
            _require_int(base_version, "base_version", 1)
            _require_enum(action, "action", ("CORRECT", "VOID"))
            if void_reason is not None:
                _require_str(void_reason, "void_reason")
            if delivered_at is not None:
                _require_str(delivered_at, "delivered_at")
            if observed_seal_number is not None:
                _require_str(observed_seal_number, "observed_seal_number")
            if observed_bag_count is not None:
                _require_int(observed_bag_count, "observed_bag_count", 0)
            if seal_integrity is not None:
                _require_enum(seal_integrity, "seal_integrity", SEAL_INTEGRITY_VALUES)
            if destination_reported_amount_cents is not None:
                _require_int(destination_reported_amount_cents, "destination_reported_amount_cents", 0)
            if counterparty_signer is not None:
                _require_str(counterparty_signer, "counterparty_signer")
            if receipt_reference is not None:
                _require_str(receipt_reference, "receipt_reference")

            state = self.config.model_copy(deep=True)
            now = self._now(state)
            record = self._current_row(
                state.delivery_custody_records, "delivery_record_id", delivery_record_id
            )
            if record is None:
                raise _Refusal(_err("NOT_FOUND", "no delivery custody record with this ID", "delivery_record_id"))
            if record.version != base_version:
                raise _Refusal(
                    _err(
                        "INVALID_STATE",
                        f"base_version must equal the current version {record.version}",
                        "base_version",
                    )
                )
            if record.status == "VOID":
                raise _Refusal(
                    _err("INVALID_STATE", "delivery custody already voided", "delivery_record_id")
                )
            pickup = self._current_row(
                state.pickup_custody_records, "custody_record_id", record.pickup_record_id
            )
            assignment = state.run_assignments.get(pickup.assignment_id) if pickup is not None else None

            if action == "VOID":
                if not void_reason:
                    raise _Refusal(
                        _err("INVALID_ARGUMENT", "void_reason is required when action is VOID", "void_reason")
                    )
                new_row = record.model_copy(
                    update={
                        "version": record.version + 1,
                        "predecessor_version": record.version,
                        "status": "VOID",
                        "void_reason": void_reason,
                        "voided_at": self._now_str(state),
                    }
                )
                state.delivery_custody_records[self._row_key(delivery_record_id, new_row.version)] = new_row
                if assignment is not None and assignment.status == "COMPLETED":
                    others = [
                        row
                        for row in self._latest_records(
                            state.delivery_custody_records, "delivery_record_id"
                        )
                        if row.status == "RECORDED"
                        and row.pickup_record_id == record.pickup_record_id
                        and row.delivery_record_id != record.delivery_record_id
                    ]
                    if not others:
                        assignment.status = "ASSIGNED"
                        assignment.completed_at = None
                self.config = state
                return {"delivery_custody_record": _delivery_custody_view(new_row, True)}

            # CORRECT
            if pickup is None:
                raise _Refusal(
                    _err("NOT_FOUND", "the source pickup custody record is missing", "delivery_record_id")
                )
            if pickup.status != "RECORDED":
                raise _Refusal(
                    _err("INVALID_STATE", "delivery custody requires a current recorded pickup", "delivery_record_id")
                )
            if pickup.version != record.pickup_record_version:
                raise _Refusal(
                    _err(
                        "INVALID_STATE",
                        f"the source pickup has moved to version {pickup.version}; record a fresh delivery custody instead",
                        "delivery_record_id",
                    )
                )
            wire = self._wire_at(state, record.reference_type, record.reference_id, record.reference_version)
            if wire is None:
                raise _Refusal(
                    _err("NOT_FOUND", "the pinned authorizing wire version is not imported", "delivery_record_id")
                )

            new_seal = (
                observed_seal_number if observed_seal_number is not None else record.observed_seal_number
            )
            new_bag = observed_bag_count if observed_bag_count is not None else record.observed_bag_count
            new_integrity = seal_integrity if seal_integrity is not None else record.seal_integrity
            new_signer = (
                counterparty_signer if counterparty_signer is not None else record.counterparty_signer
            )
            new_receipt = receipt_reference if receipt_reference is not None else record.receipt_reference
            new_delivered = (
                _parse_instant(delivered_at, "delivered_at")
                if delivered_at is not None
                else _parse_instant(record.delivered_at, "delivered_at")
            )
            if record.reference_type == "DISPATCH":
                new_reported = (
                    destination_reported_amount_cents
                    if destination_reported_amount_cents is not None
                    else record.destination_reported_amount_cents
                )
                if new_reported is None:
                    raise _Refusal(
                        _err(
                            "INVALID_ARGUMENT",
                            "destination_reported_amount_cents is required for a dispatch delivery",
                            "destination_reported_amount_cents",
                        )
                    )
                new_discrepancy = new_reported - wire.total_amount_cents
            else:
                if destination_reported_amount_cents is not None:
                    raise _Refusal(
                        _err(
                            "INVALID_ARGUMENT",
                            "destination_reported_amount_cents must be null for a deposit pickup delivery",
                            "destination_reported_amount_cents",
                        )
                    )
                new_reported = None
                new_discrepancy = None

            picked_up = _parse_instant(pickup.picked_up_at, "picked_up_at")
            if new_delivered < picked_up:
                raise _Refusal(
                    _err("INVALID_ARGUMENT", "delivered_at must not be earlier than the pickup instant", "delivered_at")
                )
            if new_delivered > now:
                raise _Refusal(
                    _err("INVALID_ARGUMENT", "delivered_at must not be later than current_time", "delivered_at")
                )
            _check_cycle(new_delivered, "delivered_at")

            exceptions = self._delivery_exception_codes(
                pickup, new_seal, new_bag, new_integrity, new_discrepancy
            )
            new_row = DeliveryCustodyRecord(
                delivery_record_id=record.delivery_record_id,
                version=record.version + 1,
                predecessor_version=record.version,
                pickup_record_id=record.pickup_record_id,
                pickup_record_version=record.pickup_record_version,
                reference_type=record.reference_type,
                reference_id=record.reference_id,
                reference_version=record.reference_version,
                destination_id=record.destination_id,
                delivered_at=_fmt_instant(new_delivered),
                observed_seal_number=new_seal,
                observed_bag_count=new_bag,
                destination_reported_amount_cents=new_reported,
                discrepancy_amount_cents=new_discrepancy,
                seal_integrity=new_integrity,
                counterparty_signer=new_signer,
                receipt_reference=new_receipt,
                exception_codes=exceptions,
                status="RECORDED",
                void_reason=None,
                voided_at=None,
            )
            state.delivery_custody_records[self._row_key(delivery_record_id, new_row.version)] = new_row
            self.config = state
            return {"delivery_custody_record": _delivery_custody_view(new_row, True)}
        except _Refusal as refusal:
            return refusal.payload
        except ValidationError as exc:
            return _err("INVALID_ARGUMENT", exc.errors()[0].get("msg", "invalid delivery custody record"), None)

    # =================================================================== exports
    @staticmethod
    def _confirmation_fields(dispatch: DispatchOrder, record: DeliveryCustodyRecord) -> dict:
        return {
            "dispatch_id": dispatch.dispatch_id,
            "dispatch_version": dispatch.version,
            "order_id": dispatch.order_id,
            "order_version": dispatch.order_version,
            "destination_type": dispatch.destination_type,
            "destination_id": dispatch.destination_id,
            "delivered_amount_cents": record.destination_reported_amount_cents or 0,
            "currency": dispatch.currency,
            "seal_number": record.observed_seal_number,
            "delivered_at": record.delivered_at,
            "discrepancy_amount_cents": record.discrepancy_amount_cents or 0,
        }

    @staticmethod
    def _confirmation_matches(row: DeliveryConfirmation, fields: dict) -> bool:
        return all(getattr(row, key) == value for key, value in fields.items())

    @staticmethod
    def _deposit_fields(pickup_request: DepositPickupRequest, record: DeliveryCustodyRecord) -> dict:
        return {
            "pickup_id": pickup_request.pickup_id,
            "pickup_version": pickup_request.version,
            "branch_id": pickup_request.branch_id,
            "bag_count": record.observed_bag_count,
            "declared_amount_cents": pickup_request.declared_amount_cents,
            "currency": pickup_request.currency,
            "seal_number": record.observed_seal_number,
            "delivered_at": record.delivered_at,
        }

    @staticmethod
    def _deposit_matches(row: DepositDelivery, fields: dict) -> bool:
        return all(getattr(row, key) == value for key, value in fields.items())

    @tool
    def export_delivery_confirmation(self, delivery_custody_id: str) -> dict:
        """Emit the versioned delivery-confirmation wire for a dispatch delivery to SaginawCommerce (BRANCH) or MeridianATM (ATM).

        Args:
            delivery_custody_id: Current delivery custody record ID from record_delivery_custody or list_delivery_custody_records.

        Returns:
            The flat wire object with confirmation_id, version, predecessor_version, dispatch_id and dispatch_version, order_id and order_version, destination, delivered_amount_cents, seal_number, delivered_at, discrepancy_amount_cents and status. Refusals carry an error code and leave state unchanged.
        """
        try:
            _require_str(delivery_custody_id, "delivery_custody_id")
            state = self.config.model_copy(deep=True)
            record = self._current_row(
                state.delivery_custody_records, "delivery_record_id", delivery_custody_id
            )
            if record is None:
                raise _Refusal(
                    _err("NOT_FOUND", "no delivery custody record with this ID", "delivery_custody_id")
                )
            if record.reference_type != "DISPATCH":
                raise _Refusal(
                    _err(
                        "INVALID_STATE",
                        "delivery custody is for a deposit pickup; use export_deposit_delivery",
                        "delivery_custody_id",
                    )
                )
            dispatch = state.dispatch_orders.get(
                self._row_key(record.reference_id, record.reference_version)
            )
            if dispatch is None:
                raise _Refusal(
                    _err("NOT_FOUND", "the pinned dispatch order version is not imported", "delivery_custody_id")
                )
            fields = self._confirmation_fields(dispatch, record)

            latest = None
            for row in state.delivery_confirmations.values():
                if row.dispatch_id == record.reference_id:
                    latest = row

            if record.status == "RECORDED":
                if latest is None or latest.status == "VOID":
                    confirmation_id = self._allocate(
                        state, "DEL", "confirmation_seq", state.delivery_confirmations
                    )
                    row = DeliveryConfirmation(
                        confirmation_id=confirmation_id,
                        version=1,
                        predecessor_version=None,
                        status="DELIVERED",
                        source_delivery_custody_id=delivery_custody_id,
                        source_delivery_custody_version=record.version,
                        **fields,
                    )
                else:
                    if (
                        latest.source_delivery_custody_id == delivery_custody_id
                        and latest.source_delivery_custody_version == record.version
                        and self._confirmation_matches(latest, fields)
                    ):
                        raise _Refusal(
                            _err(
                                "NO_CHANGE",
                                "current confirmation already reflects this delivery custody",
                                "delivery_custody_id",
                            )
                        )
                    row = DeliveryConfirmation(
                        confirmation_id=latest.confirmation_id,
                        version=latest.version + 1,
                        predecessor_version=latest.version,
                        status="CORRECTED",
                        source_delivery_custody_id=delivery_custody_id,
                        source_delivery_custody_version=record.version,
                        **fields,
                    )
            else:
                if latest is None:
                    raise _Refusal(
                        _err(
                            "NOTHING_TO_VOID",
                            "no delivery confirmation exists for this dispatch order",
                            "delivery_custody_id",
                        )
                    )
                if latest.status == "VOID":
                    raise _Refusal(
                        _err(
                            "NO_CHANGE",
                            "current confirmation is already void",
                            "delivery_custody_id",
                        )
                    )
                row = DeliveryConfirmation(
                    confirmation_id=latest.confirmation_id,
                    version=latest.version + 1,
                    predecessor_version=latest.version,
                    status="VOID",
                    source_delivery_custody_id=delivery_custody_id,
                    source_delivery_custody_version=record.version,
                    **fields,
                )

            state.delivery_confirmations[self._row_key(row.confirmation_id, row.version)] = row
            self.config = state
            return _confirmation_wire(row)
        except _Refusal as refusal:
            return refusal.payload
        except ValidationError as exc:
            return _err("INVALID_ARGUMENT", exc.errors()[0].get("msg", "invalid delivery confirmation"), None)

    @tool
    def export_deposit_delivery(self, delivery_custody_id: str) -> dict:
        """Emit the versioned deposit-delivery wire to SaginawCashCenter for a completed branch deposit delivery custody record.

        Args:
            delivery_custody_id: Current delivery custody record ID for a DEPOSIT_PICKUP reference.

        Returns:
            The flat wire object with deposit_delivery_id, version, predecessor_version, pickup_id and pickup_version, branch_id, bag_count, declared_amount_cents, currency, seal_number, delivered_at and status. Refusals carry an error code and leave state unchanged.
        """
        try:
            _require_str(delivery_custody_id, "delivery_custody_id")
            state = self.config.model_copy(deep=True)
            record = self._current_row(
                state.delivery_custody_records, "delivery_record_id", delivery_custody_id
            )
            if record is None:
                raise _Refusal(
                    _err("NOT_FOUND", "no delivery custody record with this ID", "delivery_custody_id")
                )
            if record.reference_type != "DEPOSIT_PICKUP":
                raise _Refusal(
                    _err(
                        "INVALID_STATE",
                        "delivery custody is for a dispatch order; use export_delivery_confirmation",
                        "delivery_custody_id",
                    )
                )
            pickup_request = state.deposit_pickup_requests.get(
                self._row_key(record.reference_id, record.reference_version)
            )
            if pickup_request is None:
                raise _Refusal(
                    _err(
                        "NOT_FOUND",
                        "the pinned deposit pickup request version is not imported",
                        "delivery_custody_id",
                    )
                )
            fields = self._deposit_fields(pickup_request, record)

            latest = None
            for row in state.deposit_deliveries.values():
                if row.pickup_id == record.reference_id:
                    latest = row

            if record.status == "RECORDED":
                if latest is None or latest.status == "VOID":
                    delivery_id = self._allocate(
                        state, "DEPDEL", "deposit_delivery_seq", state.deposit_deliveries
                    )
                    row = DepositDelivery(
                        deposit_delivery_id=delivery_id,
                        version=1,
                        predecessor_version=None,
                        status="DELIVERED",
                        source_delivery_custody_id=delivery_custody_id,
                        source_delivery_custody_version=record.version,
                        **fields,
                    )
                else:
                    if (
                        latest.source_delivery_custody_id == delivery_custody_id
                        and latest.source_delivery_custody_version == record.version
                        and self._deposit_matches(latest, fields)
                    ):
                        raise _Refusal(
                            _err(
                                "NO_CHANGE",
                                "current deposit delivery already reflects this delivery custody",
                                "delivery_custody_id",
                            )
                        )
                    row = DepositDelivery(
                        deposit_delivery_id=latest.deposit_delivery_id,
                        version=latest.version + 1,
                        predecessor_version=latest.version,
                        status="CORRECTED",
                        source_delivery_custody_id=delivery_custody_id,
                        source_delivery_custody_version=record.version,
                        **fields,
                    )
            else:
                if latest is None:
                    raise _Refusal(
                        _err(
                            "NOTHING_TO_VOID",
                            "no deposit delivery exists for this pickup request",
                            "delivery_custody_id",
                        )
                    )
                if latest.status == "VOID":
                    raise _Refusal(
                        _err("NO_CHANGE", "current deposit delivery is already void", "delivery_custody_id")
                    )
                row = DepositDelivery(
                    deposit_delivery_id=latest.deposit_delivery_id,
                    version=latest.version + 1,
                    predecessor_version=latest.version,
                    status="VOID",
                    source_delivery_custody_id=delivery_custody_id,
                    source_delivery_custody_version=record.version,
                    **fields,
                )

            state.deposit_deliveries[self._row_key(row.deposit_delivery_id, row.version)] = row
            self.config = state
            return _deposit_delivery_wire(row)
        except _Refusal as refusal:
            return refusal.payload
        except ValidationError as exc:
            return _err("INVALID_ARGUMENT", exc.errors()[0].get("msg", "invalid deposit delivery"), None)

    # ==================================================================== reads
    @tool
    def list_dispatch_orders(
        self,
        dispatch_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[Literal["READY", "CORRECTED", "CANCELLED"]] = None,
        destination_type: Optional[Literal["BRANCH", "ATM"]] = None,
        destination_id: Optional[str] = None,
        current_only: bool = False,
        offset: int = 0,
        limit: int = 50,
    ) -> dict:
        """List imported dispatch-order versions with every wire field, for discovery and currentness checks.

        Args:
            dispatch_id: Optional exact dispatch ID filter.
            version: Optional exact version filter.
            status: Optional READY, CORRECTED or CANCELLED filter.
            destination_type: Optional BRANCH or ATM filter.
            destination_id: Optional exact destination ID filter.
            current_only: When true return only the highest version of each dispatch_id.
            offset: Paging offset, zero based.
            limit: Page size, between 1 and 200.

        Returns:
            {"dispatch_orders": [...]} rows with all wire fields plus current, and total, offset and limit for paging; invalid paging returns an INVALID_ARGUMENT envelope.
        """
        try:
            _require_bool(current_only, "current_only")
            self._validate_page(offset, limit)
            if version is not None:
                _require_int(version, "version", 1)
            if status is not None:
                _require_enum(status, "status", ("READY", "CORRECTED", "CANCELLED"))
            if destination_type is not None:
                _require_enum(destination_type, "destination_type", ("BRANCH", "ATM"))
            if dispatch_id is not None:
                _require_str(dispatch_id, "dispatch_id")
            if destination_id is not None:
                _require_str(destination_id, "destination_id")
            rows = list(self.config.dispatch_orders.values())
            current_versions = self._current_versions(rows, "dispatch_id")
            selected = []
            for row in sorted(rows, key=lambda item: (item.dispatch_id, item.version)):
                if dispatch_id is not None and row.dispatch_id != dispatch_id:
                    continue
                if version is not None and row.version != version:
                    continue
                if status is not None and row.status != status:
                    continue
                if destination_type is not None and row.destination_type != destination_type:
                    continue
                if destination_id is not None and row.destination_id != destination_id:
                    continue
                is_current = current_versions.get(row.dispatch_id) == row.version
                if current_only and not is_current:
                    continue
                selected.append(_dispatch_view(row, is_current))
            page = selected[offset : offset + limit]
            return {
                "dispatch_orders": page,
                "total": len(selected),
                "offset": offset,
                "limit": limit,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_deposit_pickup_requests(
        self,
        pickup_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[Literal["REQUESTED", "CANCELLED"]] = None,
        branch_id: Optional[str] = None,
        current_only: bool = False,
        offset: int = 0,
        limit: int = 50,
    ) -> dict:
        """List imported deposit pickup request versions with every wire field, for discovery and verification.

        Args:
            pickup_id: Optional exact pickup ID filter.
            version: Optional exact version filter.
            status: Optional REQUESTED or CANCELLED filter.
            branch_id: Optional exact branch ID filter.
            current_only: When true return only the highest version of each pickup_id.
            offset: Paging offset, zero based.
            limit: Page size, between 1 and 200.

        Returns:
            {"deposit_pickup_requests": [...]} rows with all wire fields plus current, and total, offset and limit for paging; invalid paging returns an INVALID_ARGUMENT envelope.
        """
        try:
            _require_bool(current_only, "current_only")
            self._validate_page(offset, limit)
            if version is not None:
                _require_int(version, "version", 1)
            if status is not None:
                _require_enum(status, "status", ("REQUESTED", "CANCELLED"))
            if pickup_id is not None:
                _require_str(pickup_id, "pickup_id")
            if branch_id is not None:
                _require_str(branch_id, "branch_id")
            rows = list(self.config.deposit_pickup_requests.values())
            current_versions = self._current_versions(rows, "pickup_id")
            selected = []
            for row in sorted(rows, key=lambda item: (item.pickup_id, item.version)):
                if pickup_id is not None and row.pickup_id != pickup_id:
                    continue
                if version is not None and row.version != version:
                    continue
                if status is not None and row.status != status:
                    continue
                if branch_id is not None and row.branch_id != branch_id:
                    continue
                is_current = current_versions.get(row.pickup_id) == row.version
                if current_only and not is_current:
                    continue
                selected.append(_pickup_request_view(row, is_current))
            page = selected[offset : offset + limit]
            return {
                "deposit_pickup_requests": page,
                "total": len(selected),
                "offset": offset,
                "limit": limit,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_run_assignments(
        self,
        assignment_id: Optional[str] = None,
        reference_type: Optional[Literal["DISPATCH", "DEPOSIT_PICKUP"]] = None,
        reference_id: Optional[str] = None,
        reference_version: Optional[int] = None,
        truck_id: Optional[str] = None,
        guard_id: Optional[str] = None,
        status: Optional[Literal["ASSIGNED", "CANCELLED", "COMPLETED"]] = None,
        offset: int = 0,
        limit: int = 50,
    ) -> dict:
        """List local run assignments with truck, guards, pinned wire version, window and cancellation details.

        Args:
            assignment_id: Optional exact assignment ID filter.
            reference_type: Optional DISPATCH or DEPOSIT_PICKUP filter.
            reference_id: Optional exact dispatch_id or pickup_id filter.
            reference_version: Optional exact pinned wire version filter.
            truck_id: Optional exact truck ID filter.
            guard_id: Optional guard ID that must be present in guard_ids.
            status: Optional ASSIGNED, CANCELLED or COMPLETED filter.
            offset: Paging offset, zero based.
            limit: Page size, between 1 and 200.

        Returns:
            {"assignments": [...]} rows with all assignment fields, and total, offset and limit for paging; invalid paging returns an INVALID_ARGUMENT envelope.
        """
        try:
            self._validate_page(offset, limit)
            if reference_version is not None:
                _require_int(reference_version, "reference_version", 1)
            if reference_type is not None:
                _require_enum(reference_type, "reference_type", ("DISPATCH", "DEPOSIT_PICKUP"))
            if status is not None:
                _require_enum(status, "status", ("ASSIGNED", "CANCELLED", "COMPLETED"))
            for value, field in (
                (assignment_id, "assignment_id"),
                (reference_id, "reference_id"),
                (truck_id, "truck_id"),
                (guard_id, "guard_id"),
            ):
                if value is not None:
                    _require_str(value, field)
            selected = []
            for row in sorted(self.config.run_assignments.values(), key=lambda item: item.assignment_id):
                if assignment_id is not None and row.assignment_id != assignment_id:
                    continue
                if reference_type is not None and row.reference_type != reference_type:
                    continue
                if reference_id is not None and row.reference_id != reference_id:
                    continue
                if reference_version is not None and row.reference_version != reference_version:
                    continue
                if truck_id is not None and row.truck_id != truck_id:
                    continue
                if guard_id is not None and guard_id not in row.guard_ids:
                    continue
                if status is not None and row.status != status:
                    continue
                selected.append(_assignment_view(row))
            page = selected[offset : offset + limit]
            return {
                "assignments": page,
                "total": len(selected),
                "offset": offset,
                "limit": limit,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_pickup_custody_records(
        self,
        custody_record_id: Optional[str] = None,
        assignment_id: Optional[str] = None,
        reference_type: Optional[Literal["DISPATCH", "DEPOSIT_PICKUP"]] = None,
        reference_id: Optional[str] = None,
        reference_version: Optional[int] = None,
        status: Optional[Literal["RECORDED", "VOID"]] = None,
        current_only: bool = False,
        offset: int = 0,
        limit: int = 50,
    ) -> dict:
        """List pickup custody record versions with observed seal, observed bag count, signer, exceptions and void details.

        Args:
            custody_record_id: Optional exact custody record ID filter.
            assignment_id: Optional exact assignment ID filter.
            reference_type: Optional DISPATCH or DEPOSIT_PICKUP filter.
            reference_id: Optional exact dispatch_id or pickup_id filter.
            reference_version: Optional exact pinned wire version filter.
            status: Optional RECORDED or VOID filter.
            current_only: When true return only the highest local version of each custody record.
            offset: Paging offset, zero based.
            limit: Page size, between 1 and 200.

        Returns:
            {"pickup_custody_records": [...]} rows with all record fields plus current, and total, offset and limit for paging; invalid paging returns an INVALID_ARGUMENT envelope.
        """
        try:
            _require_bool(current_only, "current_only")
            self._validate_page(offset, limit)
            if reference_version is not None:
                _require_int(reference_version, "reference_version", 1)
            if reference_type is not None:
                _require_enum(reference_type, "reference_type", ("DISPATCH", "DEPOSIT_PICKUP"))
            if status is not None:
                _require_enum(status, "status", ("RECORDED", "VOID"))
            for value, field in (
                (custody_record_id, "custody_record_id"),
                (assignment_id, "assignment_id"),
                (reference_id, "reference_id"),
            ):
                if value is not None:
                    _require_str(value, field)
            rows = list(self.config.pickup_custody_records.values())
            current_versions = self._current_versions(rows, "custody_record_id")
            selected = []
            for row in sorted(rows, key=lambda item: (item.custody_record_id, item.version)):
                if custody_record_id is not None and row.custody_record_id != custody_record_id:
                    continue
                if assignment_id is not None and row.assignment_id != assignment_id:
                    continue
                if reference_type is not None and row.reference_type != reference_type:
                    continue
                if reference_id is not None and row.reference_id != reference_id:
                    continue
                if reference_version is not None and row.reference_version != reference_version:
                    continue
                if status is not None and row.status != status:
                    continue
                is_current = current_versions.get(row.custody_record_id) == row.version
                if current_only and not is_current:
                    continue
                selected.append(_pickup_custody_view(row, is_current))
            page = selected[offset : offset + limit]
            return {
                "pickup_custody_records": page,
                "total": len(selected),
                "offset": offset,
                "limit": limit,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_delivery_custody_records(
        self,
        delivery_record_id: Optional[str] = None,
        pickup_record_id: Optional[str] = None,
        reference_type: Optional[Literal["DISPATCH", "DEPOSIT_PICKUP"]] = None,
        reference_id: Optional[str] = None,
        reference_version: Optional[int] = None,
        status: Optional[Literal["RECORDED", "VOID"]] = None,
        current_only: bool = False,
        offset: int = 0,
        limit: int = 50,
    ) -> dict:
        """List delivery custody record versions with destination, observed seal and bag count, discrepancy, exceptions and void details.

        Args:
            delivery_record_id: Optional exact delivery record ID filter.
            pickup_record_id: Optional exact source pickup record ID filter.
            reference_type: Optional DISPATCH or DEPOSIT_PICKUP filter.
            reference_id: Optional exact dispatch_id or pickup_id filter.
            reference_version: Optional exact pinned wire version filter.
            status: Optional RECORDED or VOID filter.
            current_only: When true return only the highest local version of each delivery record.
            offset: Paging offset, zero based.
            limit: Page size, between 1 and 200.

        Returns:
            {"delivery_custody_records": [...]} rows with all record fields plus current, and total, offset and limit for paging; invalid paging returns an INVALID_ARGUMENT envelope.
        """
        try:
            _require_bool(current_only, "current_only")
            self._validate_page(offset, limit)
            if reference_version is not None:
                _require_int(reference_version, "reference_version", 1)
            if reference_type is not None:
                _require_enum(reference_type, "reference_type", ("DISPATCH", "DEPOSIT_PICKUP"))
            if status is not None:
                _require_enum(status, "status", ("RECORDED", "VOID"))
            for value, field in (
                (delivery_record_id, "delivery_record_id"),
                (pickup_record_id, "pickup_record_id"),
                (reference_id, "reference_id"),
            ):
                if value is not None:
                    _require_str(value, field)
            rows = list(self.config.delivery_custody_records.values())
            current_versions = self._current_versions(rows, "delivery_record_id")
            selected = []
            for row in sorted(rows, key=lambda item: (item.delivery_record_id, item.version)):
                if delivery_record_id is not None and row.delivery_record_id != delivery_record_id:
                    continue
                if pickup_record_id is not None and row.pickup_record_id != pickup_record_id:
                    continue
                if reference_type is not None and row.reference_type != reference_type:
                    continue
                if reference_id is not None and row.reference_id != reference_id:
                    continue
                if reference_version is not None and row.reference_version != reference_version:
                    continue
                if status is not None and row.status != status:
                    continue
                is_current = current_versions.get(row.delivery_record_id) == row.version
                if current_only and not is_current:
                    continue
                selected.append(_delivery_custody_view(row, is_current))
            page = selected[offset : offset + limit]
            return {
                "delivery_custody_records": page,
                "total": len(selected),
                "offset": offset,
                "limit": limit,
            }
        except _Refusal as refusal:
            return refusal.payload

    def _confirmation_stale(self, row: DeliveryConfirmation) -> bool:
        source = self._current_row(
            self.config.delivery_custody_records, "delivery_record_id", row.source_delivery_custody_id
        )
        if source is None:
            return True
        if source.version != row.source_delivery_custody_version:
            return True
        if row.status != "VOID" and source.status == "VOID":
            return True
        return False

    def _deposit_delivery_stale(self, row: DepositDelivery) -> bool:
        source = self._current_row(
            self.config.delivery_custody_records, "delivery_record_id", row.source_delivery_custody_id
        )
        if source is None:
            return True
        if source.version != row.source_delivery_custody_version:
            return True
        if row.status != "VOID" and source.status == "VOID":
            return True
        return False

    @tool
    def list_delivery_confirmations(
        self,
        confirmation_id: Optional[str] = None,
        dispatch_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[Literal["DELIVERED", "CORRECTED", "VOID"]] = None,
        destination_type: Optional[Literal["BRANCH", "ATM"]] = None,
        destination_id: Optional[str] = None,
        current_only: bool = False,
        offset: int = 0,
        limit: int = 50,
    ) -> dict:
        """List exported delivery confirmation versions with every wire field plus derived current and stale flags.

        Args:
            confirmation_id: Optional exact confirmation ID filter.
            dispatch_id: Optional exact dispatch ID filter.
            version: Optional exact confirmation version filter.
            status: Optional DELIVERED, CORRECTED or VOID filter.
            destination_type: Optional BRANCH or ATM filter.
            destination_id: Optional exact destination ID filter.
            current_only: When true return only the highest version of each confirmation_id.
            offset: Paging offset, zero based.
            limit: Page size, between 1 and 200.

        Returns:
            {"delivery_confirmations": [...]} rows with all wire fields plus current and stale, and total, offset and limit for paging; invalid paging returns an INVALID_ARGUMENT envelope.
        """
        try:
            _require_bool(current_only, "current_only")
            self._validate_page(offset, limit)
            if version is not None:
                _require_int(version, "version", 1)
            if status is not None:
                _require_enum(status, "status", ("DELIVERED", "CORRECTED", "VOID"))
            if destination_type is not None:
                _require_enum(destination_type, "destination_type", ("BRANCH", "ATM"))
            for value, field in (
                (confirmation_id, "confirmation_id"),
                (dispatch_id, "dispatch_id"),
                (destination_id, "destination_id"),
            ):
                if value is not None:
                    _require_str(value, field)
            rows = list(self.config.delivery_confirmations.values())
            current_versions = self._current_versions(rows, "confirmation_id")
            selected = []
            for row in sorted(rows, key=lambda item: (item.confirmation_id, item.version)):
                if confirmation_id is not None and row.confirmation_id != confirmation_id:
                    continue
                if dispatch_id is not None and row.dispatch_id != dispatch_id:
                    continue
                if version is not None and row.version != version:
                    continue
                if status is not None and row.status != status:
                    continue
                if destination_type is not None and row.destination_type != destination_type:
                    continue
                if destination_id is not None and row.destination_id != destination_id:
                    continue
                is_current = current_versions.get(row.confirmation_id) == row.version
                if current_only and not is_current:
                    continue
                view = _confirmation_wire(row)
                view["current"] = is_current
                view["stale"] = self._confirmation_stale(row)
                selected.append(view)
            page = selected[offset : offset + limit]
            return {
                "delivery_confirmations": page,
                "total": len(selected),
                "offset": offset,
                "limit": limit,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_deposit_deliveries(
        self,
        deposit_delivery_id: Optional[str] = None,
        pickup_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[Literal["DELIVERED", "CORRECTED", "VOID"]] = None,
        current_only: bool = False,
        offset: int = 0,
        limit: int = 50,
    ) -> dict:
        """List exported deposit delivery versions with every wire field plus derived current and stale flags.

        Args:
            deposit_delivery_id: Optional exact deposit delivery ID filter.
            pickup_id: Optional exact pickup ID filter.
            version: Optional exact deposit delivery version filter.
            status: Optional DELIVERED, CORRECTED or VOID filter.
            current_only: When true return only the highest version of each deposit_delivery_id.
            offset: Paging offset, zero based.
            limit: Page size, between 1 and 200.

        Returns:
            {"deposit_deliveries": [...]} rows with all wire fields plus current and stale, and total, offset and limit for paging; invalid paging returns an INVALID_ARGUMENT envelope.
        """
        try:
            _require_bool(current_only, "current_only")
            self._validate_page(offset, limit)
            if version is not None:
                _require_int(version, "version", 1)
            if status is not None:
                _require_enum(status, "status", ("DELIVERED", "CORRECTED", "VOID"))
            for value, field in (
                (deposit_delivery_id, "deposit_delivery_id"),
                (pickup_id, "pickup_id"),
            ):
                if value is not None:
                    _require_str(value, field)
            rows = list(self.config.deposit_deliveries.values())
            current_versions = self._current_versions(rows, "deposit_delivery_id")
            selected = []
            for row in sorted(rows, key=lambda item: (item.deposit_delivery_id, item.version)):
                if deposit_delivery_id is not None and row.deposit_delivery_id != deposit_delivery_id:
                    continue
                if pickup_id is not None and row.pickup_id != pickup_id:
                    continue
                if version is not None and row.version != version:
                    continue
                if status is not None and row.status != status:
                    continue
                is_current = current_versions.get(row.deposit_delivery_id) == row.version
                if current_only and not is_current:
                    continue
                view = _deposit_delivery_wire(row)
                view["current"] = is_current
                view["stale"] = self._deposit_delivery_stale(row)
                selected.append(view)
            page = selected[offset : offset + limit]
            return {
                "deposit_deliveries": page,
                "total": len(selected),
                "offset": offset,
                "limit": limit,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def get_transport_status(
        self,
        reference_type: Literal["DISPATCH", "DEPOSIT_PICKUP"],
        reference_id: str,
    ) -> dict:
        """Derive the current transport state and overdue condition for one dispatch order or deposit pickup business ID.

        Args:
            reference_type: DISPATCH or DEPOSIT_PICKUP.
            reference_id: Exact dispatch_id or pickup_id from the imported record or list tool.

        Returns:
            The derived status (UNASSIGNED, ASSIGNED, PICKED_UP, DELIVERED, VOIDED or CANCELLED) with current_version, the assignment and custody IDs and versions, the exported wire ID and version, and pickup_overdue plus delivery_overdue (null for pickups).
        """
        try:
            _require_enum(reference_type, "reference_type", ("DISPATCH", "DEPOSIT_PICKUP"))
            _require_str(reference_id, "reference_id")
            state = self.config
            now = self._now(state)
            wire = self._current_wire(state, reference_type, reference_id)
            if wire is None:
                raise _Refusal(
                    _err("NOT_FOUND", "no current wire record for this business ID", "reference_id")
                )

            pickups = [
                row
                for row in self._latest_records(state.pickup_custody_records, "custody_record_id")
                if row.reference_type == reference_type and row.reference_id == reference_id
            ]
            deliveries = [
                row
                for row in self._latest_records(state.delivery_custody_records, "delivery_record_id")
                if row.reference_type == reference_type and row.reference_id == reference_id
            ]
            assignments = [
                row
                for row in state.run_assignments.values()
                if row.reference_type == reference_type and row.reference_id == reference_id
            ]

            live_pickup = None
            for row in reversed(pickups):
                if row.status == "RECORDED":
                    live_pickup = row
                    break
            live_delivery = None
            for row in reversed(deliveries):
                if row.status == "RECORDED":
                    live_delivery = row
                    break
            live_assignment = None
            for row in reversed(assignments):
                if row.status == "ASSIGNED":
                    live_assignment = row
                    break

            if wire.status == "CANCELLED":
                status = "CANCELLED"
            elif live_delivery is not None:
                status = "DELIVERED"
            elif live_pickup is not None:
                status = "PICKED_UP"
            elif live_assignment is not None:
                status = "ASSIGNED"
            elif any(row.status == "VOID" for row in pickups) or any(
                row.status == "VOID" for row in deliveries
            ):
                status = "VOIDED"
            else:
                status = "UNASSIGNED"

            reporting_assignment = live_assignment or (assignments[-1] if assignments else None)
            reporting_pickup = live_pickup or (pickups[-1] if pickups else None)
            reporting_delivery = live_delivery or (deliveries[-1] if deliveries else None)

            exported_id = None
            exported_version = None
            if reference_type == "DISPATCH":
                for row in state.delivery_confirmations.values():
                    if row.dispatch_id == reference_id:
                        exported_id = row.confirmation_id
                        exported_version = row.version
            else:
                for row in state.deposit_deliveries.values():
                    if row.pickup_id == reference_id:
                        exported_id = row.deposit_delivery_id
                        exported_version = row.version

            pickup_due = _parse_instant(wire.scheduled_pickup_at, "scheduled_pickup_at")
            pickup_overdue = (
                wire.status != "CANCELLED" and now > pickup_due and live_pickup is None
            )
            delivery_overdue: Optional[bool] = None
            if reference_type == "DISPATCH":
                delivery_due = _parse_instant(wire.scheduled_delivery_at, "scheduled_delivery_at")
                delivery_overdue = (
                    wire.status != "CANCELLED" and now > delivery_due and live_delivery is None
                )

            return {
                "reference_type": reference_type,
                "reference_id": reference_id,
                "current_version": wire.version,
                "status": status,
                "assignment_id": reporting_assignment.assignment_id if reporting_assignment else None,
                "pickup_custody_id": reporting_pickup.custody_record_id if reporting_pickup else None,
                "pickup_custody_version": reporting_pickup.version if reporting_pickup else None,
                "delivery_custody_id": reporting_delivery.delivery_record_id if reporting_delivery else None,
                "delivery_custody_version": reporting_delivery.version if reporting_delivery else None,
                "exported_id": exported_id,
                "exported_version": exported_version,
                "pickup_overdue": pickup_overdue,
                "delivery_overdue": delivery_overdue,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_reference_data(
        self,
        reference_type: Optional[Literal["BRANCH", "ATM", "VAULT", "TRUCK", "GUARD"]] = None,
    ) -> dict:
        """List static shared reference rows for branches, ATM sites, the vault, trucks and guards used to validate assignments and custody.

        Args:
            reference_type: Optional BRANCH, ATM, VAULT, TRUCK or GUARD filter.

        Returns:
            {"references": [...]} rows with reference_type, reference_id and display_name, ordered by type then ID; an unknown filter value returns an INVALID_ARGUMENT envelope.
        """
        try:
            if reference_type is not None:
                _require_enum(reference_type, "reference_type", REFERENCE_TYPES)
            order = {name: index for index, name in enumerate(REFERENCE_TYPES)}
            rows = [
                {
                    "reference_type": row.reference_type,
                    "reference_id": row.reference_id,
                    "display_name": row.display_name,
                }
                for row in self.config.references.values()
                if reference_type is None or row.reference_type == reference_type
            ]
            rows.sort(key=lambda row: (order[row["reference_type"]], row["reference_id"]))
            return {"references": rows}
        except _Refusal as refusal:
            return refusal.payload


TOOL_CLASS = SentinelArmored
