"""RedForkReadyMix — ready-mix dispatch desk for the Crosstown Arena foundation, Tulsa OK.

The dispatcher imports contractor concrete orders, reserves trucks locally, issues
versioned delivery tickets to CrosstownBuilders and SoonerMaterialsLab, and corrects or
voids tickets by exporting a higher ticket version.
"""

import math
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

UTC = timezone.utc

RECIPIENT_BUILDERS = "CROSSTOWN_BUILDERS"
RECIPIENT_LAB = "SOONER_MATERIALS_LAB"
RECIPIENTS: Tuple[str, str] = (RECIPIENT_BUILDERS, RECIPIENT_LAB)

_TICKET_WIRE_KEYS: Tuple[str, ...] = (
    "ticket_id",
    "ticket_version",
    "ticket_status",
    "order_id",
    "order_version",
    "project_id",
    "mix_id",
    "batch_time",
    "quantity",
    "unit",
    "slump_in",
    "concrete_temp_f",
    "truck_id",
)


# --------------------------------------------------------------------------- helpers
def _order_key(order_id: str, order_version: int) -> str:
    return f"{order_id}@{order_version}"


def _ticket_key(ticket_id: str, ticket_version: int) -> str:
    return f"{ticket_id}@{ticket_version}"


def _parse_ts(value: str, field_name: str = "timestamp") -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be an ISO 8601 date-time string, got {value!r}")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(
            f"{field_name} must be an ISO 8601 date-time string such as 2026-06-16T12:45:00Z, got {value!r}"
        ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _fmt_ts(value: datetime) -> str:
    return value.astimezone(UTC).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _dec(value: float) -> Decimal:
    return Decimal(str(value))


def _fmt_num(value: Decimal) -> str:
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _error(code: str, message: str, field: Optional[str] = None) -> Dict[str, object]:
    body: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


def _text(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string, got {value!r}")
    return value


def _number(value: object, field_name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field_name} must be a number, got {type(value).__name__}")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{field_name} must be a finite number, got {value!r}")
    return number


def _integer(value: object, field_name: str, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field_name} must be an integer, got {type(value).__name__}")
    if value < minimum:
        raise ValueError(f"{field_name} must be an integer >= {minimum}, got {value}")
    return value


def _boolean(value: object, field_name: str) -> bool:
    if value is None:
        return False
    if not isinstance(value, bool):
        raise ValueError(f"{field_name} must be a boolean, got {type(value).__name__}")
    return value


def _payload_of(row: "DeliveryTicketVersion") -> "TicketPayload":
    return TicketPayload(**{key: getattr(row, key) for key in _TICKET_WIRE_KEYS})


def _wire_of(row: "DeliveryTicketVersion") -> Dict[str, object]:
    return {key: getattr(row, key) for key in _TICKET_WIRE_KEYS}


# --------------------------------------------------------------------------- models
class ProjectReference(BaseModel):
    project_id: str = Field(description="Project reference ID such as TUL-ARENA-2026.")
    name: str = Field(description="Project name.")
    location: str = Field(description="Project location.")
    time_zone: str = Field(description="IANA time zone used for local calendar dates and deadlines.")
    permit_id: str = Field(description="Permit ID carried as order metadata; RedFork never gates dispatch on it.")
    permit_name: str = Field(description="Permit name for reference display.")
    pour_location: str = Field(description="Pour location carried on orders; never part of the ticket wire.")


class MixDesign(BaseModel):
    mix_id: str = Field(description="Mix design reference ID such as MD-17-2500.")
    name: str = Field(description="Mix design name.")
    required_strength_psi: int = Field(description="Reference strength in psi; RedFork does not evaluate strength.")
    break_age_days: int = Field(description="Reference break age in days; RedFork does not evaluate strength.")


class BatchPlant(BaseModel):
    plant_id: str = Field(description="Local batch plant ID such as PLANT-TUL-01.")
    name: str = Field(description="Batch plant name.")
    location: str = Field(description="Batch plant location.")


class Truck(BaseModel):
    truck_id: str = Field(description="Local fleet identifier such as TRK-11.")
    capacity_yd3: float = Field(description="Nominal mixer capacity in cubic yards.")
    serviceable: bool = Field(description="Whether the truck may serve a new dispatch or ticket.")


class SlumpTolerance(BaseModel):
    kind: Literal["NOMINAL", "MAXIMUM"] = Field(description="Whether the specified slump is nominal or a maximum.")
    specified_slump_range: str = Field(description="Human readable band the tolerance applies to.")
    tolerance_low_in: float = Field(description="Low side tolerance in inches.")
    tolerance_high_in: float = Field(description="High side tolerance in inches.")


class ReceivedConcreteOrder(BaseModel):
    order_id: str = Field(description="Peer-owned order business ID; RedFork never allocates it.")
    order_version: int = Field(ge=1, description="Positive integer version; immutable and never reused.")
    order_status: Literal["ACTIVE", "CANCELLED"] = Field(description="Current version status gates new scheduling and exports.")
    project_id: str = Field(description="Project reference ID; must match a project row.")
    permit_id: str = Field(description="Permit metadata carried with the order; never validated as a gate.")
    mix_id: str = Field(description="Mix reference ID; must match a mix row.")
    pour_location: str = Field(description="Order pour location; not present on the ticket wire.")
    quantity: float = Field(gt=0, description="Authorized volume in cubic yards; decimals preserved.")
    unit: Literal["yd3"] = Field(default="yd3", description="Fixed unit literal yd3.")
    specified_slump_in: float = Field(ge=0, description="Contractor-specified slump in inches.")
    requested_at: str = Field(description="Contractor requested timing in ISO 8601 UTC; not a hard scheduling rule.")
    received_at: str = Field(description="Local receipt timestamp in ISO 8601 UTC.")
    is_current: bool = Field(default=False, description="True only for the highest version actually received.")


class DispatchSchedule(BaseModel):
    schedule_id: str = Field(description="Local schedule identifier allocated by RedFork.")
    order_id: str = Field(description="Exact order_id reserved by this schedule.")
    order_version: int = Field(ge=1, description="Exact order_version reserved by this schedule.")
    truck_id: str = Field(description="Reserved truck from the local fleet reference.")
    planned_batch_time: str = Field(description="Planned batching time in ISO 8601 UTC.")
    planned_quantity: float = Field(gt=0, description="Planned load volume in cubic yards.")
    unit: Literal["yd3"] = Field(default="yd3", description="Fixed unit literal yd3.")
    status: Literal["SCHEDULED", "CANCELLED", "TICKETED"] = Field(description="Local reservation state.")
    ticket_id: Optional[str] = Field(default=None, description="Ticket business ID linked after export; null before.")
    created_at: str = Field(description="Local creation timestamp in ISO 8601 UTC.")
    updated_at: str = Field(description="Local last-change timestamp in ISO 8601 UTC.")


class TicketDraft(BaseModel):
    draft_id: str = Field(description="Local draft identifier allocated by RedFork.")
    draft_kind: Literal["NEW", "CORRECTION", "VOID"] = Field(description="Kind of unsent draft.")
    ticket_id: Optional[str] = Field(default=None, description="Existing ticket ID for CORRECTION or VOID drafts; null for NEW.")
    base_ticket_version: Optional[int] = Field(default=None, ge=1, description="Exported version the draft is based on; null for NEW.")
    order_id: str = Field(description="Exact order reference copied from the order or exported ticket.")
    order_version: int = Field(ge=1, description="Exact order version copied from the order or exported ticket.")
    project_id: str = Field(description="Project copied from the referenced order version.")
    mix_id: str = Field(description="Mix copied from the referenced order version.")
    truck_id: str = Field(description="Truck intended for the physical load.")
    batch_time: str = Field(description="Actual batching time in ISO 8601 UTC; not a discharge timestamp.")
    quantity: float = Field(gt=0, description="Load volume in cubic yards.")
    unit: Literal["yd3"] = Field(default="yd3", description="Fixed unit literal yd3.")
    slump_in: float = Field(ge=0, description="RedFork-recorded slump in inches.")
    concrete_temp_f: float = Field(description="RedFork-recorded concrete temperature in degrees Fahrenheit.")
    schedule_id: Optional[str] = Field(default=None, description="Optional local schedule link; null when untied.")
    planned_ticket_status: Literal["FINAL", "VOID"] = Field(description="Status the export will carry.")
    created_at: str = Field(description="Local creation timestamp in ISO 8601 UTC.")
    updated_at: str = Field(description="Local last-change timestamp in ISO 8601 UTC.")


class TicketPayload(BaseModel):
    ticket_id: str = Field(description="RedFork-allocated ticket business ID.")
    ticket_version: int = Field(ge=1, description="Ticket version; strictly increasing and never reused.")
    ticket_status: Literal["FINAL", "VOID"] = Field(description="FINAL or VOID; VOID is terminal for the ticket.")
    order_id: str = Field(description="Exact order reference.")
    order_version: int = Field(ge=1, description="Exact order version in force for the load.")
    project_id: str = Field(description="Project copied from the referenced order version.")
    mix_id: str = Field(description="Mix copied from the referenced order version.")
    batch_time: str = Field(description="Actual batching time in ISO 8601 UTC.")
    quantity: float = Field(gt=0, description="Load volume in cubic yards.")
    unit: Literal["yd3"] = Field(default="yd3", description="Fixed unit literal yd3.")
    slump_in: float = Field(ge=0, description="RedFork-recorded slump in inches.")
    concrete_temp_f: float = Field(description="RedFork-recorded concrete temperature in degrees Fahrenheit.")
    truck_id: str = Field(description="Actual truck carrying the load.")


class DeliveryTicketVersion(TicketPayload):
    is_current: bool = Field(default=False, description="True only for the highest exported version of this ticket_id.")
    schedule_id: Optional[str] = Field(default=None, description="Local schedule link retained for audit; null when untied.")


class TicketExport(BaseModel):
    export_id: str = Field(description="Local export record identifier.")
    ticket_id: str = Field(description="Exported ticket business ID.")
    ticket_version: int = Field(ge=1, description="Exported ticket version.")
    recipient: Literal["CROSSTOWN_BUILDERS", "SOONER_MATERIALS_LAB"] = Field(description="Recipient of this send record.")
    sent_at: str = Field(description="Local send timestamp in ISO 8601 UTC.")
    payload_snapshot: TicketPayload = Field(description="Exact ticket wire payload sent to this recipient.")


# --------------------------------------------------------------------------- defaults
def _default_projects() -> Dict[str, ProjectReference]:
    return {
        "TUL-ARENA-2026": ProjectReference(
            project_id="TUL-ARENA-2026",
            name="Crosstown Arena Foundation",
            location="Tulsa, Oklahoma, United States",
            time_zone="America/Chicago",
            permit_id="TUL-BP-2026-0451",
            permit_name="City of Tulsa foundation permit",
            pour_location="FOUNDATION-ZONE-B-TEST-PANEL",
        )
    }


def _default_mixes() -> Dict[str, MixDesign]:
    return {
        "MD-17-2500": MixDesign(
            mix_id="MD-17-2500",
            name="4000 psi foundation mix",
            required_strength_psi=4000,
            break_age_days=28,
        )
    }


