"""RelocationDesk — relocation management console for Meridian Medical's 2026 transfer program.

The desk owns client policy, cost estimates, versioned move orders, inbound weight-ticket and
delivery evidence, versioned valuation claims and inbound terminal claim settlements. It never
packs, hauls, delivers, adjudicates coverage or takes physical custody.
"""

import calendar
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Any, Dict, List, Literal, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool


CHICAGO_TZ = ZoneInfo("America/Chicago")
SEASON_START = date(2026, 6, 1)
SEASON_END = date(2026, 8, 31)
DAMAGE_TYPE_VALUES = ("SURFACE_SCRATCH", "BROKEN", "CRUSHED", "LOST", "WATER_DAMAGE")
SERVICE_VALUES = ("PACK", "LOAD", "LINEHAUL", "DELIVER_UNPACK")
EXCEPTION_VALUES = ("NONE", "SHORTAGE", "DAMAGE", "DELAY")
SETTLEMENT_METHOD_VALUES = ("CASH", "REPAIR", "REPLACE")


# ---------------------------------------------------------------------------
# small pure helpers
# ---------------------------------------------------------------------------

def _refuse(code: str, message: str, field: str) -> Dict[str, Any]:
    """Build the native refusal envelope."""
    return {"success": False, "error": {"code": code, "message": message, "field": field}}


def _blocker(code: str, message: str, field: str) -> Dict[str, str]:
    return {"code": code, "message": message, "field": field}


def _parse_instant(value: Any) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _format_instant(moment: datetime) -> str:
    offset = moment.utcoffset()
    if offset is not None and offset == timedelta(0):
        return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return moment.isoformat()


def _parse_date_value(value: Any) -> Optional[date]:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _add_months(moment: datetime, months: int) -> datetime:
    index = moment.month - 1 + months
    year = moment.year + index // 12
    month = index % 12 + 1
    day = min(moment.day, calendar.monthrange(year, month)[1])
    return moment.replace(year=year, month=month, day=day)


def _int_error(value: Any, field: str, *, positive: bool = False, minimum: Optional[int] = None) -> Optional[Dict[str, Any]]:
    if isinstance(value, bool) or not isinstance(value, int):
        return _refuse("invalid_argument", f"{field} must be an integer; received {value!r}.", field)
    if positive and value <= 0:
        return _refuse("invalid_argument", f"{field} must be a positive integer; received {value}.", field)
    if minimum is not None and value < minimum:
        return _refuse("invalid_argument", f"{field} must be at least {minimum}; received {value}.", field)
    return None


def _text_error(value: Any, field: str) -> Optional[Dict[str, Any]]:
    if not isinstance(value, str) or not value.strip():
        return _refuse("invalid_argument", f"{field} must be a non-empty string.", field)
    return None


def _delivery_payment_threshold(total_usd: int, estimate_type: str) -> int:
    if estimate_type == "BINDING":
        return total_usd
    return (total_usd * 110 + 99) // 100


def _move_suffix(move_id: str) -> str:
    return move_id[len("MOVE-"):] if move_id.startswith("MOVE-") else move_id


def _next_identifier(existing_keys: Any, prefix: str) -> str:
    taken = set(existing_keys)
    highest = 0
    for key in taken:
        if isinstance(key, str) and key.startswith(prefix):
            suffix = key[len(prefix):]
            if suffix.isdigit():
                highest = max(highest, int(suffix))
    counter = highest
    while True:
        counter += 1
        candidate = f"{prefix}{counter:02d}"
        if candidate not in taken:
            return candidate


# ---------------------------------------------------------------------------
# database schema
# ---------------------------------------------------------------------------

class ClientPolicy(BaseModel):
    """Meridian Medical's 2026 relocation program policy (static reference record)."""

    client_id: str = Field(description="Client business identifier.")
    client_name: str = Field(description="Client display name.")
    program_year: int = Field(description="Relocation program year.")
    valuation_coverage: Literal["BASIC", "FULL_VALUE"] = Field(description="Program liability election.")
    authorized_services: List[Literal["PACK", "LOAD", "LINEHAUL", "DELIVER_UNPACK"]] = Field(
        description="Allowed service lines."
    )
    claim_filing_window_months: int = Field(description="Calendar-month claim filing window after delivery.")
    full_value_minimum_usd_per_lb: int = Field(description="Full-value minimum valuation rate in whole USD per pound.")


class MoveReference(BaseModel):
    """Employee and site reference record binding a move to its client and participants."""

    move_id: str = Field(description="Move business identifier.")
    client_id: str = Field(description="Client identifier.")
    employee_id: str = Field(description="Pseudonymous employee identifier.")
    employee_label: str = Field(description="Pseudonymous employee display label.")
    origin_site_id: str = Field(description="Origin site code.")
    origin_city: str = Field(description="Origin city.")
    origin_state: str = Field(description="Origin state code.")
    destination_site_id: str = Field(description="Destination site code.")
    destination_city: str = Field(description="Destination city.")
    destination_state: str = Field(description="Destination state code.")


class CostEstimate(BaseModel):
    """Local pre-load charge estimate authored by the counselor."""

    estimate_id: str = Field(description="Local estimate identifier.")
    move_id: str = Field(description="Move this estimate belongs to.")
    estimate_type: Literal["BINDING", "NON_BINDING"] = Field(description="Binding basis of the estimate.")
    survey_basis: Literal["PHYSICAL_SURVEY", "WRITTEN_WAIVER"] = Field(description="Survey or written-waiver basis.")
    waiver_reference: Optional[str] = Field(default=None, description="Written survey-waiver reference, or null.")
    estimated_weight_lb: int = Field(description="Estimated weight in whole pounds.")
    service_lines: List[Literal["PACK", "LOAD", "LINEHAUL", "DELIVER_UNPACK"]] = Field(
        description="Service lines covered by the estimate."
    )
    total_usd: int = Field(description="Estimate total in whole USD.")
    created_at: str = Field(description="Instant the estimate was created.")
    updated_at: str = Field(description="Instant the estimate was last replaced.")


class MoveOrderVersion(BaseModel):
    """One version of a move order exported to MillCityMoving."""

    move_id: str = Field(description="Move business identifier.")
    version: int = Field(description="Positive version number; highest is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Exact prior version, or null on the first version.")
    client_id: str = Field(description="Client identifier.")
    employee_id: str = Field(description="Employee identifier.")
    origin_site_id: str = Field(description="Origin site code.")
    destination_site_id: str = Field(description="Destination site code.")
    pack_date: str = Field(description="Date-only pack date in America/Chicago.")
    load_date: str = Field(description="Date-only load date in America/Chicago.")
    delivery_window_start: str = Field(description="Date-only delivery-window start in America/Chicago.")
    delivery_window_end: str = Field(description="Date-only delivery-window end in America/Chicago.")
    estimated_weight_lb: int = Field(description="Survey-based estimated weight in whole pounds.")
    valuation_coverage: Literal["BASIC", "FULL_VALUE"] = Field(description="Liability election carried on the move order.")
    status: Literal["BOOKED", "CANCELLED"] = Field(description="BOOKED or terminal CANCELLED.")


class WeightTicketVersion(BaseModel):
    """One version of a scale weight ticket received from VikingVanLines."""

    weight_ticket_id: str = Field(description="Producer business identifier.")
    version: int = Field(description="Positive version number; highest is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Exact prior version, or null on the first version.")
    move_id: str = Field(description="Move business identifier cited by the ticket.")
    move_version: int = Field(description="Exact move-order version cited by the ticket.")
    weighed_at: str = Field(description="Instant of weighing.")
    gross_vehicle_weight_lb: int = Field(description="Gross vehicle weight in whole pounds.")
    tare_weight_lb: int = Field(description="Tare vehicle weight in whole pounds.")
    shipment_weight_lb: int = Field(description="Net shipment weight in whole pounds.")
    scale_location: str = Field(description="Scale name and location exactly as received.")
    status: Literal["FINAL", "VOID"] = Field(description="FINAL or terminal VOID.")


class DeliveryException(BaseModel):
    """One item-level delivery exception reported by the destination agent."""

    item_id: str = Field(description="Inventory item identifier as received.")
    exception_type: Literal["NONE", "SHORTAGE", "DAMAGE", "DELAY"] = Field(description="Exception classification.")
    pieces: int = Field(description="Pieces affected.")
    note: str = Field(description="Exception note exactly as received.")


class DeliveryConfirmationVersion(BaseModel):
    """One version of a delivery confirmation received from CapitolMoving."""

    confirmation_id: str = Field(description="Producer business identifier.")
    version: int = Field(description="Positive version number; highest is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Exact prior version, or null on the first version.")
    move_id: str = Field(description="Move business identifier cited by the confirmation.")
    move_version: int = Field(description="Exact move-order version cited by the confirmation.")
    dispatch_id: str = Field(description="Linehaul dispatch identifier as received.")
    dispatch_version: int = Field(description="Exact dispatch version as received.")
    delivered_at: str = Field(description="Instant delivery occurred.")
    piece_count_delivered: int = Field(description="Whole pieces delivered.")
    piece_count_missing: int = Field(description="Whole pieces missing; may be 0.")
    exceptions: List[DeliveryException] = Field(description="Item-level exceptions; empty means no exception.")
    status: Literal["DELIVERED", "PARTIAL", "REFUSED", "VOID"] = Field(description="Delivery status.")


class ClaimLineItem(BaseModel):
    """One itemized damage line on a valuation claim."""

    item_id: str = Field(description="Inventory item identifier.")
    damage_type: Literal["SURFACE_SCRATCH", "BROKEN", "CRUSHED", "LOST", "WATER_DAMAGE"] = Field(
        description="Damage classification from the local catalog."
    )
    claimed_amount_usd: int = Field(description="Claimed amount for the item in whole USD.")


class ClaimDraft(BaseModel):
    """Unsent valuation-claim draft owned by the desk."""

    draft_id: str = Field(description="Local draft identifier.")
    move_id: str = Field(description="Move business identifier cited by the draft.")
    move_version: int = Field(description="Move-order version the draft intends to cite.")
    delivery_confirmation_id: str = Field(description="Delivery confirmation identifier the draft intends to cite.")
    delivery_confirmation_version: int = Field(description="Exact delivery confirmation version the draft intends to cite.")
    claimed_amount_usd: int = Field(description="Total claimed amount in whole USD.")
    line_items: List[ClaimLineItem] = Field(description="Itemized damage claims.")
    status: Literal["DRAFT", "EXPORTED"] = Field(description="DRAFT or EXPORTED.")
    created_at: str = Field(description="Instant the draft was created.")
    updated_at: str = Field(description="Instant the draft was last replaced.")


class ValuationClaimVersion(BaseModel):
    """One version of a valuation claim exported to BadgerClaims."""

    claim_id: str = Field(description="Claim business identifier.")
    version: int = Field(description="Positive version number; highest is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Exact prior version, or null on the first version.")
    move_id: str = Field(description="Move business identifier.")
    move_version: int = Field(description="Exact move-order version cited by the claim.")
    client_id: str = Field(description="Client identifier.")
    employee_id: str = Field(description="Employee identifier.")
    delivery_confirmation_id: str = Field(description="Delivery confirmation identifier cited by the claim.")
    delivery_confirmation_version: int = Field(description="Exact delivery confirmation version cited by the claim.")
    valuation_coverage: Literal["BASIC", "FULL_VALUE"] = Field(description="Liability election carried by the claim.")
    claimed_amount_usd: int = Field(description="Total claimed amount in whole USD.")
    status: Literal["OPEN", "UNDER_REVIEW", "WITHDRAWN"] = Field(description="Claim status.")
    line_items: List[ClaimLineItem] = Field(description="Itemized damage claims.")


