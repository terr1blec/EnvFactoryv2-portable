"""GrantLedger member environment for GrantExpenseHub.

Sponsored-award accounting ledger for Northbridge Research Institute's Office of
Sponsored Programs. Owns awards, category budgets, reconciliation cases, postings,
reversals and the append-only ledger event log.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

CATEGORIES = ("Travel", "Lab Supplies", "Conference Registration")
INSTITUTION = "Northbridge Research Institute, Office of Sponsored Programs"
ACTOR = "Grants Accountant, Office of Sponsored Programs"
BREAKDOWN_KEYS = ("over_limit", "rejected", "incomplete", "pending", "cancelled")
AWARD_STATUSES = ("ACTIVE", "SUSPENDED", "CLOSED")
CASE_STATUSES = ("OPEN", "POSTED", "REVERSED")
EVENT_TYPES = ("POSTING", "REVERSAL")

CategoryLiteral = Literal["Travel", "Lab Supplies", "Conference Registration"]


# ---------------------------------------------------------------------------
# money helpers: all arithmetic happens in integer USD cents
# ---------------------------------------------------------------------------

def _to_cents(value: Any) -> Optional[int]:
    """Return integer USD cents for a JSON number, or None when not a cent amount."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    dec = Decimal(str(value))
    scaled = dec * 100
    if scaled != scaled.to_integral_value():
        return None
    cents = int(scaled)
    if abs(cents) > 10 ** 12:
        return None
    return cents


def _amt(cents: int) -> float:
    """Render integer cents as a JSON-compatible USD amount."""
    return float(Decimal(cents) / Decimal(100))


def _parse_iso_date(value: Any) -> Optional[date]:
    if not isinstance(value, str) or len(value) != 10:
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.isoformat() == value else None


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------

class CategoryBudgetLine(BaseModel):
    category: CategoryLiteral = Field(description="Expense category line on the award.")
    budget_amount: float = Field(ge=0, description="Awarded budget for the category in USD.")
    posted_amount: float = Field(ge=0, description="USD already charged by live postings.")
    encumbered_amount: float = Field(ge=0, description="USD reserved but not yet posted (seed reference data).")


class Award(BaseModel):
    award_number: str = Field(description="Ledger key for the award, e.g. AF-2026-0417.")
    title: str = Field(description="Award title.")
    sponsor: str = Field(description="Funding organization.")
    institution: str = Field(default=INSTITUTION, description="Holding institution office.")
    principal_investigator: str = Field(description="Investigator name as displayed.")
    department: str = Field(description="Investigator's department.")
    status: Literal["ACTIVE", "SUSPENDED", "CLOSED"] = Field(description="Only ACTIVE awards may receive a posting.")
    period_of_performance_start: str = Field(description="Inclusive first chargeable business date (ISO).")
    period_of_performance_end: str = Field(description="Inclusive last chargeable business date (ISO).")
    currency: Literal["USD"] = Field(default="USD", description="Always USD.")
    category_budget_lines: Dict[str, CategoryBudgetLine] = Field(
        default_factory=dict, description="Budget lines keyed by category."
    )


class ReconciliationCase(BaseModel):
    claim_reference: str = Field(description="Claim identifier, e.g. EXP-2026-06-014.")
    award_number: str = Field(description="Award the case is scoped to.")
    principal_investigator: str = Field(description="Investigator on the claim.")
    submitter: str = Field(description="Person who submitted the claim (display only).")
    expense_period_start: str = Field(description="Inclusive first expense business date (ISO).")
    expense_period_end: str = Field(description="Inclusive last expense business date (ISO).")
    reconciliation_due_date: str = Field(description="Business date the reconciliation is due (ISO).")
    status: Literal["OPEN", "POSTED", "REVERSED"] = Field(default="OPEN", description="Case lifecycle status.")


class CategoryAmount(BaseModel):
    category: CategoryLiteral = Field(description="Approved expense category.")
    approved_amount: float = Field(gt=0, description="Approved USD amount, greater than zero.")


class BalanceLine(BaseModel):
    category: CategoryLiteral = Field(description="Expense category.")
    available_amount: float = Field(description="Available balance in USD for that category.")


class CategoryDelta(BaseModel):
    category: CategoryLiteral = Field(description="Expense category.")
    delta: float = Field(description="Signed change to available balance; negative when posted.")


class ReconciliationPosting(BaseModel):
    posting_reference: str = Field(description="Ledger-issued posting identifier, e.g. LGP-2026-0004.")
    claim_reference: str = Field(description="Claim the posting settles.")
    award_number: str = Field(description="Award charged.")
    expense_period_start: str = Field(description="Expense window start copied from the case.")
    expense_period_end: str = Field(description="Expense window end copied from the case.")
    category_amounts: List[CategoryAmount] = Field(default_factory=list, description="Approved lines actually posted.")
    approved_total: float = Field(ge=0, description="USD total of the approved lines.")
    excluded_total: float = Field(ge=0, description="USD claim value deliberately not posted.")
    excluded_breakdown: Optional[Dict[str, float]] = Field(
        default=None, description="Optional caller-supplied reason split, stored verbatim."
    )
    balances_before: List[BalanceLine] = Field(default_factory=list, description="Available balances before the post.")
    balances_after: List[BalanceLine] = Field(default_factory=list, description="Available balances after the post.")
    status: Literal["POSTED", "REVERSED"] = Field(default="POSTED", description="Posting lifecycle status.")
    posted_at: str = Field(description="Server-assigned ISO-8601 posting timestamp.")
    posted_by: str = Field(default=ACTOR, description="Server-assigned operator attribution.")
    evidence_references: List[str] = Field(default_factory=list, description="Opaque audit strings.")
    reversal_reference: Optional[str] = Field(default=None, description="Ledger-issued reversal identifier.")
    reversed_at: Optional[str] = Field(default=None, description="Server-assigned reversal timestamp.")
    reversed_by: Optional[str] = Field(default=None, description="Server-assigned reversal attribution.")
    reversal_reason: Optional[str] = Field(default=None, description="Caller-supplied reversal justification.")


class LedgerEvent(BaseModel):
    event_id: str = Field(description="Ledger-issued sequential event identifier, e.g. LEV-000004.")
    event_type: Literal["POSTING", "REVERSAL"] = Field(description="Audit discriminator.")
    posting_reference: str = Field(description="Posting the event belongs to.")
    reversal_reference: Optional[str] = Field(default=None, description="Reversal identifier for REVERSAL events.")
    claim_reference: str = Field(description="Claim settled by the event.")
    award_number: str = Field(description="Award whose balances moved.")
    actor: str = Field(default=ACTOR, description="Server-assigned operator attribution.")
    occurred_at: str = Field(description="Server-assigned ISO-8601 timestamp.")
    category_deltas: List[CategoryDelta] = Field(default_factory=list, description="Signed available-balance changes.")
    balances_after: List[BalanceLine] = Field(default_factory=list, description="Post-event available balances.")