def _default_plants() -> Dict[str, BatchPlant]:
    return {
        "PLANT-TUL-01": BatchPlant(
            plant_id="PLANT-TUL-01",
            name="RedFork Ready Mix — Tulsa plant",
            location="Tulsa, Oklahoma, United States",
        )
    }


def _default_trucks() -> Dict[str, Truck]:
    return {
        "TRK-09": Truck(truck_id="TRK-09", capacity_yd3=8.0, serviceable=True),
        "TRK-11": Truck(truck_id="TRK-11", capacity_yd3=10.5, serviceable=True),
        "TRK-14": Truck(truck_id="TRK-14", capacity_yd3=10.5, serviceable=True),
        "TRK-17": Truck(truck_id="TRK-17", capacity_yd3=10.5, serviceable=True),
        "TRK-05": Truck(truck_id="TRK-05", capacity_yd3=8.0, serviceable=False),
    }


def _default_slump_tolerances() -> List[SlumpTolerance]:
    return [
        SlumpTolerance(kind="NOMINAL", specified_slump_range="below 2 in", tolerance_low_in=-0.5, tolerance_high_in=0.5),
        SlumpTolerance(kind="NOMINAL", specified_slump_range="2-4 in", tolerance_low_in=-1.0, tolerance_high_in=1.0),
        SlumpTolerance(kind="NOMINAL", specified_slump_range="above 4 in", tolerance_low_in=-1.5, tolerance_high_in=1.5),
        SlumpTolerance(kind="MAXIMUM", specified_slump_range="below 3 in", tolerance_low_in=0.0, tolerance_high_in=1.5),
        SlumpTolerance(kind="MAXIMUM", specified_slump_range="above 3 in", tolerance_low_in=0.0, tolerance_high_in=2.5),
    ]


def _default_orders() -> Dict[str, ReceivedConcreteOrder]:
    opening = ReceivedConcreteOrder(
        order_id="CO-2026-0042",
        order_version=1,
        order_status="ACTIVE",
        project_id="TUL-ARENA-2026",
        permit_id="TUL-BP-2026-0451",
        mix_id="MD-17-2500",
        pour_location="FOUNDATION-ZONE-B-TEST-PANEL",
        quantity=10.0,
        unit="yd3",
        specified_slump_in=4.0,
        requested_at="2026-06-16T12:30:00Z",
        received_at="2026-06-15T13:00:00Z",
        is_current=True,
    )
    return {_order_key(opening.order_id, opening.order_version): opening}


