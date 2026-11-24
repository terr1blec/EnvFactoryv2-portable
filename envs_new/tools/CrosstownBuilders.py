"""CrosstownBuilders — concrete superintendent console for the Crosstown Arena foundation.

The general contractor's console owns the pour plan, concrete orders, test orders and
placement records; it exports concrete orders to RedForkReadyMix and placement records to
TulsaBuildingInspection, and receives RedFork delivery tickets, ArkansasRiverEngineering
acceptance determinations and City of Tulsa inspection results.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

PROJECT_ID = "TUL-ARENA-2026"
PERMIT_ID = "TUL-BP-2026-0451"
MIX_ID = "MD-17-2500"
TEST_PANEL_LOCATION = "FOUNDATION-ZONE-B-TEST-PANEL"
OPENING_TIME = "2026-06-15T13:00:00+00:00"

ORDER_ID_PREFIX = "CO-2026-"
TEST_ORDER_ID_PREFIX = "TO-2026-"
PLACEMENT_ID_PREFIX = "PR-2026-"


# --------------------------------------------------------------------------------------
# domain errors and small pure helpers
# --------------------------------------------------------------------------------------
class _Refusal(Exception):
    """A controlled refusal that never mutates state."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _refusal_payload(exc: _Refusal) -> dict:
    error = {"code": exc.code, "message": exc.message}
    if exc.field:
        error["field"] = exc.field
    return {"success": False, "error": error}


def _entry_key(record_id: str, version: int) -> str:
    return f"{record_id}|v{version}"