# ---------------------------------------------------------------------------
# opening fixtures (shared dated opening state: 2026-07-20T14:00:00+00:00)
# ---------------------------------------------------------------------------

def _line(category: str, budget: float, posted: float, encumbered: float = 0.0) -> CategoryBudgetLine:
    return CategoryBudgetLine(
        category=category,
        budget_amount=budget,
        posted_amount=posted,
        encumbered_amount=encumbered,
    )


def _seed_awards() -> Dict[str, Award]:
    return {
        "AF-2026-0417": Award(
            award_number="AF-2026-0417",
            title="Adaptive Polymer Interfaces for Structural Composites",
            sponsor="Alder Science Foundation",
            principal_investigator="Dr. Maya Chen",
            department="Materials Science",
            status="ACTIVE",
            period_of_performance_start="2025-07-01",
            period_of_performance_end="2027-06-30",
            category_budget_lines={
                "Travel": _line("Travel", 5000.00, 2587.40),
                "Lab Supplies": _line("Lab Supplies", 6000.00, 3245.00),
                "Conference Registration": _line("Conference Registration", 2600.00, 1300.00),
            },
        ),
        "AF-2025-0311": Award(
            award_number="AF-2025-0311",
            title="Mesoscale Characterization of Composite Laminates",
            sponsor="Alder Science Foundation",
            principal_investigator="Dr. Maya Chen",
            department="Materials Science",
            status="ACTIVE",
            period_of_performance_start="2025-01-01",
            period_of_performance_end="2026-12-31",
            category_budget_lines={
                "Travel": _line("Travel", 1800.00, 400.00),
                "Lab Supplies": _line("Lab Supplies", 900.00, 100.00),
                "Conference Registration": _line("Conference Registration", 650.00, 0.00),
            },
        ),
        "AF-2024-0088": Award(
            award_number="AF-2024-0088",
            title="Thermal Barrier Coating Durability Under Cyclic Loading",
            sponsor="Halden Trust",
            principal_investigator="Dr. Maya Chen",
            department="Materials Science",
            status="CLOSED",
            period_of_performance_start="2023-09-01",
            period_of_performance_end="2026-03-31",
            category_budget_lines={
                "Travel": _line("Travel", 900.00, 600.00),
                "Lab Supplies": _line("Lab Supplies", 1200.00, 800.00),
                "Conference Registration": _line("Conference Registration", 500.00, 300.00),
            },
        ),
        "AF-2026-0455": Award(
            award_number="AF-2026-0455",
            title="Biofilm Mechanics in Microfluidic Environments",
            sponsor="Coyne Biology Fund",
            principal_investigator="Priya Raman",
            department="Molecular Biology",
            status="ACTIVE",
            period_of_performance_start="2026-01-01",
            period_of_performance_end="2027-12-31",
            category_budget_lines={
                "Travel": _line("Travel", 1200.00, 200.00),
                "Lab Supplies": _line("Lab Supplies", 2000.00, 500.00),
            },
        ),
        "AF-2025-0207": Award(
            award_number="AF-2025-0207",
            title="Catalytic Conversion of Biomass Intermediates",
            sponsor="Alder Science Foundation",
            principal_investigator="Tomas Alvarez",
            department="Chemical Engineering",
            status="SUSPENDED",
            period_of_performance_start="2025-04-01",
            period_of_performance_end="2028-03-31",
            category_budget_lines={
                "Travel": _line("Travel", 800.00, 300.00),
                "Lab Supplies": _line("Lab Supplies", 1500.00, 400.00),
            },
        ),
    }


def _seed_cases() -> Dict[str, ReconciliationCase]:
    return {
        "EXP-2026-03-002": ReconciliationCase(
            claim_reference="EXP-2026-03-002",
            award_number="AF-2026-0417",
            principal_investigator="Dr. Maya Chen",
            submitter="Jordan Ellis",
            expense_period_start="2026-03-01",
            expense_period_end="2026-03-31",
            reconciliation_due_date="2026-04-24",
            status="POSTED",
        ),
        "EXP-2026-04-003": ReconciliationCase(
            claim_reference="EXP-2026-04-003",
            award_number="AF-2026-0417",
            principal_investigator="Dr. Maya Chen",
            submitter="Jordan Ellis",
            expense_period_start="2026-04-01",
            expense_period_end="2026-04-30",
            reconciliation_due_date="2026-05-22",
            status="POSTED",
        ),
        "EXP-2026-05-009": ReconciliationCase(
            claim_reference="EXP-2026-05-009",
            award_number="AF-2026-0417",
            principal_investigator="Dr. Maya Chen",
            submitter="Jordan Ellis",
            expense_period_start="2026-05-01",
            expense_period_end="2026-05-31",
            reconciliation_due_date="2026-06-24",
            status="POSTED",
        ),
        "EXP-2026-06-014": ReconciliationCase(
            claim_reference="EXP-2026-06-014",
            award_number="AF-2026-0417",
            principal_investigator="Dr. Maya Chen",
            submitter="Jordan Ellis",
            expense_period_start="2026-06-01",
            expense_period_end="2026-06-30",
            reconciliation_due_date="2026-07-24",
            status="OPEN",
        ),
        "EXP-2026-06-021": ReconciliationCase(
            claim_reference="EXP-2026-06-021",
            award_number="AF-2025-0311",
            principal_investigator="Dr. Maya Chen",
            submitter="Jordan Ellis",
            expense_period_start="2026-06-05",
            expense_period_end="2026-06-25",
            reconciliation_due_date="2026-07-22",
            status="OPEN",
        ),
        "EXP-2026-07-040": ReconciliationCase(
            claim_reference="EXP-2026-07-040",
            award_number="AF-2026-0417",
            principal_investigator="Dr. Maya Chen",
            submitter="Jordan Ellis",
            expense_period_start="2026-07-01",
            expense_period_end="2026-07-31",
            reconciliation_due_date="2026-08-21",
            status="OPEN",
        ),
        "EXP-2025-11-033": ReconciliationCase(
            claim_reference="EXP-2025-11-033",
            award_number="AF-2025-0311",
            principal_investigator="Dr. Maya Chen",
            submitter="Andres Whitfield",
            expense_period_start="2024-11-01",
            expense_period_end="2024-11-30",
            reconciliation_due_date="2024-12-20",
            status="OPEN",
        ),
        "EXP-2026-06-030": ReconciliationCase(
            claim_reference="EXP-2026-06-030",
            award_number="AF-2025-0207",
            principal_investigator="Tomas Alvarez",
            submitter="Renata Duval",
            expense_period_start="2026-06-01",
            expense_period_end="2026-06-30",
            reconciliation_due_date="2026-07-24",
            status="OPEN",
        ),
    }