# --------------------------------------------------------------------------- state
class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-06-15T13:00:00+00:00",
        description="Environment clock in ISO 8601 UTC; advanced by the runtime and read by tools.",
    )
    projects: Dict[str, ProjectReference] = Field(
        default_factory=_default_projects, description="Project reference rows keyed by project_id."
    )
    mixes: Dict[str, MixDesign] = Field(
        default_factory=_default_mixes, description="Mix design reference rows keyed by mix_id."
    )
    plants: Dict[str, BatchPlant] = Field(
        default_factory=_default_plants, description="Batch plant reference rows keyed by plant_id."
    )
    trucks: Dict[str, Truck] = Field(
        default_factory=_default_trucks, description="Fleet reference rows keyed by truck_id."
    )
    slump_tolerances: List[SlumpTolerance] = Field(
        default_factory=_default_slump_tolerances,
        description="ASTM C94 nominal and maximum slump tolerance lookup; dispatch context only, never an export gate.",
    )
    concrete_orders: Dict[str, ReceivedConcreteOrder] = Field(
        default_factory=_default_orders,
        description="Received contractor order versions keyed by '<order_id>@<order_version>'.",
    )
    dispatch_schedules: Dict[str, DispatchSchedule] = Field(
        default_factory=dict, description="Local truck reservations keyed by schedule_id."
    )
    ticket_drafts: Dict[str, TicketDraft] = Field(
        default_factory=dict, description="Open unsent ticket drafts keyed by draft_id."
    )
    delivery_tickets: Dict[str, DeliveryTicketVersion] = Field(
        default_factory=dict,
        description="Exported delivery ticket versions keyed by '<ticket_id>@<ticket_version>'.",
    )
    ticket_exports: Dict[str, TicketExport] = Field(
        default_factory=dict, description="Per-recipient send records keyed by export_id."
    )
    schedule_seq: int = Field(default=0, ge=0, description="Last issued local schedule sequence number.")
    draft_seq: int = Field(default=0, ge=0, description="Last issued local draft sequence number.")
    ticket_seq: int = Field(default=187, ge=0, description="Last issued ticket ID sequence number.")
    export_seq: int = Field(default=0, ge=0, description="Last issued export record sequence number.")


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain invariants for Seed/Advance authoring writes; never mutates its inputs."""
    orders = after.get("concrete_orders") or {}
    tickets = after.get("delivery_tickets") or {}
    drafts = after.get("ticket_drafts") or {}
    schedules = after.get("dispatch_schedules") or {}
    exports = after.get("ticket_exports") or {}

    for key, row in orders.items():
        expected = _order_key(row.get("order_id", ""), row.get("order_version", 0))
        if key != expected:
            raise ValueError(
                f"concrete_orders row '{key}' must be stored under '{expected}' (its order_id@order_version)."
            )

    versions_by_order: Dict[str, List[int]] = {}
    for row in orders.values():
        versions_by_order.setdefault(row["order_id"], []).append(row["order_version"])
    for order_id, versions in versions_by_order.items():
        top = max(versions)
        for row in orders.values():
            if row["order_id"] == order_id and row["is_current"] != (row["order_version"] == top):
                raise ValueError(
                    f"concrete_orders/{_order_key(order_id, row['order_version'])}/is_current = "
                    f"{row['is_current']} but the highest received version of order {order_id} is {top}; "
                    f"set is_current true only for version {top}."
                )

    for key, sched in schedules.items():
        ref = _order_key(sched.get("order_id", ""), sched.get("order_version", 0))
        if ref not in orders:
            raise ValueError(
                f"dispatch_schedules/{key}/order_version references '{ref}', which is not a received concrete "
                f"order version; add that order version (received versions: {sorted(orders)})."
            )
    for key, ticket in tickets.items():
        expected = _ticket_key(ticket.get("ticket_id", ""), ticket.get("ticket_version", 0))
        if key != expected:
            raise ValueError(
                f"delivery_tickets row '{key}' must be stored under '{expected}' (its ticket_id@ticket_version)."
            )
        ref = _order_key(ticket.get("order_id", ""), ticket.get("order_version", 0))
        if ref not in orders:
            raise ValueError(
                f"delivery_tickets/{key}/order_version references '{ref}', which is not a received concrete "
                f"order version; add that order version (received versions: {sorted(orders)})."
            )
    for key, draft in drafts.items():
        ref = _order_key(draft.get("order_id", ""), draft.get("order_version", 0))
        if ref not in orders:
            raise ValueError(
                f"ticket_drafts/{key}/order_version references '{ref}', which is not a received concrete "
                f"order version; add that order version (received versions: {sorted(orders)})."
            )
        draft_ticket = draft.get("ticket_id")
        if draft_ticket and draft_ticket not in {row["ticket_id"] for row in tickets.values()}:
            raise ValueError(
                f"ticket_drafts/{key}/ticket_id = '{draft_ticket}' matches no exported delivery ticket; a "
                f"correction or void draft must name an existing ticket_id."
            )
    for key, record in exports.items():
        ref = _ticket_key(record.get("ticket_id", ""), record.get("ticket_version", 0))
        if ref not in tickets:
            raise ValueError(
                f"ticket_exports/{key} references '{ref}', which is not an exported delivery ticket version; "
                f"record that ticket version first."
            )

    for key, old in (before.get("delivery_tickets") or {}).items():
        new = tickets.get(key)
        if new is None:
            raise ValueError(
                f"delivery_tickets/{key} was deleted; exported ticket versions are never deleted "
                f"(export a higher version instead)."
            )
        if {k: v for k, v in new.items() if k != "is_current"} != {k: v for k, v in old.items() if k != "is_current"}:
            raise ValueError(
                f"delivery_tickets/{key} changed; exported ticket versions are immutable except is_current."
            )
    for key, old in (before.get("ticket_exports") or {}).items():
        if exports.get(key) != old:
            raise ValueError(f"ticket_exports/{key} was changed or deleted; sent records are immutable.")

    consumed: Dict[str, Decimal] = {}
    for ticket in tickets.values():
        if ticket.get("ticket_status") == "FINAL" and ticket.get("is_current"):
            ref = _order_key(ticket["order_id"], ticket["order_version"])
            consumed[ref] = consumed.get(ref, Decimal(0)) + _dec(ticket["quantity"])
    for ref, total in consumed.items():
        order = orders.get(ref)
        if order is None:
            continue
        if total > _dec(order["quantity"]):
            raise ValueError(
                f"concrete_orders/{ref}/quantity = {order['quantity']} yd3 but current FINAL delivery tickets "
                f"consume {_fmt_num(total)} yd3; void or correct a ticket, or raise the authorized quantity."
            )


AUTHORING_POLICY = {
    "seed": [
        "/projects",
        "/mixes",
        "/plants",
        "/trucks",
        "/slump_tolerances",
        "/concrete_orders",
        "/dispatch_schedules",
        "/ticket_drafts",
        "/delivery_tickets",
        "/ticket_exports",
    ],
    "advance": [],
    "protected": [
        "/concrete_orders/*/order_id",
        "/concrete_orders/*/order_version",
        "/concrete_orders/*/received_at",
        "/delivery_tickets/*/ticket_id",
        "/delivery_tickets/*/ticket_version",
        "/delivery_tickets/*/ticket_status",
        "/ticket_exports/*/ticket_id",
        "/ticket_exports/*/ticket_version",
        "/ticket_exports/*/recipient",
        "/ticket_exports/*/sent_at",
        "/ticket_exports/*/payload_snapshot",
    ],
    "collections": {
        "/dispatch_schedules": {
            "key": "schedule_id",
            "counter": "/schedule_seq",
            "counter_prefix": "DS-2026-",
            "counter_offset": 0,
        },
        "/ticket_drafts": {
            "key": "draft_id",
            "counter": "/draft_seq",
            "counter_prefix": "TD-2026-",
            "counter_offset": 0,
        },
        "/ticket_exports": {
            "key": "export_id",
            "counter": "/export_seq",
            "counter_prefix": "TX-2026-",
            "counter_offset": 0,
        },
    },
}


# --------------------------------------------------------------------------- environment
class RedForkReadyMix:
    """Dispatch desk for RedFork Ready Mix's Tulsa batch plant on the Crosstown Arena foundation."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ internals
    def _now(self) -> str:
        return _fmt_ts(_parse_ts(self.config.current_time, "current_time"))

    def _now_dt(self) -> datetime:
        return _parse_ts(self.config.current_time, "current_time")

    def _order_rows(self, order_id: str) -> List[ReceivedConcreteOrder]:
        return sorted(
            [row for row in self.config.concrete_orders.values() if row.order_id == order_id],
            key=lambda row: row.order_version,
        )

    def _current_order(self, order_id: str) -> Optional[ReceivedConcreteOrder]:
        rows = self._order_rows(order_id)
        return rows[-1] if rows else None

    def _ticket_rows(self, ticket_id: str) -> List[DeliveryTicketVersion]:
        return sorted(
            [row for row in self.config.delivery_tickets.values() if row.ticket_id == ticket_id],
            key=lambda row: row.ticket_version,
        )

    def _latest_ticket_versions(self) -> Dict[str, int]:
        latest: Dict[str, int] = {}
        for row in self.config.delivery_tickets.values():
            if row.ticket_version > latest.get(row.ticket_id, 0):
                latest[row.ticket_id] = row.ticket_version
        return latest

    def _consumed_yd3(self, order_id: str, order_version: int) -> Decimal:
        latest = self._latest_ticket_versions()
        total = Decimal("0")
        for row in self.config.delivery_tickets.values():
            if row.order_id != order_id or row.order_version != order_version:
                continue
            if latest.get(row.ticket_id) != row.ticket_version:
                continue
            if row.ticket_status != "FINAL":
                continue
            total += _dec(row.quantity)
        return total

    def _recipients_sent(self, ticket_id: str, ticket_version: int) -> List[str]:
        return sorted(
            {
                record.recipient
                for record in self.config.ticket_exports.values()
                if record.ticket_id == ticket_id and record.ticket_version == ticket_version
            }
        )

    def _truck_conflict(
        self,
        truck_id: str,
        planned_at: datetime,
        exclude_schedule_id: Optional[str] = None,
        exclude_ticket_id: Optional[str] = None,
    ) -> Optional[str]:
        """Describe the first effective allocation of this truck inside the 90-minute window.

        Effective allocations are every SCHEDULED reservation at its planned_batch_time plus
        every current FINAL ticket version at its batch_time; a TICKETED schedule is
        represented only by its linked current FINAL ticket, so VOID and superseded versions
        never occupy a truck.
        """
        for schedule in sorted(self.config.dispatch_schedules.values(), key=lambda s: s.schedule_id):
            if schedule.status != "SCHEDULED" or schedule.truck_id != truck_id:
                continue
            if exclude_schedule_id is not None and schedule.schedule_id == exclude_schedule_id:
                continue
            other = _parse_ts(schedule.planned_batch_time, "planned_batch_time")
            if abs(other - planned_at) < timedelta(minutes=90):
                return f"schedule {schedule.schedule_id} at {schedule.planned_batch_time}"
        latest = self._latest_ticket_versions()
        for ticket in sorted(
            self.config.delivery_tickets.values(), key=lambda t: (t.ticket_id, t.ticket_version)
        ):
            if latest.get(ticket.ticket_id) != ticket.ticket_version:
                continue
            if ticket.ticket_status != "FINAL" or ticket.truck_id != truck_id:
                continue
            if exclude_ticket_id is not None and ticket.ticket_id == exclude_ticket_id:
                continue
            other = _parse_ts(ticket.batch_time, "batch_time")
            if abs(other - planned_at) < timedelta(minutes=90):
                return (
                    f"current FINAL ticket {ticket.ticket_id} version {ticket.ticket_version} at "
                    f"{ticket.batch_time}"
                )
        return None

    def _alloc_schedule_id(self) -> Tuple[str, int]:
        seq = self.config.schedule_seq
        while True:
            seq += 1
            candidate = f"DS-2026-{seq:04d}"
            if candidate not in self.config.dispatch_schedules:
                return candidate, seq

    def _alloc_draft_id(self) -> Tuple[str, int]:
        seq = self.config.draft_seq
        while True:
            seq += 1
            candidate = f"TD-2026-{seq:04d}"
            if candidate not in self.config.ticket_drafts:
                return candidate, seq

    def _alloc_ticket_id(self) -> Tuple[str, int]:
        seq = self.config.ticket_seq
        taken = {row.ticket_id for row in self.config.delivery_tickets.values()}
        taken.update(d.ticket_id for d in self.config.ticket_drafts.values() if d.ticket_id)
        while True:
            seq += 1
            candidate = f"DT-2026-{seq:04d}"
            if candidate not in taken:
                return candidate, seq

    def _alloc_export_id(self, seq: int) -> Tuple[str, int]:
        while True:
            seq += 1
            candidate = f"TX-2026-{seq:04d}"
            if candidate not in self.config.ticket_exports:
                return candidate, seq

    # ------------------------------------------------------------------ order intake
    @tool
    def import_concrete_order(
        self,
        order_id: str,
        order_version: int,
        order_status: Literal["ACTIVE", "CANCELLED"],
        project_id: str,
        permit_id: str,
        mix_id: str,
        pour_location: str,
        quantity: float,
        unit: Literal["yd3"],
        specified_slump_in: float,
        requested_at: str,
    ) -> dict:
        """Receive one contractor concrete order version exactly as sent.

        Stores the fixed order wire payload unchanged and makes the highest received
        version current; only that ACTIVE version authorizes new scheduling or ticket
        export. Re-importing the same version with identical values is refused as a
        duplicate, and different values under an existing version number are refused as a
        version conflict. No schedule or ticket is created.

        Args:
            order_id: Contractor-owned order business ID, e.g. CO-2026-0042.
            order_version: Positive integer version; immutable and never reused.
            order_status: ACTIVE or CANCELLED.
            project_id: Project reference ID from list_reference_data.
            permit_id: Permit metadata carried with the order; never validated as a gate.
            mix_id: Mix reference ID from list_reference_data.
            pour_location: Order pour location; never part of the ticket wire.
            quantity: Authorized volume in cubic yards (yd3); must be greater than zero.
            unit: Fixed unit literal yd3.
            specified_slump_in: Contractor-specified slump in inches.
            requested_at: Contractor requested timing as ISO 8601 UTC date-time.

        Returns:
            The stored order row with every wire key plus is_current and received_at, or
            an error object naming duplicate_order_version, version_conflict, or a
            validation refusal; refused calls change nothing.
        """
        try:
            order_id = _text(order_id, "order_id")
            order_version = _integer(order_version, "order_version")
            if order_status not in ("ACTIVE", "CANCELLED"):
                raise ValueError("order_status must be ACTIVE or CANCELLED")
            project_id = _text(project_id, "project_id")
            permit_id = _text(permit_id, "permit_id")
            mix_id = _text(mix_id, "mix_id")
            pour_location = _text(pour_location, "pour_location")
            quantity = _number(quantity, "quantity")
            if quantity <= 0:
                raise ValueError("quantity must be greater than zero cubic yards")
            if unit != "yd3":
                raise ValueError(f"unit must be yd3, got {unit!r}")
            specified_slump_in = _number(specified_slump_in, "specified_slump_in")
            if specified_slump_in < 0:
                raise ValueError("specified_slump_in must be zero or greater inches")
            _parse_ts(requested_at, "requested_at")
        except ValueError as exc:
            return _error("validation_error", str(exc))

        if project_id not in self.config.projects:
            return _error(
                "unknown_project",
                f"project_id {project_id!r} is not a known project reference; known project IDs: "
                f"{sorted(self.config.projects)}.",
                "project_id",
            )
        if mix_id not in self.config.mixes:
            return _error(
                "unknown_mix",
                f"mix_id {mix_id!r} is not a known mix reference; known mix IDs: "
                f"{sorted(self.config.mixes)}.",
                "mix_id",
            )

        wire_values: Dict[str, object] = {
            "order_id": order_id,
            "order_version": order_version,
            "order_status": order_status,
            "project_id": project_id,
            "permit_id": permit_id,
            "mix_id": mix_id,
            "pour_location": pour_location,
            "quantity": quantity,
            "unit": unit,
            "specified_slump_in": specified_slump_in,
            "requested_at": requested_at,
        }

        key = _order_key(order_id, order_version)
        existing = self.config.concrete_orders.get(key)
        if existing is not None:
            identical = all(getattr(existing, name) == value for name, value in wire_values.items())
            if identical:
                return _error(
                    "duplicate_order_version",
                    f"order {order_id} version {order_version} has already been received with identical "
                    f"values; no state was changed.",
                    "order_version",
                )
            return _error(
                "version_conflict",
                f"order {order_id} version {order_version} has already been received with different values; "
                f"versions are never reused, so submit a new order_version instead.",
                "order_version",
            )

        received_at = self._now()
        known_versions = [row.order_version for row in self._order_rows(order_id)]
        is_current = order_version > max(known_versions) if known_versions else True
        try:
            record = ReceivedConcreteOrder(
                **wire_values,
                received_at=received_at,
                is_current=is_current,
            )
        except ValueError as exc:
            return _error("validation_error", str(exc))

        response = record.model_dump()
        self.config.concrete_orders[key] = record
        top = max(row.order_version for row in self._order_rows(order_id))
        for row in self._order_rows(order_id):
            row.is_current = row.order_version == top
        return response

    @tool
    def list_concrete_orders(
        self,
        order_id: Optional[str] = None,
        order_version: Optional[int] = None,
        project_id: Optional[str] = None,
        order_status: Optional[Literal["ACTIVE", "CANCELLED"]] = None,
        current_only: bool = False,
    ) -> dict:
        """Read every received concrete order version, including superseded versions.

        Filters are ANDed. Pure read: nothing is written. Superseded versions stay visible
        unless current_only is set, and each row keeps its exact wire values.

        Args:
            order_id: Optional exact order business ID filter.
            order_version: Optional exact version filter.
            project_id: Optional exact project ID filter.
            order_status: Optional ACTIVE or CANCELLED filter.
            current_only: When true, return only the highest received version per order_id;
                defaults to false.

        Returns:
            An object with an orders array; each row carries the order wire keys plus
            is_current and received_at, sorted by order_id then order_version. An empty
            array means nothing matched.
        """
        try:
            if order_id is not None:
                order_id = _text(order_id, "order_id")
            if order_version is not None:
                order_version = _integer(order_version, "order_version")
            if project_id is not None:
                project_id = _text(project_id, "project_id")
            if order_status is not None and order_status not in ("ACTIVE", "CANCELLED"):
                raise ValueError("order_status must be ACTIVE or CANCELLED")
            current_only = _boolean(current_only, "current_only")
        except ValueError as exc:
            return _error("validation_error", str(exc))

        latest: Dict[str, int] = {}
        for row in self.config.concrete_orders.values():
            if row.order_version > latest.get(row.order_id, 0):
                latest[row.order_id] = row.order_version

        rows = sorted(
            self.config.concrete_orders.values(), key=lambda row: (row.order_id, row.order_version)
        )
        result: List[Dict[str, object]] = []
        for row in rows:
            is_current = latest.get(row.order_id) == row.order_version
            if order_id is not None and row.order_id != order_id:
                continue
            if order_version is not None and row.order_version != order_version:
                continue
            if project_id is not None and row.project_id != project_id:
                continue
            if order_status is not None and row.order_status != order_status:
                continue
            if current_only and not is_current:
                continue
            payload = row.model_dump()
            payload["is_current"] = is_current
            result.append(payload)
        return {"orders": result}

    @tool
    def list_reference_data(self) -> dict:
        """Read the local project, mix, plant, truck, and slump-tolerance reference data.

        Pure read: nothing is written. The slump-tolerance table is ASTM C94 dispatch and QC
        context only; no tool refuses a ticket solely because it falls outside a band.

        Args:
            None.

        Returns:
            An object with projects (permit metadata and pour location), mixes, plants,
            trucks (truck_id, capacity_yd3, serviceable) and slump_tolerances rows, all
            sorted by ID.
        """
        return {
            "projects": [self.config.projects[key].model_dump() for key in sorted(self.config.projects)],
            "mixes": [self.config.mixes[key].model_dump() for key in sorted(self.config.mixes)],
            "plants": [self.config.plants[key].model_dump() for key in sorted(self.config.plants)],
            "trucks": [self.config.trucks[key].model_dump() for key in sorted(self.config.trucks)],
            "slump_tolerances": [row.model_dump() for row in self.config.slump_tolerances],
        }

    # ------------------------------------------------------------------ scheduling
    @tool
    def schedule_truck_load(
        self,
        order_id: str,
        order_version: int,
        truck_id: str,
        planned_batch_time: str,
        planned_quantity: float,
    ) -> dict:
        """Reserve a serviceable truck and planned batch time for the current ACTIVE order version.

        This is a local reservation only: no order or peer record changes. The order must be
        the highest received version and ACTIVE, the truck serviceable, the planned volume
        within its nominal capacity, the planned time not before the current time, and no
        other effective allocation of the same truck — another SCHEDULED reservation or a
        current FINAL delivery ticket — within 90 minutes (exactly 90 minutes is allowed).

        Args:
            order_id: Order business ID from list_concrete_orders.
            order_version: Exact current ACTIVE order version to reserve against.
            truck_id: Truck ID from list_reference_data.
            planned_batch_time: Planned batching time as ISO 8601 UTC date-time.
            planned_quantity: Planned load volume in cubic yards; positive and within capacity.

        Returns:
            The new schedule row (schedule_id, status SCHEDULED, ticket_id null), or an error
            object naming the refused field; refused calls change nothing.
        """
        try:
            order_id = _text(order_id, "order_id")
            order_version = _integer(order_version, "order_version")
            truck_id = _text(truck_id, "truck_id")
            planned_at = _parse_ts(planned_batch_time, "planned_batch_time")
            planned_quantity = _number(planned_quantity, "planned_quantity")
            if planned_quantity <= 0:
                raise ValueError("planned_quantity must be greater than zero cubic yards")
        except ValueError as exc:
            return _error("validation_error", str(exc))

        order = self.config.concrete_orders.get(_order_key(order_id, order_version))
        if order is None:
            return _error(
                "order_not_found",
                f"no received concrete order {order_id} version {order_version}; use list_concrete_orders "
                f"to find the received versions of order {order_id}.",
                "order_version",
            )
        current = self._current_order(order_id)
        if current is None or current.order_version != order_version:
            known = current.order_version if current is not None else None
            return _error(
                "order_not_current",
                f"order {order_id} version {order_version} is not current; the highest received version is "
                f"{known}. Schedule against version {known}.",
                "order_version",
            )
        if order.order_status != "ACTIVE":
            return _error(
                "order_not_active",
                f"order {order_id} version {order_version} has status {order.order_status}; a cancelled order "
                f"version cannot be scheduled.",
                "order_status",
            )
        truck = self.config.trucks.get(truck_id)
        if truck is None:
            return _error(
                "unknown_truck",
                f"truck_id {truck_id!r} is not in the local fleet; known trucks: "
                f"{sorted(self.config.trucks)}.",
                "truck_id",
            )
        if not truck.serviceable:
            return _error(
                "truck_unserviceable",
                f"truck {truck_id} is not serviceable; pick a serviceable truck from list_reference_data.",
                "truck_id",
            )
        if _dec(planned_quantity) > _dec(truck.capacity_yd3):
            return _error(
                "truck_capacity_exceeded",
                f"planned_quantity {planned_quantity} yd3 exceeds truck {truck_id} nominal capacity "
                f"{truck.capacity_yd3} yd3.",
                "planned_quantity",
            )
        if planned_at < self._now_dt():
            return _error(
                "batch_time_in_past",
                f"planned_batch_time {_fmt_ts(planned_at)} is before the current time {self._now()}.",
                "planned_batch_time",
            )
        conflict = self._truck_conflict(truck_id, planned_at)
        if conflict is not None:
            return _error(
                "truck_booking_overlap",
                f"truck {truck_id} is already committed by {conflict}; reservations and FINAL loads for one "
                f"truck must be at least 90 minutes apart.",
                "planned_batch_time",
            )

        now = self._now()
        schedule_id, seq = self._alloc_schedule_id()
        try:
            record = DispatchSchedule(
                schedule_id=schedule_id,
                order_id=order_id,
                order_version=order_version,
                truck_id=truck_id,
                planned_batch_time=_fmt_ts(planned_at),
                planned_quantity=planned_quantity,
                unit="yd3",
                status="SCHEDULED",
                ticket_id=None,
                created_at=now,
                updated_at=now,
            )
        except ValueError as exc:
            return _error("validation_error", str(exc))

        response = record.model_dump()
        self.config.schedule_seq = seq
        self.config.dispatch_schedules[schedule_id] = record
        return response

    @tool
    def update_dispatch_schedule(
        self,
        schedule_id: str,
        truck_id: Optional[str] = None,
        planned_batch_time: Optional[str] = None,
        planned_quantity: Optional[float] = None,
    ) -> dict:
        """Change a local truck reservation before any linked ticket is exported.

        At least one of truck_id, planned_batch_time or planned_quantity is required. The
        order version must still be current and ACTIVE, the truck serviceable, the volume
        within capacity, the time not before the current time, and no other effective
        allocation of that truck — another SCHEDULED reservation or a current FINAL delivery
        ticket — within 90 minutes.

        Args:
            schedule_id: Schedule ID from list_dispatch_schedules.
            truck_id: Optional replacement truck ID from list_reference_data.
            planned_batch_time: Optional replacement planned batching time, ISO 8601 UTC.
            planned_quantity: Optional replacement planned volume in cubic yards.

        Returns:
            The updated schedule row, or an error object; a TICKETED or CANCELLED schedule,
            or one backing an open NEW draft, is refused without changes.
        """
        try:
            schedule_id = _text(schedule_id, "schedule_id")
        except ValueError as exc:
            return _error("validation_error", str(exc))

        schedule = self.config.dispatch_schedules.get(schedule_id)
        if schedule is None:
            return _error(
                "schedule_not_found",
                f"no dispatch schedule {schedule_id}; use list_dispatch_schedules to find schedule IDs.",
                "schedule_id",
            )
        if schedule.status != "SCHEDULED":
            return _error(
                "schedule_not_updatable",
                f"schedule {schedule_id} has status {schedule.status}; only SCHEDULED reservations can be "
                f"changed. After export, void the ticket instead.",
                "schedule_id",
            )
        for draft in self.config.ticket_drafts.values():
            if draft.draft_kind == "NEW" and draft.schedule_id == schedule_id:
                return _error(
                    "schedule_not_updatable",
                    f"schedule {schedule_id} backs open draft {draft.draft_id}; discard that draft before "
                    f"changing the reservation.",
                    "schedule_id",
                )
        if truck_id is None and planned_batch_time is None and planned_quantity is None:
            return _error(
                "missing_update_fields",
                "supply at least one of truck_id, planned_batch_time, planned_quantity.",
                "schedule_id",
            )

        try:
            new_truck_id = schedule.truck_id if truck_id is None else _text(truck_id, "truck_id")
            new_planned_at = (
                _parse_ts(schedule.planned_batch_time, "planned_batch_time")
                if planned_batch_time is None
                else _parse_ts(planned_batch_time, "planned_batch_time")
            )
            new_quantity = (
                schedule.planned_quantity if planned_quantity is None else _number(planned_quantity, "planned_quantity")
            )
            if new_quantity <= 0:
                raise ValueError("planned_quantity must be greater than zero cubic yards")
        except ValueError as exc:
            return _error("validation_error", str(exc))

        current = self._current_order(schedule.order_id)
        if current is None or current.order_version != schedule.order_version:
            known = current.order_version if current is not None else None
            return _error(
                "order_not_current",
                f"schedule {schedule_id} reserves order {schedule.order_id} version {schedule.order_version}, "
                f"which is no longer current (current version {known}); cancel this reservation and schedule "
                f"against version {known}.",
                "schedule_id",
            )
        if current.order_status != "ACTIVE":
            return _error(
                "order_not_active",
                f"order {schedule.order_id} version {schedule.order_version} has status "
                f"{current.order_status}; cancel this reservation instead of updating it.",
                "schedule_id",
            )
        truck = self.config.trucks.get(new_truck_id)
        if truck is None:
            return _error(
                "unknown_truck",
                f"truck_id {new_truck_id!r} is not in the local fleet; known trucks: "
                f"{sorted(self.config.trucks)}.",
                "truck_id",
            )
        if not truck.serviceable:
            return _error(
                "truck_unserviceable",
                f"truck {new_truck_id} is not serviceable; pick a serviceable truck from list_reference_data.",
                "truck_id",
            )
        if _dec(new_quantity) > _dec(truck.capacity_yd3):
            return _error(
                "truck_capacity_exceeded",
                f"planned_quantity {new_quantity} yd3 exceeds truck {new_truck_id} nominal capacity "
                f"{truck.capacity_yd3} yd3.",
                "planned_quantity",
            )
        if new_planned_at < self._now_dt():
            return _error(
                "batch_time_in_past",
                f"planned_batch_time {_fmt_ts(new_planned_at)} is before the current time {self._now()}.",
                "planned_batch_time",
            )
        conflict = self._truck_conflict(new_truck_id, new_planned_at, schedule_id)
        if conflict is not None:
            return _error(
                "truck_booking_overlap",
                f"truck {new_truck_id} is already committed by {conflict}; reservations and FINAL loads for "
                f"one truck must be at least 90 minutes apart.",
                "planned_batch_time",
            )

        try:
            updated = DispatchSchedule(
                schedule_id=schedule.schedule_id,
                order_id=schedule.order_id,
                order_version=schedule.order_version,
                truck_id=new_truck_id,
                planned_batch_time=_fmt_ts(new_planned_at),
                planned_quantity=new_quantity,
                unit="yd3",
                status="SCHEDULED",
                ticket_id=schedule.ticket_id,
                created_at=schedule.created_at,
                updated_at=self._now(),
            )
        except ValueError as exc:
            return _error("validation_error", str(exc))

        response = updated.model_dump()
        self.config.dispatch_schedules[schedule_id] = updated
        return response

    @tool
    def cancel_dispatch_schedule(self, schedule_id: str) -> dict:
        """Cancel a local truck reservation before any linked ticket is exported.

        Cancellation is local only: no order and no peer record changes. A TICKETED or
        already CANCELLED schedule, or one backing an open NEW draft, is refused.

        Args:
            schedule_id: Schedule ID from list_dispatch_schedules.

        Returns:
            The cancelled schedule row with status CANCELLED, or an error object; refused
            calls change nothing.
        """
        try:
            schedule_id = _text(schedule_id, "schedule_id")
        except ValueError as exc:
            return _error("validation_error", str(exc))

        schedule = self.config.dispatch_schedules.get(schedule_id)
        if schedule is None:
            return _error(
                "schedule_not_found",
                f"no dispatch schedule {schedule_id}; use list_dispatch_schedules to find schedule IDs.",
                "schedule_id",
            )
        if schedule.status != "SCHEDULED":
            return _error(
                "schedule_not_cancellable",
                f"schedule {schedule_id} has status {schedule.status}; only SCHEDULED reservations can be "
                f"cancelled. After export, void the ticket instead.",
                "schedule_id",
            )
        for draft in self.config.ticket_drafts.values():
            if draft.draft_kind == "NEW" and draft.schedule_id == schedule_id:
                return _error(
                    "schedule_not_cancellable",
                    f"schedule {schedule_id} backs open draft {draft.draft_id}; discard that draft before "
                    f"cancelling the reservation.",
                    "schedule_id",
                )

        try:
            updated = DispatchSchedule(
                schedule_id=schedule.schedule_id,
                order_id=schedule.order_id,
                order_version=schedule.order_version,
                truck_id=schedule.truck_id,
                planned_batch_time=schedule.planned_batch_time,
                planned_quantity=schedule.planned_quantity,
                unit="yd3",
                status="CANCELLED",
                ticket_id=schedule.ticket_id,
                created_at=schedule.created_at,
                updated_at=self._now(),
            )
        except ValueError as exc:
            return _error("validation_error", str(exc))

        response = updated.model_dump()
        self.config.dispatch_schedules[schedule_id] = updated
        return response

    # ------------------------------------------------------------------ drafts
    @tool
    def prepare_delivery_ticket(
        self,
        order_id: str,
        order_version: int,
        truck_id: str,
        batch_time: str,
        quantity: float,
        slump_in: float,
        concrete_temp_f: float,
        schedule_id: Optional[str] = None,
    ) -> dict:
        """Create an unsent NEW delivery-ticket draft for one physical load.

        The draft is local and invisible to peers. The order must be the current received
        version and ACTIVE; project_id and mix_id are copied from that order, never asserted
        by the caller. The load must fit the truck and the order's remaining authorized
        volume (current FINAL tickets already consume it). batch_time may be a future
        planned time here, but export refuses until it is reached.

        Args:
            order_id: Order business ID from list_concrete_orders.
            order_version: Exact current ACTIVE order version to ticket against.
            truck_id: Actual truck ID from list_reference_data.
            batch_time: Actual batching time as ISO 8601 UTC date-time.
            quantity: Actual load volume in cubic yards; positive and within truck capacity.
            slump_in: RedFork-recorded slump in inches; not a lab acceptance result.
            concrete_temp_f: RedFork-recorded concrete temperature in degrees Fahrenheit.
            schedule_id: Optional schedule ID; if supplied it must be SCHEDULED, unlinked and
                match the order version and truck.

        Returns:
            The new draft row (draft_id, draft_kind NEW, ticket_id null) for later
            update_delivery_ticket_draft, export_delivery_ticket or discard, or an error
            object with no state change.
        """
        try:
            order_id = _text(order_id, "order_id")
            order_version = _integer(order_version, "order_version")
            truck_id = _text(truck_id, "truck_id")
            batch_at = _parse_ts(batch_time, "batch_time")
            quantity = _number(quantity, "quantity")
            if quantity <= 0:
                raise ValueError("quantity must be greater than zero cubic yards")
            slump_in = _number(slump_in, "slump_in")
            if slump_in < 0:
                raise ValueError("slump_in must be zero or greater inches")
            concrete_temp_f = _number(concrete_temp_f, "concrete_temp_f")
            if schedule_id is not None:
                schedule_id = _text(schedule_id, "schedule_id")
        except ValueError as exc:
            return _error("validation_error", str(exc))

        order = self.config.concrete_orders.get(_order_key(order_id, order_version))
        if order is None:
            return _error(
                "order_not_found",
                f"no received concrete order {order_id} version {order_version}; use list_concrete_orders "
                f"to find the received versions of order {order_id}.",
                "order_version",
            )
        current = self._current_order(order_id)
        if current is None or current.order_version != order_version:
            known = current.order_version if current is not None else None
            return _error(
                "order_not_current",
                f"order {order_id} version {order_version} is not current; the highest received version is "
                f"{known}. Prepare the draft against version {known}.",
                "order_version",
            )
        if order.order_status != "ACTIVE":
            return _error(
                "order_not_active",
                f"order {order_id} version {order_version} has status {order.order_status}; a cancelled order "
                f"version cannot authorize a delivery ticket.",
                "order_status",
            )
        truck = self.config.trucks.get(truck_id)
        if truck is None:
            return _error(
                "unknown_truck",
                f"truck_id {truck_id!r} is not in the local fleet; known trucks: "
                f"{sorted(self.config.trucks)}.",
                "truck_id",
            )
        if not truck.serviceable:
            return _error(
                "truck_unserviceable",
                f"truck {truck_id} is not serviceable; pick a serviceable truck from list_reference_data.",
                "truck_id",
            )
        if _dec(quantity) > _dec(truck.capacity_yd3):
            return _error(
                "truck_capacity_exceeded",
                f"quantity {quantity} yd3 exceeds truck {truck_id} nominal capacity {truck.capacity_yd3} yd3.",
                "quantity",
            )
        consumed = self._consumed_yd3(order_id, order_version)
        remaining = _dec(order.quantity) - consumed
        if _dec(quantity) > remaining:
            return _error(
                "over_authorization",
                f"quantity {quantity} yd3 exceeds the remaining authorized volume {_fmt_num(remaining)} yd3 of "
                f"order {order_id} version {order_version} (authorized {order.quantity} yd3, already committed "
                f"{_fmt_num(consumed)} yd3).",
                "quantity",
            )

        if schedule_id is not None:
            schedule = self.config.dispatch_schedules.get(schedule_id)
            if schedule is None:
                return _error(
                    "schedule_not_found",
                    f"no dispatch schedule {schedule_id}; use list_dispatch_schedules to find schedule IDs.",
                    "schedule_id",
                )
            if schedule.status != "SCHEDULED" or schedule.ticket_id is not None:
                return _error(
                    "schedule_not_available",
                    f"schedule {schedule_id} has status {schedule.status} and ticket link "
                    f"{schedule.ticket_id}; only an unlinked SCHEDULED reservation can back a new draft.",
                    "schedule_id",
                )
            if schedule.order_id != order_id or schedule.order_version != order_version:
                return _error(
                    "schedule_mismatch",
                    f"schedule {schedule_id} reserves order {schedule.order_id} version "
                    f"{schedule.order_version}, not {order_id} version {order_version}.",
                    "schedule_id",
                )
            if schedule.truck_id != truck_id:
                return _error(
                    "schedule_mismatch",
                    f"schedule {schedule_id} reserves truck {schedule.truck_id}, not {truck_id}; use the "
                    f"reserved truck or update the schedule first.",
                    "truck_id",
                )
            for draft in self.config.ticket_drafts.values():
                if draft.draft_kind == "NEW" and draft.schedule_id == schedule_id:
                    return _error(
                        "schedule_not_available",
                        f"schedule {schedule_id} already backs open draft {draft.draft_id}; export or discard "
                        f"that draft first.",
                        "schedule_id",
                    )

        now = self._now()
        draft_id, seq = self._alloc_draft_id()
        try:
            record = TicketDraft(
                draft_id=draft_id,
                draft_kind="NEW",
                ticket_id=None,
                base_ticket_version=None,
                order_id=order_id,
                order_version=order_version,
                project_id=order.project_id,
                mix_id=order.mix_id,
                truck_id=truck_id,
                batch_time=_fmt_ts(batch_at),
                quantity=quantity,
                unit="yd3",
                slump_in=slump_in,
                concrete_temp_f=concrete_temp_f,
                schedule_id=schedule_id,
                planned_ticket_status="FINAL",
                created_at=now,
                updated_at=now,
            )
        except ValueError as exc:
            return _error("validation_error", str(exc))

        response = record.model_dump()
        self.config.draft_seq = seq
        self.config.ticket_drafts[draft_id] = record
        return response

    @tool
    def update_delivery_ticket_draft(
        self,
        draft_id: str,
        truck_id: Optional[str] = None,
        batch_time: Optional[str] = None,
        quantity: Optional[float] = None,
        slump_in: Optional[float] = None,
        concrete_temp_f: Optional[float] = None,
    ) -> dict:
        """Edit an unsent NEW or CORRECTION draft before export.

        At least one of truck_id, batch_time, quantity, slump_in or concrete_temp_f is
        required. No peer version is created. VOID drafts are fixed, and an exported or
        discarded draft no longer exists. A NEW draft backed by a schedule keeps its
        reserved truck; a CORRECTION draft may only set a batch_time that is not in the
        future.

        Args:
            draft_id: Draft ID from list_ticket_drafts or a prepare tool.
            truck_id: Optional replacement actual truck ID from list_reference_data.
            batch_time: Optional replacement batching time as ISO 8601 UTC date-time.
            quantity: Optional replacement load volume in cubic yards.
            slump_in: Optional replacement recorded slump in inches.
            concrete_temp_f: Optional replacement recorded concrete temperature in F.

        Returns:
            The updated draft row with its corrected values and updated_at, or an error
            object; refused calls change nothing.
        """
        try:
            draft_id = _text(draft_id, "draft_id")
        except ValueError as exc:
            return _error("validation_error", str(exc))

        draft = self.config.ticket_drafts.get(draft_id)
        if draft is None:
            return _error(
                "draft_not_found",
                f"no open ticket draft {draft_id}; drafts disappear once exported or discarded. Use "
                f"list_ticket_drafts to find open drafts.",
                "draft_id",
            )
        if draft.draft_kind == "VOID":
            return _error(
                "draft_not_editable",
                f"draft {draft_id} is a VOID draft and carries the last exported values; discard it and "
                f"prepare a new draft instead.",
                "draft_id",
            )
        if (
            truck_id is None
            and batch_time is None
            and quantity is None
            and slump_in is None
            and concrete_temp_f is None
        ):
            return _error(
                "missing_update_fields",
                "supply at least one of truck_id, batch_time, quantity, slump_in, concrete_temp_f.",
                "draft_id",
            )

        try:
            new_truck_id = draft.truck_id if truck_id is None else _text(truck_id, "truck_id")
            new_batch_dt = (
                _parse_ts(draft.batch_time, "batch_time")
                if batch_time is None
                else _parse_ts(batch_time, "batch_time")
            )
            new_quantity = draft.quantity if quantity is None else _number(quantity, "quantity")
            if new_quantity <= 0:
                raise ValueError("quantity must be greater than zero cubic yards")
            new_slump = draft.slump_in if slump_in is None else _number(slump_in, "slump_in")
            if new_slump < 0:
                raise ValueError("slump_in must be zero or greater inches")
            new_temp = (
                draft.concrete_temp_f
                if concrete_temp_f is None
                else _number(concrete_temp_f, "concrete_temp_f")
            )
        except ValueError as exc:
            return _error("validation_error", str(exc))

        if draft.schedule_id is not None and new_truck_id != draft.truck_id:
            return _error(
                "draft_not_editable",
                f"draft {draft_id} is backed by schedule {draft.schedule_id} which reserves truck "
                f"{draft.truck_id}; discard the draft and prepare a new one to change the truck.",
                "truck_id",
            )
        if draft.draft_kind == "CORRECTION" and new_batch_dt > self._now_dt():
            return _error(
                "future_batch_time",
                f"draft {draft_id} corrects an already batched load, so batch_time {_fmt_ts(new_batch_dt)} "
                f"may not be after the current time {self._now()}.",
                "batch_time",
            )
        truck = self.config.trucks.get(new_truck_id)
        if truck is None:
            return _error(
                "unknown_truck",
                f"truck_id {new_truck_id!r} is not in the local fleet; known trucks: "
                f"{sorted(self.config.trucks)}.",
                "truck_id",
            )
        if not truck.serviceable:
            return _error(
                "truck_unserviceable",
                f"truck {new_truck_id} is not serviceable; pick a serviceable truck from list_reference_data.",
                "truck_id",
            )
        if _dec(new_quantity) > _dec(truck.capacity_yd3):
            return _error(
                "truck_capacity_exceeded",
                f"quantity {new_quantity} yd3 exceeds truck {new_truck_id} nominal capacity "
                f"{truck.capacity_yd3} yd3.",
                "quantity",
            )

        try:
            updated = TicketDraft(
                draft_id=draft.draft_id,
                draft_kind=draft.draft_kind,
                ticket_id=draft.ticket_id,
                base_ticket_version=draft.base_ticket_version,
                order_id=draft.order_id,
                order_version=draft.order_version,
                project_id=draft.project_id,
                mix_id=draft.mix_id,
                truck_id=new_truck_id,
                batch_time=_fmt_ts(new_batch_dt),
                quantity=new_quantity,
                unit="yd3",
                slump_in=new_slump,
                concrete_temp_f=new_temp,
                schedule_id=draft.schedule_id,
                planned_ticket_status=draft.planned_ticket_status,
                created_at=draft.created_at,
                updated_at=self._now(),
            )
        except ValueError as exc:
            return _error("validation_error", str(exc))

        response = updated.model_dump()
        self.config.ticket_drafts[draft_id] = updated
        return response

    @tool
    def discard_delivery_ticket_draft(self, draft_id: str) -> dict:
        """Delete an unsent draft so known-wrong data is never sent.

        No peer record is created or changed. If the draft was backed by a SCHEDULED
        reservation, that schedule stays SCHEDULED and becomes available again.

        Args:
            draft_id: Draft ID from list_ticket_drafts.

        Returns:
            {"draft_id": ..., "discarded": true} once the draft is removed, or an error
            object when no open draft has that identifier.
        """
        try:
            draft_id = _text(draft_id, "draft_id")
        except ValueError as exc:
            return _error("validation_error", str(exc))

        if draft_id not in self.config.ticket_drafts:
            return _error(
                "draft_not_found",
                f"no open draft exists with identifier {draft_id}; exported versions are not drafts and "
                f"cannot be discarded. Use list_ticket_drafts to find open drafts.",
                "draft_id",
            )
        del self.config.ticket_drafts[draft_id]
        return {"draft_id": draft_id, "discarded": True}

    # ------------------------------------------------------------------ export
    @tool
    def export_delivery_ticket(
        self,
        draft_id: Optional[str] = None,
        ticket_id: Optional[str] = None,
        ticket_version: Optional[int] = None,
        recipient: Literal["BOTH", "CROSSTOWN_BUILDERS", "SOONER_MATERIALS_LAB"] = "BOTH",
    ) -> dict:
        """Commit a draft as an immutable ticket version and send the fixed payload, or retry one recipient.

        Draft export (draft_id only): the draft becomes the next immutable version — version 1
        with a new ticket_id for NEW, the next version of the same ticket_id for CORRECTION or
        VOID — and the identical fixed payload is sent to CrosstownBuilders and
        SoonerMaterialsLab. batch_time may not be in the future; a NEW draft must reference
        the current ACTIVE order version and stay within its remaining authorization; a
        CORRECTION must be based on the current FINAL version, may raise quantity only while
        the order version is current and ACTIVE, and a VOID retains the last exported values.
        A FINAL export also refuses a same-truck allocation less than 90 minutes away —
        another SCHEDULED reservation or another current FINAL ticket — ignoring its own
        linked reservation and, for a correction, its own ticket's current version; a VOID
        export skips that check because it releases the truck. A linked SCHEDULED reservation
        becomes TICKETED.

        Retry (ticket_id plus ticket_version, one recipient): sends the stored payload of that
        existing version to its missing recipient without creating a version.

        Args:
            draft_id: Draft ID for a first export; omit for a recipient retry.
            ticket_id: Existing ticket ID for a recipient retry.
            ticket_version: Existing ticket version for a recipient retry.
            recipient: BOTH (default) or one of CROSSTOWN_BUILDERS, SOONER_MATERIALS_LAB;
                a retry requires exactly one recipient.

        Returns:
            The exact ticket wire payload (ticket_id, ticket_version, ticket_status, order
            keys, batch_time, quantity, unit, slump_in, concrete_temp_f, truck_id), or an
            error object such as duplicate_recipient_send with no state change.
        """
        if recipient is None:
            recipient = "BOTH"
        if recipient not in ("BOTH", RECIPIENT_BUILDERS, RECIPIENT_LAB):
            return _error(
                "invalid_recipient",
                "recipient must be BOTH, CROSSTOWN_BUILDERS, or SOONER_MATERIALS_LAB.",
                "recipient",
            )

        if draft_id is not None:
            if ticket_id is not None or ticket_version is not None:
                return _error(
                    "invalid_request",
                    "supply either draft_id to export a draft, or ticket_id plus ticket_version to retry a "
                    "recipient — not both.",
                    "draft_id",
                )
            try:
                draft_id = _text(draft_id, "draft_id")
            except ValueError as exc:
                return _error("validation_error", str(exc))
            return self._export_draft(draft_id, recipient)

        if ticket_id is None or ticket_version is None:
            return _error(
                "invalid_request",
                "supply draft_id to export a draft, or ticket_id plus ticket_version to retry a single "
                "missing recipient.",
                "draft_id",
            )
        try:
            ticket_id = _text(ticket_id, "ticket_id")
            ticket_version = _integer(ticket_version, "ticket_version")
        except ValueError as exc:
            return _error("validation_error", str(exc))
        return self._retry_send(ticket_id, ticket_version, recipient)

    def _export_draft(self, draft_id: str, recipient: str) -> dict:
        draft = self.config.ticket_drafts.get(draft_id)
        if draft is None:
            return _error(
                "draft_not_found",
                f"no open ticket draft {draft_id}; drafts disappear once exported or discarded. Use "
                f"list_ticket_drafts to find open drafts.",
                "draft_id",
            )

        now = self._now()
        now_dt = self._now_dt()
        try:
            batch_dt = _parse_ts(draft.batch_time, "batch_time")
        except ValueError as exc:
            return _error("validation_error", str(exc))
        if batch_dt > now_dt:
            return _error(
                "future_batch_time",
                f"batch_time {draft.batch_time} is after the current time {now}; a delivery ticket cannot be "
                f"exported before the load is batched.",
                "batch_time",
            )
        if draft.quantity <= 0:
            return _error("validation_error", "quantity must be greater than zero cubic yards", "quantity")

        order = self.config.concrete_orders.get(_order_key(draft.order_id, draft.order_version))
        if order is None:
            return _error(
                "order_not_found",
                f"draft {draft_id} references order {draft.order_id} version {draft.order_version}, which is "
                f"not a received concrete order version.",
                "order_id",
            )
        current = self._current_order(draft.order_id)

        if draft.draft_kind == "NEW":
            truck = self.config.trucks.get(draft.truck_id)
            if truck is None:
                return _error(
                    "unknown_truck",
                    f"truck_id {draft.truck_id!r} is not in the local fleet.",
                    "truck_id",
                )
            if not truck.serviceable:
                return _error(
                    "truck_unserviceable",
                    f"truck {draft.truck_id} is not serviceable.",
                    "truck_id",
                )
            if _dec(draft.quantity) > _dec(truck.capacity_yd3):
                return _error(
                    "truck_capacity_exceeded",
                    f"quantity {draft.quantity} yd3 exceeds truck {draft.truck_id} nominal capacity "
                    f"{truck.capacity_yd3} yd3.",
                    "quantity",
                )
            if current is None or current.order_version != draft.order_version:
                known = current.order_version if current is not None else None
                return _error(
                    "order_not_current",
                    f"draft {draft_id} references order {draft.order_id} version {draft.order_version}, but "
                    f"the current received version is {known}; discard the draft and prepare a new one "
                    f"against version {known}.",
                    "order_version",
                )
            if order.order_status != "ACTIVE":
                return _error(
                    "order_not_active",
                    f"order {draft.order_id} version {draft.order_version} has status {order.order_status}; "
                    f"no new delivery ticket may be issued against it.",
                    "order_status",
                )
            if draft.project_id != order.project_id or draft.mix_id != order.mix_id:
                return _error(
                    "order_reference_mismatch",
                    f"draft {draft_id} carries project {draft.project_id} and mix {draft.mix_id} but order "
                    f"{draft.order_id} version {draft.order_version} carries {order.project_id} and "
                    f"{order.mix_id}; discard and reprepare the draft.",
                    "order_id",
                )
            consumed = self._consumed_yd3(draft.order_id, draft.order_version)
            remaining = _dec(order.quantity) - consumed
            if _dec(draft.quantity) > remaining:
                return _error(
                    "over_authorization",
                    f"quantity {draft.quantity} yd3 exceeds the remaining authorized volume "
                    f"{_fmt_num(remaining)} yd3 of order {draft.order_id} version {draft.order_version}.",
                    "quantity",
                )
            if draft.schedule_id is not None:
                schedule = self.config.dispatch_schedules.get(draft.schedule_id)
                if schedule is None or schedule.status != "SCHEDULED" or schedule.ticket_id is not None:
                    return _error(
                        "schedule_not_available",
                        f"schedule {draft.schedule_id} linked to draft {draft_id} is no longer an unlinked "
                        f"SCHEDULED reservation; discard the draft and prepare a new one.",
                        "schedule_id",
                    )
            new_ticket_id, ticket_seq = self._alloc_ticket_id()
            new_version = 1
        else:
            rows = self._ticket_rows(draft.ticket_id or "")
            current_row = rows[-1] if rows else None
            if current_row is None:
                return _error(
                    "ticket_not_found",
                    f"no exported delivery ticket {draft.ticket_id}; a correction or void draft must name an "
                    f"existing ticket_id.",
                    "ticket_id",
                )
            if current_row.ticket_status == "VOID":
                return _error(
                    "void_terminal",
                    f"ticket {draft.ticket_id} current version {current_row.ticket_version} is VOID; a voided "
                    f"ticket is terminal, so issue a new ticket_id for a replacement load.",
                    "ticket_id",
                )
            if draft.base_ticket_version != current_row.ticket_version:
                return _error(
                    "stale_draft",
                    f"draft {draft_id} is based on version {draft.base_ticket_version} but the current "
                    f"exported version of ticket {draft.ticket_id} is {current_row.ticket_version}; discard "
                    f"the draft and prepare a new one.",
                    "draft_id",
                )
            sends = self._recipients_sent(draft.ticket_id, current_row.ticket_version)
            if len(sends) < 2:
                return _error(
                    "incomplete_delivery",
                    f"ticket {draft.ticket_id} version {current_row.ticket_version} has not reached both "
                    f"recipients (sent: {sends}); retry the missing recipient first.",
                    "ticket_id",
                )
            if draft.draft_kind == "CORRECTION":
                truck = self.config.trucks.get(draft.truck_id)
                if truck is None:
                    return _error(
                        "unknown_truck",
                        f"truck_id {draft.truck_id!r} is not in the local fleet.",
                        "truck_id",
                    )
                if not truck.serviceable:
                    return _error(
                        "truck_unserviceable",
                        f"truck {draft.truck_id} is not serviceable.",
                        "truck_id",
                    )
                if _dec(draft.quantity) > _dec(truck.capacity_yd3):
                    return _error(
                        "truck_capacity_exceeded",
                        f"quantity {draft.quantity} yd3 exceeds truck {draft.truck_id} nominal capacity "
                        f"{truck.capacity_yd3} yd3.",
                        "quantity",
                    )
                if _dec(draft.quantity) > _dec(current_row.quantity):
                    order_is_current = current is not None and current.order_version == draft.order_version
                    if not order_is_current or order.order_status != "ACTIVE":
                        return _error(
                            "order_not_current",
                            f"a quantity increase on ticket {draft.ticket_id} requires order "
                            f"{draft.order_id} version {draft.order_version} to still be current and ACTIVE.",
                            "quantity",
                        )
                    consumed = self._consumed_yd3(draft.order_id, draft.order_version)
                    consumed_others = consumed - _dec(current_row.quantity)
                    available = _dec(order.quantity) - consumed_others
                    if _dec(draft.quantity) > available:
                        return _error(
                            "over_authorization",
                            f"quantity {draft.quantity} yd3 exceeds the volume available to ticket "
                            f"{draft.ticket_id} on order {draft.order_id} version {draft.order_version} "
                            f"({_fmt_num(available)} yd3).",
                            "quantity",
                        )
            new_ticket_id = current_row.ticket_id
            new_version = current_row.ticket_version + 1
            ticket_seq = self.config.ticket_seq

        if draft.planned_ticket_status == "FINAL":
            conflict = self._truck_conflict(
                draft.truck_id,
                batch_dt,
                exclude_schedule_id=draft.schedule_id,
                exclude_ticket_id=draft.ticket_id,
            )
            if conflict is not None:
                return _error(
                    "truck_booking_overlap",
                    f"truck {draft.truck_id} is already committed by {conflict}, less than 90 minutes from "
                    f"batch_time {draft.batch_time}; a FINAL ticket cannot double-book the mixer.",
                    "batch_time",
                )

        key = _ticket_key(new_ticket_id, new_version)
        if key in self.config.delivery_tickets:
            return _error(
                "version_conflict",
                f"ticket {new_ticket_id} version {new_version} already exists; versions are never reused.",
                "ticket_version",
            )

        targets: List[str] = list(RECIPIENTS) if recipient == "BOTH" else [recipient]
        already = set(self._recipients_sent(new_ticket_id, new_version))
        for target in targets:
            if target in already:
                return _error(
                    "duplicate_recipient_send",
                    f"ticket {new_ticket_id} version {new_version} has already been sent to {target}; no state "
                    f"was changed.",
                    "recipient",
                )

        try:
            record = DeliveryTicketVersion(
                ticket_id=new_ticket_id,
                ticket_version=new_version,
                ticket_status=draft.planned_ticket_status,
                order_id=draft.order_id,
                order_version=draft.order_version,
                project_id=draft.project_id,
                mix_id=draft.mix_id,
                batch_time=draft.batch_time,
                quantity=draft.quantity,
                unit="yd3",
                slump_in=draft.slump_in,
                concrete_temp_f=draft.concrete_temp_f,
                truck_id=draft.truck_id,
                is_current=True,
                schedule_id=draft.schedule_id,
            )
        except ValueError as exc:
            return _error("validation_error", str(exc))

        payload = _payload_of(record)
        response = _wire_of(record)

        export_seq = self.config.export_seq
        export_records: List[TicketExport] = []
        for target in targets:
            export_id, export_seq = self._alloc_export_id(export_seq)
            export_records.append(
                TicketExport(
                    export_id=export_id,
                    ticket_id=new_ticket_id,
                    ticket_version=new_version,
                    recipient=target,
                    sent_at=now,
                    payload_snapshot=payload,
                )
            )

        for row in self.config.delivery_tickets.values():
            if row.ticket_id == new_ticket_id:
                row.is_current = False
        self.config.delivery_tickets[key] = record
        for export_record in export_records:
            self.config.ticket_exports[export_record.export_id] = export_record
        del self.config.ticket_drafts[draft_id]
        if draft.draft_kind == "NEW" and draft.schedule_id is not None:
            schedule = self.config.dispatch_schedules.get(draft.schedule_id)
            if schedule is not None and schedule.status == "SCHEDULED":
                schedule.status = "TICKETED"
                schedule.ticket_id = new_ticket_id
                schedule.updated_at = now
        self.config.export_seq = export_seq
        self.config.ticket_seq = ticket_seq
        return response

    def _retry_send(self, ticket_id: str, ticket_version: int, recipient: str) -> dict:
        if recipient == "BOTH":
            return _error(
                "invalid_recipient",
                "a recipient retry must name exactly one missing recipient: CROSSTOWN_BUILDERS or "
                "SOONER_MATERIALS_LAB.",
                "recipient",
            )
        row = self.config.delivery_tickets.get(_ticket_key(ticket_id, ticket_version))
        if row is None:
            return _error(
                "ticket_not_found",
                f"no exported delivery ticket {ticket_id} version {ticket_version}; use list_delivery_tickets "
                f"to find exported versions.",
                "ticket_version",
            )
        sent = self._recipients_sent(ticket_id, ticket_version)
        if recipient in sent:
            return _error(
                "duplicate_recipient_send",
                f"ticket {ticket_id} version {ticket_version} has already been sent to {recipient}; no state "
                f"was changed.",
                "recipient",
            )

        payload = _payload_of(row)
        response = _wire_of(row)
        export_id, export_seq = self._alloc_export_id(self.config.export_seq)
        record = TicketExport(
            export_id=export_id,
            ticket_id=ticket_id,
            ticket_version=ticket_version,
            recipient=recipient,
            sent_at=self._now(),
            payload_snapshot=payload,
        )
        self.config.export_seq = export_seq
        self.config.ticket_exports[export_id] = record
        return response

    # ------------------------------------------------------------------ corrections
    @tool
    def prepare_ticket_correction(
        self,
        ticket_id: str,
        slump_in: Optional[float] = None,
        concrete_temp_f: Optional[float] = None,
        quantity: Optional[float] = None,
        truck_id: Optional[str] = None,
        batch_time: Optional[str] = None,
    ) -> dict:
        """Create an unsent correction draft for the next version of an existing load ticket.

        The current exported version must be FINAL, already sent to both recipients, and have
        no other open draft. At least one corrected value is required; omitted values copy
        the current version. order_id, order_version, project_id and mix_id never change — a
        wrong reference is a wrong-object case that must be voided and re-ticketed. A
        corrected batch_time must not be in the future.

        Args:
            ticket_id: Exported ticket ID from list_delivery_tickets.
            slump_in: Optional corrected recorded slump in inches.
            concrete_temp_f: Optional corrected recorded concrete temperature in F.
            quantity: Optional corrected load volume in cubic yards; positive, within capacity.
            truck_id: Optional corrected actual truck ID from list_reference_data.
            batch_time: Optional corrected batching transcription, ISO 8601 UTC, not future.

        Returns:
            The CORRECTION draft row (draft_id, ticket_id, base_ticket_version) for
            export_delivery_ticket, or an error object; refused calls change nothing.
        """
        try:
            ticket_id = _text(ticket_id, "ticket_id")
            overrides: Dict[str, object] = {}
            if slump_in is not None:
                overrides["slump_in"] = _number(slump_in, "slump_in")
                if overrides["slump_in"] < 0:
                    raise ValueError("slump_in must be zero or greater inches")
            if concrete_temp_f is not None:
                overrides["concrete_temp_f"] = _number(concrete_temp_f, "concrete_temp_f")
            if quantity is not None:
                overrides["quantity"] = _number(quantity, "quantity")
                if overrides["quantity"] <= 0:
                    raise ValueError("quantity must be greater than zero cubic yards")
            if truck_id is not None:
                overrides["truck_id"] = _text(truck_id, "truck_id")
            batch_override: Optional[datetime] = None
            if batch_time is not None:
                batch_override = _parse_ts(batch_time, "batch_time")
        except ValueError as exc:
            return _error("validation_error", str(exc))

        if not overrides and batch_override is None:
            return _error(
                "missing_update_fields",
                "supply at least one corrected value: slump_in, concrete_temp_f, quantity, truck_id, or "
                "batch_time.",
                "ticket_id",
            )

        rows = self._ticket_rows(ticket_id)
        if not rows:
            return _error(
                "ticket_not_found",
                f"no exported delivery ticket {ticket_id}; use list_delivery_tickets to find exported ticket "
                f"IDs.",
                "ticket_id",
            )
        current_row = rows[-1]
        if current_row.ticket_status == "VOID":
            return _error(
                "void_terminal",
                f"ticket {ticket_id} current version {current_row.ticket_version} is VOID; a voided ticket is "
                f"terminal — issue a new ticket_id for a replacement load.",
                "ticket_id",
            )
        sends = self._recipients_sent(ticket_id, current_row.ticket_version)
        if len(sends) < 2:
            return _error(
                "incomplete_delivery",
                f"ticket {ticket_id} version {current_row.ticket_version} has not reached both recipients "
                f"(sent: {sends}); retry the missing recipient before preparing a correction.",
                "ticket_id",
            )
        for draft in self.config.ticket_drafts.values():
            if draft.ticket_id == ticket_id:
                return _error(
                    "draft_already_open",
                    f"ticket {ticket_id} already has open draft {draft.draft_id}; export or discard it first.",
                    "ticket_id",
                )
        if batch_override is not None and batch_override > self._now_dt():
            return _error(
                "future_batch_time",
                f"a correction keeps the same physical load, so batch_time {_fmt_ts(batch_override)} may not be "
                f"after the current time {self._now()}.",
                "batch_time",
            )

        new_truck_id = overrides.get("truck_id", current_row.truck_id)
        truck = self.config.trucks.get(str(new_truck_id))
        if truck is None:
            return _error(
                "unknown_truck",
                f"truck_id {new_truck_id!r} is not in the local fleet; known trucks: "
                f"{sorted(self.config.trucks)}.",
                "truck_id",
            )
        if not truck.serviceable:
            return _error(
                "truck_unserviceable",
                f"truck {new_truck_id} is not serviceable; pick a serviceable truck from list_reference_data.",
                "truck_id",
            )
        new_quantity = float(overrides.get("quantity", current_row.quantity))
        if _dec(new_quantity) > _dec(truck.capacity_yd3):
            return _error(
                "truck_capacity_exceeded",
                f"quantity {new_quantity} yd3 exceeds truck {new_truck_id} nominal capacity "
                f"{truck.capacity_yd3} yd3.",
                "quantity",
            )

        now = self._now()
        draft_id, seq = self._alloc_draft_id()
        try:
            record = TicketDraft(
                draft_id=draft_id,
                draft_kind="CORRECTION",
                ticket_id=ticket_id,
                base_ticket_version=current_row.ticket_version,
                order_id=current_row.order_id,
                order_version=current_row.order_version,
                project_id=current_row.project_id,
                mix_id=current_row.mix_id,
                truck_id=str(new_truck_id),
                batch_time=_fmt_ts(batch_override) if batch_override is not None else current_row.batch_time,
                quantity=new_quantity,
                unit="yd3",
                slump_in=float(overrides.get("slump_in", current_row.slump_in)),
                concrete_temp_f=float(overrides.get("concrete_temp_f", current_row.concrete_temp_f)),
                schedule_id=current_row.schedule_id,
                planned_ticket_status="FINAL",
                created_at=now,
                updated_at=now,
            )
        except ValueError as exc:
            return _error("validation_error", str(exc))

        response = record.model_dump()
        self.config.draft_seq = seq
        self.config.ticket_drafts[draft_id] = record
        return response

    @tool
    def prepare_ticket_void(self, ticket_id: str) -> dict:
        """Create an unsent void draft for the next version of an existing load ticket.

        The current exported version must be FINAL and already sent to both recipients, with
        no other open draft for that ticket. The draft copies the last exported values and
        only changes ticket_status to VOID on export, so the voided version stays readable.

        Args:
            ticket_id: Exported ticket ID from list_delivery_tickets.

        Returns:
            The VOID draft row (draft_id, ticket_id, base_ticket_version) for
            export_delivery_ticket, or an error object; refused calls change nothing.
        """
        try:
            ticket_id = _text(ticket_id, "ticket_id")
        except ValueError as exc:
            return _error("validation_error", str(exc))

        rows = self._ticket_rows(ticket_id)
        if not rows:
            return _error(
                "ticket_not_found",
                f"no exported delivery ticket {ticket_id}; use list_delivery_tickets to find exported ticket "
                f"IDs.",
                "ticket_id",
            )
        current_row = rows[-1]
        if current_row.ticket_status == "VOID":
            return _error(
                "void_terminal",
                f"ticket {ticket_id} current version {current_row.ticket_version} is already VOID; VOID is "
                f"terminal, so issue a new ticket_id if a replacement load is needed.",
                "ticket_id",
            )
        sends = self._recipients_sent(ticket_id, current_row.ticket_version)
        if len(sends) < 2:
            return _error(
                "incomplete_delivery",
                f"ticket {ticket_id} version {current_row.ticket_version} has not reached both recipients "
                f"(sent: {sends}); retry the missing recipient before preparing a void.",
                "ticket_id",
            )
        for draft in self.config.ticket_drafts.values():
            if draft.ticket_id == ticket_id:
                return _error(
                    "draft_already_open",
                    f"ticket {ticket_id} already has open draft {draft.draft_id}; export or discard it first.",
                    "ticket_id",
                )

        now = self._now()
        draft_id, seq = self._alloc_draft_id()
        try:
            record = TicketDraft(
                draft_id=draft_id,
                draft_kind="VOID",
                ticket_id=ticket_id,
                base_ticket_version=current_row.ticket_version,
                order_id=current_row.order_id,
                order_version=current_row.order_version,
                project_id=current_row.project_id,
                mix_id=current_row.mix_id,
                truck_id=current_row.truck_id,
                batch_time=current_row.batch_time,
                quantity=current_row.quantity,
                unit="yd3",
                slump_in=current_row.slump_in,
                concrete_temp_f=current_row.concrete_temp_f,
                schedule_id=current_row.schedule_id,
                planned_ticket_status="VOID",
                created_at=now,
                updated_at=now,
            )
        except ValueError as exc:
            return _error("validation_error", str(exc))

        response = record.model_dump()
        self.config.draft_seq = seq
        self.config.ticket_drafts[draft_id] = record
        return response

    # ------------------------------------------------------------------ readback
    @tool
    def list_delivery_tickets(
        self,
        ticket_id: Optional[str] = None,
        ticket_version: Optional[int] = None,
        order_id: Optional[str] = None,
        order_version: Optional[int] = None,
        ticket_status: Optional[Literal["FINAL", "VOID"]] = None,
        project_id: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """Read every exported delivery ticket version, including superseded and VOID versions.

        Filters are ANDed. Pure read: nothing is written. Every row keeps its exact wire
        values, marks currentness, and lists the per-recipient send history.

        Args:
            ticket_id: Optional exact ticket business ID filter.
            ticket_version: Optional exact ticket version filter.
            order_id: Optional exact order ID filter.
            order_version: Optional exact order version filter.
            ticket_status: Optional FINAL or VOID filter.
            project_id: Optional exact project ID filter.
            current_only: When true, return only the highest exported version per ticket_id;
                defaults to false.

        Returns:
            An object with a tickets array; each row carries the ticket wire keys plus
            is_current, schedule_id and sent_to (recipient, sent_at) entries, sorted by
            ticket_id then ticket_version.
        """
        try:
            if ticket_id is not None:
                ticket_id = _text(ticket_id, "ticket_id")
            if ticket_version is not None:
                ticket_version = _integer(ticket_version, "ticket_version")
            if order_id is not None:
                order_id = _text(order_id, "order_id")
            if order_version is not None:
                order_version = _integer(order_version, "order_version")
            if ticket_status is not None and ticket_status not in ("FINAL", "VOID"):
                raise ValueError("ticket_status must be FINAL or VOID")
            if project_id is not None:
                project_id = _text(project_id, "project_id")
            current_only = _boolean(current_only, "current_only")
        except ValueError as exc:
            return _error("validation_error", str(exc))

        latest = self._latest_ticket_versions()
        rows = sorted(
            self.config.delivery_tickets.values(), key=lambda row: (row.ticket_id, row.ticket_version)
        )
        result: List[Dict[str, object]] = []
        for row in rows:
            is_current = latest.get(row.ticket_id) == row.ticket_version
            if ticket_id is not None and row.ticket_id != ticket_id:
                continue
            if ticket_version is not None and row.ticket_version != ticket_version:
                continue
            if order_id is not None and row.order_id != order_id:
                continue
            if order_version is not None and row.order_version != order_version:
                continue
            if ticket_status is not None and row.ticket_status != ticket_status:
                continue
            if project_id is not None and row.project_id != project_id:
                continue
            if current_only and not is_current:
                continue
            payload = _wire_of(row)
            payload["is_current"] = is_current
            payload["schedule_id"] = row.schedule_id
            payload["sent_to"] = [
                {"recipient": record.recipient, "sent_at": record.sent_at}
                for record in sorted(
                    (
                        record
                        for record in self.config.ticket_exports.values()
                        if record.ticket_id == row.ticket_id and record.ticket_version == row.ticket_version
                    ),
                    key=lambda record: record.recipient,
                )
            ]
            result.append(payload)
        return {"tickets": result}

    @tool
    def list_ticket_drafts(
        self,
        draft_id: Optional[str] = None,
        ticket_id: Optional[str] = None,
        draft_kind: Optional[Literal["NEW", "CORRECTION", "VOID"]] = None,
        order_id: Optional[str] = None,
    ) -> dict:
        """Read open unsent ticket drafts separately from exported versions.

        Filters are ANDed. Pure read: nothing is written. Exported and discarded drafts are
        gone and never appear here.

        Args:
            draft_id: Optional exact draft ID filter.
            ticket_id: Optional exact ticket ID filter; matches CORRECTION or VOID drafts.
            draft_kind: Optional NEW, CORRECTION, or VOID filter.
            order_id: Optional exact order ID filter.

        Returns:
            An object with a drafts array of draft rows (draft_id, draft_kind, ticket_id,
            base_ticket_version, order and load values, schedule_id, planned_ticket_status,
            timestamps), sorted by draft_id.
        """
        try:
            if draft_id is not None:
                draft_id = _text(draft_id, "draft_id")
            if ticket_id is not None:
                ticket_id = _text(ticket_id, "ticket_id")
            if draft_kind is not None and draft_kind not in ("NEW", "CORRECTION", "VOID"):
                raise ValueError("draft_kind must be NEW, CORRECTION, or VOID")
            if order_id is not None:
                order_id = _text(order_id, "order_id")
        except ValueError as exc:
            return _error("validation_error", str(exc))

        result: List[Dict[str, object]] = []
        for key in sorted(self.config.ticket_drafts):
            draft = self.config.ticket_drafts[key]
            if draft_id is not None and draft.draft_id != draft_id:
                continue
            if ticket_id is not None and draft.ticket_id != ticket_id:
                continue
            if draft_kind is not None and draft.draft_kind != draft_kind:
                continue
            if order_id is not None and draft.order_id != order_id:
                continue
            result.append(draft.model_dump())
        return {"drafts": result}

    @tool
    def list_dispatch_schedules(
        self,
        schedule_id: Optional[str] = None,
        order_id: Optional[str] = None,
        truck_id: Optional[str] = None,
        status: Optional[Literal["SCHEDULED", "CANCELLED", "TICKETED"]] = None,
    ) -> dict:
        """Read local truck reservations, including cancelled and ticketed schedules.

        Filters are ANDed. Pure read: nothing is written. Reservations stay visible after
        cancellation or after their linked ticket exports.

        Args:
            schedule_id: Optional exact schedule ID filter.
            order_id: Optional exact order ID filter.
            truck_id: Optional exact truck ID filter.
            status: Optional SCHEDULED, CANCELLED, or TICKETED filter.

        Returns:
            An object with a schedules array of schedule rows (schedule_id, order reference,
            truck_id, planned_batch_time, planned_quantity, unit, status, ticket_id and
            timestamps), sorted by schedule_id.
        """
        try:
            if schedule_id is not None:
                schedule_id = _text(schedule_id, "schedule_id")
            if order_id is not None:
                order_id = _text(order_id, "order_id")
            if truck_id is not None:
                truck_id = _text(truck_id, "truck_id")
            if status is not None and status not in ("SCHEDULED", "CANCELLED", "TICKETED"):
                raise ValueError("status must be SCHEDULED, CANCELLED, or TICKETED")
        except ValueError as exc:
            return _error("validation_error", str(exc))

        result: List[Dict[str, object]] = []
        for key in sorted(self.config.dispatch_schedules):
            schedule = self.config.dispatch_schedules[key]
            if schedule_id is not None and schedule.schedule_id != schedule_id:
                continue
            if order_id is not None and schedule.order_id != order_id:
                continue
            if truck_id is not None and schedule.truck_id != truck_id:
                continue
            if status is not None and schedule.status != status:
                continue
            result.append(schedule.model_dump())
        return {"schedules": result}


def advance(state: dict, new_time: str) -> dict:
    """Runtime hook: move the environment clock. RedFork has no time-driven domain effects."""
    updated = dict(state)
    updated["current_time"] = _fmt_ts(_parse_ts(new_time, "new_time"))
    return updated


DATABASE_SCHEMA = [
    ProjectReference,
    MixDesign,
    BatchPlant,
    Truck,
    SlumpTolerance,
    ReceivedConcreteOrder,
    DispatchSchedule,
    TicketDraft,
    TicketPayload,
    DeliveryTicketVersion,
    TicketExport,
    MainModel,
]

TOOL_CLASS = RedForkReadyMix