def _parse_utc(value: str, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(
            "invalid_argument",
            f"{field} must be an ISO 8601 UTC timestamp such as 2026-06-16T12:30:00Z",
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "invalid_argument",
            f"{field} must be an ISO 8601 UTC timestamp such as 2026-06-16T12:30:00Z",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise _Refusal(
            "invalid_argument",
            f"{field} must be an ISO 8601 UTC timestamp (trailing Z or +00:00)",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _nth_sunday(year: int, month: int, n: int) -> int:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return 1 + offset + 7 * (n - 1)


def _chicago_date(moment: datetime) -> date:
    """America/Chicago calendar date for a UTC instant (US DST rules)."""
    start = datetime(moment.year, 3, _nth_sunday(moment.year, 3, 2), 8, 0, tzinfo=timezone.utc)
    end = datetime(moment.year, 11, _nth_sunday(moment.year, 11, 1), 7, 0, tzinfo=timezone.utc)
    offset = 5 if start <= moment < end else 6
    return (moment - timedelta(hours=offset)).date()


def _require_str(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be a string", field)
    if not value.strip():
        raise _Refusal("invalid_argument", f"{field} must not be empty", field)
    return value


def _require_int(value: object, field: str, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_argument", f"{field} must be an integer", field)
    if value < minimum:
        raise _Refusal("invalid_argument", f"{field} must be an integer >= {minimum}", field)
    return value


def _require_number(value: object, field: str, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("invalid_argument", f"{field} must be a number", field)
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal("invalid_argument", f"{field} must be a finite number", field)
    if positive and number <= 0:
        raise _Refusal("invalid_argument", f"{field} must be greater than zero", field)
    return number


def _require_one_decimal(value: float, field: str) -> None:
    if -Decimal(str(value)).as_tuple().exponent > 1:
        raise _Refusal(
            "invalid_argument",
            f"{field} must be expressed in whole or one-decimal cubic yards (for example 10.0)",
            field,
        )


def _require_date_text(value: object, field: str) -> str:
    text = _require_str(value, field)
    try:
        if len(text) != 10 or text[4] != "-" or text[7] != "-":
            raise ValueError
        date.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "invalid_argument",
            f"{field} must be an America/Chicago calendar date in YYYY-MM-DD format",
            field,
        )
    return text


def _slump_band(specified_slump_in: float) -> tuple:
    """ASTM C94 nominal slump tolerance band, endpoints inclusive."""
    nominal = Decimal(str(specified_slump_in))
    if nominal < Decimal("2"):
        tolerance = Decimal("0.5")
    elif nominal <= Decimal("4"):
        tolerance = Decimal("1")
    else:
        tolerance = Decimal("1.5")
    return nominal - tolerance, nominal + tolerance


def _slump_within_tolerance(specified_slump_in: float, measured_slump_in: float) -> bool:
    low, high = _slump_band(specified_slump_in)
    measured = Decimal(str(measured_slump_in))
    return low <= measured <= high


def _current_map(collection: Dict[str, object], id_field: str, version_field: str) -> Dict[str, object]:
    best: Dict[str, object] = {}
    for record in collection.values():
        record_id = getattr(record, id_field)
        previous = best.get(record_id)
        if previous is None or getattr(record, version_field) > getattr(previous, version_field):
            best[record_id] = record
    return best


def _current_one(collection: Dict[str, object], id_field: str, version_field: str, record_id: str):
    best = None
    for record in collection.values():
        if getattr(record, id_field) != record_id:
            continue
        if best is None or getattr(record, version_field) > getattr(best, version_field):
            best = record
    return best


def _next_business_id(records, id_field: str, prefix: str) -> str:
    highest = 0
    seen = set()
    for record in records:
        record_id = getattr(record, id_field)
        seen.add(record_id)
        if record_id.startswith(prefix):
            suffix = record_id[len(prefix):]
            if suffix.isdigit():
                highest = max(highest, int(suffix))
    candidate = highest + 1
    while f"{prefix}{candidate:04d}" in seen:
        candidate += 1
    return f"{prefix}{candidate:04d}"


# --------------------------------------------------------------------------------------
# schema
# --------------------------------------------------------------------------------------
class JobReference(BaseModel):
    reference_id: str = Field(default="", description="Immutable shared identifier, for example TUL-ARENA-2026.")
    reference_type: Literal["PROJECT", "PERMIT", "MIX", "LOCATION"] = Field(
        default="PROJECT", description="Kind of reference row: PROJECT, PERMIT, MIX or LOCATION."
    )


class PourSchedule(BaseModel):
    schedule_id: str = Field(default="PS-2026-0001", description="Local pour-schedule identifier, for example PS-2026-0001.")
    project_id: str = Field(default=PROJECT_ID, description="Project identifier TUL-ARENA-2026.")
    permit_id: str = Field(default=PERMIT_ID, description="City of Tulsa foundation permit TUL-BP-2026-0451.")
    mix_id: str = Field(default=MIX_ID, description="Mix design identifier MD-17-2500 (4000 psi foundation mix).")
    pour_location: str = Field(default=TEST_PANEL_LOCATION, description="Pour location identifier for the planned pour.")
    planned_pour_date: str = Field(
        default="2026-06-16",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="America/Chicago calendar date of the planned pour, YYYY-MM-DD.",
    )
    planned_volume: float = Field(default=10.0, gt=0, description="Planned concrete volume in cubic yards.")
    unit: Literal["yd3"] = Field(default="yd3", description="Volume unit; always yd3.")
    sequence: int = Field(default=1, ge=1, description="Order of the pour within the project.")


class ConcreteOrder(BaseModel):
    order_id: str = Field(default="", description="Business identifier, for example CO-2026-0042.")
    order_version: int = Field(default=1, ge=1, description="Controlled version; the highest version is current.")
    order_status: Literal["ACTIVE", "CANCELLED"] = Field(
        default="ACTIVE", description="ACTIVE authorizes dispatch; CANCELLED is terminal."
    )
    project_id: str = Field(default=PROJECT_ID, description="Project identifier TUL-ARENA-2026.")
    permit_id: str = Field(default=PERMIT_ID, description="City of Tulsa foundation permit identifier.")
    mix_id: str = Field(default=MIX_ID, description="Ordered mix design identifier.")
    pour_location: str = Field(default=TEST_PANEL_LOCATION, description="Pour location the concrete is ordered for.")
    quantity: float = Field(default=1.0, gt=0, description="Ordered volume in cubic yards.")
    unit: Literal["yd3"] = Field(default="yd3", description="Volume unit; always yd3.")
    specified_slump_in: float = Field(default=4.0, gt=0, description="Ordered ASTM C143 slump in inches.")
    requested_at: str = Field(default=OPENING_TIME, description="ISO 8601 UTC request time as exported.")
    schedule_id: str = Field(default="", description="Local pour-schedule row this order was created from; not exported.")


class DeliveryTicket(BaseModel):
    ticket_id: str = Field(default="", description="RedForkReadyMix delivery-ticket identifier.")
    ticket_version: int = Field(default=1, ge=1, description="Controlled version; the highest version is current.")
    ticket_status: Literal["FINAL", "VOID"] = Field(
        default="FINAL", description="FINAL evidences delivered concrete; VOID retires the ticket."
    )
    order_id: str = Field(default="", description="Exact concrete order identifier cited by the ticket.")
    order_version: int = Field(default=1, ge=1, description="Exact concrete order version cited by the ticket.")
    project_id: str = Field(default=PROJECT_ID, description="Project identifier, matching the cited order version.")
    mix_id: str = Field(default=MIX_ID, description="Mix design identifier, matching the cited order version.")
    batch_time: str = Field(default=OPENING_TIME, description="ISO 8601 UTC batch time as received.")
    quantity: float = Field(default=1.0, gt=0, description="Delivered volume in cubic yards.")
    unit: Literal["yd3"] = Field(default="yd3", description="Volume unit; must be yd3.")
    slump_in: float = Field(default=0.0, description="Delivered slump in inches as received.")
    concrete_temp_f: float = Field(default=0.0, description="Delivered concrete temperature in degrees Fahrenheit; evidence only.")
    truck_id: str = Field(default="", description="Supplier truck identifier.")


class TestOrder(BaseModel):
    test_order_id: str = Field(default="", description="Business identifier generated by export_test_order.")
    test_order_version: int = Field(default=1, ge=1, description="Controlled version; the highest version is current.")
    test_order_status: Literal["ACTIVE", "CANCELLED"] = Field(
        default="ACTIVE", description="ACTIVE instructs the lab; CANCELLED is terminal."
    )
    project_id: str = Field(default=PROJECT_ID, description="Project identifier copied from the ticket.")
    ticket_id: str = Field(default="", description="Delivery ticket the sampling instruction names.")
    ticket_version: int = Field(default=1, ge=1, description="Exact delivery ticket version cited.")
    tests: List[Literal["SLUMP", "CYLINDER_7_DAY", "CYLINDER_28_DAY"]] = Field(
        default_factory=list, description="Non-empty unique subset of SLUMP, CYLINDER_7_DAY and CYLINDER_28_DAY."
    )
    sampled_at: str = Field(default=OPENING_TIME, description="ISO 8601 UTC sampling time as exported.")


class AcceptanceDetermination(BaseModel):
    determination_id: str = Field(default="", description="ArkansasRiverEngineering determination identifier.")
    determination_version: int = Field(default=1, ge=1, description="Controlled version; the highest version is current.")
    project_id: str = Field(default=PROJECT_ID, description="Project identifier; must be TUL-ARENA-2026.")
    report_id: str = Field(default="", description="Cited strength report identifier; recorded exactly, not locally verified.")
    report_version: int = Field(default=1, ge=1, description="Cited strength report version; recorded exactly, not locally verified.")
    pour_location: str = Field(default=TEST_PANEL_LOCATION, description="Pour location covered by the determination.")
    decision: Literal["ACCEPTED", "ACCEPTED_WITH_CONDITIONS", "REJECTED", "REVOKED"] = Field(
        default="ACCEPTED", description="Structural decision; ACCEPTED and ACCEPTED_WITH_CONDITIONS authorize placements."
    )
    conditions: Optional[str] = Field(default=None, description="Condition text, or null when no conditions apply.")
    effective_at: str = Field(
        default=OPENING_TIME,
        description=(
            "ISO 8601 UTC effective time; a version effective later than current_time is refused at import and "
            "authorizes placements only once it is effective. Never compared with placed_at."
        ),
    )


class PlacementRecord(BaseModel):
    placement_id: str = Field(default="", description="Business identifier generated by export_placement_record.")
    placement_version: int = Field(default=1, ge=1, description="Controlled version; the highest version is current.")
    placement_status: Literal["SUBMITTED", "VOID"] = Field(
        default="SUBMITTED", description="SUBMITTED is presented to the city; VOID is terminal."
    )
    project_id: str = Field(default=PROJECT_ID, description="Project identifier TUL-ARENA-2026.")
    permit_id: str = Field(default=PERMIT_ID, description="City of Tulsa foundation permit identifier.")
    mix_id: str = Field(default=MIX_ID, description="Mix design identifier placed.")
    pour_location: str = Field(default=TEST_PANEL_LOCATION, description="Pour location; must match the cited determination.")
    placed_volume: float = Field(default=1.0, gt=0, description="Placed volume in cubic yards.")
    unit: Literal["yd3"] = Field(default="yd3", description="Volume unit; always yd3.")
    placed_at: str = Field(default=OPENING_TIME, description="ISO 8601 UTC placement time as exported.")
    acceptance_determination_id: str = Field(default="", description="Exact determination identifier cited.")
    acceptance_determination_version: int = Field(default=1, ge=1, description="Exact determination version cited.")


class InspectionResult(BaseModel):
    inspection_id: str = Field(default="", description="City of Tulsa inspection identifier.")
    inspection_version: int = Field(default=1, ge=1, description="Controlled version; the highest version is current.")
    inspection_status: Literal["APPROVED", "CORRECTION_REQUIRED", "REJECTED", "VOID"] = Field(
        default="APPROVED", description="City inspection outcome for the cited placement version."
    )
    placement_id: str = Field(default="", description="Exact placement identifier inspected.")
    placement_version: int = Field(default=1, ge=1, description="Exact placement version inspected.")
    permit_id: str = Field(default=PERMIT_ID, description="Permit identifier, matching the cited placement version.")
    inspected_at: str = Field(default=OPENING_TIME, description="ISO 8601 UTC inspection time as received.")
    correction_due_date: Optional[str] = Field(
        default=None, description="America/Chicago correction deadline in YYYY-MM-DD, or null when none is set."
    )


def _seed_reference() -> Dict[str, JobReference]:
    rows = [
        (PROJECT_ID, "PROJECT"),
        (PERMIT_ID, "PERMIT"),
        (MIX_ID, "MIX"),
        (TEST_PANEL_LOCATION, "LOCATION"),
    ]
    return {reference_id: JobReference(reference_id=reference_id, reference_type=kind) for reference_id, kind in rows}


def _seed_pour_schedule() -> Dict[str, PourSchedule]:
    row = PourSchedule(
        schedule_id="PS-2026-0001",
        project_id=PROJECT_ID,
        permit_id=PERMIT_ID,
        mix_id=MIX_ID,
        pour_location=TEST_PANEL_LOCATION,
        planned_pour_date="2026-06-16",
        planned_volume=10.0,
        unit="yd3",
        sequence=1,
    )
    return {row.schedule_id: row}


def _seed_concrete_orders() -> Dict[str, ConcreteOrder]:
    row = ConcreteOrder(
        order_id="CO-2026-0042",
        order_version=1,
        order_status="ACTIVE",
        project_id=PROJECT_ID,
        permit_id=PERMIT_ID,
        mix_id=MIX_ID,
        pour_location=TEST_PANEL_LOCATION,
        quantity=10.0,
        unit="yd3",
        specified_slump_in=4.0,
        requested_at="2026-06-16T12:30:00Z",
        schedule_id="PS-2026-0001",
    )
    return {_entry_key(row.order_id, row.order_version): row}


class MainModel(BaseModel):
    current_time: str = Field(
        default=OPENING_TIME, description="Current instant as ISO 8601 UTC; the runtime advances it."
    )
    reference: Dict[str, JobReference] = Field(
        default_factory=_seed_reference, description="Immutable project, permit, mix and pour-location identifiers."
    )
    pour_schedule: Dict[str, PourSchedule] = Field(
        default_factory=_seed_pour_schedule, description="Local pour plan keyed by schedule_id."
    )
    concrete_orders: Dict[str, ConcreteOrder] = Field(
        default_factory=_seed_concrete_orders, description="Every held concrete-order version keyed by '<order_id>|v<version>'."
    )
    delivery_tickets: Dict[str, DeliveryTicket] = Field(
        default_factory=dict, description="Received delivery-ticket versions keyed by '<ticket_id>|v<version>'."
    )
    test_orders: Dict[str, TestOrder] = Field(
        default_factory=dict, description="Exported test-order versions keyed by '<test_order_id>|v<version>'."
    )
    acceptance_determinations: Dict[str, AcceptanceDetermination] = Field(
        default_factory=dict,
        description="Received acceptance-determination versions keyed by '<determination_id>|v<version>'.",
    )
    placement_records: Dict[str, PlacementRecord] = Field(
        default_factory=dict, description="Exported placement-record versions keyed by '<placement_id>|v<version>'."
    )
    inspection_results: Dict[str, InspectionResult] = Field(
        default_factory=dict, description="Received inspection-result versions keyed by '<inspection_id>|v<version>'."
    )


# --------------------------------------------------------------------------------------
# serializers
# --------------------------------------------------------------------------------------
def _order_wire(order: ConcreteOrder) -> dict:
    return {
        "order_id": order.order_id,
        "order_version": order.order_version,
        "order_status": order.order_status,
        "project_id": order.project_id,
        "permit_id": order.permit_id,
        "mix_id": order.mix_id,
        "pour_location": order.pour_location,
        "quantity": order.quantity,
        "unit": order.unit,
        "specified_slump_in": order.specified_slump_in,
        "requested_at": order.requested_at,
    }


def _ticket_wire(ticket: DeliveryTicket) -> dict:
    return {
        "ticket_id": ticket.ticket_id,
        "ticket_version": ticket.ticket_version,
        "ticket_status": ticket.ticket_status,
        "order_id": ticket.order_id,
        "order_version": ticket.order_version,
        "project_id": ticket.project_id,
        "mix_id": ticket.mix_id,
        "batch_time": ticket.batch_time,
        "quantity": ticket.quantity,
        "unit": ticket.unit,
        "slump_in": ticket.slump_in,
        "concrete_temp_f": ticket.concrete_temp_f,
        "truck_id": ticket.truck_id,
    }


def _test_order_wire(order: TestOrder) -> dict:
    return {
        "test_order_id": order.test_order_id,
        "test_order_version": order.test_order_version,
        "test_order_status": order.test_order_status,
        "project_id": order.project_id,
        "ticket_id": order.ticket_id,
        "ticket_version": order.ticket_version,
        "tests": list(order.tests),
        "sampled_at": order.sampled_at,
    }


def _determination_wire(determination: AcceptanceDetermination) -> dict:
    return {
        "determination_id": determination.determination_id,
        "determination_version": determination.determination_version,
        "project_id": determination.project_id,
        "report_id": determination.report_id,
        "report_version": determination.report_version,
        "pour_location": determination.pour_location,
        "decision": determination.decision,
        "conditions": determination.conditions,
        "effective_at": determination.effective_at,
    }


def _placement_wire(placement: PlacementRecord) -> dict:
    return {
        "placement_id": placement.placement_id,
        "placement_version": placement.placement_version,
        "placement_status": placement.placement_status,
        "project_id": placement.project_id,
        "permit_id": placement.permit_id,
        "mix_id": placement.mix_id,
        "pour_location": placement.pour_location,
        "placed_volume": placement.placed_volume,
        "unit": placement.unit,
        "placed_at": placement.placed_at,
        "acceptance_determination_id": placement.acceptance_determination_id,
        "acceptance_determination_version": placement.acceptance_determination_version,
    }


def _inspection_wire(inspection: InspectionResult) -> dict:
    return {
        "inspection_id": inspection.inspection_id,
        "inspection_version": inspection.inspection_version,
        "inspection_status": inspection.inspection_status,
        "placement_id": inspection.placement_id,
        "placement_version": inspection.placement_version,
        "permit_id": inspection.permit_id,
        "inspected_at": inspection.inspected_at,
        "correction_due_date": inspection.correction_due_date,
    }


# --------------------------------------------------------------------------------------
# derived evidence helpers (shared by every read and write)
# --------------------------------------------------------------------------------------
def _delivered_tickets(config: MainModel, project_id: str, mix_id: str, pour_location: str) -> List[DeliveryTicket]:
    current = _current_map(config.delivery_tickets, "ticket_id", "ticket_version")
    scope: List[DeliveryTicket] = []
    for ticket in current.values():
        if ticket.ticket_status != "FINAL":
            continue
        order = config.concrete_orders.get(_entry_key(ticket.order_id, ticket.order_version))
        if order is None:
            continue
        if order.project_id == project_id and order.mix_id == mix_id and order.pour_location == pour_location:
            scope.append(ticket)
    return sorted(scope, key=lambda row: (row.ticket_id, row.ticket_version))


def _delivered_volume(config: MainModel, project_id: str, mix_id: str, pour_location: str) -> Decimal:
    return sum((Decimal(str(t.quantity)) for t in _delivered_tickets(config, project_id, mix_id, pour_location)), Decimal("0"))


def _submitted_placements(config: MainModel, project_id: str, mix_id: str, pour_location: str) -> List[PlacementRecord]:
    current = _current_map(config.placement_records, "placement_id", "placement_version")
    scope: List[PlacementRecord] = []
    for placement in current.values():
        if placement.placement_status != "SUBMITTED":
            continue
        if (
            placement.project_id == project_id
            and placement.mix_id == mix_id
            and placement.pour_location == pour_location
        ):
            scope.append(placement)
    return sorted(scope, key=lambda row: (row.placement_id, row.placement_version))


def _submitted_volume(config: MainModel, project_id: str, mix_id: str, pour_location: str) -> Decimal:
    return sum(
        (Decimal(str(p.placed_volume)) for p in _submitted_placements(config, project_id, mix_id, pour_location)),
        Decimal("0"),
    )


def _volume_supported(config: MainModel, project_id: str, mix_id: str, pour_location: str) -> bool:
    return _submitted_volume(config, project_id, mix_id, pour_location) <= _delivered_volume(
        config, project_id, mix_id, pour_location
    )


def _authority_status(config: MainModel, placement: PlacementRecord) -> str:
    cited = config.acceptance_determinations.get(
        _entry_key(placement.acceptance_determination_id, placement.acceptance_determination_version)
    )
    current = _current_one(
        config.acceptance_determinations,
        "determination_id",
        "determination_version",
        placement.acceptance_determination_id,
    )
    if cited is None or current is None:
        return "MISSING"
    if placement.acceptance_determination_version < current.determination_version:
        return "SUPERSEDED"
    if current.decision in ("ACCEPTED", "ACCEPTED_WITH_CONDITIONS"):
        if not _effective_now(config, current.effective_at):
            return "NOT_YET_EFFECTIVE"
        return "AUTHORIZED"
    return "REVOKED"


def _ticket_current_final(config: MainModel, ticket_id: str, ticket_version: int) -> bool:
    current = _current_one(config.delivery_tickets, "ticket_id", "ticket_version", ticket_id)
    return current is not None and current.ticket_version == ticket_version and current.ticket_status == "FINAL"


def _effective_now(config: MainModel, effective_at: str) -> bool:
    """True only when a stored effective_at is not later than the current instant."""
    try:
        return _parse_utc(effective_at, "effective_at") <= _parse_utc(config.current_time, "current_time")
    except _Refusal:
        return False


# --------------------------------------------------------------------------------------
# authoring policy
# --------------------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": [
        "/reference",
        "/pour_schedule",
        "/concrete_orders",
        "/delivery_tickets",
        "/test_orders",
        "/acceptance_determinations",
        "/placement_records",
        "/inspection_results",
    ],
    "advance": [
        "/delivery_tickets",
        "/acceptance_determinations",
        "/inspection_results",
    ],
    "protected": [
        "/reference/*/reference_id",
        "/pour_schedule/*/schedule_id",
        "/concrete_orders/*/order_id",
        "/concrete_orders/*/order_version",
        "/delivery_tickets/*/ticket_id",
        "/delivery_tickets/*/ticket_version",
        "/test_orders/*/test_order_id",
        "/test_orders/*/test_order_version",
        "/acceptance_determinations/*/determination_id",
        "/acceptance_determinations/*/determination_version",
        "/placement_records/*/placement_id",
        "/placement_records/*/placement_version",
        "/inspection_results/*/inspection_id",
        "/inspection_results/*/inspection_version",
    ],
    "collections": {
        "/pour_schedule": {"key": "schedule_id"},
    },
}


def _authoring_rows(state: dict, key: str) -> Dict[str, dict]:
    value = state.get(key) or {}
    return value if isinstance(value, dict) else {}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the links and derived copies that Seed and Advance could break."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise ValueError("authoring payloads must be state objects")

    reference = _authoring_rows(after, "reference")
    project_ids = {k for k, v in reference.items() if v.get("reference_type") == "PROJECT"}
    permit_ids = {k for k, v in reference.items() if v.get("reference_type") == "PERMIT"}
    mix_ids = {k for k, v in reference.items() if v.get("reference_type") == "MIX"}
    location_ids = {k for k, v in reference.items() if v.get("reference_type") == "LOCATION"}

    for key in ("reference", "pour_schedule"):
        for record_id, row in _authoring_rows(before, key).items():
            if _authoring_rows(after, key).get(record_id) != row:
                raise ValueError(
                    f"/{key}/{record_id} is immutable during {mode} authoring; seed a new row instead of editing or removing it"
                )

    for key in (
        "concrete_orders",
        "delivery_tickets",
        "test_orders",
        "acceptance_determinations",
        "placement_records",
        "inspection_results",
    ):
        for record_id, row in _authoring_rows(before, key).items():
            if _authoring_rows(after, key).get(record_id) != row:
                raise ValueError(
                    f"/{key}/{record_id} is committed history; author a new version row instead of editing or removing it"
                )

    schedules = _authoring_rows(after, "pour_schedule")
    orders = _authoring_rows(after, "concrete_orders")
    tickets = _authoring_rows(after, "delivery_tickets")
    determinations = _authoring_rows(after, "acceptance_determinations")
    placements = _authoring_rows(after, "placement_records")
    inspections = _authoring_rows(after, "inspection_results")

    for row in orders.values():
        label = f"concrete order {row.get('order_id')} v{row.get('order_version')}"
        if row.get("schedule_id") not in schedules:
            raise ValueError(
                f"{label} field 'schedule_id' is {row.get('schedule_id')!r}; accepted values are {sorted(schedules)}"
            )
        if row.get("project_id") not in project_ids:
            raise ValueError(f"{label} field 'project_id' is {row.get('project_id')!r}; accepted values are {sorted(project_ids)}")
        if row.get("permit_id") not in permit_ids:
            raise ValueError(f"{label} field 'permit_id' is {row.get('permit_id')!r}; accepted values are {sorted(permit_ids)}")
        if row.get("mix_id") not in mix_ids:
            raise ValueError(f"{label} field 'mix_id' is {row.get('mix_id')!r}; accepted values are {sorted(mix_ids)}")
        if row.get("pour_location") not in location_ids:
            raise ValueError(
                f"{label} field 'pour_location' is {row.get('pour_location')!r}; accepted values are {sorted(location_ids)}"
            )
        if not isinstance(row.get("quantity"), (int, float)) or float(row.get("quantity")) <= 0:
            raise ValueError(f"{label} field 'quantity' must be a number greater than zero")

    for row in tickets.values():
        label = f"delivery ticket {row.get('ticket_id')} v{row.get('ticket_version')}"
        order = orders.get(_entry_key(row.get("order_id"), row.get("order_version")))
        if order is None:
            raise ValueError(
                f"{label} field 'order_id'/'order_version' cites {row.get('order_id')} v{row.get('order_version')}, which is not held; a held pair is required"
            )
        if row.get("project_id") != order.get("project_id"):
            raise ValueError(
                f"{label} field 'project_id' is {row.get('project_id')!r} but the cited order version holds {order.get('project_id')!r}"
            )
        if row.get("mix_id") != order.get("mix_id"):
            raise ValueError(
                f"{label} field 'mix_id' is {row.get('mix_id')!r} but the cited order version holds {order.get('mix_id')!r}"
            )

    for row in _authoring_rows(after, "test_orders").values():
        if _entry_key(row.get("ticket_id"), row.get("ticket_version")) not in tickets:
            raise ValueError(
                f"test order {row.get('test_order_id')} v{row.get('test_order_version')} field 'ticket_id'/'ticket_version' cites "
                f"{row.get('ticket_id')} v{row.get('ticket_version')}, which is not held"
            )

    for row in determinations.values():
        if row.get("pour_location") not in location_ids:
            raise ValueError(
                f"acceptance determination {row.get('determination_id')} v{row.get('determination_version')} field 'pour_location' "
                f"is {row.get('pour_location')!r}; accepted values are {sorted(location_ids)}"
            )

    # Aggregate volume support is a derived, read-only judgement (a later ticket VOID may make an
    # existing placement unsupported without deleting it), so only the cited links are checked here.
    for row in placements.values():
        label = f"placement record {row.get('placement_id')} v{row.get('placement_version')}"
        cited_key = _entry_key(row.get("acceptance_determination_id"), row.get("acceptance_determination_version"))
        if cited_key not in determinations:
            raise ValueError(
                f"{label} field 'acceptance_determination_id'/'acceptance_determination_version' cites "
                f"{row.get('acceptance_determination_id')} v{row.get('acceptance_determination_version')}, which is not "
                f"held; held determination versions are {sorted(determinations)}"
            )
        if not isinstance(row.get("placed_volume"), (int, float)) or float(row.get("placed_volume")) <= 0:
            raise ValueError(f"{label} field 'placed_volume' must be a number greater than zero")

    for row in inspections.values():
        label = f"inspection result {row.get('inspection_id')} v{row.get('inspection_version')}"
        placement = placements.get(_entry_key(row.get("placement_id"), row.get("placement_version")))
        if placement is None:
            raise ValueError(
                f"{label} field 'placement_id'/'placement_version' cites {row.get('placement_id')} v{row.get('placement_version')}, which is not held"
            )
        if row.get("permit_id") != placement.get("permit_id"):
            raise ValueError(
                f"{label} field 'permit_id' is {row.get('permit_id')!r} but the cited placement version holds {placement.get('permit_id')!r}"
            )


# --------------------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------------------
class CrosstownBuilders:
    """Concrete superintendent console for the Crosstown Arena foundation."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------------------
    def _commit(self, candidate: MainModel) -> MainModel:
        validated = MainModel(**candidate.model_dump())
        self.config = validated
        return validated

    def _location_ids(self) -> set:
        return {key for key, row in self.config.reference.items() if row.reference_type == "LOCATION"}

    def _require_location(self, pour_location: str) -> str:
        known = sorted(self._location_ids())
        if pour_location not in known:
            raise _Refusal(
                "unknown_pour_location",
                f"pour_location {pour_location!r} is not a known reference location; accepted values are {known}",
                "pour_location",
            )
        return pour_location

    def _ticket_view(self, config: MainModel, ticket: DeliveryTicket) -> dict:
        order = config.concrete_orders.get(_entry_key(ticket.order_id, ticket.order_version))
        current_order = _current_one(config.concrete_orders, "order_id", "order_version", ticket.order_id)
        current_ticket = _current_one(config.delivery_tickets, "ticket_id", "ticket_version", ticket.ticket_id)
        view = _ticket_wire(ticket)
        view["is_current"] = current_ticket is not None and current_ticket.ticket_version == ticket.ticket_version
        view["order_version_current"] = current_order is not None and current_order.order_version == ticket.order_version
        reference_order = current_order if current_order is not None else order
        view["order_cancelled"] = reference_order is not None and reference_order.order_status == "CANCELLED"
        view["slump_within_tolerance"] = order is not None and _slump_within_tolerance(order.specified_slump_in, ticket.slump_in)
        return view

    def _placement_view(self, config: MainModel, placement: PlacementRecord) -> dict:
        current = _current_one(config.placement_records, "placement_id", "placement_version", placement.placement_id)
        cited = config.acceptance_determinations.get(
            _entry_key(placement.acceptance_determination_id, placement.acceptance_determination_version)
        )
        view = _placement_wire(placement)
        current_determination = _current_one(
            config.acceptance_determinations,
            "determination_id",
            "determination_version",
            placement.acceptance_determination_id,
        )
        view["is_current"] = current is not None and current.placement_version == placement.placement_version
        view["cited_determination_current"] = (
            cited is not None
            and current_determination is not None
            and cited.determination_version == current_determination.determination_version
        )
        view["determination_conditions"] = cited.conditions if cited is not None else None
        view["authority_status"] = _authority_status(config, placement)
        view["volume_supported"] = _volume_supported(
            config, placement.project_id, placement.mix_id, placement.pour_location
        )
        return view

    def _inspection_view(self, config: MainModel, inspection: InspectionResult) -> dict:
        current = _current_one(config.inspection_results, "inspection_id", "inspection_version", inspection.inspection_id)
        placement_current = _current_one(
            config.placement_records, "placement_id", "placement_version", inspection.placement_id
        )
        view = _inspection_wire(inspection)
        view["is_current"] = current is not None and current.inspection_version == inspection.inspection_version
        view["placement_current"] = (
            placement_current is not None and placement_current.placement_version == inspection.placement_version
        )
        view["correction_overdue"] = False
        if inspection.correction_due_date is not None:
            today = _chicago_date(_parse_utc(config.current_time, "current_time"))
            try:
                view["correction_overdue"] = date.fromisoformat(inspection.correction_due_date) < today
            except ValueError:
                view["correction_overdue"] = False
        return view

    # -- pour plan ----------------------------------------------------------------------
    @tool
    def list_pour_schedule(self, pour_location: Optional[str] = None, planned_pour_date: Optional[str] = None) -> dict:
        """List the local pour plan so a schedule_id can be chosen for new orders and placement records.

        Args:
            pour_location: Optional pour-location filter, for example FOUNDATION-ZONE-B-TEST-PANEL.
            planned_pour_date: Optional America/Chicago calendar date filter in YYYY-MM-DD format.

        Returns:
            schedules (each with schedule_id, project_id, permit_id, mix_id, pour_location, planned_pour_date,
            planned_volume, unit, sequence) sorted by planned date then sequence, plus count.
        """
        try:
            location_filter = None
            if pour_location is not None:
                location_filter = _require_str(pour_location, "pour_location")
            date_filter = None
            if planned_pour_date is not None:
                date_filter = _require_date_text(planned_pour_date, "planned_pour_date")
            rows = sorted(
                self.config.pour_schedule.values(),
                key=lambda row: (row.planned_pour_date, row.sequence, row.schedule_id),
            )
            if location_filter is not None:
                rows = [row for row in rows if row.pour_location == location_filter]
            if date_filter is not None:
                rows = [row for row in rows if row.planned_pour_date == date_filter]
            schedules = [
                {
                    "schedule_id": row.schedule_id,
                    "project_id": row.project_id,
                    "permit_id": row.permit_id,
                    "mix_id": row.mix_id,
                    "pour_location": row.pour_location,
                    "planned_pour_date": row.planned_pour_date,
                    "planned_volume": row.planned_volume,
                    "unit": row.unit,
                    "sequence": row.sequence,
                }
                for row in rows
            ]
            return {"schedules": schedules, "count": len(schedules)}
        except _Refusal as exc:
            return _refusal_payload(exc)

    # -- concrete orders ----------------------------------------------------------------
    @tool
    def export_concrete_order(
        self,
        intent: Literal["NEW", "CORRECTION", "CANCELLATION"],
        order_id: Optional[str] = None,
        schedule_id: Optional[str] = None,
        quantity: Optional[float] = None,
        specified_slump_in: Optional[float] = None,
        requested_at: Optional[str] = None,
    ) -> dict:
        """Create, correct or cancel a concrete order and return the exact flat payload exported to RedForkReadyMix.

        Args:
            intent: NEW creates a new order ID at version 1; CORRECTION issues a higher ACTIVE version of an existing
                order; CANCELLATION issues a higher CANCELLED terminal version.
            order_id: Existing order_id, required for CORRECTION and CANCELLATION (from list_concrete_orders).
            schedule_id: Existing schedule_id, required for NEW; supplies project, permit, mix, location and yard unit.
            quantity: Ordered volume in yd3, greater than zero with at most one decimal. Required for NEW, optional
                for CORRECTION (omitted keeps the current value).
            specified_slump_in: Ordered slump in inches, greater than zero. Required for NEW, optional for CORRECTION.
            requested_at: ISO 8601 UTC request time; for NEW it must not be earlier than current_time, and for
                CORRECTION a supplied value is stored exactly as the corrected request time.

        Returns:
            The flat order object (order_id, order_version, order_status, project_id, permit_id, mix_id,
            pour_location, quantity, unit, specified_slump_in, requested_at); use order_id and order_version in
            later delivery-ticket and test-order calls.
        """
        try:
            if intent not in ("NEW", "CORRECTION", "CANCELLATION"):
                raise _Refusal(
                    "invalid_argument", "intent must be NEW, CORRECTION or CANCELLATION", "intent"
                )
            candidate = self.config.model_copy(deep=True)
            now = _parse_utc(candidate.current_time, "current_time")

            if intent == "NEW":
                if schedule_id is None:
                    raise _Refusal("invalid_argument", "schedule_id is required for a NEW order", "schedule_id")
                schedule_key = _require_str(schedule_id, "schedule_id")
                schedule = candidate.pour_schedule.get(schedule_key)
                if schedule is None:
                    raise _Refusal(
                        "unknown_schedule",
                        f"schedule_id {schedule_key!r} is not in the pour schedule; accepted values are {sorted(candidate.pour_schedule)}",
                        "schedule_id",
                    )
                if quantity is None:
                    raise _Refusal("invalid_argument", "quantity is required for a NEW order", "quantity")
                ordered_volume = _require_number(quantity, "quantity", positive=True)
                _require_one_decimal(ordered_volume, "quantity")
                if specified_slump_in is None:
                    raise _Refusal(
                        "invalid_argument", "specified_slump_in is required for a NEW order", "specified_slump_in"
                    )
                slug = _require_number(specified_slump_in, "specified_slump_in", positive=True)
                if requested_at is None:
                    raise _Refusal("invalid_argument", "requested_at is required for a NEW order", "requested_at")
                requested_raw = _require_str(requested_at, "requested_at")
                requested_dt = _parse_utc(requested_raw, "requested_at")
                if requested_dt < now:
                    raise _Refusal(
                        "invalid_requested_at",
                        f"requested_at {requested_raw} is earlier than current_time {candidate.current_time}",
                        "requested_at",
                    )
                new_id = _next_business_id(candidate.concrete_orders.values(), "order_id", ORDER_ID_PREFIX)
                record = ConcreteOrder(
                    order_id=new_id,
                    order_version=1,
                    order_status="ACTIVE",
                    project_id=schedule.project_id,
                    permit_id=schedule.permit_id,
                    mix_id=schedule.mix_id,
                    pour_location=schedule.pour_location,
                    quantity=ordered_volume,
                    unit="yd3",
                    specified_slump_in=slug,
                    requested_at=requested_raw,
                    schedule_id=schedule.schedule_id,
                )
            else:
                if order_id is None:
                    raise _Refusal("invalid_argument", f"order_id is required for {intent}", "order_id")
                order_key = _require_str(order_id, "order_id")
                current = _current_one(candidate.concrete_orders, "order_id", "order_version", order_key)
                if current is None:
                    known = sorted({row.order_id for row in candidate.concrete_orders.values()})
                    raise _Refusal(
                        "unknown_order",
                        f"order_id {order_key!r} is not held; accepted values are {known}",
                        "order_id",
                    )
                if current.order_status == "CANCELLED":
                    raise _Refusal(
                        "invalid_order_state",
                        f"order {order_key} is already CANCELLED at version {current.order_version}",
                        "order_id",
                    )
                if schedule_id is not None:
                    raise _Refusal(
                        "invalid_argument",
                        f"schedule_id is not accepted for {intent}; the order keeps its existing schedule link",
                        "schedule_id",
                    )
                if intent == "CANCELLATION":
                    if quantity is not None or specified_slump_in is not None or requested_at is not None:
                        raise _Refusal(
                            "invalid_argument",
                            "CANCELLATION copies the current version and accepts only order_id",
                            "intent",
                        )
                    record = current.model_copy(
                        update={"order_version": current.order_version + 1, "order_status": "CANCELLED"}
                    )
                else:
                    if quantity is None and specified_slump_in is None and requested_at is None:
                        raise _Refusal(
                            "invalid_argument",
                            "CORRECTION requires at least one of quantity, specified_slump_in or requested_at",
                            "intent",
                        )
                    updates: dict = {"order_version": current.order_version + 1}
                    changed = False
                    if quantity is not None:
                        corrected_volume = _require_number(quantity, "quantity", positive=True)
                        _require_one_decimal(corrected_volume, "quantity")
                        changed = changed or corrected_volume != current.quantity
                        updates["quantity"] = corrected_volume
                    if specified_slump_in is not None:
                        corrected_slump = _require_number(specified_slump_in, "specified_slump_in", positive=True)
                        changed = changed or corrected_slump != current.specified_slump_in
                        updates["specified_slump_in"] = corrected_slump
                    if requested_at is not None:
                        corrected_raw = _require_str(requested_at, "requested_at")
                        _parse_utc(corrected_raw, "requested_at")
                        changed = changed or corrected_raw != current.requested_at
                        updates["requested_at"] = corrected_raw
                    if not changed:
                        raise _Refusal(
                            "no_change",
                            f"the supplied values match order {order_key} v{current.order_version}; supply a different "
                            f"quantity, specified_slump_in or requested_at",
                            "intent",
                        )
                    record = current.model_copy(update=updates)

            key = _entry_key(record.order_id, record.order_version)
            if key in candidate.concrete_orders:
                raise _Refusal(
                    "version_conflict",
                    f"order {record.order_id} v{record.order_version} is already held; versions are never reused",
                    "order_id",
                )
            candidate.concrete_orders = {**candidate.concrete_orders, key: record}
            validated = self._commit(candidate)
            return _order_wire(validated.concrete_orders[key])
        except _Refusal as exc:
            return _refusal_payload(exc)

    @tool
    def list_concrete_orders(
        self,
        order_id: Optional[str] = None,
        order_status: Optional[Literal["ACTIVE", "CANCELLED"]] = None,
        pour_location: Optional[str] = None,
    ) -> dict:
        """List every held concrete-order version with the exact exported wire values.

        Args:
            order_id: Optional order identifier; returns every version of that ID.
            order_status: Optional status filter, ACTIVE or CANCELLED.
            pour_location: Optional pour-location filter.

        Returns:
            orders (each with the wire fields plus schedule_id and is_current) sorted by order_id then
            order_version, plus count. Empty when nothing matches.
        """
        try:
            if order_status is not None and order_status not in ("ACTIVE", "CANCELLED"):
                raise _Refusal("invalid_argument", "order_status must be ACTIVE or CANCELLED", "order_status")
            filters: dict = {}
            if order_id is not None:
                filters["order_id"] = _require_str(order_id, "order_id")
            if pour_location is not None:
                filters["pour_location"] = _require_str(pour_location, "pour_location")
            current = _current_map(self.config.concrete_orders, "order_id", "order_version")
            rows = sorted(self.config.concrete_orders.values(), key=lambda row: (row.order_id, row.order_version))
            orders = []
            for row in rows:
                if "order_id" in filters and row.order_id != filters["order_id"]:
                    continue
                if "pour_location" in filters and row.pour_location != filters["pour_location"]:
                    continue
                if order_status is not None and row.order_status != order_status:
                    continue
                view = _order_wire(row)
                view["schedule_id"] = row.schedule_id
                view["is_current"] = current.get(row.order_id) is not None and current[row.order_id].order_version == row.order_version
                orders.append(view)
            return {"orders": orders, "count": len(orders)}
        except _Refusal as exc:
            return _refusal_payload(exc)

    # -- delivery tickets ---------------------------------------------------------------
    @tool
    def import_delivery_ticket(
        self,
        ticket_id: str,
        ticket_version: int,
        ticket_status: Literal["FINAL", "VOID"],
        order_id: str,
        order_version: int,
        project_id: str,
        mix_id: str,
        batch_time: str,
        quantity: float,
        unit: str,
        slump_in: float,
        concrete_temp_f: float,
        truck_id: str,
    ) -> dict:
        """Receive one RedForkReadyMix delivery-ticket version exactly as sent and store it against the order it cites.

        Args:
            ticket_id: RedFork ticket identifier.
            ticket_version: Positive integer version; an existing ticket accepts only a higher version.
            ticket_status: FINAL for delivered evidence, VOID to retire the ticket.
            order_id: Exact concrete order identifier the ticket cites; it must already be held locally.
            order_version: Exact cited order version; a superseded or cancelled version is stored but flagged.
            project_id: Must equal the cited order version's project_id.
            mix_id: Must equal the cited order version's mix_id.
            batch_time: ISO 8601 UTC batch time; must not be later than current_time.
            quantity: Delivered volume in yd3, greater than zero.
            unit: Must be yd3.
            slump_in: Delivered slump in inches, compared with the cited order's specified slump.
            concrete_temp_f: Delivered concrete temperature in degrees Fahrenheit; recorded evidence only.
            truck_id: Supplier truck identifier.

        Returns:
            ticket (exact wire fields), exceptions (any of ORDER_VERSION_SUPERSEDED, ORDER_CANCELLED,
            SLUMP_OUT_OF_TOLERANCE) and affected_placement_ids left over their delivered volume.
        """
        try:
            candidate = self.config.model_copy(deep=True)
            now = _parse_utc(candidate.current_time, "current_time")
            ticket_key = _require_str(ticket_id, "ticket_id")
            version = _require_int(ticket_version, "ticket_version")
            if ticket_status not in ("FINAL", "VOID"):
                raise _Refusal("invalid_argument", "ticket_status must be FINAL or VOID", "ticket_status")
            if unit != "yd3":
                raise _Refusal("invalid_argument", "unit must be yd3", "unit")
            delivered_quantity = _require_number(quantity, "quantity", positive=True)
            batch_raw = _require_str(batch_time, "batch_time")
            batch_dt = _parse_utc(batch_raw, "batch_time")
            if batch_dt > now:
                raise _Refusal(
                    "invalid_batch_time",
                    f"batch_time {batch_raw} is later than current_time {candidate.current_time}",
                    "batch_time",
                )
            order_key = _require_str(order_id, "order_id")
            cited_version = _require_int(order_version, "order_version")
            order = candidate.concrete_orders.get(_entry_key(order_key, cited_version))
            if order is None:
                known = sorted(
                    {f"{row.order_id} v{row.order_version}" for row in candidate.concrete_orders.values()}
                )
                raise _Refusal(
                    "unknown_order_reference",
                    f"order reference {order_key} v{cited_version} is not held; accepted order versions are {known}",
                    "order_id",
                )
            incoming_project = _require_str(project_id, "project_id")
            if incoming_project != order.project_id:
                raise _Refusal(
                    "order_mismatch",
                    f"project_id {incoming_project!r} does not match the cited order version's project_id {order.project_id!r}",
                    "project_id",
                )
            incoming_mix = _require_str(mix_id, "mix_id")
            if incoming_mix != order.mix_id:
                raise _Refusal(
                    "order_mismatch",
                    f"mix_id {incoming_mix!r} does not match the cited order version's mix_id {order.mix_id!r}",
                    "mix_id",
                )
            measured_slump = _require_number(slump_in, "slump_in")
            temperature = _require_number(concrete_temp_f, "concrete_temp_f")
            truck = _require_str(truck_id, "truck_id")

            record = DeliveryTicket(
                ticket_id=ticket_key,
                ticket_version=version,
                ticket_status=ticket_status,
                order_id=order_key,
                order_version=cited_version,
                project_id=incoming_project,
                mix_id=incoming_mix,
                batch_time=batch_raw,
                quantity=delivered_quantity,
                unit="yd3",
                slump_in=measured_slump,
                concrete_temp_f=temperature,
                truck_id=truck,
            )
            key = _entry_key(ticket_key, version)
            existing = candidate.delivery_tickets.get(key)
            if existing is not None:
                if _ticket_wire(existing) == _ticket_wire(record):
                    raise _Refusal(
                        "duplicate_import",
                        f"delivery ticket {ticket_key} v{version} has already been received",
                        "ticket_id",
                    )
                raise _Refusal(
                    "version_conflict",
                    f"delivery ticket {ticket_key} v{version} is already held with different values; versions are never reused",
                    "ticket_version",
                )
            current_ticket = _current_one(candidate.delivery_tickets, "ticket_id", "ticket_version", ticket_key)
            if current_ticket is not None:
                if current_ticket.ticket_status == "VOID":
                    raise _Refusal(
                        "ticket_voided",
                        f"delivery ticket {ticket_key} is VOID at version {current_ticket.ticket_version} and is terminal",
                        "ticket_id",
                    )
                if version <= current_ticket.ticket_version:
                    raise _Refusal(
                        "stale_ticket_version",
                        f"ticket_version {version} is not higher than the current version {current_ticket.ticket_version} "
                        f"of delivery ticket {ticket_key}",
                        "ticket_version",
                    )

            candidate.delivery_tickets = {**candidate.delivery_tickets, key: record}

            exceptions: List[str] = []
            current_order = _current_one(candidate.concrete_orders, "order_id", "order_version", order_key)
            if current_order is not None and current_order.order_version != cited_version:
                exceptions.append("ORDER_VERSION_SUPERSEDED")
            if order.order_status == "CANCELLED" or (
                current_order is not None and current_order.order_status == "CANCELLED"
            ):
                exceptions.append("ORDER_CANCELLED")
            if ticket_status == "FINAL" and not _slump_within_tolerance(order.specified_slump_in, measured_slump):
                exceptions.append("SLUMP_OUT_OF_TOLERANCE")

            affected: List[str] = []
            if not _volume_supported(candidate, order.project_id, order.mix_id, order.pour_location):
                affected = [
                    row.placement_id
                    for row in _submitted_placements(
                        candidate, order.project_id, order.mix_id, order.pour_location
                    )
                ]

            validated = self._commit(candidate)
            return {
                "ticket": _ticket_wire(validated.delivery_tickets[key]),
                "exceptions": exceptions,
                "affected_placement_ids": affected,
            }
        except _Refusal as exc:
            return _refusal_payload(exc)

    @tool
    def list_delivery_tickets(
        self,
        ticket_id: Optional[str] = None,
        order_id: Optional[str] = None,
        ticket_status: Optional[Literal["FINAL", "VOID"]] = None,
    ) -> dict:
        """List every received delivery-ticket version with all wire values retained.

        Args:
            ticket_id: Optional ticket identifier; returns every version of that ID.
            order_id: Optional cited order identifier filter.
            ticket_status: Optional status filter, FINAL or VOID.

        Returns:
            tickets (each with the wire fields plus is_current, order_version_current, order_cancelled and
            slump_within_tolerance) sorted by ticket_id then ticket_version, plus count.
        """
        try:
            if ticket_status is not None and ticket_status not in ("FINAL", "VOID"):
                raise _Refusal("invalid_argument", "ticket_status must be FINAL or VOID", "ticket_status")
            ticket_filter = _require_str(ticket_id, "ticket_id") if ticket_id is not None else None
            order_filter = _require_str(order_id, "order_id") if order_id is not None else None
            rows = sorted(self.config.delivery_tickets.values(), key=lambda row: (row.ticket_id, row.ticket_version))
            tickets = []
            for row in rows:
                if ticket_filter is not None and row.ticket_id != ticket_filter:
                    continue
                if order_filter is not None and row.order_id != order_filter:
                    continue
                if ticket_status is not None and row.ticket_status != ticket_status:
                    continue
                tickets.append(self._ticket_view(self.config, row))
            return {"tickets": tickets, "count": len(tickets)}
        except _Refusal as exc:
            return _refusal_payload(exc)

    # -- test orders --------------------------------------------------------------------
    @tool
    def export_test_order(
        self,
        intent: Literal["NEW", "CANCELLATION"],
        test_order_id: Optional[str] = None,
        ticket_id: Optional[str] = None,
        tests: Optional[List[str]] = None,
        sampled_at: Optional[str] = None,
    ) -> dict:
        """Create a test order for a current FINAL delivery ticket or cancel an existing ACTIVE test order.

        Args:
            intent: NEW creates a test order for a delivered load; CANCELLATION retires an ACTIVE test order.
            test_order_id: Existing test_order_id, required for CANCELLATION (from list_test_orders).
            ticket_id: Delivery ticket subject for NEW; its current version must be FINAL.
            tests: Required for NEW: non-empty unique array of SLUMP, CYLINDER_7_DAY and CYLINDER_28_DAY.
            sampled_at: Required for NEW: ISO 8601 UTC sampling time, not earlier than the ticket batch_time.

        Returns:
            The flat test-order object (test_order_id, test_order_version, test_order_status, project_id,
            ticket_id, ticket_version, tests, sampled_at); pass test_order_id to later cancellation calls.
        """
        try:
            if intent not in ("NEW", "CANCELLATION"):
                raise _Refusal("invalid_argument", "intent must be NEW or CANCELLATION", "intent")
            candidate = self.config.model_copy(deep=True)

            if intent == "NEW":
                if ticket_id is None:
                    raise _Refusal("invalid_argument", "ticket_id is required for a NEW test order", "ticket_id")
                ticket_key = _require_str(ticket_id, "ticket_id")
                current_ticket = _current_one(candidate.delivery_tickets, "ticket_id", "ticket_version", ticket_key)
                if current_ticket is None:
                    known = sorted({row.ticket_id for row in candidate.delivery_tickets.values()})
                    raise _Refusal(
                        "unknown_ticket",
                        f"ticket_id {ticket_key!r} is not held; accepted values are {known}",
                        "ticket_id",
                    )
                if current_ticket.ticket_status == "VOID":
                    raise _Refusal(
                        "ticket_voided",
                        f"delivery ticket {ticket_key} is VOID at version {current_ticket.ticket_version}; "
                        f"a test order needs a current FINAL ticket",
                        "ticket_id",
                    )
                if tests is None:
                    raise _Refusal("invalid_argument", "tests is required for a NEW test order", "tests")
                if not isinstance(tests, list):
                    raise _Refusal("invalid_argument", "tests must be an array of test names", "tests")
                if not tests:
                    raise _Refusal("invalid_argument", "tests must contain at least one test name", "tests")
                allowed = ("SLUMP", "CYLINDER_7_DAY", "CYLINDER_28_DAY")
                selected: List[str] = []
                for value in tests:
                    if not isinstance(value, str) or value not in allowed:
                        raise _Refusal(
                            "invalid_argument",
                            f"tests entries must be one of {list(allowed)}; received {value!r}",
                            "tests",
                        )
                    if value in selected:
                        raise _Refusal(
                            "invalid_argument", f"tests must be unique; {value} appears more than once", "tests"
                        )
                    selected.append(value)
                if sampled_at is None:
                    raise _Refusal("invalid_argument", "sampled_at is required for a NEW test order", "sampled_at")
                sampled_raw = _require_str(sampled_at, "sampled_at")
                sampled_dt = _parse_utc(sampled_raw, "sampled_at")
                batch_dt = _parse_utc(current_ticket.batch_time, "batch_time")
                if sampled_dt < batch_dt:
                    raise _Refusal(
                        "invalid_sampled_at",
                        f"sampled_at {sampled_raw} is earlier than delivery ticket {ticket_key} "
                        f"batch_time {current_ticket.batch_time}",
                        "sampled_at",
                    )
                new_id = _next_business_id(candidate.test_orders.values(), "test_order_id", TEST_ORDER_ID_PREFIX)
                record = TestOrder(
                    test_order_id=new_id,
                    test_order_version=1,
                    test_order_status="ACTIVE",
                    project_id=current_ticket.project_id,
                    ticket_id=current_ticket.ticket_id,
                    ticket_version=current_ticket.ticket_version,
                    tests=selected,
                    sampled_at=sampled_raw,
                )
            else:
                if test_order_id is None:
                    raise _Refusal("invalid_argument", "test_order_id is required for CANCELLATION", "test_order_id")
                test_key = _require_str(test_order_id, "test_order_id")
                current = _current_one(candidate.test_orders, "test_order_id", "test_order_version", test_key)
                if current is None:
                    known = sorted({row.test_order_id for row in candidate.test_orders.values()})
                    raise _Refusal(
                        "unknown_test_order",
                        f"test_order_id {test_key!r} is not held; accepted values are {known}",
                        "test_order_id",
                    )
                if current.test_order_status == "CANCELLED":
                    raise _Refusal(
                        "invalid_test_order_state",
                        f"test order {test_key} is already CANCELLED at version {current.test_order_version}",
                        "test_order_id",
                    )
                if ticket_id is not None or tests is not None or sampled_at is not None:
                    raise _Refusal(
                        "invalid_argument",
                        "CANCELLATION copies the current version and accepts only test_order_id",
                        "intent",
                    )
                record = current.model_copy(
                    update={
                        "test_order_version": current.test_order_version + 1,
                        "test_order_status": "CANCELLED",
                    }
                )

            key = _entry_key(record.test_order_id, record.test_order_version)
            if key in candidate.test_orders:
                raise _Refusal(
                    "version_conflict",
                    f"test order {record.test_order_id} v{record.test_order_version} is already held",
                    "test_order_id",
                )
            candidate.test_orders = {**candidate.test_orders, key: record}
            validated = self._commit(candidate)
            return _test_order_wire(validated.test_orders[key])
        except _Refusal as exc:
            return _refusal_payload(exc)

    @tool
    def list_test_orders(
        self,
        test_order_id: Optional[str] = None,
        ticket_id: Optional[str] = None,
        test_order_status: Optional[Literal["ACTIVE", "CANCELLED"]] = None,
    ) -> dict:
        """List every exported test-order version and whether its cited ticket version is still current FINAL.

        Args:
            test_order_id: Optional test-order identifier; returns every version of that ID.
            ticket_id: Optional delivery-ticket identifier filter.
            test_order_status: Optional status filter, ACTIVE or CANCELLED.

        Returns:
            test_orders (each with the wire fields plus is_current and ticket_current_final) sorted by
            test_order_id then test_order_version, plus count.
        """
        try:
            if test_order_status is not None and test_order_status not in ("ACTIVE", "CANCELLED"):
                raise _Refusal(
                    "invalid_argument", "test_order_status must be ACTIVE or CANCELLED", "test_order_status"
                )
            test_filter = _require_str(test_order_id, "test_order_id") if test_order_id is not None else None
            ticket_filter = _require_str(ticket_id, "ticket_id") if ticket_id is not None else None
            current = _current_map(self.config.test_orders, "test_order_id", "test_order_version")
            rows = sorted(self.config.test_orders.values(), key=lambda row: (row.test_order_id, row.test_order_version))
            test_orders = []
            for row in rows:
                if test_filter is not None and row.test_order_id != test_filter:
                    continue
                if ticket_filter is not None and row.ticket_id != ticket_filter:
                    continue
                if test_order_status is not None and row.test_order_status != test_order_status:
                    continue
                view = _test_order_wire(row)
                view["is_current"] = (
                    current.get(row.test_order_id) is not None
                    and current[row.test_order_id].test_order_version == row.test_order_version
                )
                view["ticket_current_final"] = _ticket_current_final(
                    self.config, row.ticket_id, row.ticket_version
                )
                test_orders.append(view)
            return {"test_orders": test_orders, "count": len(test_orders)}
        except _Refusal as exc:
            return _refusal_payload(exc)

    # -- acceptance determinations -------------------------------------------------------
    @tool
    def import_acceptance_determination(
        self,
        determination_id: str,
        determination_version: int,
        project_id: str,
        report_id: str,
        report_version: int,
        pour_location: str,
        decision: Literal["ACCEPTED", "ACCEPTED_WITH_CONDITIONS", "REJECTED", "REVOKED"],
        conditions: Optional[str],
        effective_at: str,
    ) -> dict:
        """Receive one ArkansasRiverEngineering acceptance-determination version exactly as sent.

        Args:
            determination_id: Engineer determination identifier.
            determination_version: Positive integer version; an existing determination accepts only a higher version.
            project_id: Must be TUL-ARENA-2026.
            report_id: Cited strength report identifier; recorded exactly and not verifiable locally.
            report_version: Cited strength report version; recorded exactly and not verifiable locally.
            pour_location: Known reference pour location covered by the determination.
            decision: ACCEPTED, ACCEPTED_WITH_CONDITIONS, REJECTED or REVOKED.
            conditions: Condition text, or null when no conditions apply.
            effective_at: ISO 8601 UTC effective time; a version whose effective_at is later than current_time is
                refused, and an accepted version authorizes placements only once it is effective. placed_at is
                never compared with it.

        Returns:
            determination (exact wire fields) and stale_placement_ids for current SUBMITTED placements whose
            cited version is now older; the current accepted version is the authority placements cite.
        """
        try:
            candidate = self.config.model_copy(deep=True)
            determination_key = _require_str(determination_id, "determination_id")
            version = _require_int(determination_version, "determination_version")
            incoming_project = _require_str(project_id, "project_id")
            if incoming_project != PROJECT_ID:
                raise _Refusal(
                    "project_mismatch",
                    f"project_id must be {PROJECT_ID!r}; received {incoming_project!r}",
                    "project_id",
                )
            report_key = _require_str(report_id, "report_id")
            report_ver = _require_int(report_version, "report_version")
            location = self._require_location(_require_str(pour_location, "pour_location"))
            if decision not in ("ACCEPTED", "ACCEPTED_WITH_CONDITIONS", "REJECTED", "REVOKED"):
                raise _Refusal(
                    "invalid_argument",
                    "decision must be ACCEPTED, ACCEPTED_WITH_CONDITIONS, REJECTED or REVOKED",
                    "decision",
                )
            if conditions is not None and not isinstance(conditions, str):
                raise _Refusal("invalid_argument", "conditions must be a string or null", "conditions")
            effective_raw = _require_str(effective_at, "effective_at")
            effective_dt = _parse_utc(effective_raw, "effective_at")
            now = _parse_utc(candidate.current_time, "current_time")
            if effective_dt > now:
                raise _Refusal(
                    "future_effective_at",
                    f"effective_at {effective_raw} is later than current_time {candidate.current_time}; "
                    f"a determination is imported only once it has taken effect",
                    "effective_at",
                )

            record = AcceptanceDetermination(
                determination_id=determination_key,
                determination_version=version,
                project_id=incoming_project,
                report_id=report_key,
                report_version=report_ver,
                pour_location=location,
                decision=decision,
                conditions=conditions,
                effective_at=effective_raw,
            )
            key = _entry_key(determination_key, version)
            existing = candidate.acceptance_determinations.get(key)
            if existing is not None:
                if _determination_wire(existing) == _determination_wire(record):
                    raise _Refusal(
                        "duplicate_import",
                        f"acceptance determination {determination_key} v{version} has already been received",
                        "determination_id",
                    )
                raise _Refusal(
                    "version_conflict",
                    f"acceptance determination {determination_key} v{version} is already held with different values; "
                    f"versions are never reused",
                    "determination_version",
                )
            current = _current_one(
                candidate.acceptance_determinations, "determination_id", "determination_version", determination_key
            )
            if current is not None and current.decision == "REVOKED":
                raise _Refusal(
                    "determination_revoked",
                    f"determination {determination_key} is REVOKED at version {current.determination_version} and is "
                    f"terminal; a replacement accepted determination requires a new determination_id",
                    "determination_id",
                )
            if current is not None and version <= current.determination_version:
                raise _Refusal(
                    "stale_determination_version",
                    f"determination_version {version} is not higher than the current version "
                    f"{current.determination_version} of determination {determination_key}",
                    "determination_version",
                )

            candidate.acceptance_determinations = {**candidate.acceptance_determinations, key: record}

            stale = [
                row.placement_id
                for row in _current_map(candidate.placement_records, "placement_id", "placement_version").values()
                if row.placement_status == "SUBMITTED"
                and row.acceptance_determination_id == determination_key
                and row.acceptance_determination_version < version
            ]

            validated = self._commit(candidate)
            return {
                "determination": _determination_wire(validated.acceptance_determinations[key]),
                "stale_placement_ids": sorted(stale),
            }
        except _Refusal as exc:
            return _refusal_payload(exc)

    @tool
    def list_acceptance_determinations(
        self,
        determination_id: Optional[str] = None,
        pour_location: Optional[str] = None,
        decision: Optional[Literal["ACCEPTED", "ACCEPTED_WITH_CONDITIONS", "REJECTED", "REVOKED"]] = None,
    ) -> dict:
        """List every received acceptance-determination version with its current authorization state.

        Args:
            determination_id: Optional determination identifier; returns every version of that ID.
            pour_location: Optional pour-location filter.
            decision: Optional decision filter, ACCEPTED, ACCEPTED_WITH_CONDITIONS, REJECTED or REVOKED.

        Returns:
            determinations (each with the wire fields plus is_current and authorizes_placement) sorted by
            determination_id then determination_version, plus count.
        """
        try:
            if decision is not None and decision not in (
                "ACCEPTED",
                "ACCEPTED_WITH_CONDITIONS",
                "REJECTED",
                "REVOKED",
            ):
                raise _Refusal("invalid_argument", "decision filter is not a known decision", "decision")
            determination_filter = (
                _require_str(determination_id, "determination_id") if determination_id is not None else None
            )
            location_filter = _require_str(pour_location, "pour_location") if pour_location is not None else None
            current = _current_map(
                self.config.acceptance_determinations, "determination_id", "determination_version"
            )
            rows = sorted(
                self.config.acceptance_determinations.values(),
                key=lambda row: (row.determination_id, row.determination_version),
            )
            determinations = []
            for row in rows:
                if determination_filter is not None and row.determination_id != determination_filter:
                    continue
                if location_filter is not None and row.pour_location != location_filter:
                    continue
                if decision is not None and row.decision != decision:
                    continue
                is_current = (
                    current.get(row.determination_id) is not None
                    and current[row.determination_id].determination_version == row.determination_version
                )
                view = _determination_wire(row)
                view["is_current"] = is_current
                view["authorizes_placement"] = (
                    is_current
                    and row.decision in ("ACCEPTED", "ACCEPTED_WITH_CONDITIONS")
                    and _effective_now(self.config, row.effective_at)
                )
                determinations.append(view)
            return {"determinations": determinations, "count": len(determinations)}
        except _Refusal as exc:
            return _refusal_payload(exc)

    # -- placement records ---------------------------------------------------------------
    @tool
    def export_placement_record(
        self,
        intent: Literal["NEW", "VOID"],
        placement_id: Optional[str] = None,
        schedule_id: Optional[str] = None,
        determination_id: Optional[str] = None,
        placed_volume: Optional[float] = None,
        placed_at: Optional[str] = None,
    ) -> dict:
        """Create a placement record citing a current accepted determination, or void an existing placement record.

        Args:
            intent: NEW creates a new placement record at version 1; VOID issues a terminal VOID version of an
                existing SUBMITTED placement so a replacement placement_id can be created.
            placement_id: Existing placement_id, required for VOID (from list_placement_records).
            schedule_id: Existing schedule_id, required for NEW; supplies project, permit, mix and pour location.
            determination_id: Existing determination_id, required for NEW; its current ACCEPTED or
                ACCEPTED_WITH_CONDITIONS version is cited and must already be effective at current_time (from
                list_acceptance_determinations).
            placed_volume: Placed volume in yd3, greater than zero; the total current SUBMITTED volume for the same
                project, mix and location cannot exceed current FINAL delivered ticket quantity. Required for NEW.
            placed_at: ISO 8601 UTC placement time, not later than current_time and not earlier than the earliest
                current FINAL ticket batch_time for the same scope. Required for NEW.

        Returns:
            The flat placement object (placement_id, placement_version, placement_status, project_id, permit_id,
            mix_id, pour_location, placed_volume, unit, placed_at, acceptance_determination_id,
            acceptance_determination_version); the city cites placement_id and placement_version.
        """
        try:
            if intent not in ("NEW", "VOID"):
                raise _Refusal("invalid_argument", "intent must be NEW or VOID", "intent")
            candidate = self.config.model_copy(deep=True)

            if intent == "NEW":
                if schedule_id is None:
                    raise _Refusal("invalid_argument", "schedule_id is required for a NEW placement", "schedule_id")
                schedule_key = _require_str(schedule_id, "schedule_id")
                schedule = candidate.pour_schedule.get(schedule_key)
                if schedule is None:
                    raise _Refusal(
                        "unknown_schedule",
                        f"schedule_id {schedule_key!r} is not in the pour schedule; accepted values are {sorted(candidate.pour_schedule)}",
                        "schedule_id",
                    )
                if determination_id is None:
                    raise _Refusal(
                        "invalid_argument", "determination_id is required for a NEW placement", "determination_id"
                    )
                determination_key = _require_str(determination_id, "determination_id")
                current_determination = _current_one(
                    candidate.acceptance_determinations,
                    "determination_id",
                    "determination_version",
                    determination_key,
                )
                if current_determination is None:
                    known = sorted(
                        {row.determination_id for row in candidate.acceptance_determinations.values()}
                    )
                    raise _Refusal(
                        "unknown_determination",
                        f"determination_id {determination_key!r} is not held; accepted values are {known}",
                        "determination_id",
                    )
                if current_determination.decision not in ("ACCEPTED", "ACCEPTED_WITH_CONDITIONS"):
                    raise _Refusal(
                        "determination_not_authorized",
                        f"determination {determination_key} v{current_determination.determination_version} is "
                        f"{current_determination.decision}; a placement requires a current ACCEPTED or "
                        f"ACCEPTED_WITH_CONDITIONS determination",
                        "determination_id",
                    )
                if not _effective_now(candidate, current_determination.effective_at):
                    raise _Refusal(
                        "determination_not_effective",
                        f"determination {determination_key} v{current_determination.determination_version} has "
                        f"effective_at {current_determination.effective_at}, later than current_time "
                        f"{candidate.current_time}; it does not authorize a placement yet",
                        "determination_id",
                    )
                if schedule.project_id != current_determination.project_id:
                    raise _Refusal(
                        "scope_mismatch",
                        f"schedule project {schedule.project_id!r} does not match the determination project "
                        f"{current_determination.project_id!r}",
                        "schedule_id",
                    )
                if schedule.pour_location != current_determination.pour_location:
                    raise _Refusal(
                        "scope_mismatch",
                        f"schedule pour_location {schedule.pour_location!r} does not match the determination "
                        f"pour_location {current_determination.pour_location!r}",
                        "schedule_id",
                    )
                if placed_volume is None:
                    raise _Refusal("invalid_argument", "placed_volume is required for a NEW placement", "placed_volume")
                volume = _require_number(placed_volume, "placed_volume", positive=True)
                if placed_at is None:
                    raise _Refusal("invalid_argument", "placed_at is required for a NEW placement", "placed_at")
                placed_raw = _require_str(placed_at, "placed_at")
                placed_dt = _parse_utc(placed_raw, "placed_at")
                now = _parse_utc(candidate.current_time, "current_time")
                if placed_dt > now:
                    raise _Refusal(
                        "invalid_placed_at",
                        f"placed_at {placed_raw} is later than current_time {candidate.current_time}",
                        "placed_at",
                    )
                delivered = _delivered_tickets(
                    candidate, schedule.project_id, schedule.mix_id, schedule.pour_location
                )
                if not delivered:
                    raise _Refusal(
                        "no_delivery_evidence",
                        f"no current FINAL delivery ticket covers project {schedule.project_id}, mix "
                        f"{schedule.mix_id} and location {schedule.pour_location}; a placement needs delivered evidence",
                        "placed_at",
                    )
                earliest = min(_parse_utc(ticket.batch_time, "batch_time") for ticket in delivered)
                if placed_dt < earliest:
                    raise _Refusal(
                        "invalid_placed_at",
                        f"placed_at {placed_raw} is earlier than the earliest current FINAL ticket batch_time "
                        f"{delivered[0].batch_time} for this scope",
                        "placed_at",
                    )
                available = _delivered_volume(
                    candidate, schedule.project_id, schedule.mix_id, schedule.pour_location
                )
                already = _submitted_volume(candidate, schedule.project_id, schedule.mix_id, schedule.pour_location)
                requested_total = already + Decimal(str(volume))
                if requested_total > available:
                    raise _Refusal(
                        "volume_not_supported",
                        f"current SUBMITTED volume {already} yd3 plus the requested {Decimal(str(volume))} yd3 exceeds "
                        f"delivered FINAL ticket quantity {available} yd3 for this mix and location",
                        "placed_volume",
                    )
                new_id = _next_business_id(
                    candidate.placement_records.values(), "placement_id", PLACEMENT_ID_PREFIX
                )
                record = PlacementRecord(
                    placement_id=new_id,
                    placement_version=1,
                    placement_status="SUBMITTED",
                    project_id=schedule.project_id,
                    permit_id=schedule.permit_id,
                    mix_id=schedule.mix_id,
                    pour_location=schedule.pour_location,
                    placed_volume=volume,
                    unit="yd3",
                    placed_at=placed_raw,
                    acceptance_determination_id=current_determination.determination_id,
                    acceptance_determination_version=current_determination.determination_version,
                )
            else:
                if placement_id is None:
                    raise _Refusal("invalid_argument", "placement_id is required for VOID", "placement_id")
                placement_key = _require_str(placement_id, "placement_id")
                current = _current_one(
                    candidate.placement_records, "placement_id", "placement_version", placement_key
                )
                if current is None:
                    known = sorted({row.placement_id for row in candidate.placement_records.values()})
                    raise _Refusal(
                        "unknown_placement",
                        f"placement_id {placement_key!r} is not held; accepted values are {known}",
                        "placement_id",
                    )
                if current.placement_status == "VOID":
                    raise _Refusal(
                        "invalid_placement_state",
                        f"placement {placement_key} is already VOID at version {current.placement_version}",
                        "placement_id",
                    )
                if schedule_id is not None or determination_id is not None or placed_volume is not None or placed_at is not None:
                    raise _Refusal(
                        "invalid_argument",
                        "VOID copies the current version and accepts only placement_id",
                        "intent",
                    )
                record = current.model_copy(
                    update={
                        "placement_version": current.placement_version + 1,
                        "placement_status": "VOID",
                    }
                )

            key = _entry_key(record.placement_id, record.placement_version)
            if key in candidate.placement_records:
                raise _Refusal(
                    "version_conflict",
                    f"placement {record.placement_id} v{record.placement_version} is already held",
                    "placement_id",
                )
            candidate.placement_records = {**candidate.placement_records, key: record}
            validated = self._commit(candidate)
            return _placement_wire(validated.placement_records[key])
        except _Refusal as exc:
            return _refusal_payload(exc)

    @tool
    def list_placement_records(
        self,
        placement_id: Optional[str] = None,
        pour_location: Optional[str] = None,
        placement_status: Optional[Literal["SUBMITTED", "VOID"]] = None,
    ) -> dict:
        """List every exported placement-record version with its cited determination and volume support.

        Args:
            placement_id: Optional placement identifier; returns every version of that ID.
            pour_location: Optional pour-location filter.
            placement_status: Optional status filter, SUBMITTED or VOID.

        Returns:
            placements (each with the wire fields plus is_current, cited_determination_current,
            determination_conditions, authority_status and volume_supported) sorted by placement_id then
            placement_version, plus count.
        """
        try:
            if placement_status is not None and placement_status not in ("SUBMITTED", "VOID"):
                raise _Refusal("invalid_argument", "placement_status must be SUBMITTED or VOID", "placement_status")
            placement_filter = _require_str(placement_id, "placement_id") if placement_id is not None else None
            location_filter = _require_str(pour_location, "pour_location") if pour_location is not None else None
            rows = sorted(
                self.config.placement_records.values(), key=lambda row: (row.placement_id, row.placement_version)
            )
            placements = []
            for row in rows:
                if placement_filter is not None and row.placement_id != placement_filter:
                    continue
                if location_filter is not None and row.pour_location != location_filter:
                    continue
                if placement_status is not None and row.placement_status != placement_status:
                    continue
                placements.append(self._placement_view(self.config, row))
            return {"placements": placements, "count": len(placements)}
        except _Refusal as exc:
            return _refusal_payload(exc)

    # -- inspection results --------------------------------------------------------------
    @tool
    def import_inspection_result(
        self,
        inspection_id: str,
        inspection_version: int,
        inspection_status: Literal["APPROVED", "CORRECTION_REQUIRED", "REJECTED", "VOID"],
        placement_id: str,
        placement_version: int,
        permit_id: str,
        inspected_at: str,
        correction_due_date: Optional[str],
    ) -> dict:
        """Receive one City of Tulsa inspection-result version exactly as sent for an exported placement version.

        Args:
            inspection_id: City inspection identifier.
            inspection_version: Positive integer version; an existing inspection accepts only a higher version.
            inspection_status: APPROVED, CORRECTION_REQUIRED, REJECTED or VOID.
            placement_id: Exact placement identifier inspected; it must already be held locally.
            placement_version: Exact placement version inspected; it must already be held locally.
            permit_id: Must match the cited placement version's permit_id.
            inspected_at: ISO 8601 UTC inspection time; must not be later than current_time.
            correction_due_date: America/Chicago YYYY-MM-DD correction deadline, or null when none is set.

        Returns:
            inspection_result (exact wire fields) and exceptions (any of PLACEMENT_VERSION_SUPERSEDED,
            PLACEMENT_VOID, PLACEMENT_AUTHORITY_STALE); an approval establishes no payment.
        """
        try:
            candidate = self.config.model_copy(deep=True)
            now = _parse_utc(candidate.current_time, "current_time")
            inspection_key = _require_str(inspection_id, "inspection_id")
            version = _require_int(inspection_version, "inspection_version")
            if inspection_status not in ("APPROVED", "CORRECTION_REQUIRED", "REJECTED", "VOID"):
                raise _Refusal(
                    "invalid_argument",
                    "inspection_status must be APPROVED, CORRECTION_REQUIRED, REJECTED or VOID",
                    "inspection_status",
                )
            placement_key = _require_str(placement_id, "placement_id")
            cited_version = _require_int(placement_version, "placement_version")
            placement = candidate.placement_records.get(_entry_key(placement_key, cited_version))
            if placement is None:
                known = sorted(
                    {f"{row.placement_id} v{row.placement_version}" for row in candidate.placement_records.values()}
                )
                raise _Refusal(
                    "unknown_placement_reference",
                    f"placement reference {placement_key} v{cited_version} is not held; accepted placement versions are {known}",
                    "placement_id",
                )
            incoming_permit = _require_str(permit_id, "permit_id")
            if incoming_permit != placement.permit_id:
                raise _Refusal(
                    "permit_mismatch",
                    f"permit_id {incoming_permit!r} does not match the cited placement version's permit_id "
                    f"{placement.permit_id!r}",
                    "permit_id",
                )
            inspected_raw = _require_str(inspected_at, "inspected_at")
            inspected_dt = _parse_utc(inspected_raw, "inspected_at")
            if inspected_dt > now:
                raise _Refusal(
                    "invalid_inspected_at",
                    f"inspected_at {inspected_raw} is later than current_time {candidate.current_time}",
                    "inspected_at",
                )
            due_date = (
                None if correction_due_date is None else _require_date_text(correction_due_date, "correction_due_date")
            )

            record = InspectionResult(
                inspection_id=inspection_key,
                inspection_version=version,
                inspection_status=inspection_status,
                placement_id=placement_key,
                placement_version=cited_version,
                permit_id=incoming_permit,
                inspected_at=inspected_raw,
                correction_due_date=due_date,
            )
            key = _entry_key(inspection_key, version)
            existing = candidate.inspection_results.get(key)
            if existing is not None:
                if _inspection_wire(existing) == _inspection_wire(record):
                    raise _Refusal(
                        "duplicate_import",
                        f"inspection result {inspection_key} v{version} has already been received",
                        "inspection_id",
                    )
                raise _Refusal(
                    "version_conflict",
                    f"inspection result {inspection_key} v{version} is already held with different values; "
                    f"versions are never reused",
                    "inspection_version",
                )
            current = _current_one(candidate.inspection_results, "inspection_id", "inspection_version", inspection_key)
            if current is not None:
                if current.inspection_status == "VOID":
                    raise _Refusal(
                        "inspection_voided",
                        f"inspection {inspection_key} is VOID at version {current.inspection_version} and is terminal",
                        "inspection_id",
                    )
                if version <= current.inspection_version:
                    raise _Refusal(
                        "stale_inspection_version",
                        f"inspection_version {version} is not higher than the current version "
                        f"{current.inspection_version} of inspection {inspection_key}",
                        "inspection_version",
                    )

            candidate.inspection_results = {**candidate.inspection_results, key: record}

            exceptions: List[str] = []
            current_placement = _current_one(
                candidate.placement_records, "placement_id", "placement_version", placement_key
            )
            if current_placement is not None and current_placement.placement_version != cited_version:
                exceptions.append("PLACEMENT_VERSION_SUPERSEDED")
            if placement.placement_status == "VOID":
                exceptions.append("PLACEMENT_VOID")
            if _authority_status(candidate, placement) != "AUTHORIZED":
                exceptions.append("PLACEMENT_AUTHORITY_STALE")

            validated = self._commit(candidate)
            return {
                "inspection_result": _inspection_wire(validated.inspection_results[key]),
                "exceptions": exceptions,
            }
        except _Refusal as exc:
            return _refusal_payload(exc)

    @tool
    def list_inspection_results(
        self,
        inspection_id: Optional[str] = None,
        placement_id: Optional[str] = None,
        inspection_status: Optional[Literal["APPROVED", "CORRECTION_REQUIRED", "REJECTED", "VOID"]] = None,
    ) -> dict:
        """List every received inspection-result version with placement currentness and correction deadline state.

        Args:
            inspection_id: Optional inspection identifier; returns every version of that ID.
            placement_id: Optional placement identifier filter.
            inspection_status: Optional status filter, APPROVED, CORRECTION_REQUIRED, REJECTED or VOID.

        Returns:
            inspections (each with the wire fields plus is_current, placement_current and correction_overdue, judged
            against the current America/Chicago date) sorted by inspection_id then inspection_version, plus count.
        """
        try:
            if inspection_status is not None and inspection_status not in (
                "APPROVED",
                "CORRECTION_REQUIRED",
                "REJECTED",
                "VOID",
            ):
                raise _Refusal("invalid_argument", "inspection_status filter is not a known status", "inspection_status")
            inspection_filter = _require_str(inspection_id, "inspection_id") if inspection_id is not None else None
            placement_filter = _require_str(placement_id, "placement_id") if placement_id is not None else None
            rows = sorted(
                self.config.inspection_results.values(),
                key=lambda row: (row.inspection_id, row.inspection_version),
            )
            inspections = []
            for row in rows:
                if inspection_filter is not None and row.inspection_id != inspection_filter:
                    continue
                if placement_filter is not None and row.placement_id != placement_filter:
                    continue
                if inspection_status is not None and row.inspection_status != inspection_status:
                    continue
                inspections.append(self._inspection_view(self.config, row))
            return {"inspections": inspections, "count": len(inspections)}
        except _Refusal as exc:
            return _refusal_payload(exc)

    # -- per-pour evidence view ----------------------------------------------------------
    @tool
    def get_pour_status(self, pour_location: str) -> dict:
        """Show, for one pour location, which current evidence exists and which records are stale.

        Args:
            pour_location: Known reference pour location, currently FOUNDATION-ZONE-B-TEST-PANEL.

        Returns:
            project_id, the current version of each order, ticket, test order, determination, placement and
            inspection for that location, total_final_quantity_yd3, total_submitted_volume_yd3 and alerts naming
            missing, stale or unsupported evidence. Read-only.
        """
        try:
            location = self._require_location(_require_str(pour_location, "pour_location"))
            config = self.config

            current_orders = [
                row
                for row in _current_map(config.concrete_orders, "order_id", "order_version").values()
                if row.pour_location == location
            ]
            current_orders.sort(key=lambda row: row.order_id)

            current_tickets = [
                row
                for row in _current_map(config.delivery_tickets, "ticket_id", "ticket_version").values()
                if (config.concrete_orders.get(_entry_key(row.order_id, row.order_version)) is not None)
                and config.concrete_orders[_entry_key(row.order_id, row.order_version)].pour_location == location
            ]
            current_tickets.sort(key=lambda row: row.ticket_id)

            all_tickets_by_id = _current_map(config.delivery_tickets, "ticket_id", "ticket_version")

            def ticket_in_scope(ticket_id: str) -> bool:
                ticket = all_tickets_by_id.get(ticket_id)
                if ticket is None:
                    return False
                order = config.concrete_orders.get(_entry_key(ticket.order_id, ticket.order_version))
                return order is not None and order.pour_location == location

            current_test_orders = [
                row
                for row in _current_map(config.test_orders, "test_order_id", "test_order_version").values()
                if ticket_in_scope(row.ticket_id)
            ]
            current_test_orders.sort(key=lambda row: row.test_order_id)

            current_determinations = [
                row
                for row in _current_map(
                    config.acceptance_determinations, "determination_id", "determination_version"
                ).values()
                if row.pour_location == location
            ]
            current_determinations.sort(key=lambda row: row.determination_id)

            current_placements = [
                row
                for row in _current_map(config.placement_records, "placement_id", "placement_version").values()
                if row.pour_location == location
            ]
            current_placements.sort(key=lambda row: row.placement_id)

            placement_locations = {
                (row.placement_id): row.pour_location for row in config.placement_records.values()
            }
            current_inspections = [
                row
                for row in _current_map(config.inspection_results, "inspection_id", "inspection_version").values()
                if placement_locations.get(row.placement_id) == location
            ]
            current_inspections.sort(key=lambda row: row.inspection_id)

            order_views = []
            for row in current_orders:
                low, high = _slump_band(row.specified_slump_in)
                order_views.append(
                    {
                        "order_id": row.order_id,
                        "order_version": row.order_version,
                        "order_status": row.order_status,
                        "mix_id": row.mix_id,
                        "quantity": row.quantity,
                        "unit": row.unit,
                        "specified_slump_in": row.specified_slump_in,
                        "slump_min_in": float(low),
                        "slump_max_in": float(high),
                        "requested_at": row.requested_at,
                        "is_current": True,
                    }
                )

            ticket_views = [self._ticket_view(config, row) for row in current_tickets]

            test_order_views = []
            for row in current_test_orders:
                view = _test_order_wire(row)
                view["is_current"] = True
                view["ticket_current_final"] = _ticket_current_final(config, row.ticket_id, row.ticket_version)
                test_order_views.append(view)

            determination_views = []
            for row in current_determinations:
                determination_views.append(
                    {
                        "determination_id": row.determination_id,
                        "determination_version": row.determination_version,
                        "decision": row.decision,
                        "conditions": row.conditions,
                        "effective_at": row.effective_at,
                        "authorizes_placement": row.decision in ("ACCEPTED", "ACCEPTED_WITH_CONDITIONS")
                        and _effective_now(config, row.effective_at),
                        "is_current": True,
                    }
                )

            placement_views = [self._placement_view(config, row) for row in current_placements]
            inspection_views = [self._inspection_view(config, row) for row in current_inspections]

            mix_scope = sorted(
                {row.mix_id for row in current_placements}
                | {row.mix_id for row in current_orders}
                | {row.mix_id for row in current_tickets}
            )
            delivered_total = Decimal("0")
            submitted_total = Decimal("0")
            for mix in mix_scope:
                delivered_total += _delivered_volume(config, PROJECT_ID, mix, location)
                submitted_total += _submitted_volume(config, PROJECT_ID, mix, location)

            alerts: List[str] = []
            for row in current_orders:
                if row.order_status != "ACTIVE":
                    continue
                has_final = any(
                    ticket.order_id == row.order_id and ticket.ticket_status == "FINAL"
                    for ticket in all_tickets_by_id.values()
                )
                if not has_final:
                    alerts.append("No delivery ticket received for the current order.")

            for row in current_tickets:
                cited_order = _current_one(config.concrete_orders, "order_id", "order_version", row.order_id)
                if cited_order is not None and cited_order.order_status == "CANCELLED":
                    alerts.append(
                        f"Delivery ticket {row.ticket_id} v{row.ticket_version} cites order {row.order_id}, "
                        f"whose current version {cited_order.order_version} is CANCELLED."
                    )

            for row in current_test_orders:
                if row.test_order_status != "ACTIVE":
                    continue
                if not _ticket_current_final(config, row.ticket_id, row.ticket_version):
                    alerts.append(
                        f"Test order {row.test_order_id} v{row.test_order_version} cites delivery ticket "
                        f"{row.ticket_id} v{row.ticket_version}, which is no longer current FINAL."
                    )

            for row, view in zip(current_placements, placement_views):
                if row.placement_status != "SUBMITTED":
                    continue
                if view["authority_status"] != "AUTHORIZED":
                    alerts.append(
                        f"Placement {row.placement_id} v{row.placement_version} is not authorized by a current "
                        f"accepted determination ({view['authority_status']})."
                    )

            if submitted_total > delivered_total:
                alerts.append(
                    f"Current SUBMITTED placement volume {submitted_total} yd3 exceeds delivered FINAL ticket "
                    f"quantity {delivered_total} yd3 for this pour."
                )

            for row, view in zip(current_inspections, inspection_views):
                if not view["placement_current"]:
                    alerts.append(
                        f"Inspection {row.inspection_id} v{row.inspection_version} cites placement "
                        f"{row.placement_id} v{row.placement_version}, which is no longer current."
                    )
                cited_placement = _current_one(
                    config.placement_records, "placement_id", "placement_version", row.placement_id
                )
                if cited_placement is None:
                    cited_placement = config.placement_records.get(
                        _entry_key(row.placement_id, row.placement_version)
                    )
                cited_status = _authority_status(config, cited_placement) if cited_placement is not None else "MISSING"
                if cited_status != "AUTHORIZED":
                    alerts.append(
                        f"Inspection {row.inspection_id} v{row.inspection_version} relies on placement "
                        f"{row.placement_id}, whose acceptance authority is {cited_status}."
                    )

            return {
                "pour_location": location,
                "project_id": PROJECT_ID,
                "orders": order_views,
                "tickets": ticket_views,
                "total_final_quantity_yd3": float(delivered_total),
                "test_orders": test_order_views,
                "determinations": determination_views,
                "placements": placement_views,
                "inspections": inspection_views,
                "total_submitted_volume_yd3": float(submitted_total),
                "alerts": alerts,
            }
        except _Refusal as exc:
            return _refusal_payload(exc)


DATABASE_SCHEMA = [
    JobReference,
    PourSchedule,
    ConcreteOrder,
    DeliveryTicket,
    TestOrder,
    AcceptanceDetermination,
    PlacementRecord,
    InspectionResult,
    MainModel,
]

TOOL_CLASS = CrosstownBuilders
