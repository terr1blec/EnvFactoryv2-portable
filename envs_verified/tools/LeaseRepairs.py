"""LeaseRepairs - Alder Court Apartments maintenance tickets, dated repair-offset decisions and public work windows."""

import math
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:
    from zoneinfo import ZoneInfo

    _NY = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover - tzdata fallback for the shared summer opening state
    _NY = timezone(timedelta(hours=-4), "EDT")

PROPERTY = "Alder Court Apartments, 118 Alder Street, Providence, Rhode Island, USA"
TIME_ZONE = "America/New_York"
CURRENCY = "USD"
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"
COORDINATOR = "Rosa Delgado (Maintenance Coordinator)"
KEEP = "__UNCHANGED__"

TradeCode = Literal["PLUMBING", "ELECTRICAL", "HVAC", "APPLIANCE", "GENERAL"]
TicketStatusCode = Literal["OPEN", "IN_PROGRESS", "ON_HOLD", "RESOLVED", "CLOSED", "CANCELLED"]
PriorityCode = Literal["LOW", "NORMAL", "HIGH", "URGENT"]
ClaimBasisCode = Literal["TENANT_REQUEST", "VENDOR_INVOICE", "AGENT_REVIEW"]
DecisionStatusCode = Literal["OFF-APPROVED", "OFF-DISPUTED", "OFF-DENIED"]
WindowScopeCode = Literal["BUILDING_WIDE", "RISER_STACK", "SINGLE_UNIT"]
WindowStatusCode = Literal["SCHEDULED", "CONFIRMED", "COMPLETED", "CANCELLED"]

TRADES = ["PLUMBING", "ELECTRICAL", "HVAC", "APPLIANCE", "GENERAL"]
TICKET_STATUSES = ["OPEN", "IN_PROGRESS", "ON_HOLD", "RESOLVED", "CLOSED", "CANCELLED"]
DECISION_STATUSES = ["OFF-APPROVED", "OFF-DISPUTED", "OFF-DENIED"]
WINDOW_SCOPES = ["BUILDING_WIDE", "RISER_STACK", "SINGLE_UNIT"]
WINDOW_STATUSES = ["SCHEDULED", "CONFIRMED", "COMPLETED", "CANCELLED"]
SCOPE_TOKENS = {"BUILDING_WIDE": "BLDG", "RISER_STACK": "RISER", "SINGLE_UNIT": "UNIT"}