def _seed_postings() -> Dict[str, ReconciliationPosting]:
    return {
        "LGP-2026-0001": ReconciliationPosting(
            posting_reference="LGP-2026-0001",
            claim_reference="EXP-2026-03-002",
            award_number="AF-2026-0417",
            expense_period_start="2026-03-01",
            expense_period_end="2026-03-31",
            category_amounts=[CategoryAmount(category="Conference Registration", approved_amount=1300.00)],
            approved_total=1300.00,
            excluded_total=0.00,
            balances_before=[BalanceLine(category="Conference Registration", available_amount=2600.00)],
            balances_after=[BalanceLine(category="Conference Registration", available_amount=1300.00)],
            status="POSTED",
            posted_at="2026-03-24T18:00:00+00:00",
            posted_by=ACTOR,
        ),
        "LGP-2026-0002": ReconciliationPosting(
            posting_reference="LGP-2026-0002",
            claim_reference="EXP-2026-04-003",
            award_number="AF-2026-0417",
            expense_period_start="2026-04-01",
            expense_period_end="2026-04-30",
            category_amounts=[CategoryAmount(category="Travel", approved_amount=1500.00)],
            approved_total=1500.00,
            excluded_total=0.00,
            balances_before=[BalanceLine(category="Travel", available_amount=5000.00)],
            balances_after=[BalanceLine(category="Travel", available_amount=3500.00)],
            status="POSTED",
            posted_at="2026-05-22T19:30:00+00:00",
            posted_by=ACTOR,
        ),
        "LGP-2026-0003": ReconciliationPosting(
            posting_reference="LGP-2026-0003",
            claim_reference="EXP-2026-05-009",
            award_number="AF-2026-0417",
            expense_period_start="2026-05-01",
            expense_period_end="2026-05-31",
            category_amounts=[
                CategoryAmount(category="Travel", approved_amount=1087.40),
                CategoryAmount(category="Lab Supplies", approved_amount=3245.00),
            ],
            approved_total=4332.40,
            excluded_total=0.00,
            balances_before=[
                BalanceLine(category="Travel", available_amount=3500.00),
                BalanceLine(category="Lab Supplies", available_amount=6000.00),
            ],
            balances_after=[
                BalanceLine(category="Travel", available_amount=2412.60),
                BalanceLine(category="Lab Supplies", available_amount=2755.00),
            ],
            status="POSTED",
            posted_at="2026-06-24T18:00:00+00:00",
            posted_by=ACTOR,
        ),
    }


def _seed_events() -> Dict[str, LedgerEvent]:
    return {
        "LEV-000001": LedgerEvent(
            event_id="LEV-000001",
            event_type="POSTING",
            posting_reference="LGP-2026-0001",
            claim_reference="EXP-2026-03-002",
            award_number="AF-2026-0417",
            actor=ACTOR,
            occurred_at="2026-03-24T18:00:00+00:00",
            category_deltas=[CategoryDelta(category="Conference Registration", delta=-1300.00)],
            balances_after=[BalanceLine(category="Conference Registration", available_amount=1300.00)],
        ),
        "LEV-000002": LedgerEvent(
            event_id="LEV-000002",
            event_type="POSTING",
            posting_reference="LGP-2026-0002",
            claim_reference="EXP-2026-04-003",
            award_number="AF-2026-0417",
            actor=ACTOR,
            occurred_at="2026-05-22T19:30:00+00:00",
            category_deltas=[CategoryDelta(category="Travel", delta=-1500.00)],
            balances_after=[BalanceLine(category="Travel", available_amount=3500.00)],
        ),
        "LEV-000003": LedgerEvent(
            event_id="LEV-000003",
            event_type="POSTING",
            posting_reference="LGP-2026-0003",
            claim_reference="EXP-2026-05-009",
            award_number="AF-2026-0417",
            actor=ACTOR,
            occurred_at="2026-06-24T18:00:00+00:00",
            category_deltas=[
                CategoryDelta(category="Travel", delta=-1087.40),
                CategoryDelta(category="Lab Supplies", delta=-3245.00),
            ],
            balances_after=[
                BalanceLine(category="Travel", available_amount=2412.60),
                BalanceLine(category="Lab Supplies", available_amount=2755.00),
            ],
        ),
    }


class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Server clock (ISO-8601).")
    time_zone: str = Field(default="America/New_York", description="Business-date time zone.")
    awards: Dict[str, Award] = Field(default_factory=_seed_awards, description="Awards keyed by award_number.")
    cases: Dict[str, ReconciliationCase] = Field(
        default_factory=_seed_cases, description="Reconciliation cases keyed by claim_reference."
    )
    postings: Dict[str, ReconciliationPosting] = Field(
        default_factory=_seed_postings, description="Postings keyed by posting_reference."
    )
    events: Dict[str, LedgerEvent] = Field(default_factory=_seed_events, description="Events keyed by event_id.")
    posting_seq: int = Field(default=3, description="Last issued posting sequence number.")
    reversal_seq: int = Field(default=0, description="Last issued reversal sequence number.")
    event_seq: int = Field(default=3, description="Last issued ledger event sequence number.")