class ClaimSettlement(BaseModel):
    """Terminal unversioned settlement received from BadgerClaims."""

    settlement_id: str = Field(description="Producer terminal settlement identifier.")
    claim_id: str = Field(description="Claim business identifier settled.")
    claim_version: int = Field(description="Exact claim version this settlement authorizes.")
    status: Literal["APPROVED", "PARTIAL", "DENIED"] = Field(description="Settlement status.")
    approved_amount_usd: int = Field(description="Whole USD approved.")
    deductible_usd: int = Field(description="Whole USD deductible.")
    settlement_method: Optional[Literal["CASH", "REPAIR", "REPLACE"]] = Field(
        description="CASH, REPAIR, REPLACE, or null exactly when DENIED."
    )
    settled_at: str = Field(description="Instant the settlement was made.")


def _meridian_policy() -> ClientPolicy:
    return ClientPolicy(
        client_id="MER-0142",
        client_name="Meridian Medical",
        program_year=2026,
        valuation_coverage="FULL_VALUE",
        authorized_services=["PACK", "LOAD", "LINEHAUL", "DELIVER_UNPACK"],
        claim_filing_window_months=9,
        full_value_minimum_usd_per_lb=6,
    )


def _opening_move_reference() -> MoveReference:
    return MoveReference(
        move_id="MOVE-2026-0142",
        client_id="MER-0142",
        employee_id="EMP-0142",
        employee_label="Employee 0142",
        origin_site_id="ORIGIN-MN-0142",
        origin_city="Minneapolis",
        origin_state="MN",
        destination_site_id="DEST-WI-0142",
        destination_city="Madison",
        destination_state="WI",
    )


def _opening_move_order() -> MoveOrderVersion:
    return MoveOrderVersion(
        move_id="MOVE-2026-0142",
        version=1,
        supersedes_version=None,
        client_id="MER-0142",
        employee_id="EMP-0142",
        origin_site_id="ORIGIN-MN-0142",
        destination_site_id="DEST-WI-0142",
        pack_date="2026-06-22",
        load_date="2026-06-23",
        delivery_window_start="2026-06-26",
        delivery_window_end="2026-06-30",
        estimated_weight_lb=2400,
        valuation_coverage="FULL_VALUE",
        status="BOOKED",
    )


class MainModel(BaseModel):
    """Complete RelocationDesk state."""

    current_time: str = Field(default="2026-06-15T13:00:00+00:00", description="Runtime-owned current instant.")
    client_policies: Dict[str, ClientPolicy] = Field(
        default_factory=lambda: {"MER-0142": _meridian_policy()},
        description="Client program policies keyed by client_id.",
    )
    move_references: Dict[str, MoveReference] = Field(
        default_factory=lambda: {"MOVE-2026-0142": _opening_move_reference()},
        description="Employee and site references keyed by move_id.",
    )
    cost_estimates: Dict[str, CostEstimate] = Field(default_factory=dict, description="Cost estimates keyed by estimate_id.")
    move_orders: Dict[str, List[MoveOrderVersion]] = Field(
        default_factory=lambda: {"MOVE-2026-0142": [_opening_move_order()]},
        description="Move-order version history keyed by move_id.",
    )
    weight_tickets: Dict[str, List[WeightTicketVersion]] = Field(
        default_factory=dict, description="Received weight-ticket version history keyed by weight_ticket_id."
    )
    delivery_confirmations: Dict[str, List[DeliveryConfirmationVersion]] = Field(
        default_factory=dict, description="Received delivery-confirmation version history keyed by confirmation_id."
    )
    claim_drafts: Dict[str, ClaimDraft] = Field(default_factory=dict, description="Claim drafts keyed by draft_id.")
    claims: Dict[str, List[ValuationClaimVersion]] = Field(
        default_factory=dict, description="Valuation-claim version history keyed by claim_id."
    )
    claim_settlements: Dict[str, ClaimSettlement] = Field(
        default_factory=dict, description="Received settlements keyed by settlement_id."
    )