class Refusal(Exception):
    """Controlled refusal mapped onto the member's error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


def _parse_date(value, field: str, code: str = "INVALID_EFFECTIVE_DATE") -> date:
    if not isinstance(value, str):
        raise Refusal(code, field + " must be a calendar date string formatted YYYY-MM-DD.", field)
    text = value.strip()
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        raise Refusal(code, field + " must be a calendar date formatted YYYY-MM-DD, for example 2026-06-19.", field)
    if parsed.isoformat() != text:
        raise Refusal(code, field + " must be a calendar date formatted YYYY-MM-DD, for example 2026-06-19.", field)
    return parsed


def _parse_instant(value, field: str, code: str = "INVALID_TIMESTAMP") -> datetime:
    if not isinstance(value, str):
        raise Refusal(code, field + " must be an ISO 8601 instant with a UTC offset, for example 2026-07-27T09:00:00-04:00.", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise Refusal(code, field + " must be an ISO 8601 instant with a UTC offset, for example 2026-07-27T09:00:00-04:00.", field)
    if parsed.tzinfo is None:
        raise Refusal(code, field + " must carry a UTC offset, for example 2026-07-27T09:00:00-04:00.", field)
    return parsed.astimezone(timezone.utc)


def _iso_utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def _ny_date(instant: str) -> date:
    return _parse_instant(instant, "instant", "INVALID_TIMESTAMP").astimezone(_NY).date()


def _opt_str(value, field: str, code: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise Refusal(code, field + " must be a string.", field)
    return value


def _opt_amount(value, field: str, code: str) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Refusal(code, field + " must be a USD number with at most two decimals.", field)
    amount = float(value)
    if not math.isfinite(amount):
        raise Refusal(code, field + " must be a finite USD number.", field)
    return amount


class MaintenanceTicket(BaseModel):
    ticket_reference: str = Field(description="Stable ticket id in the form AC-<unit>-<MMDD>-<trade>")
    property: str = Field(default=PROPERTY, description="Static building identity")
    unit_code: str = Field(description="Apartment unit such as 3B")
    lease_reference: Optional[str] = Field(default=None, description="Operator-supplied lease string stored verbatim, may be wrong or null")
    trade: TradeCode = Field(description="PLUMBING, ELECTRICAL, HVAC, APPLIANCE or GENERAL")
    priority: PriorityCode = Field(default="NORMAL", description="LOW, NORMAL, HIGH or URGENT")
    status: TicketStatusCode = Field(default="OPEN", description="Ticket lifecycle status set by the field process")
    reported_at: str = Field(description="Instant the condition was reported, stored in UTC")
    reported_by: str = Field(default="", description="Free-text person who reported the condition")
    summary: str = Field(default="", description="One-line description of the reported condition")
    location_detail: Optional[str] = Field(default=None, description="Where the condition is inside the unit or building")
    condition_period_start: Optional[str] = Field(default=None, description="Date the claimed condition began, YYYY-MM-DD")
    condition_period_end: Optional[str] = Field(default=None, description="Date the claimed condition ended, YYYY-MM-DD")
    cancellation_reason: Optional[str] = Field(default=None, description="Free-text reason when the ticket is CANCELLED")


class WorkRecord(BaseModel):
    work_record_reference: str = Field(description="Stable work-record id such as WR-3B-0618-01")
    ticket_reference: str = Field(description="Ticket this visit was performed on")
    performed_by: str = Field(description="Vendor or technician free text")
    scheduled_start: Optional[str] = Field(default=None, description="Instant the visit was scheduled to start, UTC")
    scheduled_end: Optional[str] = Field(default=None, description="Instant the visit was scheduled to end, UTC")
    completed_at: Optional[str] = Field(default=None, description="Instant the work was completed, UTC; null while outstanding")
    work_performed: Optional[str] = Field(default=None, description="Notes on the work done")
    parts_or_cost_note: Optional[str] = Field(default=None, description="Free-text parts or cost note")
    vendor_invoice_reference: Optional[str] = Field(default=None, description="Vendor invoice id, null when no invoice exists")
    vendor_invoice_amount: Optional[float] = Field(default=None, description="Invoice amount in USD, null when no invoice exists")


class RepairOffsetClaim(BaseModel):
    claim_reference: str = Field(description="Stable claim id such as CLM-3B-0618-01")
    ticket_reference: str = Field(description="Ticket the claim arises from")
    lease_reference: Optional[str] = Field(default=None, description="Lease string the claim was filed against, free text")
    claimed_amount: float = Field(description="Amount claimed in USD as filed; exposure only, not an approved credit")
    claim_basis: ClaimBasisCode = Field(description="TENANT_REQUEST, VENDOR_INVOICE or AGENT_REVIEW")
    claim_date: Optional[str] = Field(default=None, description="Date the claim was filed, YYYY-MM-DD")
    claim_period_start: Optional[str] = Field(default=None, description="First date the claim says the condition affected the unit")
    claim_period_end: Optional[str] = Field(default=None, description="Last date the claim says the condition affected the unit")


class RepairOffsetDecision(BaseModel):
    decision_reference: str = Field(description="Stable decision id in the form OFS-<unit>-<MMDD>-<nn>")
    sequence: int = Field(ge=1, description="Monotonic append order across the member")
    ticket_reference: str = Field(description="Ticket the decision is filed against; never re-derived")
    claim_reference: Optional[str] = Field(default=None, description="Claim cited as filed, or null when omitted")
    lease_reference: Optional[str] = Field(default=None, description="Lease string exactly as submitted, never inferred")
    decision_status: DecisionStatusCode = Field(description="OFF-APPROVED, OFF-DISPUTED or OFF-DENIED")
    claimed_amount: Optional[float] = Field(default=None, description="Claimed amount echoed verbatim in USD, null when omitted")
    approved_amount: Optional[float] = Field(default=None, description="Amount permitted against rent; only meaningful under OFF-APPROVED")
    effective_date: Optional[str] = Field(default=None, description="Date the decision applies from, YYYY-MM-DD, preserved as submitted")
    decided_at: str = Field(description="Server instant the decision was appended")
    decided_by: str = Field(description="Signed-in maintenance coordinator identity")
    rationale: Optional[str] = Field(default=None, description="Free-text basis for the adjudication")
    supersedes_decision_reference: Optional[str] = Field(default=None, description="Decision this one retires, or null")
    superseded_by_decision_reference: Optional[str] = Field(default=None, description="Decision that retired this one, set once")


class FollowUpWorkWindow(BaseModel):
    window_reference: str = Field(description="Stable window version id in the form WW-<BLDG|RISER|UNIT>-<MMDD>-<nn>")
    property: str = Field(default=PROPERTY, description="Static building identity")
    scope: WindowScopeCode = Field(description="BUILDING_WIDE, RISER_STACK or SINGLE_UNIT")
    trade: TradeCode = Field(description="PLUMBING, ELECTRICAL, HVAC, APPLIANCE or GENERAL")
    work_description: Optional[str] = Field(default=None, description="Public description of the planned work")
    start_at: str = Field(description="Instant the work window opens, stored in UTC")
    end_at: str = Field(description="Instant the work window closes, stored in UTC")
    time_zone: str = Field(default=TIME_ZONE, description="Always America/New_York")
    expected_interruption: Optional[str] = Field(default=None, description="Public service impact")
    status: WindowStatusCode = Field(default="SCHEDULED", description="SCHEDULED, CONFIRMED, COMPLETED or CANCELLED")
    created_at: str = Field(description="Server instant this version was written")
    supersedes_window_reference: Optional[str] = Field(default=None, description="Earlier version this one replaces, or null")
    superseded_by_window_reference: Optional[str] = Field(default=None, description="Version that replaced this one, set once")


def _opening_tickets() -> Dict[str, MaintenanceTicket]:
    rows = [
        {
            "ticket_reference": "AC-3B-0618-PLB",
            "unit_code": "3B",
            "lease_reference": "AC-3B-2025",
            "trade": "PLUMBING",
            "priority": "HIGH",
            "status": "RESOLVED",
            "reported_at": "2026-06-18T13:20:00+00:00",
            "reported_by": "Marisol Vega",
            "summary": "Kitchen and bath sink back-up at the shared riser stack",
            "location_detail": "Unit 3B kitchen/bath sink and shared riser stack",
            "condition_period_start": "2026-06-18",
            "condition_period_end": "2026-07-02",
            "cancellation_reason": None,
        },
        {
            "ticket_reference": "AC-3B-1114-PLB",
            "unit_code": "3B",
            "lease_reference": "AC-3B-2025",
            "trade": "PLUMBING",
            "priority": "NORMAL",
            "status": "CLOSED",
            "reported_at": "2025-11-12T15:05:00+00:00",
            "reported_by": "Marisol Vega",
            "summary": "Bathroom sink slow drain",
            "location_detail": "Unit 3B bathroom sink",
            "condition_period_start": "2025-11-12",
            "condition_period_end": "2025-11-16",
            "cancellation_reason": None,
        },
        {
            "ticket_reference": "AC-4A-0617-PLB",
            "unit_code": "4A",
            "lease_reference": "AC-4A-2025",
            "trade": "PLUMBING",
            "priority": "NORMAL",
            "status": "IN_PROGRESS",
            "reported_at": "2026-06-17T14:45:00+00:00",
            "reported_by": "Marisol Vega-Ortiz",
            "summary": "Bathroom faucet drip at the vanity",
            "location_detail": "Unit 4A bathroom vanity",
            "condition_period_start": "2026-06-17",
            "condition_period_end": "2026-06-30",
            "cancellation_reason": None,
        },
        {
            "ticket_reference": "AC-3B-0702-HVC",
            "unit_code": "3B",
            "lease_reference": "AC-3B-2025",
            "trade": "HVAC",
            "priority": "LOW",
            "status": "CANCELLED",
            "reported_at": "2026-07-02T16:10:00+00:00",
            "reported_by": "Marisol Vega",
            "summary": "Bedroom window air-conditioner not cooling",
            "location_detail": "Unit 3B bedroom window unit",
            "condition_period_start": "2026-07-02",
            "condition_period_end": "2026-07-03",
            "cancellation_reason": "Tenant withdrew the request after a portable unit was supplied.",
        },
        {
            "ticket_reference": "AC-2C-0620-ELC",
            "unit_code": "2C",
            "lease_reference": "AC-2C-2025",
            "trade": "ELECTRICAL",
            "priority": "NORMAL",
            "status": "OPEN",
            "reported_at": "2026-06-20T18:00:00+00:00",
            "reported_by": "Building staff: Dana Whitfield",
            "summary": "Corridor light outside Unit 2C flickering",
            "location_detail": "Second-floor corridor, fixture outside Unit 2C",
            "condition_period_start": "2026-06-20",
            "condition_period_end": None,
            "cancellation_reason": None,
        },
    ]
    return {row["ticket_reference"]: MaintenanceTicket(**row) for row in rows}


def _opening_work_records() -> Dict[str, WorkRecord]:
    rows = [
        {
            "work_record_reference": "WR-3B-0618-01",
            "ticket_reference": "AC-3B-0618-PLB",
            "performed_by": "Narragansett Plumbing & Drain",
            "scheduled_start": "2026-06-19T13:00:00+00:00",
            "scheduled_end": "2026-06-19T17:00:00+00:00",
            "completed_at": "2026-06-19T16:40:00+00:00",
            "work_performed": "Cleared stack blockage between floors 3 and 4; replaced 6 ft of cast-iron waste line.",
            "parts_or_cost_note": "6 ft cast iron pipe and fittings",
            "vendor_invoice_reference": "NPD-4821",
            "vendor_invoice_amount": 480.0,
        },
        {
            "work_record_reference": "WR-3B-0618-02",
            "ticket_reference": "AC-3B-0618-PLB",
            "performed_by": "Narragansett Plumbing & Drain",
            "scheduled_start": "2026-07-02T13:00:00+00:00",
            "scheduled_end": "2026-07-02T15:30:00+00:00",
            "completed_at": "2026-07-02T15:20:00+00:00",
            "work_performed": "Warranty return visit; verified the replaced stack section holds under load, no further leak.",
            "parts_or_cost_note": "No parts billed under warranty",
            "vendor_invoice_reference": None,
            "vendor_invoice_amount": None,
        },
        {
            "work_record_reference": "WR-3B-1114-01",
            "ticket_reference": "AC-3B-1114-PLB",
            "performed_by": "Riverside Plumbing & Heating",
            "scheduled_start": "2025-11-13T14:00:00+00:00",
            "scheduled_end": "2025-11-13T16:00:00+00:00",
            "completed_at": "2025-11-13T15:00:00+00:00",
            "work_performed": "Snaked the bathroom sink drain and tested flow.",
            "parts_or_cost_note": "Routine snake-out, no parts",
            "vendor_invoice_reference": "RPD-2210",
            "vendor_invoice_amount": 150.0,
        },
        {
            "work_record_reference": "WR-4A-0617-01",
            "ticket_reference": "AC-4A-0617-PLB",
            "performed_by": "Narragansett Plumbing & Drain",
            "scheduled_start": "2026-07-22T13:00:00+00:00",
            "scheduled_end": "2026-07-22T17:00:00+00:00",
            "completed_at": None,
            "work_performed": None,
            "parts_or_cost_note": "Cartridge and supply line quoted",
            "vendor_invoice_reference": None,
            "vendor_invoice_amount": None,
        },
    ]
    return {row["work_record_reference"]: WorkRecord(**row) for row in rows}


def _opening_claims() -> Dict[str, RepairOffsetClaim]:
    rows = [
        {
            "claim_reference": "CLM-3B-0618-01",
            "ticket_reference": "AC-3B-0618-PLB",
            "lease_reference": "AC-3B-2025",
            "claimed_amount": 480.0,
            "claim_basis": "VENDOR_INVOICE",
            "claim_date": "2026-06-22",
            "claim_period_start": "2026-06-18",
            "claim_period_end": "2026-07-02",
        },
        {
            "claim_reference": "CLM-3B-1114-01",
            "ticket_reference": "AC-3B-1114-PLB",
            "lease_reference": "AC-3B-2025",
            "claimed_amount": 275.0,
            "claim_basis": "TENANT_REQUEST",
            "claim_date": "2025-11-19",
            "claim_period_start": "2025-11-12",
            "claim_period_end": "2025-11-16",
        },
        {
            "claim_reference": "CLM-3B-0702-01",
            "ticket_reference": "AC-3B-0702-HVC",
            "lease_reference": "AC-3B-2025",
            "claimed_amount": 120.0,
            "claim_basis": "TENANT_REQUEST",
            "claim_date": "2026-07-03",
            "claim_period_start": "2026-07-02",
            "claim_period_end": "2026-07-03",
        },
    ]
    return {row["claim_reference"]: RepairOffsetClaim(**row) for row in rows}


def _opening_decisions() -> Dict[str, RepairOffsetDecision]:
    rows = [
        {
            "decision_reference": "OFS-3B-1114-01",
            "sequence": 1,
            "ticket_reference": "AC-3B-1114-PLB",
            "claim_reference": "CLM-3B-1114-01",
            "lease_reference": "AC-3B-2025",
            "decision_status": "OFF-DISPUTED",
            "claimed_amount": 275.0,
            "approved_amount": None,
            "effective_date": "2025-11-14",
            "decided_at": "2025-11-20T19:10:00+00:00",
            "decided_by": COORDINATOR,
            "rationale": "Tenant asked for a rent credit while the drain was being snaked; cost evidence not yet received.",
            "supersedes_decision_reference": None,
            "superseded_by_decision_reference": "OFS-3B-1114-02",
        },
        {
            "decision_reference": "OFS-3B-1114-02",
            "sequence": 2,
            "ticket_reference": "AC-3B-1114-PLB",
            "claim_reference": "CLM-3B-1114-01",
            "lease_reference": "AC-3B-2025",
            "decision_status": "OFF-DENIED",
            "claimed_amount": 275.0,
            "approved_amount": None,
            "effective_date": "2025-11-14",
            "decided_at": "2025-11-21T15:00:00+00:00",
            "decided_by": COORDINATOR,
            "rationale": "Drain cleared under routine maintenance; invoice RPD-2210 billed to the property, no rent credit.",
            "supersedes_decision_reference": "OFS-3B-1114-01",
            "superseded_by_decision_reference": None,
        },
    ]
    return {row["decision_reference"]: RepairOffsetDecision(**row) for row in rows}


def _opening_windows() -> Dict[str, FollowUpWorkWindow]:
    rows = [
        {
            "window_reference": "WW-RISER-0722-01",
            "scope": "RISER_STACK",
            "trade": "PLUMBING",
            "work_description": "Riser stack inspection and temporary patch between floors 3 and 4.",
            "start_at": "2026-07-22T13:00:00+00:00",
            "end_at": "2026-07-22T19:00:00+00:00",
            "expected_interruption": "Domestic water shutoff to Units 3A-3F 09:00-12:00 EDT.",
            "status": "SCHEDULED",
            "created_at": "2026-07-10T18:30:00+00:00",
            "supersedes_window_reference": None,
            "superseded_by_window_reference": "WW-RISER-0727-01",
        },
        {
            "window_reference": "WW-RISER-0727-01",
            "scope": "RISER_STACK",
            "trade": "PLUMBING",
            "work_description": "Replace the shared riser stack section between floors 3 and 4.",
            "start_at": "2026-07-27T13:00:00+00:00",
            "end_at": "2026-07-29T19:00:00+00:00",
            "expected_interruption": "Domestic water shutoff to Units 3A-3F daily 09:00-15:00 EDT.",
            "status": "CONFIRMED",
            "created_at": "2026-07-16T18:30:00+00:00",
            "supersedes_window_reference": "WW-RISER-0722-01",
            "superseded_by_window_reference": None,
        },
        {
            "window_reference": "WW-BLDG-0715-01",
            "scope": "BUILDING_WIDE",
            "trade": "GENERAL",
            "work_description": "Lobby corridor painting, floors 1 and 2.",
            "start_at": "2026-07-15T12:00:00+00:00",
            "end_at": "2026-07-18T20:00:00+00:00",
            "expected_interruption": "Lobby corridor closed to residents 08:00-16:00 EDT.",
            "status": "CANCELLED",
            "created_at": "2026-07-08T17:00:00+00:00",
            "supersedes_window_reference": None,
            "superseded_by_window_reference": None,
        },
        {
            "window_reference": "WW-UNIT-0724-01",
            "scope": "SINGLE_UNIT",
            "trade": "ELECTRICAL",
            "work_description": "Replace corridor light fixtures serving Unit 4A.",
            "start_at": "2026-07-24T13:00:00+00:00",
            "end_at": "2026-07-24T17:00:00+00:00",
            "expected_interruption": "Corridor lighting off for Unit 4A during the visit.",
            "status": "SCHEDULED",
            "created_at": "2026-07-14T16:45:00+00:00",
            "supersedes_window_reference": None,
            "superseded_by_window_reference": None,
        },
    ]
    return {row["window_reference"]: FollowUpWorkWindow(**row) for row in rows}


class LeaseRepairsState(BaseModel):
    current_time: str = Field(default=OPENING_INSTANT, description="Member clock; read by tools, advanced by the runtime")
    tickets: Dict[str, MaintenanceTicket] = Field(default_factory=_opening_tickets, description="Maintenance tickets keyed by ticket_reference")
    work_records: Dict[str, WorkRecord] = Field(default_factory=_opening_work_records, description="Work records keyed by work_record_reference")
    claims: Dict[str, RepairOffsetClaim] = Field(default_factory=_opening_claims, description="Repair-offset claims keyed by claim_reference")
    decisions: Dict[str, RepairOffsetDecision] = Field(default_factory=_opening_decisions, description="Repair-offset decisions keyed by decision_reference")
    work_windows: Dict[str, FollowUpWorkWindow] = Field(default_factory=_opening_windows, description="Follow-up work windows keyed by window_reference")


AUTHORING_POLICY = {
    "seed": ["/tickets", "/work_records", "/claims", "/decisions", "/work_windows"],
    "advance": ["/tickets", "/work_records", "/claims"],
    "protected": [
        "/tickets/*/ticket_reference",
        "/tickets/*/property",
        "/work_records/*/work_record_reference",
        "/claims/*/claim_reference",
        "/decisions/*/decision_reference",
        "/decisions/*/sequence",
        "/decisions/*/decided_by",
        "/work_windows/*/window_reference",
        "/work_windows/*/property",
        "/work_windows/*/time_zone",
    ],
    "collections": {
        "/tickets": {"key": "ticket_reference"},
        "/work_records": {"key": "work_record_reference"},
        "/claims": {"key": "claim_reference"},
        "/decisions": {"key": "decision_reference"},
        "/work_windows": {"key": "window_reference"},
    },
}


def _bad(flag: bool, message: str) -> None:
    if flag:
        raise ValueError(message)


def _dict_group_key(record: dict) -> tuple:
    """Grouping key of a raw decision record: (lease_reference, claim_reference or ticket_reference)."""
    second = record.get("claim_reference") if record.get("claim_reference") is not None else record.get("ticket_reference")
    return (record.get("lease_reference"), second)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored seed/advance state (links, append-only history, supersession symmetry)."""
    tickets = after.get("tickets") or {}
    work_records = after.get("work_records") or {}
    claims = after.get("claims") or {}
    decisions = after.get("decisions") or {}
    windows = after.get("work_windows") or {}

    for ref, record in work_records.items():
        _bad(record.get("work_record_reference") != ref,
             "work record %r: work_record_reference must equal its key; accepted values are the keys of /work_records." % ref)
        ticket_ref = record.get("ticket_reference")
        _bad(ticket_ref not in tickets,
             "work record %r: ticket_reference %r does not exist; use a key of /tickets such as 'AC-3B-0618-PLB'." % (ref, ticket_ref))
    for ref, claim in claims.items():
        _bad(claim.get("claim_reference") != ref,
             "claim %r: claim_reference must equal its key; accepted values are the keys of /claims." % ref)
        ticket_ref = claim.get("ticket_reference")
        _bad(ticket_ref not in tickets,
             "claim %r: ticket_reference %r does not exist; use a key of /tickets such as 'AC-3B-0618-PLB'." % (ref, ticket_ref))
        amount = claim.get("claimed_amount")
        _bad(isinstance(amount, bool) or not isinstance(amount, (int, float)) or amount <= 0,
             "claim %r: claimed_amount must be a positive USD number, got %r." % (ref, amount))

    for ref, decision in decisions.items():
        _bad(decision.get("decision_reference") != ref,
             "decision %r: decision_reference must equal its key; accepted values are the keys of /decisions." % ref)
        ticket_ref = decision.get("ticket_reference")
        _bad(ticket_ref not in tickets,
             "decision %r: ticket_reference %r does not exist; file it against a key of /tickets such as 'AC-3B-0618-PLB'." % (ref, ticket_ref))
        _bad(decision.get("decision_status") not in DECISION_STATUSES,
             "decision %r: decision_status %r must be one of %s." % (ref, decision.get("decision_status"), ", ".join(DECISION_STATUSES)))
        retired = decision.get("supersedes_decision_reference")
        if retired is not None:
            target = decisions.get(retired)
            _bad(target is None,
                 "decision %r: supersedes_decision_reference %r does not exist; name an existing decision such as 'OFS-3B-1114-01'." % (ref, retired))
            _bad(target.get("superseded_by_decision_reference") != ref,
                 "decision %r: retired decision %r must record superseded_by_decision_reference %r." % (ref, retired, ref))
        replacing = decision.get("superseded_by_decision_reference")
        if replacing is not None:
            newer = decisions.get(replacing)
            _bad(newer is None,
                 "decision %r: superseded_by_decision_reference %r does not exist; name an existing decision such as 'OFS-3B-1114-02'." % (ref, replacing))
            _bad(newer.get("supersedes_decision_reference") != ref and _dict_group_key(newer) != _dict_group_key(decision),
                 "decision %r: replacing decision %r must record supersedes_decision_reference %r, or be a same-group supersession that clears the duplicate." % (ref, replacing, ref))

    for ref, window in windows.items():
        _bad(window.get("window_reference") != ref,
             "window %r: window_reference must equal its key; accepted values are the keys of /work_windows." % ref)
        try:
            start = _parse_instant(window.get("start_at"), "start_at")
            end = _parse_instant(window.get("end_at"), "end_at")
        except Refusal:
            raise ValueError("window %r: start_at and end_at must be ISO 8601 instants carrying a UTC offset." % ref)
        _bad(end <= start, "window %r: end_at must be later than start_at, got %r and %r." % (ref, window.get("end_at"), window.get("start_at")))
        _bad(window.get("scope") not in WINDOW_SCOPES,
             "window %r: scope %r must be one of %s." % (ref, window.get("scope"), ", ".join(WINDOW_SCOPES)))
        _bad(window.get("status") not in WINDOW_STATUSES,
             "window %r: status %r must be one of %s." % (ref, window.get("status"), ", ".join(WINDOW_STATUSES)))
        replaced = window.get("supersedes_window_reference")
        if replaced is not None:
            target = windows.get(replaced)
            _bad(target is None,
                 "window %r: supersedes_window_reference %r does not exist; name an existing version such as 'WW-RISER-0722-01'." % (ref, replaced))
            _bad(target.get("superseded_by_window_reference") != ref,
                 "window %r: replaced version %r must record superseded_by_window_reference %r." % (ref, replaced, ref))
        replacing = window.get("superseded_by_window_reference")
        if replacing is not None:
            newer = windows.get(replacing)
            _bad(newer is None,
                 "window %r: superseded_by_window_reference %r does not exist; name an existing version such as 'WW-RISER-0727-01'." % (ref, replacing))
            _bad(newer.get("supersedes_window_reference") != ref,
                 "window %r: replacing version %r must record supersedes_window_reference %r." % (ref, replacing, ref))

    for ref, old in (before.get("tickets") or {}).items():
        new = tickets.get(ref)
        _bad(new is None, "ticket %r: tickets are never deleted; keep the row and change only its status." % ref)
        for field in ("property", "unit_code", "trade", "reported_at", "ticket_reference"):
            _bad(new.get(field) != old.get(field),
                 "ticket %r: field %s is immutable, was %r and would become %r." % (ref, field, old.get(field), new.get(field)))
    for ref, old in (before.get("work_records") or {}).items():
        new = work_records.get(ref)
        _bad(new is None, "work record %r: work records are never deleted." % ref)
        for field, value in old.items():
            _bad(new.get(field) != value,
                 "work record %r: field %s is immutable, was %r and would become %r." % (ref, field, value, new.get(field)))
    for ref, old in (before.get("claims") or {}).items():
        new = claims.get(ref)
        _bad(new is None, "claim %r: claims are never deleted." % ref)
        for field, value in old.items():
            _bad(new.get(field) != value,
                 "claim %r: field %s is immutable, was %r and would become %r." % (ref, field, value, new.get(field)))
    for ref, old in (before.get("decisions") or {}).items():
        new = decisions.get(ref)
        _bad(new is None, "decision %r: decisions are append-only and are never deleted." % ref)
        for field, value in old.items():
            if field == "superseded_by_decision_reference":
                continue
            _bad(new.get(field) != value,
                 "decision %r: field %s is append-only, was %r and would become %r; record a superseding decision instead." % (ref, field, value, new.get(field)))
        if old.get("superseded_by_decision_reference") is not None:
            _bad(new.get("superseded_by_decision_reference") != old.get("superseded_by_decision_reference"),
                 "decision %r: superseded_by_decision_reference is set once (%r) and a retired decision cannot be revived." % (ref, old.get("superseded_by_decision_reference")))
    for ref, old in (before.get("work_windows") or {}).items():
        new = windows.get(ref)
        _bad(new is None, "window %r: window versions are never deleted; append a revision instead." % ref)
        for field, value in old.items():
            if field == "superseded_by_window_reference":
                continue
            _bad(new.get(field) != value,
                 "window %r: field %s is immutable, was %r and would become %r; append a revised version instead." % (ref, field, value, new.get(field)))
        if old.get("superseded_by_window_reference") is not None:
            _bad(new.get("superseded_by_window_reference") != old.get("superseded_by_window_reference"),
                 "window %r: superseded_by_window_reference is set once (%r) and a retired version cannot be revived." % (ref, old.get("superseded_by_window_reference")))