DATABASE_SCHEMA = [
    CategoryBudgetLine,
    Award,
    ReconciliationCase,
    CategoryAmount,
    BalanceLine,
    CategoryDelta,
    ReconciliationPosting,
    LedgerEvent,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/current_time",
        "/awards",
        "/cases",
        "/postings",
        "/events",
        "/posting_seq",
        "/reversal_seq",
        "/event_seq",
    ],
    "advance": ["/current_time"],
    "protected": [
        "/awards/*/award_number",
        "/cases/*/claim_reference",
        "/postings/*/posting_reference",
        "/events/*/event_id",
    ],
    "collections": {
        "/awards": {"key": "award_number"},
        "/cases": {"key": "claim_reference"},
        "/postings": {
            "key": "posting_reference",
            "counter": "/posting_seq",
            "counter_prefix": "LGP-2026-",
            "counter_base": 10,
            "counter_offset": 0,
        },
        "/events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_prefix": "LEV-",
            "counter_base": 10,
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of the ledger state."""
    awards = after.get("awards") or {}
    cases = after.get("cases") or {}
    postings = after.get("postings") or {}
    events = after.get("events") or {}

    for key, award in awards.items():
        if award.get("award_number") != key:
            raise ValueError(
                f"award row {key!r} must store award_number {key!r}, got {award.get('award_number')!r}"
            )
        for cat, line in (award.get("category_budget_lines") or {}).items():
            if cat not in CATEGORIES:
                raise ValueError(
                    f"award {key} budget line {cat!r} is not a shared category; accepted values are {list(CATEGORIES)}"
                )
            if line.get("category") != cat:
                raise ValueError(
                    f"award {key} budget line {cat} must store category {cat!r}, got {line.get('category')!r}"
                )
            budget = _to_cents(line.get("budget_amount"))
            posted = _to_cents(line.get("posted_amount"))
            encumbered = _to_cents(line.get("encumbered_amount"))
            if budget is None or posted is None or encumbered is None:
                raise ValueError(
                    f"award {key} line {cat} amounts must be USD numbers with at most two decimals"
                )
            if budget - posted - encumbered < 0:
                raise ValueError(
                    f"award {key} line {cat} available would be negative: budget {_amt(budget)}, "
                    f"posted {_amt(posted)}, encumbered {_amt(encumbered)}; posted_amount must not exceed "
                    f"budget_amount - encumbered_amount ({_amt(budget - encumbered)})"
                )

    for key, case in cases.items():
        if case.get("claim_reference") != key:
            raise ValueError(
                f"case row {key!r} must store claim_reference {key!r}, got {case.get('claim_reference')!r}"
            )
        if case.get("award_number") not in awards:
            raise ValueError(
                f"case {key} references award {case.get('award_number')!r}; accepted values are existing "
                f"awards {sorted(awards)}"
            )
        start = _parse_iso_date(case.get("expense_period_start"))
        end = _parse_iso_date(case.get("expense_period_end"))
        due = _parse_iso_date(case.get("reconciliation_due_date"))
        if start is None or end is None or due is None:
            raise ValueError(f"case {key} dates must be YYYY-MM-DD business dates")
        if start > end:
            raise ValueError(
                f"case {key} expense_period_start {start.isoformat()} must not be after expense_period_end "
                f"{end.isoformat()}"
            )

    live: Dict[str, str] = {}
    for ref, posting in postings.items():
        if posting.get("posting_reference") != ref:
            raise ValueError(
                f"posting row {ref!r} must store posting_reference {ref!r}, got "
                f"{posting.get('posting_reference')!r}"
            )
        claim = posting.get("claim_reference")
        case = cases.get(claim)
        if case is None:
            raise ValueError(
                f"posting {ref} references claim {claim!r}; accepted values are existing cases {sorted(cases)}"
            )
        if posting.get("award_number") != case.get("award_number"):
            raise ValueError(
                f"posting {ref} award_number {posting.get('award_number')!r} must match case {claim} "
                f"award_number {case.get('award_number')!r}"
            )
        if posting.get("status") == "POSTED":
            if claim in live:
                raise ValueError(
                    f"claim {claim} already has live posting {live[claim]}; posting {ref} would create a second "
                    f"live posting (at most one non-reversed posting per claim_reference)"
                )
            live[claim] = ref

    totals: Dict[Any, int] = {}
    for ref, posting in postings.items():
        if posting.get("status") != "POSTED":
            continue
        for entry in posting.get("category_amounts") or []:
            amount = _to_cents(entry.get("approved_amount"))
            if amount is None or amount <= 0:
                raise ValueError(
                    f"posting {ref} category {entry.get('category')!r} approved_amount must be a positive USD "
                    f"number with at most two decimals"
                )
            totals_key = (posting.get("award_number"), entry.get("category"))
            totals[totals_key] = totals.get(totals_key, 0) + amount

    for key, case in cases.items():
        ref = live.get(key)
        status = case.get("status")
        if status == "POSTED" and ref is None:
            raise ValueError(
                f"case {key} status POSTED requires exactly one live posting; none references it"
            )
        if status in ("OPEN", "REVERSED") and ref is not None:
            raise ValueError(
                f"case {key} status {status} cannot have live posting {ref}; reverse the posting or set the case "
                f"status to POSTED"
            )

    for key, award in awards.items():
        for cat, line in (award.get("category_budget_lines") or {}).items():
            posted = _to_cents(line.get("posted_amount")) or 0
            modeled = totals.get((key, cat), 0)
            if posted < modeled:
                raise ValueError(
                    f"award {key} line {cat} posted_amount {_amt(posted)} is below the live posting amounts "
                    f"{_amt(modeled)} charged to that award and category; posted_amount must be at least "
                    f"{_amt(modeled)} (add the posting row or raise posted_amount to {_amt(modeled)})"
                )

    for key, event in events.items():
        if event.get("event_id") != key:
            raise ValueError(
                f"event row {key!r} must store event_id {key!r}, got {event.get('event_id')!r}"
            )
        if event.get("posting_reference") not in postings:
            raise ValueError(
                f"event {key} references posting {event.get('posting_reference')!r}; accepted values are existing "
                f"postings {sorted(postings)}"
            )


class GrantLedger:
    """Sponsored-award accounting ledger for the Office of Sponsored Programs."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _err(self, code: str, message: str, field: Optional[str] = None) -> Dict[str, Any]:
        error: Dict[str, Any] = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"error": error}

    def _now(self) -> datetime:
        try:
            moment = datetime.fromisoformat(self.config.current_time)
        except (TypeError, ValueError):
            moment = datetime(2026, 7, 20, 14, 0, 0, tzinfo=timezone.utc)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment

    def _business_date(self) -> date:
        try:
            zone = ZoneInfo(self.config.time_zone)
        except Exception:
            zone = timezone.utc
        return self._now().astimezone(zone).date()

    def _available_cents(self, award: Award, category: str) -> int:
        line = award.category_budget_lines.get(category)
        if line is None:
            return 0
        budget = _to_cents(line.budget_amount) or 0
        posted = _to_cents(line.posted_amount) or 0
        encumbered = _to_cents(line.encumbered_amount) or 0
        return budget - posted - encumbered

    def _award_out(self, award: Award) -> Dict[str, Any]:
        lines: List[Dict[str, Any]] = []
        total = 0
        for category in CATEGORIES:
            line = award.category_budget_lines.get(category)
            if line is None:
                continue
            available = self._available_cents(award, category)
            total += available
            lines.append(
                {
                    "category": category,
                    "budget_amount": _amt(_to_cents(line.budget_amount) or 0),
                    "posted_amount": _amt(_to_cents(line.posted_amount) or 0),
                    "encumbered_amount": _amt(_to_cents(line.encumbered_amount) or 0),
                    "available_amount": _amt(available),
                }
            )
        return {
            "award_number": award.award_number,
            "title": award.title,
            "sponsor": award.sponsor,
            "institution": award.institution,
            "principal_investigator": award.principal_investigator,
            "department": award.department,
            "status": award.status,
            "period_of_performance_start": award.period_of_performance_start,
            "period_of_performance_end": award.period_of_performance_end,
            "currency": award.currency,
            "category_budget_lines": lines,
            "total_available_amount": _amt(total),
        }

    def _live_posting_reference(self, claim_reference: str) -> Optional[str]:
        for ref in sorted(self.config.postings):
            posting = self.config.postings[ref]
            if posting.claim_reference == claim_reference and posting.status == "POSTED":
                return ref
        return None

    def _case_summary(self, case: ReconciliationCase) -> Dict[str, Any]:
        return {
            "claim_reference": case.claim_reference,
            "award_number": case.award_number,
            "principal_investigator": case.principal_investigator,
            "submitter": case.submitter,
            "expense_period_start": case.expense_period_start,
            "expense_period_end": case.expense_period_end,
            "reconciliation_due_date": case.reconciliation_due_date,
            "status": case.status,
            "live_posting_reference": self._live_posting_reference(case.claim_reference),
        }

    def _posting_out(
        self,
        posting: ReconciliationPosting,
        balances_after: Optional[List[BalanceLine]] = None,
    ) -> Dict[str, Any]:
        after = posting.balances_after if balances_after is None else balances_after
        return {
            "posting_reference": posting.posting_reference,
            "claim_reference": posting.claim_reference,
            "award_number": posting.award_number,
            "expense_period_start": posting.expense_period_start,
            "expense_period_end": posting.expense_period_end,
            "status": posting.status,
            "category_amounts": [
                {"category": entry.category, "approved_amount": entry.approved_amount}
                for entry in posting.category_amounts
            ],
            "approved_total": posting.approved_total,
            "excluded_total": posting.excluded_total,
            "excluded_breakdown": posting.excluded_breakdown,
            "balances_before": [
                {"category": line.category, "available_amount": line.available_amount}
                for line in posting.balances_before
            ],
            "balances_after": [
                {"category": line.category, "available_amount": line.available_amount} for line in after
            ],
            "posted_at": posting.posted_at,
            "posted_by": posting.posted_by,
            "evidence_references": list(posting.evidence_references),
            "reversal_reference": posting.reversal_reference,
            "reversed_at": posting.reversed_at,
            "reversed_by": posting.reversed_by,
            "reversal_reason": posting.reversal_reason,
        }

    def _event_out(self, event: LedgerEvent) -> Dict[str, Any]:
        return {
            "event_id": event.event_id,
            "event_type": event.event_type,
            "posting_reference": event.posting_reference,
            "reversal_reference": event.reversal_reference,
            "claim_reference": event.claim_reference,
            "award_number": event.award_number,
            "actor": event.actor,
            "occurred_at": event.occurred_at,
            "category_deltas": [
                {"category": delta.category, "delta": delta.delta} for delta in event.category_deltas
            ],
            "balances_after": [
                {"category": line.category, "available_amount": line.available_amount}
                for line in event.balances_after
            ],
        }

    # -- discovery and balance reads ---------------------------------------

    @tool
    def search_awards(
        self,
        award_number: Optional[str] = None,
        sponsor: Optional[str] = None,
        investigator: Optional[str] = None,
        status: Optional[Literal["ACTIVE", "SUSPENDED", "CLOSED"]] = None,
    ) -> Dict[str, Any]:
        """Find awards so a claim can be charged to the right one and other balances proved untouched.

        Args:
            award_number: Case-insensitive substring filter over award_number, e.g. "0417"; omit for all.
            sponsor: Exact case-insensitive sponsor name, e.g. "Alder Science Foundation".
            investigator: Case-insensitive substring over the principal investigator name, e.g. "Chen".
            status: Award status filter; one of ACTIVE, SUSPENDED, CLOSED. Omit for any status.

        Returns:
            {awards: [...], count: int} with each award header, its total available USD across categories, and
            count of matches. No matches returns an empty list with count 0.
        """
        if award_number is not None and not isinstance(award_number, str):
            return self._err("INVALID_FILTER", "award_number must be a string.", "award_number")
        if sponsor is not None and not isinstance(sponsor, str):
            return self._err("INVALID_FILTER", "sponsor must be a string.", "sponsor")
        if investigator is not None and not isinstance(investigator, str):
            return self._err("INVALID_FILTER", "investigator must be a string.", "investigator")
        if status is not None and status not in AWARD_STATUSES:
            return self._err("INVALID_FILTER", "status must be one of ACTIVE, SUSPENDED, CLOSED.", "status")

        matches: List[Dict[str, Any]] = []
        for key in sorted(self.config.awards):
            award = self.config.awards[key]
            if award_number is not None and award_number.lower() not in award.award_number.lower():
                continue
            if sponsor is not None and sponsor.lower() != award.sponsor.lower():
                continue
            if investigator is not None and investigator.lower() not in award.principal_investigator.lower():
                continue
            if status is not None and award.status != status:
                continue
            matches.append(self._award_out(award))
        return {"awards": matches, "count": len(matches)}

    @tool
    def get_award(self, award_number: str) -> Dict[str, Any]:
        """Read one award header plus every category budget, posted, encumbered and available figure.

        Args:
            award_number: Exact award identifier, e.g. "AF-2026-0417", normally taken from search_awards or
                from get_reconciliation_case.

        Returns:
            Award header with period of performance and status, category_budget_lines carrying budget, posted,
            encumbered and derived available USD amounts, and total_available_amount for the award.
        """
        if not isinstance(award_number, str):
            return self._err("INVALID_ARGUMENT", "award_number must be a string.", "award_number")
        award = self.config.awards.get(award_number)
        if award is None:
            return self._err(
                "AWARD_NOT_FOUND",
                f"No award with award_number {award_number} exists in the ledger.",
                "award_number",
            )
        return self._award_out(award)

    # -- case reads ---------------------------------------------------------

    @tool
    def get_reconciliation_case(self, claim_reference: str) -> Dict[str, Any]:
        """Resolve a claim reference from finance correspondence to its ledger case and posting history.

        Args:
            claim_reference: Exact claim identifier discovered in the claim correspondence and used by the
                invoice queue, e.g. "EXP-2026-06-014".

        Returns:
            The case scope (award, investigator, submitter, expense window, due date, status, live posting
            reference) plus postings: every posting on the case with amounts, balances, timestamps and reversal
            fields. An unknown reference is refused with CASE_NOT_FOUND.
        """
        if not isinstance(claim_reference, str):
            return self._err("INVALID_ARGUMENT", "claim_reference must be a string.", "claim_reference")
        case = self.config.cases.get(claim_reference)
        if case is None:
            return self._err(
                "CASE_NOT_FOUND",
                f"No reconciliation case with claim_reference {claim_reference} exists in the ledger.",
                "claim_reference",
            )
        result = self._case_summary(case)
        postings = [
            posting
            for posting in self.config.postings.values()
            if posting.claim_reference == claim_reference
        ]
        postings.sort(key=lambda posting: posting.posting_reference)
        result["postings"] = [self._posting_out(posting) for posting in postings]
        return result

    def _page(
        self, limit: Any, offset: Any
    ) -> Any:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 200:
            return self._err("INVALID_PAGINATION", "limit must be an integer from 1 to 200.", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return self._err("INVALID_PAGINATION", "offset must be an integer of 0 or greater.", "offset")
        return None

    @tool
    def list_reconciliation_cases(
        self,
        award_number: Optional[str] = None,
        status: Optional[Literal["OPEN", "POSTED", "REVERSED"]] = None,
        due_on_or_before: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """List reconciliation case summaries so the right case can be chosen and decoys proved untouched.

        Args:
            award_number: Exact award to list cases for, e.g. "AF-2026-0417"; omit for all awards.
            status: Case status filter; one of OPEN, POSTED, REVERSED. Omit for any status.
            due_on_or_before: ISO business date (America/New_York), e.g. "2026-07-24"; keeps cases whose
                reconciliation_due_date is on or before it.
            limit: Maximum cases returned, 1-200; defaults to 50.
            offset: Number of matching cases to skip, 0 or greater; defaults to 0.

        Returns:
            {cases: [...], total, limit, offset} where each case summary carries its claim reference, award,
            expense window, due date, status and live posting reference (null when none is live).
        """
        if award_number is not None and not isinstance(award_number, str):
            return self._err("INVALID_FILTER", "award_number must be a string.", "award_number")
        if status is not None and status not in CASE_STATUSES:
            return self._err("INVALID_FILTER", "status must be one of OPEN, POSTED, REVERSED.", "status")
        cutoff: Optional[date] = None
        if due_on_or_before is not None:
            cutoff = _parse_iso_date(due_on_or_before)
            if cutoff is None:
                return self._err(
                    "INVALID_FILTER",
                    "due_on_or_before must be a YYYY-MM-DD business date.",
                    "due_on_or_before",
                )
        failure = self._page(limit, offset)
        if failure is not None:
            return failure

        matches: List[ReconciliationCase] = []
        for claim_reference in sorted(self.config.cases):
            case = self.config.cases[claim_reference]
            if award_number is not None and case.award_number != award_number:
                continue
            if status is not None and case.status != status:
                continue
            if cutoff is not None:
                due = _parse_iso_date(case.reconciliation_due_date)
                if due is None or due > cutoff:
                    continue
            matches.append(case)
        total = len(matches)
        page = matches[offset: offset + limit]
        return {
            "cases": [self._case_summary(case) for case in page],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @tool
    def list_ledger_events(
        self,
        award_number: Optional[str] = None,
        claim_reference: Optional[str] = None,
        event_type: Optional[Literal["POSTING", "REVERSAL"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """Read the append-only ledger event log that proves which balances moved and which did not.

        Args:
            award_number: Exact award filter, e.g. "AF-2026-0417"; omit for all awards.
            claim_reference: Exact claim filter, e.g. "EXP-2026-06-014"; omit for all claims.
            event_type: Event type filter; one of POSTING, REVERSAL. Omit for both.
            limit: Maximum events returned, 1-200; defaults to 50.
            offset: Number of matching events to skip, 0 or greater; defaults to 0.

        Returns:
            {events: [...], total, limit, offset} ordered by occurred_at then event_id; each event carries its
            posting and reversal references, actor, timestamp, signed category deltas and post-event balances.
        """
        if award_number is not None and not isinstance(award_number, str):
            return self._err("INVALID_FILTER", "award_number must be a string.", "award_number")
        if claim_reference is not None and not isinstance(claim_reference, str):
            return self._err("INVALID_FILTER", "claim_reference must be a string.", "claim_reference")
        if event_type is not None and event_type not in EVENT_TYPES:
            return self._err("INVALID_FILTER", "event_type must be one of POSTING, REVERSAL.", "event_type")
        failure = self._page(limit, offset)
        if failure is not None:
            return failure

        matches: List[LedgerEvent] = []
        for event_id in sorted(self.config.events):
            event = self.config.events[event_id]
            if award_number is not None and event.award_number != award_number:
                continue
            if claim_reference is not None and event.claim_reference != claim_reference:
                continue
            if event_type is not None and event.event_type != event_type:
                continue
            matches.append(event)
        matches.sort(key=lambda event: (event.occurred_at, event.event_id))
        total = len(matches)
        page = matches[offset: offset + limit]
        return {
            "events": [self._event_out(event) for event in page],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    # -- posting and reversal ----------------------------------------------

    @tool
    def post_reconciliation(
        self,
        claim_reference: str,
        category_amounts: List[Dict[str, Union[str, float]]],
        approved_total: float,
        excluded_total: float,
        excluded_breakdown: Optional[Dict[str, float]] = None,
        evidence_references: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Charge an approved claim's eligible category amounts to its award exactly once.

        The award and expense window are resolved from the stored case, never from the caller. Every refusal is
        atomic: balances, case status, postings and the event log stay unchanged.

        Args:
            claim_reference: Exact claim identifier of the case to post, e.g. "EXP-2026-06-014".
            category_amounts: Approved lines as objects {category: one of Travel, Lab Supplies, Conference
                Registration; approved_amount: positive USD amount to the cent}. Each category once.
            approved_total: USD total of the approved lines; must equal their cent-sum exactly.
            excluded_total: USD claim value deliberately left unposted; zero or greater.
            excluded_breakdown: Optional reason split using any of over_limit, rejected, incomplete, pending,
                cancelled mapped to USD amounts; stored verbatim without reconciliation.
            evidence_references: Optional opaque audit strings (rule-set version, invoice reference, worksheet
                row); recorded verbatim and never validated.

        Returns:
            The posting with its ledger posting_reference, status, approved and excluded totals, balances_before
            and balances_after per category, posted_at, and null reversal fields until it is reversed.
        """
        if not isinstance(claim_reference, str):
            return self._err("INVALID_ARGUMENT", "claim_reference must be a string.", "claim_reference")
        case = self.config.cases.get(claim_reference)
        if case is None:
            return self._err(
                "CASE_NOT_FOUND",
                f"No reconciliation case with claim_reference {claim_reference} exists in the ledger; nothing was "
                f"posted.",
                "claim_reference",
            )
        live = self._live_posting_reference(claim_reference)
        if live is not None:
            live_posting = self.config.postings[live]
            return self._err(
                "CLAIM_ALREADY_POSTED",
                f"Claim {claim_reference} already has live posting {live} on award "
                f"{live_posting.award_number}; reverse it before posting a replacement.",
                "claim_reference",
            )
        award = self.config.awards.get(case.award_number)
        if award is None:
            return self._err(
                "AWARD_NOT_FOUND",
                f"Case {claim_reference} is scoped to award {case.award_number}, which is not in the ledger.",
                "claim_reference",
            )
        if award.status != "ACTIVE":
            return self._err(
                "AWARD_NOT_ACTIVE",
                f"Award {award.award_number} is {award.status}; only ACTIVE awards may receive a posting.",
                "claim_reference",
            )
        if (
            case.expense_period_start < award.period_of_performance_start
            or case.expense_period_end > award.period_of_performance_end
        ):
            return self._err(
                "EXPENSE_WINDOW_OUTSIDE_PERIOD_OF_PERFORMANCE",
                f"Expense window {case.expense_period_start}..{case.expense_period_end} is not wholly inside "
                f"award {award.award_number} period of performance "
                f"{award.period_of_performance_start}..{award.period_of_performance_end}.",
                "claim_reference",
            )
        today = self._business_date().isoformat()
        if case.expense_period_end > today:
            return self._err(
                "EXPENSE_WINDOW_NOT_INCURRED",
                f"Expense window ends {case.expense_period_end}, after the current America/New_York business "
                f"date {today}; those expenses have not been incurred.",
                "claim_reference",
            )

        if not isinstance(category_amounts, list) or not category_amounts:
            return self._err(
                "INVALID_CATEGORY_AMOUNTS",
                "category_amounts must be a non-empty list of {category, approved_amount} objects.",
                "category_amounts",
            )
        seen_categories: List[str] = []
        for entry in category_amounts:
            if not isinstance(entry, dict):
                return self._err(
                    "INVALID_CATEGORY_AMOUNTS",
                    "each category_amounts entry must be an object with category and approved_amount.",
                    "category_amounts",
                )
            category = entry.get("category")
            if not isinstance(category, str) or not category:
                return self._err(
                    "INVALID_CATEGORY_AMOUNTS",
                    "each category_amounts entry needs a non-empty string category.",
                    "category_amounts",
                )
            if category in seen_categories:
                return self._err(
                    "INVALID_CATEGORY_AMOUNTS",
                    f"category {category} appears more than once; each category may be posted at most once.",
                    "category_amounts",
                )
            seen_categories.append(category)
        budgeted = [category for category in CATEGORIES if category in award.category_budget_lines]
        for category in seen_categories:
            if category not in award.category_budget_lines:
                return self._err(
                    "UNKNOWN_CATEGORY",
                    f"Award {award.award_number} has no budget line for category {category!r}; its categories are "
                    f"{budgeted}.",
                    "category_amounts",
                )

        approved_lines: List[Any] = []
        approved_cents = 0
        for entry in category_amounts:
            cents = _to_cents(entry.get("approved_amount"))
            if cents is None or cents <= 0:
                return self._err(
                    "INVALID_AMOUNT",
                    f"Approved amount for category {entry.get('category')!r} must be a positive USD number with at "
                    f"most two decimals.",
                    "category_amounts",
                )
            approved_lines.append((entry["category"], cents))
            approved_cents += cents
        excluded_cents = _to_cents(excluded_total)
        if excluded_cents is None or excluded_cents < 0:
            return self._err(
                "INVALID_AMOUNT",
                "excluded_total must be zero or a positive USD number with at most two decimals.",
                "excluded_total",
            )
        approved_input = _to_cents(approved_total)
        if approved_input is None or approved_input <= 0:
            return self._err(
                "INVALID_AMOUNT",
                "approved_total must be a positive USD number with at most two decimals.",
                "approved_total",
            )
        if approved_input != approved_cents:
            return self._err(
                "APPROVED_TOTAL_MISMATCH",
                f"approved_total {_amt(approved_input)} does not equal the cent-sum of category_amounts "
                f"{_amt(approved_cents)}.",
                "approved_total",
            )

        for category, cents in approved_lines:
            available = self._available_cents(award, category)
            if cents > available:
                return self._err(
                    "INSUFFICIENT_BALANCE",
                    f"Category {category} on award {award.award_number} has available balance "
                    f"{_amt(available)}; the approved amount {_amt(cents)} exceeds it, so the whole post is "
                    f"refused with nothing charged.",
                    "category_amounts",
                )

        breakdown: Optional[Dict[str, float]] = None
        if excluded_breakdown is not None:
            if not isinstance(excluded_breakdown, dict):
                return self._err(
                    "INVALID_EXCLUDED_BREAKDOWN",
                    "excluded_breakdown must be an object mapping reason keys to USD amounts.",
                    "excluded_breakdown",
                )
            breakdown = {}
            for key in BREAKDOWN_KEYS:
                if key not in excluded_breakdown:
                    continue
                cents = _to_cents(excluded_breakdown[key])
                if cents is None or cents < 0:
                    return self._err(
                        "INVALID_EXCLUDED_BREAKDOWN",
                        f"excluded_breakdown[{key!r}] must be zero or a positive USD number with at most two "
                        f"decimals.",
                        "excluded_breakdown",
                    )
                breakdown[key] = _amt(cents)
            for key in excluded_breakdown:
                if key not in BREAKDOWN_KEYS:
                    return self._err(
                        "INVALID_EXCLUDED_BREAKDOWN",
                        f"excluded_breakdown key {key!r} is not recognised; accepted keys are "
                        f"{list(BREAKDOWN_KEYS)}.",
                        "excluded_breakdown",
                    )

        evidence: List[str] = []
        if evidence_references is not None:
            if not isinstance(evidence_references, list) or any(
                not isinstance(item, str) for item in evidence_references
            ):
                return self._err(
                    "INVALID_ARGUMENT",
                    "evidence_references must be a list of strings.",
                    "evidence_references",
                )
            evidence = list(evidence_references)

        new_awards = {key: value.model_copy(deep=True) for key, value in self.config.awards.items()}
        target = new_awards[award.award_number]
        balances_before: List[BalanceLine] = []
        balances_after: List[BalanceLine] = []
        deltas: List[CategoryDelta] = []
        for category, cents in approved_lines:
            available = self._available_cents(award, category)
            balances_before.append(BalanceLine(category=category, available_amount=_amt(available)))
            balances_after.append(BalanceLine(category=category, available_amount=_amt(available - cents)))
            deltas.append(CategoryDelta(category=category, delta=_amt(-cents)))
            line = target.category_budget_lines[category]
            line.posted_amount = _amt((_to_cents(line.posted_amount) or 0) + cents)

        year = self._business_date().year
        seq = self.config.posting_seq
        while True:
            seq += 1
            posting_reference = f"LGP-{year}-{seq:04d}"
            if posting_reference not in self.config.postings:
                break
        event_seq = self.config.event_seq
        while True:
            event_seq += 1
            event_id = f"LEV-{event_seq:06d}"
            if event_id not in self.config.events:
                break

        posted_at = self.config.current_time
        posting = ReconciliationPosting(
            posting_reference=posting_reference,
            claim_reference=case.claim_reference,
            award_number=award.award_number,
            expense_period_start=case.expense_period_start,
            expense_period_end=case.expense_period_end,
            category_amounts=[
                CategoryAmount(category=category, approved_amount=_amt(cents))
                for category, cents in approved_lines
            ],
            approved_total=_amt(approved_cents),
            excluded_total=_amt(excluded_cents),
            excluded_breakdown=breakdown,
            balances_before=balances_before,
            balances_after=balances_after,
            status="POSTED",
            posted_at=posted_at,
            posted_by=ACTOR,
            evidence_references=evidence,
        )
        event = LedgerEvent(
            event_id=event_id,
            event_type="POSTING",
            posting_reference=posting_reference,
            reversal_reference=None,
            claim_reference=case.claim_reference,
            award_number=award.award_number,
            actor=ACTOR,
            occurred_at=posted_at,
            category_deltas=deltas,
            balances_after=balances_after,
        )
        response = self._posting_out(posting)

        self.config.awards = new_awards
        self.config.postings[posting_reference] = posting
        self.config.events[event_id] = event
        self.config.cases[case.claim_reference].status = "POSTED"
        self.config.posting_seq = seq
        self.config.event_seq = event_seq
        return response

    @tool
    def reverse_posting(self, posting_reference: str, reversal_reason: str) -> Dict[str, Any]:
        """Retire a posting contradicted by later evidence, restoring the charged balances for a repost.

        Args:
            posting_reference: Ledger-issued posting identifier read from get_reconciliation_case, an earlier
                post_reconciliation result or the reconciled worksheet row, e.g. "LGP-2026-0004".
            reversal_reason: Non-empty justification recorded verbatim on the posting and in the event log.

        Returns:
            The posting with status REVERSED, its reversal_reference, reversed_at and reason, its original
            amounts and posted_at retained, and balances_after showing the restored available balances.
        """
        if not isinstance(posting_reference, str):
            return self._err("INVALID_ARGUMENT", "posting_reference must be a string.", "posting_reference")
        posting = self.config.postings.get(posting_reference)
        if posting is None:
            return self._err(
                "UNKNOWN_POSTING_REFERENCE",
                f"No posting with posting_reference {posting_reference} exists in the ledger.",
                "posting_reference",
            )
        if posting.status == "REVERSED":
            return self._err(
                "POSTING_ALREADY_REVERSED",
                f"Posting {posting_reference} was already reversed by {posting.reversal_reference}.",
                "posting_reference",
            )
        if not isinstance(reversal_reason, str) or not reversal_reason.strip():
            return self._err(
                "INVALID_REVERSAL_REASON",
                "reversal_reason must be a non-blank justification.",
                "reversal_reason",
            )
        award = self.config.awards.get(posting.award_number)
        if award is None:
            return self._err(
                "AWARD_NOT_FOUND",
                f"Posting {posting_reference} is charged to award {posting.award_number}, which is not in the "
                f"ledger.",
                "posting_reference",
            )

        new_awards = {key: value.model_copy(deep=True) for key, value in self.config.awards.items()}
        target = new_awards[award.award_number]
        restored: List[BalanceLine] = []
        deltas: List[CategoryDelta] = []
        for entry in posting.category_amounts:
            cents = _to_cents(entry.approved_amount)
            if cents is None:
                continue
            line = target.category_budget_lines.get(entry.category)
            if line is not None:
                remaining = (_to_cents(line.posted_amount) or 0) - cents
                line.posted_amount = _amt(remaining if remaining > 0 else 0)
                available = (
                    (_to_cents(line.budget_amount) or 0)
                    - (_to_cents(line.posted_amount) or 0)
                    - (_to_cents(line.encumbered_amount) or 0)
                )
            else:
                available = self._available_cents(award, entry.category)
            restored.append(BalanceLine(category=entry.category, available_amount=_amt(available)))
            deltas.append(CategoryDelta(category=entry.category, delta=_amt(cents)))

        year = self._business_date().year
        seq = self.config.reversal_seq
        while True:
            seq += 1
            reversal_reference = f"LGR-{year}-{seq:04d}"
            if not any(
                existing.reversal_reference == reversal_reference
                for existing in self.config.postings.values()
            ):
                break
        event_seq = self.config.event_seq
        while True:
            event_seq += 1
            event_id = f"LEV-{event_seq:06d}"
            if event_id not in self.config.events:
                break

        reversed_at = self.config.current_time
        reversed_posting = posting.model_copy(deep=True)
        reversed_posting.status = "REVERSED"
        reversed_posting.reversal_reference = reversal_reference
        reversed_posting.reversed_at = reversed_at
        reversed_posting.reversed_by = ACTOR
        reversed_posting.reversal_reason = reversal_reason
        event = LedgerEvent(
            event_id=event_id,
            event_type="REVERSAL",
            posting_reference=posting.posting_reference,
            reversal_reference=reversal_reference,
            claim_reference=posting.claim_reference,
            award_number=posting.award_number,
            actor=ACTOR,
            occurred_at=reversed_at,
            category_deltas=deltas,
            balances_after=restored,
        )
        response = self._posting_out(reversed_posting, balances_after=restored)

        self.config.awards = new_awards
        self.config.postings[posting.posting_reference] = reversed_posting
        self.config.events[event_id] = event
        if posting.claim_reference in self.config.cases:
            self.config.cases[posting.claim_reference].status = "REVERSED"
        self.config.reversal_seq = seq
        self.config.event_seq = event_seq
        return response


TOOL_CLASS = GrantLedger