DATABASE_SCHEMA = [
    ClientPolicy,
    MoveReference,
    CostEstimate,
    MoveOrderVersion,
    WeightTicketVersion,
    DeliveryException,
    DeliveryConfirmationVersion,
    ClaimLineItem,
    ClaimDraft,
    ValuationClaimVersion,
    ClaimSettlement,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/client_policies",
        "/move_references",
        "/move_orders",
        "/cost_estimates",
        "/claim_drafts",
        "/claims",
    ],
    "advance": [
        "/weight_tickets",
        "/delivery_confirmations",
        "/claim_settlements",
    ],
    "protected": [
        "/current_time",
    ],
    "collections": {
        "/client_policies": {"key": "client_id"},
        "/move_references": {"key": "move_id"},
        "/cost_estimates": {"key": "estimate_id"},
        "/claim_drafts": {"key": "draft_id"},
        "/claim_settlements": {"key": "settlement_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring. Never mutates its inputs."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"mode {mode!r} is not supported; use 'seed' or 'advance'.")
    before = before or {}
    after = after or {}

    for field, label in (("client_policies", "Client policy"), ("move_references", "Move reference")):
        prior = before.get(field) or {}
        current = after.get(field) or {}
        for record_id, record in prior.items():
            if current.get(record_id) != record:
                raise ValueError(
                    f"{label} {record_id} is a static reference record and may not be changed or removed in {mode} mode."
                )

    prior_settlements = before.get("claim_settlements") or {}
    current_settlements = after.get("claim_settlements") or {}
    for settlement_id, record in prior_settlements.items():
        if current_settlements.get(settlement_id) != record:
            raise ValueError(
                f"Settlement {settlement_id} is terminal and unversioned; it may not be changed or removed after receipt."
            )

    versioned = (
        ("move_orders", "move_id", "status", "CANCELLED", "Move order"),
        ("weight_tickets", "weight_ticket_id", "status", "VOID", "Weight ticket"),
        ("delivery_confirmations", "confirmation_id", "status", "VOID", "Delivery confirmation"),
        ("claims", "claim_id", "status", "WITHDRAWN", "Claim"),
    )
    for field, id_field, status_field, terminal, label in versioned:
        prior = before.get(field) or {}
        current = after.get(field) or {}
        for business_id, versions in prior.items():
            stored = {v.get("version"): v for v in (current.get(business_id) or [])}
            for record in versions:
                if stored.get(record.get("version")) != record:
                    raise ValueError(
                        f"{label} {business_id} version {record.get('version')} is committed history and may not be "
                        f"changed or removed; issue a new version citing supersedes_version {record.get('version')}."
                    )
        for business_id, versions in current.items():
            ordered = sorted(versions, key=lambda v: v.get("version") or 0)
            for index, record in enumerate(ordered, start=1):
                if record.get(id_field) != business_id:
                    raise ValueError(
                        f"{label} stored under {business_id} carries {id_field} {record.get(id_field)}; every version "
                        f"must keep the business ID of its key."
                    )
                if record.get("version") != index:
                    raise ValueError(
                        f"{label} {business_id} versions must run 1..N without gaps; found version "
                        f"{record.get('version')} at position {index}."
                    )
                expected = None if index == 1 else index - 1
                if record.get("supersedes_version") != expected:
                    raise ValueError(
                        f"{label} {business_id} version {index} must cite supersedes_version {expected}; found "
                        f"{record.get('supersedes_version')}."
                    )
            for record in ordered[:-1]:
                if record.get(status_field) == terminal:
                    raise ValueError(
                        f"{label} {business_id} version {record.get('version')} is {terminal} and terminal, but version "
                        f"{ordered[-1].get('version')} follows it; recovery requires a fresh business ID."
                    )

    references = after.get("move_references") or {}
    orders = after.get("move_orders") or {}

    def order_version(move_id: Any, version: Any) -> Optional[dict]:
        for record in orders.get(move_id) or []:
            if record.get("version") == version:
                return record
        return None

    for move_id, versions in orders.items():
        reference = references.get(move_id)
        for record in versions:
            if reference is not None:
                for field in ("client_id", "employee_id", "origin_site_id", "destination_site_id"):
                    if record.get(field) != reference.get(field):
                        raise ValueError(
                            f"Move order {move_id} version {record.get('version')} has {field} {record.get(field)} but "
                            f"move reference {move_id} has {reference.get(field)}; a move order may not repoint the "
                            f"client, employee or sites."
                        )
            ordered_dates = []
            for field in ("pack_date", "load_date", "delivery_window_start", "delivery_window_end"):
                value = _parse_date_value(record.get(field))
                if value is None:
                    raise ValueError(
                        f"Move order {move_id} version {record.get('version')} field {field} must be a date-only value; "
                        f"found {record.get(field)!r}."
                    )
                ordered_dates.append(value)
            if ordered_dates[0] > ordered_dates[1] or ordered_dates[1] > ordered_dates[2] or ordered_dates[2] > ordered_dates[3]:
                raise ValueError(
                    f"Move order {move_id} version {record.get('version')} dates must satisfy pack_date <= load_date <= "
                    f"delivery_window_start <= delivery_window_end; found {record.get('pack_date')}, "
                    f"{record.get('load_date')}, {record.get('delivery_window_start')}, {record.get('delivery_window_end')}."
                )
            weight = record.get("estimated_weight_lb")
            if isinstance(weight, bool) or not isinstance(weight, int) or weight <= 0:
                raise ValueError(
                    f"Move order {move_id} version {record.get('version')} estimated_weight_lb must be a positive "
                    f"integer; found {weight!r}."
                )

    for ticket_id, versions in (after.get("weight_tickets") or {}).items():
        for record in versions:
            if order_version(record.get("move_id"), record.get("move_version")) is None:
                raise ValueError(
                    f"Weight ticket {ticket_id} version {record.get('version')} cites move {record.get('move_id')} "
                    f"version {record.get('move_version')}, which is not stored; cite an existing move order version."
                )
            figures = {}
            for field in ("gross_vehicle_weight_lb", "tare_weight_lb", "shipment_weight_lb"):
                value = record.get(field)
                if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                    raise ValueError(
                        f"Weight ticket {ticket_id} version {record.get('version')} {field} must be a positive integer; "
                        f"found {value!r}."
                    )
                figures[field] = value
            if figures["gross_vehicle_weight_lb"] - figures["tare_weight_lb"] != figures["shipment_weight_lb"]:
                raise ValueError(
                    f"Weight ticket {ticket_id} version {record.get('version')} must satisfy "
                    f"gross_vehicle_weight_lb - tare_weight_lb = shipment_weight_lb; "
                    f"{figures['gross_vehicle_weight_lb']} - {figures['tare_weight_lb']} != "
                    f"{figures['shipment_weight_lb']}."
                )

    for confirmation_id, versions in (after.get("delivery_confirmations") or {}).items():
        for record in versions:
            if order_version(record.get("move_id"), record.get("move_version")) is None:
                raise ValueError(
                    f"Delivery confirmation {confirmation_id} version {record.get('version')} cites move "
                    f"{record.get('move_id')} version {record.get('move_version')}, which is not stored."
                )

    for claim_id, versions in (after.get("claims") or {}).items():
        for record in versions:
            order = order_version(record.get("move_id"), record.get("move_version"))
            if order is None:
                raise ValueError(
                    f"Claim {claim_id} version {record.get('version')} cites move {record.get('move_id')} version "
                    f"{record.get('move_version')}, which is not stored."
                )
            if record.get("valuation_coverage") != order.get("valuation_coverage"):
                raise ValueError(
                    f"Claim {claim_id} version {record.get('version')} must carry valuation_coverage "
                    f"{order.get('valuation_coverage')} from move order {record.get('move_id')} version "
                    f"{record.get('move_version')}; found {record.get('valuation_coverage')}."
                )
            reference = references.get(record.get("move_id"))
            if reference is not None:
                for field in ("client_id", "employee_id"):
                    if record.get(field) != reference.get(field):
                        raise ValueError(
                            f"Claim {claim_id} version {record.get('version')} has {field} {record.get(field)} but move "
                            f"reference {record.get('move_id')} has {reference.get(field)}."
                        )
            if record.get("status") != "WITHDRAWN":
                confirmations = (after.get("delivery_confirmations") or {}).get(
                    record.get("delivery_confirmation_id")
                ) or []
                if not any(c.get("version") == record.get("delivery_confirmation_version") for c in confirmations):
                    raise ValueError(
                        f"Claim {claim_id} version {record.get('version')} cites delivery confirmation "
                        f"{record.get('delivery_confirmation_id')} version {record.get('delivery_confirmation_version')}, "
                        f"which is not stored."
                    )
                line_sum = sum(int(item.get("claimed_amount_usd") or 0) for item in record.get("line_items") or [])
                if line_sum != record.get("claimed_amount_usd"):
                    raise ValueError(
                        f"Claim {claim_id} version {record.get('version')} claimed_amount_usd "
                        f"{record.get('claimed_amount_usd')} must equal the line-item sum {line_sum}."
                    )

    for settlement_id, record in current_settlements.items():
        claim_versions = (after.get("claims") or {}).get(record.get("claim_id")) or []
        target = next((v for v in claim_versions if v.get("version") == record.get("claim_version")), None)
        if target is None:
            raise ValueError(
                f"Settlement {settlement_id} names claim {record.get('claim_id')} version {record.get('claim_version')}, "
                f"which is not stored."
            )
        if target.get("status") == "WITHDRAWN":
            raise ValueError(
                f"Settlement {settlement_id} names claim {record.get('claim_id')} version {record.get('claim_version')}, "
                f"which is WITHDRAWN; a withdrawal cannot be settled."
            )
        status = record.get("status")
        method = record.get("settlement_method")
        approved = record.get("approved_amount_usd")
        if status == "DENIED":
            if approved != 0 or method is not None:
                raise ValueError(
                    f"Settlement {settlement_id} is DENIED, so approved_amount_usd must be 0 and settlement_method must "
                    f"be null; found {approved!r} and {method!r}."
                )
        else:
            if isinstance(approved, bool) or not isinstance(approved, int) or approved <= 0:
                raise ValueError(
                    f"Settlement {settlement_id} is {status}, so approved_amount_usd must be a positive integer; found "
                    f"{approved!r}."
                )
            if method not in SETTLEMENT_METHOD_VALUES:
                raise ValueError(
                    f"Settlement {settlement_id} is {status}, so settlement_method must be CASH, REPAIR or REPLACE; "
                    f"found {method!r}."
                )
        if target.get("valuation_coverage") == "FULL_VALUE" and record.get("deductible_usd") != 0:
            raise ValueError(
                f"Settlement {settlement_id} names a FULL_VALUE claim, so deductible_usd must be 0; found "
                f"{record.get('deductible_usd')}."
            )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------

class RelocationDesk:
    """Relocation management console for Meridian Medical's 2026 transfer program."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # -- private helpers ---------------------------------------------------

    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            return datetime(2026, 6, 15, 13, 0, tzinfo=timezone.utc)
        return parsed

    def _commit(self, candidate: MainModel) -> None:
        self.config = MainModel(**candidate.model_dump())

    def _move_guard(self, move_id: Any) -> Optional[Dict[str, Any]]:
        error = _text_error(move_id, "move_id")
        if error is not None:
            return error
        if move_id not in self.config.move_orders and move_id not in self.config.move_references:
            return _refuse("not_found", f"Move {move_id} is not known to RelocationDesk.", "move_id")
        return None

    def _current_move_version(self, state: MainModel, move_id: str) -> Optional[MoveOrderVersion]:
        versions = state.move_orders.get(move_id) or []
        if not versions:
            return None
        return max(versions, key=lambda v: v.version)

    def _policy_for_move(self, state: MainModel, move_id: str) -> Optional[ClientPolicy]:
        reference = state.move_references.get(move_id)
        if reference is not None:
            return state.client_policies.get(reference.client_id)
        current = self._current_move_version(state, move_id)
        if current is not None:
            return state.client_policies.get(current.client_id)
        return None

    def _before_load_cutoff(self, load_date: date) -> bool:
        cutoff = datetime(load_date.year, load_date.month, load_date.day, tzinfo=CHICAGO_TZ)
        return self._now() < cutoff

    def _selected_weight_ticket(
        self, state: MainModel, move_id: str, move_version: int
    ) -> Optional[WeightTicketVersion]:
        candidates: List[WeightTicketVersion] = []
        for versions in state.weight_tickets.values():
            if not versions:
                continue
            current = max(versions, key=lambda v: v.version)
            if (
                current.move_id == move_id
                and current.move_version == move_version
                and current.status == "FINAL"
            ):
                candidates.append(current)
        if not candidates:
            return None

        def sort_key(ticket: WeightTicketVersion):
            moment = _parse_instant(ticket.weighed_at) or datetime.min.replace(tzinfo=timezone.utc)
            return (moment, ticket.version, ticket.weight_ticket_id)

        return max(candidates, key=sort_key)

    def _filing_review(self, state: MainModel, draft: ClaimDraft):
        blockers: List[Dict[str, str]] = []
        move_versions = state.move_orders.get(draft.move_id) or []
        cited_move = next((v for v in move_versions if v.version == draft.move_version), None)
        coverage = cited_move.valuation_coverage if cited_move is not None else None
        if cited_move is None:
            available = sorted(v.version for v in move_versions)
            blockers.append(
                _blocker(
                    "move_version_not_found",
                    f"Move order {draft.move_id} version {draft.move_version} is not stored; stored versions are "
                    f"{available}. Export the move order version before citing it.",
                    "move_version",
                )
            )

        confirmations = state.delivery_confirmations.get(draft.delivery_confirmation_id) or []
        current_conf = max(confirmations, key=lambda c: c.version) if confirmations else None
        cited_conf = next(
            (c for c in confirmations if c.version == draft.delivery_confirmation_version), None
        )
        evidence = cited_conf if cited_conf is not None else current_conf

        delivered_at_text: Optional[str] = None
        deadline: Optional[datetime] = None
        if current_conf is None:
            blockers.append(
                _blocker(
                    "delivery_confirmation_not_found",
                    f"Delivery confirmation {draft.delivery_confirmation_id} has not been received; only a received "
                    f"delivery confirmation is proof of delivery.",
                    "delivery_confirmation_id",
                )
            )
        else:
            delivered_at_text = current_conf.delivered_at
            if cited_conf is None:
                available = sorted(c.version for c in confirmations)
                blockers.append(
                    _blocker(
                        "delivery_confirmation_version_not_found",
                        f"Delivery confirmation {draft.delivery_confirmation_id} version "
                        f"{draft.delivery_confirmation_version} is not stored; stored versions are {available}.",
                        "delivery_confirmation_version",
                    )
                )
            elif current_conf.version != cited_conf.version:
                blockers.append(
                    _blocker(
                        "delivery_confirmation_superseded",
                        f"Delivery confirmation {draft.delivery_confirmation_id} version {cited_conf.version} is "
                        f"superseded by version {current_conf.version}; cite the current version.",
                        "delivery_confirmation_version",
                    )
                )
            if current_conf.status not in ("DELIVERED", "PARTIAL"):
                blockers.append(
                    _blocker(
                        "delivery_confirmation_status",
                        f"Current delivery confirmation {draft.delivery_confirmation_id} version "
                        f"{current_conf.version} has status {current_conf.status}; a claim requires DELIVERED or PARTIAL.",
                        "delivery_confirmation_id",
                    )
                )
            if current_conf.move_id != draft.move_id or current_conf.move_version != draft.move_version:
                blockers.append(
                    _blocker(
                        "delivery_confirmation_mismatch",
                        f"Delivery confirmation {draft.delivery_confirmation_id} version {current_conf.version} covers "
                        f"move {current_conf.move_id} version {current_conf.move_version}, not move {draft.move_id} "
                        f"version {draft.move_version}.",
                        "delivery_confirmation_id",
                    )
                )

        evidence_items: List[str] = []
        if evidence is not None:
            for exception in evidence.exceptions:
                if exception.exception_type != "NONE" and exception.item_id not in evidence_items:
                    evidence_items.append(exception.item_id)

        reported: List[str] = []
        for item in draft.line_items:
            if item.damage_type not in DAMAGE_TYPE_VALUES:
                blockers.append(
                    _blocker(
                        "damage_type_not_cataloged",
                        f"Line item {item.item_id} damage_type {item.damage_type} is not one of "
                        f"{list(DAMAGE_TYPE_VALUES)}.",
                        "line_items",
                    )
                )
            if item.item_id not in evidence_items and item.item_id not in reported:
                reported.append(item.item_id)
                blockers.append(
                    _blocker(
                        "item_not_in_evidence",
                        f"Item {item.item_id} does not appear as a non-NONE exception on the cited delivery evidence; "
                        f"evidence items are {evidence_items}.",
                        "line_items",
                    )
                )

        line_sum = sum(item.claimed_amount_usd for item in draft.line_items)
        if draft.claimed_amount_usd <= 0:
            blockers.append(
                _blocker(
                    "claimed_amount_not_positive",
                    f"claimed_amount_usd must be a positive integer for a filed claim; found "
                    f"{draft.claimed_amount_usd}.",
                    "claimed_amount_usd",
                )
            )
        if draft.claimed_amount_usd != line_sum:
            blockers.append(
                _blocker(
                    "claimed_amount_mismatch",
                    f"claimed_amount_usd {draft.claimed_amount_usd} must equal the line-item sum {line_sum}.",
                    "claimed_amount_usd",
                )
            )

        policy = self._policy_for_move(state, draft.move_id)
        ticket = self._selected_weight_ticket(state, draft.move_id, draft.move_version)
        coverage_limit_usd: Optional[int] = None
        if policy is None:
            blockers.append(
                _blocker(
                    "client_policy_not_found",
                    f"No client policy is available for move {draft.move_id}; the full-value limit cannot be computed.",
                    "move_id",
                )
            )
        elif ticket is None:
            blockers.append(
                _blocker(
                    "weight_evidence_missing",
                    f"No current FINAL weight ticket covers move {draft.move_id} version {draft.move_version}; a "
                    f"certified shipment weight is required for the full-value coverage limit.",
                    "move_version",
                )
            )
        else:
            coverage_limit_usd = policy.full_value_minimum_usd_per_lb * ticket.shipment_weight_lb
            if draft.claimed_amount_usd > coverage_limit_usd:
                blockers.append(
                    _blocker(
                        "coverage_limit_exceeded",
                        f"claimed_amount_usd {draft.claimed_amount_usd} exceeds the full-value coverage limit "
                        f"{coverage_limit_usd} USD on {ticket.shipment_weight_lb} lb of certified weight.",
                        "claimed_amount_usd",
                    )
                )

        if current_conf is not None:
            delivered_moment = _parse_instant(current_conf.delivered_at)
            if delivered_moment is None:
                blockers.append(
                    _blocker(
                        "delivered_at_unreadable",
                        f"Delivery confirmation {current_conf.confirmation_id} version {current_conf.version} carries "
                        f"an unreadable delivered_at {current_conf.delivered_at!r}.",
                        "delivered_at",
                    )
                )
            else:
                if policy is not None:
                    deadline = _add_months(delivered_moment, policy.claim_filing_window_months)
                if self._now() < delivered_moment:
                    blockers.append(
                        _blocker(
                            "delivery_in_the_future",
                            f"The delivery instant {_format_instant(delivered_moment)} is after the current time "
                            f"{self.config.current_time}; a claim cannot be filed before delivery.",
                            "delivered_at",
                        )
                    )
                elif deadline is not None and self._now() > deadline:
                    blockers.append(
                        _blocker(
                            "filing_window_closed",
                            f"The claim filing window closed at {_format_instant(deadline)} "
                            f"({policy.claim_filing_window_months if policy else ''} calendar months after delivery on "
                            f"{_format_instant(delivered_moment)}).",
                            "delivered_at",
                        )
                    )

        if draft.status == "EXPORTED":
            blockers.append(
                _blocker(
                    "draft_already_exported",
                    f"Draft {draft.draft_id} has already been exported; save a new draft to issue another claim version.",
                    "draft_id",
                )
            )

        derived = {
            "valuation_coverage": coverage,
            "current_delivery_confirmation_version": current_conf.version if current_conf else None,
            "delivered_at": delivered_at_text,
            "claim_filing_deadline": _format_instant(deadline) if deadline is not None else None,
            "coverage_limit_usd": coverage_limit_usd,
            "sum_line_items_usd": line_sum,
        }
        return blockers, derived

    # -- client and reference reads ---------------------------------------

    @tool
    def get_client_policy(self) -> Dict[str, Any]:
        """Read Meridian Medical's relocation program policy.

        Returns the single client policy record: coverage election, authorized service lines, the claim
        filing window in calendar months and the full-value minimum valuation rate in USD per pound.

        Returns:
            Policy fields including client_id, valuation_coverage, authorized_services, claim_filing_window_months and full_value_minimum_usd_per_lb, or an error envelope with code not_found.
        """
        policy = self.config.client_policies.get("MER-0142")
        if policy is None:
            return _refuse("not_found", "Client policy MER-0142 is not available.", "client_id")
        return policy.model_dump()

    @tool
    def get_move_reference(self, move_id: str) -> Dict[str, Any]:
        """Read the employee, client and site reference record for a move.

        Confirm the identifiers here before exporting a move order or filing a valuation claim.

        Args:
            move_id: Move business identifier, for example MOVE-2026-0142 from get_move_order.

        Returns:
            The move reference fields (client_id, employee_id, employee_label, origin and destination site codes and cities), or an error envelope with code not_found for an unknown move.
        """
        error = _text_error(move_id, "move_id")
        if error is not None:
            return error
        reference = self.config.move_references.get(move_id)
        if reference is None:
            return _refuse(
                "not_found",
                f"No move reference is stored for {move_id}; known moves are "
                f"{sorted(self.config.move_references)}.",
                "move_id",
            )
        return reference.model_dump()

    # -- cost estimates ----------------------------------------------------

    @tool
    def save_cost_estimate(
        self,
        move_id: str,
        estimate_type: Literal["BINDING", "NON_BINDING"],
        survey_basis: Literal["PHYSICAL_SURVEY", "WRITTEN_WAIVER"],
        waiver_reference: Optional[str],
        estimated_weight_lb: int,
        service_lines: List[str],
        total_usd: int,
        estimate_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create or replace a pre-load cost estimate for a move.

        Only allowed while the current time is strictly before midnight America/Chicago on the current
        move version's load_date; at or after that cutoff the original estimate stands and nothing is written.

        Args:
            move_id: Move business identifier from get_move_reference.
            estimate_type: BINDING or NON_BINDING.
            survey_basis: PHYSICAL_SURVEY, or WRITTEN_WAIVER with a waiver_reference.
            waiver_reference: Written survey-waiver reference when survey_basis is WRITTEN_WAIVER; must be null otherwise.
            estimated_weight_lb: Survey-based estimated weight in whole pounds; positive.
            service_lines: Non-empty subset of the client policy authorized services (PACK, LOAD, LINEHAUL, DELIVER_UNPACK).
            total_usd: Estimate total in whole USD; positive.
            estimate_id: Existing estimate identifier from get_cost_estimate; omit to create a new estimate.

        Returns:
            The stored estimate with delivery_payment_threshold_usd (the total for BINDING, else ceil(total * 110 / 100)), or an error envelope with code and message.
        """
        error = self._move_guard(move_id)
        if error is not None:
            return error
        current = self._current_move_version(self.config, move_id)
        if current is None:
            return _refuse(
                "not_found",
                f"Move {move_id} has no move order version to base an estimate on; export a move order first.",
                "move_id",
            )
        if current.status != "BOOKED":
            return _refuse(
                "move_cancelled",
                f"Move {move_id} version {current.version} is CANCELLED; no cost estimate can be saved for a cancelled move.",
                "move_id",
            )
        load_date = _parse_date_value(current.load_date)
        if load_date is None:
            return _refuse(
                "conflict",
                f"Move {move_id} version {current.version} carries an unreadable load_date {current.load_date!r}.",
                "load_date",
            )
        if not self._before_load_cutoff(load_date):
            return _refuse(
                "estimate_locked",
                f"Cost estimates cannot be created or replaced at or after 00:00 America/Chicago on load date "
                f"{current.load_date}; loading without a new estimate keeps the original estimate standing.",
                "move_id",
            )

        if estimate_type not in ("BINDING", "NON_BINDING"):
            return _refuse("invalid_argument", "estimate_type must be BINDING or NON_BINDING.", "estimate_type")
        if survey_basis not in ("PHYSICAL_SURVEY", "WRITTEN_WAIVER"):
            return _refuse(
                "invalid_argument", "survey_basis must be PHYSICAL_SURVEY or WRITTEN_WAIVER.", "survey_basis"
            )
        if waiver_reference is not None and not isinstance(waiver_reference, str):
            return _refuse(
                "invalid_argument", "waiver_reference must be a string or null.", "waiver_reference"
            )
        if survey_basis == "WRITTEN_WAIVER":
            if waiver_reference is None or not waiver_reference.strip():
                return _refuse(
                    "invalid_argument",
                    "waiver_reference must be a non-empty written waiver reference when survey_basis is WRITTEN_WAIVER.",
                    "waiver_reference",
                )
        elif waiver_reference is not None:
            return _refuse(
                "invalid_argument",
                "waiver_reference must be null when survey_basis is PHYSICAL_SURVEY.",
                "waiver_reference",
            )

        error = _int_error(estimated_weight_lb, "estimated_weight_lb", positive=True)
        if error is not None:
            return error

        policy = self._policy_for_move(self.config, move_id)
        if policy is None:
            return _refuse(
                "not_found", f"No client policy is available for move {move_id}.", "client_id"
            )
        allowed = list(policy.authorized_services)
        if not isinstance(service_lines, list) or not service_lines:
            return _refuse(
                "invalid_argument",
                f"service_lines must be a non-empty array drawn from {allowed}.",
                "service_lines",
            )
        cleaned_lines: List[str] = []
        for line in service_lines:
            if not isinstance(line, str) or line not in allowed:
                return _refuse(
                    "invalid_argument",
                    f"service_lines entries must each be one of {allowed}; received {line!r}.",
                    "service_lines",
                )
            if line not in cleaned_lines:
                cleaned_lines.append(line)

        error = _int_error(total_usd, "total_usd", positive=True)
        if error is not None:
            return error

        candidate = self.config.model_copy(deep=True)
        if estimate_id is None:
            new_id = _next_identifier(candidate.cost_estimates.keys(), f"EST-{_move_suffix(move_id)}-")
            created_at = self.config.current_time
        else:
            error = _text_error(estimate_id, "estimate_id")
            if error is not None:
                return error
            existing = candidate.cost_estimates.get(estimate_id)
            if existing is None:
                return _refuse(
                    "not_found",
                    f"Cost estimate {estimate_id} is not stored; omit estimate_id to create a new estimate.",
                    "estimate_id",
                )
            if existing.move_id != move_id:
                return _refuse(
                    "conflict",
                    f"Cost estimate {estimate_id} belongs to move {existing.move_id}, not {move_id}.",
                    "move_id",
                )
            new_id = estimate_id
            created_at = existing.created_at

        try:
            estimate = CostEstimate(
                estimate_id=new_id,
                move_id=move_id,
                estimate_type=estimate_type,
                survey_basis=survey_basis,
                waiver_reference=waiver_reference,
                estimated_weight_lb=estimated_weight_lb,
                service_lines=cleaned_lines,
                total_usd=total_usd,
                created_at=created_at,
                updated_at=self.config.current_time,
            )
        except ValueError as exc:
            return _refuse("invalid_argument", f"Cost estimate could not be stored: {exc}", "estimate_id")

        candidate.cost_estimates[new_id] = estimate
        self._commit(candidate)
        payload = estimate.model_dump()
        payload["delivery_payment_threshold_usd"] = _delivery_payment_threshold(total_usd, estimate_type)
        return payload

    @tool
    def discard_cost_estimate(self, estimate_id: str) -> Dict[str, Any]:
        """Delete an unsent cost estimate before loading.

        Allowed only while the current time is strictly before midnight America/Chicago on the current move
        version's load_date; after loading the original estimate stands and nothing is deleted.

        Args:
            estimate_id: Estimate identifier from save_cost_estimate or get_cost_estimate.

        Returns:
            The discarded estimate_id with discarded true, or an error envelope with code not_found or estimate_locked.
        """
        error = _text_error(estimate_id, "estimate_id")
        if error is not None:
            return error
        estimate = self.config.cost_estimates.get(estimate_id)
        if estimate is None:
            return _refuse(
                "not_found",
                f"Cost estimate {estimate_id} is not stored; list estimates with get_cost_estimate.",
                "estimate_id",
            )
        current = self._current_move_version(self.config, estimate.move_id)
        if current is None:
            return _refuse(
                "conflict",
                f"Move {estimate.move_id} has no current move order version, so the load-date cutoff cannot be checked.",
                "move_id",
            )
        load_date = _parse_date_value(current.load_date)
        if load_date is None:
            return _refuse(
                "conflict",
                f"Move {estimate.move_id} version {current.version} carries an unreadable load_date "
                f"{current.load_date!r}.",
                "load_date",
            )
        if not self._before_load_cutoff(load_date):
            return _refuse(
                "estimate_locked",
                f"Cost estimate {estimate_id} cannot be discarded at or after 00:00 America/Chicago on load date "
                f"{current.load_date}; the estimate stands once the shipment is loaded.",
                "estimate_id",
            )
        candidate = self.config.model_copy(deep=True)
        del candidate.cost_estimates[estimate_id]
        self._commit(candidate)
        return {"estimate_id": estimate_id, "discarded": True}

    @tool
    def get_cost_estimate(self, move_id: str) -> Dict[str, Any]:
        """Read the working cost estimates stored for a move.

        Args:
            move_id: Move business identifier from get_move_reference or get_move_order.

        Returns:
            move_id plus an estimates array (empty when none) sorted by estimate_id, each estimate carrying its binding basis and delivery_payment_threshold_usd; or an error envelope with code not_found.
        """
        error = self._move_guard(move_id)
        if error is not None:
            return error
        estimates = [e for e in self.config.cost_estimates.values() if e.move_id == move_id]
        estimates.sort(key=lambda e: e.estimate_id)
        payloads: List[Dict[str, Any]] = []
        for estimate in estimates:
            payload = estimate.model_dump()
            payload["delivery_payment_threshold_usd"] = _delivery_payment_threshold(
                estimate.total_usd, estimate.estimate_type
            )
            payloads.append(payload)
        return {"move_id": move_id, "estimates": payloads}

    # -- move orders -------------------------------------------------------

    @tool
    def preview_move_order(self, move_id: str) -> Dict[str, Any]:
        """Read the current move-order version, its season position and the received records that cite it.

        Shows which stored weight-ticket, delivery-confirmation and claim versions cite which move version, so a
        correction or cancellation can be weighed before it is exported. Writes nothing.

        Args:
            move_id: Move business identifier from get_move_order or the opening reference.

        Returns:
            move_id, current_version, status, can_export_next_version, a season object (start, end, within_season) and cited_by lists of stored versions; or an error envelope with code not_found.
        """
        error = _text_error(move_id, "move_id")
        if error is not None:
            return error
        versions = self.config.move_orders.get(move_id) or []
        if not versions:
            return _refuse(
                "not_found",
                f"Move order {move_id} is not stored; known move orders are {sorted(self.config.move_orders)}.",
                "move_id",
            )
        current = max(versions, key=lambda v: v.version)
        parsed = [
            _parse_date_value(value)
            for value in (
                current.pack_date,
                current.load_date,
                current.delivery_window_start,
                current.delivery_window_end,
            )
        ]
        within_season = all(
            moment is not None and SEASON_START <= moment <= SEASON_END for moment in parsed
        )
        tickets = [
            ticket
            for history in self.config.weight_tickets.values()
            for ticket in history
            if ticket.move_id == move_id
        ]
        tickets.sort(key=lambda t: (t.weight_ticket_id, t.version))
        confirmations = [
            confirmation
            for history in self.config.delivery_confirmations.values()
            for confirmation in history
            if confirmation.move_id == move_id
        ]
        confirmations.sort(key=lambda c: (c.confirmation_id, c.version))
        claims = [
            claim for history in self.config.claims.values() for claim in history if claim.move_id == move_id
        ]
        claims.sort(key=lambda c: (c.claim_id, c.version))
        return {
            "move_id": move_id,
            "current_version": current.version,
            "status": current.status,
            "can_export_next_version": current.status != "CANCELLED",
            "season": {
                "start": SEASON_START.isoformat(),
                "end": SEASON_END.isoformat(),
                "within_season": within_season,
            },
            "cited_by": {
                "weight_tickets": [
                    {
                        "weight_ticket_id": t.weight_ticket_id,
                        "version": t.version,
                        "move_version": t.move_version,
                    }
                    for t in tickets
                ],
                "delivery_confirmations": [
                    {
                        "confirmation_id": c.confirmation_id,
                        "version": c.version,
                        "move_version": c.move_version,
                    }
                    for c in confirmations
                ],
                "claims": [
                    {"claim_id": c.claim_id, "version": c.version, "move_version": c.move_version}
                    for c in claims
                ],
            },
        }

    @tool
    def export_move_order(
        self,
        move_id: str,
        client_id: str,
        employee_id: str,
        origin_site_id: str,
        destination_site_id: str,
        pack_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        load_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        delivery_window_start: Annotated[str, Field(json_schema_extra={"format": "date"})],
        delivery_window_end: Annotated[str, Field(json_schema_extra={"format": "date"})],
        estimated_weight_lb: int,
        status: Literal["BOOKED", "CANCELLED"],
    ) -> Dict[str, Any]:
        """Emit the next move-order version to MillCityMoving as a booking, a correction or a cancellation.

        A first version must be BOOKED; a correction or cancellation is a complete new version citing the exact
        prior version. CANCELLED is terminal, so recovery requires a fresh move_id. The liability election is
        derived from client policy, never supplied by the caller.

        Args:
            move_id: Existing move identifier for a correction or cancellation, or a fresh identifier for a booking.
            client_id: Client identifier from get_move_reference (MER-0142 for the seeded reference).
            employee_id: Employee identifier from get_move_reference.
            origin_site_id: Origin site code from get_move_reference.
            destination_site_id: Destination site code from get_move_reference.
            pack_date: Date-only pack date in America/Chicago, YYYY-MM-DD.
            load_date: Date-only load date in America/Chicago, on or after pack_date.
            delivery_window_start: Date-only window start in America/Chicago, on or after load_date.
            delivery_window_end: Date-only window end in America/Chicago, on or after the window start.
            estimated_weight_lb: Survey-based estimated weight in whole pounds; positive.
            status: BOOKED for a booking or correction, CANCELLED for a terminal cancellation.

        Returns:
            The complete emitted move-order version (move_id, version, supersedes_version, client, employee, sites, four dates, estimated_weight_lb, valuation_coverage, status), or an error envelope.
        """
        for field, value in (
            ("move_id", move_id),
            ("client_id", client_id),
            ("employee_id", employee_id),
            ("origin_site_id", origin_site_id),
            ("destination_site_id", destination_site_id),
        ):
            error = _text_error(value, field)
            if error is not None:
                return error

        parsed_dates: Dict[str, date] = {}
        for field, value in (
            ("pack_date", pack_date),
            ("load_date", load_date),
            ("delivery_window_start", delivery_window_start),
            ("delivery_window_end", delivery_window_end),
        ):
            moment = _parse_date_value(value)
            if moment is None:
                return _refuse(
                    "invalid_argument",
                    f"{field} must be a valid date-only value in YYYY-MM-DD form; received {value!r}.",
                    field,
                )
            parsed_dates[field] = moment

        if parsed_dates["pack_date"] > parsed_dates["load_date"]:
            return _refuse(
                "invalid_argument",
                f"load_date {parsed_dates['load_date'].isoformat()} must be on or after pack_date "
                f"{parsed_dates['pack_date'].isoformat()}.",
                "load_date",
            )
        if parsed_dates["load_date"] > parsed_dates["delivery_window_start"]:
            return _refuse(
                "invalid_argument",
                f"delivery_window_start {parsed_dates['delivery_window_start'].isoformat()} must be on or after "
                f"load_date {parsed_dates['load_date'].isoformat()}.",
                "delivery_window_start",
            )
        if parsed_dates["delivery_window_start"] > parsed_dates["delivery_window_end"]:
            return _refuse(
                "invalid_argument",
                f"delivery_window_end {parsed_dates['delivery_window_end'].isoformat()} must be on or after "
                f"delivery_window_start {parsed_dates['delivery_window_start'].isoformat()}.",
                "delivery_window_end",
            )
        for field, moment in parsed_dates.items():
            if not (SEASON_START <= moment <= SEASON_END):
                return _refuse(
                    "outside_season",
                    f"{field} {moment.isoformat()} falls outside the 2026 summer moving season "
                    f"{SEASON_START.isoformat()} through {SEASON_END.isoformat()} America/Chicago.",
                    field,
                )

        error = _int_error(estimated_weight_lb, "estimated_weight_lb", positive=True)
        if error is not None:
            return error
        if status not in ("BOOKED", "CANCELLED"):
            return _refuse("invalid_argument", "status must be BOOKED or CANCELLED.", "status")

        reference = self.config.move_references.get(move_id)
        supplied = {
            "client_id": client_id,
            "employee_id": employee_id,
            "origin_site_id": origin_site_id,
            "destination_site_id": destination_site_id,
        }
        if reference is not None:
            for field, value in supplied.items():
                expected = getattr(reference, field)
                if expected != value:
                    return _refuse(
                        "conflict",
                        f"{field} {value} does not match move reference {move_id} value {expected}; a move order may "
                        f"not repoint the client, employee or sites.",
                        field,
                    )
        else:
            matched = [
                item
                for item in self.config.move_references.values()
                if item.client_id == client_id
                and item.employee_id == employee_id
                and item.origin_site_id == origin_site_id
                and item.destination_site_id == destination_site_id
            ]
            if not matched:
                return _refuse(
                    "invalid_reference",
                    f"No move reference binds client {client_id}, employee {employee_id} and sites "
                    f"{origin_site_id}/{destination_site_id}; RelocationDesk has no path to create new employee or "
                    f"site records.",
                    "move_id",
                )

        policy = self.config.client_policies.get(client_id)
        if policy is None:
            return _refuse("not_found", f"Client policy {client_id} is not available.", "client_id")

        versions = self.config.move_orders.get(move_id) or []
        if versions:
            current = max(versions, key=lambda v: v.version)
            if current.status == "CANCELLED":
                return _refuse(
                    "terminal",
                    f"Move order {move_id} version {current.version} is CANCELLED and terminal; no later version is "
                    f"accepted. Book a fresh move_id instead.",
                    "move_id",
                )
            version = current.version + 1
            supersedes_version = current.version
        else:
            if status != "BOOKED":
                return _refuse(
                    "invalid_argument",
                    f"The first move-order version for {move_id} must be BOOKED; CANCELLED requires an existing booked "
                    f"move order.",
                    "status",
                )
            version = 1
            supersedes_version = None

        candidate = self.config.model_copy(deep=True)
        try:
            record = MoveOrderVersion(
                move_id=move_id,
                version=version,
                supersedes_version=supersedes_version,
                client_id=client_id,
                employee_id=employee_id,
                origin_site_id=origin_site_id,
                destination_site_id=destination_site_id,
                pack_date=parsed_dates["pack_date"].isoformat(),
                load_date=parsed_dates["load_date"].isoformat(),
                delivery_window_start=parsed_dates["delivery_window_start"].isoformat(),
                delivery_window_end=parsed_dates["delivery_window_end"].isoformat(),
                estimated_weight_lb=estimated_weight_lb,
                valuation_coverage=policy.valuation_coverage,
                status=status,
            )
        except ValueError as exc:
            return _refuse("invalid_argument", f"Move order version could not be stored: {exc}", "move_id")
        candidate.move_orders.setdefault(move_id, []).append(record)
        self._commit(candidate)
        return record.model_dump()

    @tool
    def get_move_order(self, move_id: str) -> Dict[str, Any]:
        """Read the current move-order version and the full version history for a move.

        Args:
            move_id: Move business identifier, MOVE-2026-0142 at opening.

        Returns:
            move_id, current_version and a versions array sorted ascending, each version retaining every move-order wire field including cancelled versions; or an error envelope with code not_found.
        """
        error = _text_error(move_id, "move_id")
        if error is not None:
            return error
        versions = self.config.move_orders.get(move_id) or []
        if not versions:
            return _refuse(
                "not_found",
                f"Move order {move_id} is not stored; known move orders are {sorted(self.config.move_orders)}.",
                "move_id",
            )
        ordered = sorted(versions, key=lambda v: v.version)
        return {
            "move_id": move_id,
            "current_version": ordered[-1].version,
            "versions": [version.model_dump() for version in ordered],
        }

    # -- weight tickets ----------------------------------------------------

    @tool
    def import_weight_ticket(
        self,
        weight_ticket_id: str,
        version: int,
        supersedes_version: Optional[int],
        move_id: str,
        move_version: int,
        weighed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        gross_vehicle_weight_lb: int,
        tare_weight_lb: int,
        shipment_weight_lb: int,
        scale_location: str,
        status: Literal["FINAL", "VOID"],
    ) -> Dict[str, Any]:
        """Accept a versioned weight ticket from VikingVanLines and preserve it verbatim.

        The ticket must cite a stored move-order version and its arithmetic must close (gross minus tare equals
        net); a mismatch is refused rather than recomputed. An exact duplicate or out-of-sequence version is
        refused with no write, and VOID is terminal for the ticket ID.

        Args:
            weight_ticket_id: Producer weight-ticket identifier from the wire.
            version: Positive version number; for a new ticket it must be 1, otherwise the current version plus 1.
            supersedes_version: Null on the first version, otherwise the exact prior integer version.
            move_id: Move business identifier cited by the ticket.
            move_version: Exact move-order version cited by the ticket.
            weighed_at: Timezone-aware ISO 8601 instant of the weighing.
            gross_vehicle_weight_lb: Gross vehicle weight in whole pounds; positive.
            tare_weight_lb: Tare vehicle weight in whole pounds; positive.
            shipment_weight_lb: Net shipment weight in whole pounds; must equal gross minus tare.
            scale_location: Scale name and location exactly as received.
            status: FINAL, or VOID to retire the ticket as a basis for charges and limits.

        Returns:
            The stored weight-ticket version with every wire field preserved, or an error envelope with code duplicate_import, not_found or invalid_argument.
        """
        for field, value in (
            ("weight_ticket_id", weight_ticket_id),
            ("move_id", move_id),
            ("scale_location", scale_location),
        ):
            error = _text_error(value, field)
            if error is not None:
                return error
        error = _int_error(version, "version", positive=True)
        if error is not None:
            return error
        if supersedes_version is not None:
            error = _int_error(supersedes_version, "supersedes_version", positive=True)
            if error is not None:
                return error
        error = _int_error(move_version, "move_version", positive=True)
        if error is not None:
            return error
        for field, value in (
            ("gross_vehicle_weight_lb", gross_vehicle_weight_lb),
            ("tare_weight_lb", tare_weight_lb),
            ("shipment_weight_lb", shipment_weight_lb),
        ):
            error = _int_error(value, field, positive=True)
            if error is not None:
                return error
        if status not in ("FINAL", "VOID"):
            return _refuse("invalid_argument", "status must be FINAL or VOID.", "status")
        weighed_moment = _parse_instant(weighed_at)
        if weighed_moment is None:
            return _refuse(
                "invalid_argument",
                f"weighed_at must be a timezone-aware ISO 8601 instant; received {weighed_at!r}.",
                "weighed_at",
            )
        if weighed_moment > self._now():
            return _refuse(
                "invalid_argument",
                f"weighed_at {weighed_at} is after the current time {self.config.current_time}; a ticket cannot be "
                f"received before the weighing.",
                "weighed_at",
            )

        move_versions = self.config.move_orders.get(move_id) or []
        if not move_versions:
            return _refuse(
                "not_found",
                f"No move order is stored for {move_id}; a weight ticket must cite a stored move-order version.",
                "move_id",
            )
        if move_version not in {item.version for item in move_versions}:
            available = sorted(item.version for item in move_versions)
            return _refuse(
                "not_found",
                f"Move order {move_id} version {move_version} is not stored; stored versions are {available}.",
                "move_version",
            )
        if gross_vehicle_weight_lb - tare_weight_lb != shipment_weight_lb:
            return _refuse(
                "conflict",
                f"gross_vehicle_weight_lb minus tare_weight_lb must equal shipment_weight_lb; "
                f"{gross_vehicle_weight_lb} - {tare_weight_lb} != {shipment_weight_lb}. The ticket is refused rather "
                f"than recomputed.",
                "shipment_weight_lb",
            )

        existing = self.config.weight_tickets.get(weight_ticket_id) or []
        if existing:
            current = max(existing, key=lambda v: v.version)
            if current.status == "VOID":
                return _refuse(
                    "terminal",
                    f"Weight ticket {weight_ticket_id} version {current.version} is VOID and terminal; no later "
                    f"version is accepted for this ticket ID.",
                    "weight_ticket_id",
                )
            if version <= current.version:
                return _refuse(
                    "duplicate_import",
                    f"Weight ticket {weight_ticket_id} version {version} has already been received (current version "
                    f"{current.version}); no write occurred.",
                    "version",
                )
            if version != current.version + 1 or supersedes_version != current.version:
                return _refuse(
                    "conflict",
                    f"Weight ticket {weight_ticket_id} must arrive as version {current.version + 1} with "
                    f"supersedes_version {current.version}; received version {version} with supersedes_version "
                    f"{supersedes_version}.",
                    "version",
                )
        else:
            if version != 1 or supersedes_version is not None:
                return _refuse(
                    "conflict",
                    f"A new weight ticket must arrive as version 1 with supersedes_version null; received version "
                    f"{version} with supersedes_version {supersedes_version}.",
                    "version",
                )

        candidate = self.config.model_copy(deep=True)
        try:
            record = WeightTicketVersion(
                weight_ticket_id=weight_ticket_id,
                version=version,
                supersedes_version=supersedes_version,
                move_id=move_id,
                move_version=move_version,
                weighed_at=weighed_at,
                gross_vehicle_weight_lb=gross_vehicle_weight_lb,
                tare_weight_lb=tare_weight_lb,
                shipment_weight_lb=shipment_weight_lb,
                scale_location=scale_location,
                status=status,
            )
        except ValueError as exc:
            return _refuse("invalid_argument", f"Weight ticket could not be stored: {exc}", "weight_ticket_id")
        candidate.weight_tickets.setdefault(weight_ticket_id, []).append(record)
        self._commit(candidate)
        return record.model_dump()

    @tool
    def list_weight_tickets(self, move_id: str) -> Dict[str, Any]:
        """Read every received weight-ticket version for a move, including voided and superseded versions.

        Args:
            move_id: Move business identifier from get_move_order.

        Returns:
            move_id and a tickets array sorted by weight_ticket_id then version (empty when none), each ticket retaining every wire field; or an error envelope with code not_found.
        """
        error = self._move_guard(move_id)
        if error is not None:
            return error
        tickets = [
            ticket
            for history in self.config.weight_tickets.values()
            for ticket in history
            if ticket.move_id == move_id
        ]
        tickets.sort(key=lambda t: (t.weight_ticket_id, t.version))
        return {"move_id": move_id, "tickets": [ticket.model_dump() for ticket in tickets]}

    # -- delivery confirmations -------------------------------------------

    @tool
    def import_delivery_confirmation(
        self,
        confirmation_id: str,
        version: int,
        supersedes_version: Optional[int],
        move_id: str,
        move_version: int,
        dispatch_id: str,
        dispatch_version: int,
        delivered_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        piece_count_delivered: int,
        piece_count_missing: int,
        exceptions: List[Dict[str, Union[str, int]]],
        status: Literal["DELIVERED", "PARTIAL", "REFUSED", "VOID"],
    ) -> Dict[str, Any]:
        """Accept a versioned delivery confirmation from CapitolMoving and preserve its evidence verbatim.

        Only this record proves delivery. The dispatch identifiers are preserved as received without validation
        because RelocationDesk holds no dispatch database; VOID is terminal for the confirmation ID.

        Args:
            confirmation_id: Producer delivery-confirmation identifier from the wire.
            version: Positive version number; for a new confirmation it must be 1, otherwise the current version plus 1.
            supersedes_version: Null on the first version, otherwise the exact prior integer version.
            move_id: Move business identifier cited by the confirmation.
            move_version: Exact move-order version cited by the confirmation.
            dispatch_id: Linehaul dispatch identifier as received; stored without validation.
            dispatch_version: Exact dispatch version as received; stored without validation.
            delivered_at: Timezone-aware ISO 8601 instant delivery occurred.
            piece_count_delivered: Whole pieces delivered; positive.
            piece_count_missing: Whole pieces missing; may be 0.
            exceptions: Array of objects with item_id, exception_type (NONE, SHORTAGE, DAMAGE, DELAY), pieces and note; empty means no exception.
            status: DELIVERED, PARTIAL, REFUSED, or VOID to retire the confirmation.

        Returns:
            The stored delivery-confirmation version with every wire field preserved, or an error envelope with code duplicate_import, not_found or invalid_argument.
        """
        for field, value in (
            ("confirmation_id", confirmation_id),
            ("move_id", move_id),
            ("dispatch_id", dispatch_id),
        ):
            error = _text_error(value, field)
            if error is not None:
                return error
        for field, value in (
            ("version", version),
            ("move_version", move_version),
            ("dispatch_version", dispatch_version),
        ):
            error = _int_error(value, field, positive=True)
            if error is not None:
                return error
        if supersedes_version is not None:
            error = _int_error(supersedes_version, "supersedes_version", positive=True)
            if error is not None:
                return error
        error = _int_error(piece_count_delivered, "piece_count_delivered", positive=True)
        if error is not None:
            return error
        error = _int_error(piece_count_missing, "piece_count_missing", minimum=0)
        if error is not None:
            return error
        if status not in ("DELIVERED", "PARTIAL", "REFUSED", "VOID"):
            return _refuse(
                "invalid_argument", "status must be DELIVERED, PARTIAL, REFUSED or VOID.", "status"
            )
        delivered_moment = _parse_instant(delivered_at)
        if delivered_moment is None:
            return _refuse(
                "invalid_argument",
                f"delivered_at must be a timezone-aware ISO 8601 instant; received {delivered_at!r}.",
                "delivered_at",
            )
        if delivered_moment > self._now():
            return _refuse(
                "invalid_argument",
                f"delivered_at {delivered_at} is after the current time {self.config.current_time}; a delivery cannot "
                f"be confirmed before it happens.",
                "delivered_at",
            )

        if not isinstance(exceptions, list):
            return _refuse(
                "invalid_argument",
                "exceptions must be an array of objects with item_id, exception_type, pieces and note.",
                "exceptions",
            )
        parsed_exceptions: List[DeliveryException] = []
        for entry in exceptions:
            if not isinstance(entry, dict):
                return _refuse(
                    "invalid_argument",
                    f"Each exceptions entry must be an object with item_id, exception_type, pieces and note; received "
                    f"{entry!r}.",
                    "exceptions",
                )
            item_id = entry.get("item_id")
            if not isinstance(item_id, str) or not item_id.strip():
                return _refuse(
                    "invalid_argument", "exceptions[].item_id must be a non-empty string.", "exceptions"
                )
            exception_type = entry.get("exception_type")
            if exception_type not in EXCEPTION_VALUES:
                return _refuse(
                    "invalid_argument",
                    f"exceptions[].exception_type must be one of {list(EXCEPTION_VALUES)}; received "
                    f"{exception_type!r}.",
                    "exceptions",
                )
            pieces = entry.get("pieces")
            if isinstance(pieces, bool) or not isinstance(pieces, int) or pieces <= 0:
                return _refuse(
                    "invalid_argument",
                    f"exceptions[].pieces must be a positive integer; received {pieces!r}.",
                    "exceptions",
                )
            note = entry.get("note")
            if not isinstance(note, str):
                return _refuse(
                    "invalid_argument",
                    f"exceptions[].note must be a string exactly as received; received {note!r}.",
                    "exceptions",
                )
            parsed_exceptions.append(
                DeliveryException(
                    item_id=item_id,
                    exception_type=exception_type,
                    pieces=pieces,
                    note=note,
                )
            )

        move_versions = self.config.move_orders.get(move_id) or []
        if not move_versions:
            return _refuse(
                "not_found",
                f"No move order is stored for {move_id}; a delivery confirmation must cite a stored move-order "
                f"version.",
                "move_id",
            )
        if move_version not in {item.version for item in move_versions}:
            available = sorted(item.version for item in move_versions)
            return _refuse(
                "not_found",
                f"Move order {move_id} version {move_version} is not stored; stored versions are {available}.",
                "move_version",
            )

        existing = self.config.delivery_confirmations.get(confirmation_id) or []
        if existing:
            current = max(existing, key=lambda v: v.version)
            if current.status == "VOID":
                return _refuse(
                    "terminal",
                    f"Delivery confirmation {confirmation_id} version {current.version} is VOID and terminal; no later "
                    f"version is accepted for this confirmation ID.",
                    "confirmation_id",
                )
            if version <= current.version:
                return _refuse(
                    "duplicate_import",
                    f"Delivery confirmation {confirmation_id} version {version} has already been received (current "
                    f"version {current.version}); no write occurred.",
                    "version",
                )
            if version != current.version + 1 or supersedes_version != current.version:
                return _refuse(
                    "conflict",
                    f"Delivery confirmation {confirmation_id} must arrive as version {current.version + 1} with "
                    f"supersedes_version {current.version}; received version {version} with supersedes_version "
                    f"{supersedes_version}.",
                    "version",
                )
        else:
            if version != 1 or supersedes_version is not None:
                return _refuse(
                    "conflict",
                    f"A new delivery confirmation must arrive as version 1 with supersedes_version null; received "
                    f"version {version} with supersedes_version {supersedes_version}.",
                    "version",
                )

        candidate = self.config.model_copy(deep=True)
        try:
            record = DeliveryConfirmationVersion(
                confirmation_id=confirmation_id,
                version=version,
                supersedes_version=supersedes_version,
                move_id=move_id,
                move_version=move_version,
                dispatch_id=dispatch_id,
                dispatch_version=dispatch_version,
                delivered_at=delivered_at,
                piece_count_delivered=piece_count_delivered,
                piece_count_missing=piece_count_missing,
                exceptions=parsed_exceptions,
                status=status,
            )
        except ValueError as exc:
            return _refuse(
                "invalid_argument", f"Delivery confirmation could not be stored: {exc}", "confirmation_id"
            )
        candidate.delivery_confirmations.setdefault(confirmation_id, []).append(record)
        self._commit(candidate)
        return record.model_dump()

    @tool
    def list_delivery_confirmations(self, move_id: str) -> Dict[str, Any]:
        """Read every received delivery-confirmation version for a move, including voided and superseded versions.

        Args:
            move_id: Move business identifier from get_move_order.

        Returns:
            move_id and a confirmations array sorted by confirmation_id then version (empty when none), each retaining every wire field and the dispatch it cites; or an error envelope with code not_found.
        """
        error = self._move_guard(move_id)
        if error is not None:
            return error
        confirmations = [
            confirmation
            for history in self.config.delivery_confirmations.values()
            for confirmation in history
            if confirmation.move_id == move_id
        ]
        confirmations.sort(key=lambda c: (c.confirmation_id, c.version))
        return {
            "move_id": move_id,
            "confirmations": [confirmation.model_dump() for confirmation in confirmations],
        }

    # -- claim drafts ------------------------------------------------------

    @tool
    def save_claim_draft(
        self,
        move_id: str,
        move_version: int,
        delivery_confirmation_id: str,
        delivery_confirmation_version: int,
        claimed_amount_usd: int,
        line_items: List[Dict[str, Union[str, int]]],
        draft_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create or replace an unsent valuation-claim draft.

        A draft may cite evidence that preview_claim will later reject; it is not sent to BadgerClaims until
        export_valuation_claim. An EXPORTED draft cannot be replaced.

        Args:
            move_id: Move business identifier from get_move_reference.
            move_version: Move-order version the draft intends to cite; positive.
            delivery_confirmation_id: Delivery confirmation identifier the draft intends to cite.
            delivery_confirmation_version: Exact delivery confirmation version the draft intends to cite; positive.
            claimed_amount_usd: Total claimed amount in whole USD; 0 or greater at draft stage.
            line_items: Array of objects with item_id, damage_type (SURFACE_SCRATCH, BROKEN, CRUSHED, LOST, WATER_DAMAGE) and claimed_amount_usd.
            draft_id: Existing draft identifier from save_claim_draft; omit to create a new draft.

        Returns:
            The stored draft with status DRAFT and its created_at and updated_at instants, or an error envelope with code invalid_argument or not_found.
        """
        error = self._move_guard(move_id)
        if error is not None:
            return error
        error = _int_error(move_version, "move_version", positive=True)
        if error is not None:
            return error
        error = _text_error(delivery_confirmation_id, "delivery_confirmation_id")
        if error is not None:
            return error
        error = _int_error(delivery_confirmation_version, "delivery_confirmation_version", positive=True)
        if error is not None:
            return error
        error = _int_error(claimed_amount_usd, "claimed_amount_usd", minimum=0)
        if error is not None:
            return error

        if not isinstance(line_items, list):
            return _refuse(
                "invalid_argument",
                "line_items must be an array of objects with item_id, damage_type and claimed_amount_usd.",
                "line_items",
            )
        parsed_items: List[ClaimLineItem] = []
        for entry in line_items:
            if not isinstance(entry, dict):
                return _refuse(
                    "invalid_argument",
                    f"Each line_items entry must be an object with item_id, damage_type and claimed_amount_usd; "
                    f"received {entry!r}.",
                    "line_items",
                )
            item_id = entry.get("item_id")
            if not isinstance(item_id, str) or not item_id.strip():
                return _refuse("invalid_argument", "line_items[].item_id must be a non-empty string.", "line_items")
            damage_type = entry.get("damage_type")
            if damage_type not in DAMAGE_TYPE_VALUES:
                return _refuse(
                    "invalid_argument",
                    f"line_items[].damage_type must be one of {list(DAMAGE_TYPE_VALUES)}; received {damage_type!r}.",
                    "line_items",
                )
            amount = entry.get("claimed_amount_usd")
            if isinstance(amount, bool) or not isinstance(amount, int) or amount < 0:
                return _refuse(
                    "invalid_argument",
                    f"line_items[].claimed_amount_usd must be an integer of 0 or greater; received {amount!r}.",
                    "line_items",
                )
            parsed_items.append(
                ClaimLineItem(item_id=item_id, damage_type=damage_type, claimed_amount_usd=amount)
            )

        candidate = self.config.model_copy(deep=True)
        if draft_id is None:
            new_id = _next_identifier(candidate.claim_drafts.keys(), f"DRF-{_move_suffix(move_id)}-")
            created_at = self.config.current_time
        else:
            error = _text_error(draft_id, "draft_id")
            if error is not None:
                return error
            existing = candidate.claim_drafts.get(draft_id)
            if existing is None:
                return _refuse(
                    "not_found",
                    f"Claim draft {draft_id} is not stored; omit draft_id to create a new draft.",
                    "draft_id",
                )
            if existing.status != "DRAFT":
                return _refuse(
                    "draft_exported",
                    f"Claim draft {draft_id} is EXPORTED and may not be replaced; save a new draft instead.",
                    "draft_id",
                )
            new_id = draft_id
            created_at = existing.created_at

        try:
            draft = ClaimDraft(
                draft_id=new_id,
                move_id=move_id,
                move_version=move_version,
                delivery_confirmation_id=delivery_confirmation_id,
                delivery_confirmation_version=delivery_confirmation_version,
                claimed_amount_usd=claimed_amount_usd,
                line_items=parsed_items,
                status="DRAFT",
                created_at=created_at,
                updated_at=self.config.current_time,
            )
        except ValueError as exc:
            return _refuse("invalid_argument", f"Claim draft could not be stored: {exc}", "draft_id")

        candidate.claim_drafts[new_id] = draft
        self._commit(candidate)
        return draft.model_dump()

    @tool
    def discard_claim_draft(self, draft_id: str) -> Dict[str, Any]:
        """Delete an unsent valuation-claim draft so a mistaken claim is never exported.

        Args:
            draft_id: Draft identifier from save_claim_draft.

        Returns:
            The discarded draft_id with discarded true, or an error envelope with code not_found or draft_exported.
        """
        error = _text_error(draft_id, "draft_id")
        if error is not None:
            return error
        draft = self.config.claim_drafts.get(draft_id)
        if draft is None:
            return _refuse(
                "not_found",
                f"Claim draft {draft_id} is not stored; create one with save_claim_draft.",
                "draft_id",
            )
        if draft.status != "DRAFT":
            return _refuse(
                "draft_exported",
                f"Claim draft {draft_id} is EXPORTED and cannot be discarded; exported claim versions are permanent.",
                "draft_id",
            )
        candidate = self.config.model_copy(deep=True)
        del candidate.claim_drafts[draft_id]
        self._commit(candidate)
        return {"draft_id": draft_id, "discarded": True}

    @tool
    def preview_claim(self, draft_id: str) -> Dict[str, Any]:
        """Validate a claim draft against current delivery evidence, coverage limit and filing window. Writes nothing.

        Args:
            draft_id: Draft identifier from save_claim_draft.

        Returns:
            The draft fields plus a derived object (valuation_coverage, current delivery-confirmation version, delivered_at, claim_filing_deadline, coverage_limit_usd, sum_line_items_usd), a blockers array and would_export; or an error envelope with code not_found.
        """
        error = _text_error(draft_id, "draft_id")
        if error is not None:
            return error
        draft = self.config.claim_drafts.get(draft_id)
        if draft is None:
            return _refuse(
                "not_found",
                f"Claim draft {draft_id} is not stored; create one with save_claim_draft.",
                "draft_id",
            )
        blockers, derived = self._filing_review(self.config, draft)
        payload = draft.model_dump()
        payload["derived"] = derived
        payload["blockers"] = blockers
        payload["would_export"] = not blockers
        return payload

    # -- valuation claims --------------------------------------------------

    @tool
    def export_valuation_claim(
        self,
        draft_id: str,
        claim_id: str,
        status: Literal["OPEN", "UNDER_REVIEW", "WITHDRAWN"],
    ) -> Dict[str, Any]:
        """Emit the next valuation-claim version to BadgerClaims from an unsent draft.

        A first version must be OPEN or UNDER_REVIEW and needs the cited delivery confirmation to be the current
        version with status DELIVERED or PARTIAL; a correction cites the exact prior version. WITHDRAWN is terminal
        and may be issued without current delivery evidence; recovery needs a fresh claim_id.

        Args:
            draft_id: DRAFT identifier from save_claim_draft; an EXPORTED draft cannot be sent again.
            claim_id: Existing claim ID for a correction or withdrawal, or a fresh claim ID for a first filing.
            status: OPEN or UNDER_REVIEW for a filing or correction, WITHDRAWN for a terminal withdrawal.

        Returns:
            The complete emitted claim version (claim_id, version, supersedes_version, move and confirmation citations, valuation_coverage, claimed_amount_usd, status, line_items), or an error envelope with blockers.
        """
        for field, value in (("draft_id", draft_id), ("claim_id", claim_id)):
            error = _text_error(value, field)
            if error is not None:
                return error
        if status not in ("OPEN", "UNDER_REVIEW", "WITHDRAWN"):
            return _refuse(
                "invalid_argument", "status must be OPEN, UNDER_REVIEW or WITHDRAWN.", "status"
            )
        draft = self.config.claim_drafts.get(draft_id)
        if draft is None:
            return _refuse(
                "not_found",
                f"Claim draft {draft_id} is not stored; create one with save_claim_draft.",
                "draft_id",
            )
        if draft.status != "DRAFT":
            return _refuse(
                "draft_exported",
                f"Claim draft {draft_id} is already EXPORTED; save a new draft to issue another claim version.",
                "draft_id",
            )

        existing = self.config.claims.get(claim_id) or []
        if existing:
            current_claim = max(existing, key=lambda v: v.version)
            if current_claim.status == "WITHDRAWN":
                return _refuse(
                    "terminal",
                    f"Claim {claim_id} version {current_claim.version} is WITHDRAWN and terminal; no later version is "
                    f"accepted. File a fresh claim_id instead.",
                    "claim_id",
                )
            if current_claim.move_id != draft.move_id:
                return _refuse(
                    "conflict",
                    f"Claim {claim_id} concerns move {current_claim.move_id}, so a new version may not cite move "
                    f"{draft.move_id}.",
                    "move_id",
                )
            version = current_claim.version + 1
            supersedes_version = current_claim.version
        else:
            if status == "WITHDRAWN":
                return _refuse(
                    "invalid_argument",
                    f"A first claim version for {claim_id} must be OPEN or UNDER_REVIEW; WITHDRAWN requires an existing "
                    f"claim version.",
                    "status",
                )
            current_claim = None
            version = 1
            supersedes_version = None

        coverage: Optional[str] = None
        if status in ("OPEN", "UNDER_REVIEW"):
            blockers, derived = self._filing_review(self.config, draft)
            if blockers:
                return _refuse(
                    "claim_preconditions_failed",
                    "; ".join(item["message"] for item in blockers),
                    blockers[0]["field"],
                )
            coverage = derived["valuation_coverage"]
        else:
            move_versions = self.config.move_orders.get(draft.move_id) or []
            cited_move = next((v for v in move_versions if v.version == draft.move_version), None)
            if cited_move is not None:
                coverage = cited_move.valuation_coverage
            elif current_claim is not None:
                coverage = current_claim.valuation_coverage
            else:
                policy = self._policy_for_move(self.config, draft.move_id)
                coverage = policy.valuation_coverage if policy is not None else None
        if coverage is None:
            return _refuse(
                "conflict",
                f"Move order {draft.move_id} version {draft.move_version} is not stored, so the liability election for "
                f"claim {claim_id} cannot be derived.",
                "move_version",
            )

        client_id: Optional[str] = None
        employee_id: Optional[str] = None
        reference = self.config.move_references.get(draft.move_id)
        if reference is not None:
            client_id = reference.client_id
            employee_id = reference.employee_id
        else:
            move_versions = self.config.move_orders.get(draft.move_id) or []
            cited_move = next((v for v in move_versions if v.version == draft.move_version), None)
            if cited_move is not None:
                client_id = cited_move.client_id
                employee_id = cited_move.employee_id
            elif current_claim is not None:
                client_id = current_claim.client_id
                employee_id = current_claim.employee_id
        if client_id is None or employee_id is None:
            return _refuse(
                "conflict",
                f"No client or employee identity can be derived for move {draft.move_id}; export the move order first.",
                "move_id",
            )

        candidate = self.config.model_copy(deep=True)
        try:
            claim = ValuationClaimVersion(
                claim_id=claim_id,
                version=version,
                supersedes_version=supersedes_version,
                move_id=draft.move_id,
                move_version=draft.move_version,
                client_id=client_id,
                employee_id=employee_id,
                delivery_confirmation_id=draft.delivery_confirmation_id,
                delivery_confirmation_version=draft.delivery_confirmation_version,
                valuation_coverage=coverage,
                claimed_amount_usd=draft.claimed_amount_usd,
                status=status,
                line_items=list(draft.line_items),
            )
        except ValueError as exc:
            return _refuse("invalid_argument", f"Claim version could not be stored: {exc}", "claim_id")
        candidate.claims.setdefault(claim_id, []).append(claim)
        stored_draft = candidate.claim_drafts[draft_id]
        stored_draft.status = "EXPORTED"
        self._commit(candidate)
        return claim.model_dump()

    @tool
    def get_claim(self, claim_id: str) -> Dict[str, Any]:
        """Read the current valuation-claim version and full version history, including withdrawn versions.

        Args:
            claim_id: Claim identifier from export_valuation_claim.

        Returns:
            claim_id, current_version and a versions array sorted ascending, each retaining every claim wire field and its exact delivery-confirmation citation; or an error envelope with code not_found.
        """
        error = _text_error(claim_id, "claim_id")
        if error is not None:
            return error
        versions = self.config.claims.get(claim_id) or []
        if not versions:
            return _refuse(
                "not_found",
                f"Claim {claim_id} is not stored; known claims are {sorted(self.config.claims)}.",
                "claim_id",
            )
        ordered = sorted(versions, key=lambda v: v.version)
        return {
            "claim_id": claim_id,
            "current_version": ordered[-1].version,
            "versions": [version.model_dump() for version in ordered],
        }

    # -- settlements -------------------------------------------------------

    @tool
    def import_claim_settlement(
        self,
        settlement_id: str,
        claim_id: str,
        claim_version: int,
        status: Literal["APPROVED", "PARTIAL", "DENIED"],
        approved_amount_usd: int,
        deductible_usd: int,
        settlement_method: Optional[Literal["CASH", "REPAIR", "REPLACE"]],
        settled_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> Dict[str, Any]:
        """Accept a terminal, unversioned settlement from BadgerClaims for one exact claim version.

        Amounts and method are preserved verbatim. A settlement that names an older claim version is still
        recorded but is later reported as stale; it never authorizes the current claim.

        Args:
            settlement_id: Terminal settlement identifier from BadgerClaims.
            claim_id: Claim business identifier from get_claim.
            claim_version: Exact claim version this settlement names; positive.
            status: APPROVED, PARTIAL or DENIED.
            approved_amount_usd: Whole USD approved; 0 exactly when DENIED, positive otherwise.
            deductible_usd: Whole USD deductible; 0 or greater, and 0 when the named claim is FULL_VALUE.
            settlement_method: CASH, REPAIR or REPLACE, or null exactly when DENIED.
            settled_at: Timezone-aware ISO 8601 instant of settlement, not after the current time.

        Returns:
            The stored settlement with every wire field preserved, or an error envelope with code duplicate_import, not_found or invalid_argument.
        """
        for field, value in (("settlement_id", settlement_id), ("claim_id", claim_id)):
            error = _text_error(value, field)
            if error is not None:
                return error
        error = _int_error(claim_version, "claim_version", positive=True)
        if error is not None:
            return error
        error = _int_error(approved_amount_usd, "approved_amount_usd", minimum=0)
        if error is not None:
            return error
        error = _int_error(deductible_usd, "deductible_usd", minimum=0)
        if error is not None:
            return error
        if settlement_method is not None and settlement_method not in SETTLEMENT_METHOD_VALUES:
            return _refuse(
                "invalid_argument",
                f"settlement_method must be one of {list(SETTLEMENT_METHOD_VALUES)} or null.",
                "settlement_method",
            )
        if status not in ("APPROVED", "PARTIAL", "DENIED"):
            return _refuse("invalid_argument", "status must be APPROVED, PARTIAL or DENIED.", "status")
        settled_moment = _parse_instant(settled_at)
        if settled_moment is None:
            return _refuse(
                "invalid_argument",
                f"settled_at must be a timezone-aware ISO 8601 instant; received {settled_at!r}.",
                "settled_at",
            )
        if settled_moment > self._now():
            return _refuse(
                "invalid_argument",
                f"settled_at {settled_at} is after the current time {self.config.current_time}; a settlement cannot be "
                f"received before it is made.",
                "settled_at",
            )

        if settlement_id in self.config.claim_settlements:
            return _refuse(
                "duplicate_import",
                f"Settlement {settlement_id} has already been received; settlements are terminal and unversioned, so "
                f"no write occurred.",
                "settlement_id",
            )
        claim_versions = self.config.claims.get(claim_id) or []
        if not claim_versions:
            return _refuse(
                "not_found",
                f"Claim {claim_id} is not stored; a settlement must name a stored claim version.",
                "claim_id",
            )
        target = next((v for v in claim_versions if v.version == claim_version), None)
        if target is None:
            available = sorted(v.version for v in claim_versions)
            return _refuse(
                "not_found",
                f"Claim {claim_id} version {claim_version} is not stored; stored versions are {available}.",
                "claim_version",
            )
        if target.status == "WITHDRAWN":
            return _refuse(
                "claim_withdrawn",
                f"Claim {claim_id} version {claim_version} is WITHDRAWN; a withdrawal cannot be settled.",
                "claim_version",
            )

        if status == "DENIED":
            if approved_amount_usd != 0:
                return _refuse(
                    "invalid_argument",
                    f"A DENIED settlement must carry approved_amount_usd 0; received {approved_amount_usd}.",
                    "approved_amount_usd",
                )
            if settlement_method is not None:
                return _refuse(
                    "invalid_argument",
                    f"A DENIED settlement must carry settlement_method null; received {settlement_method}.",
                    "settlement_method",
                )
        else:
            if approved_amount_usd <= 0:
                return _refuse(
                    "invalid_argument",
                    f"An {status} settlement must carry a positive approved_amount_usd; received "
                    f"{approved_amount_usd}.",
                    "approved_amount_usd",
                )
            if settlement_method is None:
                return _refuse(
                    "invalid_argument",
                    f"An {status} settlement must carry settlement_method CASH, REPAIR or REPLACE.",
                    "settlement_method",
                )
        if target.valuation_coverage == "FULL_VALUE" and deductible_usd != 0:
            return _refuse(
                "invalid_argument",
                f"Claim {claim_id} version {claim_version} carries FULL_VALUE coverage, so deductible_usd must be 0; "
                f"received {deductible_usd}.",
                "deductible_usd",
            )

        candidate = self.config.model_copy(deep=True)
        try:
            record = ClaimSettlement(
                settlement_id=settlement_id,
                claim_id=claim_id,
                claim_version=claim_version,
                status=status,
                approved_amount_usd=approved_amount_usd,
                deductible_usd=deductible_usd,
                settlement_method=settlement_method,
                settled_at=settled_at,
            )
        except ValueError as exc:
            return _refuse("invalid_argument", f"Settlement could not be stored: {exc}", "settlement_id")
        candidate.claim_settlements[settlement_id] = record
        self._commit(candidate)
        return record.model_dump()

    @tool
    def list_claim_settlements(self, claim_id: str) -> Dict[str, Any]:
        """Read every settlement received for a claim and flag those naming an older claim version.

        Args:
            claim_id: Claim identifier from export_valuation_claim or get_claim.

        Returns:
            claim_id, current_claim_version, a settlements array retaining every wire field, and stale_settlement_ids for settlements that do not name the current claim version; or an error envelope with code not_found.
        """
        error = _text_error(claim_id, "claim_id")
        if error is not None:
            return error
        versions = self.config.claims.get(claim_id) or []
        if not versions:
            return _refuse(
                "not_found",
                f"Claim {claim_id} is not stored; known claims are {sorted(self.config.claims)}.",
                "claim_id",
            )
        current_version = max(v.version for v in versions)
        settlements = [
            settlement
            for settlement in self.config.claim_settlements.values()
            if settlement.claim_id == claim_id
        ]
        settlements.sort(key=lambda s: s.settlement_id)
        stale = [s.settlement_id for s in settlements if s.claim_version != current_version]
        return {
            "claim_id": claim_id,
            "current_claim_version": current_version,
            "settlements": [settlement.model_dump() for settlement in settlements],
            "stale_settlement_ids": stale,
        }


TOOL_CLASS = RelocationDesk