class LeaseRepairs:
    """Maintenance desk for Alder Court Apartments: tickets, dated repair-offset decisions and public work windows."""

    def __init__(self, config: dict):
        self.config = LeaseRepairsState(**config)

    # ------------------------------------------------------------------ helpers
    def _now(self) -> str:
        instant = self.config.current_time
        _parse_instant(instant, "current_time")
        return instant

    def _ticket(self, reference: str) -> MaintenanceTicket:
        ticket = self.config.tickets.get(reference)
        if ticket is None:
            raise Refusal("TICKET_NOT_FOUND", "No maintenance ticket with reference %s. Use a ticket_reference returned by list_tickets." % reference, "ticket_reference")
        return ticket

    @staticmethod
    def _group_key(decision: RepairOffsetDecision) -> tuple:
        second = decision.claim_reference if decision.claim_reference is not None else decision.ticket_reference
        return (decision.lease_reference, second)

    def _current_references(self) -> Dict[str, str]:
        groups: Dict[tuple, List[RepairOffsetDecision]] = {}
        for decision in self.config.decisions.values():
            if decision.superseded_by_decision_reference is not None:
                continue
            groups.setdefault(self._group_key(decision), []).append(decision)
        current: Dict[str, str] = {}
        for members in groups.values():
            best = max(
                members,
                key=lambda d: (1 if d.effective_date else 0, d.effective_date or "", d.decided_at or "", d.sequence),
            )
            current[best.decision_reference] = best.decision_reference
        return current

    def _conflicts(self, lease_reference: Optional[str]) -> List[dict]:
        groups: Dict[tuple, List[RepairOffsetDecision]] = {}
        for decision in self.config.decisions.values():
            if decision.lease_reference != lease_reference:
                continue
            if decision.superseded_by_decision_reference is not None:
                continue
            groups.setdefault(self._group_key(decision), []).append(decision)
        conflicts = []
        for key, members in groups.items():
            if len(members) < 2:
                continue
            ordered = sorted(members, key=lambda d: d.sequence)
            conflicts.append(
                {
                    "group_key": [key[0], key[1]],
                    "decision_references": [d.decision_reference for d in ordered],
                }
            )
        conflicts.sort(key=lambda item: item["decision_references"][0])
        return conflicts

    def _decision_warnings(self, decision: RepairOffsetDecision, ticket: MaintenanceTicket) -> List[dict]:
        warnings: List[dict] = []
        prefix = "Decision %s: " % decision.decision_reference
        if decision.lease_reference is None:
            warnings.append({"code": "LEASE_REFERENCE_MISSING", "field": "lease_reference",
                             "message": prefix + "no lease_reference was supplied, so it cannot match any lease on the rent statement."})
        if decision.claimed_amount is None:
            warnings.append({"code": "CLAIMED_AMOUNT_MISSING", "field": "claimed_amount",
                             "message": prefix + "no claimed_amount was supplied, so the record carries no amount to apply."})
        if decision.effective_date is None:
            warnings.append({"code": "EFFECTIVE_DATE_MISSING", "field": "effective_date",
                             "message": prefix + "no effective_date was supplied, so it cannot fall inside a statement window."})
        else:
            reported = _ny_date(ticket.reported_at)
            if date.fromisoformat(decision.effective_date) < reported:
                warnings.append({"code": "EFFECTIVE_DATE_BEFORE_TICKET_REPORTED", "field": "effective_date",
                                 "message": prefix + "effective_date %s is before ticket %s was reported on %s; the value is kept as submitted."
                                            % (decision.effective_date, ticket.ticket_reference, reported.isoformat())})
        if decision.supersedes_decision_reference is not None:
            retired = self.config.decisions.get(decision.supersedes_decision_reference)
            if retired is not None and retired.ticket_reference != decision.ticket_reference:
                warnings.append({"code": "CROSS_TICKET_SUPERSESSION", "field": "supersedes_decision_reference",
                                 "message": prefix + "retires %s filed against ticket %s, a different ticket than %s; both records stay readable."
                                            % (retired.decision_reference, retired.ticket_reference, decision.ticket_reference)})
        return warnings

    def _ticket_warnings(self, ticket: MaintenanceTicket) -> List[dict]:
        warnings: List[dict] = []
        completed = [w for w in self.config.work_records.values()
                     if w.ticket_reference == ticket.ticket_reference and w.completed_at is not None]
        if not completed:
            warnings.append({"code": "WORK_RECORD_INCOMPLETE", "field": "work_records",
                             "message": "Ticket %s has no work record with completed_at, so a decision recorded against it is unsupported." % ticket.ticket_reference})
        if ticket.status == "CANCELLED":
            warnings.append({"code": "TICKET_CANCELLED", "field": "status",
                             "message": "Ticket %s is CANCELLED (%s); its claims and decisions stay readable but are non-operative."
                                        % (ticket.ticket_reference, ticket.cancellation_reason or "no reason recorded")})
        return warnings

    def _ticket_row(self, ticket: MaintenanceTicket) -> dict:
        return {
            "ticket_reference": ticket.ticket_reference,
            "unit_code": ticket.unit_code,
            "lease_reference": ticket.lease_reference,
            "trade": ticket.trade,
            "priority": ticket.priority,
            "status": ticket.status,
            "reported_at": ticket.reported_at,
            "reported_by": ticket.reported_by,
            "summary": ticket.summary,
        }

    def _ticket_full(self, ticket: MaintenanceTicket) -> dict:
        return {
            "ticket_reference": ticket.ticket_reference,
            "property": ticket.property,
            "unit_code": ticket.unit_code,
            "lease_reference": ticket.lease_reference,
            "trade": ticket.trade,
            "priority": ticket.priority,
            "status": ticket.status,
            "reported_at": ticket.reported_at,
            "reported_by": ticket.reported_by,
            "summary": ticket.summary,
            "location_detail": ticket.location_detail,
            "condition_period_start": ticket.condition_period_start,
            "condition_period_end": ticket.condition_period_end,
            "cancellation_reason": ticket.cancellation_reason,
        }

    @staticmethod
    def _work_row(record: WorkRecord) -> dict:
        return {
            "work_record_reference": record.work_record_reference,
            "ticket_reference": record.ticket_reference,
            "performed_by": record.performed_by,
            "scheduled_start": record.scheduled_start,
            "scheduled_end": record.scheduled_end,
            "completed_at": record.completed_at,
            "work_performed": record.work_performed,
            "parts_or_cost_note": record.parts_or_cost_note,
            "vendor_invoice_reference": record.vendor_invoice_reference,
            "vendor_invoice_amount": record.vendor_invoice_amount,
        }

    @staticmethod
    def _claim_row(claim: RepairOffsetClaim) -> dict:
        return {
            "claim_reference": claim.claim_reference,
            "ticket_reference": claim.ticket_reference,
            "lease_reference": claim.lease_reference,
            "claimed_amount": claim.claimed_amount,
            "claim_basis": claim.claim_basis,
            "claim_date": claim.claim_date,
            "claim_period_start": claim.claim_period_start,
            "claim_period_end": claim.claim_period_end,
        }

    def _decision_row(self, decision: RepairOffsetDecision, current: Dict[str, str]) -> dict:
        return {
            "decision_reference": decision.decision_reference,
            "sequence": decision.sequence,
            "ticket_reference": decision.ticket_reference,
            "claim_reference": decision.claim_reference,
            "lease_reference": decision.lease_reference,
            "decision_status": decision.decision_status,
            "claimed_amount": decision.claimed_amount,
            "approved_amount": decision.approved_amount,
            "effective_date": decision.effective_date,
            "decided_at": decision.decided_at,
            "decided_by": decision.decided_by,
            "rationale": decision.rationale,
            "supersedes_decision_reference": decision.supersedes_decision_reference,
            "superseded_by_decision_reference": decision.superseded_by_decision_reference,
            "is_current": current.get(decision.decision_reference) == decision.decision_reference,
        }

    @staticmethod
    def _window_row(window: FollowUpWorkWindow) -> dict:
        return {
            "window_reference": window.window_reference,
            "property": window.property,
            "scope": window.scope,
            "trade": window.trade,
            "work_description": window.work_description,
            "start_at": window.start_at,
            "end_at": window.end_at,
            "time_zone": window.time_zone,
            "expected_interruption": window.expected_interruption,
            "status": window.status,
            "created_at": window.created_at,
            "supersedes_window_reference": window.supersedes_window_reference,
            "superseded_by_window_reference": window.superseded_by_window_reference,
            "is_current": window.superseded_by_window_reference is None,
        }

    def _next_decision_reference(self, ticket: MaintenanceTicket) -> str:
        prefix = "OFS-%s-%s-" % (ticket.unit_code, _ny_date(ticket.reported_at).strftime("%m%d"))
        ordinal = 1
        while "%s%02d" % (prefix, ordinal) in self.config.decisions:
            ordinal += 1
        return "%s%02d" % (prefix, ordinal)

    def _next_sequence(self) -> int:
        return max([d.sequence for d in self.config.decisions.values()] + [0]) + 1

    def _next_window_reference(self, scope: str, start_iso: str) -> str:
        prefix = "WW-%s-%s-" % (SCOPE_TOKENS[scope], _ny_date(start_iso).strftime("%m%d"))
        ordinal = 1
        while "%s%02d" % (prefix, ordinal) in self.config.work_windows:
            ordinal += 1
        return "%s%02d" % (prefix, ordinal)

    def _build_decision(self, ticket, decision_status, lease_reference, claim_reference,
                        claimed_amount, approved_amount, effective_date, rationale,
                        supersedes_decision_reference) -> RepairOffsetDecision:
        if decision_status not in DECISION_STATUSES:
            raise Refusal("INVALID_DECISION_STATUS",
                          "decision_status %r must be one of %s." % (decision_status, ", ".join(DECISION_STATUSES)),
                          "decision_status")
        lease_value = _opt_str(lease_reference, "lease_reference", "INVALID_LEASE_REFERENCE")
        claim_value = _opt_str(claim_reference, "claim_reference", "INVALID_CLAIM_REFERENCE")
        rationale_value = _opt_str(rationale, "rationale", "INVALID_RATIONALE")
        claimed = _opt_amount(claimed_amount, "claimed_amount", "INVALID_CLAIMED_AMOUNT")
        if claimed is not None and claimed <= 0:
            raise Refusal("INVALID_CLAIMED_AMOUNT", "claimed_amount must be greater than zero in USD; omit it to leave the decision unvalued.", "claimed_amount")
        approved = _opt_amount(approved_amount, "approved_amount", "INVALID_APPROVED_AMOUNT")
        if approved is not None and approved <= 0:
            raise Refusal("INVALID_APPROVED_AMOUNT", "approved_amount must be greater than zero in USD; omit it for a full approval at claimed_amount.", "approved_amount")
        if approved is not None and claimed is not None and approved > claimed:
            raise Refusal("INVALID_APPROVED_AMOUNT",
                          "approved_amount %s must not be greater than claimed_amount %s." % (approved, claimed),
                          "approved_amount")
        effective_value = _opt_str(effective_date, "effective_date", "INVALID_EFFECTIVE_DATE")
        if effective_value is not None:
            _parse_date(effective_value, "effective_date")
        if decision_status == "OFF-APPROVED" and approved is None:
            approved = claimed
        return RepairOffsetDecision(
            decision_reference=self._next_decision_reference(ticket),
            sequence=self._next_sequence(),
            ticket_reference=ticket.ticket_reference,
            claim_reference=claim_value,
            lease_reference=lease_value,
            decision_status=decision_status,
            claimed_amount=claimed,
            approved_amount=approved,
            effective_date=effective_value,
            decided_at=self._now(),
            decided_by=COORDINATOR,
            rationale=rationale_value,
            supersedes_decision_reference=supersedes_decision_reference,
            superseded_by_decision_reference=None,
        )

    def _decision_response(self, decision: RepairOffsetDecision, extra: Optional[dict] = None) -> dict:
        ticket = self.config.tickets[decision.ticket_reference]
        state_after = {d.decision_reference: d for d in self.config.decisions.values()}
        current_map: Dict[str, str] = {}
        groups: Dict[tuple, List[RepairOffsetDecision]] = {}
        for item in state_after.values():
            if item.superseded_by_decision_reference is not None:
                continue
            groups.setdefault(self._group_key(item), []).append(item)
        for members in groups.values():
            best = max(members, key=lambda d: (1 if d.effective_date else 0, d.effective_date or "", d.decided_at or "", d.sequence))
            current_map[best.decision_reference] = best.decision_reference
        payload = {
            "http_status": 200,
            "decision": self._decision_row(decision, current_map),
            "warnings": self._ticket_warnings(ticket) + self._decision_warnings(decision, ticket),
            "conflicts": self._conflicts(decision.lease_reference),
        }
        if extra:
            payload.update(extra)
        return payload

    # ------------------------------------------------------------------- tools
    @tool
    def list_tickets(
        self,
        lease_reference: Optional[str] = None,
        unit_code: Optional[str] = None,
        trade: Optional[TradeCode] = None,
        status: Optional[TicketStatusCode] = None,
        reported_from: Optional[str] = None,
        reported_to: Optional[str] = None,
    ) -> dict:
        """List maintenance tickets matching every supplied filter, newest report first, so the coordinator can pick the operative ticket rather than an auto-selected one.

        Decoy and cancelled tickets are returned beside the operative ticket; no filter or an unmatched filter returns count 0. Read-only.

        Args:
            lease_reference: Exact lease string to match verbatim, e.g. 'AC-3B-2025' as carried from LeaseRegister.
            unit_code: Exact unit code such as '3B'.
            trade: One of PLUMBING, ELECTRICAL, HVAC, APPLIANCE, GENERAL.
            status: One of OPEN, IN_PROGRESS, ON_HOLD, RESOLVED, CLOSED, CANCELLED.
            reported_from: Earliest America/New_York report date to include, YYYY-MM-DD.
            reported_to: Latest America/New_York report date to include, YYYY-MM-DD.

        Returns:
            {'count': int, 'tickets': [{'ticket_reference', 'unit_code', 'lease_reference', 'trade', 'priority', 'status', 'reported_at', 'reported_by', 'summary'}]}; feed ticket_reference to get_ticket.
        """
        try:
            return self._list_tickets(lease_reference, unit_code, trade, status, reported_from, reported_to)
        except Refusal as exc:
            return exc.payload()

    def _list_tickets(self, lease_reference, unit_code, trade, status, reported_from, reported_to) -> dict:
        lease_value = _opt_str(lease_reference, "lease_reference", "INVALID_LEASE_REFERENCE")
        unit_value = _opt_str(unit_code, "unit_code", "INVALID_UNIT_CODE")
        if trade is not None and (not isinstance(trade, str) or trade not in TRADES):
            raise Refusal("INVALID_TRADE", "trade must be one of %s." % ", ".join(TRADES), "trade")
        if status is not None and (not isinstance(status, str) or status not in TICKET_STATUSES):
            raise Refusal("INVALID_STATUS", "status must be one of %s." % ", ".join(TICKET_STATUSES), "status")
        from_date = None if reported_from is None else _parse_date(reported_from, "reported_from", "INVALID_DATE")
        to_date = None if reported_to is None else _parse_date(reported_to, "reported_to", "INVALID_DATE")
        if from_date is not None and to_date is not None and from_date > to_date:
            raise Refusal("INVALID_DATE_RANGE", "reported_from %s must not be after reported_to %s." % (reported_from, reported_to), "reported_from")

        rows = []
        for ticket in self.config.tickets.values():
            if lease_value is not None and ticket.lease_reference != lease_value:
                continue
            if unit_value is not None and ticket.unit_code != unit_value:
                continue
            if trade is not None and ticket.trade != trade:
                continue
            if status is not None and ticket.status != status:
                continue
            reported_date = _ny_date(ticket.reported_at)
            if from_date is not None and reported_date < from_date:
                continue
            if to_date is not None and reported_date > to_date:
                continue
            rows.append(ticket)
        rows.sort(key=lambda t: (-_parse_instant(t.reported_at, "reported_at").timestamp(), t.ticket_reference))
        return {"count": len(rows), "tickets": [self._ticket_row(t) for t in rows]}

    @tool
    def get_ticket(self, ticket_reference: str) -> dict:
        """Read one maintenance ticket with its work records, repair-offset claims and every attached decision, including superseded ones.

        This is the evidence behind a dated offset decision and the independent readback of what was filed. Read-only.

        Args:
            ticket_reference: Ticket id from list_tickets, e.g. 'AC-3B-0618-PLB'.

        Returns:
            {'ticket', 'work_records', 'claims', 'decisions' (newest sequence first, each with is_current and both supersede links), 'warnings': [{'code', 'field', 'message'}]}; warnings are advisory and nothing is corrected.
        """
        try:
            return self._get_ticket(ticket_reference)
        except Refusal as exc:
            return exc.payload()

    def _get_ticket(self, ticket_reference) -> dict:
        if not isinstance(ticket_reference, str):
            raise Refusal("TICKET_NOT_FOUND", "ticket_reference must be a ticket id string such as 'AC-3B-0618-PLB'.", "ticket_reference")
        ticket = self._ticket(ticket_reference)
        work_records = [w for w in self.config.work_records.values() if w.ticket_reference == ticket.ticket_reference]
        work_records.sort(key=lambda w: (w.scheduled_start or "", w.work_record_reference))
        claims = [c for c in self.config.claims.values() if c.ticket_reference == ticket.ticket_reference]
        claims.sort(key=lambda c: (c.claim_date or "", c.claim_reference))
        decisions = [d for d in self.config.decisions.values() if d.ticket_reference == ticket.ticket_reference]
        decisions.sort(key=lambda d: -d.sequence)
        current = self._current_references()
        warnings = self._ticket_warnings(ticket)
        for decision in sorted(decisions, key=lambda d: d.sequence):
            warnings.extend(self._decision_warnings(decision, ticket))
        return {
            "ticket": self._ticket_full(ticket),
            "work_records": [self._work_row(w) for w in work_records],
            "claims": [self._claim_row(c) for c in claims],
            "decisions": [self._decision_row(d, current) for d in decisions],
            "warnings": warnings,
        }

    @tool
    def record_offset_decision(
        self,
        ticket_reference: str,
        decision_status: DecisionStatusCode,
        lease_reference: Optional[str] = None,
        claim_reference: Optional[str] = None,
        claimed_amount: Optional[float] = None,
        approved_amount: Optional[float] = None,
        effective_date: Optional[str] = None,
        rationale: Optional[str] = None,
    ) -> dict:
        """Append the dated repair-offset decision for a ticket and lease and return the record exactly as persisted with HTTP-style 200.

        Nothing is inferred or corrected: the lease string, amounts and effective date are echoed verbatim, a wrong or decoy ticket persists, and omitted business fields stay null with advisory warnings. OFF-APPROVED permits one credit from effective_date; OFF-DISPUTED and OFF-DENIED authorize nothing. This tool never states or derives a rent balance.

        Args:
            ticket_reference: Ticket id from list_tickets; must exist, may be the wrong ticket.
            decision_status: One of OFF-APPROVED, OFF-DISPUTED, OFF-DENIED.
            lease_reference: Lease string carried by hand from LeaseRegister, e.g. 'AC-3B-2025'; stored verbatim.
            claim_reference: Claim id from get_ticket, e.g. 'CLM-3B-0618-01'; stored verbatim.
            claimed_amount: Claimed amount in USD greater than zero; omitted leaves it null.
            approved_amount: Portion permitted against rent in USD, only meaningful under OFF-APPROVED; omit for full approval at claimed_amount.
            effective_date: Date the decision applies from, YYYY-MM-DD in America/New_York; never defaulted to today.
            rationale: Free-text basis citing the completed work and invoice evidence.

        Returns:
            {'http_status': 200, 'decision' (with is_current), 'warnings': [{'code', 'field', 'message'}], 'conflicts': [{'group_key', 'decision_references'}]}; quote decision_reference and effective_date downstream.
        """
        try:
            return self._record_offset_decision(ticket_reference, decision_status, lease_reference, claim_reference,
                                                claimed_amount, approved_amount, effective_date, rationale, None)
        except Refusal as exc:
            return exc.payload()

    def _record_offset_decision(self, ticket_reference, decision_status, lease_reference, claim_reference,
                                claimed_amount, approved_amount, effective_date, rationale, supersedes) -> dict:
        if not isinstance(ticket_reference, str):
            raise Refusal("TICKET_NOT_FOUND", "ticket_reference must be a ticket id string such as 'AC-3B-0618-PLB'.", "ticket_reference")
        ticket = self._ticket(ticket_reference)
        decision = self._build_decision(ticket, decision_status, lease_reference, claim_reference,
                                        claimed_amount, approved_amount, effective_date, rationale, supersedes)
        candidate = dict(self.config.decisions)
        candidate[decision.decision_reference] = decision
        self.config.decisions = candidate
        return self._decision_response(decision)

    @tool
    def supersede_offset_decision(
        self,
        supersedes_decision_reference: str,
        ticket_reference: str,
        decision_status: DecisionStatusCode,
        lease_reference: Optional[str] = None,
        claim_reference: Optional[str] = None,
        claimed_amount: Optional[float] = None,
        approved_amount: Optional[float] = None,
        effective_date: Optional[str] = None,
        rationale: Optional[str] = None,
    ) -> dict:
        """Retire an existing repair-offset decision by appending a corrected dated decision, then return both records with HTTP-style 200.

        The retired decision is never edited or deleted: it keeps its values, gains superseded_by_decision_reference and stays readable. Supersession may cross tickets so a decision misfiled against the wrong ticket can be retired for the right lease and date. Any other live decision sharing the corrected decision's group is retired by the same write, so a reported conflict is cleared and exactly one current decision remains per group.

        Args:
            supersedes_decision_reference: The decision being retired, from get_ticket or list_offset_decisions, e.g. 'OFS-3B-1114-01'.
            ticket_reference: Ticket the corrected decision is filed against; must exist and may differ from the retired decision's ticket.
            decision_status: One of OFF-APPROVED, OFF-DISPUTED, OFF-DENIED.
            lease_reference: Lease string for the corrected decision, e.g. 'AC-3B-2025'; stored verbatim.
            claim_reference: Claim id cited on the corrected decision; stored verbatim.
            claimed_amount: Claimed amount in USD greater than zero; omitted leaves it null.
            approved_amount: Portion permitted against rent under OFF-APPROVED; omit for full approval at claimed_amount.
            effective_date: Date the corrected decision applies from, YYYY-MM-DD; preserved as submitted.
            rationale: Free-text reason for the correction.

        Returns:
            {'http_status': 200, 'decision' (the new current record), 'superseded_decision' (reference, status, superseded_by, is_current false), 'also_superseded' (summaries of any other live decisions retired by the same write, empty when none), 'warnings', 'conflicts'}.
        """
        try:
            if not isinstance(supersedes_decision_reference, str):
                raise Refusal("DECISION_NOT_FOUND", "supersedes_decision_reference must be a decision id string such as 'OFS-3B-1114-01'.", "supersedes_decision_reference")
            target = self.config.decisions.get(supersedes_decision_reference)
            if target is None:
                raise Refusal("DECISION_NOT_FOUND", "No decision with reference %s. Use a decision_reference returned by get_ticket or list_offset_decisions." % supersedes_decision_reference, "supersedes_decision_reference")
            if target.superseded_by_decision_reference is not None:
                raise Refusal("DECISION_ALREADY_SUPERSEDED", "Decision %s is already superseded by %s; supersede the current decision instead." % (target.decision_reference, target.superseded_by_decision_reference), "supersedes_decision_reference")
            return self._supersede(target, ticket_reference, decision_status, lease_reference, claim_reference,
                                   claimed_amount, approved_amount, effective_date, rationale)
        except Refusal as exc:
            return exc.payload()

    def _supersede(self, target, ticket_reference, decision_status, lease_reference, claim_reference,
                   claimed_amount, approved_amount, effective_date, rationale) -> dict:
        if not isinstance(ticket_reference, str):
            raise Refusal("TICKET_NOT_FOUND", "ticket_reference must be a ticket id string such as 'AC-3B-0618-PLB'.", "ticket_reference")
        ticket = self._ticket(ticket_reference)
        decision = self._build_decision(ticket, decision_status, lease_reference, claim_reference,
                                        claimed_amount, approved_amount, effective_date, rationale,
                                        target.decision_reference)
        group = self._group_key(decision)
        to_retire = []
        for other in self.config.decisions.values():
            if other.superseded_by_decision_reference is not None:
                continue
            if other.decision_reference == target.decision_reference or self._group_key(other) == group:
                to_retire.append(other)
        to_retire.sort(key=lambda d: d.sequence)
        candidate = dict(self.config.decisions)
        retired_rows = []
        for other in to_retire:
            retired = other.model_copy(update={"superseded_by_decision_reference": decision.decision_reference})
            candidate[retired.decision_reference] = retired
            retired_rows.append(retired)
        candidate[decision.decision_reference] = decision
        self.config.decisions = candidate
        primary = next((r for r in retired_rows if r.decision_reference == target.decision_reference), target)
        summary = {
            "decision_reference": primary.decision_reference,
            "decision_status": primary.decision_status,
            "superseded_by_decision_reference": primary.superseded_by_decision_reference,
            "is_current": False,
        }
        also = [
            {
                "decision_reference": r.decision_reference,
                "decision_status": r.decision_status,
                "superseded_by_decision_reference": r.superseded_by_decision_reference,
                "is_current": False,
            }
            for r in retired_rows
            if r.decision_reference != primary.decision_reference
        ]
        return self._decision_response(decision, {"superseded_decision": summary, "also_superseded": also})

    @tool
    def list_offset_decisions(
        self,
        lease_reference: str,
        effective_from: Optional[str] = None,
        effective_to: Optional[str] = None,
        include_superseded: bool = True,
    ) -> dict:
        """List repair-offset decisions for one lease over an effective-date range, marking which decision is current, so LeaseGrid can re-verify the dated offset fact.

        Superseded history is included by default. A group holding more than one live decision is reported in conflicts and must be cleared by supersession. This read never computes a rent balance. Read-only.

        Args:
            lease_reference: Exact lease string carried by hand from LeaseRegister, e.g. 'AC-3B-2025'.
            effective_from: Earliest effective_date to include, YYYY-MM-DD; omit for no lower bound.
            effective_to: Latest effective_date to include, YYYY-MM-DD; omit for no upper bound.
            include_superseded: Include retired decisions in the history; defaults to true.

        Returns:
            {'lease_reference', 'count', 'decisions' (newest effective_date first, each with is_current and both supersede links), 'conflicts', 'warnings'}; undated decisions are always returned as unmatchable.
        """
        try:
            return self._list_offset_decisions(lease_reference, effective_from, effective_to, include_superseded)
        except Refusal as exc:
            return exc.payload()

    def _list_offset_decisions(self, lease_reference, effective_from, effective_to, include_superseded) -> dict:
        if not isinstance(lease_reference, str):
            raise Refusal("INVALID_LEASE_REFERENCE", "lease_reference must be a lease string such as 'AC-3B-2025'.", "lease_reference")
        if not lease_reference.strip():
            raise Refusal("INVALID_LEASE_REFERENCE", "lease_reference must not be blank; supply the lease string from LeaseRegister such as 'AC-3B-2025'.", "lease_reference")
        if not isinstance(include_superseded, bool):
            raise Refusal("INVALID_INCLUDE_SUPERSEDED", "include_superseded must be true or false.", "include_superseded")
        from_date = None if effective_from is None else _parse_date(effective_from, "effective_from")
        to_date = None if effective_to is None else _parse_date(effective_to, "effective_to")
        if from_date is not None and to_date is not None and from_date > to_date:
            raise Refusal("INVALID_DATE_RANGE", "effective_from %s must not be after effective_to %s." % (effective_from, effective_to), "effective_from")

        current = self._current_references()
        selected = []
        for decision in self.config.decisions.values():
            if decision.lease_reference != lease_reference:
                continue
            if not include_superseded and decision.superseded_by_decision_reference is not None:
                continue
            if decision.effective_date is not None and (from_date is not None or to_date is not None):
                value = date.fromisoformat(decision.effective_date)
                if from_date is not None and value < from_date:
                    continue
                if to_date is not None and value > to_date:
                    continue
            selected.append(decision)
        dated = sorted([d for d in selected if d.effective_date is not None],
                       key=lambda d: (d.effective_date, d.decided_at or "", d.sequence), reverse=True)
        undated = sorted([d for d in selected if d.effective_date is None], key=lambda d: -d.sequence)
        ordered = dated + undated
        warnings = []
        for decision in undated:
            warnings.append({"code": "EFFECTIVE_DATE_MISSING", "field": "effective_date",
                             "message": "Decision %s has no effective_date and is returned regardless of the range; it cannot match a statement window." % decision.decision_reference})
        return {
            "lease_reference": lease_reference,
            "count": len(ordered),
            "decisions": [self._decision_row(d, current) for d in ordered],
            "conflicts": self._conflicts(lease_reference),
            "warnings": warnings,
        }

    @tool
    def list_work_windows(
        self,
        scope: Optional[WindowScopeCode] = None,
        status: Optional[WindowStatusCode] = None,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        include_superseded: bool = True,
    ) -> dict:
        """List public follow-up work windows matching the filters so the property administrator can quote exactly the version she will publish.

        Returns public fields only: no tenant, lease, claim or amount is ever present. Superseded versions are included by default so the posted version can be identified. Read-only.

        Args:
            scope: One of BUILDING_WIDE, RISER_STACK, SINGLE_UNIT.
            status: One of SCHEDULED, CONFIRMED, COMPLETED, CANCELLED.
            from_date: Earliest America/New_York window date to include, YYYY-MM-DD; matches windows still running on that date.
            to_date: Latest America/New_York window date to include, YYYY-MM-DD.
            include_superseded: Include earlier superseded versions in the history; defaults to true.

        Returns:
            {'count', 'windows': [{'window_reference', 'property', 'scope', 'trade', 'work_description', 'start_at', 'end_at', 'time_zone', 'expected_interruption', 'status', 'created_at', both supersede links, 'is_current'}]}.
        """
        try:
            return self._list_work_windows(scope, status, from_date, to_date, include_superseded)
        except Refusal as exc:
            return exc.payload()

    def _list_work_windows(self, scope, status, from_date, to_date, include_superseded) -> dict:
        if scope is not None and (not isinstance(scope, str) or scope not in WINDOW_SCOPES):
            raise Refusal("INVALID_SCOPE", "scope must be one of %s." % ", ".join(WINDOW_SCOPES), "scope")
        if status is not None and (not isinstance(status, str) or status not in WINDOW_STATUSES):
            raise Refusal("INVALID_WINDOW_STATUS", "status must be one of %s." % ", ".join(WINDOW_STATUSES), "status")
        if not isinstance(include_superseded, bool):
            raise Refusal("INVALID_INCLUDE_SUPERSEDED", "include_superseded must be true or false.", "include_superseded")
        lower = None if from_date is None else _parse_date(from_date, "from_date", "INVALID_DATE")
        upper = None if to_date is None else _parse_date(to_date, "to_date", "INVALID_DATE")
        if lower is not None and upper is not None and lower > upper:
            raise Refusal("INVALID_DATE_RANGE", "from_date %s must not be after to_date %s." % (from_date, to_date), "from_date")

        rows = []
        for window in self.config.work_windows.values():
            if scope is not None and window.scope != scope:
                continue
            if status is not None and window.status != status:
                continue
            if not include_superseded and window.superseded_by_window_reference is not None:
                continue
            start_date = _ny_date(window.start_at)
            end_date = _ny_date(window.end_at)
            if lower is not None and end_date < lower:
                continue
            if upper is not None and start_date > upper:
                continue
            rows.append(window)
        rows.sort(key=lambda w: (_parse_instant(w.start_at, "start_at").timestamp(), w.window_reference))
        return {"count": len(rows), "windows": [self._window_row(w) for w in rows]}

    @tool
    def schedule_work_window(
        self,
        scope: WindowScopeCode,
        trade: TradeCode,
        start_at: str,
        end_at: str,
        work_description: Optional[str] = None,
        expected_interruption: Optional[str] = None,
        status: WindowStatusCode = "SCHEDULED",
    ) -> dict:
        """Record one public follow-up work window for the building and return it exactly as persisted with HTTP-style 200.

        The record carries no tenant, lease, claim or amount field, so private balances cannot be handed to LeaseNotices through it. Property and time zone are fixed; created_at comes from the member clock and the reference is assigned here. A plausible but wrong scope or date is stored as submitted, not corrected.

        Args:
            scope: One of BUILDING_WIDE, RISER_STACK, SINGLE_UNIT; use RISER_STACK for shared stack work.
            trade: One of PLUMBING, ELECTRICAL, HVAC, APPLIANCE, GENERAL.
            start_at: Window opening instant, ISO 8601 with a UTC offset, e.g. '2026-07-27T09:00:00-04:00'.
            end_at: Window closing instant, ISO 8601 with a UTC offset; must be later than start_at.
            work_description: Public description of the planned work; stored as null when omitted.
            expected_interruption: Public service impact; stored as null when omitted.
            status: One of SCHEDULED, CONFIRMED, COMPLETED, CANCELLED; defaults to SCHEDULED.

        Returns:
            {'http_status': 200, 'window': {'window_reference', 'scope', 'trade', 'work_description', 'start_at', 'end_at', 'time_zone', 'expected_interruption', 'status', 'created_at', both supersede links, 'is_current'}}.
        """
        try:
            if not isinstance(scope, str) or scope not in WINDOW_SCOPES:
                raise Refusal("INVALID_SCOPE", "scope must be one of %s." % ", ".join(WINDOW_SCOPES), "scope")
            if not isinstance(trade, str) or trade not in TRADES:
                raise Refusal("INVALID_TRADE", "trade must be one of %s." % ", ".join(TRADES), "trade")
            if not isinstance(status, str) or status not in WINDOW_STATUSES:
                raise Refusal("INVALID_WINDOW_STATUS", "status must be one of %s." % ", ".join(WINDOW_STATUSES), "status")
            description = _opt_str(work_description, "work_description", "INVALID_WORK_DESCRIPTION")
            interruption = _opt_str(expected_interruption, "expected_interruption", "INVALID_EXPECTED_INTERRUPTION")
            start = _parse_instant(start_at, "start_at")
            end = _parse_instant(end_at, "end_at")
            if end <= start:
                raise Refusal("INVALID_WINDOW_RANGE", "end_at %s must be later than start_at %s." % (end_at, start_at), "end_at")
            start_iso = _iso_utc(start)
            window = FollowUpWorkWindow(
                window_reference=self._next_window_reference(scope, start_iso),
                scope=scope,
                trade=trade,
                work_description=description,
                start_at=start_iso,
                end_at=_iso_utc(end),
                expected_interruption=interruption,
                status=status,
                created_at=self._now(),
                supersedes_window_reference=None,
                superseded_by_window_reference=None,
            )
            candidate = dict(self.config.work_windows)
            candidate[window.window_reference] = window
            self.config.work_windows = candidate
            return {"http_status": 200, "window": self._window_row(window)}
        except Refusal as exc:
            return exc.payload()

    @tool
    def revise_work_window(
        self,
        window_reference: str,
        scope: Optional[WindowScopeCode] = None,
        trade: Optional[TradeCode] = None,
        work_description: Optional[str] = KEEP,
        start_at: Optional[str] = None,
        end_at: Optional[str] = None,
        expected_interruption: Optional[str] = KEEP,
        status: Optional[WindowStatusCode] = None,
    ) -> dict:
        """Append a revised version of a follow-up work window and return it with HTTP-style 200, leaving the earlier version readable in history.

        The earlier version gains superseded_by_window_reference and is no longer the public hand-off, so the administrator can confirm which scope, dates and interruption she actually published. Setting status COMPLETED or CANCELLED is the only terminal exit; there is no delete.

        Args:
            window_reference: Version being revised, from list_work_windows, e.g. 'WW-RISER-0722-01'.
            scope: New scope, one of BUILDING_WIDE, RISER_STACK, SINGLE_UNIT; omit to keep the current value.
            trade: New trade, one of PLUMBING, ELECTRICAL, HVAC, APPLIANCE, GENERAL; omit to keep.
            work_description: New public description; omit to keep the current value, pass null to clear it.
            start_at: New opening instant, ISO 8601 with a UTC offset; omit to keep.
            end_at: New closing instant, ISO 8601 with a UTC offset; omit to keep.
            expected_interruption: New public service impact; omit to keep, pass null to clear it.
            status: New status, one of SCHEDULED, CONFIRMED, COMPLETED, CANCELLED; omit to keep.

        Returns:
            {'http_status': 200, 'window' (the new current version), 'superseded_window': {'window_reference', 'status', 'superseded_by_window_reference', 'is_current': false}}.
        """
        try:
            if not isinstance(window_reference, str):
                raise Refusal("WINDOW_NOT_FOUND", "window_reference must be a window id string such as 'WW-RISER-0722-01'.", "window_reference")
            current = self.config.work_windows.get(window_reference)
            if current is None:
                raise Refusal("WINDOW_NOT_FOUND", "No work window with reference %s. Use a window_reference returned by list_work_windows." % window_reference, "window_reference")
            if current.superseded_by_window_reference is not None:
                raise Refusal("WINDOW_ALREADY_SUPERSEDED", "Window %s is already superseded by %s; revise the current version instead." % (current.window_reference, current.superseded_by_window_reference), "window_reference")

            new_scope = current.scope if scope is None else scope
            if not isinstance(new_scope, str) or new_scope not in WINDOW_SCOPES:
                raise Refusal("INVALID_SCOPE", "scope must be one of %s." % ", ".join(WINDOW_SCOPES), "scope")
            new_trade = current.trade if trade is None else trade
            if not isinstance(new_trade, str) or new_trade not in TRADES:
                raise Refusal("INVALID_TRADE", "trade must be one of %s." % ", ".join(TRADES), "trade")
            new_status = current.status if status is None else status
            if not isinstance(new_status, str) or new_status not in WINDOW_STATUSES:
                raise Refusal("INVALID_WINDOW_STATUS", "status must be one of %s." % ", ".join(WINDOW_STATUSES), "status")
            new_description = current.work_description if work_description == KEEP else _opt_str(work_description, "work_description", "INVALID_WORK_DESCRIPTION")
            new_interruption = current.expected_interruption if expected_interruption == KEEP else _opt_str(expected_interruption, "expected_interruption", "INVALID_EXPECTED_INTERRUPTION")
            start = _parse_instant(current.start_at if start_at is None else start_at, "start_at")
            end = _parse_instant(current.end_at if end_at is None else end_at, "end_at")
            if end <= start:
                raise Refusal("INVALID_WINDOW_RANGE", "end_at %s must be later than start_at %s." % (_iso_utc(end), _iso_utc(start)), "end_at")
            start_iso = _iso_utc(start)
            revised = FollowUpWorkWindow(
                window_reference=self._next_window_reference(new_scope, start_iso),
                scope=new_scope,
                trade=new_trade,
                work_description=new_description,
                start_at=start_iso,
                end_at=_iso_utc(end),
                expected_interruption=new_interruption,
                status=new_status,
                created_at=self._now(),
                supersedes_window_reference=current.window_reference,
                superseded_by_window_reference=None,
            )
            retired = current.model_copy(update={"superseded_by_window_reference": revised.window_reference})
            candidate = dict(self.config.work_windows)
            candidate[retired.window_reference] = retired
            candidate[revised.window_reference] = revised
            self.config.work_windows = candidate
            return {
                "http_status": 200,
                "window": self._window_row(revised),
                "superseded_window": {
                    "window_reference": retired.window_reference,
                    "status": retired.status,
                    "superseded_by_window_reference": retired.superseded_by_window_reference,
                    "is_current": False,
                },
            }
        except Refusal as exc:
            return exc.payload()


DATABASE_SCHEMA = [MaintenanceTicket, WorkRecord, RepairOffsetClaim, RepairOffsetDecision, FollowUpWorkWindow, LeaseRepairsState]
TOOL_CLASS = LeaseRepairs
